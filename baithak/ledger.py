# SPDX-License-Identifier: MIT
"""Append-only, hash-chained JSONL ledger for BaithakOS.

The ledger is the public scoreboard of the "600 Agents, Ek Baithak"
project: who did what, what the boss decided, what it cost. If it could
be quietly edited, the whole project would be theatre, so this module
makes history *tamper-evident* (honestly not tamper-proof: the boss
holds the file; external checkpoints -- git history, the head hash
shown in each documentary episode -- are what make a rewrite visible).

Format
------
One JSON object per line, UTF-8, ``ensure_ascii=False`` so Hindi /
Devanagari text is stored as itself, byte-exact, never as ``\\uXXXX``
escapes and never normalized (normalization can corrupt nukta forms
such as क़). Text round-trips exactly as given.

``append(entry)`` takes a plain dict of caller fields, e.g.::

    {"task_id": "W2-009", "title": "Ledger module", "wave": 2,
     "verdict": "PASS", "actor": "boss", "cost_inr": 0,
     "evidence": ["app/baithak/ledger.py", "tests: boss re-ran"]}

and stores it with these ledger-owned fields added (callers may not
supply them; doing so raises :class:`LedgerError`)::

    seq             int, 1-based, strictly increasing, no gaps
    ts              UTC timestamp, ISO 8601 with +00:00 offset
    timestamp       identical alias of ``ts`` (readability)
    ledger_version  format version, currently 1
    prev_hash       hash of the previous entry (64 zeroes for seq 1)
    hash            SHA-256 hex digest over the canonical JSON of the
                    whole record *without* the ``hash`` field itself
                    (so ``prev_hash`` is inside the hashed content)
    sig             only when signing is on: HMAC-SHA256 over ``hash``
                    (see signing section; excluded from ``hash``)

Canonical JSON = sorted keys, no insignificant whitespace,
``ensure_ascii=False``, UTF-8 encoded. Editing, deleting (mid-file),
inserting, or reordering any entry therefore breaks the chain and
:func:`Ledger.verify` reports the first broken ``seq``.

Honest limits
-------------
Deleting entries from the *tail* of the file, or rewriting the whole
file and recomputing every hash, leaves an internally consistent
chain. That is undetectable from the file alone -- which is why
``verify`` accepts ``expected_head_hash`` / ``expected_count``
checkpoints (recorded in wave reports and shown on screen in the
documentary) and why :meth:`Ledger.head_hash` exists.

Without a signing key (below) there is a sharper limit: anyone who
can append to the file can append a *forged boss PASS* with a
correctly computed hash chain, and it will verify and count. The
chain proves entries were not edited; it does not prove the boss
wrote them. Unsigned mode relies on single-writer discipline alone
(only the boss process writes the file). Signing exists to close
exactly that hole.

Optional HMAC signing (boss authentication)
------------------------------------------
``Ledger(path, signing_key=b"...")`` turns signing on. Every entry
appended while a key is set also gets a ledger-owned ``sig`` field::

    sig = HMAC-SHA256(signing_key, hash.encode("ascii")).hexdigest()

(``sig`` is computed over the entry ``hash`` and is itself excluded
from that hash, so signed and unsigned records hash identically.)
The key is never written to the ledger, logs, ``repr``, or error
messages; keep it outside the repo/file (secret store or env), at
least 32 random bytes recommended. Whoever holds the key *is* the
boss as far as the ledger can tell -- protect it like one.

With a key set, :meth:`Ledger.verify` and :meth:`Ledger.count_passed`
require a valid ``sig`` on every *boss verdict entry*: a boss entry
(see counting rule below) whose verdict is PASS / PASS-WITH-NOTES /
REWORK / REJECT / BLOCKED, or a boss CORRECTION carrying
``corrected_verdict``. An unsigned or wrongly signed boss verdict
(forged append, stripped/altered ``sig``, wrong key) is reported by
``verify`` (``ok=False``, ``first_bad_seq`` set, signature error) and
is *excluded* by ``count_passed`` -- it neither counts a task nor
un-counts one, so a forged REJECT/correction cannot erase a real
PASS either. Chain tampering (hash mismatch etc.) still makes
``count_passed`` raise, signed or not. Non-boss entries and boss
notes without a verdict need no signature to verify, though appends
made with a key sign them anyway.

Signing limits, honestly: opening a signed ledger *without* the key
cannot check signatures (behaviour is then exactly the unsigned
behaviour above); enabling a key on a pre-existing unsigned ledger
makes its old boss verdicts fail verification and stop counting --
they cannot be authenticated after the fact, so sign from genesis
or accept that. Key rotation is not supported: changing the key
invalidates earlier signatures. A forged entry does not block the
boss from appending further signed entries (no attacker DoS);
``verify`` keeps reporting it and ``count_passed`` keeps excluding
it. Tail deletion still needs the checkpoint hashes above.

Counting rule ("No check, no count")
------------------------------------
:meth:`Ledger.count_passed` counts *unique task_ids* whose latest
boss verdict is PASS or PASS-WITH-NOTES. A verdict is a boss verdict
only when the entry says so explicitly: ``actor`` / ``decided_by`` /
``checked_by`` / ``verdict_by`` equal to ``"boss"``, or
``boss_checked`` is true, with no contradictory non-boss actor field.
A worker marking its own task PASS never counts. REWORK / REJECT /
BLOCKED never count. Counting first verifies the chain and refuses
(raises) on a tampered ledger, so an edited file cannot inflate the
headline number.

Corrections
-----------
History is never edited. A wrong entry is fixed by appending a new
CORRECTION entry that references the original ``seq``
(:meth:`Ledger.append_correction`). A boss correction carrying
``corrected_verdict`` changes the count in public: e.g. correcting a
PASS to REJECT un-counts that task; correcting to PASS counts it.
A correction without ``corrected_verdict`` is a note and changes
nothing.

Concurrency: single-writer by design (only the boss writes the
ledger). Appends are serialized with a thread lock and, where
available, an OS file lock; each append re-reads and re-verifies the
existing chain first and refuses to extend a broken one. That is
O(n) per append -- trivial at this project's scale (600 tasks), and
worth it for the guarantee.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Mapping, Optional, Union

try:  # POSIX file locking; absent on some platforms, hence best-effort.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

__all__ = [
    "GENESIS_HASH",
    "LEDGER_VERSION",
    "PASS_VERDICTS",
    "RESERVED_KEYS",
    "Ledger",
    "LedgerError",
    "VerifyResult",
    "canonical_json",
    "compute_hash",
    "count_passed_entries",
]

LEDGER_VERSION = 1
GENESIS_HASH = "0" * 64
PASS_VERDICTS = frozenset({"PASS", "PASS-WITH-NOTES"})
NON_PASS_VERDICTS = frozenset({"REWORK", "REJECT", "BLOCKED"})
RESERVED_KEYS = frozenset(
    {"seq", "ts", "timestamp", "ledger_version", "prev_hash", "hash", "sig"}
)
_BOSS_ACTOR_KEYS = ("actor", "decided_by", "checked_by", "verdict_by")
_HEX = frozenset("0123456789abcdef")


class LedgerError(ValueError):
    """Raised for invalid entries and for corrupt/tampered ledgers."""


@dataclass(frozen=True)
class VerifyResult:
    """Outcome of :meth:`Ledger.verify`.

    ``entries`` is the number of entries verified good (the total,
    when ``ok``). ``head_hash`` is the hash of the last verified
    entry, or :data:`GENESIS_HASH` for an empty ledger -- record it
    as an external checkpoint. ``first_bad_seq`` is the ``seq`` of
    the first entry that failed a check, or ``None`` when the failure
    is not tied to one entry (e.g. a checkpoint mismatch).
    """

    ok: bool
    entries: int
    head_hash: str
    errors: tuple[str, ...] = ()
    first_bad_seq: Optional[int] = None

    def __bool__(self) -> bool:
        return self.ok


def canonical_json(obj: Any) -> str:
    """Canonical JSON string: sorted keys, compact, unescaped Unicode."""
    return json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def compute_hash(record: Mapping[str, Any]) -> str:
    """SHA-256 hex digest over the canonical JSON of ``record``.

    ``hash`` and ``sig`` keys, if present, are excluded -- so this
    works both for a record being built and for re-checking a stored
    record, and signed/unsigned records hash identically (``sig`` is
    an HMAC *over* the hash, so it cannot be inside it).
    """
    body = {k: v for k, v in record.items() if k not in ("hash", "sig")}
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def _validate_value(value: Any, where: str) -> None:
    """Reject anything that cannot round-trip through JSON exactly."""
    if value is None or isinstance(value, (str, bool)):
        return
    if isinstance(value, int):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise LedgerError(f"{where}: non-finite float {value!r} not allowed")
        return
    if isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            _validate_value(item, f"{where}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise LedgerError(
                    f"{where}: JSON object keys must be strings, got {key!r}"
                )
            _validate_value(item, f"{where}.{key}")
        return
    raise LedgerError(
        f"{where}: unsupported type {type(value).__name__}; "
        "ledger entries must be plain JSON data"
    )


def _normalize_verdict(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return value.strip().upper().replace("_", "-").replace(" ", "-")


def _is_boss_entry(entry: Mapping[str, Any]) -> bool:
    actors = [entry[k] for k in _BOSS_ACTOR_KEYS if k in entry]
    normalized = [
        a.strip().lower() if isinstance(a, str) else None for a in actors
    ]
    if normalized:
        # Any explicit non-boss actor disqualifies the entry, even if
        # another field claims boss_checked -- claims must not conflict.
        return all(a == "boss" for a in normalized)
    return entry.get("boss_checked") is True


def _validate_signing_key(
    signing_key: Optional[Union[bytes, bytearray, memoryview]],
) -> Optional[bytes]:
    """Return the key as immutable ``bytes`` (a copy), or None.

    The key value is never included in any error message.
    """
    if signing_key is None:
        return None
    if isinstance(signing_key, (bytearray, memoryview)):
        signing_key = bytes(signing_key)
    if not isinstance(signing_key, bytes):
        raise LedgerError(
            "signing_key must be bytes or None, "
            f"got {type(signing_key).__name__}"
        )
    if not signing_key:
        raise LedgerError("signing_key must not be empty")
    return signing_key


def _compute_sig(signing_key: bytes, hash_hex: str) -> str:
    """HMAC-SHA256 hex digest over the entry hash (ASCII hex text)."""
    return hmac.new(
        signing_key, hash_hex.encode("ascii"), hashlib.sha256
    ).hexdigest()


def _has_valid_sig(entry: Mapping[str, Any], signing_key: bytes) -> bool:
    sig = entry.get("sig")
    digest = entry.get("hash")
    if not isinstance(sig, str) or not isinstance(digest, str):
        return False
    try:
        expected = _compute_sig(signing_key, digest)
    except (UnicodeEncodeError, ValueError):
        return False
    return hmac.compare_digest(sig, expected)


def _is_boss_verdict_entry(entry: Mapping[str, Any]) -> bool:
    """True for boss entries that can change count_passed().

    These are the entries that must carry a valid ``sig`` when a
    signing key is set: boss PASS/REWORK/... verdicts and boss
    corrections carrying a ``corrected_verdict``.
    """
    if not _is_boss_entry(entry):
        return False
    verdict = _normalize_verdict(entry.get("verdict"))
    if verdict in PASS_VERDICTS or verdict in NON_PASS_VERDICTS:
        return True
    return verdict == "CORRECTION" and entry.get("corrected_verdict") is not None


def _task_key(entry: Mapping[str, Any]) -> Optional[str]:
    task_id = entry.get("task_id")
    if isinstance(task_id, bool) or not isinstance(task_id, (str, int)):
        return None
    key = str(task_id).strip()
    return key or None


def count_passed_entries(
    entries: Iterable[Mapping[str, Any]],
    *,
    signing_key: Optional[Union[bytes, bytearray, memoryview]] = None,
) -> int:
    """Count boss-passed unique task_ids in already-parsed entries.

    Pure function over entries in ledger order; the latest boss
    verdict per task decides. Prefer :meth:`Ledger.count_passed`,
    which verifies the hash chain before counting.

    With ``signing_key`` set, boss verdict entries without a valid
    ``sig`` are ignored entirely (they neither count nor un-count a
    task). Without a key, signatures are not checked at all.
    """
    sign_key = _validate_signing_key(signing_key)
    entries = list(entries)
    by_seq = {
        e["seq"]: e
        for e in entries
        if isinstance(e.get("seq"), int) and not isinstance(e.get("seq"), bool)
    }
    passed: set[str] = set()
    for entry in entries:
        if not _is_boss_entry(entry):
            continue
        if (
            sign_key is not None
            and _is_boss_verdict_entry(entry)
            and not _has_valid_sig(entry, sign_key)
        ):
            continue  # unsigned/forged boss verdict: never counts
        verdict = _normalize_verdict(entry.get("verdict"))
        if verdict == "CORRECTION":
            corrected = _normalize_verdict(entry.get("corrected_verdict"))
            if corrected is None:
                continue  # note-only correction: count unchanged
            key = _task_key(entry)
            if key is None:
                original = by_seq.get(entry.get("corrects_seq"))  # type: ignore[arg-type]
                if original is not None:
                    key = _task_key(original)
            if key is None:
                continue
            if corrected in PASS_VERDICTS:
                passed.add(key)
            else:
                passed.discard(key)
            continue
        key = _task_key(entry)
        if key is None or verdict is None:
            continue
        if verdict in PASS_VERDICTS:
            passed.add(key)
        elif verdict in NON_PASS_VERDICTS:
            passed.discard(key)
    return len(passed)


class _ParseError(LedgerError):
    def __init__(self, line_no: int, message: str) -> None:
        super().__init__(f"line {line_no}: {message}")
        self.line_no = line_no


def _parse_line(raw: bytes, line_no: int) -> dict[str, Any]:
    if not raw.strip():
        raise _ParseError(line_no, "blank line in ledger")
    try:
        text = raw.decode("utf-8")  # strict: invalid UTF-8 is corruption
    except UnicodeDecodeError as exc:
        raise _ParseError(line_no, f"invalid UTF-8 ({exc})") from exc

    def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise _ParseError(line_no, f"duplicate key {key!r}")
            obj[key] = value
        return obj

    try:
        parsed = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except _ParseError:
        raise
    except json.JSONDecodeError as exc:
        raise _ParseError(line_no, f"invalid JSON ({exc})") from exc
    if not isinstance(parsed, dict):
        raise _ParseError(line_no, "ledger entry is not a JSON object")
    return parsed


def _split_lines(data: bytes) -> tuple[list[bytes], bool]:
    """Return (lines, truncated). A missing final newline means the
    last write was cut short -- our appends always terminate lines."""
    if not data:
        return [], False
    truncated = not data.endswith(b"\n")
    body = data if truncated else data[:-1]
    return body.split(b"\n"), truncated


def _parse_all(data: bytes) -> list[dict[str, Any]]:
    lines, truncated = _split_lines(data)
    entries = [_parse_line(raw, i + 1) for i, raw in enumerate(lines)]
    if truncated:
        raise _ParseError(
            len(lines), "last line has no trailing newline (truncated write?)"
        )
    return entries


def _check_entry(
    entry: Mapping[str, Any],
    expected_seq: int,
    expected_prev: str,
    signing_key: Optional[bytes] = None,
) -> Optional[str]:
    """Return an error message if ``entry`` breaks the chain, else None."""
    missing = [k for k in ("seq", "ts", "timestamp", "ledger_version",
                           "prev_hash", "hash") if k not in entry]
    if missing:
        return f"missing ledger field(s): {', '.join(missing)}"
    if entry["ledger_version"] != LEDGER_VERSION or isinstance(
        entry["ledger_version"], bool
    ):
        return f"unsupported ledger_version {entry['ledger_version']!r}"
    seq = entry["seq"]
    if not isinstance(seq, int) or isinstance(seq, bool):
        return f"seq is not an integer: {seq!r}"
    if seq != expected_seq:
        return (
            f"seq out of order: expected {expected_seq}, found {seq} "
            "(entry deleted, inserted, or reordered)"
        )
    if entry["prev_hash"] != expected_prev:
        return "prev_hash does not match previous entry's hash"
    digest = entry["hash"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(c not in _HEX for c in digest)
    ):
        return f"hash is not a SHA-256 hex digest: {digest!r}"
    if entry["ts"] != entry["timestamp"]:
        return "ts and timestamp disagree"
    ts = entry["ts"]
    if not isinstance(ts, str):
        return f"ts is not a string: {ts!r}"
    try:
        parsed_ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return f"ts is not ISO 8601: {ts!r}"
    if parsed_ts.tzinfo is None or parsed_ts.utcoffset() != timezone.utc.utcoffset(None):
        return f"ts is not in UTC: {ts!r}"
    if compute_hash(entry) != digest:
        return "hash mismatch: entry content was altered after append"
    if (
        signing_key is not None
        and _is_boss_verdict_entry(entry)
        and not _has_valid_sig(entry, signing_key)
    ):
        kind = "missing" if "sig" not in entry else "invalid"
        return (
            f"{kind} boss signature (sig): unsigned/forged boss "
            "verdict does not count"
        )
    return None


def _verify_bytes(
    data: bytes,
    expected_head_hash: Optional[str],
    expected_count: Optional[int],
    signing_key: Optional[bytes] = None,
) -> VerifyResult:
    lines, truncated = _split_lines(data)
    prev_hash = GENESIS_HASH
    verified = 0
    for i, raw in enumerate(lines):
        expected_seq = i + 1
        try:
            entry = _parse_line(raw, expected_seq)
        except _ParseError as exc:
            return VerifyResult(
                ok=False,
                entries=verified,
                head_hash=prev_hash,
                errors=(str(exc),),
                first_bad_seq=expected_seq,
            )
        problem = _check_entry(entry, expected_seq, prev_hash, signing_key)
        if problem is not None:
            seq = entry.get("seq")
            return VerifyResult(
                ok=False,
                entries=verified,
                head_hash=prev_hash,
                errors=(f"seq {expected_seq}: {problem}",),
                first_bad_seq=seq if isinstance(seq, int) else expected_seq,
            )
        prev_hash = entry["hash"]
        verified += 1
    errors: list[str] = []
    first_bad: Optional[int] = None
    if truncated:
        errors.append(
            "last line has no trailing newline (truncated write or edit)"
        )
        first_bad = verified or None
    if expected_count is not None and expected_count != verified:
        errors.append(
            f"entry count {verified} != checkpoint count {expected_count} "
            "(tail entries deleted, or file replaced)"
        )
    if expected_head_hash is not None and expected_head_hash != prev_hash:
        errors.append(
            "head hash does not match checkpoint "
            "(history rewritten or tail entries deleted)"
        )
    return VerifyResult(
        ok=not errors,
        entries=verified,
        head_hash=prev_hash,
        errors=tuple(errors),
        first_bad_seq=first_bad,
    )


class Ledger:
    """An append-only hash-chained JSONL ledger at ``path``.

    The file (and parent directories) are created on first append.
    A missing or empty file is a valid empty ledger. ``clock`` is
    injectable for deterministic tests; it must return a datetime
    (aware values are converted to UTC, naive values are taken as
    already-UTC).

    ``signing_key`` (bytes, or None for unsigned mode) enables the
    optional HMAC boss authentication described in the module
    docstring. It is kept only in memory -- never written to the
    ledger, logs, ``repr``, or error messages.
    """

    def __init__(
        self,
        path: Union[str, os.PathLike[str]],
        *,
        clock: Optional[Callable[[], datetime]] = None,
        signing_key: Optional[Union[bytes, bytearray, memoryview]] = None,
    ) -> None:
        self.path = Path(path)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._signing_key = _validate_signing_key(signing_key)
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f"Ledger({str(self.path)!r})"

    # -- reading -----------------------------------------------------

    def _read_raw(self) -> bytes:
        try:
            fd = os.open(self.path, os.O_RDONLY)
        except FileNotFoundError:
            return b""
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_SH)
            chunks = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            os.close(fd)  # closing releases the flock

    def read_all(self) -> list[dict[str, Any]]:
        """All entries in ledger order. Raises LedgerError if the file
        is corrupt (bad UTF-8/JSON, blank or truncated lines). Does
        not check the hash chain -- call :meth:`verify` for that."""
        with self._lock:
            return _parse_all(self._read_raw())

    def __iter__(self) -> Iterator[dict[str, Any]]:
        return iter(self.read_all())

    def __len__(self) -> int:
        return len(self.read_all())

    def head_hash(self) -> str:
        """Hash of the latest entry, or GENESIS_HASH when empty.
        Record this outside the file as a tamper checkpoint."""
        entries = self.read_all()
        if not entries:
            return GENESIS_HASH
        digest = entries[-1].get("hash")
        if not isinstance(digest, str):
            raise LedgerError("last entry has no hash; ledger is corrupt")
        return digest

    def verify(
        self,
        *,
        expected_head_hash: Optional[str] = None,
        expected_count: Optional[int] = None,
    ) -> VerifyResult:
        """Recompute the whole chain and report the first break.

        Detects edited, inserted, reordered, and mid-file-deleted
        entries. Pass checkpoint values recorded earlier to also
        detect tail deletion and whole-file rewrites. With a signing
        key set, also reports the first boss verdict entry whose
        ``sig`` is missing or invalid (unsigned/forged boss verdict).
        """
        with self._lock:
            return _verify_bytes(
                self._read_raw(),
                expected_head_hash,
                expected_count,
                self._signing_key,
            )

    def count_passed(self) -> int:
        """Boss-passed unique task_ids (see module docstring).

        Verifies the hash chain first and raises LedgerError on
        tampering: an edited ledger must never produce a headline
        number. With a signing key set, boss verdict entries without
        a valid ``sig`` are excluded from the count instead of
        raising (a forged append must not inflate the number, nor
        hide the real one; :meth:`verify` reports it).
        """
        with self._lock:
            data = self._read_raw()
            # Chain integrity only here; signature failures are
            # handled by exclusion in count_passed_entries below.
            result = _verify_bytes(data, None, None)
            if not result.ok:
                raise LedgerError(
                    "refusing to count a tampered ledger: "
                    + "; ".join(result.errors)
                )
            return count_passed_entries(
                _parse_all(data), signing_key=self._signing_key
            )

    # -- writing -----------------------------------------------------

    def _now_iso(self) -> str:
        now = self._clock()
        if not isinstance(now, datetime):
            raise LedgerError(f"clock returned non-datetime {now!r}")
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc).isoformat(timespec="seconds")

    def append(self, entry: Mapping[str, Any]) -> dict[str, Any]:
        """Append ``entry`` and return the stored record (with seq,
        UTC timestamp, prev_hash, and hash added).

        The caller's dict is not mutated. History is never edited:
        this only ever appends one line, and it refuses to extend a
        ledger whose existing hash chain does not verify. (A forged
        unsigned boss verdict already in the file does not block
        appending -- verify() keeps reporting it and count_passed()
        keeps excluding it, so it cannot DoS the boss.) With a
        signing key set, the stored record also carries ``sig``.
        """
        if not isinstance(entry, Mapping):
            raise LedgerError(
                f"entry must be a dict, got {type(entry).__name__}"
            )
        if not entry:
            raise LedgerError("entry must not be empty")
        reserved = RESERVED_KEYS.intersection(entry)
        if reserved:
            raise LedgerError(
                "entry may not set ledger-owned field(s): "
                + ", ".join(sorted(reserved))
            )
        _validate_value(dict(entry), "entry")
        # Normalize through JSON so tuples become lists etc. and the
        # returned record is exactly what read_all() will return.
        caller_fields = json.loads(canonical_json(dict(entry)))

        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o644)
            try:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                os.lseek(fd, 0, os.SEEK_SET)
                chunks = []
                while True:
                    chunk = os.read(fd, 65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                existing = b"".join(chunks)
                # Chain check only (no signature check): see docstring.
                check = _verify_bytes(existing, None, None)
                if not check.ok:
                    raise LedgerError(
                        "refusing to append to a tampered ledger: "
                        + "; ".join(check.errors)
                    )
                ts = self._now_iso()
                record: dict[str, Any] = {
                    **caller_fields,
                    "seq": check.entries + 1,
                    "ts": ts,
                    "timestamp": ts,
                    "ledger_version": LEDGER_VERSION,
                    "prev_hash": check.head_hash,
                }
                record["hash"] = compute_hash(record)
                if self._signing_key is not None:
                    record["sig"] = _compute_sig(
                        self._signing_key, record["hash"]
                    )
                line = (canonical_json(record) + "\n").encode("utf-8")
                # O_APPEND: the write lands at end-of-file atomically
                # with respect to other appenders.
                written = 0
                while written < len(line):
                    written += os.write(fd, line[written:])
                os.fsync(fd)
            finally:
                os.close(fd)
            return json.loads(canonical_json(record))

    def append_correction(
        self,
        corrects_seq: int,
        reason: str,
        *,
        corrected_verdict: Optional[str] = None,
        task_id: Optional[Union[str, int]] = None,
        actor: str = "boss",
        **extra: Any,
    ) -> dict[str, Any]:
        """Append a CORRECTION entry referencing an earlier ``seq``.

        The original entry stays untouched. With ``corrected_verdict``
        (and boss actor) the correction changes count_passed(); without
        it, the correction is a public note only.
        """
        if not isinstance(corrects_seq, int) or isinstance(corrects_seq, bool):
            raise LedgerError(f"corrects_seq must be an int, got {corrects_seq!r}")
        if not isinstance(reason, str) or not reason.strip():
            raise LedgerError("correction reason must be a non-empty string")
        forbidden = {"kind", "verdict", "corrects_seq", "reason", "actor",
                      "corrected_verdict", "task_id", "sig"} & set(extra)
        if forbidden:
            raise LedgerError(
                "correction extra field(s) clash with core fields: "
                + ", ".join(sorted(forbidden))
            )
        normalized = None
        if corrected_verdict is not None:
            normalized = _normalize_verdict(corrected_verdict)
            if normalized not in PASS_VERDICTS | NON_PASS_VERDICTS:
                raise LedgerError(
                    f"corrected_verdict must be one of "
                    f"{sorted(PASS_VERDICTS | NON_PASS_VERDICTS)}, "
                    f"got {corrected_verdict!r}"
                )
        entries = self.read_all()
        if not 1 <= corrects_seq <= len(entries):
            raise LedgerError(
                f"corrects_seq {corrects_seq} does not exist "
                f"(ledger has {len(entries)} entries)"
            )
        entry: dict[str, Any] = {
            "kind": "correction",
            "verdict": "CORRECTION",
            "corrects_seq": corrects_seq,
            "reason": reason,
            "actor": actor,
            **extra,
        }
        if normalized is not None:
            entry["corrected_verdict"] = normalized
        if task_id is not None:
            entry["task_id"] = task_id
        elif "task_id" in entries[corrects_seq - 1]:
            entry["task_id"] = entries[corrects_seq - 1]["task_id"]
        return self.append(entry)
