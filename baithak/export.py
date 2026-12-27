# SPDX-License-Identifier: MIT
"""RESULT + board export for BaithakOS (Wave 3, Task 22/600).

Turns ledger entries (a list of dicts, or a JSONL file) into the four
public board artifacts of "600 Agents, Ek Baithak":

- ``RESULT.md``  -- headline board: passed/600, rejections, cost ₹,
  income ₹, and the head-hash checkpoint.
- ``board.json`` -- the same numbers, machine-readable, plus entry rows.
- ``board.csv``  -- one row per ledger entry.
- ``board.svg``  -- the 600-seat baithak hall: lit seats == passed
  tasks, exactly; rejections drawn separately below the hall, never
  as lit seats.

Board rules (wave1/04-documentary.md section 4, non-negotiable):

- Every number is computed from the entries. Nothing is hand-typed.
- Only boss-checked passes count ("No check, no count"): a PASS counts
  only when the entry names the boss as actor/decider/checker (with no
  contradictory non-boss actor) or sets ``boss_checked`` true. A worker
  marking its own task PASS is reported separately as an unverified
  pass claim and never added to the headline. Counting itself reuses
  :func:`baithak.ledger.count_passed_entries` when importable, so the
  board can never disagree with the ledger's own counting rule
  (unique task_ids, latest boss verdict decides, corrections honoured).
- Rejections never reset: the rejection count is the number of
  boss REJECT verdicts ever recorded. A retry that later passes is a
  new task; the old rejection stays on the board forever.
- Money follows the same "no check, no count" rule (Wave 5 hole 4):
  headline cost/income count ONLY boss-verified money events -- a
  boss entry whose event type is verdict/merge (or a legacy entry
  with no event type) AND whose verdict is PASS, or a boss merge
  event. The boss loop ledgers the worker's claimed cost on both the
  ``worker_submitted`` entry (``cost_trusted=False``) and the verdict
  entry, so summing every entry double-counts one claim and turns a
  REJECTED claim into board cost. Verified money is deduplicated
  per (task, attempt, kind), latest boss-verified entry wins; every
  other money claim (worker entries, ``worker_submitted``, REJECT /
  REWORK / BLOCKED verdicts, non-verdict events, ``*_trusted=False``)
  is shown separately as ``claimed_not_counted``, itself deduplicated
  per (task, attempt, kind) and reduced by any amount the boss did
  verify for that attempt, so one claim is never presented twice.
- Zeros are shown as zeros: ₹0 cost, ₹0 income, 0 rejections -- the
  rows are never omitted just because they are empty.
- Invalid money raises. Garbage must never silently become ₹0.
- Hindi labels are preserved as-is (UTF-8, ``ensure_ascii=False``, no
  normalization -- normalization can corrupt nukta forms such as क़).
- Before anything is written, the rendered RESULT.md is checked
  against the computed numbers with ``baithak.gates`` (claim-vs-ledger)
  when that module is importable. A mismatch raises and nothing is
  written: the board must not publish a number the ledger denies.

Signing (Wave 7 Task 54): pass ``signing_key`` (bytes) to
``compute_board`` / ``write_exports`` and boss verdict entries without
a valid HMAC ``sig`` over their ``hash`` (see baithak.ledger) are
excluded from the passed count -- a forged boss PASS append cannot
inflate the board -- and likewise from rejection/rework/blocked
counts and boss-verified money; they are reported as unverified /
claimed_not_counted and counted in ``unsigned_boss_verdicts``.
Without a key, behaviour is unchanged and every artifact carries an
honest "signing not checked" note: an unsigned/forged boss PASS
would count, so do not present such a board as authenticated.

Head-hash checkpoint: if the last entry carries a ``hash`` (a real
hash-chained ledger JSONL), that hash is the checkpoint. Otherwise a
SHA-256 over the canonical JSON of the entries is computed and
labelled honestly as computed-from-entries, never passed off as a
ledger chain head.

Stdlib only, offline. Nothing here publishes, pushes, or networks.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import hmac
import io
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence, Union
from xml.sax.saxutils import escape as _xml_escape

try:  # Counting must agree with the ledger module when it is present.
    from .ledger import count_passed_entries as _ledger_count_passed
except Exception:  # pragma: no cover - standalone use without package
    try:
        from baithak.ledger import count_passed_entries as _ledger_count_passed  # type: ignore
    except Exception:
        _ledger_count_passed = None  # type: ignore[assignment]

try:  # Claim-vs-ledger self-check when gates are importable.
    from . import gates as _gates
except Exception:  # pragma: no cover - standalone use without package
    try:
        from baithak import gates as _gates  # type: ignore
    except Exception:
        _gates = None  # type: ignore[assignment]

__all__ = [
    "Board",
    "ExportError",
    "DEFAULT_TOTAL",
    "DEFAULT_TITLE",
    "load_entries",
    "compute_board",
    "format_rupees",
    "render_result_md",
    "render_board_json",
    "render_board_csv",
    "render_board_svg",
    "write_exports",
    "main",
]

DEFAULT_TOTAL = 600
DEFAULT_TITLE = "600 Agents, Ek Baithak — BaithakOS"


class ExportError(ValueError):
    """Raised when entries cannot produce an honest board."""


# --------------------------------------------------------------------------
# Field aliases (same contract as baithak.dashboard, plus ledger verdicts)
# --------------------------------------------------------------------------

_ID_KEYS = ("task_id", "id", "task_no", "number")
_TITLE_KEYS = ("title", "task", "name", "goal")
_WORKER_KEYS = ("worker", "agent", "role", "assignee")
_STATUS_KEYS = ("verdict", "status", "result", "outcome")
_REASON_KEYS = ("reason", "verdict_reason", "gate_reason", "detail",
                "note", "notes")
_COST_KEYS = ("cost_inr", "cost", "cost_rupees")
_INCOME_KEYS = ("income_inr", "income", "income_rupees",
                "earnings", "earnings_rupees")
_BOSS_ACTOR_KEYS = ("actor", "decided_by", "checked_by", "verdict_by")

_PASS = {"PASS", "PASS-WITH-NOTES", "PASSED", "OK", "SUCCESS",
         "SUCCEEDED", "MERGED", "DONE", "पास", "सफल"}
_REJECT = {"REJECT", "REJECTED", "FAIL", "FAILED", "FAILURE",
           "GARBAR", "अस्वीकृत", "रिजेक्ट", "असफल"}
_REWORK = {"REWORK", "REWORK-NEEDED", "CHANGES-REQUESTED"}
_BLOCKED = {"BLOCKED", "BLOCK"}
_RUNNING = {"RUNNING", "STARTED", "ASSIGNED", "PENDING", "IN-PROGRESS",
            "CHAL-RAHA-HAI", "चल रहा है"}

# Trilingual labels: Hindi (Devanagari) / Hinglish / English.
_LABELS = {
    "board": "लेजर बोर्ड · Ledger board",
    "passed": "पास हुए काम · Pass hue kaam · Tasks passed",
    "rejected": "अस्वीकृत (गड़बड़) · Reject hue (garbar) · Rejected",
    "rework": "फिर से काम · Rework",
    "blocked": "रुका हुआ · Blocked",
    "running": "चल रहे हैं · Chal rahe hain · Running",
    "unverified": "बिना जाँच के पास दावे · Bina jaanch pass daave · "
                  "Unverified pass claims (not counted)",
    "cost": "कुल लागत · Kul cost · Total cost",
    "income": "कुल आय · Kul income · Total income",
    # No cost/income/kharcha/kamai word before the ₹ in these rows:
    # the gates claim extractor would read a claimed amount as a
    # headline claim. The parenthetical key names the kind instead.
    "claimed_not_counted": "दावा, गिना नहीं गया · Daava, gina nahi "
                           "gaya · Claimed, not counted",
    "entries": "लेजर एंट्री · Ledger entries",
    "head_hash": "हेड हैश चेकपॉइंट · Head hash checkpoint",
    "hall": "बैठक हॉल · Baithak hall",
    "lit_seats": "जली हुई सीटें · Jali hui seatein · Lit seats",
    "computed": "सभी नंबर लेजर डेटा से गिने गए हैं, हाथ से नहीं लिखे गए। · "
                "Saare number ledger data se gine gaye hain, haath se "
                "nahi likhe gaye. · Every number is computed from the "
                "ledger data, never hand-typed.",
    "signing_checked": "हस्ताक्षर जाँच: बॉस हस्ताक्षर जाँचे गए · "
                       "Hastakshar jaanch: boss signature check hue · "
                       "Signing checked: boss verdict signatures "
                       "verified; unsigned/forged boss verdicts excluded",
    "signing_not_checked": "हस्ताक्षर जाँच नहीं हुई · Hastakshar "
                           "jaanch nahi hui · Signing not checked: "
                           "unsigned/forged boss verdicts would count; "
                           "pass signing_key to authenticate the board",
    "unsigned_boss": "बिना हस्ताक्षर बॉस फैसले · Bina hastakshar "
                     "boss faisle · Unsigned/forged boss verdicts "
                     "(excluded)",
    "motto": "सबूत नहीं, तो मर्ज नहीं। जाँच नहीं, तो गिनती नहीं। · "
             "Saboot nahi, to merge nahi. Jaanch nahi, to ginti nahi. · "
             "No proof, no merge. No check, no count.",
}


def _first(entry: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        value = entry.get(key)
        if value is not None and value != "":
            return value
    return None


def _normalize_status(raw: Any) -> Optional[str]:
    """Canonical verdict word ('PASS', 'REJECT', ...) or None."""
    if raw is None:
        return None
    text = str(raw).strip()
    # Tolerate decorations: "✅ passed (boss-checked 2026-12-27)".
    text = text.split("(")[0].strip().strip("✅❌⏳").strip()
    return text.upper().replace("_", "-").replace(" ", "-") or None


def _status_bucket(entry: Mapping[str, Any]) -> str:
    """pass / reject / rework / blocked / running / correction / other."""
    verdict = _normalize_status(_first(entry, _STATUS_KEYS))
    if verdict == "CORRECTION":
        return "correction"
    if verdict in _PASS:
        return "pass"
    if verdict in _REJECT:
        return "reject"
    if verdict in _REWORK:
        return "rework"
    if verdict in _BLOCKED:
        return "blocked"
    if verdict in _RUNNING:
        return "running"
    return "other"


def _is_boss_entry(entry: Mapping[str, Any]) -> bool:
    """Same rule as baithak.ledger: explicit boss, no contradiction."""
    actors = [entry[k] for k in _BOSS_ACTOR_KEYS if k in entry]
    if actors:
        return all(isinstance(a, str) and a.strip().lower() == "boss"
                   for a in actors)
    return entry.get("boss_checked") is True


def _validate_signing_key(signing_key: Any) -> Optional[bytes]:
    """Key as bytes or None; never echo the key in errors."""
    if signing_key is None:
        return None
    if isinstance(signing_key, (bytearray, memoryview)):
        signing_key = bytes(signing_key)
    if not isinstance(signing_key, bytes):
        raise ExportError(
            "signing_key must be bytes or None, "
            f"got {type(signing_key).__name__}")
    if not signing_key:
        raise ExportError("signing_key must not be empty")
    return signing_key


def _has_valid_sig(entry: Mapping[str, Any], signing_key: bytes) -> bool:
    sig, digest = entry.get("sig"), entry.get("hash")
    if not isinstance(sig, str) or not isinstance(digest, str):
        return False
    try:
        expected = hmac.new(signing_key, digest.encode("ascii"),
                            hashlib.sha256).hexdigest()
    except (UnicodeEncodeError, ValueError):
        return False
    return hmac.compare_digest(sig, expected)


def _needs_signature(entry: Mapping[str, Any], boss: bool,
                     bucket: str) -> bool:
    """Boss entries that can move board counts/money need a sig."""
    if not boss:
        return False
    if bucket in ("pass", "reject", "rework", "blocked"):
        return True
    if bucket == "correction":
        return entry.get("corrected_verdict") is not None
    return any(event in _MERGE_EVENTS for event in _event_types(entry))


def _signature_trusted(entry: Mapping[str, Any], boss: bool, bucket: str,
                       signing_key: Optional[bytes]) -> bool:
    if signing_key is None or not _needs_signature(entry, boss, bucket):
        return True
    return _has_valid_sig(entry, signing_key)


def _task_key(entry: Mapping[str, Any], index: int) -> str:
    raw = _first(entry, _ID_KEYS)
    if isinstance(raw, bool) or raw is None:
        return f"entry-{index + 1}"
    key = str(raw).strip()
    return key or f"entry-{index + 1}"


# --------------------------------------------------------------------------
# Money: invalid raises, never silently ₹0
# --------------------------------------------------------------------------

def _money(entry: Mapping[str, Any], keys: Sequence[str],
           kind: str, index: int) -> tuple[float, bool]:
    """(amount, present). An explicit ₹0 is present: it is a boss
    statement that the attempt cost nothing, and must be able to
    supersede an earlier claim for the same task+attempt."""
    raw: Any = None
    present = False
    for key in keys:
        if key in entry and entry[key] is not None:
            raw, present = entry[key], True
            break
    if not present:
        event_kind = str(entry.get("type") or entry.get("kind") or "")
        if event_kind.strip().lower() == kind and entry.get("amount") is not None:
            raw, present = entry["amount"], True
    if not present:
        return 0.0, False
    if isinstance(raw, bool):
        raise ExportError(f"entry {index}: {kind} must be a number, got bool")
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        cleaned = raw.strip().replace("₹", "").replace(",", "").strip()
        cleaned = re.sub(r"^(rs\.?|inr)\s*", "", cleaned, flags=re.I)
        try:
            value = float(cleaned)
        except ValueError:
            raise ExportError(
                f"entry {index}: cannot parse {kind} value {raw!r}") from None
    else:
        raise ExportError(f"entry {index}: {kind} must be a number, "
                          f"got {type(raw).__name__}")
    if not math.isfinite(value):
        raise ExportError(f"entry {index}: {kind} is not finite: {raw!r}")
    if value < 0:
        raise ExportError(f"entry {index}: {kind} must not be negative: {raw!r}")
    return value, True


# --------------------------------------------------------------------------
# Boss-verified money events (Wave 5 hole 4)
# --------------------------------------------------------------------------

_MERGE_EVENTS = {"merge", "merged", "task-merged"}
_MONEY_EVENTS = _MERGE_EVENTS | {"verdict"}


def _event_types(entry: Mapping[str, Any]) -> list[str]:
    """Normalized event/type/kind words, minus money-kind markers.

    ``type: "income"`` with ``amount`` is a money marker (see _money),
    not an event type, so it neither verifies nor disqualifies.
    """
    events = []
    for key in ("event", "type", "kind"):
        raw = entry.get(key)
        if isinstance(raw, str) and raw.strip():
            word = raw.strip().lower().replace("_", "-").replace(" ", "-")
            if word not in ("cost", "income"):
                events.append(word)
    return events


def _is_verified_money_event(entry: Mapping[str, Any], boss: bool,
                             bucket: str) -> bool:
    """True only for a boss PASS verdict / boss merge money event.

    Fail closed on every other shape: the boss loop stamps
    ``actor: boss`` + ``boss_checked: true`` on ALL its events
    (including ``worker_submitted``, which merely records the
    worker's untrusted claim), so the actor alone verifies nothing;
    the event type and the verdict must both say the boss checked
    and accepted. A REJECT/REWORK/BLOCKED verdict records a claim
    the boss refused -- claimed_not_counted, never headline money.
    Legacy entries with no event type verify only via boss + PASS,
    the same shape that counts a passed task.
    """
    if not boss or bucket in ("reject", "rework", "blocked",
                               "correction"):
        return False
    events = _event_types(entry)
    if events:
        if not all(event in _MONEY_EVENTS for event in events):
            return False
        return bucket == "pass" or any(
            event in _MERGE_EVENTS for event in events)
    return bucket == "pass"


def _attempt_key(entry: Mapping[str, Any]) -> Any:
    """Attempt identity for money dedup; missing attempt is its own
    bucket (legacy entries), 1 and "1" are the same attempt."""
    raw = entry.get("attempt", entry.get("attempt_no"))
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    text = str(raw).strip()
    return int(text) if text.isdigit() else text


def format_rupees(amount: float) -> str:
    """₹ with Indian digit grouping: ₹0, ₹1,250, ₹1,25,000.50."""
    sign = "-" if amount < 0 else ""
    value = abs(float(amount))
    whole = int(value)
    paise = round((value - whole) * 100)
    if paise == 100:
        whole += 1
        paise = 0
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        digits = ",".join(parts + [tail])
    if paise:
        return f"{sign}₹{digits}.{paise:02d}"
    return f"{sign}₹{digits}"


def _money_number(value: float) -> Union[int, float]:
    """JSON number: int when integral (₹0 stays 0, not 0.0)."""
    return int(value) if float(value).is_integer() else value


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def load_entries(source: Union[Iterable[Mapping[str, Any]], str, Path]
                 ) -> list[dict[str, Any]]:
    """Accept a list/tuple of dicts or a JSONL path; return list of dicts.

    JSONL: one JSON object per non-blank line, UTF-8. Duplicate keys in
    a line raise -- a board must not guess which value was meant.
    """
    if isinstance(source, (str, Path)):
        entries: list[dict[str, Any]] = []
        text = Path(source).read_text(encoding="utf-8")

        def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            obj: dict[str, Any] = {}
            for key, value in pairs:
                if key in obj:
                    raise ExportError(f"duplicate key {key!r} in ledger line")
                obj[key] = value
            return obj

        for lineno, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line, object_pairs_hook=_no_dupes)
            except ExportError:
                raise
            except json.JSONDecodeError as exc:
                raise ExportError(
                    f"{source}:{lineno}: invalid JSON line: {exc}") from None
            if not isinstance(obj, dict):
                raise ExportError(
                    f"{source}:{lineno}: ledger line is not a JSON object")
            entries.append(obj)
        return entries
    entries = []
    for index, entry in enumerate(source):
        if not isinstance(entry, Mapping):
            raise ExportError(
                f"entry {index}: expected dict, got {type(entry).__name__}")
        entries.append(dict(entry))
    return entries


# --------------------------------------------------------------------------
# Board computation
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Board:
    """Every board number, computed from the entries. Nothing typed."""

    title: str
    total_goal: int
    entries_count: int
    passed: int                 # boss-checked, unique tasks, latest verdict
    rejected: int               # boss REJECT verdicts ever (never resets)
    rework: int                 # boss REWORK verdicts ever
    blocked: int                # boss BLOCKED verdicts ever
    running: int                # unique tasks whose latest entry is running
    unverified_pass_claims: int  # PASS without boss check: shown, not counted
    cost_rupees: float          # boss-verified only, deduped task+attempt
    income_rupees: float        # boss-verified only, deduped task+attempt
    head_hash: str
    head_hash_source: str       # "ledger_head" | "computed_from_entries"
    # Money claimed but never boss-verified (worker claims, rejected
    # claims, ...): shown separately, never in the headline. Zeros
    # are shown as zeros, exactly like cost/income.
    claimed_not_counted_cost_rupees: float = 0.0
    claimed_not_counted_income_rupees: float = 0.0
    # Signing state: False means signatures were not checked and an
    # unsigned/forged boss PASS would have counted (honest note in
    # every artifact). unsigned_boss_verdicts counts boss verdict
    # entries excluded for missing/invalid sig (0 when unchecked).
    signature_checked: bool = False
    unsigned_boss_verdicts: int = 0
    rows: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @property
    def progress_percent(self) -> float:
        return 100.0 * self.passed / self.total_goal

    def ledger_numbers(self) -> dict[str, Union[int, float]]:
        """Numbers in the shape baithak.gates claim checks expect."""
        return {
            "tasks_done": self.passed,
            "tasks_total": self.total_goal,
            "tasks_rejected": self.rejected,
            "cost_inr": _money_number(self.cost_rupees),
            "income_inr": _money_number(self.income_rupees),
        }


def _validate_total(total: int) -> int:
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        raise ExportError(f"total must be a positive int, got {total!r}")
    return total


def _count_passed(entries: list[dict[str, Any]],
                  signing_key: Optional[bytes] = None) -> int:
    """Boss-checked unique passed tasks, ledger-rule identical."""
    if _ledger_count_passed is not None:
        # Normalize verdict spelling so status-alias entries count the
        # same way verdict entries do; actor fields pass through, so
        # the boss rule inside the ledger counter still decides.
        normalized = []
        for entry in entries:
            copy = dict(entry)
            verdict = _normalize_status(_first(entry, _STATUS_KEYS))
            bucket = _status_bucket(entry)
            if bucket == "correction":
                copy["verdict"] = "CORRECTION"
                corrected = _normalize_status(entry.get("corrected_verdict"))
                if corrected in _PASS:
                    copy["corrected_verdict"] = "PASS"
                elif corrected in _REJECT:
                    copy["corrected_verdict"] = "REJECT"
                elif corrected in _REWORK:
                    copy["corrected_verdict"] = "REWORK"
                elif corrected in _BLOCKED:
                    copy["corrected_verdict"] = "BLOCKED"
                else:
                    copy.pop("corrected_verdict", None)
            elif bucket == "pass":
                copy["verdict"] = "PASS"
            elif bucket == "reject":
                copy["verdict"] = "REJECT"
            elif bucket == "rework":
                copy["verdict"] = "REWORK"
            elif bucket == "blocked":
                copy["verdict"] = "BLOCKED"
            elif verdict is not None:
                copy["verdict"] = verdict
            # The ledger counter keys tasks by task_id only.
            if "task_id" not in copy:
                raw_id = _first(entry, _ID_KEYS)
                if raw_id is not None:
                    copy["task_id"] = raw_id
            normalized.append(copy)
        return _ledger_count_passed(normalized, signing_key=signing_key)
    # Fallback (ledger module absent): same rule, reimplemented.
    passed: set[str] = set()
    for index, entry in enumerate(entries):
        if not _is_boss_entry(entry):
            continue
        bucket = _status_bucket(entry)
        if not _signature_trusted(entry, True, bucket, signing_key):
            continue  # forged/unsigned boss verdict: never counts
        key = _task_key(entry, index)
        if bucket == "pass":
            passed.add(key)
        elif bucket in ("reject", "rework", "blocked"):
            passed.discard(key)
        elif bucket == "correction":
            corrected = _normalize_status(entry.get("corrected_verdict"))
            if corrected in _PASS:
                passed.add(key)
            elif corrected is not None:
                passed.discard(key)
    return len(passed)


def _head_hash(entries: list[dict[str, Any]]) -> tuple[str, str]:
    if entries:
        digest = entries[-1].get("hash")
        if digest is not None:
            if (not isinstance(digest, str) or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)):
                raise ExportError(
                    "last entry hash is not a SHA-256 hex digest: "
                    f"{digest!r}; refusing to print a fake checkpoint")
            return digest, "ledger_head"
    canonical = json.dumps(entries, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest(), \
        "computed_from_entries"


def compute_board(entries: Union[Iterable[Mapping[str, Any]], str, Path],
                  total: int = DEFAULT_TOTAL,
                  title: str = DEFAULT_TITLE,
                  signing_key: Optional[Union[bytes, bytearray,
                                              memoryview]] = None) -> Board:
    """Compute the whole board from entries/JSONL. Raises on bad data."""
    total = _validate_total(total)
    sign_key = _validate_signing_key(signing_key)
    records = load_entries(entries)

    rejected = rework = blocked = unverified = unsigned_boss = 0
    latest_bucket: dict[str, str] = {}
    # Money, pass 1: classify every present amount. Invalid money
    # raises here even on unverified entries -- garbage must never
    # silently become ₹0, counted or claimed.
    money: list[dict[str, Any]] = []
    for index, entry in enumerate(records):
        bucket = _status_bucket(entry)
        boss = _is_boss_entry(entry)
        trusted = _signature_trusted(entry, boss, bucket, sign_key)
        if sign_key is not None and boss and not trusted:
            unsigned_boss += 1
        if boss and trusted and bucket == "reject":
            rejected += 1
        elif boss and trusted and bucket == "rework":
            rework += 1
        elif boss and trusted and bucket == "blocked":
            blocked += 1
        elif bucket == "pass" and not (boss and trusted):
            # Worker/no-actor PASS, and (when signing) forged or
            # unsigned boss PASS: shown, never counted.
            unverified += 1
        key = _task_key(entry, index)
        if bucket != "correction":
            latest_bucket[key] = bucket
        verified = trusted and _is_verified_money_event(entry, boss, bucket)
        amounts: dict[str, tuple[float, bool, bool]] = {}
        for kind, keys in (("cost", _COST_KEYS), ("income", _INCOME_KEYS)):
            amount, present = _money(entry, keys, kind, index)
            counted = (verified and present
                       and entry.get(f"{kind}_trusted") is not False)
            amounts[kind] = (amount, present, counted)
        money.append({
            "entry": entry, "bucket": bucket, "boss": boss,
            "trusted": trusted, "key": key,
            "attempt": _attempt_key(entry), "amounts": amounts,
        })

    # Money, pass 2: deduplicate per (task, attempt, kind). The
    # latest boss-verified entry for a key is the one counted entry
    # (a verdict + merge pair recording the same money counts once);
    # the latest unverified claim for a key contributes only its
    # excess over what the boss verified, as claimed_not_counted (a
    # worker_submitted + REJECT-verdict pair recording one ₹5,000
    # claim shows ₹5,000 claimed, ₹0 counted -- never ₹10,000).
    counted_winner: dict[tuple[Any, Any, str], tuple[int, float]] = {}
    claimed_winner: dict[tuple[Any, Any, str], tuple[int, float]] = {}
    for index, item in enumerate(money):
        for kind, (amount, present, counted) in item["amounts"].items():
            if not present:
                continue
            dedup_key = (item["key"], item["attempt"], kind)
            target = counted_winner if counted else claimed_winner
            target[dedup_key] = (index, amount)  # latest wins
    totals = {"cost": 0.0, "income": 0.0}
    claimed_totals = {"cost": 0.0, "income": 0.0}
    counted_contrib = [{"cost": 0.0, "income": 0.0} for _ in money]
    claimed_contrib = [{"cost": 0.0, "income": 0.0} for _ in money]
    for dedup_key, (index, amount) in counted_winner.items():
        totals[dedup_key[2]] += amount
        counted_contrib[index][dedup_key[2]] = amount
    for dedup_key, (index, amount) in claimed_winner.items():
        verified_amount = counted_winner.get(dedup_key, (None, 0.0))[1]
        excess = max(0.0, amount - verified_amount)
        claimed_totals[dedup_key[2]] += excess
        claimed_contrib[index][dedup_key[2]] = excess
    cost, income = totals["cost"], totals["income"]

    rows: list[dict[str, Any]] = []
    for index, item in enumerate(money):
        entry = item["entry"]
        rows.append({
            "seq": entry.get("seq", index + 1),
            "task_id": item["key"],
            "wave": entry.get("wave"),
            "attempt": item["attempt"],
            "event": entry.get("event") or entry.get("type")
                     or entry.get("kind"),
            "title": _first(entry, _TITLE_KEYS),
            "worker": _first(entry, _WORKER_KEYS),
            "status": item["bucket"],
            "boss_checked": item["boss"],
            # None when signing was not checked; True/False for boss
            # verdict entries when a key was supplied.
            "boss_signature_valid": (
                None if sign_key is None or not item["boss"]
                else item["trusted"]),
            # Raw amount recorded on this entry (may be an untrusted
            # claim); counted_* is its contribution to the headline
            # and claimed_not_counted_* to the claimed row. Counted
            # contributions sum to the headline exactly; claimed
            # contributions sum to claimed_not_counted exactly.
            "cost_inr": _money_number(item["amounts"]["cost"][0]),
            "income_inr": _money_number(item["amounts"]["income"][0]),
            "counted_cost_inr": _money_number(counted_contrib[index]["cost"]),
            "counted_income_inr": _money_number(
                counted_contrib[index]["income"]),
            "claimed_not_counted_cost_inr": _money_number(
                claimed_contrib[index]["cost"]),
            "claimed_not_counted_income_inr": _money_number(
                claimed_contrib[index]["income"]),
            "reason": _first(entry, _REASON_KEYS),
            "hash": entry.get("hash"),
        })

    passed = _count_passed(records, signing_key=sign_key)
    if passed > total:
        raise ExportError(
            f"passed {passed} exceeds total goal {total}; "
            "the hall cannot light more seats than it has -- "
            "fix the ledger or the goal, never fudge the board")
    running = sum(1 for b in latest_bucket.values() if b == "running")
    head_hash, head_source = _head_hash(records)
    return Board(
        title=title, total_goal=total, entries_count=len(records),
        passed=passed, rejected=rejected, rework=rework, blocked=blocked,
        running=running, unverified_pass_claims=unverified,
        cost_rupees=cost, income_rupees=income,
        head_hash=head_hash, head_hash_source=head_source,
        claimed_not_counted_cost_rupees=claimed_totals["cost"],
        claimed_not_counted_income_rupees=claimed_totals["income"],
        signature_checked=sign_key is not None,
        unsigned_boss_verdicts=unsigned_boss,
        rows=tuple(rows),
    )


# --------------------------------------------------------------------------
# Escaping helpers
# --------------------------------------------------------------------------

def _md_cell(value: Any) -> str:
    """Markdown table cell: pipes/newlines escaped, Hindi untouched."""
    if value is None:
        return ""
    return (str(value).replace("\\", "\\\\").replace("|", "\\|")
            .replace("\r\n", " ").replace("\n", " ").replace("\r", " "))


def _csv_cell(value: Any) -> Any:
    """CSV cell with spreadsheet formula-injection guard."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text = str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def _svg_text(value: Any) -> str:
    return _xml_escape("" if value is None else str(value),
                       {'"': "&quot;"})


# --------------------------------------------------------------------------
# Renderers
# --------------------------------------------------------------------------

def render_result_md(board: Board, self_check: str = "not run") -> str:
    """RESULT.md: the headline board. Zeros shown as zeros."""
    lines = [
        f"# {_md_cell(board.title)} — RESULT",
        "",
        f"## {_LABELS['board']}",
        "",
        f"**{board.passed}/{board.total_goal}** "
        f"({board.progress_percent:.1f}%)",
        "",
        "| | |",
        "|---|---|",
        f"| {_LABELS['passed']} | {board.passed}/{board.total_goal} |",
        f"| {_LABELS['rejected']} | {board.rejected} |",
        f"| {_LABELS['rework']} | {board.rework} |",
        f"| {_LABELS['blocked']} | {board.blocked} |",
        f"| {_LABELS['running']} | {board.running} |",
        f"| {_LABELS['unverified']} | {board.unverified_pass_claims} |",
        f"| {_LABELS['cost']} | Total cost: "
        f"{format_rupees(board.cost_rupees)} |",
        f"| {_LABELS['income']} | Income: "
        f"{format_rupees(board.income_rupees)} |",
        f"| {_LABELS['claimed_not_counted']} "
        f"(claimed_not_counted_cost_inr) | "
        f"{format_rupees(board.claimed_not_counted_cost_rupees)} |",
        f"| {_LABELS['claimed_not_counted']} "
        f"(claimed_not_counted_income_inr) | "
        f"{format_rupees(board.claimed_not_counted_income_rupees)} |",
        f"| {_LABELS['entries']} | {board.entries_count} |",
        f"| {_LABELS['unsigned_boss']} | "
        f"{board.unsigned_boss_verdicts} |",
        f"| {_LABELS['head_hash']} | `{board.head_hash}` "
        f"({board.head_hash_source}) |",
        "",
        f"{_LABELS['computed']}",
        "",
        "पैसे का नियम · Paise ka niyam · Money rule: headline ₹ "
        "numbers count only boss-verified PASS/merge events, "
        "deduplicated per task+attempt; every other claim is "
        "claimed_not_counted, shown separately and never added in.",
        "",
        f"{_LABELS['motto']}",
        "",
        _LABELS["signing_checked" if board.signature_checked
                else "signing_not_checked"],
        "",
        f"Claim self-check (claim-vs-ledger): {self_check}",
        "",
        "## काम की सूची · Kaam ki list · Task list",
        "",
        "| # | Wave | Task | Status | Boss-checked | Counted | "
        "Claimed, not counted |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in board.rows:
        # Counted contributions, so the column sums to the headline;
        # raw per-entry claims live in board.json/board.csv.
        lines.append(
            f"| {_md_cell(row['task_id'])} | {_md_cell(row['wave'])} "
            f"| {_md_cell(row['title'])} | {row['status']} "
            f"| {'yes' if row['boss_checked'] else 'no'} "
            f"| {format_rupees(float(row['counted_cost_inr']))} / "
            f"{format_rupees(float(row['counted_income_inr']))} "
            f"| {format_rupees(float(row['claimed_not_counted_cost_inr']))}"
            f" / "
            f"{format_rupees(float(row['claimed_not_counted_income_inr']))}"
            f" |")
    if not board.rows:
        lines.append("| — | — | अभी कोई काम दर्ज नहीं है · "
                     "No tasks recorded yet | — | — | ₹0 / ₹0 | ₹0 / ₹0 |")
    lines.append("")
    return "\n".join(lines)


def render_board_json(board: Board, self_check: str = "not run") -> str:
    payload = {
        "title": board.title,
        "labels": _LABELS,
        "total_goal": board.total_goal,
        "passed": board.passed,
        "passed_fraction": f"{board.passed}/{board.total_goal}",
        "progress_percent": round(board.progress_percent, 4),
        "rejected": board.rejected,
        "rework": board.rework,
        "blocked": board.blocked,
        "running": board.running,
        "unverified_pass_claims": board.unverified_pass_claims,
        "cost_inr": _money_number(board.cost_rupees),
        "income_inr": _money_number(board.income_rupees),
        "cost_display": format_rupees(board.cost_rupees),
        "income_display": format_rupees(board.income_rupees),
        "claimed_not_counted": {
            "cost_inr": _money_number(
                board.claimed_not_counted_cost_rupees),
            "income_inr": _money_number(
                board.claimed_not_counted_income_rupees),
            "cost_display": format_rupees(
                board.claimed_not_counted_cost_rupees),
            "income_display": format_rupees(
                board.claimed_not_counted_income_rupees),
        },
        "claimed_not_counted_cost_inr": _money_number(
            board.claimed_not_counted_cost_rupees),
        "claimed_not_counted_income_inr": _money_number(
            board.claimed_not_counted_income_rupees),
        "entries": board.entries_count,
        "head_hash": board.head_hash,
        "head_hash_source": board.head_hash_source,
        "claim_self_check": self_check,
        "signature_checked": board.signature_checked,
        "signing_note": _LABELS[
            "signing_checked" if board.signature_checked
            else "signing_not_checked"],
        "unsigned_boss_verdicts": board.unsigned_boss_verdicts,
        "rows": list(board.rows),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


# cost_inr/income_inr are the raw amounts recorded on the entry;
# counted_* sums to the headline, claimed_not_counted_* to the
# claimed row. New columns append at the end, old positions stable.
_CSV_FIELDS = ("seq", "task_id", "wave", "title", "worker", "status",
               "boss_checked", "cost_inr", "income_inr", "reason", "hash",
               "attempt", "event", "counted_cost_inr",
               "counted_income_inr", "claimed_not_counted_cost_inr",
               "claimed_not_counted_income_inr")


def render_board_csv(board: Board) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_FIELDS)
    for row in board.rows:
        writer.writerow([_csv_cell(row[name]) for name in _CSV_FIELDS])
    return buffer.getvalue()


def _seat_grid(total: int) -> tuple[int, int]:
    """(cols, rows) for the hall; 600 -> 30x20 exactly."""
    cols = math.ceil(math.sqrt(total * 1.5))
    while total % cols and cols < total:
        # Prefer an exact rectangle when one is nearby (600 = 30x20).
        if any(total % c == 0 for c in range(cols, min(total, cols + 11))):
            cols += 1
            continue
        break
    rows = math.ceil(total / cols)
    return cols, rows


def render_board_svg(board: Board) -> str:
    """600-seat baithak hall. Lit seats == passed, exactly.

    Rejections are drawn in a separate red strip below the hall --
    visible, counted, and never confused with a lit seat.
    """
    cols, rows = _seat_grid(board.total_goal)
    seat_r, gap = 9, 6
    step = seat_r * 2 + gap
    hall_w = cols * step
    hall_h = rows * step
    margin, header_h = 32, 150
    reject_cols = max(1, hall_w // step)
    reject_rows = math.ceil(board.rejected / reject_cols) if board.rejected else 1
    reject_h = 56 + reject_rows * step
    width = hall_w + margin * 2
    height = header_h + hall_h + reject_h + margin
    lit = board.passed  # compute_board guarantees lit <= total_goal

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{_svg_text(board.title)}: {board.passed} of '
        f'{board.total_goal} passed, {board.rejected} rejected, '
        f'claimed_not_counted '
        f'{_svg_text(format_rupees(board.claimed_not_counted_cost_rupees))}'
        f' / '
        f'{_svg_text(format_rupees(board.claimed_not_counted_income_rupees))}'
        f'">',
        f"<title>{_svg_text(board.title)} — {board.passed}/"
        f"{board.total_goal}</title>",
        f'<rect width="{width}" height="{height}" fill="#10131a"/>',
        f'<text x="{margin}" y="44" fill="#f2f4f8" font-size="26" '
        f'font-family="system-ui, sans-serif" font-weight="700">'
        f"{_svg_text(board.title)}</text>",
        f'<text x="{margin}" y="76" fill="#7be495" font-size="30" '
        f'font-family="system-ui, sans-serif" font-weight="800">'
        f"{board.passed}/{board.total_goal}</text>",
        f'<text x="{margin + 190}" y="76" fill="#aeb8c8" font-size="17" '
        f'font-family="system-ui, sans-serif">'
        f"{_svg_text(_LABELS['passed'])} · {board.progress_percent:.1f}%"
        f"</text>",
        f'<text x="{margin}" y="106" fill="#aeb8c8" font-size="16" '
        f'font-family="system-ui, sans-serif">'
        f"{_svg_text(_LABELS['cost'])}: "
        f"{_svg_text(format_rupees(board.cost_rupees))} · "
        f"{_svg_text(_LABELS['income'])}: "
        f"{_svg_text(format_rupees(board.income_rupees))} · "
        f"{_svg_text(_LABELS['running'])}: {board.running}</text>",
        f'<text x="{margin}" y="130" fill="#6e7a90" font-size="12" '
        f'font-family="monospace">head: {board.head_hash[:16]}… '
        f"({board.head_hash_source}) · "
        f"{'signing checked' if board.signature_checked else 'signing not checked'}"
        f"</text>",
    ]
    # The hall: exactly total_goal seats, first `passed` of them lit.
    for seat in range(board.total_goal):
        col, row = seat % cols, seat // cols
        cx = margin + col * step + seat_r
        cy = header_h + row * step + seat_r
        if seat < lit:
            parts.append(
                f'<circle class="seat lit" cx="{cx}" cy="{cy}" '
                f'r="{seat_r}" fill="#2fbf71">'
                f"<title>Seat {seat + 1} · पास · passed</title></circle>")
        else:
            parts.append(
                f'<circle class="seat unlit" cx="{cx}" cy="{cy}" '
                f'r="{seat_r}" fill="#232b3f" stroke="#2c3650">'
                f"<title>Seat {seat + 1} · खाली · empty</title></circle>")
    # Rejections: separate strip, red X markers, count always shown.
    strip_y = header_h + hall_h + 34
    parts.append(
        f'<text x="{margin}" y="{strip_y}" fill="#ff9d97" font-size="17" '
        f'font-family="system-ui, sans-serif" font-weight="700">'
        f"{_svg_text(_LABELS['rejected'])}: {board.rejected}</text>")
    for i in range(board.rejected):
        col, row = i % reject_cols, i // reject_cols
        cx = margin + col * step + seat_r
        cy = strip_y + 22 + row * step
        parts.append(
            f'<g class="rejected-marker" stroke="#e5534b" stroke-width="3">'
            f'<line x1="{cx - 6}" y1="{cy - 6}" x2="{cx + 6}" y2="{cy + 6}"/>'
            f'<line x1="{cx - 6}" y1="{cy + 6}" x2="{cx + 6}" y2="{cy - 6}"/>'
            f"<title>Rejected {i + 1} · अस्वीकृत</title></g>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


# --------------------------------------------------------------------------
# Claim-vs-ledger self-check + writing
# --------------------------------------------------------------------------

def _self_check(result_md: str, board: Board) -> str:
    """Check rendered claims against computed numbers via baithak.gates.

    Returns a status string for the artifacts. Raises ExportError on
    any mismatch -- a board that disagrees with its own ledger must
    not be written. Fractional money keys are passed to the text
    claim check too (the gates extractor reads decimals exactly):
    omitting them would leave a rendered ₹10.50 headline unverified.
    """
    if _gates is None:
        return "skipped (baithak.gates not importable)"
    numbers = board.ledger_numbers()
    findings = _gates.check_claims_vs_ledger(dict(numbers), dict(numbers))
    text_ledger: dict[str, Union[int, float]] = {
        "tasks_done": board.passed, "tasks_total": board.total_goal,
        "cost_inr": _money_number(board.cost_rupees),
        "income_inr": _money_number(board.income_rupees)}
    findings += _gates.check_claim_text(result_md, text_ledger)
    if findings:
        raise ExportError(
            "claim-vs-ledger self-check failed, refusing to write board: "
            + "; ".join(f["message"] for f in findings))
    return "passed (baithak.gates claim-vs-ledger)"


def write_exports(entries: Union[Iterable[Mapping[str, Any]], str, Path],
                  out_dir: Union[str, Path],
                  total: int = DEFAULT_TOTAL,
                  title: str = DEFAULT_TITLE,
                  signing_key: Optional[Union[bytes, bytearray,
                                              memoryview]] = None
                  ) -> dict[str, Path]:
    """Render all four artifacts, self-check, then write them.

    Returns {"RESULT.md": path, "board.json": path, "board.csv": path,
    "board.svg": path}. Nothing is written if computation or the
    claim self-check fails.
    """
    board = compute_board(entries, total=total, title=title,
                          signing_key=signing_key)
    # First render carries the check status; check that exact text.
    provisional = render_result_md(board, self_check="pending")
    status = _self_check(provisional, board)
    artifacts = {
        "RESULT.md": render_result_md(board, self_check=status),
        "board.json": render_board_json(board, self_check=status),
        "board.csv": render_board_csv(board),
        "board.svg": render_board_svg(board),
    }
    _self_check(artifacts["RESULT.md"], board)  # final text, as written
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for name, text in artifacts.items():
        path = out / name
        path.write_text(text, encoding="utf-8")
        paths[name] = path
    return paths


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="BaithakOS board export / बोर्ड एक्सपोर्ट — "
                    "RESULT.md + board.json/csv/svg from a ledger JSONL.")
    parser.add_argument("ledger", help="path to ledger .jsonl file")
    parser.add_argument("-o", "--output-dir", default="board-export",
                        help="output directory (default: board-export)")
    parser.add_argument("--total", type=int, default=DEFAULT_TOTAL,
                        help=f"task goal (default: {DEFAULT_TOTAL})")
    parser.add_argument("--title", default=DEFAULT_TITLE)
    parser.add_argument("--signing-key-file",
                        help="boss signing key file (hex, e.g. "
                             ".baithak-signing-key); when given, "
                             "unsigned/forged boss verdicts are excluded")
    args = parser.parse_args(argv)
    signing_key = None
    if args.signing_key_file:
        try:
            signing_key = bytes.fromhex(
                Path(args.signing_key_file).read_text(
                    encoding="utf-8").strip())
        except (OSError, ValueError):
            parser.error("cannot read signing key file as hex")
    board = compute_board(args.ledger, total=args.total, title=args.title,
                          signing_key=signing_key)
    paths = write_exports(args.ledger, args.output_dir,
                          total=args.total, title=args.title,
                          signing_key=signing_key)
    print(f"{board.passed}/{board.total_goal} passed, "
          f"{board.rejected} rejected, "
          f"cost {format_rupees(board.cost_rupees)}, "
          f"income {format_rupees(board.income_rupees)}, "
          f"claimed_not_counted "
          f"{format_rupees(board.claimed_not_counted_cost_rupees)}/"
          f"{format_rupees(board.claimed_not_counted_income_rupees)}, "
          f"head {board.head_hash[:16]}…")
    for name, path in paths.items():
        print(f"  {name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
