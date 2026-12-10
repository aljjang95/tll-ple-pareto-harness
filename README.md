# tll-ple-pareto-harness

[![Live Interactive Demo](https://img.shields.io/badge/Live_Demo-HTTP_200-0b7a4b)](https://aljjang95.github.io/tll-ple-pareto-harness/)
[![1080p Demo Video](https://img.shields.io/badge/1080p_Demo_Video-MP4_Direct-0f62fe)](https://media.tllhouse.com/wave11-511k-20261210/PLE_Pareto_Harness_Demo_1080p.mp4)
[![License: MIT](https://img.shields.io/badge/License-MIT-141414)](LICENSE)

![Cover Preview](https://media.tllhouse.com/wave11-511k-20261210/ple_pareto_cover_1200x800.png)

- **Live Interactive Dashboard**: https://aljjang95.github.io/tll-ple-pareto-harness/
- **1080p Narrated Walkthrough Video (MP4)**: https://media.tllhouse.com/wave11-511k-20261210/PLE_Pareto_Harness_Demo_1080p.mp4
- **High-Key 1200x800 Cover**: https://media.tllhouse.com/wave11-511k-20261210/ple_pareto_cover_1200x800.png

Open-source (`MIT License`) **Performance-Cost Pareto Frontier Agent Harness** for **[Physical-Engineering's Last Exam (PLE)](https://www.kaggle.com/competitions/physical-engineerings-last-exam)** (`google-research/ple`), combining a **3-State Token Budget Circuit Breaker** with a **Deterministic Hard-Constraint (`G=1`) Physical-Engineering Verifier Loop**.

- **Interactive Pareto Benchmark Dashboard**: https://aljjang95.github.io/tll-ple-pareto-harness/
- **License**: MIT (`LICENSE`)

## Why Pareto + Hard-Constraint (`G=1`) Verification Matters in PLE

1. **The `G=1` Hard-Constraint Score Cliff (`s = 0.4p + 0.6GO'`)**:
   In PLE constraint-objective grading across Structural, Civil, Electrical, and Mechanical tasks, breaking **even a single hard safety, code-compliance, or clash constraint** drops `G` from `1` to `0`, immediately capping the deliverable score at `<= 0.400` regardless of objective optimality `O'`. `verifyEngineeringDeliverables()` intercepts premature exits, checks finite numerical integrity (`NaN`/`Infinity`), JSON/script syntax, safety factors, feeder voltage drops, conservation residuals, and geometric clash counts, and triggers up to `MAX_VERIFY_REPAIRS` targeted repair turns before sending Harbor `done`.
2. **Stage-2 Performance-Cost Pareto Frontier (`mean score >= 0.138` vs `$/task`)**:
   On a single frontier model (e.g., `google-cloud/gemini-4-neon`), naive harnesses vary by more than `2.2x` in per-task spend (`$8.78` to `$19.89`). `TokenBudgetCircuitBreaker` tracks uncached input, cached prefix reads, and output token spend in real time, downshifting reasoning effort in the `CONVERGE` zone (`BUDGET_SOFT_USD`) and cleanly preserving container deliverables via `tool_choice: "none"` at `CIRCUIT_OPEN` (`BUDGET_HARD_USD`) with zero `HTTP 400` or `6h` timeout penalties.

## Quick Verification

```bash
node --test test/pareto-harness.test.mjs
```

## Harbor Submission Structure (`google-research/ple` Compatible)

- `submission.yaml`: Declares `model_api: google-cloud/gemini-4-neon`, `serve: node {src}/serve.mjs`, and non-secret budget thresholds.
- `serve.mjs`: Speaks the PLE Harbor WebSocket protocol (`task` -> `exec` / `read_file` / `write_file` / `usage` / `log` -> `done`) with parallel `read_file` batching (up to 8 concurrent requests) and NUL/surrogate frame sanitization.
- `src/pareto-core.mjs`: Zero-dependency ESM core (`TokenBudgetCircuitBreaker`, `computePleItemScore`, `verifyEngineeringDeliverables`, `computeParetoFrontier`, `sanitizeHarborString`).
