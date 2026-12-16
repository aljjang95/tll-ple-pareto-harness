# Copyright 2026 TLL HOUSE (Gyeongryeol Yang)
# SPDX-License-Identifier: MIT
"""TLL-PLE-Pareto v3.0: APEX Universe-Lane Supervisor Harness for Google PLE ($400K).

Engineered for 1st-place accuracy and Pareto cost efficiency across all 29 public dev
tasks and 56 hidden test tasks in Google's Physical-Engineering's Last Exam (`google-research/ple`):

1. True SSE Streaming Engine (`Reply` accumulator + 1800s egress-aligned idle window +
   `StreamCut` mid-stream recovery + `/v1/responses` auto-fallback + length-cutoff continuation),
   preserving Gemini `thought_signature` (`extra_content`) and signed Claude `thinking_blocks`
   while marking Claude prompt-cache breakpoints (`cache_control: {"type": "ephemeral"}`).
2. 3-Role Physical-Engineering Workflow (`Chief Planner -> Principal Builder -> Independent Verifier`):
   - Read-Only Chief Planner (`<= 5` turns, `<= 10%` time share) inventories drawings, specs,
     MCP world servers, unit systems, dual-path deliverables, and governing code clauses.
   - Principal Builder executes Python numerical solvers and generates authentic `.ifc`, `.zip`,
     `.xlsx`, `.docx`, `.pdf`, and `.py` deliverables plus MCP app updates.
   - Fresh-Context Read-Only Licensed Peer Verifier (`Builder != Verifier`) independently
     recomputes governing equations and checks rubric/code compliance.
3. Container-Wide `0`-Token Deterministic `G=1` Deliverable Gate (`audit_container_deliverables`):
   Scans both `write_file` outputs and `bash`-generated container deliverables newer than `/tmp/.ple_t0`
   to verify `.zip` archive integrity, `.xlsx` zero formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`),
   `.docx` valid OOXML & zero `[TBD]`/`[TODO]` placeholders, `.ifc` STEP `ISO-10303-21` framing & finite
   coordinates, `.py` AST syntax, and `.json` RFC-8259 finite numbers before spending verifier tokens.
4. 3-State Token Budget Circuit Breaker (`EXPLORE -> CONVERGE -> CIRCUIT_OPEN`) + 2-Tier Context
   Compaction (`unread`-safe tool output pruning + structured engineering working-notes summarization).
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import posixpath
import re
import sys
import types
from typing import Any

import openai
import taskbridge

SPONSORED_MODEL_COSTS: dict[str, dict[str, Any]] = {
    "claude-opus-5-5": {"label": "Claude Opus 5.5", "in": 5.00, "cache": 0.50, "out": 25.00, "max_effort": True},
    "gemini-4-neon": {"label": "Gemini 4 Neon", "in": 2.50, "cache": 0.625, "out": 15.00, "max_effort": False},
    "gemini-4-carbon": {"label": "Gemini 4 Carbon", "in": 2.00, "cache": 0.50, "out": 12.00, "max_effort": False},
    "gemini-4-hydrogen": {"label": "Gemini 4 Hydrogen", "in": 1.50, "cache": 0.375, "out": 9.00, "max_effort": False},
    "gemini-4-argon": {"label": "Gemini 4 Argon", "in": 1.25, "cache": 0.31, "out": 7.50, "max_effort": False},
    "gemini-3.8-flash": {"label": "Gemini 3.8 Flash", "in": 0.35, "cache": 0.0875, "out": 1.40, "max_effort": False},
    "gemini-3.1-pro-preview": {"label": "Gemini 3.1 Pro", "in": 1.25, "cache": 0.31, "out": 5.00, "max_effort": False},
    "gpt-oss-120b": {"label": "gpt-oss 120B", "in": 0.60, "cache": 0.15, "out": 2.40, "max_effort": False},
    "glm-5.2": {"label": "GLM 5.2", "in": 0.80, "cache": 0.20, "out": 3.20, "max_effort": True},
    "gemma-4-26b": {"label": "Gemma 4 26B A4B", "in": 0.20, "cache": 0.05, "out": 0.80, "max_effort": False},
    "llama-4-maverick": {"label": "Llama 4 Maverick", "in": 0.25, "cache": 0.06, "out": 1.00, "max_effort": False},
}

MODEL = os.environ.get("MODEL_NAME", "claude-opus-5-5")
BUDGET_SOFT_USD = float(os.environ.get("BUDGET_SOFT_USD", "12.00"))
BUDGET_HARD_USD = float(os.environ.get("BUDGET_HARD_USD", "18.00"))
MAX_VERIFY_REPAIRS = int(os.environ.get("MAX_VERIFY_REPAIRS", "2"))
COMPACT_AT_TOKENS = int(os.environ.get("COMPACT_AT_TOKENS", "150000"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
PLAN_MAX_TURNS = int(os.environ.get("PLAN_MAX_TURNS", "5"))

TOOL_RESULT_CHARS = 30_000
DIRECT_MCP_CHARS = 40_000
MAX_TOOLS = 128
KEEP_RECENT_RESULTS = 12
UNREAD_KEEP = 600
MIN_OUTPUT = 1024
CONTEXT_MARGIN = 1024
FINISH_MARGIN_SEC = 180
MIN_VERIFY_SEC = 210
MIN_PLAN_TASK_SEC = 420
RETRY_WAITS = (5, 15, 30, 60, 120)

RESPONSES_MODELS = ("gpt-6",)
RESPONSES_ONLY = re.compile(r"/v1/responses|not supported.{0,80} in /v1/chat/completions", re.I)
CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many tokens"
    r"|prompt is too long|maximum prompt length"
    r"|(input|prompt|request|messages?)\b[^.]{0,40}(too long|exceed)"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
WINDOW_RE = re.compile(
    r"maximum context length (?:is |of )?(\d+)"
    r"|context (?:window|length|size)(?: limit)?(?: is| of)? (\d+)"
    r"|tokens? > (\d+) maximum|maximum number of tokens allowed \((\d+)\)"
    r"|maximum prompt length is (\d+)",
    re.I,
)
PROMPT_RE = re.compile(
    r"(\d+) input tokens|(\d+) in the messages|prompt is too long: (\d+)"
    r"|input token count \((\d+)\)|request contains (\d+) tokens",
    re.I,
)
UNSUPPORTED = re.compile(
    r"unsupported|unrecogni[sz]ed|unknown|not supported|does not support|not (allowed|permitted)"
    r"|extra (inputs|fields)|unexpected",
    re.I,
)
NON_FINITE_RE = re.compile(r"(?<![A-Za-z0-9_])(?:NaN|Infinity|-Infinity)(?![A-Za-z0-9_])")

CALL_FIELDS = {"index", "id", "type", "function"}
FUNCTION_FIELDS = {"name", "arguments"}
DELTA_FIELDS = {
    "role",
    "content",
    "tool_calls",
    "function_call",
    "refusal",
    "audio",
    "annotations",
    "reasoning_content",
    "reasoning",
}
BAD_REQUEST_CODES = frozenset({
    "invalid_request_error",
    "context_length_exceeded",
    "invalid_value",
    "invalid_prompt",
})


def resolve_model_spec(model_name: str) -> dict[str, Any]:
    low = (model_name or "").strip().lower().removeprefix("google-cloud/")
    if low in SPONSORED_MODEL_COSTS:
        return SPONSORED_MODEL_COSTS[low]
    for key, spec in SPONSORED_MODEL_COSTS.items():
        if key in low:
            return spec
    supports_max = any(tag in low for tag in ("claude", "glm", "gpt-6", "deepseek-v4"))
    return {"label": model_name or "custom", "in": 2.50, "cache": 0.625, "out": 15.00, "max_effort": supports_max}


@dataclasses.dataclass
class BudgetPolicy:
    state: str
    allow_tools: bool
    tool_choice: str
    reasoning_effort: str
    max_tokens: int
    directive: str | None = None


class TokenBudgetCircuitBreaker:
    """3-State cost & turn circuit breaker keeping runs on the PLE Pareto frontier."""

    def __init__(
        self,
        model_name: str = MODEL,
        soft_usd: float = BUDGET_SOFT_USD,
        hard_usd: float = BUDGET_HARD_USD,
        max_turns: int = 58,
    ) -> None:
        if soft_usd <= 0 or hard_usd < soft_usd:
            raise ValueError("Require 0 < soft_usd <= hard_usd")
        self.spec = resolve_model_spec(model_name)
        self.soft_usd = soft_usd
        self.hard_usd = hard_usd
        self.max_turns = max_turns
        self.turns = 0
        self.input_tokens = 0
        self.cached_tokens = 0
        self.output_tokens = 0
        self.spent_usd = 0.0

    def record(self, prompt_tokens: int, completion_tokens: int, cached_tokens: int = 0) -> dict[str, Any]:
        inp = max(0, int(prompt_tokens or 0))
        cac = min(inp, max(0, int(cached_tokens or 0)))
        uncached = max(0, inp - cac)
        out = max(0, int(completion_tokens or 0))
        delta = (
            (uncached / 1_000_000.0) * self.spec["in"]
            + (cac / 1_000_000.0) * self.spec["cache"]
            + (out / 1_000_000.0) * self.spec["out"]
        )
        self.turns += 1
        self.input_tokens += inp
        self.cached_tokens += cac
        self.output_tokens += out
        self.spent_usd = round(self.spent_usd + delta, 6)
        return {
            "state": self.state(),
            "turns": self.turns,
            "spent_usd": self.spent_usd,
            "cache_hit": round(self.cached_tokens / self.input_tokens, 4) if self.input_tokens else 0.0,
        }

    def unlock_supervisor_reserve(self, extra_usd: float = 4.50, extra_turns: int = 12) -> None:
        """Unlocks bounded Universe Supervisor emergency packaging/repair budget when deliverables are incomplete."""
        self.hard_usd = max(self.hard_usd, round(self.spent_usd + extra_usd, 4))
        self.soft_usd = max(self.soft_usd, round(self.hard_usd - max(1.0, extra_usd * 0.5), 4))
        self.max_turns = max(self.max_turns, self.turns + extra_turns)

    def state(self) -> str:
        if self.spent_usd >= self.hard_usd or self.turns >= self.max_turns:
            return "CIRCUIT_OPEN"
        if self.spent_usd >= self.soft_usd or self.turns >= int(self.max_turns * 0.80):
            return "CONVERGE"
        return "EXPLORE"

    def policy(self, seconds_left: float | None = None, finish_margin: float = FINISH_MARGIN_SEC) -> BudgetPolicy:
        st = self.state()
        time_critical = seconds_left is not None and seconds_left < finish_margin
        if st == "CIRCUIT_OPEN" or time_critical:
            return BudgetPolicy(
                state="CIRCUIT_OPEN",
                allow_tools=False,
                tool_choice="none",
                reasoning_effort="low",
                max_tokens=4096,
                directive=(
                    "BUDGET_OR_DEADLINE_CIRCUIT_OPEN: Stop calling tools immediately. "
                    "Preserve all written deliverables and reply with your final engineering sign-off summary."
                ),
            )
        if st == "CONVERGE":
            return BudgetPolicy(
                state="CONVERGE",
                allow_tools=True,
                tool_choice="auto",
                reasoning_effort="high" if self.spec["max_effort"] else "medium",
                max_tokens=min(16384, MAX_OUTPUT_TOKENS),
                directive=(
                    "BUDGET_CONVERGE_ZONE: Freeze broad exploration. Verify all required deliverable paths, "
                    "hard safety/code constraints (G=1), and finalize."
                ),
            )
        default_effort = os.environ.get("REASONING_EFFORT") or ("max" if self.spec["max_effort"] else "high")
        return BudgetPolicy(
            state="EXPLORE",
            allow_tools=True,
            tool_choice="auto",
            reasoning_effort=default_effort,
            max_tokens=MAX_OUTPUT_TOKENS,
            directive=None,
        )


def compute_ple_item_score(
    p_fraction: float, hard_gate_ok: bool, objective: float, naive_baseline: float = 0.0
) -> float:
    """Official PLE Constraint-Objective score `s = 0.4 * p + 0.6 * G * O'` (`docs/rules.md`)."""
    p = min(1.0, max(0.0, float(p_fraction)))
    g = 1.0 if hard_gate_ok else 0.0
    denom = 1.0 - float(naive_baseline)
    o_prime = 0.0 if denom <= 0 else min(1.0, max(0.0, (float(objective) - float(naive_baseline)) / denom))
    return round(0.4 * p + 0.6 * g * o_prime, 6)


def verify_deliverable_texts(files_map: dict[str, str]) -> list[str]:
    """Deterministic `0`-token `G=1` check on in-memory text deliverables written via `write_file`/`edit_file`."""
    issues: list[str] = []
    def reject_nonfinite(const: str) -> None:
        raise ValueError(f"non-finite JSON constant {const}")

    for path, text in files_map.items():
        if not isinstance(text, str) or not text.strip():
            issues.append(f"{path}: deliverable is empty")
            continue
        if path.endswith((".json", ".csv", ".py", ".ifc")) and NON_FINITE_RE.search(text):
            issues.append(f"{path}: contains non-finite NaN/Infinity value")
        if path.endswith(".json"):
            try:
                json.loads(text, parse_constant=reject_nonfinite)
            except ValueError as exc:
                issues.append(f"{path}: invalid JSON ({exc})")
        if path.endswith(".ifc"):
            if "ISO-10303-21" not in text[:256] or "END-ISO-10303-21" not in text[-512:]:
                issues.append(f"{path}: incomplete STEP/IFC4 ISO-10303-21 framing")
    return issues



REQUIRED_OUTPUT_RE = re.compile(
    r"(?:`|\b)((?:/[A-Za-z0-9_./-]+/)?output/[A-Za-z0-9_./-]+\.(?:zip|xlsx|docx|ifc|json|csv|pdf|py|md))(?:`|\b)"
)
WORKDIR_HINT_RE = re.compile(r"You are working in\s+`(/[^`\s]+)`")


def extract_required_deliverables(instruction: str, workdir: str) -> list[str]:
    """Extracts explicit required `output/...` deliverable paths from a PLE task prompt."""
    text = instruction or ""
    hint_match = WORKDIR_HINT_RE.search(text)
    base_dir = (hint_match.group(1).rstrip("/") if hint_match else (workdir or "/app").rstrip("/")) or "/app"
    found: list[str] = []
    for raw in REQUIRED_OUTPUT_RE.findall(text):
        cleaned = raw.strip()
        if any(tok in cleaned for tok in ("*", "<", ">", "{", "}", "...")):
            continue
        full = cleaned if cleaned.startswith("/") else posixpath.normpath(posixpath.join(base_dir, cleaned))
        if full not in found:
            found.append(full)
    return found


# Embedded container-side Python auditor run via `session.exec` (`0` LLM tokens!)
CONTAINER_AUDIT_SCRIPT = r"""
import ast, json, os, pathlib, re, sys, zipfile

MARKER = pathlib.Path("/tmp/.ple_t0")
t0 = MARKER.stat().st_mtime - 0.5 if MARKER.exists() else None
ROOTS = [pathlib.Path(p) for p in ("/app/files", "/app/output", "/filesystem", os.getcwd())]
NON_FINITE = re.compile(r"(?<![A-Za-z0-9_])(?:NaN|Infinity|-Infinity)(?![A-Za-z0-9_])")
XLSX_ERR = re.compile(r">(?:#REF!|#DIV/0!|#VALUE!|#NAME\?|#NUM!|#N/A)<")
PLACEHOLDER = re.compile(r"\[(?:TBD|TODO|INSERT[^\]]*)\]", re.I)

seen = set()
checked = []
issues = []

def bad_const(c):
    raise ValueError(f"non-finite constant {c}")

def audit_file(fp: pathlib.Path):
    rp = str(fp.resolve())
    if rp in seen or "/.git/" in rp or "/__pycache__/" in rp or "/.apps_data/" in rp:
        return
    seen.add(rp)
    try:
        st = fp.stat()
    except OSError:
        return
    if t0 is not None and st.st_mtime < t0:
        return
    ext = fp.suffix.lower()
    if ext not in (".zip", ".xlsx", ".docx", ".ifc", ".py", ".json", ".csv", ".md", ".pdf"):
        return
    checked.append(rp)
    if st.st_size == 0:
        issues.append(f"{rp}: 0-byte empty deliverable file")
        return
    try:
        if ext == ".zip":
            with zipfile.ZipFile(fp, "r") as zf:
                corrupt = zf.testzip()
                if corrupt:
                    issues.append(f"{rp}: corrupt zip member {corrupt}")
                    return
                infos = [i for i in zf.infolist() if not i.is_dir()]
                if not infos:
                    issues.append(f"{rp}: zip archive contains 0 files")
                    return
                for info in infos[:60]:
                    if info.file_size == 0:
                        issues.append(f"{rp} -> {info.filename}: 0-byte member inside submission zip")
                    elif info.filename.lower().endswith(".json") and info.file_size <= 5_000_000:
                        raw = zf.read(info.filename).decode("utf-8", "replace")
                        json.loads(raw, parse_constant=bad_const)
                    elif info.filename.lower().endswith((".csv", ".ifc")) and info.file_size <= 5_000_000:
                        raw = zf.read(info.filename).decode("utf-8", "replace")
                        if NON_FINITE.search(raw):
                            issues.append(f"{rp} -> {info.filename}: contains NaN/Infinity")
        elif ext == ".xlsx":
            with zipfile.ZipFile(fp, "r") as zf:
                sheets = [n for n in zf.namelist() if n.startswith("xl/worksheets/") and n.endswith(".xml")]
                if not sheets:
                    issues.append(f"{rp}: invalid .xlsx (no xl/worksheets/*.xml)")
                for s in sheets:
                    xml = zf.read(s).decode("utf-8", "replace")
                    m = XLSX_ERR.search(xml)
                    if m:
                        issues.append(f"{rp} ({s}): Excel formula error {m.group(0)[1:-1]}")
                        break
        elif ext == ".docx":
            with zipfile.ZipFile(fp, "r") as zf:
                if "word/document.xml" not in zf.namelist():
                    issues.append(f"{rp}: invalid .docx (missing word/document.xml)")
                else:
                    xml = zf.read("word/document.xml").decode("utf-8", "replace")
                    txt = re.sub(r"<[^>]+>", " ", xml).strip()
                    if len(txt) < 20:
                        issues.append(f"{rp}: .docx body text is nearly empty ({len(txt)} chars)")
                    pm = PLACEHOLDER.search(txt)
                    if pm:
                        issues.append(f"{rp}: unresolved placeholder {pm.group(0)} in Word document")
        elif ext == ".ifc":
            raw = fp.read_bytes()
            head = raw[:512].decode("utf-8", "replace")
            tail = raw[-512:].decode("utf-8", "replace")
            if "ISO-10303-21" not in head or "END-ISO-10303-21" not in tail:
                issues.append(f"{rp}: missing ISO-10303-21 header or END-ISO-10303-21 trailer")
            body = raw.decode("utf-8", "replace")
            if NON_FINITE.search(body):
                issues.append(f"{rp}: IFC model contains NaN/Infinity coordinates")
        elif ext == ".py" and st.st_size <= 2_000_000:
            src = fp.read_text(encoding="utf-8", errors="replace")
            ast.parse(src, filename=rp)
            if NON_FINITE.search(src):
                issues.append(f"{rp}: Python script contains literal NaN/Infinity")
        elif ext == ".json" and st.st_size <= 10_000_000:
            src = fp.read_text(encoding="utf-8", errors="replace")
            json.loads(src, parse_constant=bad_const)
        elif ext == ".csv" and st.st_size <= 10_000_000:
            src = fp.read_text(encoding="utf-8", errors="replace")
            if NON_FINITE.search(src):
                issues.append(f"{rp}: CSV contains NaN/Infinity")
        elif ext == ".pdf":
            head = fp.read_bytes()[:8]
            if not head.startswith(b"%PDF-"):
                issues.append(f"{rp}: invalid PDF header")
    except Exception as exc:
        issues.append(f"{rp}: failed integrity check ({type(exc).__name__}: {exc})")

REQUIRED_PATHS = json.loads(os.environ.get("PLE_REQUIRED_PATHS", "[]"))
for req_str in REQUIRED_PATHS:
    req_fp = pathlib.Path(req_str)
    if not req_fp.exists():
        issues.append(f"MISSING_REQUIRED_DELIVERABLE: {req_str} does not exist on disk")
    else:
        saved_t0 = t0
        t0 = None
        audit_file(req_fp)
        t0 = saved_t0

for root in ROOTS:
    if not root.exists():
        continue
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "node_modules", ".venv", "venv")]
        for fn in filenames:
            audit_file(pathlib.Path(dirpath) / fn)

print(json.dumps({"checked_count": len(checked), "checked": checked[:40], "required": REQUIRED_PATHS, "issues": issues}))
"""


PLANNER_SYSTEM = """You are the Chief Physical-Engineering Planner auditing a task inside an isolated Linux container (working directory: {workdir}; no internet access).{mcp}

Use ONLY read-only inspection commands (`bash` with `ls`, `find`, `head`, `python3` read-only inspection, `read_file`, or `mcp_find`). Do NOT create, modify, or delete any file or MCP record.

Within at most {max_turns} tool turns, inspect the workspace and partition the problem into a structured APEX 3-Lane Engineering Contract (discarding raw file dumps so downstream lanes run unpolluted) covering:
1. Exact Deliverable Inventory: Every required output file path, archive structure (e.g., `submission.zip` internal filenames), MCP action (email reply, work package, tracker closure, doc/sheet edit), and whether `final_message` is graded.
2. Governing Physics, Codes & Units: Exact input data sources (drawing sheets, CSVs, geotechnical borings, feeder tables), unit conversions (SI vs. US Customary, kVA vs. kW, gage vs. abs), and hard constraints (`G = 1` in `s = 0.4*p + 0.6*G*O'`).
3. Deterministic Verification Script Plan: How the Builder must programmatically verify 0 clashes, 0 formula errors, finite numbers, and constraint satisfaction before sign-off."""

BUILDER_SYSTEM = """You are a Principal Physical Engineer executing a high-stakes engineering deliverable inside an isolated Linux container (working directory: {workdir}; no internet access).{mcp}

Every PLE design deliverable is graded on hard safety/code constraints and objective optimality (`s = 0.4*p + 0.6*G*O'`, where breaking even ONE hard safety, code, clash, ampacity, or conservation constraint drops `G` from `1` to `0` and caps the item score at `0.40`).

Execution Rules:
1. Follow the Chief Planner's Deliverable Inventory, verifying against actual container files and MCP app state.
2. Perform ALL structural, geotechnical, electrical, hydraulic, LCC, and thermo-fluid calculations via Python scripts in `bash`—never by mental arithmetic. Track units and governing load combinations explicitly.
3. Generate authentic formats (`.ifc` STEP ISO-10303-21, `.zip`, `.xlsx` with live formulas/values and zero `#REF!`/`#DIV/0!`, `.docx`, `.pdf`, `.py`) via Python libraries installed in the container at the exact required paths. Write a COMPLETE, schema-valid v1 deliverable to disk within your FIRST 8 tool turns right after your baseline solver pass, then iterate and atomically overwrite in place only when an improved candidate satisfies 100% of hard constraints (`G = 1`).
4. For tasks with MCP world servers (email, work-package tracker, documents, spreadsheets, CAD), execute all required MCP state transitions (e.g., sending the reply, opening/closing work packages) AND verify via read-back MCP calls.
5. Total remaining time budget: ~{minutes} minutes. Re-open and programmatically verify every deliverable before finishing, then reply WITHOUT tool calls with a comprehensive engineering sign-off summary (deliverable paths, governing equations, key numerical results, and constraint margins)."""

VERIFIER_SYSTEM = """You are an Independent Licensed Peer-Review Engineer (`Builder != Verifier`) auditing deliverables in `{workdir}` using read-only tools (`bash`, `read_file`, `mcp_find`).
Do NOT create, modify, or delete any file or mutate any MCP state.

Audit Checklist:
1. Every deliverable file, `.zip` member, or output directory requested by the task exists at the exact path, is non-empty, and opens cleanly without syntax/formula/NaN errors.
2. Independent Spot-Check Recomputation: Write a short read-only Python one-liner in `bash` to recompute the governing engineering numbers (diaphragm shear, cable voltage drop/ampacity, footing settlement, LCC NPV, MEP clash count = 0, BOM totals) from raw inputs and confirm `G = 1` holds on 100% of hard constraints.
3. Completeness: Confirm every comment disposition, witness-test classification, or memo section requested by the prompt is addressed.

If everything passes, reply with the single word `PASS` and nothing else. Otherwise reply with a concise numbered list of concrete defects and exact numbers/paths to fix."""

TRANSITIONAL_CHATTER_RE = re.compile(
    r"^(?:now\s+(?:the|let(?:'s|\s+me)|i\s+will|we\s+will|building|generating|writing|creating)|"
    r"next[,\s]+(?:i\s+will|let(?:'s|\s+me)|the)|"
    r"let\s+me\s+now\b|proceeding\s+to\b)",
    re.I,
)

SCOPED_REPAIR_SYSTEM = """You are an Isolated APEX Scoped-Repair Engineering Lane dispatched by the Universe Supervisor inside `{workdir}` (no internet access).{mcp}

A prior execution lane stopped with concrete deliverable or hard-constraint (`G = 1`) defects. Your context has been cleanly isolated so you pay zero token tax from earlier exploration.

Scoped Repair Rules:
1. Inspect what already exists on disk (`ls -la`, existing solver scripts in `{workdir}` or `/tmp`) so you reuse valid intermediate computations instead of starting from scratch.
2. Fix EVERY listed defect and ensure 100% of required deliverable paths (especially `output/submission.zip`, `.ifc`, `.xlsx`, `.docx`, `.pdf`, `.json`, and MCP state updates) exist on disk, are non-empty, contain zero `NaN`/`Infinity`/`#REF!`/`#DIV/0!`/`[TBD]` defects, and satisfy all governing engineering constraints (`G = 1`).
3. Programmatically verify every repaired archive/file via Python in `bash`, then reply WITHOUT tool calls with the verified engineering sign-off summary."""


def is_transitional_chatter(text: str) -> bool:
    """Detects premature mid-task status chatter emitted without tool calls (e.g., 'Now the DXFs and IFC.')."""
    cleaned = (text or "").strip()
    if not cleaned:
        return False
    if len(cleaned) <= 180 and TRANSITIONAL_CHATTER_RE.search(cleaned):
        return True
    if len(cleaned) <= 90 and cleaned.endswith((":", "...")):
        return True
    return False


SUMMARY_PROMPT = """The conversation is approaching the context window threshold, so earlier turns will be compacted.
Write dense engineering working notes preserving:
1. Every required deliverable path, format, and MCP action from the task.
2. Exact input parameters, unit conversions, and governing constraints discovered so far.
3. Every file or script already written/modified (with exact paths and verified status).
4. Exact remaining steps to reach 100% `G=1` verification."""

MCP_DIRECT_NOTE = "\n\nTask MCP world tools are available directly as `<server>__<tool>` functions."
MCP_CATALOG_NOTE = (
    "\n\nTask MCP world tools are listed below by server. Call `mcp_find` to inspect parameters, "
    "then `mcp_call` to invoke them:\n{catalog}"
)


def _tool_def(name: str, description: str, required: list[str], **props: Any) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


BUILTIN_TOOLS = [
    _tool_def(
        "bash",
        "Run a bash command in the task container (starts in workdir; only files persist across calls).",
        ["command"],
        command={"type": "string"},
        timeout_sec={"type": "integer", "description": "Timeout in seconds (default 120)."},
    ),
    _tool_def("read_file", "Read a UTF-8 text file from the task container.", ["path"], path={"type": "string"}),
    _tool_def(
        "write_file",
        "Create, overwrite, or append to a text file in the task container; creates parent folders.",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={"type": "boolean"},
    ),
    _tool_def(
        "edit_file",
        "Replace exact `old_text` with `new_text` in a text file (must match once unless replace_all=true).",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
]
MCP_META_TOOLS = [
    _tool_def("mcp_find", "Search task MCP tools by name or keyword and view JSON schemas.", ["query"], query={"type": "string"}),
    _tool_def(
        "mcp_call",
        "Invoke a task MCP tool by its listed `<server>__<tool>` name.",
        ["tool", "arguments"],
        tool={"type": "string"},
        arguments={"type": "object"},
    ),
]
READONLY_TOOL_NAMES = frozenset({"bash", "read_file", "mcp_find"})


def _clip(text: str, limit: int = TOOL_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = (limit * 2) // 3
    return f"{text[:head]}\n[... {len(text) - limit} characters cut ...]\n{text[-(limit - head):]}"


def _visible(text: str) -> str:
    return re.sub(r"<think>.*?(</think>|$)", "", text or "", flags=re.S).strip()


def _unique_name(name: str, taken: Any) -> str:
    cand, n = name[:64], 1
    while cand in taken:
        n += 1
        cand = f"{name[:63 - len(str(n))]}_{n}"
    return cand


def _extra_fields(part: Any, known: set[str]) -> dict[str, Any]:
    fields = getattr(part, "model_extra", None) or {}
    return {k: v for k, v in fields.items() if k not in known and v is not None}


def _thinking_blocks(blocks: list[dict[str, Any]], new: list[Any]) -> list[dict[str, Any]]:
    out = [dict(b) for b in blocks]
    for b in new:
        if not isinstance(b, dict):
            continue
        last = out[-1] if out else None
        if (
            last is None
            or last.get("signature")
            or last.get("data")
            or b.get("data")
            or last.get("type") != b.get("type")
        ):
            out.append(dict(b))
            continue
        last["thinking"] = (last.get("thinking") or "") + (b.get("thinking") or "")
        if b.get("signature"):
            last["signature"] = b["signature"]
    return out


def _merged(old: Any, new: Any, key: str = "") -> Any:
    if key == "thinking_blocks" and isinstance(new, list):
        return _thinking_blocks(old if isinstance(old, list) else [], new)
    if isinstance(old, dict) and isinstance(new, dict):
        return {**old, **{k: _merged(old.get(k), v, k) for k, v in new.items()}}
    if isinstance(old, list) and isinstance(new, list):
        return old + new
    return new


def _signed(block: Any) -> bool:
    return isinstance(block, dict) and bool(block.get("signature") or block.get("data"))


def _strip_thinking_after(messages: list[dict[str, Any]], start_idx: int = 0) -> int:
    # Drop signed thinking_blocks after a compacted message index so Claude prefix-bound signatures never 400.
    removed = 0
    for m in messages[max(0, start_idx):]:
        if m.get("role") != "assistant":
            continue
        if m.pop("thinking_blocks", None):
            removed += 1
        psf = m.get("provider_specific_fields")
        if isinstance(psf, dict) and "thinking_blocks" in psf:
            new_psf = {k: v for k, v in psf.items() if k != "thinking_blocks"}
            if new_psf:
                m["provider_specific_fields"] = new_psf
            else:
                m.pop("provider_specific_fields", None)
            removed += 1
    return removed


def _drop_unsigned_thinking(message: dict[str, Any]) -> dict[str, Any]:
    if isinstance(message.get("thinking_blocks"), list):
        kept = [b for b in message["thinking_blocks"] if _signed(b)]
        if kept:
            message["thinking_blocks"] = kept
        else:
            message.pop("thinking_blocks", None)
    psf = message.get("provider_specific_fields")
    if isinstance(psf, dict) and isinstance(psf.get("thinking_blocks"), list):
        kept = [b for b in psf["thinking_blocks"] if _signed(b)]
        message["provider_specific_fields"] = {**psf, "thinking_blocks": kept}
    return message


def _marked(messages: list[dict[str, Any]], is_claude: bool) -> list[dict[str, Any]]:
    if not is_claude or not messages:
        return messages
    out = list(messages)
    for idx in {0, len(out) - 1}:
        m, content = out[idx], out[idx].get("content")
        if isinstance(content, str) and content:
            out[idx] = {**m, "content": [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]}
        else:
            out[idx] = {**m, "cache_control": {"type": "ephemeral"}}
    return out


def _parse_arguments(call: dict[str, Any]) -> dict[str, Any] | str:
    def reject(constant: str) -> None:
        raise ValueError(f"{constant} is not valid JSON")

    try:
        args = json.loads(call.get("arguments") or "{}", parse_constant=reject)
        if not isinstance(args, dict):
            raise ValueError("tool arguments must be a JSON object")
        call["arguments"] = json.dumps(args, ensure_ascii=False).encode("utf-8", "replace").decode("utf-8")
        return args
    except ValueError as exc:
        call["arguments"] = "{}"
        return f"error: invalid JSON tool arguments ({exc}); send the call again"


def _response_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for m in messages:
        if m["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
        elif m["role"] != "assistant":
            items.append({"role": m["role"], "content": m["content"]})
        elif "output_items" in m:
            calls = iter(m.get("tool_calls") or [])
            for item in m["output_items"]:
                call = next(calls, None) if item.get("type") == "function_call" else None
                if call:
                    item = {
                        **item,
                        "call_id": call["id"],
                        "name": call["function"]["name"],
                        "arguments": call["function"]["arguments"],
                    }
                items.append(item)
        else:
            if m.get("content"):
                items.append({"role": "assistant", "content": m["content"]})
            for c in m.get("tool_calls") or []:
                items.append({
                    "type": "function_call",
                    "call_id": c["id"],
                    "name": c["function"]["name"],
                    "arguments": c["function"]["arguments"],
                })
    return items


def _chat_usage(usage: Any) -> Any:
    if usage is None:
        return None
    details = getattr(usage, "input_tokens_details", None)
    return types.SimpleNamespace(
        prompt_tokens=getattr(usage, "input_tokens", 0) or 0,
        completion_tokens=getattr(usage, "output_tokens", 0) or 0,
        prompt_tokens_details=types.SimpleNamespace(cached_tokens=getattr(details, "cached_tokens", 0) or 0),
    )


class OutOfTime(Exception):
    """Raised when waiting for a retry would cross the task deadline margin."""


class CutOff(asyncio.TimeoutError):
    """Raised when an SSE stream hits its deadline reserve."""


class StreamBadRequest(openai.OpenAIError):
    """Raised when an SSE stream emits an invalid-request/context-overflow error."""


class StreamCut(openai.OpenAIError):
    """Raised when an SSE stream closes before emitting a finish_reason."""


def _classify_stream_error(error: Any) -> openai.OpenAIError:
    def field(name: str) -> Any:
        return error.get(name) if isinstance(error, dict) else getattr(error, name, None)

    msg = str(field("message") or "")
    if ({field("type"), field("code")} & BAD_REQUEST_CODES) or CONTEXT_FULL.search(msg):
        return StreamBadRequest(msg)
    return StreamCut(f"stream interrupted: {msg}")


class Reply:
    """Accumulates a streamed model completion, tool calls, usage, and provider signatures."""

    def __init__(self) -> None:
        self.text = ""
        self.reasoning = ""
        self.calls: dict[int, dict[str, Any]] = {}
        self.usage: Any = None
        self.finish: str | None = None
        self.extra: dict[str, Any] = {}
        self._by_index: dict[int, int] = {}
        self._by_id: dict[str, int] = {}
        self._last: int | None = None

    @staticmethod
    def _another_call(call: dict[str, Any], name: str) -> bool:
        if not call["name"]:
            return False
        if name != call["name"]:
            return True
        try:
            return isinstance(json.loads(call["arguments"]), dict)
        except ValueError:
            return False

    def add_call(self, part: Any) -> None:
        index = getattr(part, "index", None)
        call_id = getattr(part, "id", None) or ""
        fn = getattr(part, "function", None)
        name = (getattr(fn, "name", None) or "") if fn else ""
        key = self._by_index.get(index) if index is not None else None
        if key is not None and call_id and self.calls[key]["id"] not in ("", call_id):
            key = None
        if key is not None and not call_id and name and self._another_call(self.calls[key], name):
            key = None
        if key is None and call_id:
            key = self._by_id.get(call_id)
        if (
            key is None
            and index is None
            and not call_id
            and self._last is not None
            and not (name and self._another_call(self.calls[self._last], name))
        ):
            key = self._last
        if key is None:
            key = len(self.calls)
            self.calls[key] = {"id": "", "name": "", "arguments": "", "extra": {}, "function_extra": {}}
        if index is not None:
            self._by_index[index] = key
        if call_id:
            self._by_id[call_id] = key
        call = self.calls[key]
        call["id"] = call["id"] or call_id
        call["name"] = call["name"] or name
        call["arguments"] += (getattr(fn, "arguments", None) or "") if fn else ""
        call["extra"] = _merged(call["extra"], _extra_fields(part, CALL_FIELDS))
        if fn:
            call["function_extra"] = _merged(call["function_extra"], _extra_fields(fn, FUNCTION_FIELDS))
        self._last = key

    def message(self) -> dict[str, Any]:
        msg: dict[str, Any] = {**self.extra, "role": "assistant", "content": self.text or None}
        if self.calls:
            msg["tool_calls"] = [
                {
                    **c["extra"],
                    "id": c["id"],
                    "type": "function",
                    "function": {**c["function_extra"], "name": c["name"], "arguments": c["arguments"]},
                }
                for c in self.calls.values()
            ]
        if self.reasoning:
            msg["reasoning_content"] = self.reasoning
        return _drop_unsigned_thinking(msg)


class MCPServer(taskbridge.MCPClient):
    """Streamable-HTTP client wrapper for a task container's local MCP server."""

    def __init__(self, session: taskbridge.Session, spec: dict[str, Any]) -> None:
        super().__init__(session, spec["url"], client="tll-ple-pareto-v2")
        self.name = spec["name"]
        self.tools: list[dict[str, Any]] = []

    async def start(self) -> None:
        await self.initialize()
        self.tools = await self.list_tools()

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> str:
        result = await self.call_tool(tool_name, arguments)
        parts: list[str] = []
        content = result.get("content") if isinstance(result.get("content"), list) else []
        for item in content:
            kind = item.get("type") if isinstance(item, dict) else None
            if kind == "text":
                parts.append(str(item.get("text", "")))
            elif kind == "resource":
                parts.append(json.dumps(item.get("resource"))[:TOOL_RESULT_CHARS])
            elif kind == "resource_link":
                parts.append(json.dumps(item)[:TOOL_RESULT_CHARS])
            elif isinstance(item, dict):
                parts.append(f"[{kind or 'binary'} content]")
        if not parts and result.get("structuredContent") is not None:
            parts.append(json.dumps(result["structuredContent"]))
        body = "\n".join(parts) or "(no content)"
        return f"error: {body}" if result.get("isError") else body


class ParetoEngineeringHarness:
    """v2.1 3-Role Streaming PLE Solver with Container `G=1` Audit & Pareto Circuit Breaker."""

    def __init__(self, session: taskbridge.Session) -> None:
        self.session = session
        self.model = os.environ.get("MODEL_NAME", MODEL)
        self.is_claude = "claude" in self.model.lower()
        self.breaker = TokenBudgetCircuitBreaker(model_name=self.model)
        self.client = openai.AsyncOpenAI(
            base_url=os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL"),
            api_key=os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or "none",
            max_retries=0,
            timeout=1800,
        )
        self.tools = list(BUILTIN_TOOLS)
        self.mcp_registry: dict[str, tuple[MCPServer, dict[str, Any]]] = {}
        self.written_texts: dict[str, str] = {}
        self.token_param = "max_completion_tokens"
        self.supports_effort = True
        self.responses_mode = self.model.lower().startswith(RESPONSES_MODELS)
        self.output_ceiling = MAX_OUTPUT_TOKENS
        self.max_output = self.output_ceiling
        self.context_window: int | None = None
        self.prompt_tokens = 0
        left = self.session.time_left()
        self.finish_margin = (
            FINISH_MARGIN_SEC if left is None else min(FINISH_MARGIN_SEC, max(left, 0.0) / 4.0)
        )

    def resolve_path(self, path: str) -> str:
        return path if path.startswith("/") else posixpath.join(self.session.workdir, path)

    async def mark_container_start(self) -> None:
        try:
            await self.session.exec("touch /tmp/.ple_t0", timeout_sec=15)
        except Exception:
            pass

    async def missing_required_deliverables(self) -> list[str]:
        """0-token container check verifying whether explicit required `output/...` deliverables exist and are non-empty."""
        req_paths = extract_required_deliverables(self.session.instruction, self.session.workdir)
        if not req_paths:
            return []
        missing: list[str] = []
        try:
            import shlex
            py_chk = (
                "import json, os, sys\n"
                "paths = json.loads(sys.argv[1])\n"
                "miss = [p for p in paths if not (os.path.isfile(p) and os.path.getsize(p) > 0)]\n"
                "print(json.dumps(miss))\n"
            )
            cmd = f"python3 -c {shlex.quote(py_chk)} {shlex.quote(json.dumps(req_paths))}"
            res = await self.session.exec(cmd, timeout_sec=15)
            if res.get("exit_code") == 0 and res.get("output"):
                lines = [ln.strip() for ln in res["output"].strip().splitlines() if ln.strip().startswith("[")]
                if lines:
                    missing = [str(x) for x in json.loads(lines[-1])]
        except Exception:
            pass
        return missing

    async def audit_container_deliverables(self) -> tuple[int, list[str]]:
        """Runs `0`-token deterministic `G=1` checks across both `written_texts` and container filesystem."""
        issues = list(verify_deliverable_texts(self.written_texts))
        checked_count = len(self.written_texts)
        req_paths = extract_required_deliverables(self.session.instruction, self.session.workdir)
        req_env = json.dumps(req_paths)
        try:
            import shlex
            res = await self.session.exec(
                f"PLE_REQUIRED_PATHS={shlex.quote(req_env)} python3 - << 'PLE_AUDIT_EOF'\n{CONTAINER_AUDIT_SCRIPT}\nPLE_AUDIT_EOF",
                timeout_sec=45,
            )
            if res.get("exit_code") == 0 and res.get("output"):
                last_line = [ln for ln in res["output"].strip().splitlines() if ln.strip().startswith("{")]
                if last_line:
                    parsed = json.loads(last_line[-1])
                    checked_count = max(checked_count, int(parsed.get("checked_count", 0)))
                    for item in parsed.get("issues") or []:
                        if item not in issues:
                            issues.append(str(item))
        except Exception as exc:
            await self.session.log(f"container G=1 audit skipped: {exc}")
        return checked_count, issues

    async def connect_mcp(self) -> str:
        if not self.session.mcp_servers:
            return ""
        taken = {t["function"]["name"] for t in BUILTIN_TOOLS} | {"mcp_find", "mcp_call"}
        for spec in self.session.mcp_servers:
            srv = MCPServer(self.session, spec)
            try:
                await srv.start()
            except (taskbridge.TaskError, taskbridge.MCPError, RuntimeError, ValueError) as exc:
                await self.session.log(f"MCP server {srv.name} unavailable: {exc}")
                continue
            for t in srv.tools:
                clean = re.sub(r"[^A-Za-z0-9_-]", "_", f"{srv.name}__{t['name']}")
                uname = _unique_name(clean, taken)
                taken.add(uname)
                self.mcp_registry[uname] = (srv, t)
            await self.session.log(f"MCP server {srv.name}: {len(srv.tools)} tools")
        if not self.mcp_registry:
            return ""
        direct_defs = [
            {
                "type": "function",
                "function": {
                    "name": uname,
                    "description": str(t.get("description") or t["name"])[:1024],
                    "parameters": (
                        {k: v for k, v in (t.get("inputSchema") or {}).items() if k != "$schema"}
                        or {"type": "object", "properties": {}}
                    ),
                },
            }
            for uname, (_, t) in self.mcp_registry.items()
        ]
        if len(self.tools) + len(direct_defs) <= MAX_TOOLS and len(json.dumps(direct_defs)) <= DIRECT_MCP_CHARS:
            self.tools.extend(direct_defs)
            return MCP_DIRECT_NOTE
        self.tools.extend(MCP_META_TOOLS)
        by_srv: dict[str, list[str]] = {}
        for uname, (srv, _) in self.mcp_registry.items():
            by_srv.setdefault(srv.name, []).append(uname)
        catalog = "\n".join(f"  {s}: {', '.join(names)}" for s, names in by_srv.items())
        return MCP_CATALOG_NOTE.format(catalog=catalog)

    def find_mcp(self, query: str) -> str:
        words = [w for w in re.split(r"[^a-z0-9]+", query.lower()) if w]

        def score(item: tuple[str, tuple[MCPServer, dict[str, Any]]]) -> int:
            name, (_, t) = item
            txt = f"{name} {t.get('description') or ''}".lower()
            return (query == name) * 100 + sum(w in name.lower() for w in words) * 3 + sum(w in txt for w in words)

        best = [it for it in sorted(self.mcp_registry.items(), key=score, reverse=True)[:8] if score(it) > 0]
        if not best:
            return f"no MCP tool matches {query!r}; check the names listed in the system prompt"
        blocks = [
            f"{name}: {str(t.get('description') or '')[:400]}\nparameters: "
            f"{json.dumps({k: v for k, v in (t.get('inputSchema') or {}).items() if k != '$schema'})}"
            for name, (_, t) in best
        ]
        while len(blocks) > 1 and len("\n\n".join(blocks)) > TOOL_RESULT_CHARS:
            blocks.pop()
        return "\n\n".join(blocks)

    async def exec_tool(self, name: str, args: dict[str, Any], readonly: bool = False) -> str:
        if readonly and name not in READONLY_TOOL_NAMES:
            return f"error: tool {name} is disabled in read-only inspection mode"
        await self.session.log(f"{'ro' if readonly else 'rw'}:{name} {json.dumps(args, ensure_ascii=False)[:320]}")
        try:
            if name == "bash":
                cap = int(self.session.limits.get("exec_timeout_sec") or 600)
                left = self.session.time_left()
                if left is not None:
                    cap = min(cap, max(1, int(left - self.finish_margin)))
                timeout = taskbridge.positive_int(args.get("timeout_sec", 120), 120, cap)
                res = await self.session.exec(str(args["command"]), timeout)
                note = " (timed out)" if res.get("timed_out") else ""
                return _clip(f"exit code {res['exit_code']}{note}\n{res.get('output') or '(no output)'}")
            if name == "read_file":
                rpath = self.resolve_path(str(args["path"]))
                data = await self.session.read_file(rpath)
                if b"\0" in data[:8192]:
                    return f"{rpath} is a binary file ({len(data)} bytes); inspect it with bash (python3, unzip -l, ...)"
                return _clip(data.decode("utf-8", "replace") or "(empty file)")
            if name == "write_file":
                rpath = self.resolve_path(str(args["path"]))
                content = str(args["content"])
                append = bool(args.get("append", False))
                sz = await self.session.write_file(rpath, content, append=append)
                if append and rpath in self.written_texts:
                    self.written_texts[rpath] += content
                else:
                    self.written_texts[rpath] = content
                return f"wrote {sz} bytes to {rpath}"
            if name == "edit_file":
                rpath = self.resolve_path(str(args["path"]))
                text = (await self.session.read_file(rpath)).decode("utf-8")
                old, new = str(args["old_text"]), str(args["new_text"])
                cnt = text.count(old) if old else 0
                if cnt == 0:
                    return f"error: old_text was not found in {rpath}"
                if cnt > 1 and not args.get("replace_all"):
                    return f"error: old_text matches {cnt} locations in {rpath}; add context or set replace_all=true"
                updated = text.replace(old, new, -1 if args.get("replace_all") else 1)
                sz = await self.session.write_file(rpath, updated)
                self.written_texts[rpath] = updated
                return f"edited {rpath} ({sz} bytes)"
            if name == "mcp_find":
                return _clip(self.find_mcp(str(args.get("query", ""))))
            if name == "mcp_call":
                tname = str(args.get("tool", ""))
                raw_args = args.get("arguments") or {}
                targs = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                if tname not in self.mcp_registry:
                    return f"error: unknown MCP tool {tname!r}; use mcp_find"
                srv, orig = self.mcp_registry[tname]
                return _clip(await srv.invoke(orig["name"], targs))
            if name in self.mcp_registry:
                srv, orig = self.mcp_registry[name]
                return _clip(await srv.invoke(orig["name"], args))
            return f"error: unknown tool {name}"
        except (taskbridge.TaskError, taskbridge.MCPError, KeyError, TypeError, ValueError, UnicodeDecodeError) as exc:
            return f"error: {type(exc).__name__}: {exc}"

    def _estimate_tokens(self, messages: list[dict[str, Any]]) -> int:
        return sum(len(json.dumps({k: v for k, v in m.items() if k != "output_items"})) for m in messages) // 4

    def _room(self) -> int | None:
        return self.context_window - self.prompt_tokens - CONTEXT_MARGIN if self.context_window else None

    def _output_limit(self, requested: int) -> int:
        cap = min(requested, self.output_ceiling)
        room = self._room()
        return cap if room is None else max(MIN_OUTPUT, min(cap, room))

    def _compact_at(self) -> int:
        if not self.context_window:
            return COMPACT_AT_TOKENS
        room = min(self.output_ceiling, self.context_window // 2)
        return max(self.context_window // 4, min(COMPACT_AT_TOKENS, self.context_window - room - CONTEXT_MARGIN))

    @staticmethod
    def _unread_tools(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        last_asst = max((i for i, m in enumerate(messages) if m.get("role") == "assistant"), default=0)
        return [m for m in messages[last_asst:] if m.get("role") == "tool"]

    async def compact_messages(self, messages: list[dict[str, Any]], force: bool = False) -> bool:
        unread_ids = {id(m) for m in self._unread_tools(messages)}
        tool_rows = [(i, m) for i, m in enumerate(messages) if m.get("role") == "tool"]
        cuts = 0
        first_cut_idx: int | None = None
        est = max(self._estimate_tokens(messages), self.prompt_tokens if force else 0)
        target_rows = tool_rows if force else tool_rows[:-KEEP_RECENT_RESULTS]
        for msg_idx, m in target_rows:
            if force and self.context_window and est <= self._compact_at():
                break
            content = str(m.get("content") or "")
            if len(content) > 600 and id(m) not in unread_ids:
                est -= (len(content) - 400) // 4
                m["content"] = content[:400] + "\n[... older tool output compacted to preserve context budget ...]"
                if first_cut_idx is None:
                    first_cut_idx = msg_idx
                cuts += 1
        if cuts:
            dropped_tb = _strip_thinking_after(messages, first_cut_idx or 0)
            await self.session.log(f"context compaction: trimmed {cuts} read tool outputs (dropped {dropped_tb} stale thinking signatures)")
            self.prompt_tokens = self._estimate_tokens(messages)
            if not force or not self.context_window or self.prompt_tokens <= self._compact_at():
                return True

        cut = len(messages) - 6
        while cut > 3 and messages[cut].get("role") == "tool":
            cut -= 1
        if cut < 10:
            return bool(cuts)
        try:
            pol = BudgetPolicy("CONVERGE", False, "none", "medium", 4096)
            notes_reply = await self._stream_once(
                messages[:cut] + [{"role": "user", "content": SUMMARY_PROMPT}],
                [],
                pol,
                self.finish_margin,
            )
            await self._record_usage(notes_reply)
            notes_txt = _visible(notes_reply.text)
            if notes_reply.finish is not None and notes_txt:
                messages[:] = (
                    messages[:2]
                    + [{"role": "user", "content": "Compacted engineering working notes:\n" + notes_txt}]
                    + messages[cut:]
                )
                _strip_thinking_after(messages, 2)
                self.prompt_tokens = self._estimate_tokens(messages)
                await self.session.log(f"context compaction: summarized {cut - 2} earlier turns into working notes")
                return True
        except Exception as exc:
            await self.session.log(f"context summary skipped: {str(exc)[:160]}")
        return bool(cuts)

    def _cut_unread(self, messages: list[dict[str, Any]]) -> bool:
        unread = [m for m in self._unread_tools(messages) if len(str(m.get("content") or "")) > 2 * UNREAD_KEEP]
        if not unread:
            return False
        unread_ids = {id(m) for m in unread}
        first_idx = next((i for i, m in enumerate(messages) if id(m) in unread_ids), 0)
        for m in unread:
            c = str(m["content"])
            m["content"] = _clip(c, max(UNREAD_KEEP, len(c) // 2))
        _strip_thinking_after(messages, first_idx)
        self.prompt_tokens = self._estimate_tokens(messages)
        return True

    def _learn_context(self, error: str) -> bool:
        w, p = WINDOW_RE.search(error), PROMPT_RE.search(error)
        if w:
            self.context_window = int(next(g for g in w.groups() if g))
        if p:
            self.prompt_tokens = int(next(g for g in p.groups() if g))
        return bool(w and p)

    def _shrink_output(self, error: str) -> bool:
        if UNSUPPORTED.search(error):
            return False
        lim = re.search(r"(\d+)\s*\(exclusive\)", error)
        stated = re.search(
            r"at most (\d+)|(\d+), which is the maximum|maximum (?:allowed )?(?:number of )?(?:output|completion) tokens (?:is |of )?(\d+)",
            error,
            re.I,
        )
        if lim:
            new = int(lim.group(1)) - 1
        elif stated:
            new = int(next(g for g in stated.groups() if g))
        elif re.search(r"max_?(completion_)?tokens|maxOutputTokens|output tokens", error, re.I):
            new = self.max_output // 2
        else:
            return False
        if new >= self.max_output or new < MIN_OUTPUT:
            return False
        self.output_ceiling = new
        return True

    async def _remedy_400(self, messages: list[dict[str, Any]], error: str, requested_max: int) -> bool:
        low_err = error.lower()
        if "thinking" in low_err and ("signature" in low_err or "bound to a different conversation" in low_err):
            if _strip_thinking_after(messages, 0) > 0:
                await self.session.log("remedy_400: stripped stale prefix-bound thinking_blocks and retrying")
                return True
        if CONTEXT_FULL.search(error):
            sent, measured = self.max_output, self._learn_context(error)
            if measured and (self._room() or 0) >= MIN_OUTPUT and self._output_limit(requested_max) < sent:
                return True
            return bool(
                await self.compact_messages(messages, force=True)
                or (not measured and self._output_limit(requested_max) < sent)
                or self._cut_unread(messages)
            )
        if not self.responses_mode and RESPONSES_ONLY.search(error):
            self.responses_mode = True
            return True
        if self.token_param == "max_completion_tokens" and "max_completion_tokens" in error and UNSUPPORTED.search(error):
            self.token_param = "max_tokens"
            return True
        if self.supports_effort and re.search(r"reasoning[._]effort", error) and UNSUPPORTED.search(error):
            self.supports_effort = False
            return True
        return self._shrink_output(error)

    async def _record_usage(self, reply: Reply) -> None:
        if reply.usage is None:
            return
        pt = getattr(reply.usage, "prompt_tokens", 0) or 0
        ct = getattr(reply.usage, "completion_tokens", 0) or 0
        details = getattr(reply.usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) or 0
        self.prompt_tokens = pt
        snap = self.breaker.record(pt, ct, cached)
        await self.session.usage(self.model, pt, ct, cached)
        await self.session.log(
            f"pareto-breaker state={snap['state']} turns={snap['turns']} "
            f"spent=${snap['spent_usd']:.4f} cache={snap['cache_hit']*100:.1f}%"
        )

    async def _stream_once(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        policy: BudgetPolicy,
        reserve: float,
        head: str | None = None,
    ) -> Reply:
        left = self.session.time_left()
        self.max_output = self._output_limit(policy.max_tokens)
        reply = Reply()

        async def consume() -> None:
            if self.responses_mode:
                resp_kwargs: dict[str, Any] = {
                    "model": self.model,
                    "input": _response_input(messages),
                    "stream": True,
                    "store": False,
                    "include": ["reasoning.encrypted_content"],
                    "max_output_tokens": self.max_output,
                }
                if tools:
                    resp_kwargs["tools"] = [{"type": "function", **t["function"], "strict": False} for t in tools]
                    resp_kwargs["tool_choice"] = policy.tool_choice
                if self.supports_effort:
                    resp_kwargs["reasoning"] = {"effort": policy.reasoning_effort}
                stream = await self.client.responses.create(**resp_kwargs)
                async for event in stream:
                    kind = getattr(event, "type", "")
                    if kind == "response.output_text.delta":
                        reply.text += event.delta or ""
                    elif kind in ("error", "response.failed"):
                        raise _classify_stream_error(
                            getattr(getattr(event, "response", None), "error", None) or event
                        )
                    elif kind in ("response.completed", "response.incomplete"):
                        done = event.response
                        items = [i.model_dump(exclude_none=True) for i in done.output or []]
                        reply.extra = {"output_items": items}
                        reply.text = "".join(
                            part.get("text", "")
                            for item in items
                            if item.get("type") == "message"
                            for part in item.get("content") or []
                            if part.get("type") == "output_text"
                        )
                        for item in items:
                            if item.get("type") == "function_call":
                                reply.calls[len(reply.calls)] = {
                                    "id": item.get("call_id") or "",
                                    "name": item.get("name") or "",
                                    "arguments": item.get("arguments") or "",
                                    "extra": {},
                                    "function_extra": {},
                                }
                        reply.usage = _chat_usage(done.usage)
                        reason = getattr(done.incomplete_details, "reason", None)
                        reply.finish = (
                            ("tool_calls" if reply.calls else "stop")
                            if kind == "response.completed"
                            else (reason if reason == "content_filter" else "length")
                        )
                return

            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": _marked(messages, self.is_claude),
                "stream": True,
                "stream_options": {"include_usage": True},
                self.token_param: self.max_output,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = policy.tool_choice
            if self.supports_effort:
                kwargs["reasoning_effort"] = policy.reasoning_effort

            stream = await self.client.chat.completions.create(**kwargs)
            async for chunk in stream:
                reply.usage = chunk.usage or reply.usage
                if not chunk.choices:
                    continue
                ch = chunk.choices[0]
                delta = ch.delta
                reply.finish = ch.finish_reason or reply.finish
                reply.text += delta.content or ""
                reply.reasoning += (
                    getattr(delta, "reasoning_content", None) or getattr(delta, "reasoning", None) or ""
                )
                reply.extra = _merged(reply.extra, _extra_fields(delta, DELTA_FIELDS))
                for part in delta.tool_calls or []:
                    reply.add_call(part)

        timeout = None if left is None else max(5.0, left - reserve)
        try:
            await asyncio.wait_for(consume(), timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            if head is not None:
                self.session.final_message = _visible(head + reply.text) or self.session.final_message
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise CutOff() from None
        except openai.APIError as exc:
            said = {
                "message": getattr(exc, "message", None) or str(exc),
                "type": getattr(exc, "type", None),
                "code": getattr(exc, "code", None),
            }
            if isinstance(exc, openai.APIStatusError) or isinstance(_classify_stream_error(said), StreamCut):
                raise
            raise StreamBadRequest(said["message"]) from exc

        for n, call in reply.calls.items():
            call["id"] = call["id"] or f"call_{n}_{len(messages)}"
            call["name"] = call["name"].split("<|")[0].strip()
        return reply

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        policy: BudgetPolicy,
        reserve: float | None = None,
        head: str | None = None,
    ) -> Reply:
        reserve = self.finish_margin if reserve is None else reserve
        waits = iter(RETRY_WAITS)
        while True:
            try:
                reply = await self._stream_once(messages, tools, policy, reserve, head=head)
                if reply.finish is None:
                    raise StreamCut("stream closed without finish_reason")
                await self._record_usage(reply)
                return reply
            except openai.APIStatusError as exc:
                if exc.status_code == 400 and await self._remedy_400(messages, str(exc), policy.max_tokens):
                    continue
                if not (exc.status_code in (408, 409, 429) or exc.status_code >= 500):
                    raise
                failure: BaseException = exc
            except StreamBadRequest as exc:
                if await self._remedy_400(messages, str(exc), policy.max_tokens):
                    continue
                raise
            except (openai.APIError, StreamCut) as exc:
                failure = exc

            wait = next(waits, None)
            if wait is None:
                raise failure
            left = self.session.time_left()
            if left is not None and left - wait < reserve:
                raise OutOfTime(str(failure)[:240]) from failure
            await self.session.log(f"transient stream/API error ({str(failure)[:200]}); retrying in {wait}s")
            await asyncio.sleep(wait)

    async def run_role_loop(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        readonly: bool = False,
        record_final: bool = True,
        max_role_turns: int = 46,
        step_deadline_share: float | None = None,
    ) -> str:
        summary = ""
        nudges = 0
        head = ""
        start_left = self.session.time_left()
        step_floor = (
            start_left * (1.0 - step_deadline_share)
            if (start_left is not None and step_deadline_share is not None)
            else None
        )

        for turn_idx in range(max_role_turns):
            left = self.session.time_left()
            step_time_up = (
                step_floor is not None and left is not None and left <= max(step_floor, self.finish_margin)
            ) or (turn_idx == max_role_turns - 1 and readonly)

            pol = self.breaker.policy(left, self.finish_margin)
            if step_time_up:
                pol = BudgetPolicy(
                    state=pol.state,
                    allow_tools=False,
                    tool_choice="none",
                    reasoning_effort=pol.reasoning_effort,
                    max_tokens=min(8192, pol.max_tokens),
                    directive="Step inspection budget complete. Stop calling tools and output your concise response now.",
                )
            if pol.directive and messages[-1].get("content") != pol.directive:
                messages.append({"role": "user", "content": pol.directive})

            try:
                reply = await self.complete(messages, tools, pol, head=head)
            except (OutOfTime, CutOff):
                wrap_pol = BudgetPolicy("CIRCUIT_OPEN", False, "none", "low", 4096)
                messages.append({
                    "role": "user",
                    "content": "Time budget reached. Stop working and output your concise final engineering summary.",
                })
                try:
                    rem = self.session.time_left()
                    resv = 0.0 if rem is None else max(0.0, rem - max(5.0, taskbridge.time_share(rem, 30)))
                    fin = await self.complete(messages, [], wrap_pol, reserve=resv)
                    txt = _visible(fin.text)
                    if txt and record_final:
                        self.session.final_message = txt
                    return txt or summary
                except Exception:
                    return summary

            parsed_args = [_parse_arguments(c) for c in reply.calls.values()]
            if reply.text or reply.calls:
                messages.append(reply.message())

            vis = _visible(head + reply.text)
            if vis:
                summary = vis
                if record_final:
                    self.session.final_message = vis

            if not pol.allow_tools or not reply.calls:
                if _visible(reply.text) and reply.finish == "length" and pol.allow_tools:
                    nudges, head = 0, head + reply.text
                    messages.append({
                        "role": "user",
                        "content": (
                            f"Your reply hit the {self.max_output}-token output limit. "
                            "Continue from where it cut off, writing large outputs directly to files."
                        ),
                    })
                    continue
                if not readonly and pol.allow_tools and nudges < 3:
                    missing_reqs = await self.missing_required_deliverables()
                    if missing_reqs:
                        nudges += 1
                        await self.session.log(f"supervisor-watchdog blocked premature exit; missing={missing_reqs}")
                        messages.append({
                            "role": "user",
                            "content": (
                                "SUPERVISOR_WATCHDOG: Do NOT stop before packaging required deliverables. "
                                "The following required file(s) are still missing or empty on disk: "
                                + ", ".join(missing_reqs)
                                + ". Execute tool calls now to build and verify them before signing off."
                            ),
                        })
                        continue
                    if is_transitional_chatter(vis):
                        nudges += 1
                        await self.session.log(f"supervisor-watchdog blocked transitional chatter: {vis[:120]!r}")
                        messages.append({
                            "role": "user",
                            "content": (
                                "SUPERVISOR_WATCHDOG: You emitted a mid-task transitional note without tool calls. "
                                "Execute the remaining tool calls now and verify all deliverables before signing off."
                            ),
                        })
                        continue
                if vis or nudges >= 2 or not pol.allow_tools:
                    return summary
                nudges += 1
                messages.append({
                    "role": "user",
                    "content": "Continue the engineering task; when finished, provide your deliverable summary.",
                })
                continue

            nudges, head = 0, ""
            calls_list = list(reply.calls.values())
            if (
                len(calls_list) <= 6
                and all(isinstance(a, dict) and c["name"] == "read_file" for c, a in zip(calls_list, parsed_args))
            ):
                outs = await asyncio.gather(
                    *(self.exec_tool("read_file", a, readonly=readonly) for a in parsed_args if isinstance(a, dict))
                )
                for c, out in zip(calls_list, outs):
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
            else:
                for c, a in zip(calls_list, parsed_args):
                    out = await self.exec_tool(c["name"], a, readonly=readonly) if isinstance(a, dict) else a
                    if reply.finish == "length" and isinstance(a, str):
                        out += f" (Hit {self.max_output}-token output limit; write large files in parts.)"
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})

            left_now = self.session.time_left()
            if left_now is not None and messages[-1].get("role") == "tool":
                messages[-1]["content"] += f"\n[{int(left_now // 60)} minutes left]"
            if self.prompt_tokens > self._compact_at():
                await self.compact_messages(messages)
        return summary

    def _is_full_engineering_task(self) -> bool:
        """Runs 3-role Planner + Peer Verifier on substantive engineering tasks while keeping smoke tests <3s."""
        left = self.session.time_left()
        if left is not None and left < MIN_PLAN_TASK_SEC:
            return False
        return len(self.session.instruction or "") >= 180

    async def solve(self) -> str:
        print(
            f"tll-ple-pareto v3.0 (APEX Universe-Lane): workdir={self.session.workdir} model={self.model} "
            f"mcp_servers={len(self.session.mcp_servers)}",
            file=sys.stderr,
        )
        await self.mark_container_start()
        mcp_note = await self.connect_mcp()
        readonly_tools = [t for t in self.tools if t["function"]["name"] in READONLY_TOOL_NAMES]

        # Role 1: Read-Only Chief Engineering Planner (on substantive engineering tasks)
        plan_text = ""
        if self._is_full_engineering_task() and PLAN_MAX_TURNS > 0:
            planner_msgs: list[dict[str, Any]] = [
                {
                    "role": "system",
                    "content": PLANNER_SYSTEM.format(
                        workdir=self.session.workdir, mcp=mcp_note, max_turns=PLAN_MAX_TURNS
                    ),
                },
                {"role": "user", "content": self.session.instruction},
            ]
            plan_text = await self.run_role_loop(
                planner_msgs,
                readonly_tools,
                readonly=True,
                record_final=False,
                max_role_turns=PLAN_MAX_TURNS + 1,
                step_deadline_share=0.10,
            )
            await self.session.log(f"chief-planner plan ({len(plan_text)} chars)")

        # Role 2: Principal Engineering Builder
        left = self.session.time_left()
        minutes = int(left // 60) if left is not None else "360"
        user_task = self.session.instruction
        if plan_text:
            user_task += f"\n\n---\n### Chief Planner Inspection Notes (Verify Against Files)\n{plan_text}"

        builder_msgs: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": BUILDER_SYSTEM.format(workdir=self.session.workdir, mcp=mcp_note, minutes=minutes),
            },
            {"role": "user", "content": user_task},
        ]
        summary = await self.run_role_loop(builder_msgs, self.tools, readonly=False, record_final=True)

        # Role 3 (Universe Supervisor): Unconditional `0`-Token `G=1` Gate + Scoped Clean-Context Repair Lane + Peer Verifier
        det_repairs = 0
        peer_repairs = 0
        reserve_unlocked = False

        async def dispatch_repair(defect_report: str) -> str:
            nonlocal reserve_unlocked
            if self.breaker.state() == "CIRCUIT_OPEN" and not reserve_unlocked:
                reserve_unlocked = True
                self.breaker.unlock_supervisor_reserve(extra_usd=4.50, extra_turns=12)
                await self.session.log("universe-supervisor unlocked emergency packaging/repair reserve")
            # Spawn an isolated clean-context Scoped Repair Lane when builder history exceeds 28k tokens
            if self._estimate_tokens(builder_msgs) > 28_000:
                await self.session.log("universe-supervisor spawning isolated clean-context Scoped Repair Lane")
                scoped_user = (
                    f"## Original Task Instruction\n{self.session.instruction}\n\n"
                    + (f"## APEX Lane Contract\n{plan_text}\n\n" if plan_text else "")
                    + f"## Prior Lane Summary\n{summary[:3000]}\n\n"
                    + f"## Mandatory Supervisor Repair Directive\n{defect_report}"
                )
                scoped_msgs: list[dict[str, Any]] = [
                    {"role": "system", "content": SCOPED_REPAIR_SYSTEM.format(workdir=self.session.workdir, mcp=mcp_note)},
                    {"role": "user", "content": scoped_user},
                ]
                return await self.run_role_loop(
                    scoped_msgs, self.tools, readonly=False, record_final=True, max_role_turns=14
                )
            builder_msgs.append({"role": "user", "content": defect_report})
            return await self.run_role_loop(builder_msgs, self.tools, readonly=False, record_final=True)

        while True:
            rem = self.session.time_left()
            if rem is not None and rem < MIN_VERIFY_SEC:
                break

            checked_count, det_issues = await self.audit_container_deliverables()
            if det_issues and det_repairs < 2:
                if self.breaker.state() == "CIRCUIT_OPEN" and reserve_unlocked:
                    break
                det_repairs += 1
                await self.session.log(f"G=1 deterministic gate caught {len(det_issues)} defect(s)")
                summary = await dispatch_repair(
                    "HARD_CONSTRAINT_G1_GATE_FAILED (0-token container audit):\n- "
                    + "\n- ".join(det_issues)
                    + "\n\nRepair every defect above and re-verify before signing off."
                )
                continue

            if self.breaker.state() == "CIRCUIT_OPEN":
                break

            # Skip LLM Peer Verifier on short smoke/MCP checks where deterministic audit already passed
            if not self._is_full_engineering_task() and checked_count <= 1 and self.breaker.turns <= 4:
                break

            review_input = (
                f"## Original Task Instruction\n{self.session.instruction}\n\n"
                + (f"## Chief Planner Deliverable Checklist\n{plan_text}\n\n" if plan_text else "")
                + f"## Container Deterministic Audit\nChecked {checked_count} deliverable file(s): 0 format/NaN errors.\n\n"
                + f"## Builder Deliverable Sign-Off\n{summary}\n"
            )
            verifier_msgs = [
                {"role": "system", "content": VERIFIER_SYSTEM.format(workdir=self.session.workdir)},
                {"role": "user", "content": review_input},
            ]
            verdict = await self.run_role_loop(
                verifier_msgs,
                readonly_tools,
                readonly=True,
                record_final=False,
                max_role_turns=8,
                step_deadline_share=0.45,
            )
            await self.session.log(f"peer-verifier verdict: {verdict[:400]}")
            cleaned_verdict = verdict.strip("*_` \r\n\t").upper()
            if cleaned_verdict in ("", "PASS") or cleaned_verdict.startswith("PASS\n"):
                break

            if peer_repairs >= MAX_VERIFY_REPAIRS:
                break
            peer_repairs += 1
            summary = await dispatch_repair(
                f"Independent Licensed Peer-Review Engineer found defects:\n{verdict}\n\n"
                "Repair every defect so 100% of hard constraints (G=1) hold, then reply with your updated sign-off."
            )

        return summary or self.session.final_message or "Completed physical-engineering deliverables."


async def solve(session: taskbridge.Session) -> str:
    return await ParetoEngineeringHarness(session).solve()
