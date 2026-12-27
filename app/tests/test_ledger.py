# SPDX-License-Identifier: MIT
"""Tests for baithak.ledger -- append-only hash-chained JSONL ledger.

Run from the project root (``600-agents-sabha-os/``) with either:
    python -m unittest discover -s app/tests -v
    python app/tests/test_ledger.py
Stdlib only, fully offline, each test in its own temp directory.
"""

import hashlib
import hmac
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baithak.ledger import (  # noqa: E402
    GENESIS_HASH,
    Ledger,
    LedgerError,
    canonical_json,
    compute_hash,
    count_passed_entries,
)

# क़ = क + nukta (U+0915 U+093C); ड़ / ज़ likewise. These must survive
# byte-exact -- automated Devanagari rewriting corrupting nukta is a
# known failure mode in this project.
HINDI_TITLE = "क़ानून की बैठक — उधार खाता ड़ ज़ ₹600"
FIXED_NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)


def boss_pass(task_id, **extra):
    return {"task_id": task_id, "verdict": "PASS", "actor": "boss", **extra}


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "ledger.jsonl"
        self.ledger = Ledger(self.path, clock=lambda: FIXED_NOW)

    def append_three(self):
        self.ledger.append(boss_pass("W2-009", title="पहला काम"))
        self.ledger.append(
            {"task_id": "W2-010", "verdict": "REWORK", "actor": "boss",
             "title": "दूसरा काम"}
        )
        self.ledger.append(boss_pass("W2-011", title="तीसरा काम"))

    def raw_lines(self):
        return self.path.read_bytes().decode("utf-8").splitlines()

    def write_lines(self, lines):
        self.path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


class TestAppendAndRead(LedgerTestCase):
    def test_missing_file_is_empty_ledger(self):
        self.assertEqual(self.ledger.read_all(), [])
        self.assertEqual(len(self.ledger), 0)
        result = self.ledger.verify()
        self.assertTrue(result.ok)
        self.assertTrue(result)  # __bool__
        self.assertEqual(result.entries, 0)
        self.assertEqual(result.head_hash, GENESIS_HASH)
        self.assertEqual(self.ledger.head_hash(), GENESIS_HASH)
        self.assertEqual(self.ledger.count_passed(), 0)
        self.assertFalse(self.path.exists())  # reading creates nothing

    def test_empty_file_is_empty_ledger(self):
        self.path.write_bytes(b"")
        self.assertEqual(self.ledger.read_all(), [])
        self.assertTrue(self.ledger.verify().ok)

    def test_append_adds_seq_timestamp_prev_and_hash(self):
        stored = self.ledger.append(boss_pass("W2-009", title="Ledger"))
        self.assertEqual(stored["seq"], 1)
        self.assertEqual(stored["prev_hash"], GENESIS_HASH)
        self.assertEqual(stored["ts"], "2026-12-27T12:00:00+00:00")
        self.assertEqual(stored["timestamp"], stored["ts"])
        self.assertEqual(stored["ledger_version"], 1)
        self.assertEqual(len(stored["hash"]), 64)
        self.assertEqual(stored["hash"], compute_hash(stored))
        second = self.ledger.append(boss_pass("W2-010"))
        self.assertEqual(second["seq"], 2)
        self.assertEqual(second["prev_hash"], stored["hash"])
        self.assertEqual(self.ledger.read_all(), [stored, second])
        self.assertEqual(self.ledger.head_hash(), second["hash"])
        self.assertTrue(self.ledger.verify().ok)

    def test_append_does_not_mutate_caller_dict(self):
        entry = boss_pass("W2-009", evidence=["a.py"])
        snapshot = json.loads(json.dumps(entry))
        stored = self.ledger.append(entry)
        self.assertEqual(entry, snapshot)
        stored["title"] = "mutating the return value"
        self.assertNotIn("title", self.ledger.read_all()[0])

    def test_append_creates_parent_directories(self):
        deep = Ledger(Path(self._tmp.name) / "a" / "b" / "ledger.jsonl")
        deep.append(boss_pass("W2-009"))
        self.assertEqual(len(deep.read_all()), 1)

    def test_persistence_across_instances(self):
        self.append_three()
        again = Ledger(self.path)
        self.assertEqual(len(again), 3)
        self.assertEqual([e["seq"] for e in again], [1, 2, 3])
        self.assertTrue(again.verify().ok)
        fourth = again.append(boss_pass("W2-012"))
        self.assertEqual(fourth["seq"], 4)

    def test_naive_clock_taken_as_utc_and_aware_converted(self):
        naive = Ledger(self.path, clock=lambda: datetime(2026, 12, 27, 12, 0))
        self.assertEqual(
            naive.append(boss_pass("A"))["ts"], "2026-12-27T12:00:00+00:00"
        )
        ist = timezone(timedelta(hours=5, minutes=30))
        aware = Ledger(
            Path(self._tmp.name) / "ist.jsonl",
            clock=lambda: datetime(2026, 12, 27, 17, 30, tzinfo=ist),
        )
        self.assertEqual(
            aware.append(boss_pass("A"))["ts"], "2026-12-27T12:00:00+00:00"
        )

    def test_reserved_keys_rejected(self):
        for key in ("seq", "ts", "timestamp", "ledger_version",
                    "prev_hash", "hash"):
            with self.subTest(key=key):
                with self.assertRaises(LedgerError):
                    self.ledger.append({"task_id": "X", key: "forged"})
        self.assertEqual(self.ledger.read_all(), [])

    def test_invalid_entries_rejected(self):
        bad_entries = [
            {},                                   # empty
            "not a dict",
            {"task_id": "X", "blob": b"bytes"},   # not JSON data
            {"task_id": "X", "when": FIXED_NOW},  # datetime not JSON data
            {"task_id": "X", "score": float("nan")},
            {"task_id": "X", "score": float("inf")},
            {1: "int key"},                       # keys must be strings
            {"nested": {2: "int key"}},
        ]
        for entry in bad_entries:
            with self.subTest(entry=repr(entry)):
                with self.assertRaises(LedgerError):
                    self.ledger.append(entry)
        self.assertEqual(self.ledger.read_all(), [])

    def test_nested_json_data_round_trips(self):
        entry = {
            "task_id": "W2-009",
            "verdict": "PASS",
            "actor": "boss",
            "score": {"deterministic": 0.92, "judge": None},
            "checks": [{"name": "tests", "passed": True, "evidence": "14/14"}],
            "cost_inr": 0,
            "pair": ("tuple", "becomes list"),
        }
        stored = self.ledger.append(entry)
        self.assertEqual(stored["pair"], ["tuple", "becomes list"])
        self.assertEqual(self.ledger.read_all()[0], stored)
        self.assertTrue(self.ledger.verify().ok)

    def test_canonical_json_sorted_compact_unescaped(self):
        self.assertEqual(
            canonical_json({"b": 1, "a": "बैठक"}), '{"a":"बैठक","b":1}'
        )
        # Key order must not change the hash.
        self.assertEqual(
            compute_hash({"a": 1, "b": 2}), compute_hash({"b": 2, "a": 1})
        )

    def test_concurrent_appends_get_unique_seqs(self):
        ledger = Ledger(self.path)  # real clock
        errors = []

        def worker(n):
            try:
                ledger.append(boss_pass(f"T-{n}"))
            except Exception as exc:  # noqa: BLE001 - reported below
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        seqs = [e["seq"] for e in ledger.read_all()]
        self.assertEqual(seqs, list(range(1, 21)))
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 20)


class TestHindiRoundTrip(LedgerTestCase):
    def test_devanagari_and_nukta_byte_exact(self):
        stored = self.ledger.append(
            boss_pass("W2-009", title=HINDI_TITLE, नोट="क़ ख़ ग़ ज़ ड़ ढ़ फ़")
        )
        raw = self.path.read_bytes()
        # Stored as real UTF-8 Devanagari, never \uXXXX escapes.
        self.assertIn(HINDI_TITLE.encode("utf-8"), raw)
        self.assertNotIn(b"\\u0915", raw)
        back = self.ledger.read_all()[0]
        self.assertEqual(back, stored)
        self.assertEqual(back["title"], HINDI_TITLE)
        # Codepoint-exact: nukta combining marks preserved, not normalized away.
        self.assertEqual(
            [hex(ord(c)) for c in back["title"][:2]], ["0x915", "0x93c"]
        )
        self.assertTrue(self.ledger.verify().ok)

    def test_zwj_emoji_and_mixed_script_round_trip(self):
        title = "Baithak बैठक शुरू 🎙️ क्ष त्र ज्ञ — kaam ho gaya!"
        self.ledger.append(boss_pass("W2-009", title=title))
        self.assertEqual(self.ledger.read_all()[0]["title"], title)
        self.assertIn(title.encode("utf-8"), self.path.read_bytes())
        self.assertTrue(self.ledger.verify().ok)


class TestVerifyDetectsTampering(LedgerTestCase):
    def test_verify_ok_on_clean_ledger(self):
        self.append_three()
        result = self.ledger.verify()
        self.assertTrue(result.ok)
        self.assertEqual(result.entries, 3)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.head_hash, self.ledger.head_hash())

    def test_edited_field_detected(self):
        self.append_three()
        lines = self.raw_lines()
        entry = json.loads(lines[1])
        entry["verdict"] = "PASS"  # quietly upgrade REWORK to PASS
        lines[1] = canonical_json(entry)
        self.write_lines(lines)
        result = self.ledger.verify()
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_seq, 2)
        self.assertIn("hash mismatch", result.errors[0])

    def test_edited_hindi_title_detected(self):
        self.append_three()
        lines = self.raw_lines()
        lines[0] = lines[0].replace("पहला", "पहली")
        self.write_lines(lines)
        self.assertFalse(self.ledger.verify().ok)

    def test_deleted_middle_entry_detected(self):
        self.append_three()
        lines = self.raw_lines()
        del lines[1]
        self.write_lines(lines)
        result = self.ledger.verify()
        self.assertFalse(result.ok)
        self.assertEqual(result.entries, 1)  # only seq 1 verified good

    def test_reordered_entries_detected(self):
        self.append_three()
        lines = self.raw_lines()
        lines[1], lines[2] = lines[2], lines[1]
        self.write_lines(lines)
        self.assertFalse(self.ledger.verify().ok)

    def test_inserted_forged_entry_detected(self):
        self.append_three()
        lines = self.raw_lines()
        lines.insert(1, lines[0])  # replay seq 1 as a fake extra entry
        self.write_lines(lines)
        self.assertFalse(self.ledger.verify().ok)

    def test_edited_seq_prev_hash_and_hash_detected(self):
        for field, forged in (
            ("seq", 99),
            ("prev_hash", "f" * 64),
            ("hash", "e" * 64),
            ("ts", "2026-12-27T17:30:00+05:30"),  # non-UTC + hash break
        ):
            with self.subTest(field=field):
                self.path.unlink(missing_ok=True)
                self.append_three()
                lines = self.raw_lines()
                entry = json.loads(lines[1])
                entry[field] = forged
                if field == "ts":
                    entry["timestamp"] = forged
                lines[1] = canonical_json(entry)
                self.write_lines(lines)
                self.assertFalse(self.ledger.verify().ok)

    def test_recomputed_single_hash_breaks_next_link(self):
        # Attacker edits entry 2 AND fixes its hash; entry 3's
        # prev_hash still points at the original entry 2 hash.
        self.append_three()
        lines = self.raw_lines()
        entry = json.loads(lines[1])
        entry["verdict"] = "PASS"
        entry["hash"] = compute_hash(entry)
        lines[1] = canonical_json(entry)
        self.write_lines(lines)
        result = self.ledger.verify()
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_seq, 3)

    def test_whole_rewrite_caught_only_by_checkpoint(self):
        # Honest limit: rewriting every hash yields a consistent chain.
        # The recorded head-hash checkpoint is what catches it.
        self.append_three()
        checkpoint_head = self.ledger.head_hash()
        entries = self.ledger.read_all()
        entries[0]["title"] = "rewritten history"
        prev = GENESIS_HASH
        lines = []
        for entry in entries:
            entry["prev_hash"] = prev
            entry["hash"] = compute_hash(entry)
            prev = entry["hash"]
            lines.append(canonical_json(entry))
        self.write_lines(lines)
        self.assertTrue(self.ledger.verify().ok)  # internally consistent
        result = self.ledger.verify(expected_head_hash=checkpoint_head)
        self.assertFalse(result.ok)
        self.assertIn("checkpoint", result.errors[0])

    def test_tail_deletion_caught_by_checkpoint(self):
        self.append_three()
        checkpoint_head = self.ledger.head_hash()
        self.write_lines(self.raw_lines()[:2])  # drop last entry
        self.assertTrue(self.ledger.verify().ok)  # chain alone can't tell
        self.assertFalse(
            self.ledger.verify(expected_head_hash=checkpoint_head).ok
        )
        self.assertFalse(self.ledger.verify(expected_count=3).ok)
        self.assertTrue(
            self.ledger.verify(
                expected_count=2,
                expected_head_hash=self.ledger.head_hash(),
            ).ok
        )

    def test_corrupt_lines_detected(self):
        cases = {
            "invalid json": "{not json",
            "not an object": '["a", "list"]',
            "blank line": "",
            "duplicate key": '{"task_id": "X", "task_id": "Y"}',
        }
        for name, bad_line in cases.items():
            with self.subTest(case=name):
                self.path.unlink(missing_ok=True)
                self.append_three()
                lines = self.raw_lines()
                lines[1] = bad_line
                self.write_lines(lines)
                self.assertFalse(self.ledger.verify().ok)
                with self.assertRaises(LedgerError):
                    self.ledger.read_all()

    def test_invalid_utf8_detected(self):
        self.append_three()
        data = self.path.read_bytes().replace(
            "दूसरा".encode("utf-8"), b"\xff\xfe\xfd"
        )
        self.path.write_bytes(data)
        self.assertFalse(self.ledger.verify().ok)
        with self.assertRaises(LedgerError):
            self.ledger.read_all()

    def test_truncated_last_line_detected(self):
        self.append_three()
        data = self.path.read_bytes()
        self.path.write_bytes(data[:-1])  # strip final newline
        result = self.ledger.verify()
        self.assertFalse(result.ok)
        self.assertIn("truncated", result.errors[0])
        with self.assertRaises(LedgerError):
            self.ledger.read_all()

    def test_append_refuses_tampered_ledger_and_writes_nothing(self):
        self.append_three()
        lines = self.raw_lines()
        entry = json.loads(lines[0])
        entry["title"] = "edited"
        lines[0] = canonical_json(entry)
        self.write_lines(lines)
        before = self.path.read_bytes()
        with self.assertRaises(LedgerError):
            self.ledger.append(boss_pass("W2-099"))
        self.assertEqual(self.path.read_bytes(), before)


class TestCountPassed(LedgerTestCase):
    def test_counts_only_boss_passed_unique_tasks(self):
        self.ledger.append(boss_pass("W2-009"))
        self.ledger.append(boss_pass("W2-009"))  # duplicate: still 1
        self.ledger.append(boss_pass("W2-010"))
        self.ledger.append({"task_id": "W2-011", "verdict": "REWORK",
                            "actor": "boss"})
        self.ledger.append({"task_id": "W2-012", "verdict": "REJECT",
                            "actor": "boss"})
        self.ledger.append({"task_id": "W2-013", "verdict": "BLOCKED",
                            "actor": "boss"})
        self.assertEqual(self.ledger.count_passed(), 2)

    def test_worker_cannot_count_own_pass(self):
        self.ledger.append({"task_id": "W2-009", "verdict": "PASS",
                            "actor": "worker"})
        self.ledger.append({"task_id": "W2-010", "verdict": "PASS"})
        # boss_checked contradicted by a worker actor: does not count.
        self.ledger.append({"task_id": "W2-011", "verdict": "PASS",
                            "actor": "worker", "boss_checked": True})
        self.assertEqual(self.ledger.count_passed(), 0)

    def test_boss_marker_variants_count(self):
        self.ledger.append({"task_id": "A", "verdict": "PASS",
                            "boss_checked": True})
        self.ledger.append({"task_id": "B", "verdict": "PASS",
                            "decided_by": "boss"})
        self.ledger.append({"task_id": "C", "verdict": "PASS-WITH-NOTES",
                            "checked_by": "Boss"})
        self.ledger.append({"task_id": "D", "verdict": "pass_with_notes",
                            "actor": "boss"})
        self.assertEqual(self.ledger.count_passed(), 4)

    def test_latest_boss_verdict_decides(self):
        self.ledger.append({"task_id": "A", "verdict": "REWORK",
                            "actor": "boss"})
        self.ledger.append(boss_pass("A"))       # rework fixed: counts
        self.ledger.append(boss_pass("B"))
        self.ledger.append({"task_id": "B", "verdict": "REJECT",
                            "actor": "boss"})    # reopened: un-counts
        self.ledger.append(boss_pass("C"))
        self.ledger.append({"task_id": "C", "verdict": "REJECT",
                            "actor": "worker"})  # worker can't un-count
        self.assertEqual(self.ledger.count_passed(), 2)

    def test_entries_without_task_id_never_count(self):
        self.ledger.append({"verdict": "PASS", "actor": "boss"})
        self.ledger.append({"task_id": "  ", "verdict": "PASS",
                            "actor": "boss"})
        self.ledger.append({"kind": "note", "text": "बैठक शुरू"})
        self.assertEqual(self.ledger.count_passed(), 0)

    def test_count_refuses_tampered_ledger(self):
        self.append_three()
        lines = self.raw_lines()
        entry = json.loads(lines[1])
        entry["verdict"] = "PASS"  # inflate the count by editing history
        lines[1] = canonical_json(entry)
        self.write_lines(lines)
        with self.assertRaises(LedgerError):
            self.ledger.count_passed()

    def test_count_passed_entries_pure_function(self):
        entries = [boss_pass("A"), boss_pass("A"), boss_pass("B")]
        self.assertEqual(count_passed_entries(entries), 2)


class TestCorrections(LedgerTestCase):
    def test_correction_appends_and_never_edits_history(self):
        self.ledger.append(boss_pass("W2-009", title="गलत शीर्षक"))
        before = self.path.read_bytes()
        correction = self.ledger.append_correction(
            1, "title had a typo; correct title is सही शीर्षक"
        )
        after = self.path.read_bytes()
        self.assertTrue(after.startswith(before))  # history untouched
        self.assertEqual(correction["seq"], 2)
        self.assertEqual(correction["verdict"], "CORRECTION")
        self.assertEqual(correction["corrects_seq"], 1)
        self.assertEqual(correction["task_id"], "W2-009")
        self.assertTrue(self.ledger.verify().ok)
        # Note-only correction does not change the count.
        self.assertEqual(self.ledger.count_passed(), 1)

    def test_correction_can_uncount_and_recount_in_public(self):
        self.ledger.append(boss_pass("W2-009"))
        self.assertEqual(self.ledger.count_passed(), 1)
        self.ledger.append_correction(
            1, "escaped defect found; pass revoked",
            corrected_verdict="REJECT",
        )
        self.assertEqual(self.ledger.count_passed(), 0)
        self.ledger.append_correction(
            1, "defect fixed and re-checked", corrected_verdict="PASS"
        )
        self.assertEqual(self.ledger.count_passed(), 1)
        self.assertTrue(self.ledger.verify().ok)

    def test_correction_to_pass_counts_previously_failed_task(self):
        self.ledger.append({"task_id": "W2-009", "verdict": "REWORK",
                            "actor": "boss"})
        self.assertEqual(self.ledger.count_passed(), 0)
        self.ledger.append_correction(
            1, "rework verified on re-check", corrected_verdict="PASS"
        )
        self.assertEqual(self.ledger.count_passed(), 1)

    def test_worker_correction_does_not_change_count(self):
        self.ledger.append(boss_pass("W2-009"))
        self.ledger.append_correction(
            1, "worker tries to revoke", corrected_verdict="REJECT",
            actor="worker",
        )
        self.assertEqual(self.ledger.count_passed(), 1)

    def test_invalid_corrections_rejected(self):
        self.ledger.append(boss_pass("W2-009"))
        with self.assertRaises(LedgerError):
            self.ledger.append_correction(99, "no such seq")
        with self.assertRaises(LedgerError):
            self.ledger.append_correction(0, "no such seq")
        with self.assertRaises(LedgerError):
            self.ledger.append_correction(1, "   ")
        with self.assertRaises(LedgerError):
            self.ledger.append_correction(1, "reason",
                                          corrected_verdict="MAYBE")
        with self.assertRaises(LedgerError):
            self.ledger.append_correction(1, "reason", verdict="PASS")
        self.assertEqual(len(self.ledger), 1)  # nothing was appended



SIGNING_KEY = b"test-boss-signing-key-0123456789abcdef"
WRONG_KEY = b"wrong-boss-signing-key-0123456789abcde"


class TestSigning(LedgerTestCase):
    """Optional HMAC boss authentication (red-team hole 6).

    Unsigned, anyone who can append can forge a boss PASS with a
    correct hash chain and inflate count_passed. With a signing key,
    unsigned/forged boss verdicts must not count and verify must
    report them; without a key, behaviour is unchanged.
    """

    def signed(self, key=SIGNING_KEY):
        return Ledger(self.path, clock=lambda: FIXED_NOW, signing_key=key)

    def attacker(self):
        # No key: can still append with a perfectly valid hash chain.
        return Ledger(self.path, clock=lambda: FIXED_NOW)

    def test_signed_append_adds_hmac_sig_over_hash(self):
        ledger = self.signed()
        stored = ledger.append(boss_pass("A", title="पहला काम"))
        expected = hmac.new(
            SIGNING_KEY, stored["hash"].encode("ascii"), hashlib.sha256
        ).hexdigest()
        self.assertEqual(stored["sig"], expected)
        self.assertEqual(ledger.read_all()[0]["sig"], expected)
        # sig is excluded from the hash: signed/unsigned hash identically.
        self.assertEqual(compute_hash(stored), stored["hash"])
        unsigned_copy = {k: v for k, v in stored.items() if k != "sig"}
        self.assertEqual(compute_hash(unsigned_copy), stored["hash"])
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 1)

    def test_every_append_signed_including_worker_and_notes(self):
        ledger = self.signed()
        worker = ledger.append(
            {"task_id": "A", "verdict": "PASS", "actor": "worker"}
        )
        note = ledger.append({"kind": "note", "text": "बैठक शुरू"})
        self.assertIn("sig", worker)
        self.assertIn("sig", note)
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 0)  # worker PASS still no

    def test_unsigned_mode_unchanged_no_sig_field(self):
        stored = self.ledger.append(boss_pass("A"))
        self.assertNotIn("sig", stored)
        self.assertTrue(self.ledger.verify().ok)
        self.assertEqual(self.ledger.count_passed(), 1)

    def test_key_never_written_to_ledger_repr_or_errors(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        raw = self.path.read_bytes()
        self.assertNotIn(SIGNING_KEY, raw)
        self.assertNotIn(SIGNING_KEY.decode(), repr(ledger))
        result = self.signed(key=WRONG_KEY).verify()
        self.assertFalse(result.ok)
        self.assertNotIn(WRONG_KEY.decode(), " ".join(result.errors))
        self.assertNotIn(SIGNING_KEY.decode(), " ".join(result.errors))

    def test_forged_unsigned_boss_pass_does_not_count_verify_reports(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))            # real, signed
        self.attacker().append(boss_pass("B"))   # forged, valid chain
        result = ledger.verify()
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_seq, 2)
        self.assertIn("missing boss signature", result.errors[0])
        self.assertEqual(ledger.count_passed(), 1)  # only A; B excluded
        # Honest limit: without the key the forgery is invisible.
        self.assertTrue(self.attacker().verify().ok)
        self.assertEqual(self.attacker().count_passed(), 2)

    def test_forged_reject_and_correction_cannot_uncount_real_pass(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        self.attacker().append(
            {"task_id": "A", "verdict": "REJECT", "actor": "boss"}
        )
        self.attacker().append_correction(
            1, "forged revoke", corrected_verdict="REJECT"
        )
        self.assertFalse(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 1)

    def test_stripped_or_altered_sig_detected_and_excluded(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        lines = self.raw_lines()
        entry = json.loads(lines[0])
        del entry["sig"]  # chain still verifies: sig is outside the hash
        self.write_lines([canonical_json(entry)])
        result = ledger.verify()
        self.assertFalse(result.ok)
        self.assertIn("missing boss signature", result.errors[0])
        self.assertEqual(ledger.count_passed(), 0)

        self.path.unlink()
        ledger.append(boss_pass("A"))
        entry = json.loads(self.raw_lines()[0])
        entry["sig"] = "0" * 64
        self.write_lines([canonical_json(entry)])
        result = ledger.verify()
        self.assertFalse(result.ok)
        self.assertIn("invalid boss signature", result.errors[0])
        self.assertEqual(ledger.count_passed(), 0)

    def test_wrong_key_fails_verify_and_counts_nothing(self):
        self.signed().append(boss_pass("A"))
        wrong = self.signed(key=WRONG_KEY)
        result = wrong.verify()
        self.assertFalse(result.ok)
        self.assertEqual(result.first_bad_seq, 1)
        self.assertEqual(wrong.count_passed(), 0)

    def test_signed_correction_uncounts_and_recounts(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        correction = ledger.append_correction(
            1, "defect found", corrected_verdict="REJECT"
        )
        self.assertIn("sig", correction)
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 0)
        ledger.append_correction(
            1, "fixed and re-checked", corrected_verdict="PASS"
        )
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 1)

    def test_unsigned_non_boss_and_boss_note_need_no_sig(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        # Attacker/worker entries and boss notes carry no verdict
        # authority, so they do not break signed verification.
        self.attacker().append(
            {"task_id": "B", "verdict": "PASS", "actor": "worker"}
        )
        self.attacker().append({"kind": "note", "actor": "boss",
                                "text": "बैठक शुरू"})
        self.assertTrue(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 1)

    def test_boss_can_still_append_after_forged_entry(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        self.attacker().append(boss_pass("FORGED"))
        stored = ledger.append(boss_pass("C"))  # no attacker DoS
        self.assertEqual(stored["seq"], 3)
        self.assertIn("sig", stored)
        result = ledger.verify()
        self.assertFalse(result.ok)  # forgery still reported
        self.assertEqual(result.first_bad_seq, 2)
        self.assertEqual(ledger.count_passed(), 2)  # A + C, not FORGED

    def test_enabling_key_on_old_unsigned_ledger(self):
        # Honest limit: old unsigned boss verdicts cannot be
        # authenticated after the fact.
        self.ledger.append(boss_pass("A"))
        ledger = self.signed()
        self.assertFalse(ledger.verify().ok)
        self.assertEqual(ledger.count_passed(), 0)

    def test_chain_tampering_still_raises_count_when_signed(self):
        ledger = self.signed()
        ledger.append(boss_pass("A", title="पहला"))
        lines = self.raw_lines()
        entry = json.loads(lines[0])
        entry["title"] = "edited"
        self.write_lines([canonical_json(entry)])
        self.assertFalse(ledger.verify().ok)
        with self.assertRaises(LedgerError):
            ledger.count_passed()

    def test_caller_supplied_sig_rejected_signed_or_not(self):
        for ledger in (self.ledger, self.signed()):
            with self.assertRaises(LedgerError):
                ledger.append({**boss_pass("A"), "sig": "f" * 64})
        self.assertEqual(self.ledger.read_all(), [])

    def test_invalid_signing_keys_rejected_bytearray_accepted(self):
        for bad in (b"", "a-string-key", 123, True):
            with self.subTest(key=repr(bad)):
                with self.assertRaises(LedgerError):
                    Ledger(self.path, signing_key=bad)
        ledger = Ledger(
            self.path, clock=lambda: FIXED_NOW,
            signing_key=bytearray(SIGNING_KEY),
        )
        ledger.append(boss_pass("A"))
        # Same key as bytes verifies the bytearray-signed entry.
        self.assertTrue(self.signed().verify().ok)
        self.assertEqual(self.signed().count_passed(), 1)

    def test_count_passed_entries_pure_function_with_key(self):
        ledger = self.signed()
        ledger.append(boss_pass("A"))
        self.attacker().append(boss_pass("B"))
        entries = ledger.read_all()
        self.assertEqual(count_passed_entries(entries), 2)  # no key
        self.assertEqual(
            count_passed_entries(entries, signing_key=SIGNING_KEY), 1
        )
        self.assertEqual(
            count_passed_entries(entries, signing_key=WRONG_KEY), 0
        )
        with self.assertRaises(LedgerError):
            count_passed_entries(entries, signing_key="not-bytes")


if __name__ == "__main__":
    unittest.main(verbosity=2)
