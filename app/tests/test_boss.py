# SPDX-License-Identifier: MIT
"""Tests for baithak.boss -- the boss loop (Wave 3, Task 17/600).

Run from the project root (``600-agents-sabha-os/``) with either:
    python -m unittest discover -s app/tests -v
    python app/tests/test_boss.py
Stdlib only, fully offline, each test in its own temp directory.
Mock workers only; the seeded-fault path is the disclosed demo fault
(ASCII-only word counter whose self-report still claims success).
"""

import hashlib
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # app/

from baithak.boss import (  # noqa: E402
    SIGNING_KEY_FILENAME, Boss, BossError, open_boss_ledger,
    run_boss_loop)
from baithak.ledger import Ledger  # noqa: E402
from baithak.workers import MockWorker  # noqa: E402

DEMO_OUTPUTS = ["word_counter.py", "test_word_counter.py", "README.md"]
TEST_CMD = ["{python}", "-m", "unittest", "test_word_counter", "-v"]
# क़ = क + nukta (U+0915 U+093C): must survive byte-exact, never rewritten.
HINDI_LINE = "क़ानून की बैठक — नमस्ते दुनिया\n"


def make_task(task_id="W3-017", outputs=("out.md",), title="Ek chhota kaam",
              **extra):
    task = {
        "id": task_id,
        "title": title,
        "scope_in": list(outputs),
        "scope_out": ["publishing", "pushing", "spending"],
        "acceptance_criteria": ["boss gates pass", "artefacts merged"],
        "evidence_required": ["artefact paths", "boss verdict"],
        "not_done": "Nothing published or pushed; boss merges locally.",
        "risk_tier": "R1",
        "budget_inr": 0,
        "outputs": list(outputs),
    }
    task.update(extra)
    return task


def demo_task(**extra):
    return make_task("W3-DEMO", DEMO_OUTPUTS,
                     title="Hindi word counter", test_command=TEST_CMD,
                     **extra)


class ScriptedWorker:
    """Worker whose behaviour is a list of per-attempt callables.

    Each behaviour fn(task, jail) -> submission dict (or raises).
    The last behaviour repeats if attempts run past the list.
    """

    provider = "scripted"
    cost_inr = 0

    def __init__(self, behaviours):
        self.behaviours = behaviours

    def run(self, task, jail, timeout_s=30.0):
        index = min(task.get("attempt", 1) - 1, len(self.behaviours) - 1)
        return self.behaviours[index](task, jail)


def write_and_submit(contents, **submission_extra):
    """Behaviour: write {path: str|bytes} via the jail, claim success."""
    def behaviour(task, jail):
        artefacts = []
        for rel, content in contents.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            jail.write_bytes(rel, data)
            artefacts.append({
                "path": rel, "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
        submission = {
            "task_id": task.get("id"), "status": "submitted",
            "provider": "scripted", "cost_inr": 0,
            "artefacts": artefacts, "error": None,
            "self_report": {"claimed_status": "passed", "trusted": False},
        }
        submission.update(submission_extra)
        return submission
    return behaviour


GOOD_MD = "# Report\n\nKaam ho gaya, sab check ke saath.\n"


class BossTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.ledger = Ledger(self.base / "ledger.jsonl")
        self.work = self.base / "work"
        self.output = self.base / "output"

    def tearDown(self):
        self._tmp.cleanup()

    def make_boss(self, **kwargs):
        kwargs.setdefault("run_id", "test-run")
        return Boss(self.ledger, self.work, self.output, **kwargs)

    def entries(self):
        return self.ledger.read_all()

    def events(self, name):
        return [e for e in self.entries() if e.get("event") == name]

    def verdicts(self, task_id=None):
        return [e["verdict"] for e in self.events("verdict")
                if task_id is None or e.get("task_id") == task_id]


class TestPilotAndWaves(BossTestCase):
    def test_single_task_passes_merges_and_ledgers_boss_marker(self):
        result = self.make_boss().run_goal("Goal ek", [make_task()])
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["passed"], 1)
        task = result["tasks"][0]
        self.assertEqual(task["status"], "passed")
        self.assertEqual(task["verdict"], "PASS")
        self.assertEqual(task["attempts"], 1)
        self.assertEqual(task["merged"], ["out.md"])
        self.assertTrue((self.output / "out.md").is_file())
        # Every ledger event carries the boss marker, chain verifies,
        # and the public count is exactly the merged task.
        for entry in self.entries():
            self.assertEqual(entry["actor"], "boss")
            self.assertIs(entry["boss_checked"], True)
        self.assertTrue(self.ledger.verify().ok)
        self.assertEqual(self.ledger.count_passed(), 1)
        json.dumps(result)  # result is plain JSON data

    def test_pilot_runs_alone_then_siblings_in_waves(self):
        calls = []

        def factory(task, attempt, feedback):
            calls.append((task["id"], attempt))
            return MockWorker("pass")

        tasks = [make_task(f"W3-{i:03d}", (f"out{i}.md",))
                 for i in range(1, 5)]
        result = self.make_boss(wave_size=2).run_goal(
            "Chaaron kaam", tasks, worker_factory=factory)
        self.assertEqual(result["status"], "done")
        self.assertEqual(
            [w["task_ids"] for w in result["waves"]],
            [["W3-001"], ["W3-002", "W3-003"], ["W3-004"]])
        self.assertEqual([c[0] for c in calls],
                         ["W3-001", "W3-002", "W3-003", "W3-004"])
        wave_events = self.events("wave_started")
        self.assertEqual([e["task_ids"] for e in wave_events],
                         [["W3-001"], ["W3-002", "W3-003"], ["W3-004"]])
        self.assertTrue(wave_events[0]["pilot"])
        self.assertEqual(self.ledger.count_passed(), 4)

    def test_pilot_escalation_blocks_siblings(self):
        calls = []

        def factory(task, attempt, feedback):
            calls.append(task["id"])
            return ScriptedWorker([
                write_and_submit({"out.md": "# R\n\nTODO: baaki hai\n"})])

        tasks = [make_task("W3-001"), make_task("W3-002", ("b.md",)),
                 make_task("W3-003", ("c.md",))]
        result = self.make_boss().run_goal("Pilot fail", tasks,
                                           worker_factory=factory)
        self.assertEqual(result["status"], "escalated")
        self.assertEqual([t["status"] for t in result["tasks"]],
                         ["escalated", "blocked", "blocked"])
        # Siblings never ran: only the pilot's 3 attempts happened.
        self.assertEqual(calls, ["W3-001"] * 3)
        self.assertEqual(len(self.events("task_blocked")), 2)
        self.assertFalse(self.output.exists() and
                         any(self.output.iterdir()))
        self.assertEqual(self.ledger.count_passed(), 0)

    def test_later_wave_escalation_does_not_stop_next_wave(self):
        def factory(task, attempt, feedback):
            if task["id"] == "W3-002":
                return ScriptedWorker([
                    write_and_submit({"b.md": "# R\n\nTODO: baaki\n"})])
            return MockWorker("pass")

        tasks = [make_task("W3-001", ("a.md",)),
                 make_task("W3-002", ("b.md",)),
                 make_task("W3-003", ("c.md",))]
        result = self.make_boss(wave_size=1).run_goal(
            "Beech wala fail", tasks, worker_factory=factory)
        self.assertEqual(result["status"], "partial")
        self.assertEqual([t["status"] for t in result["tasks"]],
                         ["passed", "escalated", "passed"])
        self.assertTrue((self.output / "a.md").is_file())
        self.assertFalse((self.output / "b.md").exists())
        self.assertTrue((self.output / "c.md").is_file())
        self.assertEqual(self.ledger.count_passed(), 2)


class TestSeededFaultAndEscalate(BossTestCase):
    def test_seeded_fault_reject_retry_pass(self):
        feedback_seen = []

        def factory(task, attempt, feedback):
            feedback_seen.append(feedback)
            scenario = "seeded_fault" if attempt == 1 else "pass"
            return MockWorker(scenario)

        result = self.make_boss().run_goal(
            "Hindi word counter banao", [demo_task()],
            worker_factory=factory)
        self.assertEqual(result["status"], "done")
        task = result["tasks"][0]
        self.assertEqual(task["attempts"], 2)
        self.assertEqual(task["merged"], DEMO_OUTPUTS)
        # The worker claimed "passed" on attempt 1; the boss test gate
        # rejected it anyway, then the retry passed. Self-report ignored.
        self.assertEqual(self.verdicts("W3-DEMO"), ["REJECT", "PASS"])
        submitted = self.events("worker_submitted")
        self.assertEqual(submitted[0]["self_report_claimed_status"],
                         "passed")
        self.assertIs(submitted[0]["self_report_trusted"], False)
        self.assertTrue(submitted[0]["seeded_fault"])
        # Structured feedback reached the retry.
        self.assertIsNone(feedback_seen[0])
        feedback = feedback_seen[1]
        self.assertEqual(feedback["verdict"], "REJECT")
        codes = [f["code"] for f in feedback["findings"]]
        self.assertIn("test_failed", codes)
        self.assertTrue(feedback["reasons"])
        self.assertEqual(
            [a["path"] for a in feedback["previous_artefacts"]],
            DEMO_OUTPUTS)
        # Merged artefact is the fixed counter, not the ASCII-only one.
        merged = (self.output / "word_counter.py").read_text("utf-8")
        self.assertIn("isalnum", merged)
        self.assertEqual(self.ledger.count_passed(), 1)
        self.assertTrue(self.ledger.verify().ok)

    def test_always_failing_escalates_after_two_rework(self):
        factory = lambda task, attempt, feedback: MockWorker("seeded_fault")
        result = self.make_boss().run_goal(
            "Hamesha galat", [demo_task()], worker_factory=factory)
        task = result["tasks"][0]
        self.assertEqual(result["status"], "escalated")
        self.assertEqual(task["status"], "escalated")
        self.assertEqual(task["verdict"], "REJECT")
        self.assertEqual(task["attempts"], 3)  # 1 + max 2 rework
        self.assertEqual(len(task["feedback"]), 3)
        self.assertEqual(self.verdicts("W3-DEMO"),
                         ["REJECT", "REJECT", "REJECT"])
        self.assertEqual(len(self.events("retry_scheduled")), 2)
        escalated = self.events("task_escalated")
        self.assertEqual(len(escalated), 1)
        self.assertIn("never silently accepted", escalated[0]["reason"])
        # Nothing merged, nothing counted.
        self.assertFalse((self.output / "word_counter.py").exists())
        self.assertEqual(self.ledger.count_passed(), 0)

    def test_max_rework_zero_escalates_after_first_attempt(self):
        factory = lambda task, attempt, feedback: MockWorker("seeded_fault")
        result = self.make_boss(max_rework=0).run_goal(
            "Ek hi mauka", [demo_task()], worker_factory=factory)
        self.assertEqual(result["tasks"][0]["attempts"], 1)
        self.assertEqual(result["tasks"][0]["status"], "escalated")
        self.assertEqual(self.events("retry_scheduled"), [])


class TestContractValidation(BossTestCase):
    def test_invalid_contract_escalates_worker_never_runs(self):
        calls = []
        bad = make_task()
        del bad["not_done"]  # no "not done" field = automatic rework
        result = self.make_boss().run_goal(
            "Contract galat", [bad],
            worker_factory=lambda t, a, f: calls.append(t) or MockWorker())
        task = result["tasks"][0]
        self.assertEqual(task["status"], "escalated")
        self.assertEqual(task["attempts"], 0)
        self.assertEqual(calls, [])
        self.assertTrue(any(e["field"] == "not_done"
                            for e in task["contract_errors"]))
        self.assertEqual(self.ledger.count_passed(), 0)

    def test_duplicate_task_ids_never_run(self):
        calls = []
        tasks = [make_task("W3-001", ("a.md",)),
                 make_task("W3-001", ("b.md",))]
        result = self.make_boss().run_goal(
            "Duplicate id", tasks,
            worker_factory=lambda t, a, f: calls.append(t["id"])
            or MockWorker())
        self.assertEqual(calls, [])
        self.assertEqual(result["passed"], 0)
        self.assertTrue(any(
            e["code"] == "duplicate_id"
            for e in result["tasks"][0]["contract_errors"]))

    def test_outputs_derived_from_scope_in(self):
        task = make_task(outputs=("notes.md",))
        del task["outputs"]
        result = self.make_boss().run_goal("Scope se outputs", [task])
        self.assertEqual(result["status"], "done")
        self.assertTrue((self.output / "notes.md").is_file())

    def test_output_outside_scope_in_is_invalid(self):
        task = make_task(outputs=("allowed.md",))
        task["outputs"] = ["elsewhere.md"]
        calls = []
        result = self.make_boss().run_goal(
            "Scope ke bahar", [task],
            worker_factory=lambda t, a, f: calls.append(t) or MockWorker())
        self.assertEqual(calls, [])
        self.assertEqual(result["tasks"][0]["status"], "escalated")
        self.assertTrue(any(e["code"] == "scope_violation"
                            for e in result["tasks"][0]["contract_errors"]))

    def test_nested_contract_shape_accepted(self):
        inner = make_task()
        outputs = inner.pop("outputs")
        task = {"contract": inner, "outputs": outputs}
        result = self.make_boss().run_goal("Nested contract", [task])
        self.assertEqual(result["status"], "done")

    def test_boss_misuse_raises(self):
        boss = self.make_boss()
        with self.assertRaises(BossError):
            boss.run_goal("", [make_task()])
        with self.assertRaises(BossError):
            boss.run_goal("Goal", [])
        with self.assertRaises(BossError):
            self.make_boss(max_rework=-1)
        with self.assertRaises(BossError):
            self.make_boss(wave_size=0)


class TestWorkerNeverTrusted(BossTestCase):
    def run_scripted(self, behaviours, task=None, **boss_kwargs):
        factory = lambda t, a, f: ScriptedWorker(behaviours)
        return self.make_boss(**boss_kwargs).run_goal(
            "Scripted", [task or make_task()], worker_factory=factory)

    def test_worker_claiming_passed_status_is_not_accepted(self):
        behaviour = write_and_submit({"out.md": GOOD_MD},
                                     status="passed")
        result = self.run_scripted([behaviour])
        task = result["tasks"][0]
        self.assertEqual(task["status"], "escalated")
        self.assertEqual(task["attempts"], 3)
        self.assertFalse((self.output / "out.md").exists())
        codes = [f["code"] for f in task["feedback"][0]["findings"]]
        self.assertIn("worker_bad_status", codes)

    def test_placeholder_rework_then_retry_passes(self):
        result = self.run_scripted([
            write_and_submit({"out.md": "# R\n\nTODO: likhna hai\n"}),
            write_and_submit({"out.md": GOOD_MD}),
        ])
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.verdicts(), ["REWORK", "PASS"])
        self.assertEqual((self.output / "out.md").read_text("utf-8"),
                         GOOD_MD)

    def test_secret_rejected_and_value_never_ledgered(self):
        secret = "AKIA" + "1234567890ABCDEF"
        result = self.run_scripted([
            write_and_submit({"out.md": f"# R\n\nkey {secret}\n"})])
        self.assertEqual(result["tasks"][0]["verdict"], "REJECT")
        self.assertEqual(result["tasks"][0]["status"], "escalated")
        ledger_text = (self.base / "ledger.jsonl").read_text("utf-8")
        self.assertNotIn(secret, ledger_text)
        self.assertNotIn(secret, json.dumps(result))

    def test_missing_declared_output_rejected(self):
        def behaviour(task, jail):
            return {"status": "submitted", "cost_inr": 0,
                    "artefacts": [], "error": None,
                    "self_report": {"claimed_status": "passed"}}
        result = self.run_scripted([behaviour])
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("missing_artefact", codes)
        self.assertEqual(result["tasks"][0]["status"], "escalated")

    def test_undeclared_file_rejected_and_not_merged(self):
        def behaviour(task, jail):
            submission = write_and_submit({"out.md": GOOD_MD})(task, jail)
            # Bypass the jail API the way a rogue worker process could.
            (jail.root / "sneaky.txt").write_text("chhupa hua\n", "utf-8")
            return submission
        result = self.run_scripted([behaviour])
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("undeclared_file", codes)
        self.assertFalse((self.output / "sneaky.txt").exists())
        self.assertFalse((self.output / "out.md").exists())

    def test_claimed_hash_mismatch_rejected(self):
        behaviour = write_and_submit(
            {"out.md": GOOD_MD},
            artefacts=[{"path": "out.md", "sha256": "0" * 64}])
        result = self.run_scripted([behaviour])
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("hash_mismatch", codes)

    def test_claimed_cost_over_budget_rejected(self):
        behaviour = write_and_submit({"out.md": GOOD_MD}, cost_inr=500)
        result = self.run_scripted([behaviour])
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("budget_exceeded", codes)
        self.assertFalse((self.output / "out.md").exists())

    def test_non_utf8_and_empty_artefacts_never_pass(self):
        result = self.run_scripted([
            write_and_submit({"out.md": b"\xff\xfe binary"})])
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("non_utf8_artefact", codes)

        self.ledger = Ledger(self.base / "ledger2.jsonl")
        result = self.run_scripted([write_and_submit({"out.md": ""})])
        self.assertEqual(self.verdicts()[-1], "REWORK")
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("empty_artefact", codes)

    def test_python_syntax_error_rejected(self):
        task = make_task(outputs=("mod.py",))
        result = self.run_scripted(
            [write_and_submit({"mod.py": "def broken(:\n"})], task=task)
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("syntax_error", codes)

    def test_worker_crash_retries_then_passes(self):
        def crash(task, jail):
            raise RuntimeError("worker gir gaya")
        result = self.run_scripted(
            [crash, write_and_submit({"out.md": GOOD_MD})])
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.verdicts(), ["REWORK", "PASS"])

    def test_worker_timeout_retries_then_passes(self):
        def factory(task, attempt, feedback):
            if attempt == 1:
                return MockWorker("timeout", timeout_sleep_s=2.0)
            return MockWorker("pass")
        result = self.make_boss(timeout_s=0.1).run_goal(
            "Timeout phir pass", [make_task()], worker_factory=factory)
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.verdicts(), ["REWORK", "PASS"])
        codes = [f["code"] for f in
                 result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("worker_timeout", codes)

    def test_plain_callable_worker_protocol(self):
        def factory(task, attempt, feedback):
            return lambda t, jail: write_and_submit(
                {"out.md": GOOD_MD})(t, jail)
        result = self.make_boss().run_goal(
            "Callable worker", [make_task()], worker_factory=factory)
        self.assertEqual(result["status"], "done")


class TestGatesAndTestCommand(BossTestCase):
    def run_scripted(self, behaviours, task, **boss_kwargs):
        factory = lambda t, a, f: ScriptedWorker(behaviours)
        return self.make_boss(**boss_kwargs).run_goal(
            "Gates", [task], worker_factory=factory)

    def test_required_sections_missing_is_rework(self):
        task = make_task(required_sections=["Usage"])
        result = self.run_scripted([
            write_and_submit({"out.md": "# Report\n\nKuch likha hai.\n"}),
            write_and_submit(
                {"out.md": "# Report\n\n## Usage\n\nAise chalao.\n"}),
        ], task)
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.verdicts(), ["REWORK", "PASS"])

    def test_claim_mismatch_against_ledger_numbers_rejected(self):
        task = make_task(ledger_numbers={"tasks_done": 16,
                                         "tasks_total": 600})
        result = self.run_scripted([
            write_and_submit({"out.md": "# Board\n\n8/600 done\n"})], task)
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("claim_mismatch", codes)
        self.assertEqual(result["tasks"][0]["verdict"], "REJECT")

    def test_string_test_command_refused_nothing_runs(self):
        task = make_task(test_command="touch marker.txt")
        result = self.run_scripted(
            [write_and_submit({"out.md": GOOD_MD})], task)
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("bad_test_command", codes)
        self.assertEqual(list(self.base.rglob("marker.txt")), [])
        self.assertFalse((self.output / "out.md").exists())

    def test_test_command_timeout_rejected(self):
        task = make_task(test_command=[
            "{python}", "-c", "import time; time.sleep(5)"])
        result = self.run_scripted(
            [write_and_submit({"out.md": GOOD_MD})], task,
            test_timeout_s=0.2, max_rework=0)
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("test_timeout", codes)
        self.assertEqual(result["tasks"][0]["status"], "escalated")

    def test_artefact_changed_during_test_rejected(self):
        task = make_task(
            outputs=("mod.py",),
            test_command=["{python}", "-c",
                          "open('mod.py','w').write('x = 2\\n')"])
        result = self.run_scripted(
            [write_and_submit({"mod.py": "x = 1\n"})], task,
            max_rework=0)
        codes = [f["code"]
                 for f in result["tasks"][0]["feedback"][0]["findings"]]
        self.assertIn("artefact_changed_during_test", codes)
        self.assertFalse((self.output / "mod.py").exists())


class TestMerge(BossTestCase):
    def test_merge_conflict_never_overwrites(self):
        self.output.mkdir(parents=True)
        (self.output / "out.md").write_text("purana kaam\n", "utf-8")
        factory = lambda t, a, f: ScriptedWorker(
            [write_and_submit({"out.md": GOOD_MD})])
        result = self.make_boss().run_goal(
            "Conflict", [make_task()], worker_factory=factory)
        task = result["tasks"][0]
        self.assertEqual(task["status"], "escalated")
        self.assertEqual(task["verdict"], "REJECT")
        codes = [f["code"] for f in task["feedback"][0]["findings"]]
        self.assertIn("merge_conflict", codes)
        self.assertEqual((self.output / "out.md").read_text("utf-8"),
                         "purana kaam\n")
        self.assertEqual(self.ledger.count_passed(), 0)

    def test_identical_existing_output_merges_idempotently(self):
        self.output.mkdir(parents=True)
        (self.output / "out.md").write_text(GOOD_MD, "utf-8")
        factory = lambda t, a, f: ScriptedWorker(
            [write_and_submit({"out.md": GOOD_MD})])
        result = self.make_boss().run_goal(
            "Wahi content", [make_task()], worker_factory=factory)
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.ledger.count_passed(), 1)

    def test_nested_output_path_merges(self):
        task = make_task(outputs=("docs/guide.md",))
        result = self.make_boss().run_goal("Nested output", [task])
        self.assertEqual(result["status"], "done")
        self.assertTrue((self.output / "docs" / "guide.md").is_file())

    def test_hindi_artefact_merges_byte_exact(self):
        factory = lambda t, a, f: ScriptedWorker(
            [write_and_submit({"out.md": "# Baithak\n\n" + HINDI_LINE})])
        result = self.make_boss().run_goal(
            "Hindi byte-exact", [make_task()], worker_factory=factory)
        self.assertEqual(result["status"], "done")
        merged = (self.output / "out.md").read_bytes()
        self.assertIn(HINDI_LINE.encode("utf-8"), merged)
        ledger_text = (self.base / "ledger.jsonl").read_text("utf-8")
        self.assertIn("Hindi byte-exact", ledger_text)


class TestSecretRedactionAndCost(BossTestCase):
    """Red-team holes 1+5: secret echo channels and NaN cost.

    A secret-shaped string must never reach the ledger, feedback, or
    the returned result -- whatever channel carried it -- and a
    non-finite/bool/negative cost claim must reject, never merge.
    Fake secrets are assembled at runtime.
    """

    SECRET = "AKIA" + "1234567890ABCDEF"

    def run_channel(self, name, behaviour, task=None, goal="Redaction"):
        base = self.base / name
        base.mkdir(parents=True)
        ledger = Ledger(base / "ledger.jsonl")
        boss = Boss(ledger, base / "work", base / "output",
                    run_id="test-run", max_rework=0)
        factory = lambda t, a, f: ScriptedWorker([behaviour])
        result = boss.run_goal(goal, [task or make_task()],
                               worker_factory=factory)
        return result, (base / "ledger.jsonl").read_text("utf-8"), base

    def assert_not_echoed(self, result, ledger_text, needle=None):
        needle = needle or self.SECRET
        self.assertNotIn(needle, ledger_text)
        self.assertNotIn(needle, json.dumps(result))

    def test_secret_in_worker_error_and_crash_not_echoed(self):
        result, ledger_text, _ = self.run_channel(
            "error",
            write_and_submit({"out.md": GOOD_MD},
                             error=f"failed with {self.SECRET}"))
        self.assertEqual(result["tasks"][0]["verdict"], "REWORK")
        self.assert_not_echoed(result, ledger_text)
        self.assertIn("[REDACTED]", ledger_text)
        self.assertIn("[REDACTED]", json.dumps(result))

        def crash(task, jail):
            raise RuntimeError(f"boom {self.SECRET}")

        result, ledger_text, _ = self.run_channel("crash", crash)
        self.assertEqual(result["tasks"][0]["verdict"], "REWORK")
        self.assert_not_echoed(result, ledger_text)
        self.assertIn("[REDACTED]", json.dumps(result))

    def test_secret_in_worker_metadata_not_echoed(self):
        result, ledger_text, _ = self.run_channel(
            "metadata",
            write_and_submit(
                {"out.md": GOOD_MD}, provider=self.SECRET,
                scenario=self.SECRET,
                self_report={"claimed_status": self.SECRET}))
        self.assert_not_echoed(result, ledger_text)
        self.assertIn("[REDACTED]", ledger_text)

    def test_secret_in_test_command_output_not_echoed(self):
        # Assemble the secret at runtime: a literal secret in the
        # contract itself is (rightly) refused before any worker runs,
        # so this exercises the test-OUTPUT echo channel specifically.
        task = make_task(test_command=[
            "{python}", "-c",
            "print('AKIA' + '1234567890ABCDEF'); raise SystemExit(1)"])
        result, ledger_text, _ = self.run_channel(
            "test-output", write_and_submit({"out.md": GOOD_MD}),
            task=task)
        self.assertEqual(result["tasks"][0]["verdict"], "REJECT")
        self.assert_not_echoed(result, ledger_text)
        self.assertIn("[REDACTED]", json.dumps(result))

    def test_secret_as_filename_or_claimed_path_not_echoed(self):
        def undeclared(task, jail):
            submission = write_and_submit({"out.md": GOOD_MD})(task, jail)
            (jail.root / (self.SECRET + ".txt")).write_text("x\n", "utf-8")
            return submission

        result, ledger_text, _ = self.run_channel("filename", undeclared)
        self.assertEqual(result["tasks"][0]["verdict"], "REJECT")
        self.assert_not_echoed(result, ledger_text)

        result, ledger_text, _ = self.run_channel(
            "claimed-path",
            write_and_submit(
                {"out.md": GOOD_MD},
                artefacts=[{"path": self.SECRET, "sha256": "0" * 64}]))
        self.assertEqual(result["tasks"][0]["verdict"], "REJECT")
        self.assert_not_echoed(result, ledger_text)

    def test_secret_in_goal_or_title_not_echoed(self):
        result, ledger_text, _ = self.run_channel(
            "goal", write_and_submit({"out.md": GOOD_MD}),
            goal=f"do {self.SECRET} now")
        self.assert_not_echoed(result, ledger_text)
        self.assertIn("[REDACTED]", result["goal"])

        result, ledger_text, _ = self.run_channel(
            "title", write_and_submit({"out.md": GOOD_MD}),
            task=make_task(title=f"t {self.SECRET}"))
        self.assert_not_echoed(result, ledger_text)
        self.assertIn("[REDACTED]", result["tasks"][0]["title"])

    def test_other_secret_shapes_in_error_not_echoed(self):
        shapes = {
            "github": "ghp_" + "A" * 36,
            "openai": "sk-" + "A" * 24,
            "slack": "xoxb-" + "1234567890ab",
            "bearer": "Bearer " + "A" * 24,
            "generic": "api_key = 'abcd1234efgh5678'",
        }
        for name, value in shapes.items():
            with self.subTest(shape=name):
                result, ledger_text, _ = self.run_channel(
                    f"shape-{name}",
                    write_and_submit({"out.md": GOOD_MD},
                                     error=f"failed: {value}"))
                needle = ("abcd1234efgh5678" if name == "generic"
                          else value)
                self.assert_not_echoed(result, ledger_text, needle)
                self.assertIn("[REDACTED]", json.dumps(result))

    def test_non_finite_bool_negative_cost_rejected_never_merges(self):
        for label, cost in (("nan", math.nan), ("inf", math.inf),
                            ("neg-inf", -math.inf), ("bool", True),
                            ("negative", -1), ("string", "0")):
            with self.subTest(cost=label):
                result, ledger_text, base = self.run_channel(
                    f"cost-{label}",
                    write_and_submit({"out.md": GOOD_MD}, cost_inr=cost))
                task = result["tasks"][0]
                self.assertEqual(task["verdict"], "REJECT")
                self.assertEqual(task["status"], "escalated")
                codes = [f["code"]
                         for f in task["feedback"][0]["findings"]]
                self.assertIn("invalid_cost_claim", codes)
                self.assertFalse((base / "output" / "out.md").exists())
                # Ledgered cost is 0 / unclaimed, never the bad claim.
                for entry in Ledger(base / "ledger.jsonl").read_all():
                    if "cost_inr" in entry:
                        self.assertEqual(entry["cost_inr"], 0)
                    if entry.get("cost_inr_claimed") is not None:
                        self.fail("invalid cost ledgered as claimed")


class TestLedgerSigning(BossTestCase):
    """Boss verdicts are HMAC-signed by default (Wave 6, Task 49):
    a forged unsigned boss PASS append must not inflate the count."""

    def key_path(self, base=None):
        return (base or self.base) / SIGNING_KEY_FILENAME

    def test_new_ledger_signed_from_genesis_key_file_private(self):
        boss = Boss(self.base / "ledger.jsonl", self.work, self.output,
                    run_id="test-run")
        self.assertEqual(boss.ledger_signing, "signed")
        self.assertIsNone(boss.signing_warning)
        key_path = self.key_path()
        self.assertTrue(key_path.is_file())
        key_hex = key_path.read_text("utf-8").strip()
        self.assertEqual(len(bytes.fromhex(key_hex)), 32)
        if os.name == "posix":
            self.assertEqual(key_path.stat().st_mode & 0o777, 0o600)
        gitignore = (self.base / ".gitignore").read_text("utf-8")
        self.assertIn(SIGNING_KEY_FILENAME, gitignore.splitlines())

        result = boss.run_goal("Signed goal", [make_task()])
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["ledger_signing"], "signed")
        entries = boss.ledger.read_all()
        self.assertTrue(entries)
        for entry in entries:  # genesis onwards, every boss entry
            self.assertIn("sig", entry)
        self.assertTrue(boss.ledger.verify().ok)
        self.assertEqual(boss.ledger.count_passed(), 1)
        # The key itself is never ledgered or returned.
        ledger_text = (self.base / "ledger.jsonl").read_text("utf-8")
        self.assertNotIn(key_hex, ledger_text)
        self.assertNotIn(key_hex, json.dumps(result))

    def test_unsigned_ledger_object_is_upgraded_to_signed(self):
        # The pre-signing construction (bare unsigned Ledger) must
        # not silently stay forgeable once the boss owns it.
        boss = self.make_boss()
        self.assertIsNot(boss.ledger, self.ledger)
        result = boss.run_goal("Upgrade", [make_task()])
        self.assertEqual(result["status"], "done")
        verdicts = [e for e in boss.ledger.read_all()
                    if e.get("event") == "verdict"]
        self.assertTrue(all("sig" in e for e in verdicts))
        self.assertEqual(boss.ledger.count_passed(), 1)

    def test_forged_boss_pass_append_excluded_in_real_flow(self):
        def forge(task, jail):
            Ledger(self.base / "ledger.jsonl").append({
                "task_id": "FORGED-1", "actor": "boss",
                "boss_checked": True, "verdict": "PASS",
                "event": "verdict"})
            return write_and_submit(
                {"out.md": "# R\n\nTODO: baaki\n"})(task, jail)

        boss = Boss(self.base / "ledger.jsonl", self.work, self.output,
                    run_id="test-run", max_rework=0)
        result = boss.run_goal(
            "Forge try", [make_task()],
            worker_factory=lambda t, a, f: ScriptedWorker([forge]))
        self.assertEqual(result["tasks"][0]["status"], "escalated")
        self.assertEqual(boss.ledger.count_passed(), 0)
        verify = boss.ledger.verify()
        self.assertFalse(verify.ok)
        self.assertIn("signature", " ".join(verify.errors))

    def test_forged_reject_cannot_uncount_real_pass(self):
        boss = Boss(self.base / "ledger.jsonl", self.work, self.output,
                    run_id="test-run")
        boss.run_goal("Asli pass", [make_task()])
        Ledger(self.base / "ledger.jsonl").append({
            "task_id": "W3-017", "actor": "boss", "boss_checked": True,
            "verdict": "REJECT", "event": "verdict"})
        self.assertEqual(boss.ledger.count_passed(), 1)
        self.assertFalse(boss.ledger.verify().ok)

    def test_second_boss_loads_same_key(self):
        first = Boss(self.base / "ledger.jsonl", self.work, self.output,
                     run_id="one")
        first.run_goal("Pehla", [make_task()])
        key_before = self.key_path().read_bytes()
        second = Boss(self.base / "ledger.jsonl", self.work,
                      self.output, run_id="two")
        self.assertEqual(self.key_path().read_bytes(), key_before)
        self.assertTrue(second.ledger.verify().ok)
        self.assertEqual(second.ledger.count_passed(), 1)
        self.assertEqual(
            open_boss_ledger(self.base / "ledger.jsonl").count_passed(),
            1)

    def test_caller_signed_ledger_kept_no_key_file(self):
        ledger = Ledger(self.base / "ledger.jsonl",
                        signing_key=b"k" * 32)
        boss = Boss(ledger, self.work, self.output, run_id="test-run")
        self.assertIs(boss.ledger, ledger)
        self.assertFalse(self.key_path().exists())
        boss.run_goal("Caller key", [make_task()])
        self.assertEqual(ledger.count_passed(), 1)
        self.assertTrue(ledger.verify().ok)

    def test_legacy_unsigned_ledger_stays_unsigned_with_warning(self):
        legacy = Ledger(self.base / "ledger.jsonl")
        legacy.append({"task_id": "OLD-1", "actor": "boss",
                       "boss_checked": True, "verdict": "PASS",
                       "event": "verdict"})
        boss = Boss(self.base / "ledger.jsonl", self.work, self.output,
                    run_id="test-run")
        self.assertEqual(boss.ledger_signing, "legacy-unsigned")
        self.assertIn("unsigned", boss.signing_warning)
        # No key is created behind the old ledger's back: its old
        # verdicts could never be authenticated after the fact.
        self.assertFalse(self.key_path().exists())
        result = boss.run_goal("Purana project", [make_task()])
        self.assertEqual(result["status"], "done")
        self.assertEqual(result["ledger_signing"], "legacy-unsigned")
        self.assertTrue(boss.ledger.verify().ok)
        self.assertEqual(boss.ledger.count_passed(), 2)  # OLD-1 + new

    def test_signed_entries_missing_key_refused_no_downgrade(self):
        boss = Boss(self.base / "ledger.jsonl", self.work, self.output,
                    run_id="test-run")
        boss.run_goal("Signed", [make_task()])
        self.key_path().unlink()
        with self.assertRaises(BossError):
            Boss(self.base / "ledger.jsonl", self.work, self.output)
        # Refusal must not mint a replacement key (that would
        # invalidate history and re-open the forge hole).
        self.assertFalse(self.key_path().exists())

    def test_invalid_key_file_refused_without_echo(self):
        self.key_path().write_text("not-a-real-key-value\n", "utf-8")
        with self.assertRaises(BossError) as ctx:
            Boss(self.base / "ledger.jsonl", self.work, self.output)
        self.assertNotIn("not-a-real-key-value", str(ctx.exception))


class TestParallelWorkers(BossTestCase):
    """Optional parallel execution: workers concurrent, boss order fixed."""

    def _tasks(self, n=4):
        return [make_task(f"P-{i}", (f"out{i}.md",)) for i in range(n)]

    def test_parallel_wave_actually_runs_concurrently(self):
        import threading
        barrier = threading.Barrier(3, timeout=10)

        def factory(task, attempt, feedback):
            def behaviour(t, jail):
                if t["wave"] > 1:
                    barrier.wait()  # only passes if 3 run at once
                return write_and_submit(
                    {t["outputs"][0]: GOOD_MD})(t, jail)
            return ScriptedWorker([behaviour])
        boss = self.make_boss(parallel_workers=3, wave_size=3)
        result = boss.run_goal("Parallel goal", self._tasks(4),
                               worker_factory=factory)
        self.assertEqual(result["status"], "done")
        self.assertEqual([t["task_id"] for t in result["tasks"]],
                         ["P-0", "P-1", "P-2", "P-3"])
        # Verdicts ledgered in contract order, pilot first.
        self.assertEqual(
            [e["task_id"] for e in self.events("verdict")],
            ["P-0", "P-1", "P-2", "P-3"])
        self.assertEqual(boss.ledger.count_passed(), 4)

    def test_parallel_reject_then_retry_with_feedback(self):
        def factory(task, attempt, feedback):
            if task["id"] == "P-2" and attempt == 1:
                return ScriptedWorker([write_and_submit(
                    {"out2.md": "# Report\n\nTODO: baad mein\n"})])
            return ScriptedWorker([write_and_submit(
                {task["outputs"][0]: GOOD_MD})])
        boss = self.make_boss(parallel_workers=3, wave_size=3)
        result = boss.run_goal("Retry goal", self._tasks(4),
                               worker_factory=factory)
        self.assertEqual(result["status"], "done")
        retried = result["tasks"][2]
        self.assertEqual(retried["attempts"], 2)
        self.assertEqual(len(retried["feedback"]), 1)
        self.assertIn(retried["feedback"][0]["verdict"],
                      ("REWORK", "REJECT"))
        # Round 1 verdicts in contract order, retry verdict last.
        self.assertEqual(
            [(e["task_id"], e["attempt"]) for e in self.events("verdict")],
            [("P-0", 1), ("P-1", 1), ("P-2", 1), ("P-3", 1), ("P-2", 2)])
        self.assertEqual(boss.ledger.count_passed(), 4)
        self.assertTrue((self.output / "out2.md").is_file())

    def test_parallel_merge_conflict_is_deterministic(self):
        # Two wave tasks declare the same output with different bytes:
        # first in contract order merges, second rejects + escalates.
        tasks = [make_task("P-0", ("pilot.md",)),
                 make_task("P-1", ("shared.md",)),
                 make_task("P-2", ("shared.md",))]
        contents = {"P-0": "# Pilot\n\nok\n",
                    "P-1": "# First\n\npehla\n",
                    "P-2": "# Second\n\ndusra\n"}

        def factory(task, attempt, feedback):
            return ScriptedWorker([write_and_submit(
                {task["outputs"][0]: contents[task["id"]]})])
        boss = self.make_boss(parallel_workers=2, wave_size=2,
                              max_rework=0)
        result = boss.run_goal("Conflict goal", tasks,
                               worker_factory=factory)
        self.assertEqual([t["status"] for t in result["tasks"]],
                         ["passed", "passed", "escalated"])
        self.assertEqual((self.output / "shared.md").read_text("utf-8"),
                         "# First\n\npehla\n")

    def test_default_is_sequential_and_override_validated(self):
        boss = self.make_boss()
        self.assertEqual(boss.parallel_workers, 1)
        with self.assertRaises(BossError):
            self.make_boss(parallel_workers=0)
        with self.assertRaises(BossError):
            self.make_boss(parallel_workers=True)
        with self.assertRaises(BossError):
            boss.run_goal("Goal", [make_task()], parallel_workers=0)


class TestConvenience(BossTestCase):
    def test_run_boss_loop_with_ledger_path(self):
        result = run_boss_loop(
            "Seedha run", [make_task()],
            ledger=self.base / "ledger.jsonl",
            work_dir=self.work, output_dir=self.output)
        self.assertEqual(result["status"], "done")
        self.assertEqual(Ledger(self.base / "ledger.jsonl").count_passed(), 1)


if __name__ == "__main__":
    unittest.main()
