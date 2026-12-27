"""Tests for baithak.dashboard (Wave 2, Task 13/600).

Run:  python3 -m unittest discover -s app/tests -v
  or: python3 app/tests/test_dashboard.py
Stdlib only, offline.
"""

import hashlib
import hmac
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baithak.dashboard import (  # noqa: E402
    compute_stats,
    format_rupees,
    load_entries,
    main,
    recent_verdicts,
    render_dashboard,
    wave_progress,
    write_dashboard,
)

# Money-bearing entries name the boss as actor: since the Wave 6
# money-hole fix (mirroring export's Wave 5 hole 4), headline
# cost/income count only boss-verified PASS/merge events. Without
# "actor": "boss" every amount below would be claimed_not_counted.
FIXTURE = [
    {"id": 1, "wave": 1, "title": "Competitors & gap", "worker": "Researcher",
     "actor": "boss", "status": "passed",
     "reason": "Boss-checked, gap is real",
     "proof": "wave1/01-competitors.md", "cost": 0, "income": 0},
    {"id": 2, "wave": 1, "title": "Architecture", "actor": "boss",
     "status": "PASS", "reason": "Stdlib core, offline", "cost": "₹0"},
    {"id": 3, "wave": 1, "title": "Bad worker output", "actor": "boss",
     "status": "rejected",
     "reason": "Test failed: expected 3, got 1", "cost": 50},
    {"id": 4, "wave": 2, "title": "Dashboard", "status": "running"},
    {"id": 5, "wave": 2, "title": "Mystery entry"},  # no verdict
    {"id": 6, "wave": 2, "title": "Setup sprint", "actor": "boss",
     "status": "passed", "reason": "Client paid", "income": "₹2,999"},
]


class CountMathTests(unittest.TestCase):
    def test_counts_and_money_from_fixture(self):
        stats = compute_stats(FIXTURE)
        self.assertEqual(stats.passed, 3)
        self.assertEqual(stats.rejected, 1)
        self.assertEqual(stats.running, 1)
        self.assertEqual(stats.other, 1)
        self.assertEqual(stats.entries, 6)
        self.assertEqual(stats.total_goal, 600)
        # Boss-verified money only: task 6's ₹2,999 income counts;
        # task 3's REJECT-verdict ₹50 is a refused claim, shown as
        # claimed_not_counted, so headline cost is ₹0 (was ₹50 when
        # every entry summed -- the money hole).
        self.assertEqual(stats.cost_rupees, 0.0)
        self.assertEqual(stats.income_rupees, 2999.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 50.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 0.0)
        self.assertAlmostEqual(stats.progress_percent, 0.5)

    def test_board_numbers_rendered_from_data(self):
        html = render_dashboard(FIXTURE)
        self.assertIn("3 <small>/ 600</small>", html)
        self.assertIn(">3/600<", html)
        # ₹50 appears only as claimed_not_counted (board cell +
        # reject card), never as headline cost; ₹2,999 is counted.
        self.assertIn("(claimed_not_counted_cost_inr)", html)
        self.assertIn("(claimed_not_counted_income_inr)", html)
        self.assertIn("₹50", html)
        self.assertIn("₹2,999", html)
        # Rejection count cell (computed, not the fixture's raw text)
        self.assertIn('<div class="v bad">1</div>', html)

    def test_empty_ledger_is_honest_zero(self):
        stats = compute_stats([])
        self.assertEqual((stats.passed, stats.rejected, stats.entries),
                         (0, 0, 0))
        self.assertEqual(stats.cost_rupees, 0.0)
        self.assertEqual(stats.income_rupees, 0.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 0.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 0.0)
        html = render_dashboard([])
        self.assertIn("0 <small>/ 600</small>", html)
        self.assertIn("₹0", html)
        self.assertIn("No tasks recorded yet.", html)

    def test_status_aliases_including_hindi_and_decorated(self):
        entries = [
            {"status": "✅ passed (boss-checked 2026-12-27)"},
            {"verdict": "पास"},
            {"status": "REJECT"},
            {"result": "failed"},
            {"status": "अस्वीकृत"},
            {"status": "in_progress"},
            {"status": "something-else"},
        ]
        stats = compute_stats(entries)
        self.assertEqual(stats.passed, 2)
        self.assertEqual(stats.rejected, 3)
        self.assertEqual(stats.running, 1)
        self.assertEqual(stats.other, 1)

    def test_money_event_form_and_string_amounts(self):
        # Formats still parse and count, but only on boss-verified
        # PASS events, so each entry carries actor/verdict (bare
        # money entries are claimed_not_counted -- see
        # MoneyVerificationTests). Distinct ids: dedup is per
        # task+attempt.
        entries = [
            {"id": 1, "actor": "boss", "verdict": "PASS",
             "type": "cost", "amount": "1,250.50"},
            {"id": 2, "actor": "boss", "verdict": "PASS",
             "kind": "income", "amount": 100},
            {"id": 3, "actor": "boss", "status": "passed",
             "cost_inr": "Rs. 49.50", "earnings_rupees": "₹1,00,000"},
        ]
        stats = compute_stats(entries)
        self.assertEqual(stats.cost_rupees, 1300.0)
        self.assertEqual(stats.income_rupees, 100100.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 0.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 0.0)

    def test_invalid_money_raises_never_silent_zero(self):
        with self.assertRaises(ValueError):
            compute_stats([{"status": "passed", "cost": "free-ish"}])
        with self.assertRaises(ValueError):
            compute_stats([{"status": "passed", "income": True}])
        with self.assertRaises(ValueError):
            compute_stats([], total=0)

    def test_progress_bar_caps_but_count_stays_honest(self):
        entries = [{"status": "passed"}] * 5
        html = render_dashboard(entries, total=4)
        self.assertIn("5 <small>/ 4</small>", html)   # count not capped
        self.assertIn("width:100.00%", html)          # bar capped
        self.assertIn("125.0%", html)


class MoneyVerificationTests(unittest.TestCase):
    """Wave 6 Task 41: dashboard money mirrors export (Wave 5
    hole 4) -- headline counts only boss-verified verdict/merge
    events, deduplicated per task+attempt; rejected / unverified
    claims are claimed_not_counted, shown separately."""

    def test_worker_entry_money_not_counted_shown_claimed(self):
        # The hole: a worker PASS carrying fake money summed
        # straight into headline cost/income.
        entries = [
            {"id": "X", "actor": "worker", "verdict": "PASS",
             "cost_inr": 9999, "income_inr": 88888},
            {"id": "Y", "actor": "boss", "boss_checked": True,
             "verdict": "PASS", "cost_inr": 0, "income_inr": 0},
            {"id": "Z", "status": "passed", "income": 777},  # no boss
        ]
        stats = compute_stats(entries)
        self.assertEqual(stats.cost_rupees, 0.0)
        self.assertEqual(stats.income_rupees, 0.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 9999.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees,
                         88888.0 + 777.0)
        html = render_dashboard(entries)
        self.assertIn("(claimed_not_counted_cost_inr)", html)
        self.assertIn("₹9,999", html)
        self.assertIn("Claimed cost, not counted", html)

    def test_rejected_claim_not_double_counted(self):
        # Exact boss-loop shape: the ₹5,000 claim is ledgered on
        # worker_submitted (actor boss, boss_checked,
        # cost_trusted=False) AND on the REJECT verdict. Headline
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
        stats = compute_stats(entries)
        self.assertEqual(stats.cost_rupees, 0.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 5000.0)
        self.assertEqual(stats.rejected, 1)
        html = render_dashboard(entries)
        # Board claimed cell + the one winning card; the duplicate
        # worker_submitted card shows no amount.
        self.assertEqual(html.count("₹5,000"), 2)

    def test_verdict_and_merge_same_attempt_count_once(self):
        stats = compute_stats([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100,
             "income_inr": 40},
            {"event": "task_merged", "actor": "boss", "task_id": "T1",
             "attempt": 1, "cost_inr": 100, "income_inr": 40},
        ])
        self.assertEqual(stats.cost_rupees, 100.0)
        self.assertEqual(stats.income_rupees, 40.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 0.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 0.0)

    def test_boss_merge_without_verdict_counts_reject_merge_does_not(self):
        stats = compute_stats([
            {"event": "merge", "actor": "boss", "task_id": "T1",
             "attempt": 1, "income_inr": 10},
            {"event": "merge", "actor": "boss", "task_id": "T2",
             "attempt": 1, "verdict": "REJECT", "income_inr": 20},
            {"event": "verdict", "actor": "boss", "task_id": "T3",
             "attempt": 1, "verdict": "CORRECTION", "income_inr": 30},
        ])
        self.assertEqual(stats.income_rupees, 10.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 50.0)

    def test_claim_matching_verified_not_reclaimed_excess_claimed(self):
        matching = compute_stats([
            {"event": "worker_submitted", "actor": "boss",
             "boss_checked": True, "task_id": "T1", "attempt": 1,
             "cost_inr": 100, "cost_trusted": False},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
        ])
        self.assertEqual(matching.cost_rupees, 100.0)
        self.assertEqual(matching.claimed_not_counted_cost_rupees, 0.0)
        excess = compute_stats([
            {"event": "worker_submitted", "actor": "boss",
             "task_id": "T1", "attempt": 1, "cost_inr": 5000,
             "cost_trusted": False},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
        ])
        self.assertEqual(excess.cost_rupees, 100.0)
        self.assertEqual(excess.claimed_not_counted_cost_rupees, 4900.0)

    def test_distinct_attempts_each_count_latest_same_attempt_wins(self):
        stats = compute_stats([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 100},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": "1", "verdict": "PASS", "cost_inr": 150},
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 2, "verdict": "PASS", "cost_inr": 200},
            {"event": "verdict", "actor": "boss", "task_id": "T2",
             "attempt": 1, "verdict": "PASS", "cost_inr": 7},
        ])
        self.assertEqual(stats.cost_rupees, 357.0)  # 150 + 200 + 7

    def test_rework_blocked_nonverdict_and_bare_money_not_counted(self):
        stats = compute_stats([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "REWORK", "cost_inr": 10},
            {"event": "verdict", "actor": "boss", "task_id": "T2",
             "attempt": 1, "verdict": "BLOCKED", "income_inr": 20},
            {"event": "attempt_started", "actor": "boss",
             "boss_checked": True, "task_id": "T3", "attempt": 1,
             "cost_inr": 30},
            {"task_id": "T4", "cost_inr": 40},  # bare money, no boss
            {"type": "cost", "amount": 50},     # bare money event
        ])
        self.assertEqual((stats.cost_rupees, stats.income_rupees),
                         (0.0, 0.0))
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 130.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 20.0)

    def test_untrusted_flag_and_contradictory_actor_not_counted(self):
        stats = compute_stats([
            {"event": "verdict", "actor": "boss", "task_id": "T1",
             "attempt": 1, "verdict": "PASS", "cost_inr": 10,
             "cost_trusted": False, "income_inr": 5},
            {"actor": "boss", "checked_by": "worker", "task_id": "T2",
             "verdict": "PASS", "cost_inr": 20},
        ])
        self.assertEqual(stats.cost_rupees, 0.0)
        self.assertEqual(stats.income_rupees, 5.0)  # only cost untrusted
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 30.0)

    def test_boss_checked_legacy_pass_counts_worker_event_does_not(self):
        stats = compute_stats([
            {"task_id": "T1", "boss_checked": True, "verdict": "PASS",
             "cost_inr": 10},
            {"event": "worker_submitted", "boss_checked": True,
             "actor": "boss", "task_id": "T2", "attempt": 1,
             "cost_inr": 20, "cost_trusted": False},
        ])
        self.assertEqual(stats.cost_rupees, 10.0)
        self.assertEqual(stats.claimed_not_counted_cost_rupees, 20.0)

    def test_invalid_money_raises_even_on_unverified_entries(self):
        # Garbage must never silently become ₹0, counted or claimed.
        for bad in ("abc", "", "₹", True, [1], {"x": 1},
                    float("nan"), float("inf"), -5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                compute_stats([{"actor": "worker", "verdict": "REJECT",
                                "cost_inr": bad}])

    def test_claimed_zeros_honest_on_empty_board(self):
        html = render_dashboard([])
        self.assertIn("(claimed_not_counted_cost_inr)", html)
        self.assertIn("(claimed_not_counted_income_inr)", html)
        self.assertIn("Claimed cost, not counted", html)
        self.assertIn("₹0", html)


class EscapingAndSafetyTests(unittest.TestCase):
    EVIL = [{
        "id": '1"><script>alert(1)</script>',
        "title": '<script>alert("xss")</script>',
        "worker": '<img src=x onerror=alert(1)>',
        "status": "rejected",
        "reason": '"><svg onload=alert(1)> & "quotes"',
        "proof": "javascript:alert(1)",
        "date": "<b>2026-12-27</b>",
    }]

    def test_all_ledger_text_escaped(self):
        html = render_dashboard(self.EVIL, title="<script>title</script>")
        self.assertNotIn("<script>", html)
        self.assertNotIn("<img", html)
        self.assertNotIn("<svg", html)
        self.assertNotIn("onerror=alert(1)>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;img", html)
        self.assertIn("&quot;", html)
        self.assertIn("&amp;", html)

    def test_unsafe_proof_never_becomes_href(self):
        for proof in ("javascript:alert(1)", "https://example.com/x",
                      "//example.com/x", "/etc/passwd",
                      'x" onclick="alert(1)'):
            html = render_dashboard(
                [{"status": "passed", "title": "t", "proof": proof}])
            self.assertNotIn(f'href="{proof}"', html)
            self.assertNotIn("onclick=\"alert", html)

    def test_safe_relative_proof_links(self):
        html = render_dashboard(FIXTURE)
        self.assertIn('href="wave1/01-competitors.md"', html)
        # Dashboard in a subfolder linking up to proofs is legitimate.
        html = render_dashboard(
            [{"status": "passed", "title": "t",
              "proof": "../wave1/01-competitors.md"}])
        self.assertIn('href="../wave1/01-competitors.md"', html)

    def test_no_external_resources_or_scripts(self):
        html = render_dashboard(FIXTURE)
        for marker in ("http://", "https://", "<script", "<link",
                       "@import", "url(", "src=", "fetch("):
            self.assertNotIn(marker, html, marker)
        self.assertIn("<style>", html)  # inline CSS only
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn('<meta charset="utf-8">', html)


class LabelAndCardTests(unittest.TestCase):
    def test_trilingual_labels_present(self):
        html = render_dashboard(FIXTURE)
        # Hindi (Devanagari)
        for text in ("लेजर बोर्ड", "पास हुए काम", "कुल लागत", "कुल आय",
                     "कारण", "सबूत नहीं, तो मर्ज नहीं"):
            self.assertIn(text, html, text)
        # Hinglish
        for text in ("Pass hue kaam", "Reject hue (garbar)", "Kul cost",
                     "Wajah", "Saboot nahi, to merge nahi"):
            self.assertIn(text, html, text)
        # English
        for text in ("Tasks passed", "Rejected", "Total cost",
                     "Total income", "Reason",
                     "No proof, no merge. No check, no count.",
                     "Local only · No account · No tracking · Offline"):
            self.assertIn(text, html, text)

    def test_cards_show_pass_and_reject_reasons(self):
        html = render_dashboard(FIXTURE)
        self.assertIn("Boss-checked, gap is real", html)       # pass reason
        self.assertIn("Test failed: expected 3, got 1", html)  # reject reason
        self.assertIn('class="card pass"', html)
        self.assertIn('class="card reject"', html)
        self.assertIn('class="card running"', html)
        self.assertIn("#1 · Competitors &amp; gap", html)

    def test_hindi_title_and_nukta_survive(self):
        title = "सबसे कमज़ोर बीस्ट टेमर — क़िला"
        html = render_dashboard(
            [{"status": "passed", "title": title, "reason": "ठीक है"}])
        self.assertIn(title, html)
        self.assertIn("ठीक है", html)


class InputAndFileTests(unittest.TestCase):
    def test_jsonl_path_loading_with_blank_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text(
                "\n".join(json.dumps(e) for e in FIXTURE) + "\n\n",
                encoding="utf-8")
            entries = load_entries(path)
            self.assertEqual(len(entries), 6)
            self.assertIn("3 <small>/ 600</small>",
                          render_dashboard(str(path)))

    def test_bad_jsonl_raises_with_line_number(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.jsonl"
            path.write_text('{"status": "passed"}\nnot json\n',
                            encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                load_entries(path)
            self.assertIn(":2:", str(ctx.exception))
            path.write_text('["not", "an", "object"]\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_entries(path)

    def test_non_dict_entry_raises(self):
        with self.assertRaises(TypeError):
            load_entries([{"status": "passed"}, "oops"])
        with self.assertRaises(TypeError):
            compute_stats([42])

    def test_write_dashboard_creates_single_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "sub" / "dashboard.html"
            returned = write_dashboard(FIXTURE, out)
            self.assertEqual(returned, out)
            text = out.read_text(encoding="utf-8")
            self.assertIn("3 <small>/ 600</small>", text)
            self.assertEqual(text, render_dashboard(FIXTURE))

    def test_cli_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.jsonl"
            ledger.write_text(
                "\n".join(json.dumps(e) for e in FIXTURE), encoding="utf-8")
            out = Path(tmp) / "board.html"
            self.assertEqual(main([str(ledger), "-o", str(out)]), 0)
            self.assertIn("₹2,999", out.read_text(encoding="utf-8"))


class RupeeFormatTests(unittest.TestCase):
    def test_indian_grouping(self):
        cases = {
            0: "₹0", 50: "₹50", 999: "₹999", 1250: "₹1,250",
            100000: "₹1,00,000", 12345678: "₹1,23,45,678",
            1250.5: "₹1,250.50", 0.99: "₹0.99", -500: "-₹500",
            1.999: "₹2",
        }
        for amount, expected in cases.items():
            self.assertEqual(format_rupees(amount), expected, amount)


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
            self.signed({"id": 1, "actor": "boss", "status": "passed",
                         "income": 100}),
            self.signed({"id": 1, "actor": "boss", "status": "passed",
                         "income": 100}),  # duplicate: unique task
            {"id": 2, "actor": "boss", "status": "passed",
             "income": 99999},  # forged, unsigned
            self.signed({"id": 3, "actor": "boss", "status": "passed"},
                        key=b"attacker-key"),  # wrong key
            {"id": 4, "actor": "worker", "status": "passed"},
            {"id": 5, "status": "running"},
        ]

    def test_unsigned_mode_unchanged_with_honest_note(self):
        stats = compute_stats(self.entries())
        self.assertEqual(stats.passed, 5)  # every pass entry counts
        self.assertFalse(stats.signature_checked)
        self.assertEqual(stats.unsigned_boss_verdicts, 0)
        self.assertIn("Signing not checked",
                      render_dashboard(self.entries()))

    def test_signed_mode_excludes_forged_pass_and_money(self):
        stats = compute_stats(self.entries(), signing_key=self.KEY)
        self.assertEqual(stats.passed, 1)  # unique signed boss task
        self.assertTrue(stats.signature_checked)
        self.assertEqual(stats.unsigned_boss_verdicts, 2)
        self.assertEqual(stats.income_rupees, 100.0)
        self.assertEqual(stats.claimed_not_counted_income_rupees, 99999.0)
        html = render_dashboard(self.entries(), signing_key=self.KEY)
        self.assertIn("Signing checked", html)
        self.assertIn("1 <small>/ 600</small>", html)

    def test_forged_reject_cannot_uncount_signed_pass(self):
        entries = [
            self.signed({"id": 1, "actor": "boss", "status": "passed"}),
            {"id": 1, "actor": "boss", "status": "rejected"},
        ]
        stats = compute_stats(entries, signing_key=self.KEY)
        self.assertEqual((stats.passed, stats.rejected), (1, 0))
        self.assertEqual(stats.unsigned_boss_verdicts, 1)

    def test_signed_reject_uncounts(self):
        entries = [
            self.signed({"id": 1, "actor": "boss", "status": "passed"}),
            self.signed({"id": 1, "actor": "boss", "status": "rejected"}),
        ]
        stats = compute_stats(entries, signing_key=self.KEY)
        self.assertEqual((stats.passed, stats.rejected), (0, 1))

    def test_write_dashboard_signed_and_bad_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = write_dashboard(self.entries(), Path(tmp) / "b.html",
                                  signing_key=self.KEY)
            self.assertIn("Signing checked",
                          out.read_text(encoding="utf-8"))
        for bad in (b"", "secret-key", 123):
            with self.assertRaises(ValueError) as ctx:
                compute_stats([], signing_key=bad)
            self.assertNotIn("secret-key", str(ctx.exception))


class LiveLedgerViewTests(unittest.TestCase):
    """Wave 11 Task 91: recent verdicts timeline + wave bars."""

    ENTRIES = [
        {"id": 1, "wave": 1, "title": "Gap", "actor": "boss",
         "verdict": "PASS", "date": "2026-12-27", "reason": "checked"},
        {"id": 2, "wave": 1, "title": "Arch", "actor": "boss",
         "verdict": "REJECT", "reason": "garbar"},
        {"id": 2, "wave": 1, "title": "Arch", "actor": "boss",
         "verdict": "PASS", "reason": "retry ok"},
        {"id": 3, "wave": 2, "title": "Dash", "status": "running"},
        {"id": 4, "wave": 2, "title": "Claim", "actor": "worker",
         "verdict": "PASS"},
        {"id": 5, "title": "No wave", "verdict": "REWORK"},
    ]

    def test_recent_verdicts_newest_first_with_actor_labels(self):
        verdicts = recent_verdicts(self.ENTRIES)
        self.assertEqual([v.verdict for v in verdicts],
                         ["rework", "pass", "pass", "reject", "pass"])
        self.assertEqual([v.actor for v in verdicts],
                         ["unrecorded", "worker", "boss", "boss", "boss"])
        self.assertEqual(verdicts[-1].title, "Gap")
        self.assertEqual(len(recent_verdicts(self.ENTRIES, limit=2)), 2)
        self.assertEqual(recent_verdicts(self.ENTRIES, limit=0), [])
        with self.assertRaises(ValueError):
            recent_verdicts(self.ENTRIES, limit=-1)

    def test_wave_progress_unique_tasks_latest_state_wins(self):
        waves = wave_progress(self.ENTRIES)
        self.assertEqual([w.wave for w in waves], [1, 2, None])
        # Wave 1: task 2 reject-then-pass counts passed, not rejected.
        self.assertEqual((waves[0].tasks, waves[0].passed,
                          waves[0].rejected), (2, 2, 0))
        self.assertEqual(waves[0].percent, 100.0)
        self.assertEqual((waves[1].tasks, waves[1].passed,
                          waves[1].running), (2, 1, 1))
        self.assertEqual((waves[2].tasks, waves[2].rejected), (1, 1))

    def test_live_section_rendered_escaped(self):
        entries = self.ENTRIES + [
            {"id": 9, "wave": 2, "actor": "boss", "verdict": "REJECT",
             "title": "<script>alert(1)</script>", "reason": "<b>x</b>"}]
        html = render_dashboard(entries)
        self.assertIn("Live ledger", html)
        self.assertIn("Recent verdicts", html)
        self.assertIn("Wave progress", html)
        self.assertIn("हाल के फैसले", html)
        self.assertIn('class="timeline"', html)
        self.assertIn("2/2 · 100.0%", html)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        # Newest verdict appears before older ones in the timeline.
        self.assertLess(html.index("&lt;script&gt;"),
                        html.index("Gap</strong>"))

    def test_empty_live_section_honest(self):
        html = render_dashboard([])
        self.assertIn("No verdicts recorded yet.", html)
        self.assertEqual(wave_progress([]), [])
        self.assertEqual(recent_verdicts([]), [])

    def test_signed_mode_forged_and_worker_verdicts_excluded(self):
        key = SigningTests.KEY
        signer = SigningTests()
        entries = [
            signer.signed({"id": 1, "wave": 1, "actor": "boss",
                           "verdict": "PASS", "title": "Real"}),
            {"id": 1, "wave": 1, "actor": "boss", "verdict": "REJECT",
             "title": "Forged reject"},  # unsigned: must not override
            {"id": 2, "wave": 1, "actor": "worker", "verdict": "PASS",
             "title": "Worker claim"},
        ]
        verdicts = recent_verdicts(entries, signing_key=key)
        self.assertEqual([v.title for v in verdicts], ["Real"])
        waves = wave_progress(entries, signing_key=key)
        self.assertEqual((waves[0].tasks, waves[0].passed,
                          waves[0].rejected, waves[0].other),
                         (2, 1, 0, 1))
        html = render_dashboard(entries, signing_key=key)
        timeline = html.split('class="timeline"')[1].split("</ol>")[0]
        self.assertIn("Real", timeline)
        self.assertNotIn("Forged reject", timeline)
        self.assertNotIn("Worker claim", timeline)


if __name__ == "__main__":
    unittest.main(verbosity=2)
