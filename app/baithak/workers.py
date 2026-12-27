"""Mock worker provider for BaithakOS: deterministic, offline, ₹0.

The mock exists so the whole boss loop -- assign, check, reject, retry,
merge, ledger -- runs and is testable with no model, no network, and no
API key (Wave 1 architecture §5.2, MVP scope F4).  It is a scripted
stand-in for a real worker, and it says so in every result it returns.

Three scenarios, chosen explicitly by the boss, never hidden:

- ``"pass"``         -- writes correct artefacts for the demo task family
                        (Hindi+English word counter, its tests, its README;
                        generic deterministic content for other outputs).
- ``"seeded_fault"`` -- the disclosed demo fault (MVP scope §4.2): the
                        word counter counts ASCII words only, so Devanagari
                        words return 0.  The worker's self-report still
                        claims success.  That lie is the point: it proves
                        the boss gate, not the worker, decides pass/fail.
- ``"timeout"``      -- sleeps past the deadline before writing anything,
                        so the boss's timeout path is exercised for real.
                        A cancelled flag stops the late write: a timed-out
                        attempt must not drop artefacts into the jail after
                        the boss has moved on.

Worker results are *submissions*, never verdicts.  ``status`` is
``"submitted"`` / ``"timed_out"`` / ``"crashed"`` -- a worker cannot mark
itself passed.  The ``self_report`` block carries the worker's own claim
with ``"trusted": False``; the boss must re-run its gates on the raw
artefacts and ignore the claim.

Determinism: same task + same scenario => byte-identical artefacts
(``duration_s`` is measured and will vary; content and hashes will not).
Stdlib only.  No model, no network, no subprocess.
"""

from __future__ import annotations

import hashlib
import threading
import time
from pathlib import Path
from typing import Mapping, Optional

from .jail import TaskJail

__all__ = ["MockWorker", "run_mock_worker", "SCENARIOS"]

SCENARIOS = ("pass", "seeded_fault", "timeout")

DEFAULT_TIMEOUT_S = 30.0
DEFAULT_TIMEOUT_SLEEP_S = 5.0


# --------------------------------------------------------------------------
# Artefact content.  Fixed strings: determinism is a feature (the demo must
# reproduce on camera and in tests), so nothing here embeds a timestamp,
# a random value, or anything read from the environment.
# --------------------------------------------------------------------------

_WORD_COUNTER_GOOD = '''"""Hindi + English word counter (BaithakOS demo artefact).

Counts whitespace-separated tokens that contain at least one letter or
digit, in any script -- Devanagari included.
"""


def count_words(text):
    """Return the number of words in *text* (Hindi and English)."""
    return sum(1 for token in text.split()
               if any(ch.isalnum() for ch in token))


if __name__ == "__main__":
    import sys
    print(count_words(" ".join(sys.argv[1:])))
'''

# The seeded fault: ASCII-only counting.  Devanagari words vanish, so
# count_words("नमस्ते दुनिया hello") == 1 instead of 3.  Disclosed in the
# result dict (seeded_fault: True) and in the demo narration; never a
# hidden trick.
_WORD_COUNTER_ASCII_ONLY = '''"""Word counter (BaithakOS demo artefact, seeded-fault variant)."""

import re


def count_words(text):
    """Return the number of words in *text*."""
    return len(re.findall(r"[A-Za-z]+", text))


if __name__ == "__main__":
    import sys
    print(count_words(" ".join(sys.argv[1:])))
'''

_TEST_WORD_COUNTER = '''"""Tests for word_counter: Hindi and English both count."""

import unittest

from word_counter import count_words


class TestCountWords(unittest.TestCase):
    def test_hindi_and_english(self):
        self.assertEqual(count_words("नमस्ते दुनिया hello"), 3)

    def test_hindi_only(self):
        self.assertEqual(count_words("नमस्ते दुनिया"), 2)

    def test_english_only(self):
        self.assertEqual(count_words("hello brave world"), 3)

    def test_empty(self):
        self.assertEqual(count_words(""), 0)

    def test_punctuation_is_not_a_word(self):
        self.assertEqual(count_words("नमस्ते , दुनिया !"), 2)


if __name__ == "__main__":
    unittest.main()
'''

_README = """# Hindi Word Counter

Ek chhota tool jo Hindi (Devanagari) aur English dono ke shabd ginta hai.
A small tool that counts words in Hindi (Devanagari) and English alike.

## Usage

```bash
python word_counter.py "नमस्ते दुनिया hello"
# 3
```

```python
from word_counter import count_words

count_words("नमस्ते दुनिया hello")  # 3
```

## Tests

```bash
python -m unittest test_word_counter -v
```
"""


def _generic_content(rel_path: str, task: Mapping) -> str:
    """Deterministic content for outputs outside the demo family."""
    title = str(task.get("title") or task.get("id") or task.get("task_id") or "task")
    name = Path(rel_path).name
    if name.endswith(".py"):
        return (
            f'"""Mock artefact for task: {title}."""\n\n\n'
            f"def main():\n"
            f'    return {title!r}\n'
        )
    if name.endswith((".md", ".markdown")):
        return f"# {title}\n\nMock artefact produced offline by the BaithakOS mock worker.\n"
    return f"Mock artefact for task: {title}\n"


def _content_for(rel_path: str, task: Mapping, scenario: str) -> str:
    name = Path(rel_path).name
    if name == "word_counter.py":
        return _WORD_COUNTER_ASCII_ONLY if scenario == "seeded_fault" else _WORD_COUNTER_GOOD
    if name.startswith("test_") and name.endswith(".py"):
        return _TEST_WORD_COUNTER
    if name.lower().startswith("readme"):
        return _README
    return _generic_content(rel_path, task)


class MockWorker:
    """A scripted worker.  One instance = one scenario configuration."""

    provider = "mock"
    model = None
    cost_inr = 0

    def __init__(
        self,
        scenario: str = "pass",
        *,
        timeout_sleep_s: float = DEFAULT_TIMEOUT_SLEEP_S,
    ) -> None:
        if scenario not in SCENARIOS:
            raise ValueError(
                f"unknown mock scenario {scenario!r}; expected one of {SCENARIOS}"
            )
        if timeout_sleep_s <= 0:
            raise ValueError("timeout_sleep_s must be positive")
        self.scenario = scenario
        self.timeout_sleep_s = timeout_sleep_s

    def health(self) -> dict:
        """Provider health, same shape a real provider would report."""
        return {
            "provider": self.provider,
            "reachable": True,
            "model": None,
            "cost_inr": 0,
            "note": "scripted mock; no model, no network",
        }

    def run(
        self,
        task: Mapping,
        jail: TaskJail,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> dict:
        """Run one attempt inside ``jail``; return the submission dict.

        The work runs on a daemon thread joined with ``timeout_s`` so the
        timeout path is the same code path a slow real worker would hit.
        On timeout the attempt is cancelled before any write can land.
        """
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        outputs = list(task.get("outputs") or jail.declared_outputs)
        if self.scenario == "seeded_fault" and not any(
            Path(p).name == "word_counter.py" for p in outputs
        ):
            # Refuse to fake it: the seeded fault is specifically the
            # ASCII-only word counter.  Asking for it on a task with no
            # such artefact would silently produce a "pass" in disguise.
            raise ValueError(
                "seeded_fault scenario needs a word_counter.py output; "
                f"task outputs are {outputs}"
            )

        cancelled = threading.Event()
        outcome: dict = {}

        def _work() -> None:
            try:
                if self.scenario == "timeout":
                    # Sleep first, write never (cancel check below).  The
                    # wait is interruptible so a cancelled attempt ends
                    # promptly instead of lingering.
                    cancelled.wait(self.timeout_sleep_s)
                if cancelled.is_set():
                    outcome["status"] = "cancelled"
                    return
                artefacts = []
                for rel in outputs:
                    data = _content_for(str(rel), task, self.scenario).encode("utf-8")
                    written = jail.write_bytes(str(rel), data)
                    artefacts.append(
                        {
                            "path": str(rel),
                            "abspath": str(written),
                            "size_bytes": len(data),
                            "sha256": hashlib.sha256(data).hexdigest(),
                        }
                    )
                outcome["status"] = "submitted"
                outcome["artefacts"] = artefacts
            except Exception as exc:  # jail refusal, IO error, anything
                outcome["status"] = "crashed"
                outcome["error"] = f"{type(exc).__name__}: {exc}"

        started = time.monotonic()
        thread = threading.Thread(target=_work, daemon=True, name="baithak-mock-worker")
        thread.start()
        thread.join(timeout_s)
        duration = time.monotonic() - started

        if thread.is_alive():
            cancelled.set()
            status, artefacts, error = "timed_out", [], (
                f"worker exceeded timeout of {timeout_s}s"
            )
        else:
            status = outcome.get("status", "crashed")
            if status == "cancelled":  # only via the timeout path above
                status = "timed_out"
            artefacts = outcome.get("artefacts", [])
            error = outcome.get("error")

        return {
            "task_id": task.get("id") or task.get("task_id"),
            "role": task.get("role"),
            "attempt": task.get("attempt", 1),
            "provider": self.provider,
            "model": None,
            "scenario": self.scenario,
            "seeded_fault": self.scenario == "seeded_fault",
            "cost_inr": 0,
            # A worker submits; only the boss passes or rejects.
            "status": status,
            "artefacts": artefacts,
            "artefact_paths": [a["path"] for a in artefacts],
            "duration_s": round(duration, 6),
            "error": error,
            "self_report": {
                # Deliberately claims success even in the seeded-fault
                # scenario.  Boss: do not trust this; re-run the gates.
                "claimed_status": "passed" if status == "submitted" else status,
                "summary": (
                    f"Mock worker ({self.scenario}) wrote "
                    f"{len(artefacts)} artefact(s); all checks pass."
                    if status == "submitted"
                    else f"Mock worker ({self.scenario}) did not submit."
                ),
                "trusted": False,
                "warning": (
                    "Worker self-report is untrusted. The boss must verify "
                    "the artefacts with its own gates before merging."
                ),
            },
        }


def run_mock_worker(
    task: Mapping,
    jail: TaskJail,
    *,
    scenario: str = "pass",
    timeout_s: float = DEFAULT_TIMEOUT_S,
    timeout_sleep_s: float = DEFAULT_TIMEOUT_SLEEP_S,
) -> dict:
    """Convenience one-shot: ``MockWorker(scenario).run(task, jail)``."""
    worker = MockWorker(scenario, timeout_sleep_s=timeout_sleep_s)
    return worker.run(task, jail, timeout_s=timeout_s)
