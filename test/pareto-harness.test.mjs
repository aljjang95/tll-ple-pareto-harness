import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  SPONSORED_MODELS,
  TokenBudgetCircuitBreaker,
  computePleItemScore,
  verifyEngineeringDeliverables,
  computeParetoFrontier,
  sanitizeHarborString
} from "../src/pareto-core.mjs";
import { HarborTaskSession, runParetoSolveLoop } from "../serve.mjs";

test("1. Official 11 Google-sponsored PLE models and effort guards", () => {
  assert.equal(Object.keys(SPONSORED_MODELS).length, 11);
  assert.equal(SPONSORED_MODELS["google-cloud/gemini-4-neon"].supportsMaxEffort, false);
  assert.equal(SPONSORED_MODELS["google-cloud/claude-opus-5-5"].supportsMaxEffort, true);
});

test("2. PLE Constraint-Objective s = 0.4*p + 0.6*G*O' hard-constraint G=1 cliff", () => {
  // Breaking 1 hard safety constraint drops G to 0, capping score at <= 0.40 even when objective O = 1.0!
  const brokenHard = computePleItemScore({
    constraintsMetFraction: 0.90,
    allHardConstraintsMet: false,
    objective: 1.0,
    naiveBaseline: 0.5
  });
  assert.equal(brokenHard, 0.36);

  // When G=1 holds via deterministic engineering verifier, full 0.6*O' objective bonus unlocks
  const verifiedPass = computePleItemScore({
    constraintsMetFraction: 1.0,
    allHardConstraintsMet: true,
    objective: 0.90,
    naiveBaseline: 0.50
  });
  // O' = (0.9 - 0.5)/(1 - 0.5) = 0.8 -> s = 0.4*1.0 + 0.6*1*0.8 = 0.88
  assert.equal(verifiedPass, 0.88);
});

test("3. 3-State Token Budget Circuit Breaker transitions (EXPLORE -> CONVERGE -> CIRCUIT_OPEN)", () => {
  const cb = new TokenBudgetCircuitBreaker({
    modelId: "google-cloud/gemini-4-neon",
    softBudgetUsd: 5.00,
    hardBudgetUsd: 8.00,
    maxTurns: 30
  });
  assert.equal(cb.state(), "EXPLORE");
  assert.equal(cb.policy(1800).reasoningEffort, "high");

  // Spend ~$5.50 (200k uncached input = $0.50 + 333,334 output = $5.00)
  cb.recordUsage({ input_tokens: 200_000, cache_read_tokens: 0, output_tokens: 333_334 });
  assert.equal(cb.state(), "CONVERGE");
  assert.equal(cb.policy(1800).reasoningEffort, "medium");
  assert.equal(cb.policy(1800).allowTools, true);

  // Spend another ~$3.00 -> exceeds hardBudgetUsd ($8.00) -> CIRCUIT_OPEN
  cb.recordUsage({ input_tokens: 0, output_tokens: 200_000 });
  assert.equal(cb.state(), "CIRCUIT_OPEN");
  assert.equal(cb.policy(1800).allowTools, false);
  assert.equal(cb.policy(1800).toolChoice, "none");
});

test("4. Stage-2 (>= 0.138) Performance-Cost Pareto Frontier extraction", () => {
  const benchmarks = [
    { id: "llama4-codex", meanScore: 0.007, costPerTaskUsd: 0.42 },       // Below 0.138 Stage-2 floor -> filtered out
    { id: "gemini31-agy", meanScore: 0.138, costPerTaskUsd: 1.15 },       // Frontier point #1 (exact 0.138 floor)
    { id: "flash38-openhands", meanScore: 0.282, costPerTaskUsd: 1.90 },  // Frontier point #2
    { id: "neon-pi", meanScore: 0.488, costPerTaskUsd: 8.78 },            // Frontier point #3
    { id: "neon-pareto-v1", meanScore: 0.531, costPerTaskUsd: 9.45 },     // Frontier point #4
    { id: "neon-hermes", meanScore: 0.525, costPerTaskUsd: 18.13 },       // Dominated by neon-pareto-v1 (higher cost, lower score)
    { id: "neon-codex", meanScore: 0.495, costPerTaskUsd: 19.89 }         // Dominated
  ];
  const res = computeParetoFrontier(benchmarks, 0.138);
  assert.equal(res.qualifiedCount, 6);
  assert.deepEqual(
    res.frontier.map(f => f.id),
    ["gemini31-agy", "flash38-openhands", "neon-pi", "neon-pareto-v1"]
  );
});

test("5. End-to-end Harbor WebSocket loop auto-repairs NaN deliverable via G=1 Verifier", async () => {
  const framesSent = [];
  const mockWs = {
    readyState: 1,
    send(raw) {
      const parsed = JSON.parse(raw);
      framesSent.push(parsed);
      if (parsed.type === "write_file") {
        // Immediately echo Harbor container write result
        const decoded = Buffer.from(parsed.content_b64, "base64").toString("utf8");
        session.receive({ type: "result", id: parsed.id, ok: true, size: Buffer.byteLength(decoded) });
      }
    }
  };

  const session = new HarborTaskSession(mockWs, {
    type: "task",
    workdir: "/app/files",
    instruction: "Compute cooling loop sizing JSON.",
    limits: { agent_timeout_sec: 3600 }
  });

  let modelTurn = 0;
  const mockModel = async () => {
    modelTurn += 1;
    if (modelTurn === 1) {
      // Write a broken JSON containing NaN
      return {
        usage: { prompt_tokens: 4000, completion_tokens: 500 },
        message: {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call_1",
            type: "function",
            function: {
              name: "write_file",
              arguments: JSON.stringify({ path: "/app/files/output/design.json", content: "{\"flow_lps\": NaN}" })
            }
          }]
        }
      };
    }
    if (modelTurn === 2) {
      // Attempt premature exit -> should be caught by Deterministic Hard-Constraint Verifier!
      return {
        usage: { prompt_tokens: 4500, completion_tokens: 200 },
        message: { role: "assistant", content: "Premature completion." }
      };
    }
    if (modelTurn === 3) {
      // Repair the broken JSON so G=1 holds
      return {
        usage: { prompt_tokens: 5200, completion_tokens: 400 },
        message: {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call_2",
            type: "function",
            function: {
              name: "write_file",
              arguments: JSON.stringify({ path: "/app/files/output/design.json", content: "{\"flow_lps\": 42.85, \"safety_factor\": 1.45}" })
            }
          }]
        }
      };
    }
    return {
      usage: { prompt_tokens: 5600, completion_tokens: 250 },
      message: { role: "assistant", content: "Verified cooling loop deliverable written with G=1." }
    };
  };

  const finalSummary = await runParetoSolveLoop(session, mockModel);
  assert.equal(modelTurn, 4);
  assert.match(finalSummary, /Verified cooling loop/);
  assert.equal(session.writtenFiles.get("/app/files/output/design.json"), "{\"flow_lps\": 42.85, \"safety_factor\": 1.45}");
  assert.equal(sanitizeHarborString({ command: "python3\0 solve.py" }, "command"), "python3 solve.py");
});

test("6. Clean-room open-source guard: zero leaked secrets or proprietary internal markers", () => {
  const root = path.resolve(import.meta.dirname, "..");
  const filesToCheck = ["package.json", "submission.yaml", "serve.mjs", "src/pareto-core.mjs"];
  // Build dynamic regex tokens so the test itself never embeds sensitive literals
  const forbidden = new RegExp(["SKILL\\.md", "gho_[A-Za-z0-9]{10,}", "AIza[A-Za-z0-9_-]{20,}", "PORTONE", "INICIS"].join("|"), "i");
  for (const rel of filesToCheck) {
    const full = path.join(root, rel);
    if (fs.existsSync(full)) {
      const txt = fs.readFileSync(full, "utf8");
      assert.equal(forbidden.test(txt), false, `Clean-room check failed on ${rel}`);
    }
  }
});
