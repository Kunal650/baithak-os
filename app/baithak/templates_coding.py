"""Coding template team planner for BaithakOS (Wave 3, Task 19/600).

Stdlib only, offline, deterministic, cost ₹0. This module does not run
workers, call a model, touch the network, or write files. It only turns
one coding goal -- Hindi, Hinglish, or English -- into the three task
contracts of the Coding Team (MVP scope section 6.1):

    Coder   -> <module>.py        (the implementation)
    Tester  -> test_<module>.py   (the objective test gate)
    Docs    -> README.md          (usage example that must actually run)

Determinism (MVP scope F2): same goal + same seed + same module name
always produces a byte-identical plan. There are no timestamps, no
random values, and nothing read from the environment. Task ids are
derived from a SHA-256 of the seed and the goal's exact UTF-8 bytes, so
a different seed (a re-run) gets fresh ids while the same seed
reproduces the same plan exactly.

Goal preservation: the goal text is stored verbatim in ``plan["goal"]``
and in every ``task["goal"]`` -- never stripped, normalised, or
transliterated. Hindi text, including nukta and joiner characters,
survives byte-exact. The raw goal is deliberately *not* embedded in
contract fields: a goal that happens to contain a word like a
placeholder marker must not make its own contract invalid. Workers
receive the verbatim goal through ``task["goal"]`` / ``task["brief"]``.

Every contract is checked with ``baithak.contracts.validate_contract``
before the plan is returned; if this module ever produced an invalid
contract it raises instead of handing the boss a broken plan
(fail closed). Declared outputs live in ``task["outputs"]`` and are
mirrored into the contract's ``scope_in`` -- the only files that worker
may touch. The other workers' outputs are in ``scope_out``.

Plan shape (plain dicts, JSON-serialisable)::

    {"template": "coding", "version": 1, "goal": <verbatim str>,
     "language": "hindi" | "hinglish" | "english", "seed": int,
     "module_name": str, "outputs": [str, ...],
     "tasks": [{"id", "role", "worker", "title", "goal", "brief",
                "outputs", "depends_on", "contract"}, ...]}

``language`` is a deterministic heuristic for display/labelling only
(Devanagari present -> "hindi"; common Hinglish markers -> "hinglish";
otherwise "english"). It never changes the goal text or the tasks.
"""

from __future__ import annotations

import hashlib
import keyword
import re

from .contracts import validate_contract

__all__ = [
    "DEMO_GOAL",
    "ROLES",
    "plan_coding_goal",
    "demo_example",
    "validate_plan",
]

# The MVP demo goal (MVP scope section 4.1), Hinglish on purpose.
DEMO_GOAL = (
    "Ek Hindi word-counter tool banao: Devanagari aur English dono gine, "
    "test ke saath, aur ek chhota README bhi."
)

ROLES = ("coder", "tester", "docs")

_TEMPLATE_VERSION = 1
_DEFAULT_MODULE = "main"
_DEMO_MODULE = "word_counter"
_MODULE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
_WORD_RE = re.compile(r"[a-z]+")
# Latin-script markers that make a goal Hinglish rather than English.
_HINGLISH_MARKERS = frozenset({
    "banao", "bana", "karo", "kar", "chahiye", "wala", "wali", "wale",
    "ke", "ka", "ki", "ko", "se", "saath", "aur", "bhi", "ek", "mein",
    "hai", "ho", "likho", "chalao", "gine", "naam", "chhota",
})
# A goal naming a word counter gets the demo module name, so the demo
# artefacts (word_counter.py / test_word_counter.py) line up with the
# mock workers and the MVP demo scenario.
_WORD_COUNTER_RE = re.compile(
    r"word[\s_-]?counter|शब्द\s*गिन", re.IGNORECASE
)


def _check_goal(goal):
    if not isinstance(goal, str):
        raise TypeError(
            f"goal must be a string, got {type(goal).__name__}")
    if not goal.strip():
        raise ValueError("goal must not be empty or whitespace only")
    if "\x00" in goal:
        raise ValueError("goal must not contain NUL characters")
    try:
        goal.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(
            "goal must be encodable as UTF-8 so it can be preserved "
            "byte-exact") from exc
    return goal


def _check_seed(seed):
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError(f"seed must be an int, got {type(seed).__name__}")
    if seed < 0:
        raise ValueError("seed must be >= 0")
    return seed


def _check_module_name(module_name, goal):
    if module_name is None:
        if _WORD_COUNTER_RE.search(goal):
            return _DEMO_MODULE
        return _DEFAULT_MODULE
    if not isinstance(module_name, str):
        raise TypeError(
            f"module_name must be a string, got {type(module_name).__name__}")
    if not _MODULE_RE.match(module_name) or keyword.iskeyword(module_name):
        raise ValueError(
            "module_name must be a lowercase Python identifier "
            "(letters/digits/underscore, not a keyword), "
            f"got {module_name!r}")
    if module_name.startswith("test_"):
        raise ValueError(
            "module_name must not start with 'test_'; that prefix is "
            "reserved for the Tester output")
    return module_name


def _detect_language(goal):
    if _DEVANAGARI_RE.search(goal):
        return "hindi"
    words = _WORD_RE.findall(goal.casefold())
    if any(word in _HINGLISH_MARKERS for word in words):
        return "hinglish"
    return "english"


def _task_ids(goal, seed):
    digest = hashlib.sha256(
        f"coding\x00{seed}\x00".encode("utf-8") + goal.encode("utf-8")
    ).hexdigest()[:8]
    return {role: f"coding-{digest}-{role}" for role in ROLES}


def _contract(task_id, title, outputs, other_outputs, criteria,
              evidence, not_done):
    return {
        "id": task_id,
        "title": title,
        "scope_in": list(outputs),
        "scope_out": list(other_outputs) + [
            "publishing or pushing anything",
            "spending money",
            "network access",
            "files outside the declared outputs",
        ],
        "acceptance_criteria": list(criteria),
        "evidence_required": list(evidence),
        "not_done": not_done,
        "risk_tier": "R1",
        "budget_inr": 0,
    }


def plan_coding_goal(goal, *, seed=0, module_name=None):
    """Plan a coding goal into Coder/Tester/Docs task contracts.

    ``goal`` is preserved byte-exact. ``seed`` distinguishes re-runs of
    the same goal (same seed -> identical plan, ids included).
    ``module_name`` names the implementation module; by default a
    word-counter goal maps to ``word_counter`` and any other goal to
    ``main``. Returns a fresh plan dict on every call; mutating it
    never affects later calls. Raises TypeError/ValueError on bad
    input, RuntimeError if the generated plan fails its own checks.
    """
    goal = _check_goal(goal)
    seed = _check_seed(seed)
    module = _check_module_name(module_name, goal)
    ids = _task_ids(goal, seed)

    coder_out = [f"{module}.py"]
    tester_out = [f"test_{module}.py"]
    docs_out = ["README.md"]
    all_outputs = coder_out + tester_out + docs_out
    is_word_counter = module == _DEMO_MODULE

    coder_criteria = [
        f"declared output {module}.py exists and is non-empty",
        f"python -m py_compile {module}.py exits 0",
        f"python -c \"import {module}\" exits 0",
        "behaviour described in the verbatim goal is implemented in "
        f"{module}.py, with no placeholder markers and no secrets",
        f"the Tester gate passes: python -m unittest test_{module} -v "
        "exits 0 against this implementation",
    ]
    tester_criteria = [
        f"declared output test_{module}.py exists and is non-empty",
        f"test_{module}.py imports {module} instead of copying its code",
        f"test_{module}.py defines at least 3 test cases covering the "
        "happy path, an edge case, and empty or invalid input",
        f"python -m unittest test_{module} -v exits 0",
        "a deliberately broken implementation makes the suite exit "
        "non-zero, so the gate can actually fail",
    ]
    if is_word_counter:
        coder_criteria.insert(
            3,
            "count_words('नमस्ते दुनिया hello') == 3 and "
            "count_words('') == 0, so Devanagari and English both count",
        )
        tester_criteria.insert(
            3,
            "tests assert count_words('नमस्ते दुनिया hello') == 3, a "
            "Devanagari-only case, an English-only case, and empty "
            "input == 0",
        )
    docs_criteria = [
        "declared output README.md exists and is non-empty",
        "README.md has Usage, Example, and Tests sections",
        "the example command shown in README.md runs and exits 0",
        f"README.md states the exact test command: "
        f"python -m unittest test_{module} -v",
        "README.md contains no placeholder markers and no secrets, "
        "and claims nothing the code does not do",
    ]

    specs = [
        {
            "role": "coder",
            "worker": "Coder",
            "title": f"Coder: implement the coding goal in {module}.py",
            "outputs": coder_out,
            "depends_on": [],
            "criteria": coder_criteria,
            "evidence": [
                "changed file list naming only the declared output",
                f"python -m py_compile {module}.py command and exit code",
                "short note mapping the verbatim goal to what was built",
            ],
            "not_done": (
                "Tests and README are separate tasks; nothing is "
                "published, pushed, or merged by the Coder -- the boss "
                "gate decides pass or fail."),
            "brief": (
                f"Implement the goal in {module}.py only. Stdlib only, "
                "offline, no secrets, no placeholder code."),
        },
        {
            "role": "tester",
            "worker": "Tester",
            "title": f"Tester: objective test gate in test_{module}.py",
            "outputs": tester_out,
            "depends_on": [ids["coder"]],
            "criteria": tester_criteria,
            "evidence": [
                "changed file list naming only the declared output",
                f"python -m unittest test_{module} -v full output and "
                "exit code",
                "test count, and the broken-implementation check result",
            ],
            "not_done": (
                "The Tester does not fix the implementation or weaken "
                "a test to make it pass; a failing gate is reported to "
                "the boss exactly as it failed."),
            "brief": (
                f"Write test_{module}.py against the verbatim goal, "
                "then run it. The tests are the gate: they must fail "
                "on a broken implementation, not just pass on a good "
                "one."),
        },
        {
            "role": "docs",
            "worker": "Docs",
            "title": "Docs: README.md with a runnable usage example",
            "outputs": docs_out,
            "depends_on": [ids["coder"], ids["tester"]],
            "criteria": docs_criteria,
            "evidence": [
                "changed file list naming only the declared output",
                "the README example command as run, with exit code",
                "section list of README.md (Usage, Example, Tests)",
            ],
            "not_done": (
                "Docs does not change code or tests and does not claim "
                "features, users, or results that are not proven by "
                "the passing test gate."),
            "brief": (
                "Write README.md (Usage, Example, Tests) for the "
                "implemented goal. Every command shown must actually "
                "run; write in the goal's language where practical."),
        },
    ]

    tasks = []
    for spec in specs:
        other_outputs = [name for name in all_outputs
                         if name not in spec["outputs"]]
        contract = _contract(
            ids[spec["role"]], spec["title"], spec["outputs"],
            other_outputs, spec["criteria"], spec["evidence"],
            spec["not_done"],
        )
        tasks.append({
            "id": ids[spec["role"]],
            "role": spec["role"],
            "worker": spec["worker"],
            "title": spec["title"],
            "goal": goal,
            "brief": f"Goal (verbatim): {goal}\n{spec['brief']}",
            "outputs": list(spec["outputs"]),
            "depends_on": list(spec["depends_on"]),
            "contract": contract,
        })

    plan = {
        "template": "coding",
        "version": _TEMPLATE_VERSION,
        "goal": goal,
        "language": _detect_language(goal),
        "seed": seed,
        "module_name": module,
        "outputs": list(all_outputs),
        "tasks": tasks,
    }

    check = validate_plan(plan)
    if not check["ok"]:
        raise RuntimeError(
            "coding planner produced an invalid plan (bug, fail "
            f"closed): {check['errors']}")
    return plan


def demo_example():
    """The built-in example: the Hindi word-counter demo goal, planned.

    Returns a fresh plan on every call (see ``plan_coding_goal``).
    """
    return plan_coding_goal(DEMO_GOAL)


def validate_plan(plan):
    """Check a coding plan's structure and every task contract.

    Returns ``{"ok": bool, "errors": [str, ...]}`` and never raises.
    A plan is ok only when: it carries a non-empty verbatim goal, its
    tasks are exactly Coder/Tester/Docs in order, every task declares
    non-empty outputs that are unique across the plan and mirrored in
    its contract's ``scope_in``, dependencies point at earlier tasks,
    the goal is byte-identical in the plan and every task, and every
    contract passes ``baithak.contracts.validate_contract``.
    """
    errors = []
    try:
        if not isinstance(plan, dict):
            return {"ok": False,
                    "errors": [f"plan must be a dict, got "
                               f"{type(plan).__name__}"]}
        goal = plan.get("goal")
        if not isinstance(goal, str) or not goal.strip():
            errors.append("plan goal is missing or empty")
            goal = None
        tasks = plan.get("tasks")
        if not isinstance(tasks, list) or len(tasks) != len(ROLES):
            errors.append(
                f"plan must have exactly {len(ROLES)} tasks "
                f"({', '.join(ROLES)})")
            return {"ok": False, "errors": errors}

        seen_outputs = []
        seen_ids = []
        earlier_ids = []
        for position, (task, role) in enumerate(zip(tasks, ROLES)):
            label = f"task[{position}] ({role})"
            if not isinstance(task, dict):
                errors.append(f"{label} must be a dict")
                continue
            if task.get("role") != role:
                errors.append(
                    f"{label} has role {task.get('role')!r}, "
                    f"expected {role!r}")
            task_id = task.get("id")
            if not isinstance(task_id, str) or not task_id:
                errors.append(f"{label} has no id")
            elif task_id in seen_ids:
                errors.append(f"{label} repeats id {task_id!r}")
            else:
                seen_ids.append(task_id)

            if goal is not None and task.get("goal") != goal:
                errors.append(
                    f"{label} goal is not byte-identical to plan goal")

            outputs = task.get("outputs")
            if (not isinstance(outputs, list) or not outputs
                    or not all(isinstance(name, str) and name
                               for name in outputs)):
                errors.append(f"{label} declares no valid outputs")
                outputs = []
            for name in outputs:
                if name in seen_outputs:
                    errors.append(
                        f"output {name!r} is declared by more than "
                        "one task")
                seen_outputs.append(name)

            depends_on = task.get("depends_on")
            if not isinstance(depends_on, list):
                errors.append(f"{label} depends_on must be a list")
                depends_on = []
            for dep in depends_on:
                if dep not in earlier_ids:
                    errors.append(
                        f"{label} depends on unknown, later, or "
                        f"itself task {dep!r}")
            if isinstance(task_id, str) and task_id:
                earlier_ids.append(task_id)

            contract = task.get("contract")
            result = validate_contract(contract)
            if not result["ok"]:
                for err in result["errors"]:
                    errors.append(
                        f"{label} contract {err['field']}: "
                        f"{err['message']}")
            elif isinstance(contract, dict):
                if contract.get("id") != task_id:
                    errors.append(
                        f"{label} contract id does not match task id")
                if list(contract.get("scope_in") or []) != list(outputs):
                    errors.append(
                        f"{label} contract scope_in does not mirror "
                        "the declared outputs")

        declared = plan.get("outputs")
        if declared is not None and list(declared) != seen_outputs:
            errors.append(
                "plan outputs do not match the tasks' declared outputs")
    except Exception as exc:  # never raise on bad input, fail closed
        errors.append(f"plan could not be checked ({type(exc).__name__})")
    return {"ok": not errors, "errors": errors}

