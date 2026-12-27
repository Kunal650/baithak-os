"""BaithakOS CLI — Wave 3 wiring (Task 18/600).

Seven commands: init, demo, run, status, ledger, verify, models
(plus ``--version``). Python standard library only, fully offline,
cost ₹0. ``models`` lists the mock / Ollama / OpenAI-compatible
providers and the budget-guard status from a static catalogue — no
network and no baithak.providers import unless ``--check`` asks for
a live Ollama health check.

Bilingual plain messages (Hinglish + English). Honest exit codes:
  0 = kaam ho gaya / done
  1 = operational failure (gate reject, verify fail, project missing, ...)
  2 = usage galti / bad arguments (argparse)

====================================================================
WIRING (Wave 3, Task 18) — real modules, no fallback theatre
====================================================================
  * LedgerAdapter  -> baithak.ledger.Ledger: appends, hash-chain
    verify and boss-passed counting are the real thing. Appending to
    a tampered or pre-Wave-3 (foreign-format) ledger is refused by
    the real ledger, fail-closed; the CLI reports that plainly.
    Reading for display stays tolerant (malformed/foreign lines are
    shown as malformed, never silently counted as verified).
    Boss verdicts are HMAC-signed by default: ``init`` creates a
    signing key file beside the ledger (``.baithak-signing-key``,
    32 random bytes as hex, mode 0600, gitignored, never ledgered or
    printed), demo/run appends and status/verify counting all go
    through the signed ledger, so an unsigned forged boss PASS
    append is excluded from the count and fails verify. A
    pre-existing non-empty unsigned ledger (old demo) stays unsigned
    and verify/status say so with a warning instead of pretending;
    signed entries with a missing/invalid key file fail closed
    (no unsigned downgrade).

  * WorkerAdapter  -> baithak.workers.MockWorker inside
    baithak.jail.TaskJail, judged by baithak.gates.run_gates plus a
    measured acceptance check (the counter is really executed).
    Task contracts are validated by baithak.contracts before any
    assign event is written. The worker's self-report is recorded
    as untrusted; only boss gate events carry verdicts, with
    actor="boss", so baithak.ledger.count_passed counts them and a
    worker self-PASS never would.

  * Boss loop (Task 17): baithak.boss is imported optionally at run
    time and ``run`` delegates to its real entry point
    ``run_boss_loop(goal, tasks, ledger=..., work_dir=...,
    output_dir=...)``. Task contracts carry the goal itself as an
    acceptance criterion / required section, so generic mock-worker
    output cannot PASS an arbitrary goal: with the default
    ``--provider mock``, ``run`` honestly escalates/blocks with no
    fake PASS. With ``--provider ollama`` the real adapter in
    baithak.providers (OllamaProvider) is health-checked first; if
    Ollama is down, ``run`` says so plainly and exits 1 before
    recording anything (no fake PASS, no pending theatre). If it is
    up, a worker factory backed by provider chat is passed to the
    boss loop and the boss gates judge the model's artefacts exactly
    as they judge mock output. If baithak.boss is absent, ``run``
    records goal + assignments, says plainly that the boss loop is
    unavailable, and exits 1.

Nothing in this file publishes or pushes. The only network touches
are ``run --provider ollama`` and ``models --check`` talking to the
local Ollama endpoint via baithak.providers (localhost, ₹0); the
default mock path and plain ``models`` are offline.
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import json
import os
import secrets
import sys
import uuid
from pathlib import Path

try:  # normal package import (python -m baithak / import baithak.cli)
    from . import __version__
    from .contracts import validate_contract
    from .gates import run_gates
    from .jail import TaskJail
    from .ledger import Ledger
    from .workers import MockWorker
except ImportError:  # pragma: no cover - direct `python cli.py` fallback
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from baithak import __version__
    from baithak.contracts import validate_contract
    from baithak.gates import run_gates
    from baithak.jail import TaskJail
    from baithak.ledger import Ledger
    from baithak.workers import MockWorker

# baithak.providers is deliberately NOT imported here. It pulls in
# urllib.request -> http.client -> ssl, and ssl subclasses socket.socket
# at import time, so an eager import breaks every offline command
# (demo/status/verify/...) when sockets are blocked, even though only
# `run --provider ollama` ever needs a provider. _make_ollama_provider()
# imports it lazily, at the moment Ollama is actually requested.

LEDGER_NAME = "ledger.jsonl"
# Boss signing key beside the ledger. Same filename/format as
# baithak.boss (duplicated because the CLI must sign demo gate
# verdicts even when baithak.boss is absent; tests pin both sides).
SIGNING_KEY_NAME = ".baithak-signing-key"
GOAL_NAME = "goal.md"
OUTPUT_DIR = "output"
TEMPLATES_DIR = "templates"

DEMO_GOAL = (
    "Ek Hindi word-counter tool banao: Devanagari aur English dono gine, "
    "test ke saath, aur ek chhota README bhi."
)

# Deterministic template teams (MVP scope §6). Same goal + same team =>
# same task list, offline. Each task declares its outputs up front so
# the jail and the contract agree before any worker runs.
TEAM_PLANS = {
    "coding": [
        ("coder", "Coder", "Goal ka code likho / Write the code for the goal",
         ["word_counter.py"]),
        ("tester", "Tester", "Test likho aur chalao / Write and run tests",
         ["test_word_counter.py"]),
        ("docs", "Docs", "README likho / Write the README",
         ["README.md"]),
    ],
    "research": [
        ("collector", "Collector",
         "inputs/ ke local docs padho / Read local docs in inputs/",
         ["collected.md"]),
        ("summariser", "Summariser",
         "Hindi/Hinglish summary likho / Write the summary",
         ["summary.md"]),
        ("checker", "Checker",
         "Har claim ka source check karo / Check every claim's source",
         ["check.md"]),
    ],
}

# Optional boss module (Task 17). Sentinel = not probed yet; None =
# probed and absent (honest fallback); a module = delegate `run` to it.
_BOSS_UNSET = object()
_boss_module = _BOSS_UNSET
_BOSS_ENTRY_POINTS = ("run_boss_loop", "run_goal", "run_loop")


def _load_boss_module():
    """Import baithak.boss if it exists; return None if absent.

    Only a missing baithak.boss is a fallback. If the module exists
    but is broken, the import error propagates — hiding a broken boss
    behind "unavailable" would be dishonest.
    """
    global _boss_module
    if _boss_module is not _BOSS_UNSET:
        return _boss_module
    try:
        if __package__:
            module = importlib.import_module(".boss", __package__)
        else:  # pragma: no cover - direct script fallback
            module = importlib.import_module("baithak.boss")
    except ModuleNotFoundError as exc:
        if exc.name in ("baithak.boss", "boss") or (
            exc.name or ""
        ).endswith(".boss"):
            module = None
        else:
            raise
    _boss_module = module
    return module


def _boss_runner():
    """(name, known boss-loop entry point), or (None, None)."""
    module = _load_boss_module()
    if module is None:
        return None, None
    for name in _BOSS_ENTRY_POINTS:
        runner = getattr(module, name, None)
        if callable(runner):
            return name, runner
    return None, None


def _say(hinglish: str, english: str) -> None:
    print(f"{hinglish} / {english}")


def _err(hinglish: str, english: str) -> None:
    print(f"Galti: {hinglish} / Error: {english}", file=sys.stderr)


def _fmt_cost(amount: float) -> str:
    if amount == int(amount):
        return f"₹{int(amount)}"
    return f"₹{amount:.2f}"


# =====================================================================
# LedgerAdapter — real baithak.ledger underneath, boss-signed.
# =====================================================================
_LEGACY_UNSIGNED_WARNING = (
    "chetaavni: ye purana unsigned ledger hai — boss verdicts par "
    "signature nahi hai, forged boss PASS append pakda nahi jayega; "
    "naya project 'baithak init' se signed-from-genesis banta hai "
    "/ warning: legacy unsigned ledger — boss verdicts carry no "
    "signature, so a forged boss PASS append would not be detected; "
    "a new project via 'baithak init' is signed from genesis"
)


def _ensure_gitignored(project: Path) -> None:
    """List the signing key in project/.gitignore (best effort,
    never following a symlinked .gitignore)."""
    gitignore = project / ".gitignore"
    try:
        if gitignore.is_symlink():
            return
        existing = gitignore.read_text(encoding="utf-8") \
            if gitignore.is_file() else ""
        if SIGNING_KEY_NAME in {
                line.strip() for line in existing.splitlines()}:
            return
        prefix = "" if not existing or existing.endswith("\n") else "\n"
        with open(gitignore, "a", encoding="utf-8") as handle:
            handle.write(
                f"{prefix}# BaithakOS boss signing key: private, "
                f"never commit or share\n{SIGNING_KEY_NAME}\n")
    except OSError:
        pass


def _load_signing_key(key_path: Path) -> bytes:
    """Read+validate a key file. Errors never echo the content."""
    try:
        text = key_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise ValueError(
            f"signing key file {key_path} padh nahi paya / could not "
            f"read signing key file: {exc.strerror or exc}") from exc
    try:
        key = bytes.fromhex(text)
    except ValueError:
        key = b""
    if len(key) < 32:
        raise ValueError(
            f"signing key file {key_path} galat hai (kam se kam 32 "
            "bytes ka hex chahiye) / signing key file is invalid "
            "(need hex for at least 32 bytes); unsigned fallback "
            "nahi hoga / refusing unsigned fallback")
    try:  # tighten loose permissions on an existing key, best effort
        if os.name == "posix" and key_path.stat().st_mode & 0o077:
            os.chmod(key_path, 0o600)
    except OSError:
        pass
    return key


def _create_signing_key(project: Path) -> bytes:
    """Create project/.baithak-signing-key: 32 random bytes as hex,
    mode 0600, gitignored. Loads instead if it appeared meanwhile."""
    key_path = project / SIGNING_KEY_NAME
    if key_path.is_file():
        return _load_signing_key(key_path)
    project.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    try:
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return _load_signing_key(key_path)
    try:
        os.write(fd, (key.hex() + "\n").encode("ascii"))
        os.fsync(fd)
    finally:
        os.close(fd)
    _ensure_gitignored(project)
    return key


class LedgerAdapter:
    """CLI view of the real hash-chained ledger (baithak.ledger).

    append_event / verify / count_passed delegate to
    baithak.ledger.Ledger (hash chain, tamper refusal, boss-only
    counting), resolved with the project signing key so boss
    verdicts are HMAC-signed and forged unsigned boss PASS appends
    neither count nor verify. Resolution is lazy: read-only commands
    never create a key file or project folder. Modes:

    signed           key file exists, or first append on a new/empty
                     ledger creates it (signed from genesis)
    legacy-unsigned  non-empty unsigned ledger, no key: kept
                     unsigned, verify/status warn honestly
    (refused)        signed entries but key missing/invalid: append
                     and count raise, verify fails — no downgrade

    read_events is display-only and tolerant: malformed lines are
    reported by line number, foreign-format events are shown but
    never claimed as chain-verified.
    """

    def __init__(self, project: Path):
        self.project = project
        self.path = project / LEDGER_NAME
        self.key_path = project / SIGNING_KEY_NAME
        self._ledger: Ledger | None = None
        self._mode: str | None = None  # "signed" | "legacy-unsigned"

    def exists(self) -> bool:
        return self.path.is_file()

    # -- signing resolution -------------------------------------------

    def _ledger_state(self) -> tuple[bool, bool]:
        """(non_empty, has_signatures); signature scan best effort."""
        try:
            data = self.path.read_bytes()
        except OSError:
            return False, False
        if not data.strip():
            return False, False
        for line in data.splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and "sig" in entry:
                return True, True
        return True, False

    def _resolve(self, *, create: bool) -> Ledger:
        """The Ledger to append/count/verify through.

        ``create=True`` (append paths) may create the key file for a
        new/empty ledger. Read paths pass False and create nothing.
        Raises ValueError when signed entries cannot be authenticated
        (key missing/invalid) — fail closed, never unsigned.
        """
        if self._ledger is not None:
            return self._ledger
        if self.key_path.is_file():
            ledger = Ledger(self.path,
                            signing_key=_load_signing_key(self.key_path))
            _ensure_gitignored(self.project)
            self._ledger, self._mode = ledger, "signed"
            return ledger
        non_empty, has_sig = self._ledger_state()
        if non_empty and has_sig:
            raise ValueError(
                f"ledger entries signed hain lekin signing key file "
                f"{self.key_path} nahi mili / ledger entries are "
                "signed but the signing key file is missing; boss "
                "verdicts authenticate nahi ho sakte, unsigned "
                "downgrade refused hai / boss verdicts cannot be "
                "authenticated and unsigned downgrade is refused "
                "(key file restore karo ya naya project banao / "
                "restore the key file or start a new project)")
        if non_empty:
            self._ledger = Ledger(self.path)
            self._mode = "legacy-unsigned"
            return self._ledger
        if create:
            ledger = Ledger(self.path,
                            signing_key=_create_signing_key(self.project))
            self._ledger, self._mode = ledger, "signed"
            return ledger
        # Empty/missing ledger, read-only: nothing to authenticate
        # yet, and reading must not create the key/project. Not
        # cached, so a later append still signs from genesis.
        return Ledger(self.path)

    @property
    def signing_mode(self) -> str | None:
        """'signed', 'legacy-unsigned', or None (empty/new, unsigned
        only until first append). Never creates anything."""
        if self._mode is None:
            try:
                self._resolve(create=False)
            except ValueError:
                return "signed-key-missing"
        return self._mode

    @property
    def signing_warning(self) -> str | None:
        if self.signing_mode == "legacy-unsigned":
            return _LEGACY_UNSIGNED_WARNING
        return None

    def boss_ledger(self) -> Ledger:
        """Ledger to hand the boss loop: signed for signed/new
        projects, honestly unsigned for legacy ones (the boss then
        reports legacy mode itself)."""
        return self._resolve(create=True)

    # -- reading -------------------------------------------------------

    def read_raw_lines(self) -> list[str]:
        if not self.exists():
            return []
        return [
            line
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def read_events(self) -> tuple[list[dict], list[int]]:
        """Return (parsed events, 1-based line numbers that failed to parse)."""
        events: list[dict] = []
        bad_lines: list[int] = []
        for lineno, line in enumerate(self.read_raw_lines(), start=1):
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                bad_lines.append(lineno)
                continue
            if not isinstance(obj, dict):
                bad_lines.append(lineno)
                continue
            events.append(obj)
        return events, bad_lines

    # -- writing / counting / verifying --------------------------------

    def append_event(self, event: dict) -> dict:
        """Append via the real (signed, unless legacy) ledger;
        returns the stored event.

        Raises LedgerError (a ValueError) if the existing chain does
        not verify — history is never extended on top of tampering —
        and ValueError if signed entries cannot be authenticated.
        """
        stored = dict(event)
        stored.setdefault("cost_inr", 0)
        return self._resolve(create=True).append(stored)

    def count_passed(self) -> int:
        """Boss-passed unique task_ids, from the real ledger.

        Signed projects count only signature-valid boss verdicts, so
        a forged unsigned boss PASS never inflates the number.
        Verifies the chain first and raises on tampering. Worker
        self-PASS entries never count (see baithak.ledger).
        """
        return self._resolve(create=False).count_passed()

    def head_hash(self) -> str:
        return self._resolve(create=False).head_hash()

    def verify(self) -> tuple[bool, str]:
        """Real hash-chain (+ boss signature) verify.

        Returns (ok, bilingual detail). Legacy unsigned ledgers
        verify with an explicit warning; signed ledgers fail on a
        forged/unsigned boss verdict or a missing/invalid key.
        """
        if not self.exists():
            return False, (
                "ledger file nahi mili / ledger file not found; "
                "pehle 'baithak init' chalao / run 'baithak init' first"
            )
        try:
            result = self._resolve(create=False).verify()
        except ValueError as exc:
            return False, str(exc)
        if result.ok:
            detail = (
                f"{result.entries} events, chain sahi hai "
                f"/ {result.entries} events, chain intact; "
                f"boss-passed tasks {self.count_passed()}; "
                f"head {result.head_hash[:8]}"
            )
            if self._mode == "signed":
                detail += ("; boss signatures sahi hain "
                           "/ boss signatures verified")
            elif self._mode == "legacy-unsigned":
                detail += "; " + _LEGACY_UNSIGNED_WARNING
            return True, detail
        errors = "; ".join(result.errors) or "chain check fail"
        bad = result.first_bad_seq
        if bad is not None and f"line {bad}" not in errors:
            errors = f"line {bad}: {errors}"
        return False, (
            f"chain tooti hai — {errors} "
            f"/ chain broken — {errors}; "
            "ledger badla gaya hai, forged boss verdict hai, ya "
            "purana format hai / the ledger was tampered with, "
            "contains a forged boss verdict, or is a foreign format"
        )


def _event_hash(event: dict) -> str | None:
    for key in ("hash", "entry_hash", "digest"):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def _event_type(event: dict) -> str:
    for key in ("type", "event", "kind"):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value
    return "?"


def _event_verdict(event: dict) -> str:
    for key in ("verdict", "result", "status"):
        value = event.get(key)
        if isinstance(value, str) and value:
            return value.upper()
    return ""


def _event_cost(event: dict) -> float:
    for key in ("cost_inr", "cost_rupees", "cost"):
        value = event.get(key)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            cleaned = value.replace("₹", "").replace(",", "").strip()
            try:
                return float(cleaned)
            except ValueError:
                return 0.0
    return 0.0


def summarise(events: list[dict]) -> dict:
    """Real counts from ledger events. Zeros stay zeros — never invented."""
    task_ids = {
        str(e["task_id"]) for e in events if e.get("task_id") is not None
    }
    return {
        "events": len(events),
        "tasks": len(task_ids),
        "assigns": sum(1 for e in events if _event_type(e) == "assign"),
        "passes": sum(1 for e in events if _event_verdict(e) == "PASS"),
        "rejects": sum(1 for e in events if _event_verdict(e) == "REJECT"),
        "retries": sum(1 for e in events if _event_type(e) == "retry"),
        "merges": sum(1 for e in events if _event_type(e) == "merge"),
        "cost_inr": sum(_event_cost(e) for e in events),
    }


# =====================================================================
# WorkerAdapter — real mock workers + jail + gates + contracts.
# =====================================================================
def _contract_for(task_id: str, brief: str, outputs: list[str]) -> dict:
    contract = {
        "id": task_id,
        "title": brief,
        "scope_in": list(outputs),
        "scope_out": ["publishing", "pushing", "spending", "ledger edits"],
        "acceptance_criteria": [
            brief,
            "boss gate PASS de tabhi merge / merge only on boss gate PASS",
        ],
        "evidence_required": ["artefact paths", "gate verdict in ledger"],
        "not_done": (
            "Mock worker scope only; asli goal ka kaam boss loop ke "
            "bina nahi / no real goal work without the boss loop"
        ),
        "risk_tier": "R0",
        "budget_inr": 0,
    }
    result = validate_contract(contract)
    if not result["ok"]:
        raise ValueError(
            f"contract galat hai task {task_id} ke liye / invalid contract "
            f"for task {task_id}: {result['errors']}"
        )
    return contract


class WorkerAdapter:
    """Real mock workers (baithak.workers) judged by real gates."""

    def plan_tasks(self, goal: str, team: str,
                   id_prefix: str = "") -> list[dict]:
        # id_prefix run-scopes task ids: ledger counting is by task_id,
        # so reusing "coder" across runs would let a later escalated
        # run un-count an earlier demo PASS for a different task.
        tasks = []
        for base_id, worker, brief, outputs in TEAM_PLANS[team]:
            task_id = f"{id_prefix}{base_id}"
            tasks.append({
                "task_id": task_id,
                "worker": worker,
                "brief": brief,
                "outputs": list(outputs),
                "contract": _contract_for(task_id, brief, outputs),
            })
        return tasks

    @staticmethod
    def _count_with(code: str, text: str) -> int:
        """Really execute the counter code — the gate verdict is measured."""
        namespace: dict = {}
        exec(compile(code, "word_counter.py", "exec"), namespace)  # own mock code only
        return int(namespace["count_words"](text))

    @staticmethod
    def _judge(text: str, *, required_sections=(), measured_ok=True,
               measured_reason="") -> dict:
        """Boss verdict = measured acceptance AND baithak.gates.

        A measured failure rejects outright with its exact reason;
        otherwise the deterministic gates decide PASS/REWORK/REJECT.
        """
        gates = run_gates(text, required_sections=required_sections)
        if not measured_ok:
            return {"verdict": "REJECT", "reason": measured_reason,
                    "gates": gates}
        if gates["verdict"] != "PASS":
            return {"verdict": gates["verdict"],
                    "reason": "; ".join(gates["reasons"]) or gates["verdict"],
                    "gates": gates}
        return {"verdict": "PASS", "reason": "", "gates": gates}

    def _run_worker(self, project: Path, task: dict, *, scenario: str,
                    attempt: int) -> tuple[dict, TaskJail, str]:
        """Run one mock attempt in its jail; return (result, jail, text)."""
        jail = TaskJail(
            project / "work" / task["task_id"] / f"attempt{attempt}",
            task["outputs"],
        )
        result = MockWorker(scenario).run(
            {
                "id": task["task_id"],
                "task_id": task["task_id"],
                "role": task["worker"],
                "title": task["brief"],
                "outputs": task["outputs"],
                "attempt": attempt,
            },
            jail,
        )
        if result["status"] != "submitted":
            raise RuntimeError(
                f"worker {task['worker']} submit nahi kar paya "
                f"/ worker {task['worker']} did not submit: "
                f"{result['status']} {result.get('error') or ''}".strip()
            )
        text = jail.read_text(task["outputs"][0])
        return result, jail, text

    def run_demo(self, project: Path, ledger: LedgerAdapter) -> dict:
        """MVP §4 demo on real modules: 3 mock workers in jails, 1
        disclosed seeded fault, boss gate REJECT, retry with feedback,
        PASS, merge only passed work. Cost ₹0."""
        run_id = uuid.uuid4().hex[:8]
        events: list[dict] = []

        def record(event: dict) -> dict:
            stored = ledger.append_event({"run_id": run_id, **event})
            events.append(stored)
            return stored

        def record_gate(task: dict, judged: dict, result: dict,
                        reason: str = "") -> dict:
            event = {
                "type": "gate",
                "task_id": task["task_id"],
                "worker": task["worker"],
                "verdict": judged["verdict"],
                "actor": "boss",
                "checks_run": judged["gates"]["checks_run"],
                "gates_verdict": judged["gates"]["verdict"],
                "worker_status": result["status"],
                "worker_self_report_trusted": result["self_report"]["trusted"],
                "seeded_fault": result["seeded_fault"],
            }
            if reason or judged["reason"]:
                event["reason"] = reason or judged["reason"]
            return record(event)

        record({"type": "goal", "goal": DEMO_GOAL, "team": "coding",
                "detail": "demo, real mock workers + gates, seeded fault disclosed"})
        tasks = self.plan_tasks(DEMO_GOAL, "coding")
        for task in tasks:
            record({"type": "assign", **task})
        by_id = {task["task_id"]: task for task in tasks}

        # Coder attempt 1: seeded fault (ASCII-only). Disclosed, not hidden.
        sample = "नमस्ते दुनिया hello"
        expected = 3
        result1, _jail1, broken_text = self._run_worker(
            project, by_id["coder"], scenario="seeded_fault", attempt=1)
        got = self._count_with(broken_text, sample)
        if got == expected:  # pragma: no cover - seeded fault must fail
            raise RuntimeError("seeded fault unexpectedly passed; demo is dishonest")
        reason = f"test failed: expected {expected}, got {got} (Devanagari words not counted)"
        judged1 = self._judge(broken_text, measured_ok=False,
                              measured_reason=reason)
        record_gate(by_id["coder"], judged1, result1,
                    reason=reason + "; seeded fault, disclosed; broken file NOT merged")
        print(f"  REJECT (Coder): {reason}")

        # Boss retries with the exact gate feedback attached.
        record({"type": "retry", "task_id": "coder", "worker": "Coder",
                "reason": reason, "detail": "retry with gate feedback"})

        # Attempt 2 for coder; tester and docs run their first attempts.
        attempts = [
            (by_id["coder"], "pass", 2),
            (by_id["tester"], "pass", 1),
            (by_id["docs"], "pass", 1),
        ]
        passed_jails: dict[str, TaskJail] = {}
        for task, scenario, attempt in attempts:
            result, jail, text = self._run_worker(
                project, task, scenario=scenario, attempt=attempt)
            if task["task_id"] == "coder":
                got_fixed = self._count_with(text, sample)
                judged = self._judge(
                    text,
                    measured_ok=got_fixed == expected,
                    measured_reason=(
                        f"test failed: expected {expected}, got {got_fixed}"),
                )
            elif task["task_id"] == "tester":
                judged = self._judge(
                    text,
                    measured_ok=(
                        'assertEqual(count_words("नमस्ते दुनिया hello"), 3)'
                        in text
                    ),
                    measured_reason=(
                        "tester artefact mein Hindi+English assert nahi mila "
                        "/ tester artefact lacks the Hindi+English assertion"),
                )
            else:  # docs: required sections are the measured bar
                judged = self._judge(text, required_sections=("Usage", "Tests"))
            record_gate(task, judged, result)
            if judged["verdict"] != "PASS":
                return {"ok": False, "run_id": run_id,
                        "summary": summarise(events)}
            passed_jails[task["task_id"]] = jail

        # Merge only passed artefacts, copied out of their jails.
        output = project / OUTPUT_DIR
        output.mkdir(parents=True, exist_ok=True)
        for task in tasks:
            name = task["outputs"][0]
            (output / name).write_bytes(passed_jails[task["task_id"]].read_bytes(name))
        summary = summarise(events)
        boss_passed = ledger.count_passed()
        (output / "RESULT.md").write_text(
            "# RESULT — BaithakOS demo\n\n"
            f"Goal: {DEMO_GOAL}\n\n"
            f"- Tasks: {summary['tasks']}\n"
            f"- Rejects: {summary['rejects']} (seeded fault, disclosed)\n"
            f"- Retries: {summary['retries']}\n"
            f"- Passes: {summary['passes']}\n"
            f"- Boss-passed tasks (ledger count_passed): {boss_passed}\n"
            f"- Cost: {_fmt_cost(summary['cost_inr'])}\n"
            "- Workers: baithak.workers MockWorker in baithak.jail TaskJail\n"
            "- Gates: baithak.gates run_gates + measured acceptance check\n"
            "- Merged: word_counter.py, test_word_counter.py, README.md\n"
            "- Rejected attempt kept as proof in work/coder/attempt1/, not merged.\n",
            encoding="utf-8",
        )
        record({"type": "merge", "actor": "boss",
                "detail": "output/word_counter.py, "
                "output/test_word_counter.py, output/README.md, output/RESULT.md"})
        return {"ok": True, "run_id": run_id, "summary": summarise(events),
                "boss_passed": boss_passed}


# =====================================================================
# ProviderWorker — real model provider (Ollama) behind the worker protocol.
# =====================================================================
def _make_ollama_provider():
    """Build the real Ollama provider, importing baithak.providers
    lazily (see the import block: providers pulls in urllib/ssl, which
    must not load for offline commands). Tests patch this seam with a
    fake provider, so no test ever touches the network."""
    if __package__:
        providers = importlib.import_module(".providers", __package__)
    else:  # pragma: no cover - direct script fallback
        providers = importlib.import_module("baithak.providers")
    return providers.OllamaProvider()


def _strip_code_fence(text: str) -> str:
    """Drop one outer ``` fence if the model wrapped the whole file."""
    stripped = text.strip()
    if stripped.startswith("```") and stripped.endswith("```") \
            and len(stripped) > 6:
        lines = stripped.splitlines()
        if len(lines) >= 3:
            return "\n".join(lines[1:-1]).strip() + "\n"
    return text if text.endswith("\n") else text + "\n"


class ProviderWorker:
    """Worker backed by a model provider's ``chat`` (e.g. Ollama).

    One chat call per declared output file; the reply is written into
    the task jail and submitted. The self-report is untrusted exactly
    like the mock worker's — only boss gates decide PASS. A provider
    failure returns status "crashed" with the honest error, never a
    fabricated artefact.
    """

    def __init__(self, provider, goal: str, feedback=None):
        self.provider = provider
        self.goal = goal
        self.feedback = feedback

    def _prompt(self, task: dict, output: str) -> str:
        criteria = task.get("acceptance_criteria") or []
        sections = task.get("required_sections") or []
        lines = [
            f"Goal: {self.goal}",
            f"Task: {task.get('title') or task.get('brief') or ''}",
            f"Output file: {output}",
            "Sirf is ek file ka pura content likho, koi explanation nahi, "
            "koi code fence nahi. / Write only the complete content of "
            "this one file, no explanation, no code fences.",
            "Goal ka exact text file mein shamil karo (code mein comment/"
            "docstring, markdown mein heading). / Include the exact goal "
            "text in the file (comment/docstring in code, heading in "
            "markdown).",
        ]
        if criteria:
            lines.append("Acceptance criteria:")
            lines.extend(f"- {c}" for c in criteria)
        if sections:
            lines.append("Required sections: " + ", ".join(
                str(s) for s in sections))
        feedback = self.feedback or task.get("feedback")
        if feedback:
            reasons = feedback.get("reasons") if isinstance(
                feedback, dict) else None
            if reasons:
                lines.append(
                    "Pichli koshish gate par fail hui, ye fix karo / "
                    "Previous attempt failed the gate, fix these:")
                lines.extend(f"- {r}" for r in reasons)
        return "\n".join(lines)

    def run(self, task: dict, jail: TaskJail, *, timeout_s: float = 120.0) -> dict:
        outputs = list(task.get("outputs") or jail.declared_outputs)
        artefacts = []
        model = getattr(self.provider, "model", None)
        try:
            for output in outputs:
                result = self.provider.chat(
                    [
                        {"role": "system",
                         "content": "Tum BaithakOS ke worker ho. Boss gate "
                                    "tumhara kaam check karega; sach likho, "
                                    "placeholder mat likho. / You are a "
                                    "BaithakOS worker. The boss gate checks "
                                    "your work; write real content, no "
                                    "placeholders."},
                        {"role": "user",
                         "content": self._prompt(task, output)},
                    ],
                    timeout_s=timeout_s,
                )
                text = getattr(result, "text", None)
                if not isinstance(text, str) or not text.strip():
                    raise RuntimeError(
                        "provider ke jawab mein text nahi hai / provider "
                        "reply contained no text")
                model = getattr(result, "model", model)
                written = jail.write_text(output, _strip_code_fence(text))
                artefacts.append({
                    "path": output,
                    "abspath": str(written),
                    "size_bytes": written.stat().st_size,
                })
        except Exception as exc:  # provider down mid-run: honest crash
            return {
                "task_id": task.get("id") or task.get("task_id"),
                "role": task.get("role") or task.get("worker"),
                "attempt": task.get("attempt", 1),
                "provider": getattr(self.provider, "name", "ollama"),
                "model": model,
                "scenario": None,
                "seeded_fault": False,
                "cost_inr": 0,
                "status": "crashed",
                "artefacts": artefacts,
                "artefact_paths": [a["path"] for a in artefacts],
                "error": f"{type(exc).__name__}: {exc}",
                "self_report": {
                    "claimed_status": "crashed",
                    "summary": "Provider fail ho gaya; koi artefact "
                               "banaya nahi gaya. / Provider failed; no "
                               "artefact was fabricated.",
                    "trusted": False,
                },
            }
        return {
            "task_id": task.get("id") or task.get("task_id"),
            "role": task.get("role") or task.get("worker"),
            "attempt": task.get("attempt", 1),
            "provider": getattr(self.provider, "name", "ollama"),
            "model": model,
            "scenario": None,
            "seeded_fault": False,
            "cost_inr": 0,
            "status": "submitted",
            "artefacts": artefacts,
            "artefact_paths": [a["path"] for a in artefacts],
            "error": None,
            "self_report": {
                "claimed_status": "submitted",
                "summary": f"Provider worker ne {len(artefacts)} "
                           "artefact bheje; boss gate check kare. / "
                           f"Provider worker submitted {len(artefacts)} "
                           "artefact(s); boss gate to check.",
                "trusted": False,
                "warning": "Worker self-report is untrusted. The boss "
                           "must verify the artefacts with its own gates "
                           "before merging.",
            },
        }


def make_provider_worker_factory(provider, goal: str):
    """boss worker_factory(task, attempt, feedback) -> ProviderWorker."""
    def factory(task, attempt, feedback):
        return ProviderWorker(provider, goal, feedback=feedback)
    return factory


# =====================================================================
# Commands
# =====================================================================
def _require_project(project: Path) -> LedgerAdapter | None:
    ledger = LedgerAdapter(project)
    if not ledger.exists():
        _err(
            f"project init nahi hai ({project}/{LEDGER_NAME} nahi mila) — "
            "pehle 'baithak init' chalao",
            f"project not initialised ({project}/{LEDGER_NAME} missing) — "
            "run 'baithak init' first",
        )
        return None
    return ledger


def cmd_init(args: argparse.Namespace) -> int:
    project = Path(args.folder)
    ledger = LedgerAdapter(project)
    if ledger.exists() and ledger.read_raw_lines():
        _err(
            "ye project pehle se init hai, ledger overwrite nahi hoga — "
            "naya folder chuno ya wahi project use karo",
            "project already initialised, ledger will not be overwritten — "
            "pick a new folder or use the existing project",
        )
        return 1
    project.mkdir(parents=True, exist_ok=True)
    (project / OUTPUT_DIR).mkdir(exist_ok=True)
    (project / TEMPLATES_DIR).mkdir(exist_ok=True)
    goal_path = project / GOAL_NAME
    if not goal_path.exists():
        goal_text = args.goal or (
            "# Goal / Lakshya\n\n"
            f"{DEMO_GOAL}\n\n"
            "Apna goal yahan likho (Hindi, Hinglish ya English) / "
            "Write your goal here (Hindi, Hinglish or English).\n"
        )
        goal_path.write_text(goal_text.rstrip() + "\n", encoding="utf-8")
    if not ledger.exists():
        ledger.path.touch()
    try:
        ledger.append_event({"type": "init", "actor": "boss",
                             "detail": "project created, cost ₹0"})
    except (OSError, ValueError) as exc:
        _err(f"ledger likh nahi paya: {exc}", f"could not write ledger: {exc}")
        return 1
    _say(
        f"Project ban gaya: {project} (goal.md, ledger.jsonl, output/, templates/)",
        f"Project created: {project} (goal.md, ledger.jsonl, output/, templates/)",
    )
    _say(
        f"Boss signing key {SIGNING_KEY_NAME} mein hai (private, "
        "gitignored) — kabhi commit/share mat karo; boss verdicts "
        "isi se signed hote hain",
        f"Boss signing key is in {SIGNING_KEY_NAME} (private, "
        "gitignored) — never commit or share it; boss verdicts are "
        "signed with it",
    )
    _say(
        "Agla step: 'baithak demo' chalao, ya 'baithak run \"apna goal\"'",
        "Next step: run 'baithak demo', or 'baithak run \"your goal\"'",
    )
    return 0


def _warn_if_legacy_unsigned(ledger: LedgerAdapter) -> None:
    warning = ledger.signing_warning
    if warning:
        print(warning, file=sys.stderr)


def cmd_demo(args: argparse.Namespace) -> int:
    project = Path(args.project)
    ledger = _require_project(project)
    if ledger is None:
        return 1
    _warn_if_legacy_unsigned(ledger)
    _say(f"Demo goal: {DEMO_GOAL}", f"Demo goal: {DEMO_GOAL}")
    _say(
        "Real mock workers + real gates, offline, seeded fault disclosed hai — gate pakdega",
        "Real mock workers + real gates, offline, seeded fault is disclosed — the gate will catch it",
    )
    try:
        result = WorkerAdapter().run_demo(project, ledger)
    except (OSError, ValueError, RuntimeError) as exc:
        _err(f"demo fail ho gaya: {exc}", f"demo failed: {exc}")
        return 1
    s = result["summary"]
    if not result["ok"]:
        _err(
            "demo PASS nahi hua, ledger mein sach likha hai — 'baithak ledger' dekho",
            "demo did not PASS, the truth is in the ledger — see 'baithak ledger'",
        )
        return 1
    _say(
        f"Demo PASS: tasks {s['tasks']}, rejects {s['rejects']}, "
        f"retries {s['retries']}, passes {s['passes']}, cost {_fmt_cost(s['cost_inr'])}",
        f"Demo PASS: tasks {s['tasks']}, rejects {s['rejects']}, "
        f"retries {s['retries']}, passes {s['passes']}, cost {_fmt_cost(s['cost_inr'])}",
    )
    _say(
        "Merged output output/ mein hai; 'baithak verify' se ledger check karo",
        "Merged output is in output/; check the ledger with 'baithak verify'",
    )
    return 0


def _call_boss_runner(runner, project: Path, goal: str, team: str,
                      worker_factory=None):
    """Call the boss entry point with only the arguments it accepts."""
    values = {
        "project": project,
        "project_dir": project,
        "path": project,
        "root": project,
        "goal": goal,
        "team": team,
        # Signed ledger (key loaded/created beside it), never a bare
        # unsigned Ledger: boss verdicts must carry signatures.
        "ledger": LedgerAdapter(project).boss_ledger(),
        "worker_factory": worker_factory,
    }
    try:
        params = inspect.signature(runner).parameters
    except (TypeError, ValueError):
        return runner(project=project, goal=goal, team=team)
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        extra = {"worker_factory": worker_factory} \
            if worker_factory is not None else {}
        return runner(project=project, goal=goal, team=team, **extra)
    if worker_factory is not None and "worker_factory" not in params:
        # Never silently fall back to mock while claiming Ollama ran.
        raise RuntimeError(
            "boss entry point worker_factory nahi leta, isliye Ollama "
            "worker nahi diya ja sakta / boss entry point does not "
            "accept worker_factory, so the Ollama worker cannot be used")
    kwargs = {name: values[name] for name in params if name in values}
    if kwargs:
        return runner(**kwargs)
    positional = [
        p for p in params.values()
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                      inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    return runner(*(project, goal, team)[:len(positional)])


def _boss_result_ok(result) -> bool:
    """Fail closed: only an explicit done/ok/PASS from the boss counts."""
    if isinstance(result, bool):
        return result
    if isinstance(result, dict):
        if "status" in result:  # real baithak.boss result shape
            return (
                result["status"] == "done"
                and isinstance(result.get("total"), int)
                and result["total"] > 0
                and result.get("passed") == result["total"]
            )
        verdict = str(result.get("verdict", "")).upper()
        if verdict and verdict not in ("PASS", "PASS-WITH-NOTES"):
            return False
        if "ok" in result:
            return result["ok"] is True
        return verdict in ("PASS", "PASS-WITH-NOTES")
    return False


def _boss_tasks(tasks: list[dict], goal: str) -> list[dict]:
    """Plan tasks as boss contracts that generic output cannot pass.

    The goal itself is an acceptance criterion and a required section,
    so a mock worker's stock artefact fails the boss gate on an
    arbitrary goal instead of collecting a fake PASS.
    """
    boss_tasks = []
    for task in tasks:
        contract = dict(task["contract"])
        contract["acceptance_criteria"] = [
            *contract["acceptance_criteria"],
            f"Goal pura karo / Fulfil the goal: {goal}",
        ]
        boss_tasks.append({
            **task,
            "contract": contract,
            "required_sections": [goal],
        })
    return boss_tasks


def cmd_run(args: argparse.Namespace) -> int:
    goal = " ".join(args.goal).strip()
    if not goal:
        _err("goal khaali hai — goal likho", "goal is empty — write a goal")
        return 2
    project = Path(args.project)
    ledger = _require_project(project)
    if ledger is None:
        return 1
    _warn_if_legacy_unsigned(ledger)

    provider_name = getattr(args, "provider", "mock")
    worker_factory = None
    if provider_name == "ollama":
        # Health-check the real adapter before recording anything:
        # Ollama down = honest unavailable + exit 1, no fake PASS and
        # no pending goal/tasks written as theatre.
        try:
            provider = _make_ollama_provider()
            health = provider.health()
        except Exception as exc:
            _err(
                f"Ollama provider unavailable hai: {exc} — koi kaam "
                "shuru nahi hua, koi fake PASS nahi likha; 'ollama "
                "serve' chalao ya --provider mock use karo",
                f"Ollama provider is unavailable: {exc} — nothing was "
                "started and no fake PASS was recorded; run "
                "'ollama serve' or use --provider mock",
            )
            return 1
        if not getattr(health, "ok", False):
            detail = str(getattr(health, "detail", "") or "").strip()
            _err(
                "Ollama unavailable hai (health check fail) — koi kaam "
                "shuru nahi hua, koi fake PASS nahi likha; 'ollama "
                "serve' chalao ya --provider mock use karo"
                + (f" [{detail}]" if detail else ""),
                "Ollama is unavailable (health check failed) — nothing "
                "was started and no fake PASS was recorded; run "
                "'ollama serve' or use --provider mock"
                + (f" [{detail}]" if detail else ""),
            )
            return 1
        models = getattr(health, "models", ()) or ()
        _say(
            f"Ollama chal raha hai ({len(models)} model mile), provider "
            "worker boss loop ko diya jayega",
            f"Ollama is running ({len(models)} model(s) found); the "
            "provider worker will be given to the boss loop",
        )
        worker_factory = make_provider_worker_factory(provider, goal)

    # CLI intake record: goal + assignments, whatever happens next.
    run_id = uuid.uuid4().hex[:8]
    try:
        ledger.append_event({"type": "goal", "run_id": run_id, "goal": goal,
                             "team": args.team, "provider": provider_name,
                             "actor": "boss"})
        tasks = WorkerAdapter().plan_tasks(goal, args.team,
                                           id_prefix=f"{run_id}-")
        for task in tasks:
            ledger.append_event({"type": "assign", "run_id": run_id, **task})
    except (OSError, ValueError) as exc:
        _err(f"ledger likh nahi paya: {exc}", f"could not write ledger: {exc}")
        return 1
    _say(f"Goal ledger mein likh diya: {goal}", f"Goal recorded in ledger: {goal}")
    for task in tasks:
        print(f"  [{task['worker']}] {task['brief']}")

    name, runner = _boss_runner()
    if runner is None:
        _err(
            "boss loop abhi available nahi hai (baithak.boss nahi mila) — "
            "goal aur tasks pending hain, koi fake PASS nahi likha",
            "boss loop is not available (baithak.boss not found) — "
            "goal and tasks are pending, no fake PASS was recorded",
        )
        _say(
            "Abhi ke liye 'baithak demo' chalao; haal 'baithak status' se dekho",
            "For now run 'baithak demo'; see state with 'baithak status'",
        )
        return 1

    try:
        if name == "run_boss_loop":  # real baithak.boss entry point
            extra = {"worker_factory": worker_factory} \
                if worker_factory is not None else {}
            result = runner(
                goal,
                _boss_tasks(tasks, goal),
                ledger=ledger.boss_ledger(),
                work_dir=project / "work",
                output_dir=project / OUTPUT_DIR,
                **extra,
            )
        else:  # generic adapter contract: run_goal(project, goal, team)
            result = _call_boss_runner(runner, project, goal, args.team,
                                       worker_factory=worker_factory)
    except Exception as exc:  # boss failed: truth stays in ledger
        _err(
            f"boss loop fail ho gaya: {exc} — koi fake PASS nahi likha",
            f"boss loop failed: {exc} — no fake PASS was recorded",
        )
        return 1

    if isinstance(result, dict):
        for task_result in result.get("tasks") or []:
            if isinstance(task_result, dict):
                print(f"  [{task_result.get('task_id', '?')}] "
                      f"{task_result.get('status', '?')}")
    if _boss_result_ok(result):
        _say(
            f"Boss loop PASS: {goal} — saboot ledger mein hai",
            f"Boss loop PASS: {goal} — evidence is in the ledger",
        )
        return 0
    reason = ""
    if isinstance(result, dict):
        reason = str(result.get("reason") or result.get("status")
                     or result.get("verdict") or "")
    if provider_name == "ollama":
        _err(
            f"boss loop PASS nahi hua{': ' + reason if reason else ''} — "
            "Ollama worker ka kaam boss gate par pass nahi hua, kaam "
            "escalate/blocked hai, koi fake PASS nahi likha; ledger mein "
            "gate reasons dekho, model/goal sudhar kar dobara chalao, "
            "haal 'baithak status' se dekho",
            f"boss loop did not PASS{': ' + reason if reason else ''} — "
            "the Ollama worker's output did not pass the boss gate, work "
            "is escalated/blocked, no fake PASS was recorded; read the "
            "gate reasons in the ledger, improve the model/goal and "
            "retry, see 'baithak status'",
        )
    else:
        _err(
            f"boss loop PASS nahi hua{': ' + reason if reason else ''} — "
            "mock workers asli goal pura nahi kar paye, kaam "
            "escalate/blocked hai, koi fake PASS nahi likha; asli model "
            "ke liye '--provider ollama' chalao (local Ollama chalna "
            "chahiye), haal 'baithak status' se dekho",
            f"boss loop did not PASS{': ' + reason if reason else ''} — "
            "mock workers could not fulfil the real goal, work is "
            "escalated/blocked, no fake PASS was recorded; for a real "
            "model run '--provider ollama' (local Ollama must be "
            "running), see 'baithak status'",
        )
    return 1


def _print_summary(s: dict) -> None:
    _say(
        f"Events {s['events']} · Tasks {s['tasks']} · PASS {s['passes']} · "
        f"REJECT {s['rejects']} · Retries {s['retries']} · Merges {s['merges']} · "
        f"Cost {_fmt_cost(s['cost_inr'])}",
        f"Events {s['events']} · Tasks {s['tasks']} · PASS {s['passes']} · "
        f"REJECT {s['rejects']} · Retries {s['retries']} · Merges {s['merges']} · "
        f"Cost {_fmt_cost(s['cost_inr'])}",
    )


def cmd_status(args: argparse.Namespace) -> int:
    project = Path(args.project)
    ledger = LedgerAdapter(project)
    if not ledger.exists():
        _print_summary(summarise([]))
        _err(
            "ledger nahi mila — pehle 'baithak init' chalao",
            "no ledger found — run 'baithak init' first",
        )
        return 1
    events, bad = ledger.read_events()
    _print_summary(summarise(events))
    if bad:
        _err(
            f"ledger ki line {bad[0]} kharab hai — 'baithak verify' chalao",
            f"ledger line {bad[0]} is malformed — run 'baithak verify'",
        )
        return 1
    # Boss-passed count comes from the real ledger (chain-verified,
    # worker self-PASS never counts). A foreign/hand-written ledger
    # cannot be chain-verified: say so instead of inventing a count.
    ok, detail = ledger.verify()
    if ok:
        _warn_if_legacy_unsigned(ledger)
        _say(
            f"Boss-passed tasks {ledger.count_passed()} "
            "(ledger count_passed; worker self-PASS nahi gina)",
            f"Boss-passed tasks {ledger.count_passed()} "
            "(ledger count_passed; worker self-PASS never counts)",
        )
    elif any("ledger_version" in e for e in events):
        _err(
            f"ledger verify fail — boss-passed count nahi diya: {detail}",
            f"ledger verify failed — no boss-passed count given: {detail}",
        )
        return 1
    else:
        _say(
            "Boss-passed tasks: ? (ye ledger chain-verified nahi hai, "
            "purana/foreign format — count nahi banaya)",
            "Boss-passed tasks: ? (this ledger is not chain-verified, "
            "old/foreign format — no count invented)",
        )
    if not events:
        _say(
            "Abhi koi kaam nahi hua — 'baithak demo' ya 'baithak run' chalao",
            "Nothing has run yet — run 'baithak demo' or 'baithak run'",
        )
    else:
        last = events[-1]
        _say(
            f"Aakhri event: {_event_type(last)} ({last.get('ts', '?')})",
            f"Last event: {_event_type(last)} ({last.get('ts', '?')})",
        )
    return 0


def cmd_ledger(args: argparse.Namespace) -> int:
    project = Path(args.project)
    ledger = LedgerAdapter(project)
    if not ledger.exists():
        _say("Ledger: 0 events", "Ledger: 0 events")
        _err(
            "ledger nahi mila — pehle 'baithak init' chalao",
            "no ledger found — run 'baithak init' first",
        )
        return 1
    events, bad = ledger.read_events()
    shown = events[-args.last:] if args.last else events
    _say(
        f"Ledger: kul {len(events)} events, {len(shown)} dikha raha hoon",
        f"Ledger: {len(events)} events total, showing {len(shown)}",
    )
    for event in shown:
        parts = [f"#{event.get('seq', '?')}", _event_type(event)]
        if event.get("task_id"):
            parts.append(f"task={event['task_id']}")
        if event.get("worker"):
            parts.append(f"worker={event['worker']}")
        verdict = _event_verdict(event)
        if verdict:
            parts.append(verdict)
        parts.append(f"cost={_fmt_cost(_event_cost(event))}")
        short_hash = (_event_hash(event) or "")[:8]
        if short_hash:
            parts.append(f"hash={short_hash}")
        line = " · ".join(parts)
        detail = event.get("reason") or event.get("goal") or event.get("detail")
        if detail:
            line += f" — {detail}"
        print(line)
    if bad:
        _err(
            f"ledger ki line {bad[0]} kharab hai — 'baithak verify' chalao",
            f"ledger line {bad[0]} is malformed — run 'baithak verify'",
        )
        return 1
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    ok, detail = LedgerAdapter(Path(args.project)).verify()
    if ok:
        _say(f"Verify PASS: {detail}", f"Verify PASS: {detail}")
        return 0
    _err(f"Verify FAIL: {detail}", f"Verify FAIL: {detail}")
    return 1


# Static provider catalogue for `baithak models`. Deliberately NOT
# built by importing baithak.providers: that pulls in urllib/ssl and
# would break this command offline (see the import block). Defaults
# mirror baithak.providers (MockProvider model, OllamaProvider
# base_url/model); tests pin them against the real provider so the
# catalogue cannot silently drift.
MODEL_PROVIDERS = (
    {
        "name": "mock",
        "detail": "deterministic offline stand-in, koi asli model nahi "
                  "/ deterministic offline stand-in, not a real model",
        "endpoint": "none (offline)",
        "default_model": "mock-1",
        "cost": "free, ₹0",
        "cli": "default: 'baithak demo', 'baithak run --provider mock'",
    },
    {
        "name": "ollama",
        "detail": "local Ollama, is machine par / local Ollama on "
                  "this machine",
        "endpoint": "http://localhost:11434",
        "default_model": "llama3.2:3b",
        "cost": "free, ₹0 (localhost endpoint inferred free)",
        "cli": "'baithak run --provider ollama' "
               "(health-checked before anything is recorded)",
    },
    {
        "name": "openai-compatible",
        "detail": "koi bhi /v1/chat/completions endpoint (LM Studio, "
                  "llama.cpp server, free tier) / any "
                  "/v1/chat/completions endpoint",
        "endpoint": "none configured in the CLI",
        "default_model": "none configured in the CLI",
        "cost": "localhost inferred free; remote undeclared = "
                "unknown, treated as paid and refused",
        "cli": "library only (baithak.providers.OpenAICompatProvider); "
               "'baithak run' mein abhi wired nahi hai / not wired "
               "into 'baithak run' yet",
    },
)


def cmd_models(args: argparse.Namespace) -> int:
    """List providers + budget-guard status. No network, no project,
    no ledger writes — unless --check asks for Ollama health."""
    _say(f"BaithakOS {__version__} — model providers",
         f"BaithakOS {__version__} — model providers")
    for provider in MODEL_PROVIDERS:
        print(f"  {provider['name']}")
        print(f"    {provider['detail']}")
        print(f"    endpoint: {provider['endpoint']}")
        print(f"    default model: {provider['default_model']}")
        print(f"    cost: {provider['cost']}")
        print(f"    use: {provider['cli']}")
    _say(
        "Budget guard: ON — paid/unknown endpoint request bhejne se "
        "pehle hi hard-refused hai; CLI kabhi allow_paid=True nahi "
        "deta, aur koi env var/config isse chupke se flip nahi karta; "
        "known paid host ko 'free' bolkar bhi nahi ghusaya ja sakta; "
        "429/quota = hard stop, retry ya dusra account nahi",
        "Budget guard: ON — paid/unknown endpoints are hard-refused "
        "before any request is sent; the CLI never passes "
        "allow_paid=True and no env var/config quietly flips this; a "
        "known paid host cannot be relabelled 'free'; 429/quota is a "
        "hard stop, no retry and no second account",
    )
    if not getattr(args, "check", None):
        _say(
            "Network check nahi hua (offline list hai) — Ollama ka "
            "live haal chahiye to 'baithak models --check' chalao",
            "No network check was made (this list is offline) — for "
            "live Ollama health run 'baithak models --check'",
        )
        return 0
    # --check [ollama]: the one network touch, via the same lazy
    # provider seam `run --provider ollama` uses.
    try:
        provider = _make_ollama_provider()
        health = provider.health()
    except Exception as exc:
        _err(
            f"Ollama health check fail: {exc} — 'ollama serve' chalao "
            "ya mock use karo",
            f"Ollama health check failed: {exc} — run 'ollama serve' "
            "or use the mock provider",
        )
        return 1
    if not getattr(health, "ok", False):
        detail = str(getattr(health, "detail", "") or "").strip()
        _err(
            "Ollama unavailable hai (health check fail) — 'ollama "
            "serve' chalao ya mock use karo"
            + (f" [{detail}]" if detail else ""),
            "Ollama is unavailable (health check failed) — run "
            "'ollama serve' or use the mock provider"
            + (f" [{detail}]" if detail else ""),
        )
        return 1
    models = [str(m) for m in (getattr(health, "models", ()) or ())]
    _say(
        f"Ollama health: OK, {len(models)} model mile"
        + (": " + ", ".join(models) if models else
           " (koi model download nahi hai / no model downloaded)"),
        f"Ollama health: OK, {len(models)} model(s) found"
        + (": " + ", ".join(models) if models else
           " (no model downloaded)"),
    )
    return 0


# =====================================================================
# Argument parsing
# =====================================================================
def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"'{value}' number nahi hai / '{value}' is not a number"
        )
    if number <= 0:
        raise argparse.ArgumentTypeError(
            "1 ya zyada rakho / must be 1 or more"
        )
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="baithak",
        description=(
            "BaithakOS — boss-and-ledger multi-agent system, offline, ₹0. "
            "Goal do, workers kaam karenge, gate check karega, ledger sach likhega. / "
            "Give a goal, workers work, the gate checks, the ledger tells the truth."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"baithak {__version__}",
        help="version dikhao aur band karo / show version and exit",
    )
    sub = parser.add_subparsers(dest="command", metavar="command")

    def add_project(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--project", default=".", metavar="DIR",
            help="project folder (default: current) / project folder",
        )

    p_init = sub.add_parser(
        "init",
        help="naya project banao / create a new project",
        description="Naya project banao: goal.md, ledger.jsonl, output/, templates/. "
                    "/ Create a new project.",
    )
    p_init.add_argument("folder", nargs="?", default=".",
                        help="project folder (default: current)")
    p_init.add_argument("--goal", default=None,
                        help="goal text goal.md mein / goal text for goal.md")
    p_init.set_defaults(func=cmd_init)

    p_demo = sub.add_parser(
        "demo",
        help="offline demo chalao (seeded fault, gate REJECT, retry PASS) / run the offline demo",
        description="Offline demo: 3 real mock workers in jails, 1 disclosed "
                    "seeded fault, real gates REJECT, retry, PASS, merge, cost ₹0.",
    )
    add_project(p_demo)
    p_demo.set_defaults(func=cmd_demo)

    p_run = sub.add_parser(
        "run",
        help="goal chalao template team ke saath / run a goal with a template team",
        description="Boss loop (baithak.boss) available ho to goal use do; "
                    "warna goal+tasks pending likho, fake PASS kabhi nahi. "
                    "--provider mock (default, offline) honestly escalates "
                    "on a real goal; --provider ollama health-checks local "
                    "Ollama and gives the boss loop a provider-chat worker. / "
                    "Delegate to the boss loop when available; otherwise record "
                    "goal and tasks as pending, never a fake PASS.",
    )
    p_run.add_argument("goal", nargs="+", help="goal text (Hindi/Hinglish/English)")
    p_run.add_argument("--team", choices=sorted(TEAM_PLANS), default="coding",
                       help="template team (default: coding)")
    p_run.add_argument("--provider", choices=("mock", "ollama"),
                       default="mock",
                       help="worker provider: mock (default, offline, ₹0) "
                            "ya ollama (local Ollama, ₹0) / worker provider")
    add_project(p_run)
    p_run.set_defaults(func=cmd_run)

    p_status = sub.add_parser(
        "status",
        help="haal dekho: tasks, PASS/REJECT, cost / show tasks, verdicts, cost",
        description="Ledger se asli numbers / Real numbers from the ledger.",
    )
    add_project(p_status)
    p_status.set_defaults(func=cmd_status)

    p_ledger = sub.add_parser(
        "ledger",
        help="ledger padho / read the ledger",
        description="Ledger ke events insaan ki bhasha mein / Ledger events, human-readable.",
    )
    p_ledger.add_argument("--last", type=_positive_int, default=None, metavar="N",
                          help="aakhri N events / last N events")
    add_project(p_ledger)
    p_ledger.set_defaults(func=cmd_ledger)

    p_verify = sub.add_parser(
        "verify",
        help="ledger ki hash chain check karo / verify the ledger hash chain",
        description="Hash chain check: tamper hua to FAIL, line number ke saath. "
                    "/ Tampering fails, naming the line.",
    )
    add_project(p_verify)
    p_verify.set_defaults(func=cmd_verify)

    p_models = sub.add_parser(
        "models",
        help="model providers aur budget guard ka haal / model "
             "providers and budget-guard status",
        description="Mock / Ollama / OpenAI-compatible providers aur "
                    "budget guard ka haal, offline list. Network sirf "
                    "--check par (Ollama health). / Providers and "
                    "budget-guard status, listed offline; network "
                    "only with --check (Ollama health).",
    )
    p_models.add_argument(
        "--check", nargs="?", const="ollama", choices=("ollama",),
        default=None, metavar="ollama",
        help="live Ollama health check karo (network) / live Ollama "
             "health check (network)",
    )
    p_models.set_defaults(func=cmd_models)

    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        _err(
            "command chuno: init, demo, run, status, ledger, verify, models",
            "choose a command: init, demo, run, status, ledger, verify, models",
        )
        return 2
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
