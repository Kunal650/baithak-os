"""End-to-end integration tests for BaithakOS (Wave 3, Task 24/600).

Boss: Muse. Criteria: wave1/03-mvp-scope.md section 4.3 (demo pass
criteria) + WAVE2-REPORT.md. These tests drive the REAL public surface:
the CLI as a subprocess (`python -m baithak ...`) in fresh temp dirs,
plus the public dashboard API fed with the demo's own ledger file.

Covered:
- init -> demo -> status -> ledger -> verify flow, honest exit codes
- demo numbers: 3 tasks, 1 REJECT, 1 retry, 3 PASS, cost Rs0 (from the
  ledger file itself, not from CLI prose)
- reject -> retry -> pass ordering; rejected attempt kept as proof,
  never merged; merged word_counter actually counts Devanagari
- RESULT.md numbers match the ledger
- ledger tamper (verdict flip, line deletion) makes verify FAIL
- dashboard generated from the demo ledger matches the same numbers,
  single offline HTML file, no external references
- fresh-folder reproducibility: demo in two temp dirs, same event
  sequence and same verdict counts (timestamps/hashes may differ)
- no network needed: full demo+verify with sockets blocked
- demo wall time < 60 s (scope 4.3; mock workers should be far under)

Run:  python3 -m unittest discover -s app/tests -v
  or:  python3 app/tests/test_integration.py
Stdlib only. Nothing is published, pushed, or sent anywhere.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))

from baithak.dashboard import compute_stats, load_entries, write_dashboard  # noqa: E402

# Expected demo shape (scope 4.2/4.3). Counts, not prose.
EXPECTED = {"tasks": 3, "rejects": 1, "retries": 1, "passes": 3,
            "merges": 1, "cost_inr": 0}


def run_baithak(args, cwd):
    """Run the CLI exactly as a user would: python -m baithak <args>."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(APP_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    # No proxy/config hints: the demo must not need the network at all.
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        env.pop(key, None)
    proc = subprocess.run(
        [sys.executable, "-m", "baithak", *args],
        cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", timeout=120,
    )
    return proc.returncode, proc.stdout, proc.stderr


def read_ledger(project):
    lines = (project / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def ledger_counts(events):
    """Hand-count the demo numbers straight from ledger events."""
    return {
        "tasks": len({e["task_id"] for e in events
                      if e.get("type") == "assign" and e.get("task_id")}),
        "rejects": sum(1 for e in events if e.get("verdict") == "REJECT"),
        "retries": sum(1 for e in events if e.get("type") == "retry"),
        "passes": sum(1 for e in events if e.get("verdict") == "PASS"),
        "merges": sum(1 for e in events if e.get("type") == "merge"),
        "cost_inr": sum(e.get("cost_inr", 0) for e in events),
    }


class IntegrationTestCase(unittest.TestCase):
    """Base: one fresh temp dir; helpers to init + demo a project."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.project = self.root / "proj"

    def tearDown(self):
        self._tmp.cleanup()

    def init_and_demo(self, project=None):
        project = project or self.project
        code, out, err = run_baithak(["init", str(project)], cwd=self.root)
        self.assertEqual(code, 0, f"init failed: {out} {err}")
        start = time.monotonic()
        code, out, err = run_baithak(
            ["demo", "--project", str(project)], cwd=self.root)
        elapsed = time.monotonic() - start
        self.assertEqual(code, 0, f"demo failed: {out} {err}")
        return out, elapsed


class TestFullFlow(IntegrationTestCase):
    def test_init_demo_status_ledger_verify(self):
        demo_out, elapsed = self.init_and_demo()
        # Scope 4.3: < 60 s wall time, offline, mock workers.
        self.assertLess(elapsed, 60, f"demo took {elapsed:.1f}s")
        self.assertIn("REJECT", demo_out)
        self.assertIn("₹0", demo_out)

        # Project skeleton from init.
        for name in ("goal.md", "ledger.jsonl"):
            self.assertTrue((self.project / name).is_file(), name)
        self.assertTrue((self.project / "output").is_dir())

        events = read_ledger(self.project)
        self.assertEqual(ledger_counts(events), EXPECTED)

        # status: numbers printed must equal the ledger's own counts.
        code, out, err = run_baithak(
            ["status", "--project", str(self.project)], cwd=self.root)
        self.assertEqual(code, 0, f"status failed: {out} {err}")
        m = re.search(
            r"Events (\d+) · Tasks (\d+) · PASS (\d+) · REJECT (\d+) · "
            r"Retries (\d+) · Merges (\d+) · Cost ₹([\d,]+)", out)
        self.assertIsNotNone(m, f"status line not parseable: {out!r}")
        ev, tasks, passes, rejects, retries, merges, cost = m.groups()
        self.assertEqual(int(ev), len(events))
        self.assertEqual(
            {"tasks": int(tasks), "passes": int(passes),
             "rejects": int(rejects), "retries": int(retries),
             "merges": int(merges), "cost_inr": int(cost.replace(",", ""))},
            EXPECTED)

        # ledger: human-readable view shows every event + the REJECT reason.
        code, out, err = run_baithak(
            ["ledger", "--project", str(self.project)], cwd=self.root)
        self.assertEqual(code, 0, f"ledger failed: {out} {err}")
        self.assertIn(f"{len(events)} events", out)
        self.assertIn("REJECT", out)
        self.assertIn("expected 3, got 1", out)

        # verify: untouched chain passes with exit 0.
        code, out, err = run_baithak(
            ["verify", "--project", str(self.project)], cwd=self.root)
        self.assertEqual(code, 0, f"verify failed: {out} {err}")
        self.assertIn("Verify PASS", out)


class TestDemoSemantics(IntegrationTestCase):
    def test_reject_retry_pass_order_and_reason(self):
        self.init_and_demo()
        events = read_ledger(self.project)
        types = [e.get("type") for e in events]
        self.assertEqual(
            types,
            ["init", "goal", "assign", "assign", "assign",
             "gate", "retry", "gate", "gate", "gate", "merge"])
        reject = next(e for e in events if e.get("verdict") == "REJECT")
        retry = next(e for e in events if e.get("type") == "retry")
        coder_pass = next(
            e for e in events
            if e.get("verdict") == "PASS" and e.get("task_id") == "coder")
        # Named test-failure reason, carried into the retry feedback.
        self.assertIn("expected 3, got 1", reject.get("reason", ""))
        self.assertIn("expected 3, got 1", retry.get("reason", ""))
        self.assertLess(events.index(reject), events.index(retry))
        self.assertLess(events.index(retry), events.index(coder_pass))
        # Seeded fault is disclosed in the ledger, never hidden.
        # Current CLI schema: the disclosure rides in the gate event's
        # `reason` field (there is no `detail` on gate events), and the
        # event is machine-flagged with seeded_fault=true.
        goal = next(e for e in events if e.get("type") == "goal")
        self.assertIn("seeded fault disclosed", goal.get("detail", ""))
        self.assertIn("seeded fault, disclosed", reject.get("reason", ""))
        self.assertIn("broken file NOT merged", reject.get("reason", ""))
        self.assertIs(reject.get("seeded_fault"), True)
        self.assertIs(coder_pass.get("seeded_fault"), False)

    def test_merged_output_is_fixed_and_rejected_attempt_kept(self):
        self.init_and_demo()
        output = self.project / "output"
        for name in ("word_counter.py", "test_word_counter.py",
                     "README.md", "RESULT.md"):
            self.assertTrue((output / name).is_file(), name)

        # Merged counter really counts Devanagari + English (scope 4.2).
        spec = importlib.util.spec_from_file_location(
            "merged_word_counter", output / "word_counter.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.count_words("नमस्ते दुनिया hello"), 3)
        self.assertEqual(module.count_words(""), 0)

        # The rejected attempt survives as proof and is NOT what merged.
        broken = self.project / "work" / "coder" / "attempt1" / "word_counter.py"
        self.assertTrue(broken.is_file(), "rejected attempt proof missing")
        self.assertNotEqual(
            broken.read_text(encoding="utf-8"),
            (output / "word_counter.py").read_text(encoding="utf-8"))

        # RESULT.md numbers match the ledger exactly (scope 4.3 / F12).
        result = (output / "RESULT.md").read_text(encoding="utf-8")
        counts = ledger_counts(read_ledger(self.project))
        self.assertIn(f"Tasks: {counts['tasks']}", result)
        self.assertIn(f"Rejects: {counts['rejects']}", result)
        self.assertIn(f"Retries: {counts['retries']}", result)
        self.assertIn(f"Passes: {counts['passes']}", result)
        self.assertIn("Cost: ₹0", result)


class TestTamperDetection(IntegrationTestCase):
    def test_verdict_flip_fails_verify(self):
        self.init_and_demo()
        ledger_path = self.project / "ledger.jsonl"
        text = ledger_path.read_text(encoding="utf-8")
        # The documentary lie: quietly turn the REJECT into a PASS.
        # Current ledger format is canonical compact JSON
        # (separators=(",", ":")), so the token has no spaces.
        self.assertEqual(text.count('"verdict":"REJECT"'), 1)
        tampered = text.replace('"verdict":"REJECT"', '"verdict":"PASS"', 1)
        self.assertNotEqual(tampered, text)
        # Prove the tamper really landed semantically before verify:
        # parsed back, the lie reads as 0 REJECT / 4 PASS.
        tampered_events = [json.loads(ln) for ln in tampered.splitlines()
                           if ln.strip()]
        self.assertEqual(
            sum(1 for e in tampered_events if e.get("verdict") == "REJECT"), 0)
        self.assertEqual(
            sum(1 for e in tampered_events if e.get("verdict") == "PASS"), 4)
        ledger_path.write_text(tampered, encoding="utf-8")

        code, out, err = run_baithak(
            ["verify", "--project", str(self.project)], cwd=self.root)
        self.assertNotEqual(code, 0, "tampered ledger passed verify!")
        self.assertIn("FAIL", out + err)

    def test_deleted_line_fails_verify(self):
        self.init_and_demo()
        ledger_path = self.project / "ledger.jsonl"
        lines = ledger_path.read_text(encoding="utf-8").splitlines()
        # Erasing the REJECT line entirely must also be caught.
        # Current ledger format is canonical compact JSON (no spaces).
        reject_lines = [ln for ln in lines if '"verdict":"REJECT"' in ln]
        self.assertEqual(len(reject_lines), 1)
        kept = [ln for ln in lines if '"verdict":"REJECT"' not in ln]
        self.assertEqual(len(kept), len(lines) - 1)
        # Prove the deletion really landed: no REJECT survives parsing.
        kept_events = [json.loads(ln) for ln in kept if ln.strip()]
        self.assertEqual(
            sum(1 for e in kept_events if e.get("verdict") == "REJECT"), 0)
        ledger_path.write_text("\n".join(kept) + "\n", encoding="utf-8")

        code, out, err = run_baithak(
            ["verify", "--project", str(self.project)], cwd=self.root)
        self.assertNotEqual(code, 0, "ledger with deleted line passed verify!")
        self.assertIn("FAIL", out + err)


class TestDashboardFromDemoLedger(IntegrationTestCase):
    def test_dashboard_numbers_match_ledger(self):
        self.init_and_demo()
        ledger_path = self.project / "ledger.jsonl"
        events = read_ledger(self.project)
        counts = ledger_counts(events)

        stats = compute_stats(load_entries(ledger_path))
        self.assertEqual(stats.passed, counts["passes"])     # 3
        self.assertEqual(stats.rejected, counts["rejects"])  # 1
        self.assertEqual(stats.entries, len(events))
        self.assertEqual(stats.cost_rupees, 0)
        self.assertEqual(stats.income_rupees, 0)

        html_path = write_dashboard(ledger_path, self.root / "dashboard.html")
        html = html_path.read_text(encoding="utf-8")
        self.assertIn(f"{counts['passes']}/{stats.total_goal}", html)
        self.assertIn("₹0", html)
        # One offline file: no external resources of any kind.
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)
        self.assertNotIn("<script", html)
        self.assertNotIn("<link", html)
        self.assertNotRegex(html, r"""src\s*=\s*["']""")
        # The reject is visible on the board, not edited out.
        self.assertIn("expected 3, got 1", html)


class TestReproducibility(IntegrationTestCase):
    def test_fresh_folder_demo_twice_same_verdicts(self):
        shapes = []
        for name in ("run-a", "run-b"):
            project = self.root / name
            self.init_and_demo(project=project)
            events = read_ledger(project)
            shapes.append((
                [e.get("type") for e in events],
                [e.get("verdict") for e in events],
                ledger_counts(events),
            ))
            code, out, err = run_baithak(
                ["verify", "--project", str(project)], cwd=self.root)
            self.assertEqual(code, 0, f"verify failed in {name}: {out} {err}")
        # Same events, same verdicts, same numbers (scope 4.3);
        # timestamps/hashes/run ids are allowed to differ.
        self.assertEqual(shapes[0], shapes[1])
        self.assertEqual(shapes[0][2], EXPECTED)


class TestOffline(IntegrationTestCase):
    def test_demo_and_verify_with_sockets_blocked(self):
        """Airplane-mode proof: any socket use raises, demo still passes."""
        code, out, err = run_baithak(["init", str(self.project)], cwd=self.root)
        self.assertEqual(code, 0, f"init failed: {out} {err}")

        blocker = (
            "import socket, sys\n"
            "def _blocked(*a, **k):\n"
            "    raise RuntimeError('network use attempted')\n"
            "socket.socket = _blocked\n"
            "socket.create_connection = _blocked\n"
            "from baithak.cli import main\n"
            "sys.exit(main(sys.argv[1:]))\n"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(APP_DIR)
        env["PYTHONIOENCODING"] = "utf-8"
        for args in (["demo", "--project", str(self.project)],
                     ["verify", "--project", str(self.project)]):
            proc = subprocess.run(
                [sys.executable, "-c", blocker, *args],
                cwd=str(self.root), env=env, capture_output=True,
                text=True, encoding="utf-8", timeout=120)
            self.assertEqual(
                proc.returncode, 0,
                f"{args[0]} failed offline: {proc.stdout} {proc.stderr}")
            self.assertNotIn("network use attempted",
                             proc.stdout + proc.stderr)
        self.assertEqual(ledger_counts(read_ledger(self.project)), EXPECTED)


if __name__ == "__main__":
    unittest.main(verbosity=2)
