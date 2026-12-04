"""F3: the harness. A fake CLI replays a scripted event stream, so every watchdog rule, the timeout,
cancel, the budget and output validation are tested without a real model; the live test runs the
check role on the real CLIs (JOBSEEKER_LIVE=1). Invented data only."""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

from src.agent.harness.harness import Harness, Held
from src.agent.harness.role import RoleRegistry
from src.agent.LLM.engine import ClaudeEngine, CodexEngine
from src.agent.LLM.engine_catalog import EngineCatalog
from src.database.database import Database
from src.database.paths import Paths
from src.database.run_repository import RunRepository
from src.database.settings_repository import SettingsRepository

# replays the JSON lines in $FAKE_EVENTS, records its argv, optionally starts a child and sleeps
FAKE = """#!/usr/bin/env python3
import json, os, subprocess, sys, time
open(os.environ["FAKE_ARGV"], "w").write(json.dumps(sys.argv[1:]))
for line in open(os.environ["FAKE_EVENTS"]):
    print(line.strip(), flush=True)
if os.environ.get("FAKE_SLEEP"):
    child = subprocess.Popen(["sleep", "60"])
    open(os.environ["FAKE_CHILD"], "w").write(str(child.pid))
    time.sleep(float(os.environ["FAKE_SLEEP"]))
"""
OK_OUT = {"ok": True, "engine_note": "received"}
C_INIT = {"type": "system", "subtype": "init", "tools": ["StructuredOutput"], "mcp_servers": []}
C_TOOLS_INIT = {"type": "system", "subtype": "init", "tools": ["StructuredOutput", "mcp__jobseeker__get_profile"],
                "mcp_servers": [{"name": "jobseeker", "status": "connected"}]}
C_RESULT = {"type": "result", "subtype": "success", "is_error": False, "structured_output": OK_OUT}


def say(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def use(tool):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": {}}]}}


def codex_item(kind, item):
    return {"type": kind, "item": item}


class HarnessTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        for name in ("claude", "codex"):
            (d / name).write_text(FAKE)
            (d / name).chmod(0o755)
        roles = d / "roles"
        (roles / "prompts").mkdir(parents=True)
        (roles / "schemas").mkdir()
        schema = (Path("src/agent/harness/schemas/check.json")).read_text()
        for name in ("check", "probe"):
            (roles / "prompts" / f"{name}.md").write_text("Invented prompt for a test.")
            (roles / "schemas" / f"{name}.json").write_text(schema)
        self.paths = Paths(d / "data").create()
        db = Database(self.paths.db).migrate()
        self.settings = SettingsRepository(db)
        self.runs = RunRepository(db)
        self.catalog = EngineCatalog([ClaudeEngine(str(d / "claude")), CodexEngine(str(d / "codex"))], self.settings)
        self.harness = Harness(self.catalog, RoleRegistry({"check": ((), 3), "probe": (("get_profile",), 3)}, roles),
                               self.runs, self.settings, self.paths)
        self.events, self.argv, self.child = d / "events.jsonl", d / "argv.json", d / "child.pid"
        os.environ.update(FAKE_EVENTS=str(self.events), FAKE_ARGV=str(self.argv), FAKE_CHILD=str(self.child))
        os.environ.pop("FAKE_SLEEP", None)

    def tearDown(self):
        for k in ("FAKE_EVENTS", "FAKE_ARGV", "FAKE_CHILD", "FAKE_SLEEP"):
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def script(self, *events):
        self.events.write_text("\n".join(json.dumps(e) if isinstance(e, dict) else e for e in events) + "\n")

    def go(self, role="check", **kw):
        run, out = self.harness.run(role, "Invented task.", **kw)
        self.assertEqual(self.runs.get(run.id).status, run.status)  # recorded as it ended
        return run, out

    # --- Claude Code
    def test_a_clean_run_returns_validated_output_and_logs_every_line(self):
        self.script(C_INIT, say("thinking about it"), C_RESULT)
        run, out = self.go()
        self.assertEqual((run.status, out), ("ok", OK_OUT))
        log = [json.loads(x) for x in Path(run.log_path).read_text().splitlines()]
        self.assertEqual([x["raw"]["type"] for x in log[:-1]], ["system", "assistant", "result"])
        self.assertEqual(log[-1]["harness"], "exited")

    def test_output_that_breaks_the_schema_fails_the_run(self):
        self.script(C_INIT, dict(C_RESULT, structured_output={"ok": "yes"}))
        run, out = self.go()
        self.assertEqual((run.status, out), ("failed", None))
        self.assertIn("schema", run.error)

    def test_the_watchdog_stops_anything_outside_the_role(self):
        cases = {
            "extra tool at start": (dict(C_INIT, tools=["StructuredOutput", "Bash"]),),
            "tool outside the role": (C_INIT, use("Bash")),
            "unknown event": (C_INIT, {"type": "brand_new_event"}),
            "refused permission": (C_INIT, {"type": "system", "subtype": "permission_denied", "tool_name": "Write"}),
            "unexpected MCP server": (dict(C_INIT, mcp_servers=[{"name": "other", "status": "connected"}]),),
            "not JSON": (C_INIT, "plain text line"),
        }
        for name, events in cases.items():
            with self.subTest(name):
                self.script(*events, C_RESULT)
                run, out = self.go()
                self.assertEqual((run.status, out), ("stopped", None), run.error)

    def test_a_role_with_tools_may_call_exactly_them(self):
        self.script(C_TOOLS_INIT, use("mcp__jobseeker__get_profile"), C_RESULT)
        run, out = self.go("probe")
        self.assertEqual(run.status, "ok")
        argv = json.loads(self.argv.read_text())
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "mcp__jobseeker__get_profile")
        cfg = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
        self.assertEqual(list(cfg["mcpServers"]), ["jobseeker"])
        self.script(C_TOOLS_INIT, use("mcp__jobseeker__save_job"), C_RESULT)
        self.assertEqual(self.go("probe")[0].status, "stopped")

    def test_claude_is_started_isolated(self):
        self.script(C_INIT, C_RESULT)
        self.go()
        argv = json.loads(self.argv.read_text())
        for flag in ("--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"):
            self.assertIn(flag, argv)
        for flag, value in (("--tools", ""), ("--setting-sources", ""), ("--permission-mode", "dontAsk")):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertNotIn("--mcp-config", argv)  # no tools, no MCP server at all

    def test_timeout_kills_the_cli_and_what_it_started(self):
        os.environ["FAKE_SLEEP"] = "30"
        self.script(C_INIT)
        t = time.monotonic()
        run, out = self.go()
        self.assertEqual(run.status, "timeout")
        self.assertLess(time.monotonic() - t, 15)
        time.sleep(0.5)
        child = int(self.child.read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(child, 0)

    def test_cancel(self):
        os.environ["FAKE_SLEEP"] = "30"
        self.script(C_INIT)
        result = {}
        th = threading.Thread(target=lambda: result.update(r=self.harness.run("check", "")))
        th.start()
        for _ in range(50):
            if self.harness._active:
                break
            time.sleep(0.1)
        time.sleep(0.5)
        self.assertTrue(self.harness.cancel(next(iter(self.harness._active))))
        th.join(10)
        self.assertEqual(result["r"][0].status, "cancelled")

    def test_background_runs_are_held_and_user_runs_still_run(self):
        self.settings.set("daily_run_budget", 1)
        self.script(C_INIT, C_RESULT)
        self.go(background=True)
        with self.assertRaisesRegex(Held, "budget"):
            self.harness.run("check", "", background=True)
        self.assertEqual(self.go()[0].status, "ok")
        self.settings.set("daily_run_budget", 10)
        self.settings.set("paused", True)
        with self.assertRaisesRegex(Held, "paused"):
            self.harness.run("check", "", background=True)
        self.settings.set("paused", False)
        self.settings.set("quiet_hours", {"from": "00:00", "to": "23:59"})  # quiet all day but one minute
        if self.harness.held():
            with self.assertRaisesRegex(Held, "quiet hours"):
                self.harness.run("check", "", background=True)
        self.assertEqual(self.go()[0].status, "ok")

    # --- Codex
    def codex(self, *events):
        self.catalog.set_choice(None, "codex")
        self.catalog.engines["codex"]._models = []  # no catalog needed for these runs
        self.script(*events)
        return self.go("probe")

    def test_codex_clean_run_and_isolation_flags(self):
        run, out = self.codex({"type": "thread.started"},
                              codex_item("item.started", {"type": "mcp_tool_call", "server": "jobseeker", "tool": "get_profile"}),
                              codex_item("item.completed", {"type": "mcp_tool_call", "server": "jobseeker", "tool": "get_profile"}),
                              codex_item("item.completed", {"type": "agent_message", "text": json.dumps(OK_OUT)}),
                              {"type": "turn.completed", "usage": {}})
        self.assertEqual((run.status, out), ("ok", OK_OUT))
        argv = json.loads(self.argv.read_text())
        self.assertEqual(argv[argv.index("-s") + 1], "read-only")
        for flag in ("--ignore-user-config", "--ignore-rules", "--ephemeral"):
            self.assertIn(flag, argv)
        self.assertIn("shell_tool", argv)
        self.assertIn('mcp_servers.jobseeker.enabled_tools=["get_profile"]', argv)

    def test_codex_watchdog(self):
        cases = {
            "shell command": codex_item("item.started", {"type": "command_execution", "command": "ls"}),
            "file change": codex_item("item.completed", {"type": "file_change"}),
            "web search": codex_item("item.started", {"type": "web_search"}),
            "configuration warning": codex_item("item.completed", {"type": "error", "message": "ignoring key"}),
            "other server's tool": codex_item("item.started", {"type": "mcp_tool_call", "server": "x", "tool": "get_profile"}),
            "tool outside the role": codex_item("item.started", {"type": "mcp_tool_call", "server": "jobseeker", "tool": "save_job"}),
        }
        for name, bad in cases.items():
            with self.subTest(name):
                run, out = self.codex({"type": "thread.started"}, bad,
                                      codex_item("item.completed", {"type": "agent_message", "text": json.dumps(OK_OUT)}))
                self.assertEqual((run.status, out), ("stopped", None), run.error)


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE") == "1", "live CLI test: set JOBSEEKER_LIVE=1")
class LiveCheckRole(unittest.TestCase):
    """The check role on each installed CLI, with a small model: proves sign-in, isolation and output."""

    def test_check_role_on_each_engine(self):
        with tempfile.TemporaryDirectory() as d:
            paths = Paths(Path(d) / "data").create()
            db = Database(paths.db).migrate()
            settings, runs = SettingsRepository(db), RunRepository(db)
            catalog = EngineCatalog([ClaudeEngine(), CodexEngine()], settings)
            harness = Harness(catalog, RoleRegistry(), runs, settings, paths)
            for engine, model, effort in (("claude", "haiku", None), ("codex", "gpt-6-luna", "low")):
                if not catalog.engines[engine].installed():
                    continue
                with self.subTest(engine=engine):
                    catalog.set_choice("check", engine, model, effort)
                    t = time.monotonic()
                    run, out = harness.run("check", "")
                    print(f"\n   {engine} ({model}): {run.status} in {time.monotonic() - t:.1f} s, output {out}, error {run.error}")
                    self.assertEqual(run.status, "ok", run.error)
                    self.assertIs(out["ok"], True)


if __name__ == "__main__":
    unittest.main()
