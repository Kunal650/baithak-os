"""Tests for baithak.cli (Wave 2, Task 12/600).

Run:  python3 -m unittest discover -s app/tests -v
  or: python3 app/tests/test_cli.py
Stdlib only. Every test runs in a fresh temp dir; nothing is published.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))

import baithak as baithak_package  # noqa: E402
from baithak import cli as cli_module  # noqa: E402
from baithak.cli import WorkerAdapter, main  # noqa: E402
from baithak.contracts import validate_contract  # noqa: E402
from baithak.ledger import Ledger  # noqa: E402


def run_cli(argv):
    """Call main(argv), capturing stdout+stderr. Returns (exit, out, err)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "proj"

    def tearDown(self):
        self._tmp.cleanup()

    def init(self):
        code, out, err = run_cli(["init", str(self.project)])
        self.assertEqual(code, 0, err)
        return out

    def ledger_events(self):
        path = self.project / "ledger.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class TestHelpAndUsage(CliTestCase):
    def test_help_lists_all_seven_commands(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        for command in ("init", "demo", "run", "status", "ledger",
                        "verify", "models", "--version"):
            self.assertIn(command, out.getvalue())

    def test_no_command_is_usage_error(self):
        code, out, err = run_cli([])
        self.assertEqual(code, 2)
        self.assertIn("init", err)

    def test_unknown_command_is_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["nacho"])
        self.assertEqual(ctx.exception.code, 2)


class TestInit(CliTestCase):
    def test_init_creates_layout_and_ledger_event(self):
        self.init()
        self.assertTrue((self.project / "goal.md").is_file())
        self.assertTrue((self.project / "ledger.jsonl").is_file())
        self.assertTrue((self.project / "output").is_dir())
        self.assertTrue((self.project / "templates").is_dir())
        events = self.ledger_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "init")
        self.assertEqual(events[0]["cost_inr"], 0)

    def test_init_with_goal_writes_goal_verbatim(self):
        goal = "Mera goal: Hindi notes ka summary"
        code, _, err = run_cli(["init", str(self.project), "--goal", goal])
        self.assertEqual(code, 0, err)
        self.assertIn(goal, (self.project / "goal.md").read_text(encoding="utf-8"))

    def test_reinit_refuses_to_overwrite_ledger(self):
        self.init()
        before = (self.project / "ledger.jsonl").read_text(encoding="utf-8")
        code, _, err = run_cli(["init", str(self.project)])
        self.assertNotEqual(code, 0)
        self.assertIn("overwrite", err)
        self.assertEqual((self.project / "ledger.jsonl").read_text(encoding="utf-8"), before)


class TestDemo(CliTestCase):
    def test_demo_without_init_fails_honestly(self):
        code, _, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("init", err)

    def test_demo_full_flow_reject_retry_pass_merge(self):
        self.init()
        code, out, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("REJECT", out)
        self.assertIn("Demo PASS", out)
        self.assertIn("₹0", out)

        events = self.ledger_events()
        verdicts = [e.get("verdict") for e in events]
        self.assertEqual(verdicts.count("REJECT"), 1)
        self.assertEqual(verdicts.count("PASS"), 3)
        self.assertEqual(sum(1 for e in events if e["type"] == "retry"), 1)
        self.assertEqual(sum(1 for e in events if e["type"] == "assign"), 3)
        self.assertEqual(sum(1 for e in events if e["type"] == "merge"), 1)
        self.assertTrue(all(e["cost_inr"] == 0 for e in events))
        reject = next(e for e in events if e.get("verdict") == "REJECT")
        self.assertIn("expected 3, got 1", reject["reason"])

    def test_demo_merged_counter_really_counts_devanagari(self):
        self.init()
        code, _, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        output = self.project / "output"
        for name in ("word_counter.py", "test_word_counter.py", "README.md", "RESULT.md"):
            self.assertTrue((output / name).is_file(), name)
        namespace = {}
        exec(compile((output / "word_counter.py").read_text(encoding="utf-8"),
                     "word_counter.py", "exec"), namespace)
        self.assertEqual(namespace["count_words"]("नमस्ते दुनिया hello"), 3)
        # Rejected attempt kept as proof, NOT merged.
        broken = (self.project / "work" / "coder" / "attempt1" / "word_counter.py")
        self.assertTrue(broken.is_file())
        self.assertNotEqual(broken.read_text(encoding="utf-8"),
                            (output / "word_counter.py").read_text(encoding="utf-8"))
        result = (output / "RESULT.md").read_text(encoding="utf-8")
        self.assertIn("Tasks: 3", result)
        self.assertIn("Rejects: 1", result)
        self.assertIn("Cost: ₹0", result)


class TestRun(CliTestCase):
    def test_run_records_goal_and_assigns_but_no_fake_pass(self):
        self.init()
        code, out, err = run_cli(
            ["run", "CSV sort tool banao", "--project", str(self.project)])
        # Default mock provider honestly escalates on a real goal.
        self.assertEqual(code, 1)
        self.assertIn("--provider ollama", err)
        self.assertNotIn("ke baad aayega", err)
        events = self.ledger_events()
        goals = [e for e in events if e["type"] == "goal"]
        self.assertEqual(goals[-1]["goal"], "CSV sort tool banao")
        self.assertEqual(sum(1 for e in events if e["type"] == "assign"), 3)
        self.assertFalse(any(e.get("verdict") == "PASS" for e in events))

    def test_run_research_team_assigns_research_roles(self):
        self.init()
        code, out, _ = run_cli(
            ["run", "notes ka Hindi summary", "--team", "research",
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        workers = {e["worker"] for e in self.ledger_events() if e["type"] == "assign"}
        self.assertEqual(workers, {"Collector", "Summariser", "Checker"})

    def test_run_empty_goal_is_usage_error(self):
        self.init()
        code, _, _ = run_cli(["run", "   ", "--project", str(self.project)])
        self.assertEqual(code, 2)

    def test_run_invalid_team_is_usage_error(self):
        self.init()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["run", "goal", "--team", "dance",
                      "--project", str(self.project)])
        self.assertEqual(ctx.exception.code, 2)

    def test_run_without_init_fails(self):
        code, _, err = run_cli(["run", "goal", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("init", err)


class TestStatusAndLedger(CliTestCase):
    def test_status_missing_ledger_reports_zeros_and_fails(self):
        code, out, err = run_cli(["status", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Events 0", out)
        self.assertIn("Cost ₹0", out)
        self.assertIn("init", err)

    def test_status_empty_ledger_reports_zeros_ok(self):
        self.project.mkdir(parents=True)
        (self.project / "ledger.jsonl").touch()
        code, out, err = run_cli(["status", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Events 0", out)
        self.assertIn("Tasks 0", out)
        self.assertIn("PASS 0", out)
        self.assertIn("REJECT 0", out)
        self.assertIn("Cost ₹0", out)

    def test_status_counts_match_hand_counted_fixture(self):
        self.project.mkdir(parents=True)
        fixture = [
            {"type": "goal", "goal": "g", "cost_inr": 0},
            {"type": "assign", "task_id": "a", "worker": "Coder", "cost_inr": 0},
            {"type": "assign", "task_id": "b", "worker": "Tester", "cost_inr": 0},
            {"type": "gate", "task_id": "a", "verdict": "REJECT", "cost_inr": 0},
            {"type": "retry", "task_id": "a", "cost_inr": 0},
            {"type": "gate", "task_id": "a", "verdict": "PASS", "cost_inr": 0},
            {"type": "gate", "task_id": "b", "verdict": "PASS", "cost_inr": 5},
            {"type": "merge", "cost_inr": 0},
        ]
        (self.project / "ledger.jsonl").write_text(
            "\n".join(json.dumps(e) for e in fixture) + "\n", encoding="utf-8")
        code, out, err = run_cli(["status", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        for expected in ("Events 8", "Tasks 2", "PASS 2", "REJECT 1",
                         "Retries 1", "Merges 1", "Cost ₹5"):
            self.assertIn(expected, out)

    def test_ledger_last_n_shows_only_last_n(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        total = len(self.ledger_events())
        code, out, err = run_cli(
            ["ledger", "--last", "2", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn(f"kul {total} events", out)
        shown = [line for line in out.splitlines() if line.startswith("#")]
        self.assertEqual(len(shown), 2)
        self.assertIn("merge", shown[-1])

    def test_ledger_missing_fails_with_zero(self):
        code, out, _ = run_cli(["ledger", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("0 events", out)

    def test_ledger_last_zero_is_usage_error(self):
        self.init()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["ledger", "--last", "0", "--project", str(self.project)])
        self.assertEqual(ctx.exception.code, 2)


class TestVerify(CliTestCase):
    def test_verify_passes_after_demo(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        code, out, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Verify PASS", out)

    def test_verify_detects_tampered_line_and_names_it(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        path = self.project / "ledger.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[2])
        event["worker"] = "FakeWorker"  # tamper without fixing the hash
        lines[2] = json.dumps(event, ensure_ascii=False)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Verify FAIL", err)
        self.assertIn("line 3", err)

    def test_verify_detects_deleted_line(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        path = self.project / "ledger.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        del lines[1]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Verify FAIL", err)

    def test_verify_malformed_json_fails(self):
        self.project.mkdir(parents=True)
        (self.project / "ledger.jsonl").write_text("ye json nahi hai\n", encoding="utf-8")
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("line 1", err)

    def test_verify_missing_ledger_fails(self):
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Verify FAIL", err)

    def test_verify_empty_ledger_passes_with_zero(self):
        self.project.mkdir(parents=True)
        (self.project / "ledger.jsonl").touch()
        code, out, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("0 events", out)


class TestModuleEntryPoint(CliTestCase):
    def test_python_m_baithak_init_demo_verify(self):
        env = {**os.environ, "PYTHONPATH": str(APP_DIR)}
        outputs = {}
        for argv in (["init", str(self.project)],
                     ["demo", "--project", str(self.project)],
                     ["status", "--project", str(self.project)],
                     ["ledger", "--project", str(self.project)],
                     ["verify", "--project", str(self.project)]):
            proc = subprocess.run(
                [sys.executable, "-m", "baithak", *argv],
                capture_output=True, text=True, encoding="utf-8", env=env,
                timeout=60,
            )
            self.assertEqual(proc.returncode, 0, f"{argv}: {proc.stderr}")
            outputs[argv[0]] = proc.stdout
        self.assertIn("Demo PASS", outputs["demo"])
        self.assertIn("REJECT 1", outputs["status"])
        self.assertIn("Verify PASS", outputs["verify"])


class TestWave3Wiring(CliTestCase):
    """Task 18: CLI wired to real ledger/gates/contracts/workers/boss."""

    def patch_boss(self, module):
        original = cli_module._boss_module
        cli_module._boss_module = module
        self.addCleanup(setattr, cli_module, "_boss_module", original)

    def test_demo_gate_events_are_boss_verdicts_from_real_gates(self):
        self.init()
        code, _, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        events = self.ledger_events()
        gates = [e for e in events if e["type"] == "gate"]
        self.assertEqual(len(gates), 4)  # 1 REJECT + 3 PASS
        for gate in gates:
            self.assertEqual(gate["actor"], "boss")
            self.assertIn("secrets", gate["checks_run"])
            self.assertIn("hindi_integrity", gate["checks_run"])
            self.assertIs(gate["worker_self_report_trusted"], False)
            self.assertEqual(gate["worker_status"], "submitted")
        reject = next(e for e in gates if e["verdict"] == "REJECT")
        self.assertIs(reject["seeded_fault"], True)
        assigns = [e for e in events if e["type"] == "assign"]
        for assign in assigns:
            self.assertTrue(assign["outputs"])
            self.assertTrue(validate_contract(assign["contract"])["ok"],
                            assign["contract"])
        result = (self.project / "output" / "RESULT.md").read_text(
            encoding="utf-8")
        self.assertIn("Boss-passed tasks (ledger count_passed): 3", result)
        self.assertIn("baithak.gates", result)

    def test_real_ledger_verifies_and_counts_demo(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        ledger = Ledger(self.project / "ledger.jsonl")
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 3)
        code, out, err = run_cli(["status", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Boss-passed tasks 3", out)
        code, out, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("boss-passed tasks 3", out)
        self.assertIn("head ", out)

    def test_worker_self_pass_never_counts(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        Ledger(self.project / "ledger.jsonl").append(
            {"type": "gate", "task_id": "fake", "worker": "Fake",
             "verdict": "PASS", "actor": "worker", "cost_inr": 0})
        code, out, err = run_cli(["status", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Boss-passed tasks 3", out)  # still 3, not 4

    def test_tampered_real_ledger_status_and_demo_fail_closed(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        path = self.project / "ledger.jsonl"
        lines = path.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[2])
        event["worker"] = "FakeWorker"
        lines[2] = json.dumps(event, ensure_ascii=False)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        before = path.read_text(encoding="utf-8")
        code, _, err = run_cli(["status", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("verify fail", err)
        code, _, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 1)
        # Refused to extend a tampered chain: not one byte appended.
        self.assertEqual(path.read_text(encoding="utf-8"), before)

    def test_plan_tasks_contracts_valid_both_teams(self):
        for team in ("coding", "research"):
            for task in WorkerAdapter().plan_tasks("koi goal", team):
                self.assertTrue(task["outputs"])
                self.assertTrue(
                    validate_contract(task["contract"])["ok"], task)

    def test_judge_uses_real_gates(self):
        secret_text = "api_" + "key = '" + "a" * 16 + "'\n"
        judged = WorkerAdapter._judge(secret_text)
        self.assertEqual(judged["verdict"], "REJECT")
        judged = WorkerAdapter._judge("TODO" + " finish this\n")
        self.assertEqual(judged["verdict"], "REWORK")
        judged = WorkerAdapter._judge("# Title\n\nSab sahi hai.\n")
        self.assertEqual(judged["verdict"], "PASS")

    def test_run_boss_absent_says_so_plainly_no_fake_pass(self):
        self.patch_boss(None)
        self.init()
        code, _, err = run_cli(
            ["run", "CSV sort tool banao", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("boss loop", err)
        self.assertIn("not available", err)
        self.assertFalse(
            any(e.get("verdict") == "PASS" for e in self.ledger_events()))

    def test_run_delegates_to_boss_when_present(self):
        calls = []

        def run_goal(project, goal, team):
            calls.append((project, goal, team))
            return {"ok": True, "verdict": "PASS"}

        self.patch_boss(types.SimpleNamespace(run_goal=run_goal))
        self.init()
        code, out, err = run_cli(
            ["run", "CSV sort tool banao", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Boss loop PASS", out)
        self.assertEqual(calls, [(self.project, "CSV sort tool banao",
                                  "coding")])
        # CLI intake record only; verdicts/merges are the boss's writes.
        self.assertEqual(
            [e["type"] for e in self.ledger_events()],
            ["init", "goal", "assign", "assign", "assign"])

    def test_run_boss_reject_is_not_a_pass(self):
        self.patch_boss(types.SimpleNamespace(
            run_goal=lambda project, goal, team: {
                "ok": False, "verdict": "REJECT", "reason": "gate fail"}))
        self.init()
        code, _, err = run_cli(
            ["run", "goal", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("gate fail", err)
        self.assertFalse(
            any(e.get("verdict") == "PASS" for e in self.ledger_events()))

    def test_run_real_boss_loop_escalates_mock_on_arbitrary_goal(self):
        try:
            import baithak.boss as real_boss
        except ImportError:
            self.skipTest("baithak.boss not present in this checkout")
        self.patch_boss(real_boss)
        self.init()
        code, out, err = run_cli(
            ["run", "CSV sort tool banao", "--project", str(self.project)])
        # Real boss loop ran; mock output cannot fulfil the goal, so
        # pilot escalates, siblings block, nothing merges, no PASS.
        self.assertEqual(code, 1)
        self.assertIn("--provider ollama", err)
        self.assertNotIn("ke baad aayega", err)
        self.assertIn("escalated", out)
        events = self.ledger_events()
        self.assertFalse(any(e.get("verdict") == "PASS" for e in events))
        verdicts = [e for e in events if e["type"] == "verdict"]
        self.assertTrue(verdicts)
        self.assertTrue(all(e["actor"] == "boss" for e in verdicts))
        self.assertTrue(any(e["type"] == "task_escalated" for e in events))
        self.assertTrue(any(e["type"] == "task_blocked" for e in events))
        self.assertFalse((self.project / "output" / "word_counter.py").exists())
        self.assertEqual(
            Ledger(self.project / "ledger.jsonl").count_passed(), 0)
        code, out, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)

    def test_run_after_demo_does_not_uncount_demo_passes(self):
        try:
            import baithak.boss as real_boss
        except ImportError:
            self.skipTest("baithak.boss not present in this checkout")
        self.patch_boss(real_boss)
        self.init()
        code, _, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertEqual(
            Ledger(self.project / "ledger.jsonl").count_passed(), 3)
        code, _, _ = run_cli(
            ["run", "CSV sort tool banao", "--project", str(self.project)])
        self.assertEqual(code, 1)  # escalated, honestly
        # Run-scoped task ids: the escalated run is a different task,
        # it must not un-count the demo's three boss PASSes.
        self.assertEqual(
            Ledger(self.project / "ledger.jsonl").count_passed(), 3)

    def test_run_boss_crash_is_not_a_pass(self):
        def boom(project, goal, team):
            raise RuntimeError("boss gir gaya")

        self.patch_boss(types.SimpleNamespace(run_goal=boom))
        self.init()
        code, _, err = run_cli(
            ["run", "goal", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("boss loop fail", err)
        self.assertFalse(
            any(e.get("verdict") == "PASS" for e in self.ledger_events()))


class FakeOllamaProvider:
    """In-memory stand-in for OllamaProvider: no network, ever."""

    name = "ollama"
    model = "fake-model"

    def __init__(self, *, up=True, fail_chat=False):
        self.up = up
        self.fail_chat = fail_chat
        self.chat_calls = []

    def health(self, timeout_s=3.0):
        return types.SimpleNamespace(
            ok=self.up,
            provider=self.name,
            models=("fake-model",) if self.up else (),
            detail=("Ollama chal raha hai / Ollama is running" if self.up
                    else "Ollama nahi mil raha / Ollama is not reachable"),
        )

    def chat(self, messages, *, timeout_s=120.0):
        self.chat_calls.append(messages)
        if self.fail_chat:
            raise RuntimeError("connection refused (fake)")
        prompt = messages[-1]["content"]
        goal = next(line[len("Goal: "):] for line in prompt.splitlines()
                    if line.startswith("Goal: "))
        output = next(line[len("Output file: "):]
                      for line in prompt.splitlines()
                      if line.startswith("Output file: "))
        if output.endswith(".py"):
            text = f"# {goal}\n\ndef main():\n    return 1\n"
        else:
            text = f"# {goal}\n\nYe file goal pura karti hai.\n"
        return types.SimpleNamespace(text=text, model=self.model,
                                     cost_inr=0.0)


class TestProviderRun(CliTestCase):
    """Task 40: --provider mock|ollama wiring, honest failure."""

    def patch_provider(self, provider):
        original = cli_module._make_ollama_provider
        cli_module._make_ollama_provider = lambda: provider
        self.addCleanup(
            setattr, cli_module, "_make_ollama_provider", original)

    def test_invalid_provider_is_usage_error(self):
        self.init()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["run", "goal", "--provider", "paid-cloud",
                      "--project", str(self.project)])
        self.assertEqual(ctx.exception.code, 2)

    def test_ollama_down_honest_unavailable_no_fake_pass(self):
        fake = FakeOllamaProvider(up=False)
        self.patch_provider(fake)
        self.init()
        code, _, err = run_cli(
            ["run", "CSV sort tool banao", "--provider", "ollama",
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Ollama unavailable", err)
        self.assertIn("ollama serve", err)
        self.assertIn("--provider mock", err)
        self.assertEqual(fake.chat_calls, [])
        events = self.ledger_events()
        self.assertFalse(any(e.get("verdict") == "PASS" for e in events))
        # Nothing started: no goal/assign theatre written.
        self.assertEqual([e["type"] for e in events], ["init"])

    def test_ollama_health_exception_is_unavailable(self):
        class Boom:
            name = "ollama"
            model = "fake-model"

            def health(self, timeout_s=3.0):
                raise RuntimeError("boom")

        self.patch_provider(Boom())
        self.init()
        code, _, err = run_cli(
            ["run", "goal", "--provider", "ollama",
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("unavailable", err)
        self.assertFalse(
            any(e.get("verdict") == "PASS" for e in self.ledger_events()))

    def test_ollama_up_worker_factory_via_chat_passes_gates(self):
        try:
            import baithak.boss as real_boss
        except ImportError:
            self.skipTest("baithak.boss not present in this checkout")
        original = cli_module._boss_module
        cli_module._boss_module = real_boss
        self.addCleanup(setattr, cli_module, "_boss_module", original)
        fake = FakeOllamaProvider(up=True)
        self.patch_provider(fake)
        self.init()
        code, out, err = run_cli(
            ["run", "CSV sort tool banao", "--provider", "ollama",
             "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Ollama chal raha hai", out)
        self.assertIn("Boss loop PASS", out)
        self.assertEqual(len(fake.chat_calls), 3)  # one per output file
        for name in ("word_counter.py", "test_word_counter.py",
                     "README.md"):
            self.assertTrue((self.project / "output" / name).is_file(),
                            name)
        events = self.ledger_events()
        goal_event = next(e for e in events if e["type"] == "goal")
        self.assertEqual(goal_event["provider"], "ollama")
        self.assertEqual(
            Ledger(self.project / "ledger.jsonl").count_passed(), 3)

    def test_ollama_chat_failure_escalates_no_fake_pass(self):
        try:
            import baithak.boss as real_boss
        except ImportError:
            self.skipTest("baithak.boss not present in this checkout")
        original = cli_module._boss_module
        cli_module._boss_module = real_boss
        self.addCleanup(setattr, cli_module, "_boss_module", original)
        self.patch_provider(FakeOllamaProvider(up=True, fail_chat=True))
        self.init()
        code, _, err = run_cli(
            ["run", "CSV sort tool banao", "--provider", "ollama",
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Ollama worker", err)
        self.assertNotIn("ke baad aayega", err)
        self.assertFalse(
            any(e.get("verdict") == "PASS" for e in self.ledger_events()))

    def test_explicit_mock_keeps_escalate_honest_behaviour(self):
        self.init()
        code, _, err = run_cli(
            ["run", "CSV sort tool banao", "--provider", "mock",
             "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("--provider ollama", err)
        self.assertNotIn("ke baad aayega", err)
        goal_event = next(e for e in self.ledger_events()
                          if e["type"] == "goal")
        self.assertEqual(goal_event["provider"], "mock")

    def test_provider_worker_strips_fence_and_writes_jail(self):
        from baithak.jail import TaskJail

        class Fenced(FakeOllamaProvider):
            def chat(self, messages, *, timeout_s=120.0):
                return types.SimpleNamespace(
                    text="```python\n# goal\n\nx = 1\n```",
                    model=self.model, cost_inr=0.0)

        jail = TaskJail(self.project / "jail", ["out.py"])
        worker = cli_module.ProviderWorker(Fenced(), "goal")
        result = worker.run(
            {"id": "t1", "title": "t", "outputs": ["out.py"]}, jail)
        self.assertEqual(result["status"], "submitted")
        self.assertIs(result["self_report"]["trusted"], False)
        self.assertEqual(jail.read_text("out.py"), "# goal\n\nx = 1\n")


class TestOfflineLazyProviderImport(CliTestCase):
    """Wave 6 Task 43: importing the CLI must not import providers.

    baithak.providers pulls in urllib.request -> http.client -> ssl,
    and ssl subclasses socket.socket at import time. When providers
    was imported eagerly by cli.py, demo/status/verify died at import
    with sockets blocked, before doing any offline work. The provider
    import is lazy now: only `run --provider ollama` loads it.
    """

    def _run_socket_blocked(self, argv):
        blocker = (
            "import socket, sys\n"
            "def _blocked(*a, **k):\n"
            "    raise RuntimeError('network use attempted')\n"
            "socket.socket = _blocked\n"
            "socket.create_connection = _blocked\n"
            "from baithak.cli import main\n"
            "code = main(sys.argv[1:])\n"
            "print('PROVIDERS_LOADED' if 'baithak.providers' in sys.modules"
            " else 'PROVIDERS_NOT_LOADED')\n"
            "sys.exit(code)\n"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(APP_DIR)
        env["PYTHONIOENCODING"] = "utf-8"
        return subprocess.run(
            [sys.executable, "-c", blocker, *argv],
            cwd=str(self.project.parent), env=env, capture_output=True,
            text=True, encoding="utf-8", timeout=120)

    def test_demo_status_verify_with_sockets_blocked(self):
        for argv in (["init", str(self.project)],
                     ["demo", "--project", str(self.project)],
                     ["status", "--project", str(self.project)],
                     ["verify", "--project", str(self.project)]):
            proc = self._run_socket_blocked(argv)
            self.assertEqual(
                proc.returncode, 0,
                f"{argv[0]} failed offline: {proc.stdout} {proc.stderr}")
            self.assertNotIn("network use attempted",
                             proc.stdout + proc.stderr)
            # Offline commands never load the provider/urllib/ssl chain.
            self.assertIn("PROVIDERS_NOT_LOADED", proc.stdout)

    def test_make_ollama_provider_lazily_builds_real_provider(self):
        # The lazy path itself: building the provider imports
        # baithak.providers and constructs OllamaProvider. The
        # constructor makes no request (health/chat would), so this
        # stays offline while proving --provider ollama still wires up.
        provider = cli_module._make_ollama_provider()
        self.assertEqual(type(provider).__name__, "OllamaProvider")
        self.assertEqual(type(provider).__module__, "baithak.providers")
        self.assertEqual(provider.name, "ollama")


class TestLedgerSigning(CliTestCase):
    """Boss verdicts HMAC-signed by default (Wave 6, Task 49):
    forged unsigned boss PASS neither counts nor verifies; old
    unsigned ledgers verify with an honest warning."""

    def key_path(self):
        return self.project / cli_module.SIGNING_KEY_NAME

    def forge_boss_pass(self, task_id="forged-1"):
        Ledger(self.project / "ledger.jsonl").append(
            {"type": "gate", "task_id": task_id, "verdict": "PASS",
             "actor": "boss", "boss_checked": True, "cost_inr": 0})

    def test_init_creates_private_gitignored_key_signed_genesis(self):
        code, out, err = run_cli(["init", str(self.project)])
        self.assertEqual(code, 0, err)
        key_path = self.key_path()
        self.assertTrue(key_path.is_file())
        key_hex = key_path.read_text(encoding="utf-8").strip()
        self.assertEqual(len(bytes.fromhex(key_hex)), 32)
        if os.name == "posix":
            self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
        gitignore = (self.project / ".gitignore").read_text(
            encoding="utf-8")
        self.assertIn(cli_module.SIGNING_KEY_NAME, gitignore.splitlines())
        events = self.ledger_events()
        self.assertIn("sig", events[0])  # signed from genesis
        # Key value is never printed or ledgered.
        self.assertNotIn(key_hex, out + err)
        self.assertNotIn(
            key_hex,
            (self.project / "ledger.jsonl").read_text(encoding="utf-8"))

    def test_demo_verdicts_signed_and_verify_says_so(self):
        self.init()
        code, out, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Demo PASS", out)
        gates = [e for e in self.ledger_events() if e["type"] == "gate"]
        self.assertTrue(gates)
        self.assertTrue(all("sig" in e for e in gates))
        code, out, err = run_cli(
            ["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("boss signatures verified", out)
        self.assertIn("boss-passed tasks 3", out)

    def test_forged_boss_pass_excluded_and_verify_fails(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        self.forge_boss_pass()
        adapter = cli_module.LedgerAdapter(self.project)
        self.assertEqual(adapter.count_passed(), 3)  # not 4
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("Verify FAIL", err)
        self.assertIn("signature", err)
        code, out, err = run_cli(
            ["status", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertNotIn("Boss-passed tasks 4", out)

    def test_run_boss_verdicts_signed(self):
        self.init()
        code, _, _ = run_cli(
            ["run", "CSV sort tool banao", "--project", str(self.project)])
        self.assertEqual(code, 1)  # mock escalates, honestly
        verdicts = [e for e in self.ledger_events()
                    if e["type"] == "verdict"]
        self.assertTrue(verdicts)
        self.assertTrue(all("sig" in e for e in verdicts))
        code, out, err = run_cli(
            ["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)

    def make_legacy_project(self):
        """Pre-signing demo project: real hash chain, no signatures,
        no key file."""
        self.project.mkdir(parents=True)
        (self.project / "output").mkdir()
        (self.project / "templates").mkdir()
        (self.project / "goal.md").write_text("# Goal\n", encoding="utf-8")
        legacy = Ledger(self.project / "ledger.jsonl")
        legacy.append({"type": "init", "actor": "boss", "cost_inr": 0})
        legacy.append({"type": "gate", "task_id": "old-1",
                       "verdict": "PASS", "actor": "boss",
                       "boss_checked": True, "cost_inr": 0})

    def test_legacy_unsigned_verify_and_status_warn_but_work(self):
        self.make_legacy_project()
        code, out, err = run_cli(
            ["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Verify PASS", out)
        self.assertIn("legacy unsigned", out)
        self.assertIn("boss-passed tasks 1", out)
        code, out, err = run_cli(
            ["status", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Boss-passed tasks 1", out)
        self.assertIn("legacy unsigned", err)
        # Reading never mints a key behind the old ledger's back.
        self.assertFalse(self.key_path().exists())

    def test_legacy_unsigned_demo_still_passes_with_warning(self):
        self.make_legacy_project()
        code, out, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("Demo PASS", out)
        self.assertIn("legacy unsigned", err)
        self.assertFalse(self.key_path().exists())
        code, out, err = run_cli(
            ["verify", "--project", str(self.project)])
        self.assertEqual(code, 0, err)
        self.assertIn("legacy unsigned", out)

    def test_signed_ledger_missing_key_fails_closed(self):
        self.init()
        run_cli(["demo", "--project", str(self.project)])
        self.key_path().unlink()
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("signing key", err)
        adapter = cli_module.LedgerAdapter(self.project)
        with self.assertRaises(ValueError):
            adapter.count_passed()
        # Appending must refuse too, not downgrade to unsigned.
        code, _, err = run_cli(["demo", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertFalse(self.key_path().exists())

    def test_invalid_key_file_fails_without_echo(self):
        self.init()
        self.key_path().write_text("not-a-real-key-value\n",
                                   encoding="utf-8")
        code, _, err = run_cli(["verify", "--project", str(self.project)])
        self.assertEqual(code, 1)
        self.assertIn("signing key", err)
        self.assertNotIn("not-a-real-key-value", err)

    def test_read_commands_create_no_key_or_project(self):
        for argv in (["status", "--project", str(self.project)],
                     ["verify", "--project", str(self.project)],
                     ["ledger", "--project", str(self.project)]):
            run_cli(argv)
        self.assertFalse(self.project.exists())


class TestVersionAndModels(CliTestCase):
    """Wave 8 Task 65: __version__, --version, models command.

    Plain `models` is a static offline catalogue: no network, no
    baithak.providers import, no project/ledger writes. Only
    `models --check` touches the network (Ollama health), through
    the same lazy _make_ollama_provider seam as `run`.
    """

    def patch_provider(self, provider):
        original = cli_module._make_ollama_provider
        cli_module._make_ollama_provider = lambda: provider
        self.addCleanup(
            setattr, cli_module, "_make_ollama_provider", original)

    def test_package_version_is_0_1_0_and_matches_pyproject(self):
        self.assertEqual(baithak_package.__version__, "0.1.0")
        self.assertEqual(cli_module.__version__, "0.1.0")
        pyproject = (APP_DIR / "pyproject.toml").read_text(
            encoding="utf-8")
        self.assertIn('version = "0.1.0"', pyproject)

    def test_version_flag_prints_and_exits_zero(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as ctx:
                main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), "baithak 0.1.0")

    def test_models_lists_providers_and_budget_guard(self):
        code, out, err = run_cli(["models"])
        self.assertEqual(code, 0, err)
        for name in ("mock", "ollama", "openai-compatible"):
            self.assertIn(name, out)
        self.assertIn("Budget guard: ON", out)
        self.assertIn("allow_paid=True", out)
        self.assertIn("hard-refused", out)
        self.assertIn("No network check was made", out)
        # Honest wiring state: openai-compatible is library-only.
        self.assertIn("not wired into 'baithak run' yet", out)
        # Read-only: no project folder or ledger created.
        self.assertFalse(self.project.exists())

    def test_models_catalogue_matches_real_provider_defaults(self):
        # The static catalogue must not drift from baithak.providers.
        from baithak.providers import MockProvider
        code, out, err = run_cli(["models"])
        self.assertEqual(code, 0, err)
        self.assertIn(MockProvider().model, out)
        ollama = cli_module._make_ollama_provider()  # constructor: no request
        self.assertIn(ollama.base_url, out)
        self.assertIn(ollama.model, out)
        self.assertEqual(ollama.cost_class, "free")
        self.assertFalse(ollama.allow_paid)

    def test_models_without_check_never_builds_provider(self):
        def boom():
            raise AssertionError("provider built without --check")
        original = cli_module._make_ollama_provider
        cli_module._make_ollama_provider = boom
        self.addCleanup(
            setattr, cli_module, "_make_ollama_provider", original)
        code, out, err = run_cli(["models"])
        self.assertEqual(code, 0, err)
        self.assertIn("mock", out)

    def test_models_and_version_work_with_sockets_blocked(self):
        blocker = (
            "import socket, sys\n"
            "def _blocked(*a, **k):\n"
            "    raise RuntimeError('network use attempted')\n"
            "socket.socket = _blocked\n"
            "socket.create_connection = _blocked\n"
            "from baithak.cli import main\n"
            "try:\n"
            "    code = main(sys.argv[1:])\n"
            "except SystemExit as exc:\n"
            "    code = exc.code\n"
            "print('PROVIDERS_LOADED' if 'baithak.providers' in sys.modules"
            " else 'PROVIDERS_NOT_LOADED')\n"
            "sys.exit(code)\n"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(APP_DIR)
        env["PYTHONIOENCODING"] = "utf-8"
        for argv in (["models"], ["--version"]):
            proc = subprocess.run(
                [sys.executable, "-c", blocker, *argv],
                cwd=str(self.project.parent), env=env,
                capture_output=True, text=True, encoding="utf-8",
                timeout=120)
            self.assertEqual(
                proc.returncode, 0,
                f"{argv} failed offline: {proc.stdout} {proc.stderr}")
            self.assertNotIn("network use attempted",
                             proc.stdout + proc.stderr)
            self.assertIn("PROVIDERS_NOT_LOADED", proc.stdout)

    def test_models_check_ollama_up_lists_models(self):
        self.patch_provider(FakeOllamaProvider(up=True))
        for argv in (["models", "--check"],
                     ["models", "--check", "ollama"]):
            code, out, err = run_cli(argv)
            self.assertEqual(code, 0, err)
            self.assertIn("Ollama health: OK", out)
            self.assertIn("fake-model", out)
            self.assertNotIn("No network check was made", out)

    def test_models_check_ollama_down_is_honest_failure(self):
        self.patch_provider(FakeOllamaProvider(up=False))
        code, out, err = run_cli(["models", "--check"])
        self.assertEqual(code, 1)
        self.assertIn("Ollama is unavailable", err)
        self.assertIn("ollama serve", err)
        # The offline catalogue still printed before the failure.
        self.assertIn("openai-compatible", out)

    def test_models_check_exception_is_honest_failure(self):
        class Boom:
            name = "ollama"

            def health(self, timeout_s=3.0):
                raise RuntimeError("connection refused (fake)")

        self.patch_provider(Boom())
        code, _, err = run_cli(["models", "--check"])
        self.assertEqual(code, 1)
        self.assertIn("health check failed", err)
        self.assertIn("mock", err)

    def test_models_check_unknown_provider_is_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                main(["models", "--check", "paid-cloud"])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
