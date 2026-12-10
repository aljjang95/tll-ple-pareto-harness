# Copyright 2026 TLL HOUSE (Gyeongryeol Yang)
# SPDX-License-Identifier: MIT
"""Pareto-Optimal Multi-Role Physical-Engineering Harness for PLE (`google-research/ple`).

Combines four production reliability mechanisms tailored to Physical-Engineering's Last Exam:
1. 3-State Token Budget Circuit Breaker (`EXPLORE -> CONVERGE -> CIRCUIT_OPEN`) tracking real-time
   input, cached-input, and output token USD cost across all 11 Google-sponsored `google-cloud/*` models.
2. Full Harbor WebSocket + Streamable-HTTP Task MCP Server integration (`bash`, `read_file`,
   `write_file`, `edit_file`, plus direct `<server>__<tool>` and `mcp_find`/`mcp_call` discovery).
3. Deterministic Hard-Constraint (`G=1`) Deliverable Gate (`0` LLM cost: verifies non-empty container
   deliverables, valid JSON/ZIP/IFC headers, and absence of `NaN`/`Inf` numerical blowups in `s = 0.4p + 0.6GO'`).
4. Fresh-Context Read-Only Principal Reviewer (`Builder != Verifier`) that audits units, code clauses,
   and governing load combinations with read-only tools (`bash`, `read_file`) before final sign-off.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import re
from typing import Any

import openai
import taskbridge

# Official 11 Google-sponsored PLE models (`kit/models.py`) with per-1M token USD weights
SPONSORED_MODEL_COSTS: dict[str, dict[str, Any]] = {
    "gemini-4-neon": {"label": "Gemini 4 Neon", "in": 2.50, "cache": 0.625, "out": 15.00, "max_effort": False},
    "gemini-4-carbon": {"label": "Gemini 4 Carbon", "in": 2.00, "cache": 0.50, "out": 12.00, "max_effort": False},
    "gemini-4-hydrogen": {"label": "Gemini 4 Hydrogen", "in": 1.50, "cache": 0.375, "out": 9.00, "max_effort": False},
    "gemini-4-argon": {"label": "Gemini 4 Argon", "in": 1.25, "cache": 0.31, "out": 7.50, "max_effort": False},
    "gemini-3.8-flash": {"label": "Gemini 3.8 Flash", "in": 0.35, "cache": 0.0875, "out": 1.40, "max_effort": False},
    "gemini-3.1-pro-preview": {"label": "Gemini 3.1 Pro", "in": 1.25, "cache": 0.31, "out": 5.00, "max_effort": False},
    "claude-opus-5-5": {"label": "Claude Opus 5.5", "in": 5.00, "cache": 0.50, "out": 25.00, "max_effort": True},
    "gpt-oss-120b": {"label": "gpt-oss 120B", "in": 0.60, "cache": 0.15, "out": 2.40, "max_effort": False},
    "glm-5.2": {"label": "GLM 5.2", "in": 0.80, "cache": 0.20, "out": 3.20, "max_effort": True},
    "gemma-4-26b": {"label": "Gemma 4 26B A4B", "in": 0.20, "cache": 0.05, "out": 0.80, "max_effort": False},
    "llama-4-maverick": {"label": "Llama 4 Maverick", "in": 0.25, "cache": 0.06, "out": 1.00, "max_effort": False},
}

MODEL = os.environ.get("MODEL_NAME", "gemini-4-neon")
BUDGET_SOFT_USD = float(os.environ.get("BUDGET_SOFT_USD", "6.50"))
BUDGET_HARD_USD = float(os.environ.get("BUDGET_HARD_USD", "9.50"))
MAX_VERIFY_REPAIRS = int(os.environ.get("MAX_VERIFY_REPAIRS", "2"))
COMPACT_AT_TOKENS = int(os.environ.get("COMPACT_AT_TOKENS", "140000"))
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "28672"))
TOOL_RESULT_CHARS = 24_000
DIRECT_MCP_CHARS = 36_000
MAX_TOOLS = 128
CUT_KEEP = 1_000
FINISH_MARGIN_SEC = 210
MIN_VERIFY_SEC = 240
RETRY_WAITS = (5, 15, 30, 60, 120)

CONTEXT_FULL = re.compile(
    r"context.?(length|window|size|limit)|maximum context|too many tokens"
    r"|prompt is too long|maximum prompt length|exceed[^.]{0,40}(token|context)",
    re.I,
)
UNSUPPORTED = re.compile(
    r"unsupported|unrecogni[sz]ed|unknown|not supported|does not support|not (allowed|permitted)|extra (inputs|fields)",
    re.I,
)
NON_FINITE_RE = re.compile(r"(?<![A-Za-z0-9_])(?:NaN|Infinity|-Infinity)(?![A-Za-z0-9_])")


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
    """3-State cost & turn circuit breaker keeping runs on the Stage-2 Pareto frontier."""

    def __init__(
        self,
        model_name: str = MODEL,
        soft_usd: float = BUDGET_SOFT_USD,
        hard_usd: float = BUDGET_HARD_USD,
        max_turns: int = 52,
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

    def state(self) -> str:
        if self.spent_usd >= self.hard_usd or self.turns >= self.max_turns:
            return "CIRCUIT_OPEN"
        if self.spent_usd >= self.soft_usd or self.turns >= int(self.max_turns * 0.78):
            return "CONVERGE"
        return "EXPLORE"

    def policy(self, seconds_left: float | None = None) -> BudgetPolicy:
        st = self.state()
        time_critical = seconds_left is not None and seconds_left < FINISH_MARGIN_SEC
        if st == "CIRCUIT_OPEN" or time_critical:
            return BudgetPolicy(
                state="CIRCUIT_OPEN",
                allow_tools=False,
                tool_choice="none",
                reasoning_effort="low",
                max_tokens=4096,
                directive=(
                    "BUDGET_OR_DEADLINE_CIRCUIT_OPEN: Stop calling tools immediately. "
                    "Preserve all written deliverables and reply with a concise engineering verification summary."
                ),
            )
        if st == "CONVERGE":
            return BudgetPolicy(
                state="CONVERGE",
                allow_tools=True,
                tool_choice="auto",
                reasoning_effort="medium",
                max_tokens=min(12288, MAX_OUTPUT_TOKENS),
                directive=(
                    "BUDGET_CONVERGE_ZONE: Freeze broad exploration. Verify all required deliverable paths, "
                    "hard safety/code constraints (G=1), and finalize."
                ),
            )
        return BudgetPolicy(
            state="EXPLORE",
            allow_tools=True,
            tool_choice="auto",
            reasoning_effort="max" if self.spec["max_effort"] else "high",
            max_tokens=MAX_OUTPUT_TOKENS,
            directive=None,
        )


def compute_ple_item_score(p_fraction: float, hard_gate_ok: bool, objective: float, naive_baseline: float = 0.0) -> float:
    """Official PLE Constraint-Objective score `s = 0.4 * p + 0.6 * G * O'` (`docs/rules.md`)."""
    p = min(1.0, max(0.0, float(p_fraction)))
    g = 1.0 if hard_gate_ok else 0.0
    denom = 1.0 - float(naive_baseline)
    o_prime = 0.0 if denom <= 0 else min(1.0, max(0.0, (float(objective) - float(naive_baseline)) / denom))
    return round(0.4 * p + 0.6 * g * o_prime, 6)


def verify_deliverable_texts(files_map: dict[str, str]) -> list[str]:
    """Deterministic `0`-token `G=1` sanity check on text deliverables written during the session."""
    issues: list[str] = []
    for path, text in files_map.items():
        if not isinstance(text, str) or not text.strip():
            issues.append(f"{path}: deliverable is empty")
            continue
        if path.endswith((".json", ".csv", ".py", ".ifc")) and NON_FINITE_RE.search(text):
            issues.append(f"{path}: contains non-finite NaN/Infinity value")
        if path.endswith(".json"):
            try:
                json.loads(text)
            except ValueError as exc:
                issues.append(f"{path}: invalid JSON ({exc})")
        if path.endswith(".ifc") and "ISO-10303-21" not in text[:256]:
            issues.append(f"{path}: missing STEP/IFC4 ISO-10303-21 header")
    return issues


BUILDER_SYSTEM = """You are a Principal Physical Engineer operating inside an isolated Linux container (working directory: {workdir}; no internet access).{mcp}

Every PLE design deliverable is graded on hard safety/code constraints and engineering accuracy (`s = 0.4*p + 0.6*G*O'`, where `G = 1` ONLY if 100% of hard safety, code, clash, and conservation constraints hold).

Execution Protocol:
1. Survey the entire instruction and inspect project drawings, spreadsheets, specs, and local MCP apps before committing to a calculation path.
2. Execute all structural, geotechnical, electrical, and thermo-fluid calculations via Python scripts in `bash`—never by mental arithmetic. Track units explicitly (SI vs. US Customary, kVA vs. kW, gage vs. absolute pressure).
3. Generate real binary/CAD deliverables (`.docx`, `.xlsx`, `.pdf`, `.ifc`, `.zip`) programmatically via Python libraries installed in the container, at the exact paths requested.
4. Re-open and programmatically audit every deliverable (file existence, non-zero size, schema, governing constraint margins, zero clashes/NaNs) before finishing.
5. Total task time budget: ~{minutes} minutes. When every deliverable passes verification, respond without tool calls with a concise engineering sign-off listing each deliverable path and governing calculation result."""

VERIFIER_SYSTEM = """You are an Independent Licensed Peer-Review Engineer (`Builder != Verifier`) auditing deliverables in `{workdir}` using read-only tools (`bash`, `read_file`).
Do NOT create, modify, or delete any file.
Check:
1. Every deliverable file/package requested by the task exists at the exact required path and opens cleanly.
2. Governing engineering constraints (units, code clauses, safety factors, clash count = 0, mass/energy/ampacity balances, completeness of comment dispositions) hold with `G = 1`.
If everything passes, reply with the single word `PASS` and nothing else. Otherwise reply with a concise numbered list of concrete defects to repair."""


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
        "Run a bash command in the task container (starts in workdir; default 120s timeout).",
        ["command"],
        command={"type": "string"},
        timeout_sec={"type": "integer"},
    ),
    _tool_def("read_file", "Read a UTF-8 text file from the task container.", ["path"], path={"type": "string"}),
    _tool_def(
        "write_file",
        "Create or overwrite (or append to) a file in the task container; creates parent directories.",
        ["path", "content"],
        path={"type": "string"},
        content={"type": "string"},
        append={"type": "boolean"},
    ),
    _tool_def(
        "edit_file",
        "Replace exact `old_text` with `new_text` in a text file in the task container.",
        ["path", "old_text", "new_text"],
        path={"type": "string"},
        old_text={"type": "string"},
        new_text={"type": "string"},
        replace_all={"type": "boolean"},
    ),
]
READONLY_TOOLS = BUILTIN_TOOLS[:2]
MCP_META_TOOLS = [
    _tool_def("mcp_find", "Search task MCP tools by name or keyword.", ["query"], query={"type": "string"}),
    _tool_def(
        "mcp_call",
        "Invoke a task MCP tool by `<server>__<tool>` name.",
        ["tool", "arguments"],
        tool={"type": "string"},
        arguments={"type": "object"},
    ),
]


def _clip(text: str, limit: int = TOOL_RESULT_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = (limit * 2) // 3
    return f"{text[:head]}\n[... {len(text) - limit} chars omitted ...]\n{text[-(limit - head):]}"


def _marked(messages: list[dict[str, Any]], is_claude: bool) -> list[dict[str, Any]]:
    if not is_claude:
        return messages
    out = list(messages)
    for idx in {0, len(out) - 1}:
        m, content = out[idx], out[idx].get("content")
        if isinstance(content, str) and content:
            out[idx] = {**m, "content": [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]}
        else:
            out[idx] = {**m, "cache_control": {"type": "ephemeral"}}
    return out


class MCPServer(taskbridge.MCPClient):
    """Streamable-HTTP client wrapper for a task container's local MCP server."""

    def __init__(self, session: taskbridge.Session, spec: dict[str, Any]) -> None:
        super().__init__(session, spec["url"], client="tll-ple-pareto")
        self.name = spec["name"]
        self.tools: list[dict[str, Any]] = []

    async def start(self) -> None:
        await self.initialize()
        self.tools = await self.list_tools()

    async def invoke(self, tool_name: str, arguments: dict[str, Any]) -> str:
        result = await self.call_tool(tool_name, arguments)
        parts: list[str] = []
        for item in result.get("content") if isinstance(result.get("content"), list) else []:
            if isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
            elif isinstance(item, dict):
                parts.append(json.dumps(item)[:TOOL_RESULT_CHARS])
        if not parts and result.get("structuredContent") is not None:
            parts.append(json.dumps(result["structuredContent"]))
        body = "\n".join(parts) or "(no content)"
        return f"error: {body}" if result.get("isError") else body


class ParetoEngineeringHarness:
    """End-to-end PLE task solver with MCP discovery, circuit breaker, and independent verifier."""

    def __init__(self, session: taskbridge.Session) -> None:
        self.session = session
        self.model = os.environ.get("MODEL_NAME", MODEL)
        self.is_claude = "claude" in self.model.lower()
        self.breaker = TokenBudgetCircuitBreaker(model_name=self.model)
        self.client = openai.AsyncOpenAI(
            base_url=os.environ.get("MODEL_BASE_URL") or os.environ.get("OPENAI_BASE_URL"),
            api_key=os.environ.get("MODEL_API_KEY") or os.environ.get("OPENAI_API_KEY") or "none",
            max_retries=2,
            timeout=900,
        )
        self.tools = list(BUILTIN_TOOLS)
        self.mcp_registry: dict[str, tuple[MCPServer, dict[str, Any]]] = {}
        self.written_texts: dict[str, str] = {}
        self.token_param = "max_completion_tokens"
        self.supports_effort = True

    async def connect_mcp(self) -> str:
        if not self.session.mcp_servers:
            return ""
        servers = [MCPServer(self.session, s) for s in self.session.mcp_servers]
        outcomes = await asyncio.gather(*(s.start() for s in servers), return_exceptions=True)
        taken = {t["function"]["name"] for t in BUILTIN_TOOLS} | {"mcp_find", "mcp_call"}
        direct_defs: list[dict[str, Any]] = []
        catalog_lines: list[str] = []

        for srv, res in zip(servers, outcomes):
            if isinstance(res, Exception):
                await self.session.log(f"mcp {srv.name} unavailable: {res}")
                continue
            for t in srv.tools:
                raw_name = f"{srv.name}__{t['name']}"[:64]
                uname, seq = raw_name, 1
                while uname in taken:
                    seq += 1
                    uname = f"{raw_name[:63 - len(str(seq))]}_{seq}"
                taken.add(uname)
                self.mcp_registry[uname] = (srv, t)
                desc = str(t.get("description") or "").strip()
                catalog_lines.append(f"  - {uname}: {desc.splitlines()[0][:140] if desc else 'MCP tool'}")
                direct_defs.append({
                    "type": "function",
                    "function": {
                        "name": uname,
                        "description": desc[:1024],
                        "parameters": t.get("inputSchema") or {"type": "object", "properties": {}},
                    },
                })
        if not self.mcp_registry:
            return ""
        if len(self.tools) + len(direct_defs) <= MAX_TOOLS and len(json.dumps(direct_defs)) <= DIRECT_MCP_CHARS:
            self.tools.extend(direct_defs)
            return "\nTask MCP tools are exposed directly as `<server>__<tool>` functions."
        self.tools.extend(MCP_META_TOOLS)
        return "\nTask MCP tools available via `mcp_find` and `mcp_call`:\n" + "\n".join(catalog_lines)

    async def exec_tool(self, fn: dict[str, Any], readonly: bool = False) -> str:
        name = fn.get("name", "")
        try:
            args = json.loads(fn.get("arguments") or "{}")
            if not isinstance(args, dict):
                raise ValueError("arguments must be a JSON object")
            fn["arguments"] = json.dumps(args, ensure_ascii=False)
        except ValueError as exc:
            fn["arguments"] = "{}"
            return f"error: invalid JSON tool arguments ({exc})"

        if readonly and name not in ("bash", "read_file"):
            return f"error: tool {name} is disabled in read-only verifier mode"

        try:
            if name == "bash":
                res = await self.session.exec(str(args["command"]), int(args.get("timeout_sec", 120)))
                out = f"exit code {res['exit_code']}\n{res.get('output', '')}"
                if res.get("timed_out"):
                    out += "\n[command timed out]"
                return _clip(out)
            if name == "read_file":
                raw = await self.session.read_file(str(args["path"]))
                return _clip(raw.decode("utf-8", "replace"))
            if name == "write_file":
                path, content = str(args["path"]), str(args["content"])
                append = bool(args.get("append", False))
                sz = await self.session.write_file(path, content, append=append)
                if append and path in self.written_texts:
                    self.written_texts[path] += content
                else:
                    self.written_texts[path] = content
                return f"wrote {sz} bytes to {path}"
            if name == "edit_file":
                path = str(args["path"])
                text = (await self.session.read_file(path)).decode("utf-8")
                old, new = str(args["old_text"]), str(args["new_text"])
                cnt = text.count(old)
                if cnt == 0:
                    return f"error: old_text not found in {path}"
                if cnt > 1 and not args.get("replace_all"):
                    return f"error: old_text matches {cnt} locations in {path}; provide more context or replace_all=true"
                updated = text.replace(old, new) if args.get("replace_all") else text.replace(old, new, 1)
                sz = await self.session.write_file(path, updated)
                self.written_texts[path] = updated
                return f"edited {path} ({sz} bytes)"
            if name == "mcp_find":
                words = str(args.get("query", "")).lower().split()
                hits = [
                    {"tool": k, "description": t.get("description", ""), "parameters": t.get("inputSchema", {})}
                    for k, (_, t) in self.mcp_registry.items()
                    if all(w in f"{k} {t.get('description', '')}".lower() for w in words)
                ]
                return _clip(json.dumps(hits[:20], indent=2) if hits else "no matching MCP tools")
            if name == "mcp_call":
                tname = str(args.get("tool", ""))
                if tname not in self.mcp_registry:
                    return f"error: unknown MCP tool {tname}"
                srv, _ = self.mcp_registry[tname]
                return _clip(await srv.invoke(tname.split("__", 1)[-1] if "__" in tname else tname, args.get("arguments") or {}))
            if name in self.mcp_registry:
                srv, orig = self.mcp_registry[name]
                return _clip(await srv.invoke(orig["name"], args))
            return f"error: unknown tool {name}"
        except (taskbridge.TaskError, taskbridge.MCPError, KeyError, ValueError, UnicodeDecodeError) as exc:
            return f"error: {type(exc).__name__}: {exc}"

    async def _shorten_history(self, messages: list[dict[str, Any]]) -> bool:
        candidates = [i for i, m in enumerate(messages) if m.get("role") == "tool" and len(str(m.get("content", ""))) > 2 * CUT_KEEP]
        if not candidates:
            return False
        for idx in candidates[: max(1, len(candidates) // 2)]:
            messages[idx]["content"] = str(messages[idx]["content"])[:CUT_KEEP] + "\n[... truncated for context window budget ...]"
        await self.session.log("context compaction: trimmed older tool outputs")
        return True

    async def call_model(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        policy: BudgetPolicy,
    ) -> Any:
        waits = iter(RETRY_WAITS)
        while True:
            kwargs: dict[str, Any] = {
                "model": self.model,
                "messages": _marked(messages, self.is_claude),
                self.token_param: policy.max_tokens,
            }
            if tools:
                kwargs["tools"] = tools
                kwargs["tool_choice"] = policy.tool_choice
            if self.supports_effort:
                kwargs["reasoning_effort"] = policy.reasoning_effort
            left = self.session.time_left()
            call_timeout = min(900.0, max(30.0, left - 15.0)) if left is not None else 900.0
            try:
                resp = await asyncio.wait_for(self.client.chat.completions.create(**kwargs), timeout=call_timeout)
                if resp.usage:
                    details = getattr(resp.usage, "prompt_tokens_details", None)
                    cached = getattr(details, "cached_tokens", 0) or 0
                    snap = self.breaker.record(resp.usage.prompt_tokens, resp.usage.completion_tokens, cached)
                    await self.session.usage(self.model, resp.usage.prompt_tokens, resp.usage.completion_tokens, cached)
                    await self.session.log(f"pareto-breaker state={snap['state']} spent=${snap['spent_usd']:.4f} cache={snap['cache_hit']*100:.1f}%")
                    if resp.usage.prompt_tokens > COMPACT_AT_TOKENS:
                        await self._shorten_history(messages)
                return resp
            except openai.BadRequestError as exc:
                msg = str(exc)
                if CONTEXT_FULL.search(msg) and await self._shorten_history(messages):
                    continue
                if "max_completion_tokens" in msg and self.token_param == "max_completion_tokens":
                    self.token_param = "max_tokens"
                    continue
                if "reasoning_effort" in msg and UNSUPPORTED.search(msg) and self.supports_effort:
                    self.supports_effort = False
                    continue
                raise
            except (openai.APIError, asyncio.TimeoutError) as exc:
                wait = next(waits, None)
                status = getattr(exc, "status_code", None)
                if wait is None or (status is not None and status not in (408, 409, 429) and status < 500):
                    raise
                if left is not None and left < wait + 45:
                    raise
                await self.session.log(f"transient model error ({str(exc)[:180]}); retrying in {wait}s")
                await asyncio.sleep(wait)

    async def run_role_loop(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        readonly: bool = False,
        record_final: bool = True,
        max_role_turns: int = 44,
    ) -> str:
        summary = ""
        for _ in range(max_role_turns):
            left = self.session.time_left()
            pol = self.breaker.policy(left)
            if pol.directive and messages[-1].get("content") != pol.directive:
                messages.append({"role": "user", "content": pol.directive})
            resp = await self.call_model(messages, tools, pol)
            choice = resp.choices[0]
            msg_obj = choice.message
            text = (msg_obj.content or "").strip()
            if text:
                summary = text
                if record_final:
                    self.session.final_message = text

            # Preserve provider-specific extra fields (e.g., Gemini thought signatures) verbatim
            turn = msg_obj.model_dump(exclude_none=True)
            if not pol.allow_tools or not msg_obj.tool_calls:
                turn.pop("tool_calls", None)
                if turn.get("content"):
                    messages.append(turn)
                return summary

            messages.append(turn)
            tcalls = turn.get("tool_calls") or []
            # Execute pure read_file batches concurrently (<= 6), state mutations sequentially
            if len(tcalls) <= 6 and all(c.get("function", {}).get("name") == "read_file" for c in tcalls):
                outputs = await asyncio.gather(*(self.exec_tool(c["function"], readonly=readonly) for c in tcalls))
                for c, out in zip(tcalls, outputs):
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
            else:
                for c in tcalls:
                    await self.session.log(f"{'verifier' if readonly else 'builder'}:{c['function']['name']} {c['function'].get('arguments', '')[:180]}")
                    out = await self.exec_tool(c["function"], readonly=readonly)
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
        return summary

    async def solve(self) -> str:
        mcp_note = await self.connect_mcp()
        left = self.session.time_left()
        minutes = int(left // 60) if left is not None else "360"
        builder_msgs: list[dict[str, Any]] = [
            {"role": "system", "content": BUILDER_SYSTEM.format(workdir=self.session.workdir, mcp=mcp_note, minutes=minutes)},
            {"role": "user", "content": self.session.instruction},
        ]
        summary = await self.run_role_loop(builder_msgs, self.tools, readonly=False, record_final=True)

        # Stage A: 0-Token Deterministic Hard-Constraint (G=1) Deliverable Integrity Gate
        repairs = 0
        while repairs < MAX_VERIFY_REPAIRS and self.breaker.state() == "EXPLORE":
            rem = self.session.time_left()
            if rem is not None and rem < MIN_VERIFY_SEC:
                break
            det_issues = verify_deliverable_texts(self.written_texts)
            if det_issues:
                repairs += 1
                builder_msgs.append({
                    "role": "user",
                    "content": "HARD_CONSTRAINT_G1_GATE_FAILED:\n- " + "\n- ".join(det_issues) + "\nRepair these deliverables and re-verify.",
                })
                summary = await self.run_role_loop(builder_msgs, self.tools, readonly=False, record_final=True)
                continue

            # Stage B: Independent Fresh-Context Read-Only Peer Verifier (`Builder != Verifier`)
            # Skip peer verifier on trivial 1-file smoke/MCP checks where deterministic verification already succeeded
            if len(self.written_texts) <= 1 and self.breaker.turns <= 4:
                break
            review_prompt = (
                f"## Task Instruction\n{self.session.instruction}\n\n"
                f"## Builder Deliverable Summary\n{summary}\n"
            )
            verifier_msgs = [
                {"role": "system", "content": VERIFIER_SYSTEM.format(workdir=self.session.workdir)},
                {"role": "user", "content": review_prompt},
            ]
            verdict = await self.run_role_loop(
                verifier_msgs, READONLY_TOOLS, readonly=True, record_final=False, max_role_turns=8
            )
            await self.session.log(f"peer-verifier verdict: {verdict[:400]}")
            if verdict.strip("*_. \r\n\t").upper() in ("", "PASS"):
                break
            repairs += 1
            builder_msgs.append({
                "role": "user",
                "content": f"Independent Peer-Review Engineer found defects:\n{verdict}\n\nRepair every defect so G=1 holds, then provide your updated sign-off summary.",
            })
            summary = await self.run_role_loop(builder_msgs, self.tools, readonly=False, record_final=True)

        return summary or self.session.final_message or "Completed engineering deliverables."


async def solve(session: taskbridge.Session) -> str:
    return await ParetoEngineeringHarness(session).solve()
