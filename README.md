# tll-ple-pareto-harness (v2.0)

[![Live Interactive Demo](https://img.shields.io/badge/Live_Demo-HTTP_200-0b7a4b)](https://aljjang95.github.io/tll-ple-pareto-harness/)
[![License: MIT](https://img.shields.io/badge/License-MIT-141414)](LICENSE)

Open-source (`MIT License`) **3-Role Streaming Physical-Engineering Agent Harness** for **[Physical-Engineering's Last Exam (PLE)](https://www.kaggle.com/competitions/physical-engineerings-last-exam)** (`google-research/ple`).

## Core Architecture (v2.0)

1. **3-Role Physical-Engineering Separation (`Chief Planner -> Principal Builder -> Independent Peer Verifier`)**:
   - **Chief Planner** (`<= 5` read-only turns, `<= 10%` time budget) inventories project drawings, specifications, spreadsheets, CAD/IFC schemas, dual-path deliverables, and local MCP world servers before any file mutation.
   - **Principal Builder** executes Python numerical solvers in `bash` and writes real binary/CAD deliverables (`.ifc`, `.zip`, `.xlsx`, `.docx`, `.pdf`, `.py`) plus MCP world state updates.
   - **Independent Licensed Peer Verifier** (`Builder != Verifier`) starts in a fresh context window with read-only tools (`bash`, `read_file`, `mcp_find`) to recompute governing equations and audit code/rubric compliance.
2. **Container-Wide `0`-Token Deterministic `G=1` Deliverable Gate**:
   - In PLE constraint-objective grading (`s = 0.4p + 0.6GO'`), breaking a single hard safety, code, clash, or ampacity constraint drops `G` from `1` to `0` (capping item score at `0.40`).
   - Before spending verifier tokens, `audit_container_deliverables()` inspects all container deliverables created or modified since `/tmp/.ple_t0`—checking `.zip` archive integrity, `.xlsx` zero formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`), `.docx` OOXML body & zero placeholders, `.ifc` `ISO-10303-21` framing & finite coordinates, `.py` AST syntax, and `.json` finite numbers.
3. **True SSE Streaming + Prompt-Cache Optimization + 3-State Token Budget Circuit Breaker**:
   - Streams completions with `1800s` egress-aligned idle windows, automatic `StreamCut` recovery, Gemini `thought_signature` preservation, Claude `thinking_blocks` signature filtering, explicit Claude `cache_control` breakpoints, and `EXPLORE -> CONVERGE -> CIRCUIT_OPEN` Pareto cost control.

## Verification

```bash
python3 -W error tests/test_ple_v2_suite.py
uv run python -m kit validate .
```

## v2.1 Required-Deliverable Extraction & Zero-Token G=1 Invariant Gate

Physical-engineering benchmark tasks frequently mandate exact multi-file output trees (e.g., `output/submission.zip`, `calc_sheet.xlsx`, `model.ifc`, and `report.docx`). In v2.1:

1. **Prompt Deliverable Contract Extraction (`extract_required_deliverables`)**:
   - Deterministic regex & path-token parser scans the engineering problem specification at turn 0 to lock every required relative output path before planning starts.
   - Enforces a first-pass complete deliverable checkpoint within the Principal Builder's initial 8 turns so iterative refinement never risks timeout truncation without a valid artifact on disk.
2. **Hard `MISSING_REQUIRED_DELIVERABLE` Blocker**:
   - `audit_container_deliverables()` cross-checks disk state against the extracted contract and blocks completion if any required deliverable is missing, zero-byte, contains spreadsheet formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`), invalid IFC `ISO-10303-21` headers, or non-finite JSON numerics.

| Subsystem | Role Window | Key Reliability Mechanism |
| :--- | :--- | :--- |
| `Chief Planner` | `<= 5` read-only turns | Maps CAD/IFC inputs, governing codes, MCP world tools, and deliverable paths |
| `Principal Builder` | Iterative solver execution | SymPy/NumPy/SciPy numerical verification + binary OOXML/IFC/ZIP synthesis |
| `Container G=1 Gate` | `0` LLM tokens | Deterministic format, formula-error, AST syntax, and required-path audit |
| `Independent Verifier` | Fresh read-only context | Independent governing-equation check (`Builder != Verifier`) |
| `Pareto Budget Governor` | Continuous SSE stream | `EXPLORE -> CONVERGE -> CIRCUIT_OPEN` cost & latency frontier control |
