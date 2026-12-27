"""Tests for baithak.jail and baithak.workers (Wave 2, Task 11/600).

Run:  python -m unittest discover -s app/tests -v
  or: python app/tests/test_workers_jail.py
"""

import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # app/

from baithak.jail import (  # noqa: E402
    JailError,
    JailEscapeError,
    OutputTooLargeError,
    TaskJail,
    UndeclaredOutputError,
)
from baithak.workers import MockWorker, run_mock_worker  # noqa: E402

DEMO_TASK = {
    "id": "t-coder",
    "role": "coder",
    "title": "Hindi word-counter",
    "outputs": ["word_counter.py"],
}
FULL_DEMO_OUTPUTS = ["word_counter.py", "test_word_counter.py", "README.md"]


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class JailTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "jail"

    def tearDown(self):
        self._tmp.cleanup()

    def make_jail(self, outputs=("out.txt",), **kwargs) -> TaskJail:
        return TaskJail(self.root, list(outputs), **kwargs)


class TestJailWrites(JailTestCase):
    def test_write_and_read_declared_output_with_parent_dirs(self):
        jail = self.make_jail(["sub/dir/out.txt"])
        written = jail.write_text("sub/dir/out.txt", "नमस्ते")
        self.assertTrue(written.is_file())
        self.assertEqual(jail.read_text("sub/dir/out.txt"), "नमस्ते")
        self.assertEqual(
            jail.list_outputs(),
            [{"path": "sub/dir/out.txt", "size_bytes": len("नमस्ते".encode())}],
        )

    def test_write_undeclared_path_inside_jail_blocked(self):
        jail = self.make_jail(["out.txt"])
        with self.assertRaises(UndeclaredOutputError):
            jail.write_text("sneaky.txt", "x")
        self.assertFalse((self.root / "sneaky.txt").exists())

    def test_traversal_write_blocked_and_outside_untouched(self):
        jail = self.make_jail(["out.txt"])
        for evil in ("../escape.txt", "sub/../../escape.txt", "..\\escape.txt"):
            with self.assertRaises(JailEscapeError, msg=evil):
                jail.write_text(evil, "x")
        self.assertFalse((self.base / "escape.txt").exists())

    def test_traversal_that_stays_inside_still_blocked(self):
        jail = self.make_jail(["out.txt"])
        with self.assertRaises(JailEscapeError):
            jail.write_text("sub/../out.txt", "x")

    def test_absolute_path_blocked(self):
        jail = self.make_jail(["out.txt"])
        with self.assertRaises(JailEscapeError):
            jail.write_text(str(self.base / "abs.txt"), "x")
        with self.assertRaises(JailEscapeError):
            jail.write_text("/tmp/abs.txt", "x")
        self.assertFalse((self.base / "abs.txt").exists())

    def test_declared_outputs_validated_at_construction(self):
        for bad in (["../escape.txt"], ["/abs.txt"], [""], ["a.txt", "a.txt"], []):
            with self.assertRaises(JailError, msg=repr(bad)):
                TaskJail(self.root, bad)

    def test_empty_and_nul_paths_blocked(self):
        jail = self.make_jail(["out.txt"])
        for evil in ("", "  ", "out.txt\x00.png", "."):
            with self.assertRaises(JailEscapeError, msg=repr(evil)):
                jail.write_text(evil, "x")


class TestJailSymlinks(JailTestCase):
    def _symlink(self, target: Path, link: Path):
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")

    def test_symlinked_directory_escape_blocked(self):
        outside = self.base / "outside"
        outside.mkdir()
        jail = self.make_jail(["link/evil.txt"])
        self._symlink(outside, self.root / "link")
        with self.assertRaises(JailEscapeError):
            jail.write_text("link/evil.txt", "x")
        self.assertFalse((outside / "evil.txt").exists())

    def test_symlinked_file_escape_blocked_and_target_unchanged(self):
        outside_file = self.base / "victim.txt"
        outside_file.write_text("original", encoding="utf-8")
        jail = self.make_jail(["out.txt"])
        self._symlink(outside_file, self.root / "out.txt")
        with self.assertRaises(JailEscapeError):
            jail.write_text("out.txt", "overwritten")
        self.assertEqual(outside_file.read_text(encoding="utf-8"), "original")

    def test_read_through_symlink_blocked(self):
        outside_file = self.base / "secret.txt"
        outside_file.write_text("secret", encoding="utf-8")
        jail = self.make_jail(["out.txt"])
        self._symlink(outside_file, self.root / "peek.txt")
        with self.assertRaises(JailEscapeError):
            jail.read_text("peek.txt")

    def test_jail_root_symlink_refused(self):
        real = self.base / "real"
        real.mkdir()
        link = self.base / "root-link"
        self._symlink(real, link)
        with self.assertRaises(JailEscapeError):
            TaskJail(link, ["out.txt"])


class TestJailReadsAndDeletes(JailTestCase):
    def test_read_input_inside_jail_allowed_but_traversal_blocked(self):
        jail = self.make_jail(["out.txt"])
        (self.root / "input.txt").write_text("boss-copied input", encoding="utf-8")
        self.assertEqual(jail.read_text("input.txt"), "boss-copied input")
        (self.base / "outside.txt").write_text("nope", encoding="utf-8")
        with self.assertRaises(JailEscapeError):
            jail.read_text("../outside.txt")
        with self.assertRaises(JailEscapeError):
            jail.read_text(str(self.base / "outside.txt"))

    def test_delete_declared_only(self):
        jail = self.make_jail(["out.txt", "sub/keep.txt"])
        jail.write_text("out.txt", "x")
        jail.write_text("sub/keep.txt", "y")
        (self.root / "input.txt").write_text("input", encoding="utf-8")
        jail.delete("out.txt")
        self.assertFalse((self.root / "out.txt").exists())
        with self.assertRaises(UndeclaredOutputError):
            jail.delete("input.txt")  # inside jail but not declared
        with self.assertRaises(JailEscapeError):
            jail.delete("../outside.txt")  # outside jail
        with self.assertRaises(JailError):
            jail.delete("sub")  # no directory deletes
        self.assertTrue((self.root / "input.txt").exists())
        self.assertTrue((self.root / "sub" / "keep.txt").exists())


class TestJailCaps(JailTestCase):
    def test_per_file_cap_blocks_and_preserves_original(self):
        jail = self.make_jail(["out.txt"], max_file_bytes=10, max_total_bytes=100)
        jail.write_text("out.txt", "12345")
        with self.assertRaises(OutputTooLargeError):
            jail.write_text("out.txt", "x" * 11)
        self.assertEqual(jail.read_text("out.txt"), "12345")  # untouched

    def test_total_cap_across_files(self):
        jail = self.make_jail(
            ["a.txt", "b.txt"], max_file_bytes=15, max_total_bytes=15
        )
        jail.write_text("a.txt", "x" * 10)
        with self.assertRaises(OutputTooLargeError):
            jail.write_text("b.txt", "y" * 10)
        self.assertFalse((self.root / "b.txt").exists())
        # Rewriting a.txt at the same size still fits (no double-count).
        jail.write_text("a.txt", "z" * 10)
        self.assertEqual(jail.total_bytes(), 10)


class TestMockWorker(JailTestCase):
    def test_pass_scenario_counts_hindi_and_english(self):
        jail = self.make_jail(FULL_DEMO_OUTPUTS)
        result = run_mock_worker(
            {**DEMO_TASK, "outputs": FULL_DEMO_OUTPUTS}, jail, scenario="pass"
        )
        self.assertEqual(result["status"], "submitted")  # never "passed"
        self.assertEqual(result["artefact_paths"], FULL_DEMO_OUTPUTS)
        self.assertEqual(result["cost_inr"], 0)
        self.assertFalse(result["seeded_fault"])
        counter = load_module(self.root / "word_counter.py", "wc_pass")
        self.assertEqual(counter.count_words("नमस्ते दुनिया hello"), 3)
        self.assertIn("नमस्ते दुनिया hello", jail.read_text("test_word_counter.py"))
        self.assertIn("count_words", jail.read_text("README.md"))
        json.dumps(result)  # ledger-ready: fully JSON-serialisable

    def test_seeded_fault_fails_hindi_but_self_report_lies(self):
        jail = self.make_jail(["word_counter.py"])
        result = run_mock_worker(DEMO_TASK, jail, scenario="seeded_fault")
        self.assertEqual(result["status"], "submitted")
        self.assertTrue(result["seeded_fault"])  # disclosed, never hidden
        counter = load_module(self.root / "word_counter.py", "wc_fault")
        self.assertEqual(counter.count_words("नमस्ते दुनिया hello"), 1)  # gate bait
        self.assertEqual(counter.count_words("नमस्ते दुनिया"), 0)
        # The worker claims success anyway -- exactly why the boss checks.
        self.assertEqual(result["self_report"]["claimed_status"], "passed")
        self.assertFalse(result["self_report"]["trusted"])

    def test_tester_artefact_catches_seeded_fault_and_passes_fix(self):
        """The demo beat, mechanically: same tests, fault fails, fix passes."""
        for scenario, should_pass in (("seeded_fault", False), ("pass", True)):
            root = self.base / f"jail-{scenario}"
            jail = TaskJail(root, FULL_DEMO_OUTPUTS)
            run_mock_worker(
                {**DEMO_TASK, "outputs": FULL_DEMO_OUTPUTS}, jail, scenario=scenario
            )
            sys.path.insert(0, str(root))
            for name in ("word_counter", "test_word_counter"):
                sys.modules.pop(name, None)
            try:
                test_mod = load_module(root / "test_word_counter.py", "test_word_counter")
                suite = unittest.defaultTestLoader.loadTestsFromModule(test_mod)
                outcome = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
            finally:
                sys.path.remove(str(root))
                for name in ("word_counter", "test_word_counter"):
                    sys.modules.pop(name, None)
            self.assertEqual(outcome.wasSuccessful(), should_pass, scenario)
            self.assertEqual(outcome.testsRun, 5)

    def test_timeout_scenario_times_out_and_writes_nothing_late(self):
        jail = self.make_jail(["word_counter.py"])
        started = time.monotonic()
        result = run_mock_worker(
            DEMO_TASK, jail, scenario="timeout",
            timeout_s=0.15, timeout_sleep_s=0.6,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(result["status"], "timed_out")
        self.assertEqual(result["artefacts"], [])
        self.assertLess(elapsed, 0.55)  # boss did not wait for the worker
        time.sleep(0.7)  # let the cancelled attempt's sleep expire
        self.assertFalse((self.root / "word_counter.py").exists())

    def test_deterministic_artefacts(self):
        results = []
        for label in ("one", "two"):
            jail = TaskJail(self.base / label, FULL_DEMO_OUTPUTS)
            results.append(
                run_mock_worker(
                    {**DEMO_TASK, "outputs": FULL_DEMO_OUTPUTS}, jail, scenario="pass"
                )
            )
        hashes = [[a["sha256"] for a in r["artefacts"]] for r in results]
        self.assertEqual(hashes[0], hashes[1])

    def test_worker_cannot_write_undeclared_output(self):
        jail = self.make_jail(["allowed.txt"])
        task = {"id": "t-x", "role": "coder", "outputs": ["../escape.txt"]}
        result = run_mock_worker(task, jail, scenario="pass")
        self.assertEqual(result["status"], "crashed")
        self.assertIn("JailEscapeError", result["error"])
        self.assertFalse((self.base / "escape.txt").exists())

    def test_unknown_scenario_and_misplaced_seeded_fault_refused(self):
        with self.assertRaises(ValueError):
            MockWorker("explode")
        jail = self.make_jail(["notes.md"])
        with self.assertRaises(ValueError):
            run_mock_worker(
                {"id": "t-y", "outputs": ["notes.md"]}, jail, scenario="seeded_fault"
            )

    def test_generic_outputs_and_health(self):
        jail = self.make_jail(["notes.md", "tool.py"])
        result = run_mock_worker(
            {"id": "t-z", "title": "CSV sort", "outputs": ["notes.md", "tool.py"]},
            jail,
        )
        self.assertEqual(result["status"], "submitted")
        self.assertIn("CSV sort", jail.read_text("notes.md"))
        health = MockWorker().health()
        self.assertTrue(health["reachable"])
        self.assertEqual(health["cost_inr"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
