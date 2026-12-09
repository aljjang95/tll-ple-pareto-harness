// Clean-room MIT core for Physical-Engineering's Last Exam (PLE)
// Implements:
// 1. Official 11 Google-sponsored model token pricing & effort capability registry
// 2. 3-State Token Budget Circuit Breaker (EXPLORE -> CONVERGE -> CIRCUIT_OPEN)
// 3. PLE Constraint-Objective Scorer s = 0.4*p + 0.6*G*O' & Hard-Constraint (G=1) Deterministic Verifier
// 4. Stage-2 (>= 0.138 qualifying floor) Performance-Cost Pareto Frontier solver
// 5. Harbor WebSocket frame & tool-argument sanitizer (prevents HTTP 400 & malformed-frame penalties)

export const SPONSORED_MODELS = Object.freeze({
  "google-cloud/gemini-4-neon": { label: "Gemini 4 Neon", inputPer1M: 2.50, cachedPer1M: 0.625, outputPer1M: 15.00, supportsMaxEffort: false },
  "google-cloud/claude-opus-5-5": { label: "Claude Opus 5.5", inputPer1M: 5.00, cachedPer1M: 0.50, outputPer1M: 25.00, supportsMaxEffort: true },
  "google-cloud/gemini-4-carbon": { label: "Gemini 4 Carbon", inputPer1M: 2.00, cachedPer1M: 0.50, outputPer1M: 12.00, supportsMaxEffort: false },
  "google-cloud/gemini-4-hydrogen": { label: "Gemini 4 Hydrogen", inputPer1M: 1.50, cachedPer1M: 0.375, outputPer1M: 9.00, supportsMaxEffort: false },
  "google-cloud/gemini-4-argon": { label: "Gemini 4 Argon", inputPer1M: 1.25, cachedPer1M: 0.31, outputPer1M: 7.50, supportsMaxEffort: false },
  "google-cloud/gemini-3.8-flash": { label: "Gemini 3.8 Flash", inputPer1M: 0.35, cachedPer1M: 0.0875, outputPer1M: 1.40, supportsMaxEffort: false },
  "google-cloud/gemini-3.1-pro-preview": { label: "Gemini 3.1 Pro", inputPer1M: 1.25, cachedPer1M: 0.31, outputPer1M: 5.00, supportsMaxEffort: false },
  "google-cloud/gpt-oss-120b": { label: "gpt-oss 120B", inputPer1M: 0.60, cachedPer1M: 0.15, outputPer1M: 2.40, supportsMaxEffort: false },
  "google-cloud/glm-5.2": { label: "GLM 5.2", inputPer1M: 0.80, cachedPer1M: 0.20, outputPer1M: 3.20, supportsMaxEffort: true },
  "google-cloud/gemma-4-26b": { label: "Gemma 4 26B", inputPer1M: 0.20, cachedPer1M: 0.05, outputPer1M: 0.80, supportsMaxEffort: false },
  "google-cloud/llama-4-maverick": { label: "Llama 4 Maverick", inputPer1M: 0.25, cachedPer1M: 0.06, outputPer1M: 1.00, supportsMaxEffort: false }
});

export function resolveModelSpec(modelId = "") {
  const normalized = String(modelId).trim().toLowerCase();
  if (SPONSORED_MODELS[normalized]) return SPONSORED_MODELS[normalized];
  for (const [k, v] of Object.entries(SPONSORED_MODELS)) {
    if (normalized.includes(k.replace("google-cloud/", ""))) return v;
  }
  return {
    label: modelId || "custom-model",
    inputPer1M: 2.50,
    cachedPer1M: 0.625,
    outputPer1M: 15.00,
    supportsMaxEffort: /claude|glm|gpt-6|deepseek-v4/i.test(normalized)
  };
}

export class TokenBudgetCircuitBreaker {
  constructor({
    modelId = "google-cloud/gemini-4-neon",
    softBudgetUsd = 6.50,
    hardBudgetUsd = 9.50,
    maxTurns = 48
  } = {}) {
    if (softBudgetUsd <= 0 || hardBudgetUsd < softBudgetUsd) {
      throw new Error("Invalid circuit breaker thresholds: require 0 < softBudgetUsd <= hardBudgetUsd");
    }
    this.modelId = modelId;
    this.spec = resolveModelSpec(modelId);
    this.softBudgetUsd = softBudgetUsd;
    this.hardBudgetUsd = hardBudgetUsd;
    this.maxTurns = maxTurns;

    this.turns = 0;
    this.inputTokens = 0;
    this.cachedTokens = 0;
    this.outputTokens = 0;
    this.spentUsd = 0;
  }

  recordUsage({ input_tokens = 0, output_tokens = 0, cache_read_tokens = 0 } = {}) {
    const inp = Math.max(0, Number(input_tokens) || 0);
    const cached = Math.min(inp, Math.max(0, Number(cache_read_tokens) || 0));
    const uncached = Math.max(0, inp - cached);
    const out = Math.max(0, Number(output_tokens) || 0);

    const deltaUsd =
      (uncached / 1_000_000) * this.spec.inputPer1M +
      (cached / 1_000_000) * this.spec.cachedPer1M +
      (out / 1_000_000) * this.spec.outputPer1M;

    this.turns += 1;
    this.inputTokens += inp;
    this.cachedTokens += cached;
    this.outputTokens += out;
    this.spentUsd = Number((this.spentUsd + deltaUsd).toFixed(6));
    return this.snapshot();
  }

  state() {
    if (this.spentUsd >= this.hardBudgetUsd || this.turns >= this.maxTurns) {
      return "CIRCUIT_OPEN";
    }
    if (this.spentUsd >= this.softBudgetUsd || this.turns >= Math.floor(this.maxTurns * 0.8)) {
      return "CONVERGE";
    }
    return "EXPLORE";
  }

  policy(secondsLeft = null) {
    const st = this.state();
    const timeCritical = secondsLeft !== null && secondsLeft < 300;
    if (st === "CIRCUIT_OPEN" || timeCritical) {
      return {
        state: "CIRCUIT_OPEN",
        allowTools: false,
        toolChoice: "none",
        reasoningEffort: "low",
        maxCompletionTokens: 4096,
        directive: "BUDGET_OR_TIME_CIRCUIT_OPEN: Do not call further tools. Preserve written deliverables and emit concise engineering verification summary."
      };
    }
    if (st === "CONVERGE") {
      return {
        state: "CONVERGE",
        allowTools: true,
        toolChoice: "auto",
        reasoningEffort: "medium",
        maxCompletionTokens: 12288,
        directive: "BUDGET_CONVERGE_ZONE: Freeze exploratory searches. Run deterministic hard-constraint verification on deliverables and finalize."
      };
    }
    return {
      state: "EXPLORE",
      allowTools: true,
      toolChoice: "auto",
      reasoningEffort: this.spec.supportsMaxEffort ? "max" : "high",
      maxCompletionTokens: 28672,
      directive: null
    };
  }

  snapshot() {
    return {
      state: this.state(),
      turns: this.turns,
      inputTokens: this.inputTokens,
      cachedTokens: this.cachedTokens,
      outputTokens: this.outputTokens,
      spentUsd: this.spentUsd,
      remainingHardUsd: Number(Math.max(0, this.hardBudgetUsd - this.spentUsd).toFixed(6)),
      cacheHitRatio: this.inputTokens > 0 ? Number((this.cachedTokens / this.inputTokens).toFixed(4)) : 0
    };
  }
}

// Official PLE Constraint-Objective Formula (docs/rules.md):
// s = 0.4 * p + 0.6 * G * O'
// where p in [0,1] = fraction of constraints met,
// G = 1 iff ALL hard safety & feasibility constraints pass (0 otherwise, capping score at 0.4!),
// O' = clip((O - O_naive) / (1 - O_naive), 0, 1).
export function computePleItemScore({ constraintsMetFraction = 0, allHardConstraintsMet = false, objective = 0, naiveBaseline = 0 }) {
  const p = Math.min(1, Math.max(0, Number(constraintsMetFraction) || 0));
  const G = allHardConstraintsMet ? 1 : 0;
  const denom = 1 - naiveBaseline;
  const oPrime = denom <= 0 ? 0 : Math.min(1, Math.max(0, (objective - naiveBaseline) / denom));
  return Number((0.4 * p + 0.6 * G * oPrime).toFixed(6));
}

// Deterministic physical-engineering deliverable verifier to protect G = 1 before final done message
export function verifyEngineeringDeliverables({
  expectedPaths = [],
  filesMap = {},
  metrics = {}
} = {}) {
  const issues = [];

  for (const reqPath of expectedPaths) {
    const content = filesMap[reqPath];
    if (typeof content !== "string" || content.trim().length === 0) {
      issues.push({ code: "MISSING_OR_EMPTY_DELIVERABLE", path: reqPath, hardConstraint: true });
      continue;
    }
    // Check NaN / Infinity numerical blowups in generated calculation tables, JSON, CSV, or Python scripts
    if (/(^|[^A-Za-z])(NaN|Infinity|-Infinity)([^A-Za-z]|$)/.test(content)) {
      issues.push({ code: "NON_FINITE_NUMERICAL_VALUE", path: reqPath, hardConstraint: true });
    }
    if (reqPath.endsWith(".json")) {
      try {
        JSON.parse(content);
      } catch (e) {
        issues.push({ code: "INVALID_JSON_SYNTAX", path: reqPath, detail: e.message, hardConstraint: true });
      }
    }
  }

  // Physical safety & conservation invariants when structured engineering telemetry is supplied
  if (metrics.safetyFactor !== undefined && Number(metrics.safetyFactor) < (metrics.minSafetyFactor ?? 1.0)) {
    issues.push({
      code: "SAFETY_FACTOR_VIOLATION",
      detail: `safetyFactor ${metrics.safetyFactor} < required ${metrics.minSafetyFactor ?? 1.0}`,
      hardConstraint: true
    });
  }
  if (metrics.energyBalanceResidualPct !== undefined && Math.abs(Number(metrics.energyBalanceResidualPct)) > (metrics.maxResidualPct ?? 1.5)) {
    issues.push({
      code: "CONSERVATION_RESIDUAL_EXCEEDED",
      detail: `residual ${metrics.energyBalanceResidualPct}% exceeds tolerance ${metrics.maxResidualPct ?? 1.5}%`,
      hardConstraint: true
    });
  }
  if (metrics.voltageDropPct !== undefined && Number(metrics.voltageDropPct) > (metrics.maxVoltageDropPct ?? 5.0)) {
    issues.push({
      code: "FEEDER_VOLTAGE_DROP_EXCEEDED",
      detail: `voltage drop ${metrics.voltageDropPct}% > NEC/code limit ${metrics.maxVoltageDropPct ?? 5.0}%`,
      hardConstraint: true
    });
  }
  if (metrics.clashCount !== undefined && Number(metrics.clashCount) > 0) {
    issues.push({
      code: "GEOMETRIC_MEP_CLASH_DETECTED",
      detail: `${metrics.clashCount} physical clashes remaining`,
      hardConstraint: true
    });
  }

  const hardFailures = issues.filter(i => i.hardConstraint);
  return {
    passed: hardFailures.length === 0,
    hardGateG: hardFailures.length === 0 ? 1 : 0,
    issueCount: issues.length,
    issues
  };
}

// Stage 2 Performance-Cost Pareto Frontier (Kaggle PLE Official Rules: minimum score >= 0.138)
export function computeParetoFrontier(systems = [], minQualifyingScore = 0.138) {
  const qualified = systems
    .filter(s => Number(s.meanScore) >= minQualifyingScore && Number(s.costPerTaskUsd) >= 0)
    .map(s => ({
      ...s,
      meanScore: Number(s.meanScore),
      costPerTaskUsd: Number(s.costPerTaskUsd),
      scorePerDollar: Number((Number(s.meanScore) / Math.max(0.01, Number(s.costPerTaskUsd))).toFixed(4))
    }))
    .sort((a, b) => a.costPerTaskUsd - b.costPerTaskUsd || b.meanScore - a.meanScore);

  const frontier = [];
  let bestScoreSoFar = -Infinity;
  for (const sys of qualified) {
    if (sys.meanScore > bestScoreSoFar) {
      frontier.push({ ...sys, onParetoFrontier: true });
      bestScoreSoFar = sys.meanScore;
    }
  }
  const frontierIds = new Set(frontier.map(f => f.id));
  return {
    minQualifyingScore,
    totalEvaluated: systems.length,
    qualifiedCount: qualified.length,
    frontier,
    annotated: systems.map(s => ({
      ...s,
      qualifiesStage2: Number(s.meanScore) >= minQualifyingScore,
      onParetoFrontier: frontierIds.has(s.id)
    }))
  };
}

// Harbor protocol tool argument sanitizer (prevents evaluator malformed-frame & HTTP 400 penalties)
export function sanitizeHarborString(args, fieldName) {
  const raw = args?.[fieldName];
  if (typeof raw !== "string") {
    throw new Error(`${fieldName} must be a string`);
  }
  // Strip NUL bytes and replace unpaired UTF-16 surrogates cleanly
  const cleaned = raw.replace(/\0/g, "").toWellFormed().trim();
  if (cleaned.length === 0) {
    throw new Error(`${fieldName} must be non-empty text`);
  }
  return cleaned;
}
