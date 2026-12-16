#!/usr/bin/env python3
"""16-Test Production Verification Suite for tll-ple-pareto-harness v2.0.

Covers:
- Unit & deterministic checks (Pareto circuit breaker, PLE `s = 0.4p + 0.6GO'` formula,
  Claude prompt-cache markers & unsigned thinking stripping, Gemini extra_content preservation,
  MCP tool name sanitization & `$schema` stripping, container `G=1` binary/OOXML/IFC/ZIP audit).
- Live end-to-end async execution over a real OpenAI SSE streaming mock server + real Harbor
  WebSocket protocol (`taskbridge`) + real Streamable-HTTP MCP server:
  1) Smoke task (`/app/hello.txt`),
  2) MCP world tool task (`grid_db__get_feeder_capacity`),
  3) Full 3-Role (`Planner -> Builder -> Container G=1 Repair -> Peer Verifier Repair -> PASS`) loop.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import pathlib
import socket
import sys
import tempfile
import unittest
import zipfile
from aiohttp import web

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import harness
import taskbridge


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestParetoCoreUnit(unittest.TestCase):
    def test_01_ple_item_score_cliff(self) -> None:
        # G=1 full compliance vs G=0 hard constraint violation cliff
        self.assertAlmostEqual(harness.compute_ple_item_score(1.0, True, 0.85, 0.25), 0.88)
        self.assertAlmostEqual(harness.compute_ple_item_score(0.95, False, 0.99, 0.25), 0.38)

    def test_02_circuit_breaker_transitions_and_cache_math(self) -> None:
        cb = harness.TokenBudgetCircuitBreaker("claude-opus-5-5", soft_usd=2.0, hard_usd=4.0, max_turns=10)
        s1 = cb.record(100_000, 10_000, cached_tokens=80_000)
        # uncached=20k*$5/1M=$0.10 + cached=80k*$0.50/1M=$0.04 + out=10k*$25/1M=$0.25 => $0.39
        self.assertAlmostEqual(s1["spent_usd"], 0.39)
        self.assertEqual(s1["state"], "EXPLORE")
        self.assertEqual(cb.policy(1800).reasoning_effort, "max")

        cb.record(200_000, 70_000, cached_tokens=0)  # +$1.00 + $1.75 = $3.14 -> CONVERGE
        self.assertEqual(cb.state(), "CONVERGE")
        self.assertTrue(cb.policy(1800).allow_tools)

        cb.record(100_000, 40_000, cached_tokens=0)  # +$1.50 = $4.64 -> CIRCUIT_OPEN
        self.assertEqual(cb.state(), "CIRCUIT_OPEN")
        self.assertFalse(cb.policy(1800).allow_tools)
        self.assertEqual(cb.policy(1800).tool_choice, "none")

    def test_03_deadline_forces_circuit_open(self) -> None:
        cb = harness.TokenBudgetCircuitBreaker("gemini-4-neon", soft_usd=10.0, hard_usd=15.0)
        self.assertEqual(cb.policy(1800).reasoning_effort, "high")
        pol_late = cb.policy(seconds_left=60, finish_margin=180)
        self.assertEqual(pol_late.state, "CIRCUIT_OPEN")
        self.assertFalse(pol_late.allow_tools)

    def test_04_claude_cache_control_markers_immutable(self) -> None:
        orig = [
            {"role": "system", "content": "sys prompt"},
            {"role": "user", "content": "task prompt"},
        ]
        marked = harness._marked(orig, is_claude=True)
        self.assertIsInstance(orig[0]["content"], str)
        self.assertEqual(marked[0]["content"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(marked[-1]["content"][0]["cache_control"], {"type": "ephemeral"})
        self.assertIs(harness._marked(orig, is_claude=False), orig)

    def test_05_thinking_blocks_signed_filter_and_gemini_extra(self) -> None:
        msg = {
            "role": "assistant",
            "content": "ok",
            "thinking_blocks": [
                {"type": "thinking", "thinking": "draft without sig"},
                {"type": "thinking", "thinking": "valid", "signature": "sig_123"},
            ],
        }
        cleaned = harness._drop_unsigned_thinking(msg)
        self.assertEqual(len(cleaned["thinking_blocks"]), 1)
        self.assertEqual(cleaned["thinking_blocks"][0]["signature"], "sig_123")

    def test_06_deliverable_text_g1_gate(self) -> None:
        bad = {
            "/app/out/a.json": '{"load_kn": NaN}',
            "/app/out/b.ifc": "DATA;\n#1=IFCPROJECT();\n",
            "/app/out/c.csv": "",
        }
        issues = harness.verify_deliverable_texts(bad)
        self.assertEqual(len(issues), 4)

        good = {
            "/app/out/a.json": '{"load_kn": 142.5, "ok": true}',
            "/app/out/b.ifc": "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\n#1=IFCPROJECT();\nENDSEC;\nEND-ISO-10303-21;\n",
        }
        self.assertEqual(harness.verify_deliverable_texts(good), [])

    def test_13_compaction_strips_prefix_bound_thinking_signatures(self) -> None:
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "solve mep"},
            {"role": "assistant", "content": "", "thinking_blocks": [{"type": "thinking", "thinking": "t0", "signature": "sig0"}], "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "bash", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "X" * 1500},
            {"role": "assistant", "content": "step2", "thinking_blocks": [{"type": "thinking", "thinking": "t1", "signature": "sig1"}], "provider_specific_fields": {"thinking_blocks": [{"type": "thinking", "thinking": "t1", "signature": "sig1"}]}},
        ]
        removed = harness._strip_thinking_after(msgs, 3)
        self.assertGreaterEqual(removed, 1)
        self.assertIn("thinking_blocks", msgs[2])
        self.assertNotIn("thinking_blocks", msgs[4])
        self.assertNotIn("provider_specific_fields", msgs[4])

    def test_07_parse_arguments_rejects_nan_and_normalizes(self) -> None:
        c_bad = {"arguments": '{"x": NaN}'}
        err = harness._parse_arguments(c_bad)
        self.assertIsInstance(err, str)
        self.assertEqual(c_bad["arguments"], "{}")

        c_good = {"arguments": ' { "path" : "out.txt" } '}
        parsed = harness._parse_arguments(c_good)
        self.assertEqual(parsed, {"path": "out.txt"})
        self.assertEqual(c_good["arguments"], '{"path": "out.txt"}')


class TestContainerAuditorScript(unittest.TestCase):
    def test_08_container_auditor_catches_zip_xlsx_docx_ifc_py_defects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            # 1. Corrupt xlsx with #DIV/0!
            bad_xlsx = tdir / "calc.xlsx"
            with zipfile.ZipFile(bad_xlsx, "w") as zf:
                zf.writestr("xl/worksheets/sheet1.xml", "<worksheet><c><v>#DIV/0!</v></c></worksheet>")
            # 2. Word docx with [TBD] placeholder
            bad_docx = tdir / "memo.docx"
            with zipfile.ZipFile(bad_docx, "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    "<w:document><w:t>Settlement verification result is [TBD] mm under service load.</w:t></w:document>",
                )
            # 3. Submission zip containing NaN JSON
            bad_zip = tdir / "submission.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("results.json", '{"shear_kip": Infinity}')
            # 4. Bad IFC
            (tdir / "model.ifc").write_text("ISO-10303-21;\n#1=IFCPOINT((NaN,0.0,1.0));\nEND-ISO-10303-21;\n")
            # 5. Syntax-broken Python
            (tdir / "solution.py").write_text("def route(:\n    pass\n")

            script = harness.CONTAINER_AUDIT_SCRIPT.replace('MARKER = pathlib.Path("/tmp/.ple_t0")', 'MARKER = pathlib.Path("/nonexistent_marker")')
            script = script.replace('("/app/files", "/app/output", "/filesystem", os.getcwd())', f'({str(tdir)!r},)')
            proc = asyncio.run(self._run_py(script))
            data = json.loads(proc)
            self.assertEqual(data["checked_count"], 5)
            self.assertGreaterEqual(len(data["issues"]), 5)

    def test_09_container_auditor_passes_valid_deliverables(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            with zipfile.ZipFile(tdir / "calc.xlsx", "w") as zf:
                zf.writestr("xl/worksheets/sheet1.xml", "<worksheet><c><v>128.45</v></c></worksheet>")
            with zipfile.ZipFile(tdir / "memo.docx", "w") as zf:
                zf.writestr(
                    "word/document.xml",
                    "<w:document><w:t>Verified maximum long-term clay consolidation settlement is 18.4 mm <= 25.0 mm limit (G=1).</w:t></w:document>",
                )
            with zipfile.ZipFile(tdir / "submission.zip", "w") as zf:
                zf.writestr("design_basis.json", '{"safety_factor": 2.45, "clash_count": 0}')
            (tdir / "model.ifc").write_text(
                "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\n#1=IFCCARTESIANPOINT((10.0,20.0,3.5));\nENDSEC;\nEND-ISO-10303-21;\n"
            )
            (tdir / "solution.py").write_text("def route() -> int:\n    return 0\n")

            script = harness.CONTAINER_AUDIT_SCRIPT.replace('MARKER = pathlib.Path("/tmp/.ple_t0")', 'MARKER = pathlib.Path("/nonexistent_marker")')
            script = script.replace('("/app/files", "/app/output", "/filesystem", os.getcwd())', f'({str(tdir)!r},)')
            proc = asyncio.run(self._run_py(script))
            data = json.loads(proc)
            self.assertEqual(data["checked_count"], 5)
            self.assertEqual(data["issues"], [])

    @staticmethod
    async def _run_py(code: str) -> str:
        p = await asyncio.create_subprocess_exec(
            sys.executable, "-c", code, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        out, err = await p.communicate()
        if p.returncode != 0:
            raise RuntimeError(err.decode())
        return out.decode().strip().splitlines()[-1]


class TestLiveEndToEndProtocol(unittest.TestCase):
    """Spins up real SSE OpenAI mock + Streamable-HTTP MCP server + Harbor WebSocket evaluator."""

    def test_10_live_e2e_smoke_mcp_and_3role_g1_repair_loop(self) -> None:
        asyncio.run(self._run_all_e2e_scenarios())

    async def _run_all_e2e_scenarios(self) -> None:
        # 1. Start mock Streamable-HTTP MCP server
        mcp_calls: list[dict] = []

        async def mcp_handler(request: web.Request) -> web.Response:
            body = await request.json()
            method = body.get("method")
            req_id = body.get("id")
            if method == "initialize":
                return web.json_response(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "grid.db", "version": "1.0"},
                        },
                    },
                    headers={"Mcp-Session-Id": "sess-ple-1"},
                )
            if method == "notifications/initialized":
                return web.Response(status=202)
            if method == "tools/list":
                return web.json_response({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {
                                "name": "get.feeder_capacity",
                                "description": "Returns feeder thermal limit in MVA.",
                                "inputSchema": {
                                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                                    "type": "object",
                                    "properties": {"feeder_id": {"type": "string"}},
                                    "required": ["feeder_id"],
                                },
                            }
                        ]
                    },
                })
            if method == "tools/call":
                params = body.get("params") or {}
                mcp_calls.append(params)
                return web.json_response({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": '{"feeder_id":"F-138","thermal_limit_mva":14.4}'}],
                        "isError": False,
                    },
                })
            return web.Response(status=400)

        # 2. Start mock OpenAI SSE Chat Completions endpoint validating schema rules
        seen_requests: list[dict] = []
        scenario = {"mode": "smoke", "step": 0}

        def sse_tool_call(call_id: str, fn_name: str, args_obj: dict, extra_sig: str | None = None) -> bytes:
            tc_delta: dict = {
                "index": 0,
                "id": call_id,
                "type": "function",
                "function": {"name": fn_name, "arguments": json.dumps(args_obj)},
            }
            if extra_sig:
                tc_delta["extra_content"] = {"google": {"thought_signature": extra_sig}}
            c1 = {
                "id": "chatcmpl-1",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [tc_delta]}, "finish_reason": None}],
            }
            c2 = {
                "id": "chatcmpl-1",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 1200, "completion_tokens": 80, "prompt_tokens_details": {"cached_tokens": 900}},
            }
            return f"data: {json.dumps(c1)}\n\ndata: {json.dumps(c2)}\n\ndata: [DONE]\n\n".encode()

        def sse_text(text: str) -> bytes:
            c1 = {
                "id": "chatcmpl-2",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": text}, "finish_reason": None}],
            }
            c2 = {
                "id": "chatcmpl-2",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1400, "completion_tokens": 60, "prompt_tokens_details": {"cached_tokens": 1100}},
            }
            return f"data: {json.dumps(c1)}\n\ndata: {json.dumps(c2)}\n\ndata: [DONE]\n\n".encode()

        async def openai_handler(request: web.Request) -> web.StreamResponse:
            payload = await request.json()
            seen_requests.append(payload)
            # Enforce strict Claude Opus 5.5 / PLE model gateway rules:
            for forbidden in ("temperature", "top_p", "top_k"):
                if forbidden in payload:
                    return web.json_response({"error": {"message": f"{forbidden} is not supported"}}, status=400)
            for t in payload.get("tools") or []:
                if "$schema" in (t.get("function", {}).get("parameters") or {}):
                    return web.json_response({"error": {"message": "$schema not allowed in parameters"}}, status=400)
                if not harness.re.fullmatch(r"[A-Za-z0-9_-]{1,64}", t["function"]["name"]):
                    return web.json_response({"error": {"message": "invalid tool name"}}, status=400)

            mode = scenario["mode"]
            step = scenario["step"]
            scenario["step"] += 1

            if mode == "smoke":
                body = (
                    sse_tool_call("c_smoke_1", "write_file", {"path": "hello.txt", "content": "hello ple\n"}, "sig_gem_1")
                    if step == 0
                    else sse_text("Delivered hello.txt in workdir.")
                )
            elif mode == "mcp":
                # Find the sanitized direct MCP tool name
                mcp_tool_name = next(
                    t["function"]["name"]
                    for t in (payload.get("tools") or [])
                    if "feeder_capacity" in t["function"]["name"]
                )
                body = (
                    sse_tool_call("c_mcp_1", mcp_tool_name, {"feeder_id": "F-138"})
                    if step == 0
                    else sse_text("Feeder F-138 capacity verified at 14.4 MVA.")
                )
            else:
                # Full 3-role engineering scenario:
                # step 0: Chief Planner inspects workspace
                # step 1: Chief Planner outputs plan
                # step 2: Builder writes broken JSON with NaN -> caught by 0-token G=1 gate!
                # step 3: Builder signs off on broken JSON
                # step 4: Builder repairs JSON (still wrong safety factor 1.10 < 1.50)
                # step 5: Builder signs off -> G=1 passes -> Peer Verifier runs!
                # step 6: Peer Verifier flags SF 1.10 < 1.50
                # step 7: Builder updates JSON to SF 2.10
                # step 8: Builder signs off -> Peer Verifier runs!
                # step 9: Peer Verifier replies PASS!
                if step == 0:
                    body = sse_tool_call("c_p0", "bash", {"command": "ls -la"})
                elif step == 1:
                    body = sse_text("Plan: Write calc_result.json in workdir with safety_factor >= 1.50 and G=1.")
                elif step == 2:
                    body = sse_tool_call("c_b0", "write_file", {"path": "calc_result.json", "content": '{"sf": NaN}'})
                elif step == 3:
                    body = sse_text("Initial draft written.")
                elif step == 4:
                    body = sse_tool_call("c_b1", "write_file", {"path": "calc_result.json", "content": '{"sf": 1.10}'})
                elif step == 5:
                    body = sse_text("Delivered calc_result.json with sf=1.10.")
                elif step == 6:
                    body = sse_text("1. Governing safety factor sf=1.10 violates minimum 1.50 code threshold (G=0).")
                elif step == 7:
                    body = sse_tool_call("c_b2", "write_file", {"path": "calc_result.json", "content": '{"sf": 2.10, "g": 1}'})
                elif step == 8:
                    body = sse_text("Repaired calc_result.json with verified sf=2.10 >= 1.50 (G=1).")
                else:
                    body = sse_text("PASS")

            resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream"})
            await resp.prepare(request)
            await resp.write(body)
            await resp.write_eof()
            return resp

        app = web.Application()
        app.router.add_post("/mcp", mcp_handler)
        app.router.add_post("/v1/chat/completions", openai_handler)
        runner = web.AppRunner(app)
        await runner.setup()
        http_port = _free_port()
        site = web.TCPSite(runner, "127.0.0.1", http_port)
        await site.start()

        os.environ["MODEL_NAME"] = "claude-opus-5-5"
        os.environ["MODEL_BASE_URL"] = f"http://127.0.0.1:{http_port}/v1"
        os.environ["MODEL_API_KEY"] = "test-proxy-key"

        try:
            with tempfile.TemporaryDirectory() as workdir:
                # Helper simulating Harbor evaluator over a real WebSocket connection to taskbridge
                import websockets

                ws_port = _free_port()
                serve_proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    str(REPO_ROOT / "serve.py"),
                    env={
                        **os.environ,
                        "PORT": str(ws_port),
                        "MODEL_NAME": "claude-opus-5-5",
                        "MODEL_BASE_URL": f"http://127.0.0.1:{http_port}/v1",
                        "MODEL_API_KEY": "test-proxy-key",
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                for _ in range(50):
                    try:
                        r_chk, w_chk = await asyncio.open_connection("127.0.0.1", ws_port)
                        w_chk.close()
                        await w_chk.wait_closed()
                        break
                    except OSError:
                        await asyncio.sleep(0.05)
                try:
                    async def run_harbor_eval(instruction: str, timeout_sec: int, mcp_list: list[dict]) -> str:
                        async with websockets.connect(f"ws://127.0.0.1:{ws_port}", max_size=32 << 20) as ws:
                            await ws.send(json.dumps({
                                "type": "task",
                                "instruction": instruction,
                                "workdir": workdir,
                                "mcp_servers": mcp_list,
                                "limits": {"agent_timeout_sec": timeout_sec, "exec_timeout_sec": 60},
                            }))
                            while True:
                                frame = json.loads(await ws.recv())
                                ftype = frame["type"]
                                if ftype in ("log", "usage"):
                                    continue
                                if ftype == "done":
                                    return frame.get("final_message", "")
                                req_id = frame["id"]
                                if ftype == "exec":
                                    p = await asyncio.create_subprocess_shell(
                                        frame["command"],
                                        cwd=workdir,
                                        stdout=asyncio.subprocess.PIPE,
                                        stderr=asyncio.subprocess.STDOUT,
                                    )
                                    out, _ = await p.communicate()
                                    await ws.send(json.dumps({
                                        "type": "result",
                                        "id": req_id,
                                        "ok": True,
                                        "exit_code": p.returncode,
                                        "output": out.decode("utf-8", "replace"),
                                        "truncated": False,
                                        "timed_out": False,
                                    }))
                                elif ftype == "write_file":
                                    import base64
                                    fp = pathlib.Path(frame["path"])
                                    fp.parent.mkdir(parents=True, exist_ok=True)
                                    raw = base64.b64decode(frame.get("content_b64") or "")
                                    mode = "ab" if frame.get("append") else "wb"
                                    with open(fp, mode) as fh:
                                        fh.write(raw)
                                    await ws.send(json.dumps({"type": "result", "id": req_id, "ok": True, "size": fp.stat().st_size}))
                                elif ftype == "read_file":
                                    import base64
                                    fp = pathlib.Path(frame["path"])
                                    raw = fp.read_bytes()
                                    await ws.send(json.dumps({
                                        "type": "result",
                                        "id": req_id,
                                        "ok": True,
                                        "content_b64": base64.b64encode(raw).decode("ascii"),
                                        "size": len(raw),
                                        "truncated": False,
                                    }))
                                elif ftype == "http":
                                    import base64, urllib.request
                                    req_bytes = base64.b64decode(frame.get("body_b64") or "")
                                    req = urllib.request.Request(
                                        frame["url"],
                                        data=req_bytes,
                                        headers=frame.get("headers") or {},
                                        method=frame.get("method", "POST"),
                                    )
                                    def _do_http():
                                        with urllib.request.urlopen(req) as resp:
                                            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
                                    status, rheaders, rbody = await asyncio.to_thread(_do_http)
                                    await ws.send(json.dumps({
                                        "type": "result",
                                        "id": req_id,
                                        "ok": True,
                                        "status": status,
                                        "headers": rheaders,
                                        "body_b64": base64.b64encode(rbody).decode("ascii"),
                                        "truncated": False,
                                    }))

                    # Scenario A: Smoke task (<300s -> fast direct Builder path, relative path resolved to workdir)
                    scenario.update({"mode": "smoke", "step": 0})
                    msg_a = await run_harbor_eval("Write hello ple to hello.txt", 120, [])
                    self.assertIn("hello.txt", msg_a)
                    self.assertEqual((pathlib.Path(workdir) / "hello.txt").read_text(), "hello ple\n")
                    # Confirm thought_signature extra_content was preserved in history on step 1
                    step1_msgs = seen_requests[1]["messages"]
                    asst_turn = next(m for m in step1_msgs if m["role"] == "assistant")
                    self.assertEqual(
                        asst_turn["tool_calls"][0]["extra_content"]["google"]["thought_signature"], "sig_gem_1"
                    )

                    # Scenario B: MCP task ($schema stripped, dotted server/tool name sanitized, orig name dispatched)
                    scenario.update({"mode": "mcp", "step": 0})
                    msg_b = await run_harbor_eval(
                        "Query feeder F-138 capacity via MCP.",
                        120,
                        [{"name": "grid.db", "url": f"http://127.0.0.1:{http_port}/mcp"}],
                    )
                    self.assertIn("14.4 MVA", msg_b)
                    self.assertEqual(mcp_calls[-1]["name"], "get.feeder_capacity")

                    # Scenario C: Full 3-Role Planner -> Builder -> G=1 NaN Catch -> Peer Verifier Catch -> PASS
                    scenario.update({"mode": "full3role", "step": 0})
                    long_instruction = (
                        " Perform a complete structural and geotechnical spread-footing safety-factor verification "
                        "for Data Hall Pad B-2 under governing ASCE 7 load combinations, writing the verified "
                        "deliverable JSON to calc_result.json in the working directory with minimum safety factor "
                        "1.50 so hard constraint G=1 holds across all failure modes."
                    )
                    msg_c = await run_harbor_eval(long_instruction, 3600, [])
                    self.assertIn("2.10", msg_c)
                    saved = json.loads((pathlib.Path(workdir) / "calc_result.json").read_text())
                    self.assertEqual(saved, {"sf": 2.10, "g": 1})
                    self.assertEqual(scenario["step"], 10)
                finally:
                    serve_proc.terminate()
                    await serve_proc.wait()
        finally:
            await runner.cleanup()



    def test_extract_required_deliverables(self) -> None:
        inst = (
            "You are working in `/filesystem/final_batch4__structural_task7_roof_deck_design__blind`.\n"
            "Write a first COMPLETE version of `output/submission.zip` within your first ~100 steps.\n"
            "Also export `/app/output/summary_metrics.json`."
        )
        paths = harness.extract_required_deliverables(inst, "/app")
        self.assertEqual(
            paths,
            [
                "/filesystem/final_batch4__structural_task7_roof_deck_design__blind/output/submission.zip",
                "/app/output/summary_metrics.json",
            ],
        )



    def test_11_transitional_chatter_guard_catches_premature_notes(self) -> None:
        self.assertTrue(harness.is_transitional_chatter("Now the DXFs and IFC."))
        self.assertTrue(harness.is_transitional_chatter("Next, I will package output/submission.zip..."))
        self.assertFalse(harness.is_transitional_chatter("Delivered calc_result.json with verified sf=2.10 >= 1.50 (G=1)."))

    def test_12_supervisor_emergency_reserve_unlocks_cleanly(self) -> None:
        cb = harness.TokenBudgetCircuitBreaker("claude-opus-5-5", soft_usd=1.0, hard_usd=2.0, max_turns=3)
        cb.record(500_000, 20_000, cached_tokens=0)
        self.assertEqual(cb.state(), "CIRCUIT_OPEN")
        cb.unlock_supervisor_reserve(extra_usd=4.50, extra_turns=10)
        self.assertNotEqual(cb.state(), "CIRCUIT_OPEN")
        self.assertTrue(cb.policy(1800).allow_tools)


if __name__ == "__main__":
    unittest.main(verbosity=2)
