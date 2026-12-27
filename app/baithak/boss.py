# SPDX-License-Identifier: MIT
"""Boss loop for BaithakOS (Wave 3, Task 17/600).

The boss is the only part of BaithakOS allowed to decide PASS / REWORK /
REJECT and the only part allowed to merge artefacts into the output tree
(wave1/02-architecture.md section 4). Workers submit; the boss checks the
raw artefacts itself and never trusts a worker self-report -- a worker
claiming "passed" while its Hindi word counter returns 0 for Devanagari
is exactly the seeded fault this loop exists to catch.

Loop, per goal:

1. INTAKE   goal text + task contracts. Every contract is validated with
            :func:`baithak.contracts.validate_contract` before any worker
            runs. An invalid contract is escalated, never run.
2. WAVES    pilot-first: the first task runs ALONE as the pilot wave.
            Siblings unlock only if the pilot passes; if the pilot
            escalates, the rest are blocked (ledgered, not run). Later
            waves are chunks of ``wave_size``; a task escalating in a
            later wave parks that branch and the next wave still runs.
            Execution inside a wave is sequential by default. With
            ``parallel_workers > 1`` worker execution and gate checking
            run in a thread pool per attempt round, but boss verdicts,
            merges, and ledger logging still happen sequentially in
            contract order, so merge order and ledger order stay
            deterministic and gates are unchanged. The pilot always
            runs alone.
3. RUN      each attempt gets a fresh :class:`baithak.jail.TaskJail`
            under ``work_dir/<run_id>/<task_id>/attempt-<n>`` and the
            declared outputs only. Worker crashes, timeouts and
            malformed results are findings, not exceptions.
4. CHECK    boss-side, on the bytes actually in the jail: declared
            outputs present and non-empty, no undeclared files, no
            symlinks, UTF-8 text, deterministic gates
            (:func:`baithak.gates.run_gates` -- required sections,
            placeholders, secrets, Hindi integrity, claims vs ledger),
            Python syntax for ``.py`` artefacts, claimed artefact hashes
            vs boss-computed hashes, claimed cost vs contract budget, and
            an optional boss-supplied test command. Artefacts are
            re-hashed after the test command: code that rewrites its own
            artefacts while being tested is rejected, and only the exact
            checked bytes can merge.
5. DECIDE   PASS (merge, then ledger the PASS), REWORK / REJECT (retry
            with structured feedback), or -- after ``max_rework`` retries
            (default 2, so 3 attempts total) -- ESCALATE. Escalation is a
            first-class outcome: the task is parked for a human, nothing
            merges, and the loop never silently accepts.
6. MERGE    only PASS artefacts, only the checked bytes, all-or-nothing
            precheck: an existing output file with different content is
            a merge conflict (REJECT, retry, escalate) -- the boss never
            force-overwrites. Identical content already present merges
            idempotently.

Every event is appended to the ledger with the boss marker
(``actor="boss"``, ``boss_checked=True``) before the loop moves on, so
``Ledger.count_passed()`` counts exactly the tasks this loop merged.
A PASS verdict is ledgered only after the merge succeeds.

Ledger signing (boss authentication): the boss signs its ledger by
default. A new ledger gets a signing key file beside it
(``.baithak-signing-key``: 32 random bytes as hex, mode 0600, listed
in the sibling ``.gitignore``; the key itself is never ledgered,
logged, or returned) and every boss entry carries the ledger's HMAC
``sig``, so an unsigned forged ``actor="boss"`` PASS appended by a
worker is excluded by ``boss.ledger.count_passed()`` and reported by
``boss.ledger.verify()``. Count/verify through ``boss.ledger`` (or
:func:`open_boss_ledger`): a bare unsigned ``Ledger(path)`` cannot
check signatures. A pre-existing non-empty *unsigned* ledger (old
demo projects) stays unsigned -- signing it now would make its old
verdicts unverifiable -- and the boss says so via
``boss.ledger_signing == "legacy-unsigned"`` and
``boss.signing_warning`` instead of pretending. A ledger whose
entries carry signatures but whose key file is missing is refused
outright: silently downgrading to unsigned would let key deletion
re-open the forged-PASS hole. Honest limit: whoever can read the key
file *is* the boss to the ledger; a worker with arbitrary same-user
filesystem access could steal it (the jail is not an OS sandbox).

Secret-shaped strings (the gates patterns) are redacted from ALL
worker-/caller-controlled text -- worker error/crash text, submission
metadata, test-command output, filenames/claimed paths, goal and task
title -- before it reaches the ledger, feedback, or the returned
result; the matched value is never echoed. A claimed ``cost_inr`` must
be a finite, non-negative, non-bool number: NaN/inf claims reject
(NaN comparisons are False, so they would otherwise slip the budget
check and merge).

Task format
-----------
Each task is a contract dict (see ``baithak.contracts``) plus boss
fields, or ``{"contract": {...}, ...boss fields...}``:

    outputs            list[str] declared artefact paths. If omitted,
                       derived from path-like ``scope_in`` entries that
                       name files (have a suffix).
    required_sections  list[str] applied to .md/.txt/.rst artefacts
                       (or to all artefacts combined when there is no
                       document artefact), or dict {path: [sections]}.
    test_command       list[str] argv, run with ``shell=False`` and
                       cwd = attempt jail; ``"{python}"`` expands to
                       ``sys.executable``. A plain string is refused:
                       no shell strings, ever.
    claims             dict of claimed numbers for the claims gate.
    ledger_numbers     dict of ledger numbers to check claims / claim
                       text against.
    gate_allowlist     list[str] boss-controlled gate allowlist.

Worker protocol
---------------
``worker_factory(task, attempt, feedback)`` returns a worker: an object
with ``run(task, jail, timeout_s=...) -> dict`` (e.g.
:class:`baithak.workers.MockWorker`) or a plain callable
``fn(task, jail) -> dict``. ``feedback`` is ``None`` on attempt 1 and a
structured dict (verdict, findings, reasons, previous artefact hashes,
instruction) on retries; the same feedback is also in
``task["feedback"]``. The default factory is ``MockWorker("pass")`` --
offline, deterministic, Rs 0.

Honest limits: the test command runs worker code with the boss's
permissions (scrubbed environment, timeout, no shell -- but not an OS
sandbox; see ``baithak.jail``). Only boss-supplied commands run, never a
command string taken from worker output. Binary artefacts are rejected:
gates check text, and pretending otherwise would be a fake PASS.

Stdlib only. Nothing here publishes, pushes, or spends.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
import math
import os
import re
import secrets
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Mapping, Optional, Sequence, Union

from .contracts import validate_contract
from .gates import PASS, REJECT, REWORK, run_gates

try:  # Reuse the gates secret shapes so redaction tracks the scanner.
    from .gates import (
        _GENERIC_SECRET_RE,
        _SAFE_VALUE_PREFIXES,
        _SECRET_PATTERNS,
    )
except ImportError:  # pragma: no cover - gates renamed its privates
    _SECRET_PATTERNS = [
        ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
        ("github_token", re.compile(
            r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"
            r"|\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
        ("openai_style_key", re.compile(r"\bsk-(proj-)?[A-Za-z0-9_-]{20,}\b")),
        ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
        ("private_key_block", re.compile(
            r"-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
        ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}"
                           r"\.[A-Za-z0-9_-]{10,}\b")),
        ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}\b")),
    ]
    _GENERIC_SECRET_RE = re.compile(
        r"(?i)\b(api[_-]?key|secret|password|passwd|access[_-]?token|"
        r"auth[_-]?token)\s*[:=]\s*['\"]?([^\s'\"]{8,})"
    )
    _SAFE_VALUE_PREFIXES = (
        "example", "your-", "your_", "redacted", "***", "<", "${", "{{",
        "{", "os.environ", "environ", "none", "null", "placeholder",
        "changeme", "xxxx", "test-", "fake-", "dummy",
    )
from .jail import JailError, TaskJail, validate_declared_outputs
from .ledger import Ledger
from .workers import MockWorker

__all__ = [
    "Boss",
    "BossError",
    "ESCALATED",
    "BLOCKED",
    "SIGNING_KEY_FILENAME",
    "load_or_create_signing_key",
    "open_boss_ledger",
    "run_boss_loop",
    "signing_key_path",
]

ESCALATED = "ESCALATED"
BLOCKED = "BLOCKED"

# Signing key file beside the ledger (i.e. in the project folder).
# The name is gitignored (see _ensure_gitignored); the key value is
# never ledgered, logged, or returned in results/feedback.
SIGNING_KEY_FILENAME = ".baithak-signing-key"
_SIGNING_KEY_BYTES = 32

_DOC_SUFFIXES = (".md", ".markdown", ".txt", ".rst")
_MAX_FEEDBACK_CHARS = 2000
_MAX_FINDINGS_PER_CHECK = 20
# Boss-supplied checking inputs carried alongside the contract.
_BOSS_EXTRA_FIELDS = frozenset({
    "outputs", "required_sections", "test_command", "claims",
    "ledger_numbers", "gate_allowlist",
})


class BossError(ValueError):
    """Raised for boss misuse (bad goal, bad loop configuration).

    Worker failures never raise this -- they become findings, retries,
    and finally escalation.
    """


_REDACTED = "[REDACTED]"


def _redact(text):
    """Replace secret-shaped substrings; never echo the matched value.

    Worker-controlled text reaches the ledger, feedback, and the result
    through many channels -- error/crash text, submission metadata
    (provider/scenario/claimed status), test-command output, filenames
    and claimed paths, even the goal/title. The gates already refuse to
    echo a secret found in an artefact; this applies the same shapes to
    every other channel before anything is ledgered or returned.
    """
    if not isinstance(text, str):
        return text
    out = text
    for _code, pattern in _SECRET_PATTERNS:
        out = pattern.sub(_REDACTED, out)

    def _generic_repl(match):
        value = match.group(2)
        if value.casefold().startswith(_SAFE_VALUE_PREFIXES) \
                or value == _REDACTED:
            return match.group(0)
        prefix = match.group(0)[:match.start(2) - match.start(0)]
        return prefix + _REDACTED

    return _GENERIC_SECRET_RE.sub(_generic_repl, out)


def _redact_value(value):
    """Deep-redact every string (keys included) in a plain-data value."""
    if isinstance(value, str):
        return _redact(value)
    if isinstance(value, (list, tuple)):
        return [_redact_value(v) for v in value]
    if isinstance(value, Mapping):
        return {_redact(str(k)): _redact_value(v)
                for k, v in value.items()}
    return value


def _finding(check, severity, code, message, path=None, line=None):
    return {
        "check": _redact(check),
        "severity": _redact(severity),
        "code": _redact(code),
        "message": _redact(message),
        "path": _redact(path),
        "line": line,
    }


def _truncate(text, limit=_MAX_FEEDBACK_CHARS):
    # Redact before truncating so a secret cannot survive in pieces.
    text = _redact(str(text))
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def _is_path_like(value):
    """True for scope entries that look like a file/dir path, not prose."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or any(ch.isspace() for ch in text):
        return False
    return "/" in text or bool(PurePosixPath(text).suffix)


def _verdict_of(findings):
    if any(f["severity"] == "reject" for f in findings):
        return REJECT
    if findings:
        return REWORK
    return PASS


def _json_safe(value):
    """Best-effort plain-JSON copy for ledger/feedback payloads."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else str(value)
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


def _valid_cost(value):
    """A claimed cost the boss can check: a real, finite, >= 0 number.

    NaN/inf must be rejected explicitly -- NaN comparisons are all
    False, so ``cost < 0`` and ``cost > budget`` both pass for NaN and
    the task would merge with an uncheckable spend claim. Bool is not
    a cost either (``True`` is not Rs 1).
    """
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool) \
        and math.isfinite(value) and value >= 0


# ----------------------------------------------------------------------
# Ledger signing key: create/load beside the ledger, never disclose.
# baithak.cli carries the same filename/format (it must sign demo gate
# verdicts even when baithak.boss is absent); tests pin both sides.
# ----------------------------------------------------------------------

def signing_key_path(ledger_path):
    """Where the boss signing key lives for ``ledger_path``."""
    return Path(ledger_path).parent / SIGNING_KEY_FILENAME


def _ensure_gitignored(directory):
    """List the key filename in ``directory/.gitignore`` (best effort).

    A symlinked .gitignore is never followed. Failure here does not
    undo a created key, so it is not fatal; the 0600 mode and the
    documented never-commit rule still apply.
    """
    gitignore = Path(directory) / ".gitignore"
    try:
        if gitignore.is_symlink():
            return
        existing = gitignore.read_text(encoding="utf-8") \
            if gitignore.is_file() else ""
        if SIGNING_KEY_FILENAME in {
                line.strip() for line in existing.splitlines()}:
            return
        prefix = "" if not existing or existing.endswith("\n") else "\n"
        with open(gitignore, "a", encoding="utf-8") as handle:
            handle.write(
                f"{prefix}# BaithakOS boss signing key: private, "
                f"never commit or share\n{SIGNING_KEY_FILENAME}\n")
    except OSError:
        pass


def _load_signing_key(key_path):
    """Read+validate a key file. Errors never echo the file content."""
    try:
        text = Path(key_path).read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise BossError(
            f"signing key file {key_path} padh nahi paya / could not "
            f"read signing key file: {exc.strerror or exc}") from exc
    try:
        key = bytes.fromhex(text)
    except ValueError:
        key = b""
    if len(key) < _SIGNING_KEY_BYTES:
        raise BossError(
            f"signing key file {key_path} galat hai (kam se kam "
            f"{_SIGNING_KEY_BYTES} bytes ka hex chahiye) / signing key "
            f"file is invalid (need hex for at least "
            f"{_SIGNING_KEY_BYTES} bytes); refusing to fall back to "
            "unsigned boss verdicts")
    try:  # tighten loose permissions on an existing key, best effort
        if os.name == "posix" and Path(key_path).stat().st_mode & 0o077:
            os.chmod(key_path, 0o600)
    except OSError:
        pass
    return key


def load_or_create_signing_key(ledger_path):
    """Load the boss signing key beside ``ledger_path``, creating it
    (32 random bytes as hex, mode 0600, gitignored) if absent.

    Callers decide *whether* signing may start: creating a key for a
    pre-existing unsigned ledger makes its old boss verdicts fail
    signature verification, so :class:`Boss` only calls this for a
    new/empty ledger or when a key already exists.
    """
    key_path = signing_key_path(ledger_path)
    if key_path.is_file():
        key = _load_signing_key(key_path)
        _ensure_gitignored(key_path.parent)
        return key
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(_SIGNING_KEY_BYTES)
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:  # another boss created it first: load theirs
        return _load_signing_key(key_path)
    except OSError as exc:
        raise BossError(
            f"signing key file {key_path} bana nahi paya / could not "
            f"create signing key file: {exc.strerror or exc}") from exc
    try:
        os.write(fd, (key.hex() + "\n").encode("ascii"))
        os.fsync(fd)
    finally:
        os.close(fd)
    _ensure_gitignored(key_path.parent)
    return key


def _ledger_state(ledger_path):
    """(non_empty, has_signatures) for an existing ledger file.

    Signature scan is best effort: malformed lines are the ledger's
    own verify() problem, not a reason to guess here.
    """
    path = Path(ledger_path)
    try:
        data = path.read_bytes()
    except OSError:
        return False, False
    if not data.strip():
        return False, False
    has_sig = False
    for line in data.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "sig" in entry:
            has_sig = True
            break
    return True, has_sig


_LEGACY_UNSIGNED_WARNING = (
    "purana unsigned ledger hai: boss verdicts par signature nahi "
    "hai, isliye forged boss PASS append pakda nahi jayega; naya "
    "project signed-from-genesis banta hai / legacy unsigned ledger: "
    "boss verdicts carry no signature, so a forged boss PASS append "
    "would not be detected; new projects are signed from genesis")


def _resolve_boss_ledger(ledger_path):
    """(Ledger, mode, warning) for the boss at ``ledger_path``.

    signed           key exists, or ledger is new/empty (key created
                     now, so signing covers genesis onwards)
    legacy-unsigned  non-empty unsigned ledger and no key: kept
                     unsigned with a warning, never silently
                     re-signed (old verdicts cannot be authenticated
                     after the fact)
    Raises BossError when entries carry signatures but the key file
    is missing/invalid -- fail closed, no unsigned downgrade.
    """
    path = Path(ledger_path)
    key_path = signing_key_path(path)
    non_empty, has_sig = _ledger_state(path)
    if key_path.is_file():
        return Ledger(path, signing_key=_load_signing_key(key_path)), \
            "signed", None
    if non_empty and has_sig:
        raise BossError(
            f"ledger {path} ke entries signed hain lekin signing key "
            f"file {key_path} nahi mili / ledger entries are signed "
            "but the signing key file is missing; boss verdicts "
            "cannot be authenticated and unsigned downgrade is "
            "refused (restore the key file, or start a new project)")
    if non_empty:
        return Ledger(path), "legacy-unsigned", _LEGACY_UNSIGNED_WARNING
    return Ledger(path, signing_key=load_or_create_signing_key(path)), \
        "signed", None


def open_boss_ledger(ledger_path):
    """The ledger the boss would use at ``ledger_path`` (signed for
    new/existing signed projects). Use this -- not a bare unsigned
    ``Ledger(path)`` -- to count/verify boss verdicts, so forged
    unsigned boss PASS appends are excluded/reported."""
    return _resolve_boss_ledger(ledger_path)[0]


class Boss:
    """The boss loop. One instance = one ledger + work/output trees.

    ``ledger`` is a path or a :class:`baithak.ledger.Ledger`. Either
    way the boss ensures its verdicts are signed (see module
    docstring): a path, or an unsigned Ledger for a new/signed
    project, is resolved through the signing key file beside the
    ledger, so ``boss.ledger`` may be a different object than the one
    passed in -- count/verify through ``boss.ledger``. A Ledger that
    already carries a signing key is kept as-is (caller's key, no
    key file created). A legacy unsigned ledger stays unsigned with
    ``ledger_signing == "legacy-unsigned"`` and a ``signing_warning``.
    """

    def __init__(
        self,
        ledger: Union[Ledger, str, os.PathLike],
        work_dir: Union[str, os.PathLike],
        output_dir: Union[str, os.PathLike],
        *,
        worker_factory: Optional[Callable] = None,
        max_rework: int = 2,
        wave_size: int = 4,
        timeout_s: float = 30.0,
        test_timeout_s: float = 60.0,
        default_test_command: Optional[Sequence[str]] = None,
        run_id: Optional[str] = None,
        parallel_workers: int = 1,
    ) -> None:
        if isinstance(max_rework, bool) or not isinstance(max_rework, int) \
                or max_rework < 0:
            raise BossError(f"max_rework must be an int >= 0, got {max_rework!r}")
        if isinstance(wave_size, bool) or not isinstance(wave_size, int) \
                or wave_size < 1:
            raise BossError(f"wave_size must be an int >= 1, got {wave_size!r}")
        if timeout_s <= 0 or test_timeout_s <= 0:
            raise BossError("timeout_s and test_timeout_s must be positive")
        if isinstance(parallel_workers, bool) or not isinstance(
                parallel_workers, int) or parallel_workers < 1:
            raise BossError(
                f"parallel_workers must be an int >= 1, got "
                f"{parallel_workers!r}")
        if isinstance(ledger, Ledger) and \
                getattr(ledger, "_signing_key", None) is not None:
            # Caller supplied an already-signed ledger: keep their key.
            self.ledger = ledger
            self.ledger_signing = "signed"
            self.signing_warning = None
        else:
            ledger_path = ledger.path if isinstance(ledger, Ledger) \
                else ledger
            resolved, mode, warning = _resolve_boss_ledger(ledger_path)
            # Legacy unsigned: keep the caller's object (same unsigned
            # view either way). Signed: the resolved signed ledger is
            # the only one whose count/verify can exclude forgeries.
            self.ledger = ledger if (
                isinstance(ledger, Ledger) and mode == "legacy-unsigned"
            ) else resolved
            self.ledger_signing = mode
            self.signing_warning = warning
        self.work_dir = Path(work_dir)
        self.output_dir = Path(output_dir)
        self.worker_factory = worker_factory
        self.max_rework = max_rework
        self.wave_size = wave_size
        self.timeout_s = float(timeout_s)
        self.test_timeout_s = float(test_timeout_s)
        self.default_test_command = default_test_command
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.parallel_workers = parallel_workers

    # -- ledger ---------------------------------------------------------

    def _log(self, event, **fields):
        entry = {
            "event": event,
            "type": event,
            "actor": "boss",
            "boss_checked": True,
            "run_id": self.run_id,
        }
        entry.update(_json_safe(fields))
        # Last line of defence: nothing secret-shaped reaches the
        # (public) ledger, whatever channel it arrived through.
        return self.ledger.append(_redact_value(entry))

    # -- intake / validation ---------------------------------------------

    def _prepare(self, raw_tasks):
        """Validate every contract up front; mark invalid tasks, run none."""
        prepared = []
        for index, raw in enumerate(raw_tasks):
            if isinstance(raw, Mapping) and isinstance(raw.get("contract"), Mapping):
                contract = dict(raw["contract"])
                extras = {k: v for k, v in raw.items() if k != "contract"}
            elif isinstance(raw, Mapping):
                contract = dict(raw)
                extras = dict(raw)
            else:
                contract, extras = {}, {}
            # Boss fields (test_command, outputs, ...) are boss-supplied
            # checking inputs, not contract text: validate the contract
            # without them so the flat and nested task shapes behave
            # identically. Unknown fields stay in and are still scanned.
            # Anything secret-shaped in a boss field is redacted by the
            # boss before ledger/feedback/result (e.g. test argv/output).
            validation = validate_contract({
                k: v for k, v in contract.items()
                if k not in _BOSS_EXTRA_FIELDS
            })
            errors = list(validation["errors"])
            if not isinstance(raw, Mapping):
                errors.append({
                    "field": "$", "code": "not_a_dict",
                    "message": f"task must be a dict, got {type(raw).__name__}",
                })

            task_id = contract.get("id") or contract.get("task_id")
            if not isinstance(task_id, str) or not task_id.strip():
                task_id = f"invalid-task-{index + 1}"
            title = contract.get("title")
            if not isinstance(title, str) or not title.strip():
                title = task_id

            outputs = extras.get("outputs")
            if outputs is None:
                scope_in = contract.get("scope_in")
                if isinstance(scope_in, (list, tuple)):
                    outputs = [
                        s.strip() for s in scope_in
                        if _is_path_like(s) and PurePosixPath(s.strip()).suffix
                    ] or None
            declared = None
            if outputs is None:
                errors.append({
                    "field": "outputs", "code": "missing",
                    "message": "task declares no outputs and none could be "
                               "derived from scope_in; boss cannot check "
                               "artefacts that were never declared",
                })
            else:
                try:
                    declared = validate_declared_outputs(outputs)
                except JailError as exc:
                    errors.append({
                        "field": "outputs", "code": "bad_outputs",
                        "message": str(exc),
                    })

            if declared is not None:
                errors.extend(self._scope_errors(contract, declared))

            prepared.append({
                "index": index,
                "contract": contract,
                "extras": extras,
                "task_id": task_id.strip(),
                "title": title.strip(),
                "outputs": declared,
                "validation": validation,
                "errors": errors,
            })

        seen = {}
        for item in prepared:
            seen.setdefault(item["task_id"], []).append(item)
        for task_id, items in seen.items():
            if len(items) > 1:
                for item in items:
                    item["errors"].append({
                        "field": "id", "code": "duplicate_id",
                        "message": f"task id {task_id!r} appears "
                                   f"{len(items)} times; ledger counting "
                                   "and merging would be ambiguous",
                    })
        return prepared

    @staticmethod
    def _scope_errors(contract, declared):
        """Outputs must sit inside scope_in when scope is stated as paths.

        Prose scope ("word counter module") cannot be checked this way
        and is left to the human/boss reading the contract -- stated
        honestly rather than guessed at.
        """
        errors = []
        scope_in = contract.get("scope_in")
        if isinstance(scope_in, (list, tuple)) and scope_in and all(
                _is_path_like(s) for s in scope_in):
            allowed = [s.strip().rstrip("/") for s in scope_in]
            for rel in declared:
                if not any(rel == a or rel.startswith(a + "/") for a in allowed):
                    errors.append({
                        "field": "outputs", "code": "scope_violation",
                        "message": f"output {rel!r} is outside scope_in "
                                   f"{allowed}; worker may not touch it",
                    })
        scope_out = contract.get("scope_out")
        if isinstance(scope_out, (list, tuple)):
            forbidden = [s.strip().rstrip("/") for s in scope_out
                         if _is_path_like(s)]
            for rel in declared:
                if any(rel == f or rel.startswith(f + "/") for f in forbidden):
                    errors.append({
                        "field": "outputs", "code": "scope_violation",
                        "message": f"output {rel!r} is inside scope_out; "
                                   "explicitly forbidden",
                    })
        return errors

    # -- worker invocation -------------------------------------------------

    def _invoke_worker(self, factory, task, attempt, feedback, jail):
        """Return the worker submission dict; never raise for worker faults."""
        try:
            worker = factory(copy.deepcopy(task), attempt,
                             copy.deepcopy(feedback))
        except Exception as exc:
            return {"status": "crashed",
                    "error": _redact(
                        f"worker factory failed: "
                        f"{type(exc).__name__}: {exc}")}
        try:
            if hasattr(worker, "run"):
                params = inspect.signature(worker.run).parameters
                if "timeout_s" in params or any(
                        p.kind is inspect.Parameter.VAR_KEYWORD
                        for p in params.values()):
                    result = worker.run(task, jail, timeout_s=self.timeout_s)
                else:
                    result = worker.run(task, jail)
            elif callable(worker):
                result = worker(task, jail)
            else:
                return {"status": "crashed",
                        "error": f"worker factory returned {type(worker).__name__}, "
                                 "which has no run() and is not callable"}
        except Exception as exc:
            return {"status": "crashed",
                    "error": _redact(f"{type(exc).__name__}: {exc}")}
        if not isinstance(result, Mapping):
            return {"status": "crashed",
                    "error": f"worker returned {type(result).__name__}, not a dict"}
        return dict(result)

    # -- artefact checking ---------------------------------------------------

    def _scan_jail(self, jail):
        """(files, findings): every real file in the jail, symlinks flagged."""
        files, findings = [], []
        for dirpath, dirnames, filenames in os.walk(jail.root):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in sorted(dirnames + filenames):
                path = Path(dirpath) / name
                rel = path.relative_to(jail.root).as_posix()
                if path.is_symlink():
                    findings.append(_finding(
                        "artefacts", "reject", "symlink_in_jail",
                        f"symlink {rel!r} in jail; boss merges regular "
                        "files only", path=rel))
                elif path.is_file() and not name.endswith(".pyc"):
                    files.append(rel)
        return files, findings

    def _check_attempt(self, item, jail, submission):
        """Boss-check one submission. Returns (findings, artefacts, evidence,
        checks_run). ``artefacts`` maps declared path -> checked bytes."""
        findings, artefacts, evidence, checks_run = [], {}, [], []
        declared = list(item["outputs"] or ())
        extras = item["extras"]
        contract = item["contract"]

        # Worker status: a submission, never a verdict. "passed" from a
        # worker is not a status this loop accepts.
        checks_run.append("worker_status")
        status = submission.get("status")
        if status != "submitted":
            code = {"timed_out": "worker_timeout",
                    "crashed": "worker_crashed"}.get(status, "worker_bad_status")
            findings.append(_finding(
                "worker", "rework", code,
                f"worker status is {status!r}, not 'submitted'"
                + (f": {_truncate(submission.get('error'), 500)}"
                   if submission.get("error") else "")
                + "; self-report is never trusted"))
            return findings, artefacts, evidence, checks_run
        if submission.get("error"):
            findings.append(_finding(
                "worker", "rework", "worker_error",
                f"worker submitted with an error: "
                f"{_truncate(submission.get('error'), 500)}"))

        # Claimed cost vs contract budget: spending is never silent.
        checks_run.append("budget")
        claimed_cost = submission.get("cost_inr", 0)
        budget = contract.get("budget_inr")
        if not _valid_cost(claimed_cost):
            findings.append(_finding(
                "budget", "reject", "invalid_cost_claim",
                f"worker claimed cost_inr={claimed_cost!r}; cost must be "
                "a finite, non-negative number the boss can check "
                "(NaN/inf/bool/negative claims never pass)"))
        elif _valid_cost(budget) and claimed_cost > budget:
            findings.append(_finding(
                "budget", "reject", "budget_exceeded",
                f"worker claimed cost Rs {claimed_cost} over contract "
                f"budget Rs {budget}; spending needs explicit approval"))

        # What is actually in the jail vs what was declared.
        checks_run.append("artefacts_present")
        files, scan_findings = self._scan_jail(jail)
        findings.extend(scan_findings)
        for rel in files:
            if rel not in declared:
                findings.append(_finding(
                    "artefacts", "reject", "undeclared_file",
                    f"undeclared file {rel!r} in jail; only declared "
                    "outputs may merge", path=rel))
        texts = {}
        for rel in declared:
            if rel not in files:
                findings.append(_finding(
                    "artefacts", "reject", "missing_artefact",
                    f"declared output {rel!r} was not produced", path=rel))
                continue
            try:
                data = jail.read_bytes(rel)
            except JailError as exc:
                findings.append(_finding(
                    "artefacts", "reject", "unreadable_artefact",
                    f"boss could not read {rel!r}: {exc}", path=rel))
                continue
            artefacts[rel] = data
            evidence.append({
                "path": rel,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
            if not data:
                findings.append(_finding(
                    "artefacts", "rework", "empty_artefact",
                    f"artefact {rel!r} is empty", path=rel))
                continue
            try:
                texts[rel] = data.decode("utf-8")
            except UnicodeDecodeError:
                findings.append(_finding(
                    "artefacts", "reject", "non_utf8_artefact",
                    f"artefact {rel!r} is not UTF-8 text; gates check "
                    "text and the boss will not fake a PASS on bytes "
                    "it cannot read", path=rel))

        # Claimed artefact hashes vs boss-computed hashes.
        checks_run.append("claimed_hashes")
        claimed = submission.get("artefacts")
        if isinstance(claimed, (list, tuple)):
            by_path = {e["path"]: e for e in evidence}
            for entry in claimed[:_MAX_FINDINGS_PER_CHECK]:
                if not isinstance(entry, Mapping):
                    continue
                rel = entry.get("path")
                if rel not in declared:
                    findings.append(_finding(
                        "artefacts", "reject", "claimed_undeclared",
                        f"worker claimed artefact {rel!r} which was "
                        "never declared", path=str(rel)))
                elif entry.get("sha256") and rel in by_path and \
                        entry["sha256"] != by_path[rel]["sha256"]:
                    findings.append(_finding(
                        "artefacts", "reject", "hash_mismatch",
                        f"worker claimed sha256 for {rel!r} does not "
                        "match the bytes in the jail", path=rel))

        # Deterministic gates per artefact.
        checks_run.append("gates")
        allowlist = extras.get("gate_allowlist") or ()
        required = extras.get("required_sections") or ()
        doc_paths = [r for r in declared
                     if r.lower().endswith(_DOC_SUFFIXES) and r in texts]
        for rel in declared:
            if rel not in texts:
                continue
            if isinstance(required, Mapping):
                sections = required.get(rel) or ()
            elif doc_paths:
                sections = required if rel in doc_paths else ()
            else:
                sections = ()  # handled once on combined text below
            gate = run_gates(texts[rel], required_sections=sections,
                             allowlist=allowlist)
            for f in gate["findings"]:
                findings.append(_finding(f["check"], f["severity"],
                                         f["code"], f["message"],
                                         path=rel, line=f.get("line")))
        combined = "\n".join(texts[r] for r in declared if r in texts)
        if required and not isinstance(required, Mapping) and not doc_paths \
                and combined:
            gate = run_gates(combined, required_sections=required,
                             allowlist=allowlist)
            for f in gate["findings"]:
                if f["check"] == "required_sections":
                    findings.append(_finding(f["check"], f["severity"],
                                             f["code"], f["message"],
                                             line=f.get("line")))

        # Claims vs ledger numbers, once over the combined text.
        if extras.get("claims") is not None or \
                extras.get("ledger_numbers") is not None:
            checks_run.append("claims")
            gate = run_gates(combined, claims=extras.get("claims"),
                             ledger=extras.get("ledger_numbers"),
                             allowlist=allowlist)
            for f in gate["findings"]:
                if f["check"] == "claims":
                    findings.append(_finding(f["check"], f["severity"],
                                             f["code"], f["message"],
                                             line=f.get("line")))

        # Python syntax, boss-side.
        py_paths = [r for r in declared if r.endswith(".py") and r in texts]
        if py_paths:
            checks_run.append("python_syntax")
            for rel in py_paths:
                try:
                    compile(texts[rel], rel, "exec")
                except SyntaxError as exc:
                    findings.append(_finding(
                        "python_syntax", "reject", "syntax_error",
                        f"{rel} does not parse: {exc.msg} "
                        f"(line {exc.lineno})", path=rel, line=exc.lineno))

        # Optional boss-supplied test command.
        command = extras.get("test_command", self.default_test_command)
        if command is not None:
            checks_run.append("test_command")
            findings.extend(self._run_test_command(command, jail))
            # The test ran worker code: artefacts must be byte-identical
            # afterwards, and no new undeclared files may appear.
            checks_run.append("artefacts_unchanged_by_test")
            files_after, scan_after = self._scan_jail(jail)
            findings.extend(scan_after)
            for rel in files_after:
                if rel not in declared:
                    findings.append(_finding(
                        "artefacts", "reject", "undeclared_file",
                        f"undeclared file {rel!r} appeared during the "
                        "test command", path=rel))
            for rel, data in artefacts.items():
                try:
                    now = jail.read_bytes(rel)
                except JailError:
                    now = None
                if now != data:
                    findings.append(_finding(
                        "artefacts", "reject",
                        "artefact_changed_during_test",
                        f"artefact {rel!r} changed while tests ran; "
                        "only checked bytes may merge", path=rel))

        # Dedupe, keep deterministic first-seen order.
        seen, unique = set(), []
        for f in findings:
            key = (f["check"], f["severity"], f["code"], f["message"],
                   f["path"], f["line"])
            if key not in seen:
                seen.add(key)
                unique.append(f)
        return unique, artefacts, evidence, checks_run

    def _run_test_command(self, command, jail):
        if isinstance(command, (str, bytes)) or not isinstance(
                command, (list, tuple)) or not command or not all(
                isinstance(c, str) and c for c in command):
            return [_finding(
                "test_command", "reject", "bad_test_command",
                "test_command must be a non-empty list of argv strings; "
                "shell strings are refused and nothing was run")]
        argv = [sys.executable if c == "{python}" else c for c in command]
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
        }
        if os.name == "nt" and "SystemRoot" in os.environ:
            env["SystemRoot"] = os.environ["SystemRoot"]
        try:
            proc = subprocess.run(
                argv, cwd=str(jail.root), env=env, shell=False,
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=self.test_timeout_s,
            )
        except subprocess.TimeoutExpired:
            return [_finding(
                "test_command", "reject", "test_timeout",
                f"test command {argv!r} exceeded "
                f"{self.test_timeout_s}s and was killed")]
        except OSError as exc:
            return [_finding(
                "test_command", "reject", "test_command_failed_to_run",
                f"test command {argv!r} could not run: {exc}")]
        if proc.returncode != 0:
            output = _truncate((proc.stdout or "") + (proc.stderr or ""))
            return [_finding(
                "test_command", "reject", "test_failed",
                f"test command {argv!r} exited {proc.returncode}:\n"
                f"{output}")]
        return []

    # -- merge ----------------------------------------------------------------

    def _merge(self, artefacts):
        """Merge checked bytes to output. Returns (merged, findings).

        All-or-nothing precheck: any conflict refuses the whole merge
        before a single byte is written.
        """
        findings, plan = [], []
        if self.output_dir.is_symlink():
            return [], [_finding(
                "merge", "reject", "output_is_symlink",
                "output directory is a symlink; boss merges into a "
                "real directory only")]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        root = self.output_dir.resolve()
        for rel, data in artefacts.items():
            dest = root.joinpath(*rel.split("/"))
            cursor = root
            symlinked = False
            for part in rel.split("/")[:-1]:
                cursor = cursor / part
                if cursor.is_symlink():
                    symlinked = True
                    break
            if symlinked or dest.is_symlink():
                findings.append(_finding(
                    "merge", "reject", "merge_symlink",
                    f"merge target {rel!r} passes through a symlink; "
                    "refused", path=rel))
            elif dest.is_dir():
                findings.append(_finding(
                    "merge", "reject", "merge_conflict",
                    f"merge target {rel!r} is an existing directory",
                    path=rel))
            elif dest.is_file() and dest.read_bytes() != data:
                findings.append(_finding(
                    "merge", "reject", "merge_conflict",
                    f"output {rel!r} already exists with different "
                    "content; boss never force-overwrites", path=rel))
            else:
                plan.append((rel, dest, data, dest.is_file()))
        if findings:
            return [], findings
        merged = []
        for rel, dest, data, already in plan:
            if already:
                merged.append(rel)
                continue
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.parent / f".baithak-merge-{uuid.uuid4().hex[:8]}"
                try:
                    with open(tmp, "xb") as handle:
                        handle.write(data)
                    os.replace(tmp, dest)
                finally:
                    if tmp.exists() or tmp.is_symlink():
                        tmp.unlink()
            except OSError as exc:
                return merged, [_finding(
                    "merge", "reject", "merge_failed",
                    f"merging {rel!r} failed: {exc} "
                    f"(already merged this attempt: {merged})", path=rel)]
            merged.append(rel)
        return merged, []

    # -- one task ---------------------------------------------------------------

    def _invalid_result(self, item, wave_no):
        task_id, title = item["task_id"], item["title"]
        reasons = [e["message"] for e in item["errors"]]
        self._log("task_escalated", task_id=task_id, title=title,
                  wave=wave_no, status="escalated",
                  reason="invalid contract; worker never ran",
                  contract_errors=item["errors"])
        return _redact_value(
            {"task_id": task_id, "title": title, "wave": wave_no,
             "status": "escalated", "verdict": None, "attempts": 0,
             "merged": [], "reasons": reasons,
             "contract_errors": item["errors"], "feedback": []})

    def _attempt_once(self, item, wave_no, factory, attempt, feedback):
        """Run worker + boss gates for one attempt. No ledger, no merge.

        Safe to run in a thread pool: each attempt has its own jail,
        and all deciding/logging/merging happens later, sequentially,
        in :meth:`_decide_attempt`. Gates are exactly the sequential
        ones -- parallelism changes scheduling, never standards.
        """
        task_id, title = item["task_id"], item["title"]
        jail_root = (self.work_dir / self.run_id / task_id
                     / f"attempt-{attempt}")
        jail = TaskJail(jail_root, list(item["outputs"]))
        task = dict(item["contract"])
        task.update({k: v for k, v in item["extras"].items()
                     if k not in task})
        task.update({
            "id": task_id, "title": title,
            "outputs": list(item["outputs"]),
            "attempt": attempt, "wave": wave_no,
            "feedback": copy.deepcopy(feedback),
        })
        submission = self._invoke_worker(factory, task, attempt,
                                         feedback, jail)
        findings, artefacts, evidence, checks_run = self._check_attempt(
            item, jail, submission)
        return {
            "submission": submission,
            "findings": findings,
            "artefacts": artefacts,
            "evidence": evidence,
            "checks_run": checks_run,
        }

    def _decide_attempt(self, item, wave_no, attempt, feedback,
                        feedback_history, outcome):
        """Boss decision for one checked attempt, in contract order.

        Logs attempt/submission/verdict, merges on PASS, schedules
        retry or escalation. Returns (result_or_None, next_feedback);
        result is set only when the task is finished.
        """
        task_id, title = item["task_id"], item["title"]
        submission = outcome["submission"]
        findings = outcome["findings"]
        artefacts = outcome["artefacts"]
        evidence = outcome["evidence"]
        checks_run = outcome["checks_run"]
        self._log("attempt_started", task_id=task_id, title=title,
                  wave=wave_no, attempt=attempt,
                  outputs=list(item["outputs"]),
                  feedback_present=feedback is not None)
        self_report = submission.get("self_report")
        claimed_status = (self_report.get("claimed_status")
                          if isinstance(self_report, Mapping) else None)
        claimed_cost = submission.get("cost_inr", 0)
        cost_ok = _valid_cost(claimed_cost)
        self._log(
            "worker_submitted", task_id=task_id, title=title,
            wave=wave_no, attempt=attempt,
            worker_status=submission.get("status"),
            provider=submission.get("provider"),
            scenario=submission.get("scenario"),
            seeded_fault=submission.get("seeded_fault") is True,
            self_report_claimed_status=claimed_status,
            self_report_trusted=False,
            cost_inr=claimed_cost if cost_ok else 0,
            cost_inr_claimed=claimed_cost if cost_ok else None,
            cost_trusted=False,
        )
        verdict = _verdict_of(findings)
        merged = []
        if verdict == PASS:
            merged, merge_findings = self._merge(artefacts)
            if merge_findings:
                findings = findings + merge_findings
                verdict = REJECT
                merged = []
        reasons = [f["message"] for f in findings]
        self._log(
            "verdict", task_id=task_id, title=title, wave=wave_no,
            attempt=attempt, verdict=verdict, decided_by="boss",
            reasons=reasons, findings=findings, checks_run=checks_run,
            evidence=evidence, merged=merged,
            cost_inr=claimed_cost if cost_ok else 0,
        )
        if verdict == PASS:
            self._log("task_merged", task_id=task_id, title=title,
                      wave=wave_no, attempt=attempt, merged=merged,
                      evidence=evidence)
            return _redact_value(
                {"task_id": task_id, "title": title,
                 "wave": wave_no, "status": "passed",
                 "verdict": PASS, "attempts": attempt,
                 "merged": merged, "reasons": [],
                 "evidence": evidence,
                 "feedback": feedback_history}), None
        # Feedback goes back to the worker, into the ledger, and
        # into the result: redact it once, here, before any of those.
        next_feedback = _redact_value({
            "task_id": task_id,
            "attempt": attempt,
            "verdict": verdict,
            "findings": findings,
            "reasons": reasons,
            "previous_artefacts": evidence,
            "instruction": (
                "Upar wale findings fix karo aur poore artefacts "
                "dobara bhejo / Fix the findings above and resubmit "
                "the complete artefacts. The boss re-checks the raw "
                "artefacts; a self-report claiming success is never "
                "trusted."),
        })
        feedback_history.append(copy.deepcopy(next_feedback))
        if attempt <= self.max_rework:
            self._log("retry_scheduled", task_id=task_id, title=title,
                      wave=wave_no, attempt=attempt,
                      next_attempt=attempt + 1, verdict=verdict,
                      feedback=next_feedback)
            return None, next_feedback
        self._log("task_escalated", task_id=task_id, title=title,
                  wave=wave_no, attempt=attempt,
                  status="escalated", last_verdict=verdict,
                  reason=f"still {verdict} after {attempt} "
                         f"attempt(s) (max {self.max_rework} "
                         "rework); parked for a human, nothing "
                         "merged, never silently accepted",
                  feedback=next_feedback)
        return _redact_value(
            {"task_id": task_id, "title": title,
             "wave": wave_no, "status": "escalated",
             "verdict": verdict, "attempts": attempt,
             "merged": [], "reasons": reasons,
             "feedback": feedback_history}), None

    def _run_task(self, item, wave_no, factory):
        if item["errors"]:
            return self._invalid_result(item, wave_no)
        feedback, feedback_history = None, []
        for attempt in range(1, self.max_rework + 2):
            outcome = self._attempt_once(item, wave_no, factory,
                                         attempt, feedback)
            result, feedback = self._decide_attempt(
                item, wave_no, attempt, feedback, feedback_history,
                outcome)
            if result is not None:
                return result
        raise AssertionError("unreachable: attempt loop always returns")

    def _run_wave_parallel(self, wave, wave_no, factory, workers):
        """Run one wave with parallel workers, deterministic boss order.

        Attempt rounds: every still-active task's worker+gate check
        runs in the thread pool; then the boss decides, merges, and
        ledgers each attempt sequentially in contract order. Retries
        join the next round with their feedback. Results come back in
        contract order regardless of completion order.
        """
        states = [{
            "item": item, "attempt": 0, "feedback": None,
            "history": [], "result": None,
        } for item in wave]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while any(s["result"] is None for s in states):
                active = [s for s in states if s["result"] is None]
                futures = {}
                for state in active:
                    if state["item"]["errors"]:
                        continue
                    state["attempt"] += 1
                    futures[id(state)] = pool.submit(
                        self._attempt_once, state["item"], wave_no,
                        factory, state["attempt"], state["feedback"])
                # Collect in contract order; decide in contract order.
                for state in active:
                    if state["item"]["errors"]:
                        state["result"] = self._invalid_result(
                            state["item"], wave_no)
                        continue
                    outcome = futures[id(state)].result()
                    result, feedback = self._decide_attempt(
                        state["item"], wave_no, state["attempt"],
                        state["feedback"], state["history"], outcome)
                    state["feedback"] = feedback
                    if result is not None:
                        state["result"] = result
        return [s["result"] for s in states]

    # -- the loop -----------------------------------------------------------------

    def run_goal(self, goal, tasks, *, worker_factory=None,
                 parallel_workers=None):
        """Run one goal: validate, pilot, waves, check, merge, ledger.

        Returns a plain JSON-serialisable dict: goal, status
        (``done`` / ``partial`` / ``escalated``), per-task results,
        wave summary, and counts. Raises :class:`BossError` only for
        boss misuse (empty goal / no tasks); worker and contract
        failures are reported, never raised and never hidden.
        """
        if not isinstance(goal, str) or not goal.strip():
            raise BossError("goal must be a non-empty string")
        if isinstance(tasks, (str, bytes, Mapping)) or not tasks:
            raise BossError("tasks must be a non-empty list of task contracts")
        factory = worker_factory or self.worker_factory or (
            lambda task, attempt, feedback: MockWorker("pass"))
        workers = self.parallel_workers if parallel_workers is None \
            else parallel_workers
        if isinstance(workers, bool) or not isinstance(workers, int) \
                or workers < 1:
            raise BossError(
                f"parallel_workers must be an int >= 1, got {workers!r}")

        prepared = self._prepare(list(tasks))
        self._log("goal_started", goal=goal.strip(),
                  task_ids=[p["task_id"] for p in prepared],
                  max_rework=self.max_rework, wave_size=self.wave_size,
                  parallel_workers=workers,
                  ledger_signing=self.ledger_signing)
        for item in prepared:
            self._log("contract_validated", task_id=item["task_id"],
                      title=item["title"], ok=not item["errors"],
                      errors=item["errors"],
                      warnings=item["validation"]["warnings"],
                      outputs=list(item["outputs"] or ()))

        waves = [[prepared[0]]]
        rest = prepared[1:]
        for i in range(0, len(rest), self.wave_size):
            waves.append(rest[i:i + self.wave_size])

        results, wave_summary = [], []
        pilot_passed = None
        for wave_no, wave in enumerate(waves, start=1):
            self._log("wave_started", wave=wave_no,
                      task_ids=[p["task_id"] for p in wave],
                      pilot=wave_no == 1)
            wave_results = []
            if wave_no > 1 and pilot_passed and workers > 1 \
                    and len(wave) > 1:
                # Parallel workers, deterministic boss order (see
                # _run_wave_parallel). Pilot wave above stays alone.
                wave_results = self._run_wave_parallel(
                    wave, wave_no, factory, workers)
                results.extend(wave_results)
                wave = []
            for item in wave:
                if wave_no > 1 and not pilot_passed:
                    reason = ("pilot task did not pass; siblings stay "
                              "blocked until the pilot is fixed "
                              "(prove one, then scale)")
                    self._log("task_blocked", task_id=item["task_id"],
                              title=item["title"], wave=wave_no,
                              status="blocked", reason=reason)
                    result = _redact_value(
                        {"task_id": item["task_id"],
                         "title": item["title"], "wave": wave_no,
                         "status": "blocked", "verdict": None,
                         "attempts": 0, "merged": [],
                         "reasons": [reason], "feedback": []})
                else:
                    result = self._run_task(item, wave_no, factory)
                wave_results.append(result)
                results.append(result)
            if wave_no == 1:
                pilot_passed = wave_results[0]["status"] == "passed"
            wave_summary.append({
                "wave": wave_no,
                "task_ids": [r["task_id"] for r in wave_results],
                "statuses": [r["status"] for r in wave_results],
            })
            self._log("wave_completed", wave=wave_no,
                      task_ids=[r["task_id"] for r in wave_results],
                      statuses=[r["status"] for r in wave_results])

        passed = sum(1 for r in results if r["status"] == "passed")
        escalated = sum(1 for r in results if r["status"] == "escalated")
        blocked = sum(1 for r in results if r["status"] == "blocked")
        status = ("done" if passed == len(results)
                  else "partial" if passed else "escalated")
        self._log("goal_completed", goal=goal.strip(), status=status,
                  passed=passed, escalated=escalated, blocked=blocked,
                  total=len(results))
        # Goal/title/task text is caller- or worker-controlled: the
        # returned result gets the same redaction as the ledger.
        return _redact_value({
            "goal": goal.strip(),
            "run_id": self.run_id,
            "ledger_signing": self.ledger_signing,
            "signing_warning": self.signing_warning,
            "status": status,
            "passed": passed,
            "escalated": escalated,
            "blocked": blocked,
            "total": len(results),
            "waves": wave_summary,
            "tasks": results,
        })

    # Short alias for callers that think in runs, not goals.
    run = run_goal


def run_boss_loop(goal, tasks, *, ledger, work_dir, output_dir, **kwargs):
    """One-shot convenience: ``Boss(ledger, work_dir, output_dir).run_goal``."""
    return Boss(ledger, work_dir, output_dir, **kwargs).run_goal(goal, tasks)
