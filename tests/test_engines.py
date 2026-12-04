"""F2: engine detection, models, efforts and the choice per role. Fake CLIs (small scripts in a temporary
folder) stand in for Claude Code and Codex; the live test reads the real ones (JOBSEEKER_LIVE=1)."""

import json
import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from src.agent.LLM.engine import ClaudeEngine, CodexEngine, clean_env
from src.agent.LLM.engine_catalog import EngineCatalog, NoEngine
from src.database.database import Database
from src.database.settings_repository import SettingsRepository

CLAUDE_HELP = """Usage: claude [options]
  --effort <level>                      Effort level for the current session
                                        (low, medium, high, xhigh, max)
  --model <model>                       Model for the current session. Use an
                                        alias for the latest model (e.g.
                                        'fable', 'opus', or 'sonnet') or a
                                        model's full name.
  --verbose                             Override verbose mode
"""
CATALOG = {"models": [
    {"slug": "example-large", "visibility": "list", "default_reasoning_level": "medium",
     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}, {"effort": "ultra"}]},
    {"slug": "example-small", "visibility": "list", "default_reasoning_level": "low",
     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}]},
    {"slug": "example-internal", "visibility": "hide", "supported_reasoning_levels": [{"effort": "low"}]},
]}


def fake_cli(folder: Path, name: str, body: str) -> str:
    path = folder / name
    # env, not sys.executable: a #! line cannot hold the space in this checkout's path
    path.write_text("#!/usr/bin/env python3\nimport sys, json\nargs = sys.argv[1:]\n" + textwrap.dedent(body))
    path.chmod(0o755)
    return str(path)


class Engines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.claude = fake_cli(d, "claude", f"""
            if args == ["--version"]: print("9.9.9 (Claude Code)")
            elif args == ["--help"]: print({CLAUDE_HELP!r})
            else: sys.exit(2)
            """)
        self.codex = fake_cli(d, "codex", f"""
            if args == ["--version"]: print("codex-cli 0.1.2")
            elif args[:2] == ["debug", "models"]: print(json.dumps({CATALOG!r}))
            else: sys.exit(2)
            """)
        self.codex_offline = fake_cli(d, "codex-offline", f"""
            if args == ["debug", "models", "--bundled"]: print(json.dumps({CATALOG!r}))
            else: sys.exit(1)  # the live catalog cannot be read
            """)
        self.settings = SettingsRepository(Database(d / "test.db").migrate())

    def tearDown(self):
        self.tmp.cleanup()

    def test_claude_models_and_efforts_come_from_its_help(self):
        e = ClaudeEngine(self.claude)
        self.assertEqual(e.version(), "9.9.9")
        self.assertEqual([m.name for m in e.models()], ["fable", "opus", "sonnet", "haiku"])
        self.assertEqual(e.efforts_for("opus"), ("low", "medium", "high", "xhigh", "max"))
        self.assertEqual(e.efforts_for("claude-full-model-name"), ("low", "medium", "high", "xhigh", "max"))
        self.assertTrue(e.accepts_model("claude-full-model-name"))
        self.assertFalse(e.accepts_model("--dangerous flag"))

    def test_codex_lists_visible_models_and_falls_back_to_the_bundled_catalog(self):
        for binary in (self.codex, self.codex_offline):
            e = CodexEngine(binary)
            self.assertEqual([m.name for m in e.models()], ["example-large", "example-small"])
            self.assertEqual(e.model("example-large").default_effort, "medium")
            self.assertEqual(e.efforts_for(None), ("low", "medium", "high"))  # what every model offers
            self.assertFalse(e.accepts_model("example-internal"))

    def test_claude_is_the_default_and_a_role_can_differ(self):
        cat = EngineCatalog([ClaudeEngine(self.claude), CodexEngine(self.codex)], self.settings)
        c = cat.choice("tailor")
        self.assertEqual((c.engine.name, c.model, c.effort, c.fallback), ("claude", None, None, False))
        cat.set_choice("match", "codex", "example-small", "low")
        cat.set_choice(None, "claude", "sonnet", "high")
        self.assertEqual((cat.choice("match").engine.name, cat.choice("match").model), ("codex", "example-small"))
        self.assertEqual((cat.choice("tailor").model, cat.choice("tailor").effort), ("sonnet", "high"))

    def test_choices_the_engine_does_not_offer_are_refused(self):
        cat = EngineCatalog([ClaudeEngine(self.claude), CodexEngine(self.codex)], self.settings)
        for args in (("x", "gemini"), ("codex", "example-internal"), ("codex", "example-small", "ultra"),
                     ("claude", "opus", "turbo")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                cat.set_choice("fill", *args)

    def test_a_missing_cli_falls_back_to_the_other_and_says_so(self):
        cat = EngineCatalog([ClaudeEngine("/nonexistent/claude"), CodexEngine(self.codex)], self.settings)
        c = cat.choice("fill")
        self.assertEqual((c.engine.name, c.model, c.effort, c.fallback), ("codex", None, None, True))
        with self.assertRaises(NoEngine):
            EngineCatalog([ClaudeEngine("/nonexistent/claude"), CodexEngine("/nonexistent/codex")], self.settings).choice("fill")

    def test_children_never_inherit_claude_variables(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "HOME_OK": "1"}):
            env = clean_env()
        self.assertNotIn("CLAUDECODE", env)
        self.assertNotIn("CLAUDE_CODE_ENTRYPOINT", env)
        self.assertIn("HOME_OK", env)


@unittest.skipUnless(os.environ.get("JOBSEEKER_LIVE") == "1", "live CLI test: set JOBSEEKER_LIVE=1")
class LiveEngines(unittest.TestCase):
    def test_the_installed_clis_report_models_and_efforts(self):
        for e in (ClaudeEngine(), CodexEngine()):
            if e.installed():
                with self.subTest(engine=e.name):
                    self.assertTrue(e.version())
                    self.assertTrue(e.models())
                    self.assertTrue(all(m.efforts for m in e.models()))
                    print(f"\n   {e.label} {e.version()}: {len(e.models())} models, efforts for the default: {e.efforts_for(None)}")


if __name__ == "__main__":
    unittest.main()
