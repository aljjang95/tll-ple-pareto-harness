// Harbor WebSocket Serve Harness for Physical-Engineering's Last Exam (PLE)
// Integrates 3-State Token Budget Circuit Breaker + Deterministic G=1 Deliverable Verifier Loop
import { randomUUID } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";
import {
  TokenBudgetCircuitBreaker,
  resolveModelSpec,
  sanitizeHarborString,
  verifyEngineeringDeliverables
} from "./src/pareto-core.mjs";

const MODEL = process.env.MODEL_NAME || "google-cloud/gemini-4-neon";
const BASE_URL = (process.env.MODEL_BASE_URL || "http://localhost:4000/v1").replace(/\/$/, "");
const CHAT_URL = `${BASE_URL}/chat/completions`;
const SOFT_USD = Number(process.env.BUDGET_SOFT_USD || 6.50);
const HARD_USD = Number(process.env.BUDGET_HARD_USD || 9.50);
const MAX_VERIFY_REPAIRS = Number(process.env.MAX_VERIFY_REPAIRS || 2);
const WRAP_UP_SEC = Number(process.env.WRAP_UP_SEC || 300);
const RESULT_CHARS = 18_000;
const CUT_KEEP = 1_000;
const MAX_FRAME = 16 << 20;
const RETRY_WAITS = [5, 15, 30, 60];
const CONTEXT_FULL = /context.?(length|window)|prompt is too long|maximum prompt length|exceed[^.]{0,40}(token|context)/i;

const SYSTEM_PROMPT = (workdir) => [
  `You are a Principal Physical Engineer operating inside an offline Linux verification container (working directory: ${workdir}).`,
  `Every PLE design item is graded by s = 0.4*p + 0.6*G*O', where G=1 ONLY if 100% of hard safety, code-compliance, clash, and conservation constraints hold.`,
  `Workflow:`,
  `1. Inspect project drawings, schedules, spreadsheets, and existing scripts first.`,
  `2. Perform all structural, civil, electrical, and thermal-fluid calculations programmatically via Python/bash—never by mental arithmetic.`,
  `3. Verify units, safety factors, energy/mass balance residuals, zero NaN/Inf outputs, and exact required deliverable file paths before concluding.`,
  `4. When all deliverables pass deterministic verification, respond with a concise engineering sign-off summary without calling further tools.`
].join("\n");

const TOOLS = [
  {
    type: "function",
    function: {
      name: "bash",
      description: "Execute a bash command inside the offline task container (120s timeout).",
      parameters: { type: "object", properties: { command: { type: "string" } }, required: ["command"] }
    }
  },
  {
    type: "function",
    function: {
      name: "read_file",
      description: "Read a UTF-8 text file from the task container.",
      parameters: { type: "object", properties: { path: { type: "string" } }, required: ["path"] }
    }
  },
  {
    type: "function",
    function: {
      name: "write_file",
      description: "Write or overwrite a file in the task container (creates parent directories).",
      parameters: {
        type: "object",
        properties: { path: { type: "string" }, content: { type: "string" } },
        required: ["path", "content"]
      }
    }
  }
];

function clipMiddle(text) {
  if (text.length <= RESULT_CHARS) return text;
  const half = Math.floor(RESULT_CHARS / 2);
  return `${text.slice(0, half)}\n[... ${text.length - RESULT_CHARS} chars omitted ...]\n${text.slice(-half)}`;
}

export class HarborTaskSession {
  constructor(ws, taskMsg) {
    this.ws = ws;
    this.message = taskMsg;
    this.summary = "";
    this.waiting = new Map();
    this.seq = 0;
    this.abort = new AbortController();
    this.finished = false;
    this.writtenFiles = new Map();
    const timeoutSec = taskMsg.limits?.agent_timeout_sec;
    this.deadline = timeoutSec ? Date.now() + timeoutSec * 1000 : null;
    this.breaker = new TokenBudgetCircuitBreaker({
      modelId: MODEL,
      softBudgetUsd: SOFT_USD,
      hardBudgetUsd: HARD_USD
    });
  }

  secondsLeft() {
    return this.deadline === null ? null : (this.deadline - Date.now()) / 1000;
  }

  send(payload) {
    if (this.ws.readyState === 1) {
      this.ws.send(JSON.stringify(payload));
    }
  }

  request(payload) {
    return new Promise((resolve, reject) => {
      if (this.abort.signal.aborted) return reject(new Error("Task cancelled"));
      const id = String(++this.seq);
      const frame = JSON.stringify({ ...payload, id });
      if (Buffer.byteLength(frame) > MAX_FRAME) {
        return reject(new Error("Frame exceeds 16 MiB Harbor protocol limit"));
      }
      this.waiting.set(id, { resolve, reject });
      this.ws.send(frame);
    });
  }

  receive(msg) {
    if (msg?.type === "result" && this.waiting.has(msg.id)) {
      this.waiting.get(msg.id).resolve(msg);
      this.waiting.delete(msg.id);
    } else if (msg?.type === "cancel") {
      this.cancel();
    }
  }

  cancel() {
    this.abort.abort();
    for (const { reject } of this.waiting.values()) reject(new Error("Task cancelled"));
    this.waiting.clear();
    this.finish({ type: "done", final_message: this.summary || "Stopped cleanly on deadline/cancel." });
  }

  finish(payload) {
    if (!this.finished) {
      this.send(payload);
      this.finished = true;
    }
  }
}

export async function executeHarborTool(session, fn) {
  let args;
  try {
    args = JSON.parse(fn.arguments || "{}");
    if (!args || typeof args !== "object" || Array.isArray(args)) throw new Error("Arguments must be JSON object");
    fn.arguments = JSON.stringify(args);
  } catch (err) {
    fn.arguments = "{}";
    return `error: invalid JSON tool arguments (${err.message})`;
  }

  try {
    if (fn.name === "bash") {
      const command = sanitizeHarborString(args, "command");
      const r = await session.request({ type: "exec", command, timeout_sec: 120 });
      return r.ok === false ? `error: ${r.error}` : clipMiddle(`exit code ${r.exit_code}\n${r.output || ""}`);
    }
    if (fn.name === "read_file") {
      const path = sanitizeHarborString(args, "path");
      const r = await session.request({ type: "read_file", path });
      if (!r.ok) return `error: ${r.error}`;
      return clipMiddle(Buffer.from(r.content_b64 || "", "base64").toString("utf8"));
    }
    if (fn.name === "write_file") {
      const path = sanitizeHarborString(args, "path");
      if (typeof args.content !== "string") throw new Error("content must be string");
      const cleanContent = args.content.replace(/\0/g, "").toWellFormed();
      const r = await session.request({
        type: "write_file",
        path,
        content_b64: Buffer.from(cleanContent, "utf8").toString("base64")
      });
      if (r.ok) {
        session.writtenFiles.set(path, cleanContent);
        return `wrote ${r.size} bytes to ${path}`;
      }
      return `error: ${r.error}`;
    }
    return `error: unknown tool ${fn.name}`;
  } catch (err) {
    return `error: ${err.message}`;
  }
}

export async function runParetoSolveLoop(session, callModelFn) {
  const { workdir = "/app", instruction = "" } = session.message;
  const messages = [
    { role: "system", content: SYSTEM_PROMPT(workdir) },
    { role: "user", content: instruction }
  ];
  let verifyRepairsUsed = 0;

  while (!session.abort.signal.aborted) {
    const left = session.secondsLeft();
    const budgetPolicy = session.breaker.policy(left);
    if (budgetPolicy.directive && messages.at(-1)?.content !== budgetPolicy.directive) {
      messages.push({ role: "user", content: budgetPolicy.directive });
    }

    const reply = await callModelFn({
      messages,
      toolChoice: budgetPolicy.toolChoice,
      reasoningEffort: budgetPolicy.reasoningEffort,
      maxCompletionTokens: budgetPolicy.maxCompletionTokens
    });

    if (reply.usage) {
      const snap = session.breaker.recordUsage(reply.usage);
      session.send({
        type: "usage",
        model: MODEL,
        input_tokens: reply.usage.prompt_tokens ?? reply.usage.input_tokens ?? 0,
        output_tokens: reply.usage.completion_tokens ?? reply.usage.output_tokens ?? 0,
        cache_read_tokens: reply.usage.prompt_tokens_details?.cached_tokens ?? reply.usage.cache_read_tokens ?? 0
      });
      session.send({
        type: "log",
        text: `pareto-budget state=${snap.state} spent=$${snap.spentUsd} cacheHit=${(snap.cacheHitRatio * 100).toFixed(1)}%`
      });
    }

    const msg = reply.message || { role: "assistant", content: "" };
    if (msg.content) session.summary = msg.content;

    if (!budgetPolicy.allowTools || !msg.tool_calls?.length) {
      // Run deterministic Hard-Constraint (G=1) Deliverable Verifier before final exit if budget permits
      if (session.writtenFiles.size > 0 && verifyRepairsUsed < MAX_VERIFY_REPAIRS && budgetPolicy.allowTools) {
        const filesObj = Object.fromEntries(session.writtenFiles.entries());
        const ver = verifyEngineeringDeliverables({
          expectedPaths: [...session.writtenFiles.keys()],
          filesMap: filesObj
        });
        if (!ver.passed) {
          verifyRepairsUsed += 1;
          messages.push(msg);
          messages.push({
            role: "user",
            content: `HARD_CONSTRAINT_VERIFIER_FAILED (attempt ${verifyRepairsUsed}/${MAX_VERIFY_REPAIRS}): ${JSON.stringify(ver.issues)}. Repair the exact file(s) so G=1 holds.`
          });
          continue;
        }
      }
      return session.summary;
    }

    messages.push(msg);
    // Execute read_file calls concurrently (up to 8 Harbor limit), mutations sequentially
    const allReads = msg.tool_calls.length <= 8 && msg.tool_calls.every(c => c.function?.name === "read_file");
    if (allReads) {
      const outputs = await Promise.all(msg.tool_calls.map(c => executeHarborTool(session, c.function)));
      msg.tool_calls.forEach((c, idx) => {
        messages.push({ role: "tool", tool_call_id: c.id || `call_${randomUUID()}`, content: outputs[idx] });
      });
    } else {
      for (const call of msg.tool_calls) {
        const out = await executeHarborTool(session, call.function);
        messages.push({ role: "tool", tool_call_id: call.id || `call_${randomUUID()}`, content: out });
      }
    }
  }
  return session.summary;
}

// Start live Harbor WebSocket server only when invoked directly with PORT set
if (process.env.PORT && import.meta.url === `file://${process.argv[1]?.replace(/\\/g, "/")}`) {
  const { WebSocketServer } = await import("ws");
  const spec = resolveModelSpec(MODEL);
  const wss = new WebSocketServer({ host: "0.0.0.0", port: Number(process.env.PORT), maxPayload: MAX_FRAME });

  async function defaultOpenAiCall({ messages, toolChoice, reasoningEffort, maxCompletionTokens }) {
    const body = JSON.stringify({
      model: MODEL,
      messages,
      tools: TOOLS,
      tool_choice: toolChoice,
      reasoning_effort: reasoningEffort,
      max_completion_tokens: maxCompletionTokens
    });
    for (const wait of [...RETRY_WAITS, null]) {
      const res = await fetch(CHAT_URL, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${process.env.MODEL_API_KEY || ""}`
        },
        body
      });
      if (res.ok) {
        const data = await res.json();
        return { message: data.choices?.[0]?.message, usage: data.usage };
      }
      const errTxt = await res.text();
      if (res.status === 400 && CONTEXT_FULL.test(errTxt)) {
        for (const m of messages) {
          if (m.role === "tool" && m.content.length > 2 * CUT_KEEP) {
            m.content = `${m.content.slice(0, CUT_KEEP)}\n[...trimmed for context budget...]`;
          }
        }
        continue;
      }
      if (!([408, 409, 429].includes(res.status) || res.status >= 500) || wait === null) {
        throw new Error(`HTTP ${res.status}: ${errTxt.slice(0, 240)}`);
      }
      await sleep(wait * 1000);
    }
  }

  wss.on("connection", (ws) => {
    let session = null;
    ws.on("close", () => session?.cancel());
    ws.on("message", (raw) => {
      let msg;
      try { msg = JSON.parse(raw); } catch { return; }
      if (session) return session.receive(msg);
      if (msg?.type !== "task") {
        return ws.send(JSON.stringify({ type: "error", message: "expected task message first" }));
      }
      session = new HarborTaskSession(ws, msg);
      runParetoSolveLoop(session, defaultOpenAiCall)
        .catch((err) => {
          session.send({ type: "log", text: `harness fatal: ${err.message}` });
          if (!session.summary) session.finish({ type: "error", message: err.message.slice(0, 1500) });
        })
        .finally(() => session.finish({ type: "done", final_message: session.summary }));
    });
  });
  console.log(`[tll-ple-pareto] Harbor WebSocket harness (${spec.label}) listening on :${process.env.PORT}`);
}
