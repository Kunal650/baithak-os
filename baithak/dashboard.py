"""BaithakOS offline dashboard generator (Wave 2, Task 13/600).

Generates ONE static, self-contained HTML file from ledger task records.

Input contract
--------------
``entries`` is a list/tuple of dicts, or a path to a JSONL file whose
non-blank lines are JSON objects.  Each entry is ONE task record (a retry
is a new entry, so a rejection is never erased by a later pass -- the
documentary ledger-board rule).  Recognised fields (first present wins):

- id:        ``id`` / ``task_id`` / ``task_no`` / ``number``
- title:     ``title`` / ``task`` / ``name`` / ``goal``
- worker:    ``worker`` / ``agent`` / ``role`` / ``assignee``
- wave:      ``wave``
- status:    ``status`` / ``verdict`` / ``result`` / ``outcome``
             (pass/passed/ok, reject/rejected/fail/failed,
              running/started/assigned/pending, Hindi equivalents)
- reason:    ``reason`` / ``verdict_reason`` / ``gate_reason`` /
             ``detail`` / ``note`` / ``notes``
- proof:     ``proof`` / ``proof_path`` / ``artifact`` / ``output``
             (rendered as a link only for safe relative paths;
              anything else is shown as escaped text, never an href)
- date:      ``date`` / ``timestamp`` / ``created_at`` / ``checked_at``
- cost:      ``cost_inr`` / ``cost`` / ``cost_rupees``   (₹, number or
             string like "₹1,250.50")
- income:    ``income_inr`` / ``income`` / ``income_rupees`` /
             ``earnings`` / ``earnings_rupees``
- money event: ``type``/``kind`` of "cost" or "income" with ``amount``
- boss:      ``actor`` / ``decided_by`` / ``checked_by`` /
             ``verdict_by`` naming "boss" (no contradictory actor),
             or ``boss_checked`` true
- event:     ``event`` / ``type`` / ``kind`` (e.g. "verdict",
             "task_merged", "worker_submitted")
- attempt:   ``attempt`` / ``attempt_no``

Guarantees
----------
- Every board number is computed from the entries; nothing is hand-typed.
- Money follows the same "no check, no count" rule as
  ``baithak.export`` (Wave 5 hole 4, mirrored here in Wave 6):
  headline cost/income count ONLY boss-verified money events -- a
  boss entry whose event type is verdict/merge (or a legacy entry
  with no event type) AND whose verdict is PASS, or a boss merge
  event -- deduplicated per (task, attempt, kind), latest
  boss-verified entry wins. Every other money claim (worker
  entries, ``worker_submitted``, REJECT / REWORK / BLOCKED
  verdicts, non-verdict events, ``*_trusted=False``) is shown
  separately as ``claimed_not_counted``, itself deduplicated per
  (task, attempt, kind) and reduced by any amount the boss did
  verify for that attempt, so one claim is never presented twice
  and a rejected claim never becomes board cost/income.
- All ledger text is HTML-escaped (XSS-safe), including attributes.
- No external resources, no JavaScript, no tracking, no backend:
  inline CSS + system fonts only, so the file opens offline as-is.
- Labels are Hindi (Devanagari) / Hinglish / English throughout.
- Signing (Wave 7 Task 54): pass ``signing_key`` (bytes) to
  ``compute_stats`` / ``render_dashboard`` / ``write_dashboard`` and
  the passed count reuses ``baithak.ledger.count_passed_entries``
  with its signing filter -- boss verdict entries without a valid
  HMAC ``sig`` over their ``hash`` (forged/unsigned boss PASS) are
  excluded from passed/rejected and from boss-verified money, and
  reported in ``unsigned_boss_verdicts``. Without a key, counting
  behaviour is unchanged and the dashboard carries an honest
  "signing not checked" note: an unsigned/forged boss PASS would
  count, so do not present such a board as authenticated.
- Live ledger view (Wave 11 Task 91): a recent-verdicts timeline
  (latest verdict entries first, in ledger append order -- the
  ledger is append-only, so entry order is the timeline) and
  per-wave progress bars. Wave progress counts unique tasks per
  wave; a task's state is its latest qualifying verdict/running
  entry in that wave, so a reject-then-pass retry shows as passed
  while the rejection stays visible in the timeline. With a
  signing key, only signature-trusted boss verdicts move wave
  state or appear in the timeline (forged/unsigned boss verdicts
  and worker verdicts never do); without a key the timeline
  labels each verdict's actor (boss / worker / unrecorded) so a
  worker claim is never presented as a boss verdict, matching
  the unsigned board's counting.

- Invalid money values raise instead of silently becoming ₹0 --
  the board must never lie by omission. That includes garbage on
  unverified/rejected entries, non-finite (NaN/inf) and negative
  amounts: a claim that cannot be parsed is never quietly dropped
  into either the headline or claimed_not_counted.

Stdlib only.  Nothing here publishes, pushes, or touches the network.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import html
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence, Union

try:  # Passed counting must agree with the ledger signing filter.
    from .ledger import count_passed_entries as _ledger_count_passed
except Exception:  # pragma: no cover - standalone use without package
    try:
        from baithak.ledger import count_passed_entries as _ledger_count_passed  # type: ignore
    except Exception:
        _ledger_count_passed = None  # type: ignore[assignment]

__all__ = [
    "Stats",
    "WaveProgress",
    "RecentVerdict",
    "load_entries",
    "compute_stats",
    "wave_progress",
    "recent_verdicts",
    "format_rupees",
    "render_dashboard",
    "write_dashboard",
    "main",
]

DEFAULT_TOTAL = 600
DEFAULT_TITLE = "600 Agents, Ek Baithak — BaithakOS"

_PASS = {"pass", "passed", "ok", "success", "succeeded", "merged", "done",
         "पास", "सफल", "✅", "✅ passed"}
_REJECT = {"reject", "rejected", "fail", "failed", "failure", "garbar",
           "अस्वीकृत", "रिजेक्ट", "असफल", "❌", "❌ rejected"}
_RUNNING = {"running", "started", "assigned", "pending", "in_progress",
            "in progress", "chal raha hai", "चल रहा है", "⏳"}

_ID_KEYS = ("id", "task_id", "task_no", "number")
_TITLE_KEYS = ("title", "task", "name", "goal")
_WORKER_KEYS = ("worker", "agent", "role", "assignee")
_STATUS_KEYS = ("status", "verdict", "result", "outcome")
_REASON_KEYS = ("reason", "verdict_reason", "gate_reason", "detail",
                "note", "notes")
_PROOF_KEYS = ("proof", "proof_path", "artifact", "output")
_DATE_KEYS = ("date", "timestamp", "created_at", "checked_at")
# Money alias precedence matches baithak.export, so the dashboard
# and the exported board can never read different amounts from the
# same entry.
_COST_KEYS = ("cost_inr", "cost", "cost_rupees")
_INCOME_KEYS = ("income_inr", "income", "income_rupees",
                "earnings", "earnings_rupees")
_BOSS_ACTOR_KEYS = ("actor", "decided_by", "checked_by", "verdict_by")
# For money verification the verdict field wins over a display
# status, exactly as in baithak.export; card/count status above
# keeps its original alias order.
_MONEY_STATUS_KEYS = ("verdict", "status", "result", "outcome")
_MONEY_ID_KEYS = ("task_id", "id", "task_no", "number")

# Safe relative proof path: no scheme, no leading /, no quotes/angle
# brackets/whitespace. ".." segments are allowed (dashboard may live in
# a subfolder, e.g. app/ linking ../wave1/...); it is a click-only link,
# never auto-loaded. Anything else -> plain text.
_SAFE_PROOF_RE = re.compile(r"^[A-Za-z0-9_.\-/]+$")


def _first(entry: Mapping[str, Any], keys: Sequence[str]) -> Any:
    for key in keys:
        value = entry.get(key)
        if value is not None and value != "":
            return value
    return None


def _status_of(entry: Mapping[str, Any]) -> str:
    """Return 'pass', 'reject', 'running', or 'other' for one entry."""
    raw = _first(entry, _STATUS_KEYS)
    if raw is None:
        return "other"
    text = str(raw).strip().lower()
    # Tolerate decorations like "✅ passed (boss-checked 2026-12-27)":
    # check the leading token(s) against the alias sets.
    if text in _PASS:
        return "pass"
    if text in _REJECT:
        return "reject"
    if text in _RUNNING:
        return "running"
    head = text.split("(")[0].strip()
    if head in _PASS or head.startswith(("pass", "✅")):
        return "pass"
    if head in _REJECT or head.startswith(("reject", "fail", "❌")):
        return "reject"
    if head in _RUNNING or head.startswith(("running", "started")):
        return "running"
    return "other"


def _money(entry: Mapping[str, Any], keys: Sequence[str],
           kind: str, index: int) -> tuple[float, bool]:
    """(amount, present). Missing -> (0.0, False); garbage raises.

    An explicit ₹0 is present: it is a boss statement that the
    attempt cost/earned nothing, and must be able to supersede an
    earlier verified amount for the same task+attempt. Mirrors
    baithak.export._money, including finite/non-negative checks.
    """
    raw: Any = None
    present = False
    for key in keys:
        if key in entry and entry[key] is not None:
            raw, present = entry[key], True
            break
    if not present:
        # Money-event form: {"type": "cost", "amount": 50}
        event_kind = str(entry.get("type") or entry.get("kind") or "")
        if event_kind.strip().lower() == kind and entry.get("amount") is not None:
            raw, present = entry["amount"], True
    if not present:
        return 0.0, False
    if isinstance(raw, bool):  # bool is an int subclass; never money
        raise ValueError(f"entry {index}: {kind} must be a number, got bool")
    if isinstance(raw, (int, float)):
        value = float(raw)
    elif isinstance(raw, str):
        cleaned = raw.strip().replace("₹", "").replace(",", "").strip()
        cleaned = re.sub(r"^(rs\.?|inr)\s*", "", cleaned, flags=re.I)
        try:
            value = float(cleaned)
        except ValueError:
            raise ValueError(
                f"entry {index}: cannot parse {kind} value {raw!r}") from None
    else:
        raise ValueError(f"entry {index}: {kind} must be a number, "
                         f"got {type(raw).__name__}")
    if not math.isfinite(value):
        raise ValueError(f"entry {index}: {kind} is not finite: {raw!r}")
    if value < 0:
        raise ValueError(f"entry {index}: {kind} must not be negative: {raw!r}")
    return value, True


# --------------------------------------------------------------------------
# Boss-verified money events (mirrors baithak.export, Wave 5 hole 4).
# Duplicated rather than imported so this module stays standalone
# (export pulls in ledger/gates); keep the two in sync.
# --------------------------------------------------------------------------

_MONEY_PASS = {"PASS", "PASS-WITH-NOTES", "PASSED", "OK", "SUCCESS",
               "SUCCEEDED", "MERGED", "DONE", "पास", "सफल"}
_MONEY_REJECT = {"REJECT", "REJECTED", "FAIL", "FAILED", "FAILURE",
                 "GARBAR", "अस्वीकृत", "रिजेक्ट", "असफल"}
_MONEY_REWORK = {"REWORK", "REWORK-NEEDED", "CHANGES-REQUESTED"}
_MONEY_BLOCKED = {"BLOCKED", "BLOCK"}
_MONEY_RUNNING = {"RUNNING", "STARTED", "ASSIGNED", "PENDING",
                  "IN-PROGRESS", "CHAL-RAHA-HAI", "चल रहा है"}
_MERGE_EVENTS = {"merge", "merged", "task-merged"}
_MONEY_EVENTS = _MERGE_EVENTS | {"verdict"}


def _money_bucket(entry: Mapping[str, Any]) -> str:
    """pass / reject / rework / blocked / running / correction / other.

    The export verdict bucket, deliberately stricter than the
    dashboard's display status (e.g. "passing" displays as pass but
    verifies no money).
    """
    raw = _first(entry, _MONEY_STATUS_KEYS)
    if raw is None:
        return "other"
    text = str(raw).strip().split("(")[0].strip().strip("✅❌⏳").strip()
    verdict = text.upper().replace("_", "-").replace(" ", "-") or None
    if verdict == "CORRECTION":
        return "correction"
    if verdict in _MONEY_PASS:
        return "pass"
    if verdict in _MONEY_REJECT:
        return "reject"
    if verdict in _MONEY_REWORK:
        return "rework"
    if verdict in _MONEY_BLOCKED:
        return "blocked"
    if verdict in _MONEY_RUNNING:
        return "running"
    return "other"


def _is_boss_entry(entry: Mapping[str, Any]) -> bool:
    """Explicit boss actor/decider/checker, no contradiction; or
    ``boss_checked`` true when no actor field is present."""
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
        raise ValueError(
            "signing_key must be bytes or None, "
            f"got {type(signing_key).__name__}")
    if not signing_key:
        raise ValueError("signing_key must not be empty")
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


def _count_passed_signed(entries: Sequence[Mapping[str, Any]],
                         signing_key: bytes) -> int:
    """Boss-passed unique tasks via the ledger signing filter.

    Status/verdict aliases are normalized to ledger verdict words
    first (same contract as baithak.export); actor fields pass
    through, so the boss rule + sig filter inside
    count_passed_entries decide. Fallback reimplements that rule
    when the ledger module is not importable.
    """
    normalized = []
    for entry in entries:
        copy = dict(entry)
        bucket = _money_bucket(entry)
        if bucket == "correction":
            copy["verdict"] = "CORRECTION"
            corrected = _money_bucket(
                {"verdict": entry.get("corrected_verdict")})
            if corrected in ("pass", "reject", "rework", "blocked"):
                copy["corrected_verdict"] = corrected.upper()
            else:
                copy.pop("corrected_verdict", None)
        elif bucket in ("pass", "reject", "rework", "blocked"):
            copy["verdict"] = bucket.upper()
        if "task_id" not in copy:
            raw_id = _first(entry, _MONEY_ID_KEYS)
            if raw_id is not None:
                copy["task_id"] = raw_id
        normalized.append(copy)
    if _ledger_count_passed is not None:
        return _ledger_count_passed(normalized, signing_key=signing_key)
    passed: set[str] = set()  # pragma: no cover - ledger absent
    by_seq = {e["seq"]: e for e in normalized
              if isinstance(e.get("seq"), int)
              and not isinstance(e.get("seq"), bool)}
    for index, entry in enumerate(normalized):
        if not _is_boss_entry(entry):
            continue
        bucket = _money_bucket(entry)
        if not _signature_trusted(entry, True, bucket, signing_key):
            continue
        key = _task_key(entry, index)
        if bucket == "pass":
            passed.add(key)
        elif bucket in ("reject", "rework", "blocked"):
            passed.discard(key)
        elif bucket == "correction":
            corrected = _money_bucket(
                {"verdict": entry.get("corrected_verdict")})
            if corrected == "pass":
                passed.add(key)
            elif corrected in ("reject", "rework", "blocked"):
                passed.discard(key)
    return len(passed)


def _event_types(entry: Mapping[str, Any]) -> list[str]:
    """Normalized event/type/kind words, minus money-kind markers.

    ``type: "income"`` with ``amount`` is a money marker (see
    _money), not an event type, so it neither verifies nor
    disqualifies.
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
    and accepted. Legacy entries with no event type verify only
    via boss + PASS.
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


def _task_key(entry: Mapping[str, Any], index: int) -> str:
    raw = _first(entry, _MONEY_ID_KEYS)
    if isinstance(raw, bool) or raw is None:
        return f"entry-{index + 1}"
    key = str(raw).strip()
    return key or f"entry-{index + 1}"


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


def _money_totals(
        entries: Sequence[Mapping[str, Any]],
        signing_key: Optional[bytes] = None,
) -> tuple[dict[str, float], dict[str, float], list[dict[str, float]]]:
    """(counted, claimed_not_counted, per-entry contributions).

    Counted contributions sum to the headline exactly; claimed
    contributions sum to claimed_not_counted exactly. Invalid
    money raises here even on unverified entries.
    """
    # Pass 1: classify every present amount.
    classified: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise TypeError(
                f"entry {index}: expected dict, got {type(entry).__name__}")
        boss = _is_boss_entry(entry)
        bucket = _money_bucket(entry)
        # A forged/unsigned boss PASS verifies no money either.
        verified = (_signature_trusted(entry, boss, bucket, signing_key)
                    and _is_verified_money_event(entry, boss, bucket))
        amounts: dict[str, tuple[float, bool, bool]] = {}
        for kind, keys in (("cost", _COST_KEYS), ("income", _INCOME_KEYS)):
            amount, present = _money(entry, keys, kind, index)
            counted = (verified and present
                       and entry.get(f"{kind}_trusted") is not False)
            amounts[kind] = (amount, present, counted)
        classified.append({
            "key": _task_key(entry, index),
            "attempt": _attempt_key(entry),
            "amounts": amounts,
        })

    # Pass 2: deduplicate per (task, attempt, kind). The latest
    # boss-verified entry for a key is the one counted entry (a
    # verdict + merge pair recording the same money counts once);
    # the latest unverified claim for a key contributes only its
    # excess over what the boss verified, as claimed_not_counted
    # (a worker_submitted + REJECT-verdict pair recording one
    # ₹5,000 claim shows ₹5,000 claimed, ₹0 counted -- never
    # ₹10,000).
    counted_winner: dict[tuple[Any, Any, str], tuple[int, float]] = {}
    claimed_winner: dict[tuple[Any, Any, str], tuple[int, float]] = {}
    for index, item in enumerate(classified):
        for kind, (amount, present, counted) in item["amounts"].items():
            if not present:
                continue
            dedup_key = (item["key"], item["attempt"], kind)
            target = counted_winner if counted else claimed_winner
            target[dedup_key] = (index, amount)  # latest wins
    totals = {"cost": 0.0, "income": 0.0}
    claimed_totals = {"cost": 0.0, "income": 0.0}
    contributions = [
        {"counted_cost": 0.0, "counted_income": 0.0,
         "claimed_cost": 0.0, "claimed_income": 0.0}
        for _ in classified
    ]
    for dedup_key, (index, amount) in counted_winner.items():
        totals[dedup_key[2]] += amount
        contributions[index][f"counted_{dedup_key[2]}"] = amount
    for dedup_key, (index, amount) in claimed_winner.items():
        verified_amount = counted_winner.get(dedup_key, (None, 0.0))[1]
        excess = max(0.0, amount - verified_amount)
        claimed_totals[dedup_key[2]] += excess
        contributions[index][f"claimed_{dedup_key[2]}"] = excess
    return totals, claimed_totals, contributions


@dataclass(frozen=True)
class Stats:
    """Board numbers, all computed from the entries."""

    total_goal: int
    entries: int
    passed: int
    rejected: int
    running: int
    other: int
    cost_rupees: float      # boss-verified only, deduped task+attempt
    income_rupees: float    # boss-verified only, deduped task+attempt
    # Money claimed but never boss-verified (worker claims,
    # rejected claims, ...): shown separately, never in the
    # headline. Zeros are shown as zeros, like cost/income.
    claimed_not_counted_cost_rupees: float = 0.0
    claimed_not_counted_income_rupees: float = 0.0
    # Signing state: False means signatures were not checked and an
    # unsigned/forged boss PASS would have counted (honest note on
    # the dashboard). unsigned_boss_verdicts counts boss verdict
    # entries excluded for missing/invalid sig (0 when unchecked).
    signature_checked: bool = False
    unsigned_boss_verdicts: int = 0

    @property
    def progress_percent(self) -> float:
        """Raw percent (may exceed 100 if passed > goal; bar caps it)."""
        return 100.0 * self.passed / self.total_goal


def _validate_total(total: int) -> int:
    if isinstance(total, bool) or not isinstance(total, int) or total <= 0:
        raise ValueError(f"total must be a positive int, got {total!r}")
    return total


def load_entries(source: Union[Iterable[Mapping[str, Any]], str, Path]
                 ) -> list[dict[str, Any]]:
    """Accept a list/tuple of dicts or a JSONL path; return list of dicts."""
    if isinstance(source, (str, Path)):
        entries: list[dict[str, Any]] = []
        text = Path(source).read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{source}:{lineno}: invalid JSON line: {exc}") from None
            if not isinstance(obj, dict):
                raise ValueError(
                    f"{source}:{lineno}: ledger line is not a JSON object")
            entries.append(obj)
        return entries
    entries = []
    for index, entry in enumerate(source):
        if not isinstance(entry, Mapping):
            raise TypeError(
                f"entry {index}: expected dict, got {type(entry).__name__}")
        entries.append(dict(entry))
    return entries


def compute_stats(entries: Sequence[Mapping[str, Any]],
                  total: int = DEFAULT_TOTAL,
                  signing_key: Optional[Union[bytes, bytearray,
                                              memoryview]] = None) -> Stats:
    """Count verdicts and boss-verified cost/income. No hand-typing.

    Headline money is boss-verified only (see module docstring);
    unverified/rejected claims land in claimed_not_counted_*.
    Without ``signing_key`` counting is unchanged (every pass entry
    counts, signatures unchecked). With a key, passed is the
    ledger-rule count (unique tasks, latest boss verdict) with
    unsigned/forged boss verdicts excluded, rejected counts only
    signature-trusted boss rejections, and excluded verdicts land
    in ``other`` / ``unsigned_boss_verdicts``.
    """
    total = _validate_total(total)
    sign_key = _validate_signing_key(signing_key)
    passed = rejected = running = other = unsigned_boss = 0
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise TypeError(
                f"entry {index}: expected dict, got {type(entry).__name__}")
        status = _status_of(entry)
        if sign_key is None:
            if status == "pass":
                passed += 1
            elif status == "reject":
                rejected += 1
            elif status == "running":
                running += 1
            else:
                other += 1
            continue
        boss = _is_boss_entry(entry)
        bucket = _money_bucket(entry)
        trusted = _signature_trusted(entry, boss, bucket, sign_key)
        if boss and not trusted:
            unsigned_boss += 1
            other += 1  # excluded verdict: shown, never counted
        elif status == "reject" and boss and trusted \
                and bucket == "reject":
            rejected += 1
        elif status == "running":
            running += 1
        elif status == "pass" and boss and trusted \
                and bucket == "pass":
            pass  # counted via the ledger rule below, not per entry
        else:
            other += 1
    if sign_key is not None:
        passed = _count_passed_signed(entries, sign_key)
    totals, claimed, _contributions = _money_totals(
        entries, signing_key=sign_key)
    return Stats(total_goal=total, entries=len(entries), passed=passed,
                 rejected=rejected, running=running, other=other,
                 cost_rupees=totals["cost"],
                 income_rupees=totals["income"],
                 claimed_not_counted_cost_rupees=claimed["cost"],
                 claimed_not_counted_income_rupees=claimed["income"],
                 signature_checked=sign_key is not None,
                 unsigned_boss_verdicts=unsigned_boss)


@dataclass(frozen=True)
class WaveProgress:
    """Unique-task progress for one wave, computed from entries."""

    wave: Any                 # normalized wave value, None = unrecorded
    tasks: int                # unique tasks seen in this wave
    passed: int
    rejected: int             # latest state reject/rework/blocked
    running: int
    other: int                # no qualifying verdict yet

    @property
    def percent(self) -> float:
        return 100.0 * self.passed / self.tasks if self.tasks else 0.0


@dataclass(frozen=True)
class RecentVerdict:
    """One verdict entry for the live timeline (newest first)."""

    index: int                # position in the ledger (0-based)
    task_id: Any
    title: str
    wave: Any
    verdict: str              # pass / reject / rework / blocked
    actor: str                # boss / worker / unrecorded
    date: Any
    reason: Any


def _wave_key(entry: Mapping[str, Any]) -> Any:
    raw = entry.get("wave")
    if raw is None or isinstance(raw, bool) or raw == "":
        return None
    if isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if isinstance(raw, str) and raw.strip().lstrip("-").isdigit():
        return int(raw.strip())
    return raw


def _verdict_bucket(entry: Mapping[str, Any]) -> str:
    """pass/reject/rework/blocked/running/other, corrections resolved."""
    bucket = _money_bucket(entry)
    if bucket == "correction":
        corrected = _money_bucket(
            {"verdict": entry.get("corrected_verdict")})
        return corrected if corrected in (
            "pass", "reject", "rework", "blocked") else "other"
    if bucket in ("pass", "reject", "rework", "blocked", "running"):
        return bucket
    return "running" if _status_of(entry) == "running" else "other"


def _actor_label(entry: Mapping[str, Any]) -> str:
    if _is_boss_entry(entry):
        return "boss"
    actors = [entry[k] for k in _BOSS_ACTOR_KEYS if k in entry]
    if actors:
        return "worker"
    return "unrecorded"


def _qualifying_state(entry: Mapping[str, Any],
                      signing_key: Optional[bytes]) -> Optional[str]:
    """Task state this entry may set, or None if it may not.

    Signed mode: verdicts move state only from signature-trusted
    boss entries (forged/unsigned boss and worker verdicts never
    override); running entries may come from anyone. Unsigned
    mode matches the board's counting: any verdict/running entry
    qualifies, and the timeline labels its actor.
    """
    bucket = _verdict_bucket(entry)
    if bucket == "other":
        return None
    if bucket == "running":
        return "running"
    if signing_key is not None:
        boss = _is_boss_entry(entry)
        if not boss or not _signature_trusted(
                entry, boss, _money_bucket(entry), signing_key):
            return None
    return bucket


def wave_progress(
        entries: Sequence[Mapping[str, Any]],
        signing_key: Optional[Union[bytes, bytearray,
                                    memoryview]] = None,
) -> list[WaveProgress]:
    """Per-wave unique-task progress, waves in numeric order.

    A task's state in a wave is its latest qualifying entry there
    (see _qualifying_state): reject-then-pass shows passed, the
    rejection itself stays in the recent-verdicts timeline. A
    task appearing in two waves counts in both. Entries with no
    wave group under wave=None, listed last.
    """
    sign_key = _validate_signing_key(signing_key)
    states: dict[Any, dict[str, str]] = {}
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise TypeError(
                f"entry {index}: expected dict, got {type(entry).__name__}")
        wave = _wave_key(entry)
        tasks = states.setdefault(wave, {})
        key = _task_key(entry, index)
        state = _qualifying_state(entry, sign_key)
        if state is not None:
            tasks[key] = state
        else:
            tasks.setdefault(key, "other")
    result = []
    for wave in sorted(states, key=lambda w: (
            w is None, not isinstance(w, int), w if isinstance(w, int)
            else str(w))):
        counts = {"pass": 0, "reject": 0, "running": 0, "other": 0}
        for state in states[wave].values():
            counts["reject" if state in ("reject", "rework", "blocked")
                   else state] += 1
        result.append(WaveProgress(
            wave=wave, tasks=len(states[wave]), passed=counts["pass"],
            rejected=counts["reject"], running=counts["running"],
            other=counts["other"]))
    return result


def recent_verdicts(
        entries: Sequence[Mapping[str, Any]],
        limit: int = 10,
        signing_key: Optional[Union[bytes, bytearray,
                                    memoryview]] = None,
) -> list[RecentVerdict]:
    """Latest verdict entries, newest first (ledger append order).

    Signed mode lists only signature-trusted boss verdicts;
    unsigned mode lists every verdict with its actor labelled.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError(f"limit must be a non-negative int, got {limit!r}")
    sign_key = _validate_signing_key(signing_key)
    found: list[RecentVerdict] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise TypeError(
                f"entry {index}: expected dict, got {type(entry).__name__}")
        bucket = _verdict_bucket(entry)
        if bucket not in ("pass", "reject", "rework", "blocked"):
            continue
        if _qualifying_state(entry, sign_key) is None:
            continue
        task_id = _first(entry, _ID_KEYS)
        title = _first(entry, _TITLE_KEYS)
        if title is None:
            title = (f"Task {task_id}" if task_id is not None
                     else f"Task {index + 1}")
        found.append(RecentVerdict(
            index=index, task_id=task_id, title=str(title),
            wave=_wave_key(entry), verdict=bucket,
            actor=_actor_label(entry),
            date=_first(entry, _DATE_KEYS),
            reason=_first(entry, _REASON_KEYS)))
    return list(reversed(found[-limit:])) if limit else []


def format_rupees(amount: float) -> str:
    """₹ with Indian digit grouping: ₹0, ₹1,250, ₹1,25,000.50."""
    sign = "-" if amount < 0 else ""
    value = abs(float(amount))
    whole = int(value)
    paise = round((value - whole) * 100)
    if paise == 100:  # rounding carried over, e.g. 1.999 -> 2.00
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


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


# Trilingual labels: Hindi (Devanagari) / Hinglish / English.
_LABELS = {
    "board": ("लेजर बोर्ड", "Ledger board", "Ledger board"),
    "passed": ("पास हुए काम", "Pass hue kaam", "Tasks passed"),
    "rejected": ("अस्वीकृत (गड़बड़)", "Reject hue (garbar)", "Rejected"),
    "running": ("चल रहे हैं", "Chal rahe hain", "Running"),
    "cost": ("कुल लागत", "Kul cost", "Total cost"),
    "income": ("कुल आय", "Kul income", "Total income"),
    "claimed_cost": ("दावा लागत, गिनी नहीं गई",
                     "Daava cost, gini nahi gayi",
                     "Claimed cost, not counted"),
    "claimed_income": ("दावा आय, गिनी नहीं गई",
                       "Daava income, gini nahi gayi",
                       "Claimed income, not counted"),
    "money_rule": ("पैसे का नियम: मुख्य ₹ नंबर सिर्फ़ बॉस-जाँचे "
                   "PASS/merge से गिने जाते हैं (task+attempt पर "
                   "एक बार); बाकी हर दावा claimed_not_counted में "
                   "अलग दिखता है, कभी जोड़ा नहीं जाता।",
                   "Paise ka niyam: headline ₹ number sirf "
                   "boss-jaanche PASS/merge se gine jaate hain "
                   "(task+attempt par ek baar); baaki har daava "
                   "claimed_not_counted mein alag dikhta hai, "
                   "kabhi joda nahi jaata.",
                   "Money rule: headline ₹ numbers count only "
                   "boss-verified PASS/merge events, deduplicated "
                   "per task+attempt; every other claim is "
                   "claimed_not_counted, shown separately and "
                   "never added in."),
    "entries": ("लेजर एंट्री", "Ledger entries", "Ledger entries"),
    "signing_checked": ("हस्ताक्षर जाँच: बॉस हस्ताक्षर जाँचे गए; "
                        "बिना हस्ताक्षर/नकली बॉस फैसले बाहर हैं",
                        "Hastakshar jaanch: boss signature check hue; "
                        "bina hastakshar/nakli boss faisle bahar hain",
                        "Signing checked: boss verdict signatures "
                        "verified; unsigned/forged boss verdicts "
                        "excluded"),
    "signing_not_checked": ("हस्ताक्षर जाँच नहीं हुई: बिना "
                            "हस्ताक्षर/नकली बॉस PASS गिना जाएगा",
                            "Hastakshar jaanch nahi hui: bina "
                            "hastakshar/nakli boss PASS gina jayega",
                            "Signing not checked: unsigned/forged "
                            "boss PASS would count; pass signing_key "
                            "to authenticate the board"),
    "unsigned_boss": ("बिना हस्ताक्षर बॉस फैसले (बाहर)",
                      "Bina hastakshar boss faisle (bahar)",
                      "Unsigned/forged boss verdicts (excluded)"),
    "live": ("लाइव लेजर", "Live ledger", "Live ledger"),
    "recent_verdicts": ("हाल के फैसले", "Haal ke faisle",
                        "Recent verdicts"),
    "wave_progress": ("लहर की प्रगति", "Wave progress",
                      "Wave progress"),
    "no_verdicts": ("अभी कोई फैसला दर्ज नहीं है।",
                    "Abhi koi faisla darj nahi hai.",
                    "No verdicts recorded yet."),
    "no_wave": ("लहर दर्ज नहीं", "Wave darj nahi", "Wave unrecorded"),
    "actor_boss": ("बॉस", "Boss", "Boss"),
    "actor_worker": ("काम करने वाला", "Worker", "Worker"),
    "actor_unrecorded": ("कर्ता दर्ज नहीं", "Actor darj nahi",
                         "Actor unrecorded"),
    "status_rework": ("दोबारा काम", "REWORK", "Rework"),
    "status_blocked": ("रुका हुआ", "BLOCKED", "Blocked"),
    "tasks": ("काम के कार्ड", "Kaam ke card", "Task cards"),
    "reason": ("कारण", "Wajah", "Reason"),
    "worker": ("काम करने वाला", "Kaam karne wala", "Worker"),
    "wave": ("लहर", "Wave", "Wave"),
    "proof": ("सबूत", "Saboot", "Proof"),
    "date": ("तारीख़", "Tareekh", "Date"),
    "status_pass": ("पास", "PASS", "Passed"),
    "status_reject": ("अस्वीकृत", "REJECT", "Rejected"),
    "status_running": ("चल रहा है", "Chal raha hai", "Running"),
    "status_other": ("स्थिति दर्ज नहीं", "Status darj nahi", "No verdict"),
    "empty": ("अभी कोई काम दर्ज नहीं है।",
              "Abhi koi kaam darj nahi hai.",
              "No tasks recorded yet."),
    "computed": ("सभी नंबर लेजर डेटा से गिने गए हैं, हाथ से नहीं लिखे गए।",
                 "Saare number ledger data se gine gaye hain, "
                 "haath se nahi likhe gaye.",
                 "Every number is computed from the ledger data, "
                 "never hand-typed."),
    "footer": ("स्थानीय ही · कोई खाता नहीं · कोई ट्रैकिंग नहीं · ऑफ़लाइन",
               "Local hi · koi khata nahi · koi tracking nahi · offline",
               "Local only · No account · No tracking · Offline"),
    "motto": ("सबूत नहीं, तो मर्ज नहीं। जाँच नहीं, तो गिनती नहीं।",
              "Saboot nahi, to merge nahi. Jaanch nahi, to ginti nahi.",
              "No proof, no merge. No check, no count."),
}


def _label(key: str) -> str:
    hindi, hinglish, english = _LABELS[key]
    if hinglish == english:
        return (f'<span lang="hi">{_esc(hindi)}</span> · {_esc(english)}')
    return (f'<span lang="hi">{_esc(hindi)}</span> · '
            f'{_esc(hinglish)} · {_esc(english)}')


_CSS = """
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;background:#10131a;color:#f2f4f8;
 font-family:system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",
 "Noto Sans Devanagari",sans-serif;line-height:1.5}
main{max-width:1080px;margin:0 auto;padding:24px 16px 40px}
h1{font-size:clamp(1.4rem,4vw,2.2rem);margin:0 0 4px}
.motto{color:#aeb8c8;margin:0 0 20px}
.board{background:#171c28;border:2px solid #2c3650;border-radius:16px;
 padding:20px;margin-bottom:24px}
.board h2,.cards h2{margin:0 0 14px;font-size:1.05rem;color:#c9d4e8}
.big{font-size:clamp(2.4rem,8vw,4rem);font-weight:800;line-height:1.1}
.big small{font-size:.45em;color:#aeb8c8;font-weight:600}
.bar{height:18px;background:#232b3f;border-radius:9px;overflow:hidden;
 margin:12px 0 18px}
.bar>div{height:100%;background:linear-gradient(90deg,#2fbf71,#7be495)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
 gap:12px}
.stat{background:#10131a;border:1px solid #2c3650;border-radius:12px;
 padding:12px}
.stat .k{color:#aeb8c8;font-size:.85rem}
.stat .v{font-size:1.6rem;font-weight:750}
.v.bad{color:#ff7b72}.v.good{color:#7be495}
.computed{color:#aeb8c8;font-size:.9rem;margin:14px 0 0}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));
 gap:14px}
.card{background:#171c28;border:1px solid #2c3650;border-radius:14px;
 padding:16px}
.card.pass{border-left:6px solid #2fbf71}
.card.reject{border-left:6px solid #e5534b}
.card.running{border-left:6px solid #d29922}
.card.other{border-left:6px solid #6e7a90}
.badge{display:inline-block;border-radius:999px;padding:2px 10px;
 font-size:.8rem;font-weight:700;margin-bottom:8px}
.badge.pass{background:#123524;color:#7be495}
.badge.reject,.badge.rework,.badge.blocked{background:#3d1714;color:#ff9d97}
.badge.running{background:#3a2d0d;color:#f0c35c}
.badge.other{background:#232b3f;color:#aeb8c8}
.card h3{margin:0 0 8px;font-size:1.05rem;overflow-wrap:anywhere}
.meta{color:#aeb8c8;font-size:.9rem;margin:2px 0;overflow-wrap:anywhere}
.reason{margin:10px 0 0;overflow-wrap:anywhere}
.reason .k{color:#aeb8c8;font-size:.85rem}
code{background:#10131a;border:1px solid #2c3650;border-radius:6px;
 padding:1px 6px;overflow-wrap:anywhere}
a{color:#7db4ff}
.empty{color:#aeb8c8;border:1px dashed #2c3650;border-radius:14px;
 padding:20px;text-align:center}
.live{background:#171c28;border:2px solid #2c3650;border-radius:16px;
 padding:20px;margin-bottom:24px}
.live h2{margin:0 0 14px;font-size:1.05rem;color:#c9d4e8}
.live h3{margin:18px 0 10px;font-size:.95rem;color:#c9d4e8}
.timeline{list-style:none;margin:0;padding:0}
.timeline li{border-left:3px solid #2c3650;padding:6px 0 6px 14px;
 position:relative;overflow-wrap:anywhere}
.timeline li.pass{border-left-color:#2fbf71}
.timeline li.reject,.timeline li.rework,.timeline li.blocked{
 border-left-color:#e5534b}
.timeline .badge{margin:0 8px 0 0}
.wavebar{margin:0 0 12px}
.wavebar .meta{display:flex;justify-content:space-between;gap:12px}
.wavebar .bar{height:12px;margin:4px 0 0}
footer{color:#aeb8c8;text-align:center;margin-top:28px;font-size:.9rem}
@media print{body{background:#fff;color:#000}.board,.card{background:#fff}}
""".strip()


def _proof_html(entry: Mapping[str, Any]) -> str:
    proof = _first(entry, _PROOF_KEYS)
    if proof is None:
        return ""
    text = str(proof)
    if _SAFE_PROOF_RE.match(text) and not text.startswith("/"):
        shown = f'<a href="{_esc(text)}"><code>{_esc(text)}</code></a>'
    else:
        # External/unsafe proof strings are data, never a live href.
        shown = f"<code>{_esc(text)}</code>"
    return f'<p class="meta">{_label("proof")}: {shown}</p>'


def _card_html(entry: Mapping[str, Any], index: int,
               money: Mapping[str, float] | None = None) -> str:
    # ``money`` is this entry's counted/claimed contributions (see
    # _money_totals), never its raw claim: a deduplicated duplicate
    # shows no amount, and an unverified amount is labelled
    # claimed/not counted, so card amounts sum to the board.
    if money is None:
        money = {"counted_cost": 0.0, "counted_income": 0.0,
                 "claimed_cost": 0.0, "claimed_income": 0.0}
    status = _status_of(entry)
    task_id = _first(entry, _ID_KEYS)
    title = _first(entry, _TITLE_KEYS)
    if title is None:
        title = f"Task {task_id}" if task_id is not None else f"Task {index + 1}"
    heading = _esc(title)
    if task_id is not None:
        heading = f"#{_esc(task_id)} · {heading}"
    lines = [
        f'<article class="card {status}">',
        f'<span class="badge {status}">{_label("status_" + status)}</span>',
        f"<h3>{heading}</h3>",
    ]
    worker = _first(entry, _WORKER_KEYS)
    if worker is not None:
        lines.append(f'<p class="meta">{_label("worker")}: {_esc(worker)}</p>')
    wave = entry.get("wave")
    if wave is not None and wave != "":
        lines.append(f'<p class="meta">{_label("wave")}: {_esc(wave)}</p>')
    date = _first(entry, _DATE_KEYS)
    if date is not None:
        lines.append(f'<p class="meta">{_label("date")}: {_esc(date)}</p>')
    for label_key, amount in (
            ("cost", money["counted_cost"]),
            ("income", money["counted_income"]),
            ("claimed_cost", money["claimed_cost"]),
            ("claimed_income", money["claimed_income"])):
        if amount:
            lines.append(f'<p class="meta">{_label(label_key)}: '
                         f"{_esc(format_rupees(amount))}</p>")
    lines.append(_proof_html(entry))
    reason = _first(entry, _REASON_KEYS)
    if reason is not None:
        lines.append(
            f'<p class="reason"><span class="k">{_label("reason")}:</span> '
            f"{_esc(reason)}</p>")
    lines.append("</article>")
    return "\n".join(line for line in lines if line)


def _live_html(records: Sequence[Mapping[str, Any]],
               signing_key: Optional[bytes],
               recent_limit: int) -> str:
    """Live ledger view: recent verdicts timeline + wave bars."""
    verdicts = recent_verdicts(records, limit=recent_limit,
                               signing_key=signing_key)
    if verdicts:
        items = []
        for item in verdicts:
            heading = _esc(item.title)
            if item.task_id is not None:
                heading = f"#{_esc(item.task_id)} · {heading}"
            meta = [_label("actor_" + item.actor)]
            if item.wave is not None:
                meta.append(f'{_label("wave")}: {_esc(item.wave)}')
            if item.date is not None:
                meta.append(_esc(item.date))
            reason = (f' — {_esc(item.reason)}'
                      if item.reason is not None else "")
            items.append(
                f'<li class="{item.verdict}">'
                f'<span class="badge {item.verdict}">'
                f'{_label("status_" + item.verdict)}</span>'
                f"<strong>{heading}</strong>{reason}"
                f'<div class="meta">{" · ".join(meta)}</div></li>')
        timeline = ('<ol class="timeline">\n' + "\n".join(items)
                    + "\n</ol>")
    else:
        timeline = f'<div class="empty">{_label("no_verdicts")}</div>'
    bars = []
    for wave in wave_progress(records, signing_key=signing_key):
        name = (_label("no_wave") if wave.wave is None
                else f'{_label("wave")} {_esc(wave.wave)}')
        detail = (f"{wave.passed}/{wave.tasks} · "
                  f"{wave.percent:.1f}% · "
                  f'{_label("rejected")}: {wave.rejected} · '
                  f'{_label("running")}: {wave.running}')
        bars.append(
            f'<div class="wavebar"><div class="meta"><span>{name}</span>'
            f"<span>{detail}</span></div>"
            f'<div class="bar" role="img" aria-label="Wave '
            f'{_esc(wave.wave)}: {wave.passed} of {wave.tasks} passed">'
            f'<div style="width:{min(100.0, wave.percent):.2f}%">'
            f"</div></div></div>")
    return f"""<section class="live" aria-label="Live ledger">
<h2>{_label("live")}</h2>
<h3>{_label("recent_verdicts")}</h3>
{timeline}
<h3>{_label("wave_progress")}</h3>
{"".join(bars) if bars else f'<div class="empty">{_label("empty")}</div>'}
</section>"""


def render_dashboard(entries: Union[Iterable[Mapping[str, Any]], str, Path],
                     total: int = DEFAULT_TOTAL,
                     title: str = DEFAULT_TITLE,
                     signing_key: Optional[Union[bytes, bytearray,
                                                 memoryview]] = None,
                     recent_limit: int = 10) -> str:
    """Render the full dashboard HTML string from ledger entries/JSONL path."""
    records = load_entries(entries)
    stats = compute_stats(records, total=total, signing_key=signing_key)
    _totals, _claimed, contributions = _money_totals(
        records, signing_key=_validate_signing_key(signing_key))
    bar_width = min(100.0, max(0.0, stats.progress_percent))
    cards = "\n".join(
        _card_html(entry, i, contributions[i])
        for i, entry in enumerate(records))
    if not cards:
        cards = f'<div class="empty">{_label("empty")}</div>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
{_CSS}
</style>
</head>
<body>
<main>
<h1>{_esc(title)}</h1>
<p class="motto">{_label("motto")}</p>
<section class="board" aria-label="Ledger board">
<h2>{_label("board")}</h2>
<div class="big">{stats.passed} <small>/ {stats.total_goal}</small></div>
<p class="meta">{_label("passed")} · {stats.progress_percent:.1f}%</p>
<div class="bar" role="img" aria-label="{stats.passed} of {stats.total_goal} passed"><div style="width:{bar_width:.2f}%"></div></div>
<div class="grid">
<div class="stat"><div class="k">{_label("passed")}</div><div class="v good">{stats.passed}/{stats.total_goal}</div></div>
<div class="stat"><div class="k">{_label("rejected")}</div><div class="v bad">{stats.rejected}</div></div>
<div class="stat"><div class="k">{_label("running")}</div><div class="v">{stats.running}</div></div>
<div class="stat"><div class="k">{_label("cost")}</div><div class="v">{_esc(format_rupees(stats.cost_rupees))}</div></div>
<div class="stat"><div class="k">{_label("income")}</div><div class="v">{_esc(format_rupees(stats.income_rupees))}</div></div>
<div class="stat"><div class="k">{_label("claimed_cost")} (claimed_not_counted_cost_inr)</div><div class="v">{_esc(format_rupees(stats.claimed_not_counted_cost_rupees))}</div></div>
<div class="stat"><div class="k">{_label("claimed_income")} (claimed_not_counted_income_inr)</div><div class="v">{_esc(format_rupees(stats.claimed_not_counted_income_rupees))}</div></div>
<div class="stat"><div class="k">{_label("entries")}</div><div class="v">{stats.entries}</div></div>
</div>
<p class="computed">{_label("computed")}</p>
<p class="computed">{_label("money_rule")}</p>
<p class="computed">{_label("signing_checked" if stats.signature_checked else "signing_not_checked")} · {_label("unsigned_boss")}: {stats.unsigned_boss_verdicts}</p>
</section>
{_live_html(records, _validate_signing_key(signing_key), recent_limit)}
<section class="cards">
<h2>{_label("tasks")}</h2>
<div class="cards">
{cards}
</div>
</section>
<footer>{_label("footer")}</footer>
</main>
</body>
</html>
"""


def write_dashboard(source: Union[Iterable[Mapping[str, Any]], str, Path],
                    output_path: Union[str, Path],
                    total: int = DEFAULT_TOTAL,
                    title: str = DEFAULT_TITLE,
                    signing_key: Optional[Union[bytes, bytearray,
                                                memoryview]] = None) -> Path:
    """Render and write the single HTML file; return its path."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_dashboard(source, total=total, title=title,
                                    signing_key=signing_key),
                   encoding="utf-8")
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="BaithakOS offline dashboard / ऑफ़लाइन डैशबोर्ड — "
                    "one static HTML file from a ledger JSONL, no network.")
    parser.add_argument("ledger", help="path to ledger .jsonl file")
    parser.add_argument("-o", "--output", default="dashboard.html",
                        help="output HTML path (default: dashboard.html)")
    parser.add_argument("--total", type=int, default=DEFAULT_TOTAL,
                        help=f"task goal (default: {DEFAULT_TOTAL})")
    parser.add_argument("--title", default=DEFAULT_TITLE,
                        help="dashboard title")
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
    out = write_dashboard(args.ledger, args.output,
                          total=args.total, title=args.title,
                          signing_key=signing_key)
    stats = compute_stats(load_entries(args.ledger), total=args.total,
                          signing_key=signing_key)
    print(f"{out}: {stats.passed}/{stats.total_goal} passed, "
          f"{stats.rejected} rejected, "
          f"cost {format_rupees(stats.cost_rupees)}, "
          f"income {format_rupees(stats.income_rupees)}, "
          f"claimed_not_counted "
          f"{format_rupees(stats.claimed_not_counted_cost_rupees)}/"
          f"{format_rupees(stats.claimed_not_counted_income_rupees)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
