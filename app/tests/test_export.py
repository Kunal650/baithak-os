"""Tests for baithak.export (Wave 3, Task 22/600).

Run:  python3 -m unittest discover -s app/tests -v
  or: python3 app/tests/test_export.py
Stdlib only, offline.
"""

import csv
import hashlib
import hmac
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baithak import export as ex  # noqa: E402
from baithak.export import (  # noqa: E402
    ExportError,
    compute_board,
    format_rupees,
    load_entries,
    render_board_csv,
    render_board_json,
    render_board_svg,
    render_result_md,
    write_exports,
)

FIXTURE = [
    {"task_id": 1, "wave": 1, "title": "Competitors & gap", "actor": "boss",
     "verdict": "PASS", "cost_inr": 0, "income_inr": 0},
    {"task_id": 2, "wave": 1, "title": "क़ानून वाला काम", "actor": "boss",
     "verdict": "PASS-WITH-NOTES", "cost": "₹1,250"},
    {"task_id": 3, "wave": 1, "title": "Bad worker output", "actor": "boss",
     "verdict": "REJECT", "reason": "Test failed", "cost": 50},
    {"task_id": 3, "wave": 1, "title": "Bad worker output (retry)",
     "actor": "boss", "verdict": "PASS", "income": "₹2,999"},
    {"task_id": 4, "wave": 2, "title": "Self-declared win",
     "actor": "worker", "verdict": "PASS"},
    {"task_id": 5, "wave": 2, "title": "Dashboard", "status": "running"},
    {"task_id": 6, "wave": 2, "title": "Needs another round",
     "actor": "boss", "verdict": "REWORK"},
]


def lit_seats(svg):
    return svg.count('class="seat lit"')


def unlit_seats(svg):
    return svg.count('class="seat unlit"')


class CountMathTests(unittest.TestCase):
    def test_counts_and_money_from_fixture(self):
        board = compute_board(FIXTURE)
        # Tasks 1, 2, 3(retry) boss-passed; task 4 worker self-PASS
        # never counts; task 6 rework un-counts nothing.
        self.assertEqual(board.passed, 3)
        self.assertEqual(board.total_goal, 600)
        self.assertEqual(board.rejected, 1)  # stays even after retry pass
        self.assertEqual(board.rework, 1)
        self.assertEqual(board.blocked, 0)
        self.assertEqual(board.running, 1)
        self.assertEqual(board.unverified_pass_claims, 1)
        self.assertEqual(board.entries_count, 7)
        # Wave 5 hole 4 semantics: only boss-verified PASS/merge money
        # counts. Task 2's ₹1,250 counts; task 3's REJECT-verdict ₹50
        # is a refused claim, shown as claimed_not_counted, so the
        # headline is ₹1,250 (was ₹1,300 when every entry summed).
        self.assertEqual(board.cost_rupees, 1250.0)
        self.assertEqual(board.income_rupees, 2999.0)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 50.0)
        self.assertEqual(board.claimed_not_counted_income_rupees, 0.0)

    def test_worker_self_pass_never_counts(self):
        board = compute_board([{"task_id": 1, "actor": "worker",
                                "verdict": "PASS"}])
        self.assertEqual(board.passed, 0)
        self.assertEqual(board.unverified_pass_claims, 1)

    def test_no_actor_pass_is_unverified_not_counted(self):
        board = compute_board([{"task_id": 1, "status": "passed"}])
        self.assertEqual(board.passed, 0)
        self.assertEqual(board.unverified_pass_claims, 1)

    def test_boss_checked_flag_counts(self):
        board = compute_board([{"task_id": 1, "boss_checked": True,
                                "verdict": "PASS"}])
        self.assertEqual(board.passed, 1)

    def test_contradictory_actor_disqualifies(self):
        board = compute_board([{"task_id": 1, "actor": "boss",
                                "checked_by": "worker", "verdict": "PASS"}])
        self.assertEqual(board.passed, 0)

    def test_latest_boss_verdict_decides_unique_task(self):
        entries = [
            {"task_id": 1, "actor": "boss", "verdict": "PASS"},
            {"task_id": 1, "actor": "boss", "verdict": "PASS"},
            {"task_id": 2, "actor": "boss", "verdict": "PASS"},
            {"task_id": 2, "actor": "boss", "verdict": "REJECT"},
        ]
        board = compute_board(entries)
        self.assertEqual(board.passed, 1)     # task 1 once, task 2 un-counted
        self.assertEqual(board.rejected, 1)

    def test_correction_uncounts_pass(self):
        entries = [
            {"task_id": 1, "actor": "boss", "verdict": "PASS", "seq": 1},
            {"task_id": 1, "actor": "boss", "verdict": "CORRECTION",
             "corrects_seq": 1, "corrected_verdict": "REJECT", "seq": 2},
        ]
        self.assertEqual(compute_board(entries).passed, 0)

    def test_passed_above_total_raises(self):
        entries = [{"task_id": i, "actor": "boss", "verdict": "PASS"}
                   for i in range(4)]
        with self.assertRaises(ExportError):
            compute_board(entries, total=3)

    def test_bad_total_raises(self):
        for bad in (0, -1, True, "600"):
            with self.assertRaises(ExportError):
                compute_board([], total=bad)


class MoneyTests(unittest.TestCase):
    def test_invalid_money_raises(self):
        for bad in ("abc", "", "₹", True, [1], {"x": 1},
                    float("nan"), float("inf")):
            with self.assertRaises(ExportError, msg=repr(bad)):
                compute_board([{"task_id": 1, "cost_inr": bad}])

    def test_negative_money_raises(self):
        with self.assertRaises(ExportError):
            compute_board([{"task_id": 1, "income_inr": -5}])

    def test_money_formats_parse(self):
        # Wave 5 hole 4: formats still parse, but money now counts
        # only on boss-verified PASS/merge events, so the fixture
        # entries carry actor/verdict (bare money entries are
        # claimed_not_counted -- see MoneyVerificationTests).
        board = compute_board([
            {"task_id": 1, "actor": "boss", "verdict": "PASS",
             "cost": "Rs. 1,25,000.50"},
            {"task_id": 2, "actor": "boss", "verdict": "PASS",
             "type": "income", "amount": 10},
        ])
        self.assertEqual(board.cost_rupees, 125000.50)
        self.assertEqual(board.income_rupees, 10.0)

    def test_format_rupees_indian_grouping_and_zero(self):
        self.assertEqual(format_rupees(0), "₹0")
        self.assertEqual(format_rupees(1250), "₹1,250")
        self.assertEqual(format_rupees(125000.5), "₹1,25,000.50")


class MoneyVerificationTests(unittest.TestCase):
    """Wave 5 hole 4: board money counts only boss-verified
    verdict/merge events, deduplicated per task+attempt; rejected /
    unverified claims are claimed_not_counted, never headline."""

    def test_worker_entry_money_not_counted_shown_claimed(self):
        # Red-team hole: unverified worker PASS carried fake money
        # straight onto the board while its PASS did not count.
        board = compute_board([
            {"task_id": "X", "actor": "worker", "verdict": "PASS",
             "cost_inr": 9999, "income_inr": 88888},
            {"task_id": "Y", "actor": "boss", "boss_checked": True,
             "verdict": "PASS", "cost_inr": 0, "income_inr": 0},
        ])
        self.assertEqual(board.passed, 1)
        self.assertEqual(board.cost_rupees, 0)
        self.assertEqual(board.income_rupees, 0)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 9999)
        self.assertEqual(board.claimed_not_counted_income_rupees, 88888)

    def test_rejected_claim_not_double_counted(self):
        # Red-team hole, exact boss-loop shape: the ₹5,000 claim is
        # ledgered on worker_submitted (actor boss, boss_checked,
        # cost_trusted=False) AND on the REJECT verdict. Board cost
        # was ₹10,000; now ₹0 counted, ₹5,000 claimed once.
        entries = [
            {"event": "worker_submitted", "type": "worker_submitted",
             "actor": "boss", "boss_checked": True, "task_id": "T1",
             "attempt": 1, "cost_inr": 5000, "cost_inr_claimed": 5000,
             "cost_trusted": False},
            {"event": "verdict", "type": "verdict", "actor": "boss",
             "boss_checked": True, "task_id": "T1", "attempt": 1,
             "verdict": "REJECT", "decided_by": "boss", "cost_inr": 5000},
        ]
        board = compute_board(entries)
        self.assertEqual(board.cost_rupees, 0)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 5000)
        self.assertEqual(board.rejected, 1)
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_exports(entries, Path(tmp) / "out")
            md = paths["RESULT.md"].read_text(encoding="utf-8")
            self.assertIn("Total cost: ₹0", md)
            self.assertIn("(claimed_not_counted_cost_inr) | ₹5,000", md)
            payload = json.loads(paths["board.json"].read_text("utf-8"))
            self.assertEqual(payload["cost_inr"], 0)
            self.assertEqual(payload["claimed_not_counted"]["cost_inr"],
                             5000)
            self.assertEqual(payload["claimed_not_counted_income_inr"], 0)

    def test_verdict_and_merge_same_attempt_count_once(self):
        board = compute_board([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100,
             "income_inr": 40},
            {"event": "task_merged", "actor": "boss", "task_id": "T1",
             "attempt": 1, "cost_inr": 100, "income_inr": 40},
        ])
        self.assertEqual(board.cost_rupees, 100)
        self.assertEqual(board.income_rupees, 40)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 0)
        self.assertEqual(board.claimed_not_counted_income_rupees, 0)

    def test_worker_claim_matching_boss_verified_not_reclaimed(self):
        board = compute_board([
            {"event": "worker_submitted", "actor": "boss",
             "boss_checked": True, "task_id": "T1", "attempt": 1,
             "cost_inr": 100, "cost_trusted": False},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
        ])
        self.assertEqual(board.cost_rupees, 100)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 0)

    def test_claim_excess_over_verified_shown_claimed(self):
        board = compute_board([
            {"event": "worker_submitted", "actor": "boss",
             "task_id": "T1", "attempt": 1, "cost_inr": 5000,
             "cost_trusted": False},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
        ])
        self.assertEqual(board.cost_rupees, 100)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 4900)

    def test_distinct_attempts_each_count(self):
        board = compute_board([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 2, "verdict": "PASS", "cost_inr": 200},
            {"event": "verdict", "actor": "boss", "task_id": "T2",
             "attempt": 1, "verdict": "PASS", "cost_inr": 7},
        ])
        self.assertEqual(board.cost_rupees, 307)

    def test_latest_boss_verified_wins_same_attempt(self):
        board = compute_board([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": "1", "verdict": "PASS", "cost_inr": 150},
        ])
        self.assertEqual(board.cost_rupees, 150)

    def test_rework_blocked_and_nonverdict_events_not_counted(self):
        board = compute_board([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "REWORK", "cost_inr": 10},
            {"event": "verdict", "actor": "boss", "task_id": "T2",
             "attempt": 1, "verdict": "BLOCKED", "income_inr": 20},
            {"event": "attempt_started", "actor": "boss",
             "boss_checked": True, "task_id": "T3", "attempt": 1,
             "cost_inr": 30},
            {"task_id": "T4", "cost_inr": 40},  # bare money, no boss
        ])
        self.assertEqual((board.cost_rupees, board.income_rupees), (0, 0))
        self.assertEqual(board.claimed_not_counted_cost_rupees, 80)
        self.assertEqual(board.claimed_not_counted_income_rupees, 20)

    def test_untrusted_flag_and_contradictory_actor_not_counted(self):
        board = compute_board([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 10,
             "cost_trusted": False, "income_inr": 5},
            {"actor": "boss", "checked_by": "worker", "task_id": "T2",
             "verdict": "PASS", "cost_inr": 20},
        ])
        self.assertEqual(board.cost_rupees, 0)
        self.assertEqual(board.income_rupees, 5)  # only cost untrusted
        self.assertEqual(board.claimed_not_counted_cost_rupees, 30)

    def test_boss_checked_legacy_pass_counts_worker_event_does_not(self):
        board = compute_board([
            {"task_id": "T1", "boss_checked": True, "verdict": "PASS",
             "cost_inr": 10},
            {"event": "worker_submitted", "boss_checked": True,
             "actor": "boss", "task_id": "T2", "attempt": 1,
             "cost_inr": 20, "cost_trusted": False},
        ])
        self.assertEqual(board.cost_rupees, 10)
        self.assertEqual(board.claimed_not_counted_cost_rupees, 20)

    def test_row_contributions_sum_to_headline_and_claimed(self):
        board = compute_board(FIXTURE + [
            {"event": "worker_submitted", "actor": "boss",
             "task_id": "T9", "attempt": 1, "cost_inr": 5000,
             "cost_trusted": False},
            {"event": "verdict", "actor": "boss", "task_id": "T9",
             "attempt": 1, "verdict": "REJECT", "cost_inr": 5000},
        ])
        self.assertEqual(
            sum(r["counted_cost_inr"] for r in board.rows),
            board.cost_rupees)
        self.assertEqual(
            sum(r["counted_income_inr"] for r in board.rows),
            board.income_rupees)
        self.assertEqual(
            sum(r["claimed_not_counted_cost_inr"] for r in board.rows),
            board.claimed_not_counted_cost_rupees)
        rows = list(csv.reader(io.StringIO(render_board_csv(board))))
        self.assertIn("claimed_not_counted_cost_inr", rows[0])
        self.assertIn("counted_cost_inr", rows[0])

    def test_claimed_zeros_honest_on_empty_board(self):
        board = compute_board([])
        self.assertEqual(board.claimed_not_counted_cost_rupees, 0)
        self.assertEqual(board.claimed_not_counted_income_rupees, 0)
        md = render_result_md(board)
        self.assertIn("(claimed_not_counted_cost_inr) | ₹0", md)
        self.assertIn("(claimed_not_counted_income_inr) | ₹0", md)
        payload = json.loads(render_board_json(board))
        self.assertEqual(payload["claimed_not_counted"],
                         {"cost_inr": 0, "income_inr": 0,
                          "cost_display": "₹0", "income_display": "₹0"})


class ZeroBoardTests(unittest.TestCase):
    def test_empty_ledger_zeros_everywhere(self):
        board = compute_board([])
        self.assertEqual((board.passed, board.rejected), (0, 0))
        md = render_result_md(board)
        self.assertIn("0/600", md)
        self.assertIn("Total cost: ₹0", md)
        self.assertIn("Income: ₹0", md)
        payload = json.loads(render_board_json(board))
        self.assertEqual(payload["cost_inr"], 0)
        self.assertEqual(payload["income_inr"], 0)
        self.assertEqual(payload["rejected"], 0)
        svg = render_board_svg(board)
        self.assertEqual(lit_seats(svg), 0)
        self.assertEqual(unlit_seats(svg), 600)
        self.assertIn("Rejected: 0", svg)


class SeatMathTests(unittest.TestCase):
    def test_lit_seats_equal_passed_exactly(self):
        for passed in (0, 1, 16, 599, 600):
            entries = [{"task_id": i + 1, "actor": "boss", "verdict": "PASS"}
                       for i in range(passed)]
            svg = render_board_svg(compute_board(entries))
            self.assertEqual(lit_seats(svg), passed, msg=f"passed={passed}")
            self.assertEqual(lit_seats(svg) + unlit_seats(svg), 600)

    def test_rejected_shown_separately_never_lit(self):
        entries = ([{"task_id": i + 1, "actor": "boss", "verdict": "PASS"}
                    for i in range(16)]
                   + [{"task_id": 100 + i, "actor": "boss",
                       "verdict": "REJECT"} for i in range(3)])
        board = compute_board(entries)
        svg = render_board_svg(board)
        self.assertEqual(lit_seats(svg), 16)
        self.assertEqual(svg.count('class="rejected-marker"'), 3)
        self.assertIn("Rejected: 3", svg)

    def test_many_rejections_wrap_without_losing_count(self):
        entries = [{"task_id": i, "actor": "boss", "verdict": "REJECT"}
                   for i in range(75)]
        svg = render_board_svg(compute_board(entries))
        self.assertEqual(svg.count('class="rejected-marker"'), 75)
        self.assertEqual(lit_seats(svg), 0)


class EscapingAndHindiTests(unittest.TestCase):
    EVIL = '<script>alert("x")</script> & क़ानून | pipe\nnewline, "comma"'

    def _board(self):
        return compute_board([{"task_id": 1, "actor": "boss",
                               "verdict": "PASS", "title": self.EVIL,
                               "reason": "=2+2 formula"}])

    def test_svg_escapes_title_and_keeps_hindi(self):
        svg = render_board_svg(compute_board(
            [{"task_id": 1, "actor": "boss", "verdict": "PASS"}],
            title=self.EVIL))
        self.assertNotIn("<script>", svg)
        self.assertIn("&lt;script&gt;", svg)
        self.assertIn("क़ानून", svg)  # nukta preserved, not normalized away

    def test_result_md_escapes_pipe_and_newline_keeps_hindi(self):
        md = render_result_md(self._board())
        self.assertIn("क़ानून \\| pipe newline", md)
        self.assertIn("पास हुए काम", md)

    def test_csv_quoting_and_formula_guard(self):
        rows = list(csv.reader(io.StringIO(render_board_csv(self._board()))))
        self.assertEqual(rows[0][3], "title")
        self.assertEqual(rows[1][3], self.EVIL)          # round-trips
        self.assertEqual(rows[1][9], "'=2+2 formula")    # formula guarded

    def test_json_hindi_unescaped(self):
        text = render_board_json(self._board())
        self.assertIn("क़ानून", text)
        self.assertNotIn("\\u0915", text)
        payload = json.loads(text)
        self.assertEqual(payload["rows"][0]["title"], self.EVIL)


class HeadHashTests(unittest.TestCase):
    def test_ledger_head_hash_used_as_checkpoint(self):
        digest = "a" * 64
        board = compute_board([{"task_id": 1, "actor": "boss",
                                "verdict": "PASS", "hash": digest}])
        self.assertEqual(board.head_hash, digest)
        self.assertEqual(board.head_hash_source, "ledger_head")
        self.assertIn(digest, render_result_md(board))

    def test_bad_hash_raises_instead_of_fake_checkpoint(self):
        with self.assertRaises(ExportError):
            compute_board([{"task_id": 1, "hash": "not-a-hash"}])

    def test_computed_checkpoint_deterministic_and_labelled(self):
        first = compute_board(FIXTURE)
        second = compute_board([dict(e) for e in FIXTURE])
        self.assertEqual(first.head_hash, second.head_hash)
        self.assertEqual(first.head_hash_source, "computed_from_entries")
        self.assertEqual(len(first.head_hash), 64)


class LoadAndWriteTests(unittest.TestCase):
    def test_jsonl_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text(
                "\n".join(json.dumps(e, ensure_ascii=False) for e in FIXTURE)
                + "\n", encoding="utf-8")
            self.assertEqual(len(load_entries(path)), len(FIXTURE))
            self.assertEqual(compute_board(path).passed, 3)

    def test_jsonl_invalid_line_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text('{"task_id": 1}\nnot json\n', encoding="utf-8")
            with self.assertRaises(ExportError):
                load_entries(path)

    def test_jsonl_duplicate_key_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text('{"task_id": 1, "task_id": 2}\n', encoding="utf-8")
            with self.assertRaises(ExportError):
                load_entries(path)

    def test_write_exports_all_four_and_self_check_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_exports(FIXTURE, Path(tmp) / "out")
            self.assertEqual(sorted(paths), ["RESULT.md", "board.csv",
                                             "board.json", "board.svg"])
            md = paths["RESULT.md"].read_text(encoding="utf-8")
            self.assertIn("3/600", md)
            # ₹1,250 counted; the REJECT ₹50 is claimed_not_counted
            # (Wave 5 hole 4), and the gates self-check must not read
            # the claimed row as a headline claim.
            self.assertIn("Total cost: ₹1,250", md)
            self.assertIn("Income: ₹2,999", md)
            self.assertIn("(claimed_not_counted_cost_inr) | ₹50", md)
            self.assertIn("(claimed_not_counted_income_inr) | ₹0", md)
            self.assertIn("passed (baithak.gates", md)
            payload = json.loads(paths["board.json"].read_text("utf-8"))
            self.assertEqual(payload["passed"], 3)
            self.assertEqual(payload["rejected"], 1)
            svg = paths["board.svg"].read_text(encoding="utf-8")
            self.assertEqual(lit_seats(svg), 3)

    def test_write_exports_invalid_money_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            with self.assertRaises(ExportError):
                write_exports([{"task_id": 1, "cost_inr": "garbage"}], out)
            self.assertFalse(out.exists())

    def test_self_check_catches_tampered_claim(self):
        board = compute_board(FIXTURE)
        tampered = render_result_md(board).replace("3/600", "599/600")
        with self.assertRaises(ExportError):
            ex._self_check(tampered, board)

    def test_fractional_money_exports_and_self_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_exports(
                [{"task_id": 1, "actor": "boss", "verdict": "PASS",
                  "cost_inr": 10.50, "income_inr": 2.25}],
                Path(tmp) / "out")
            md = paths["RESULT.md"].read_text(encoding="utf-8")
            self.assertIn("Total cost: ₹10.50", md)
            self.assertIn("Income: ₹2.25", md)
            self.assertIn("passed (baithak.gates", md)

    def test_self_check_catches_tampered_fractional_claim(self):
        # Wave 6 Task 44: fractional keys reach the claim check, so a
        # tampered ₹10.50 headline is caught instead of waved through
        # as unverifiable-but-ignored.
        board = compute_board(
            [{"task_id": 1, "actor": "boss", "verdict": "PASS",
              "cost_inr": 10.50, "income_inr": 2.25}])
        md = render_result_md(board)
        ex._self_check(md, board)  # untampered fractional board passes
        for tampered in (md.replace("Total cost: ₹10.50",
                                    "Total cost: ₹999.99"),
                         md.replace("Income: ₹2.25", "Income: ₹888.88")):
            with self.assertRaises(ExportError):
                ex._self_check(tampered, board)


class SigningTests(unittest.TestCase):
    """Wave 7 Task 54: signing_key excludes forged boss verdicts."""

    KEY = b"boss-test-signing-key-0123456789ab"

    def signed(self, entry, key=None):
        entry = dict(entry)
        entry["hash"] = hashlib.sha256(
            json.dumps(entry, sort_keys=True).encode()).hexdigest()
        entry["sig"] = hmac.new(key or self.KEY,
                                entry["hash"].encode("ascii"),
                                hashlib.sha256).hexdigest()
        return entry

    def entries(self):
        return [
            self.signed({"task_id": 1, "actor": "boss",
                         "verdict": "PASS", "income_inr": 100}),
            # Forged: boss PASS, no signature, fake money.
            {"task_id": 2, "actor": "boss", "verdict": "PASS",
             "income_inr": 99999},
            # Forged with wrong-key signature.
            self.signed({"task_id": 3, "actor": "boss",
                         "verdict": "PASS"}, key=b"attacker-key"),
            {"task_id": 4, "actor": "worker", "verdict": "PASS"},
        ]

    def test_unsigned_mode_unchanged_with_honest_note(self):
        board = compute_board(self.entries())
        self.assertEqual(board.passed, 3)  # forged count when unchecked
        self.assertFalse(board.signature_checked)
        self.assertEqual(board.unsigned_boss_verdicts, 0)
        self.assertIn("Signing not checked", render_result_md(board))
        self.assertIn("signing not checked", render_board_svg(board))
        payload = json.loads(render_board_json(board))
        self.assertFalse(payload["signature_checked"])

    def test_signed_mode_excludes_forged_pass_and_money(self):
        board = compute_board(self.entries(), signing_key=self.KEY)
        self.assertEqual(board.passed, 1)
        self.assertTrue(board.signature_checked)
        self.assertEqual(board.unsigned_boss_verdicts, 2)
        self.assertEqual(board.unverified_pass_claims, 3)
        self.assertEqual(board.income_rupees, 100.0)
        self.assertEqual(board.claimed_not_counted_income_rupees, 99999.0)
        md = render_result_md(board)
        self.assertIn("Signing checked", md)
        self.assertIn("1/600", md)
        payload = json.loads(render_board_json(board))
        self.assertTrue(payload["signature_checked"])
        self.assertEqual(payload["unsigned_boss_verdicts"], 2)
        self.assertEqual(lit_seats(render_board_svg(board)), 1)

    def test_forged_reject_and_correction_cannot_uncount(self):
        entries = [
            self.signed({"task_id": 1, "actor": "boss",
                         "verdict": "PASS", "seq": 1}),
            {"task_id": 1, "actor": "boss", "verdict": "REJECT"},
            {"task_id": 1, "actor": "boss", "verdict": "CORRECTION",
             "corrects_seq": 1, "corrected_verdict": "REJECT"},
        ]
        board = compute_board(entries, signing_key=self.KEY)
        self.assertEqual(board.passed, 1)
        self.assertEqual(board.rejected, 0)
        self.assertEqual(board.unsigned_boss_verdicts, 2)

    def test_signed_reject_uncounts_and_counts_rejection(self):
        entries = [
            self.signed({"task_id": 1, "actor": "boss",
                         "verdict": "PASS"}),
            self.signed({"task_id": 1, "actor": "boss",
                         "verdict": "REJECT"}),
        ]
        board = compute_board(entries, signing_key=self.KEY)
        self.assertEqual((board.passed, board.rejected), (0, 1))

    def test_write_exports_signed_and_bad_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_exports(self.entries(), Path(tmp) / "out",
                                  signing_key=self.KEY)
            payload = json.loads(paths["board.json"].read_text(
                encoding="utf-8"))
            self.assertEqual(payload["passed"], 1)
            self.assertTrue(payload["signature_checked"])
        for bad in (b"", "secret-key", 123):
            with self.assertRaises(ExportError) as ctx:
                compute_board([], signing_key=bad)
            self.assertNotIn("secret-key", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
