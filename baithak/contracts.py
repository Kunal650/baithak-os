"""Task-contract validation for BaithakOS (Wave 2, Task 10/600).

Stdlib only. A contract is the written agreement the boss checks a worker
against (see wave1/07-quality-security.md section 2): no contract, no task;
no "not done" field, automatic rework.

Canonical contract fields:
    id                  str, e.g. "W2-010"
    title               str, one line, outcome not activity
    scope_in            non-empty list[str] -- files/dirs the worker may touch
    scope_out           non-empty list[str] -- explicitly forbidden things
    acceptance_criteria non-empty list[str] -- boss-checkable, written first
    evidence_required   str or non-empty list[str] -- proof the worker hands back
    not_done            str or non-empty list[str] -- limits / what was NOT done
    risk_tier           "R0" | "R1" | "R2" | "R3"
    budget_inr          int >= 0 (whole rupees; bool/float are garbar)

Wave-1 template aliases are accepted and mapped to the canonical names:
``task_id`` -> ``id``, ``acceptance`` -> ``acceptance_criteria``, and a nested
``budget: {"money_inr": N}`` -> ``budget_inr``. If both spellings are present
they must agree.

``validate_contract`` NEVER raises, whatever it is handed. It returns::

    {"ok": bool,
     "errors":   [{"field": str, "code": str, "message": str}, ...],
     "warnings": [{"field": str, "code": str, "message": str}, ...]}

``ok`` is True only when ``errors`` is empty. Warnings never block; they are
boss notes (e.g. more than ~7 acceptance criteria usually means split the
task). Errors are sorted deterministically by (field, code, message).

Every string anywhere in the contract (known fields, unknown fields,
nested values, and keys) is also secret-scanned: contract text such as the
title is ledgered, so a credential pasted into any field is an error with
code ``secret_in_contract``. The suspected value is never echoed in an
error or warning message.
"""

from __future__ import annotations

import re

__all__ = [
    "REQUIRED_FIELDS",
    "RISK_TIERS",
    "validate_contract",
    "is_valid_contract",
    "example_contract",
]

REQUIRED_FIELDS = (
    "id",
    "title",
    "scope_in",
    "scope_out",
    "acceptance_criteria",
    "evidence_required",
    "not_done",
    "risk_tier",
    "budget_inr",
)

RISK_TIERS = ("R0", "R1", "R2", "R3")

# Wave-1 YAML template spellings -> canonical field name.
_ALIASES = {
    "task_id": "id",
    "acceptance": "acceptance_criteria",
}

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_PLACEHOLDER_RE = re.compile(
    r"\b(TODO|FIXME|TBD|XXX|lorem\s+ipsum)\b", re.IGNORECASE
)
# A "not done" / evidence value that says nothing is the same as missing:
# the worker did not look, or is hiding something (gate doc section 2.2).
_VAGUE_VALUES = {"", "-", "none", "nothing", "nil", "n/a", "na", "no", "ok", "done"}

# Secret scan (Wave 5, Task 36): same credential shapes the gates reject in
# worker output (baithak.gates.check_secrets), applied to contract text
# before any of it can reach the ledger. Kept local so contracts stays a
# standalone low-level module. Values are never echoed in findings.
_SECRET_PATTERNS = [
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36,}\b"
               r"|\bgithub_pat_[A-Za-z0-9_]{40,}\b"),
    re.compile(r"\bsk-(proj-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}"
               r"\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}\b"),
]
# Generic assignment shape; the leading (?:\b|_) also catches prefixed
# names such as a client-prefixed secret name. Merely mentioning a
# credential word (no assignment) is not flagged.
_GENERIC_SECRET_RE = re.compile(
    r"(?i)(?:\b|_)(api[_-]?key|secret|password|passwd|access[_-]?token"
    r"|auth[_-]?token)\s*[:=]\s*['\"]?([^\s'\"]{8,})"
)
# Assigned values that are obviously not real secrets (as in gates).
_SAFE_VALUE_PREFIXES = (
    "example", "your-", "your_", "redacted", "***", "<", "${", "{{", "{",
    "os.environ", "environ", "none", "null", "placeholder", "changeme",
    "xxxx", "test-", "fake-", "dummy",
)


def _err(errors, field, code, message):
    errors.append({"field": field, "code": code, "message": message})


def _warn(warnings, field, code, message):
    warnings.append({"field": field, "code": code, "message": message})


def _type_name(value):
    return type(value).__name__


def _contains_secret(text):
    """True if ``text`` carries a credential-shaped string."""
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            return True
    for match in _GENERIC_SECRET_RE.finditer(text):
        if not match.group(2).casefold().startswith(_SAFE_VALUE_PREFIXES):
            return True
    return False


def _safe_repr(value):
    """``repr(value)`` for messages, redacted if it would echo a secret."""
    try:
        text = repr(value)
    except Exception:
        return "'[unreadable]'"
    if _contains_secret(text):
        return "'[redacted]'"
    return text


def _scan_contract_secrets(errors, contract):
    """Flag a secret in any contract string, key, or nested value.

    Field labels use canonical names (aliases mapped) and ``field[i]``
    for list items, matching the other checks. A secret-shaped key is
    reported against its parent field so the key itself is never echoed.
    Iterative with a path set, so cyclic/deeply nested input cannot hang
    or blow the stack.
    """
    def flag(field):
        _err(errors, field, "secret_in_contract",
             f"{field} contains a possible secret; remove it and rotate "
             "it if real -- contract text goes into the public ledger "
             "(value not echoed)")

    # Stack entries: (value, field_label, is_exit_marker).
    stack = [(contract, "$", False)]
    on_path = set()
    while stack:
        value, field, is_exit = stack.pop()
        if is_exit:
            on_path.discard(id(value))
            continue
        if isinstance(value, str):
            if _contains_secret(value):
                flag(field)
            continue
        if not isinstance(value, (dict, list, tuple)):
            continue
        if id(value) in on_path:
            continue
        on_path.add(id(value))
        stack.append((value, field, True))
        children = []
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(key, str):
                    if _contains_secret(key):
                        flag(field)
                        label = "[redacted]"
                    else:
                        label = _ALIASES.get(key, key) if field == "$" else key
                else:
                    label = "[redacted]"
                child = label if field == "$" else f"{field}.{label}"
                children.append((item, child, False))
        else:
            for i, item in enumerate(value):
                children.append((item, f"{field}[{i}]", False))
        for item, child, _ in reversed(children):
            if len(child) > 120:  # adversarial nesting; keep labels bounded
                child = field
            stack.append((item, child, False))


def _check_text(errors, field, value, *, max_len=None):
    """Validate a required non-empty string. Returns the stripped str or None."""
    if not isinstance(value, str):
        _err(errors, field, "wrong_type",
             f"{field} must be a string, got {_type_name(value)}")
        return None
    text = value.strip()
    if not text:
        _err(errors, field, "empty", f"{field} must not be empty")
        return None
    if max_len is not None and len(text) > max_len:
        _err(errors, field, "too_long",
             f"{field} is {len(text)} chars; keep it under {max_len}")
    if _PLACEHOLDER_RE.search(text):
        _err(errors, field, "placeholder",
             f"{field} contains placeholder text (TODO/TBD/...); "
             "write the real value before work starts")
    return text


def _check_str_list(errors, warnings, field, value, *, allow_str=False):
    """Validate a non-empty list of non-empty strings.

    Returns a list of stripped strings, or None if unusable. With
    ``allow_str`` a single non-empty string counts as a one-item list.
    """
    if allow_str and isinstance(value, str):
        text = _check_text(errors, field, value)
        return [text] if text is not None else None
    if not isinstance(value, (list, tuple)):
        want = "a string or list of strings" if allow_str else "a list of strings"
        _err(errors, field, "wrong_type",
             f"{field} must be {want}, got {_type_name(value)}")
        return None
    if len(value) == 0:
        _err(errors, field, "empty", f"{field} must not be an empty list")
        return None
    items = []
    usable = True
    for i, item in enumerate(value):
        checked = _check_text(errors, f"{field}[{i}]", item)
        if checked is None:
            usable = False
        else:
            items.append(checked)
    if not usable:
        return None
    seen = set()
    for item in items:
        key = item.casefold()
        if key in seen:
            _warn(warnings, field, "duplicate_item",
                  f"{field} repeats {_safe_repr(item)}; duplicates hide missing items")
        seen.add(key)
    return items


def _resolve_aliases(contract, errors, warnings):
    """Return a dict keyed by canonical names; flag conflicting aliases."""
    resolved = {}
    for key, value in contract.items():
        if not isinstance(key, str):
            _err(errors, "$", "wrong_type",
                 f"contract keys must be strings, got {_type_name(key)} key")
            continue
        canonical = _ALIASES.get(key, key)
        if canonical in resolved and resolved[canonical] != value:
            _err(errors, canonical, "conflicting_alias",
                 f"{_safe_repr(key)} and its alias disagree; keep one spelling, one value")
            continue
        resolved[canonical] = value
    # Nested Wave-1 budget: {"budget": {"money_inr": 0}} -> budget_inr.
    budget = resolved.get("budget")
    if isinstance(budget, dict) and "money_inr" in budget:
        if "budget_inr" in resolved and resolved["budget_inr"] != budget["money_inr"]:
            _err(errors, "budget_inr", "conflicting_alias",
                 "budget.money_inr and budget_inr disagree; keep one value")
        else:
            resolved.setdefault("budget_inr", budget["money_inr"])
    return resolved


def validate_contract(contract):
    """Validate a task contract dict. Never raises; see module docstring."""
    errors, warnings = [], []
    try:
        if not isinstance(contract, dict):
            _err(errors, "$", "not_a_dict",
                 f"contract must be a dict, got {_type_name(contract)}")
            return _result(errors, warnings)

        _scan_contract_secrets(errors, contract)

        fields = _resolve_aliases(contract, errors, warnings)

        for name in REQUIRED_FIELDS:
            if name not in fields:
                _err(errors, name, "missing",
                     f"{name} is required; no contract field, no task")
        for name in sorted(set(fields) - set(REQUIRED_FIELDS) - {"budget"}):
            _warn(warnings,
                  "[redacted]" if _contains_secret(name) else name,
                  "unknown_field",
                  f"{_safe_repr(name)} is not a contract field; boss ignores it")

        # id / title ------------------------------------------------------
        if "id" in fields:
            task_id = _check_text(errors, "id", fields["id"], max_len=64)
            if task_id is not None and not _ID_RE.match(task_id):
                _err(errors, "id", "bad_format",
                     "id must look like 'W2-010' (letters/digits/._-, "
                     "no spaces or slashes) so it matches the ledger")
        if "title" in fields:
            _check_text(errors, "title", fields["title"], max_len=200)

        # scope -----------------------------------------------------------
        scope_in = scope_out = None
        if "scope_in" in fields:
            scope_in = _check_str_list(errors, warnings, "scope_in",
                                       fields["scope_in"])
        if "scope_out" in fields:
            scope_out = _check_str_list(errors, warnings, "scope_out",
                                        fields["scope_out"])
        if scope_in and scope_out:
            overlap = sorted({s.casefold() for s in scope_in}
                             & {s.casefold() for s in scope_out})
            for item in overlap:
                _err(errors, "scope_out", "scope_overlap",
                     f"{_safe_repr(item)} is in both scope_in and scope_out; "
                     "a worker cannot obey both")

        # acceptance / evidence / not_done --------------------------------
        if "acceptance_criteria" in fields:
            criteria = _check_str_list(errors, warnings, "acceptance_criteria",
                                       fields["acceptance_criteria"])
            if criteria is not None and len(criteria) > 7:
                _warn(warnings, "acceptance_criteria", "too_many_criteria",
                      f"{len(criteria)} acceptance criteria; over ~7 usually "
                      "means split the task (big tasks hide failures)")
        for name in ("evidence_required", "not_done"):
            if name in fields:
                items = _check_str_list(errors, warnings, name, fields[name],
                                        allow_str=True)
                if items is not None and all(
                        item.casefold() in _VAGUE_VALUES for item in items):
                    _err(errors, name, "vague_value",
                         f"{name} says nothing ({_safe_repr(items[0])}); state the real "
                         "evidence/limits -- a missing limits section is "
                         "automatic REWORK")

        # risk tier / budget ----------------------------------------------
        tier = fields.get("risk_tier")
        if "risk_tier" in fields and tier not in RISK_TIERS:
            _err(errors, "risk_tier", "bad_value",
                 f"risk_tier must be one of {', '.join(RISK_TIERS)}, "
                 f"got {_safe_repr(tier)}; the boss sets the tier, workers never "
                 "downgrade it")
        budget = fields.get("budget_inr")
        if "budget_inr" in fields:
            if isinstance(budget, bool) or not isinstance(budget, int):
                _err(errors, "budget_inr", "wrong_type",
                     f"budget_inr must be an int of whole rupees, got "
                     f"{_type_name(budget)}; float/bool money is garbar")
            elif budget < 0:
                _err(errors, "budget_inr", "negative",
                     "budget_inr must be >= 0")
            elif budget > 0 and tier in RISK_TIERS and tier != "R3":
                _err(errors, "budget_inr", "budget_requires_r3",
                     f"budget_inr={budget} spends money, which is R3 "
                     f"(explicit approval for the exact spend); tier is {tier}")
    except Exception as exc:  # never raise on bad input, however exotic
        _err(errors, "$", "unreadable",
             f"contract could not be read ({_type_name(exc)}); fail closed")
    return _result(errors, warnings)


def _result(errors, warnings):
    key = lambda e: (e["field"], e["code"], e["message"])  # noqa: E731
    errors = sorted(errors, key=key)
    warnings = sorted(warnings, key=key)
    return {"ok": not errors, "errors": errors, "warnings": warnings}


def is_valid_contract(contract):
    """True only if ``validate_contract`` reports no errors. Never raises."""
    return validate_contract(contract)["ok"]


def example_contract():
    """A minimal valid contract (also the shape workers should copy)."""
    return {
        "id": "W2-010",
        "title": "Task contract validator + quality-gate runner",
        "scope_in": ["app/baithak/contracts.py", "app/baithak/gates.py",
                     "app/tests/test_contracts_gates.py"],
        "scope_out": ["publishing", "pushing", "spending", "other modules"],
        "acceptance_criteria": [
            "unittest suite for contracts+gates exits 0",
            "bad input returns structured errors, never raises",
        ],
        "evidence_required": ["changed file list", "exact test command + output"],
        "not_done": "No CLI wiring yet; boss merges after re-running tests.",
        "risk_tier": "R1",
        "budget_inr": 0,
    }
