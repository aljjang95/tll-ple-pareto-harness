# tll-ple-pareto-harness (v3.0 — APEX Universe-Lane Supervisor Harness)

[![Live Interactive Demo](https://img.shields.io/badge/Live_Demo-HTTP_200-0b7a4b)](https://aljjang95.github.io/tll-ple-pareto-harness/)
[![License: MIT](https://img.shields.io/badge/License-MIT-141414)](LICENSE)

Open-source (`MIT License`) **APEX Universe-Lane Supervisor Physical-Engineering Agent Harness** for **[Physical-Engineering's Last Exam (PLE)](https://ple-bench.com)** (`google-research/ple`), targeting `google-cloud/claude-opus-5-5` across all 29 public dev tasks and 56 hidden test tasks.

## Core Architecture (v3.0 — APEX Coarse-Lane & Universe Supervisor)

1. **APEX 3-Lane Engineering Contract (`Chief Planner -> Principal Builder -> Universe Supervisor`)**:
   - **Chief Planner** (`<= 5` read-only turns, `<= 10%` time budget) inventories project drawings, specifications, spreadsheets, CAD/IFC schemas, dual-path deliverables, and local MCP world servers, emitting a dense **APEX 3-Lane Engineering Contract** while discarding raw file dumps so downstream lanes run unpolluted.
   - **Principal Builder** executes Python numerical solvers (`SymPy`, `NumPy`, `SciPy`) in `bash` and writes real binary/CAD deliverables (`.ifc`, `.zip`, `.xlsx`, `.docx`, `.pdf`, `.py`, `.json`) plus MCP world state updates, enforcing a complete first-pass deliverable checkpoint within its initial 8 turns.
   - **Independent Licensed Peer Verifier** (`Builder != Verifier`) starts in a fresh context window with read-only tools (`bash`, `read_file`, `mcp_find`) to recompute governing equations and audit code/rubric compliance independently.
2. **Universe Supervisor Watchdogs & Isolated Clean-Context Scoped Repair Lane**:
   - **Missing-Deliverable & Transitional-Chatter Watchdogs (`missing_required_deliverables` + `is_transitional_chatter`)**: Blocks premature sign-offs or mid-task status notes (`"Now the DXFs and IFC."`, `"Next, I will..."`) whenever required deliverables extracted at turn 0 (`extract_required_deliverables`) are missing or empty on disk.
   - **Isolated Scoped Repair Lane (`SCOPED_REPAIR_SYSTEM`)**: Whenever `G = 1` deterministic checks or Peer Verifier catch defects after builder context exceeds `28,000` tokens, the Universe Supervisor spawns a clean-context Scoped Repair Lane carrying only the original specification, APEX Lane Contract, concise summary, and exact defect list—eliminating exploration context tax while reusing valid solver scripts on disk.
   - **Bounded Emergency Packaging Reserve (`unlock_supervisor_reserve`)**: If the primary token circuit breaker opens while a deliverable defect remains repairable, the Universe Supervisor unlocks a strictly bounded emergency reserve (`+$4.50`, `+12` turns) dedicated solely to deterministic `G = 1` packaging and verification.
3. **Container-Wide `0`-Token Deterministic `G = 1` Deliverable Gate**:
   - In PLE constraint-objective grading (`s = 0.4p + 0.6GO'`), breaking a single hard safety, code, clash, or ampacity constraint drops `G` from `1` to `0` (capping item score at `0.40`).
   - Before spending verifier tokens, `audit_container_deliverables()` inspects all container deliverables created or modified since `/tmp/.ple_t0`—checking `.zip` archive integrity & zero empty members, `.xlsx` zero formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`), `.docx` OOXML body & zero placeholders, `.ifc` `ISO-10303-21` framing & finite coordinates, `.py` AST syntax, and `.json` finite numbers.
4. **True SSE Streaming + Multi-Breakpoint Prompt Caching + 3-State Pareto Budget Governor**:
   - Streams completions with `1800s` egress-aligned idle windows, automatic `StreamCut` recovery, Gemini `thought_signature` preservation, Claude `thinking_blocks` signature filtering, explicit Claude `cache_control` breakpoints, and `EXPLORE -> CONVERGE -> CIRCUIT_OPEN` Pareto cost control.

| Subsystem | Role Window | Key Reliability Mechanism |
| :--- | :--- | :--- |
| `Chief Planner` | `<= 5` read-only turns | Emits unpolluted APEX 3-Lane Contract (CAD/IFC inputs, codes, MCP tools, deliverable paths) |
| `Principal Builder` | Iterative solver execution | SymPy/NumPy/SciPy numerical verification + binary OOXML/IFC/ZIP synthesis |
| `Supervisor Watchdog` | `0` LLM tokens | Blocks premature sign-off on missing deliverables or transitional mid-task chatter |
| `Container G=1 Gate` | `0` LLM tokens | Deterministic format, formula-error, AST syntax, finite-JSON, and required-path audit |
| `Scoped Repair Lane` | `<= 14` clean-context turns | Zero-pollution isolated defect repair + bounded `$4.50` packaging reserve |
| `Independent Verifier` | Fresh read-only context | Independent governing-equation & rubric audit (`Builder != Verifier`) |

## Verification

```bash
uv run --with-requirements requirements.txt --with aiohttp python -W error tests/test_ple_v2_suite.py
uv run python -m kit validate .
uv run python -m kit check .
```
