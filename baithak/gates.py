"""Deterministic quality gates for BaithakOS (Wave 2, Task 10/600).

Stdlib only, offline, no model calls: the same input always gives the same
verdict, so the boss can re-run a gate and get the worker's exact result
(wave1/07-quality-security.md section 4, wave1/03-mvp-scope.md F6).

Checks:
    required_sections  named headings present and non-empty
    placeholders       TODO/FIXME/TBD/lorem-ipsum/template-marker scan
    secrets            known credential shapes + generic key=value secrets
    hindi_integrity    NFC + Devanagari nukta structure (flag, NEVER auto-fix)
    claims             claim numbers vs ledger numbers

Verdict: any "reject"-severity finding -> REJECT; else any "rework" finding
-> REWORK; else PASS. Secrets and false claim numbers reject outright;
fixable garbar (missing section, placeholder, corrupted Hindi) is rework.

Every function returns plain JSON-serialisable dicts/lists and never raises
on bad input -- unreadable input fails closed as REJECT. Secret findings
name the pattern and line only; the matched value is never echoed back.

``allowlist`` (boss-controlled substrings): lines containing one are skipped
by the placeholder/secret scans. Needed when scanning this file itself,
whose regexes necessarily contain the words they hunt for.
"""

from __future__ import annotations

import re
import unicodedata

__all__ = [
    "PASS", "REWORK", "REJECT",
    "check_required_sections",
    "check_placeholders",
    "check_secrets",
    "check_hindi_integrity",
    "check_claims_vs_ledger",
    "check_claim_text",
    "run_gates",
]

PASS, REWORK, REJECT = "PASS", "REWORK", "REJECT"


def _finding(check, severity, code, message, line=None):
    return {"check": check, "severity": severity, "code": code,
            "message": message, "line": line}


def _bad_input(check, what, value):
    return [_finding(check, "reject", "bad_input",
                     f"{what} must be text, got {type(value).__name__}; "
                     "cannot verify, fail closed")]


def _lines(text):
    return text.splitlines()


def _allowlisted(line, allowlist):
    return any(isinstance(a, str) and a and a in line for a in allowlist or ())


# --------------------------------------------------------------------------
# Required sections
# --------------------------------------------------------------------------

def _norm_heading(line):
    """Normalise a line for heading comparison (not for display)."""
    text = line.strip().lstrip("#").strip()
    text = re.sub(r"^\d+[.)]\s*", "", text)          # "1. Scope" -> "Scope"
    text = text.strip("*_` ").rstrip(":").strip()
    return re.sub(r"\s+", " ", text).casefold()


def check_required_sections(text, required_sections):
    """Each required section must appear as a heading with a non-empty body.

    A heading is a markdown ``#`` line, a line equal to the section name, or
    ``Name: body...`` on one line. Matching is case-insensitive.
    """
    check = "required_sections"
    if not isinstance(text, str):
        return _bad_input(check, "text", text)
    if required_sections is None:
        required_sections = ()
    if isinstance(required_sections, str) or not isinstance(
            required_sections, (list, tuple)):
        return [_finding(check, "reject", "bad_input",
                         "required_sections must be a list of section names")]
    lines = _lines(text)
    findings = []
    for section in required_sections:
        if not isinstance(section, str) or not section.strip():
            findings.append(_finding(
                check, "reject", "bad_input",
                f"section name must be a non-empty string, got {section!r}"))
            continue
        want = _norm_heading(section)
        found_at = None
        inline_body = ""
        for i, line in enumerate(lines):
            norm = _norm_heading(line)
            if norm == want:
                found_at = i
                break
            if norm.startswith(want + ":"):
                found_at = i
                inline_body = line.split(":", 1)[1].strip()
                break
            if line.lstrip().startswith("#") and want in norm:
                found_at = i
                break
        if found_at is None:
            findings.append(_finding(
                check, "rework", "missing_section",
                f"required section {section!r} is missing"))
            continue
        if inline_body:
            continue
        body = []
        for line in lines[found_at + 1:]:
            if line.lstrip().startswith("#"):
                break
            if line.strip():
                body.append(line.strip())
        if not body:
            findings.append(_finding(
                check, "rework", "empty_section",
                f"section {section!r} is present but empty",
                line=found_at + 1))
    return findings


# --------------------------------------------------------------------------
# Placeholder scan
# --------------------------------------------------------------------------

_PLACEHOLDER_PATTERNS = [
    ("todo_marker", re.compile(r"\b(TODO|FIXME|TBD|XXX)\b", re.IGNORECASE)),
    ("lorem_ipsum", re.compile(r"lorem\s+ipsum", re.IGNORECASE)),
    ("placeholder_word", re.compile(r"\bplaceholder\b", re.IGNORECASE)),
    ("template_braces", re.compile(r"\{\{[^}]{1,80}\}\}")),
    ("insert_marker", re.compile(r"<\s*insert\b|\[\s*insert\b", re.IGNORECASE)),
    ("your_here", re.compile(r"\byour[-_ ][a-z0-9-_ ]{1,40}[-_ ]here\b",
                             re.IGNORECASE)),
    ("coming_soon", re.compile(r"\bcoming\s+soon\b", re.IGNORECASE)),
]


def check_placeholders(text, allowlist=()):
    """Flag unfinished-work markers. Severity: rework (fixable garbar)."""
    check = "placeholders"
    if not isinstance(text, str):
        return _bad_input(check, "text", text)
    findings = []
    for i, line in enumerate(_lines(text), start=1):
        if _allowlisted(line, allowlist):
            continue
        for code, pattern in _PLACEHOLDER_PATTERNS:
            match = pattern.search(line)
            if match:
                findings.append(_finding(
                    check, "rework", code,
                    f"placeholder {match.group(0)!r} left in output; "
                    "finish it or delete it", line=i))
    return findings


# --------------------------------------------------------------------------
# Secret scan (values are never echoed in findings)
# --------------------------------------------------------------------------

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
    r"(?i)\b(api[_-]?key|secret|password|passwd|access[_-]?token|auth[_-]?token)"
    r"\s*[:=]\s*['\"]?([^\s'\"]{8,})"
)
# Values that are obviously not real secrets.
_SAFE_VALUE_PREFIXES = (
    "example", "your-", "your_", "redacted", "***", "<", "${", "{{", "{",
    "os.environ", "environ", "none", "null", "placeholder", "changeme",
    "xxxx", "test-", "fake-", "dummy",
)


def check_secrets(text, allowlist=()):
    """Flag credential-shaped strings. Severity: reject (S1, stop everything).

    Findings name pattern + line only -- the value itself never appears.
    """
    check = "secrets"
    if not isinstance(text, str):
        return _bad_input(check, "text", text)
    findings = []
    for i, line in enumerate(_lines(text), start=1):
        if _allowlisted(line, allowlist):
            continue
        for code, pattern in _SECRET_PATTERNS:
            if pattern.search(line):
                findings.append(_finding(
                    check, "reject", code,
                    f"possible secret ({code}) on this line; remove it and "
                    "rotate it if real -- never publish first, clean later",
                    line=i))
        match = _GENERIC_SECRET_RE.search(line)
        if match:
            value = match.group(2)
            if not value.casefold().startswith(_SAFE_VALUE_PREFIXES):
                findings.append(_finding(
                    check, "reject", "generic_secret_assignment",
                    f"possible secret assigned to {match.group(1)!r} on this "
                    "line; remove it and rotate it if real", line=i))
    return findings


# --------------------------------------------------------------------------
# Hindi / Devanagari integrity (flag only -- never auto-fix Devanagari)
# --------------------------------------------------------------------------

_NUKTA = "\u093c"                       # combining nukta sign
_PRECOMPOSED_NUKTA = range(0x0958, 0x0960)   # single-codepoint nukta letters
_DEVANAGARI = range(0x0900, 0x0980)


def check_hindi_integrity(text):
    """Flag NFC / nukta corruption in Hindi text. Never modifies the text.

    Catches: text not in NFC; precomposed nukta letters (U+0958..U+095F,
    which NFC decomposes to base+nukta -- a classic find-replace corruption);
    orphan nukta with no Devanagari base letter before it; U+FFFD
    replacement characters (mojibake / lossy decode).

    It cannot judge whether a nukta *should* be there (कानून vs क़ानून is a
    language call) -- that stays a human/boss check, stated honestly.
    """
    check = "hindi_integrity"
    if not isinstance(text, str):
        return _bad_input(check, "text", text)
    findings = []
    if unicodedata.normalize("NFC", text) != text:
        findings.append(_finding(
            check, "rework", "not_nfc",
            "text is not NFC-normalised; flagging only -- a human must fix "
            "Devanagari by hand, automated find-replace corrupts nukta"))
    for i, line in enumerate(_lines(text), start=1):
        for pos, char in enumerate(line):
            code = ord(char)
            if code in _PRECOMPOSED_NUKTA:
                findings.append(_finding(
                    check, "rework", "precomposed_nukta",
                    f"precomposed nukta letter U+{code:04X} "
                    f"({unicodedata.name(char, '?')}); NFC form is "
                    "base letter + U+093C -- check by hand, do not auto-fix",
                    line=i))
            elif char == _NUKTA:
                prev = line[pos - 1] if pos > 0 else ""
                if not prev or ord(prev) not in _DEVANAGARI:
                    findings.append(_finding(
                        check, "rework", "orphan_nukta",
                        "nukta sign (U+093C) with no Devanagari base letter "
                        "before it; text is corrupted", line=i))
            elif char == "\ufffd":
                findings.append(_finding(
                    check, "rework", "replacement_char",
                    "U+FFFD replacement character; text was lossy-decoded "
                    "or corrupted", line=i))
    return findings


# --------------------------------------------------------------------------
# Claim vs ledger numbers
# --------------------------------------------------------------------------

def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_claims_vs_ledger(claims, ledger):
    """Compare claimed numbers against ledger numbers, key by key.

    ``claims`` and ``ledger`` are dicts like ``{"tasks_done": 8,
    "cost_inr": 0}``. A claim that disagrees with the ledger rejects (false
    public claim); a claim with no ledger entry is unverifiable -> rework.
    Extra ledger keys are ignored. Numbers are never typed by hand into a
    documentary board -- they come from the ledger or fail this check.
    """
    check = "claims"
    if not isinstance(claims, dict) or not isinstance(ledger, dict):
        return [_finding(check, "reject", "bad_input",
                         "claims and ledger must both be dicts of numbers")]
    findings = []
    for key in sorted(claims, key=str):
        claimed = claims[key]
        if not _is_number(claimed):
            findings.append(_finding(
                check, "rework", "claim_not_a_number",
                f"claim {key!r} is {claimed!r}, not a number; "
                "unverifiable claims do not publish"))
            continue
        if key not in ledger:
            findings.append(_finding(
                check, "rework", "claim_unverifiable",
                f"claim {key}={claimed} has no ledger entry to check "
                "against; add it to the ledger or drop the claim"))
            continue
        actual = ledger[key]
        if not _is_number(actual):
            findings.append(_finding(
                check, "rework", "ledger_not_a_number",
                f"ledger value for {key!r} is {actual!r}, not a number"))
        elif claimed != actual:
            findings.append(_finding(
                check, "reject", "claim_mismatch",
                f"claim {key}={claimed} but ledger says {actual}; "
                "fix the claim or fix reality, never publish the mismatch"))
    return findings


# Claim-text extraction (Wave 5, Task 33: red-team hole 3). EVERY
# recognised claim in the text is checked, not just the first match --
# a true claim up front must not shield a fake claim later. Matching
# runs on a normalised copy (the original text is never modified):
# NFKC folds fullwidth digits/slash/dollar (６００／６００, ＄), Indic
# digit blocks (Devanagari ६००, Bengali, ...) fold to ASCII digits,
# fraction/division slashes fold to "/", the old rupee sign folds to
# ₹, and zero-width characters are dropped so they cannot split a
# number. Recognised formats: ``N/600``, ``N of 600``, ``N out of
# 600``; money with a cost/income keyword and a currency marker --
# ₹ / Rs / Rs. / INR / rupees / रुपये (INR) or $ / USD / dollars --
# before or (directly adjacent) after the amount, decimals included.

_INDIC_DIGIT_RANGES = (
    0x0966,  # Devanagari ०-९
    0x09E6,  # Bengali
    0x0A66,  # Gurmukhi
    0x0AE6,  # Gujarati
    0x0B66,  # Oriya
    0x0BE6,  # Tamil
    0x0C66,  # Telugu
    0x0CE6,  # Kannada
    0x0D66,  # Malayalam
    0x0660,  # Arabic-Indic
    0x06F0,  # Extended Arabic-Indic
)
_CLAIM_TRANSLATE = {
    start + digit: str(digit)
    for start in _INDIC_DIGIT_RANGES for digit in range(10)
}
_CLAIM_TRANSLATE.update({
    0x2044: "/", 0x2215: "/",          # fraction slash, division slash
    0x20A8: "₹",                        # old rupee sign ₨
    0x200B: None, 0x200C: None, 0x200D: None, 0x2060: None,
    0xFEFF: None,                       # zero-width chars / BOM
})


def _normalize_claim_text(text):
    return unicodedata.normalize("NFKC", text).translate(_CLAIM_TRANSLATE)


_TASKS_RE = re.compile(
    r"\b(\d[\d,]*)\s*(?:/|\s+out\s+of\s+|\s+of\s+)\s*(600)\b",
    re.IGNORECASE)
_CLAIM_KEYWORDS = {
    "cost": r"cost|kharcha|खर्च",
    "income": r"income|earned|earnings|earning|kamai|कमाई",
}
_ANY_CLAIM_KEYWORD = "|".join(_CLAIM_KEYWORDS.values())
# Gap between keyword and amount: short, same line, no comma/semicolon
# (so "income, cost ₹5" is a cost claim only) and no other claim
# keyword (so one keyword cannot claim another keyword's amount).
_CLAIM_GAP = (r"(?:(?!\b(?:" + _ANY_CLAIM_KEYWORD + r")\b)"
              r"[^₹$\n,;]){0,16}?")
_CURRENCY_PREFIX = r"(₹|\bRs\.?(?=\s*\d)|\bINR\b|\$|\bUSD\b)"
_CURRENCY_SUFFIX = r"(rupees?|रुपये|रुपया|INR|dollars?|USD)"
_AMOUNT = r"(\d[\d,]*(?:\.\d+)?)"


def _money_patterns(keywords):
    """(regex, currency_group, amount_group) for one money keyword set."""
    return (
        # income ₹99999 / income Rs. 99999 / income $99999
        (re.compile(r"\b(?:" + keywords + r")\b" + _CLAIM_GAP
                    + _CURRENCY_PREFIX + r"\s*" + _AMOUNT, re.IGNORECASE),
         1, 2),
        # income 99999 rupees / income 99999 dollars
        (re.compile(r"\b(?:" + keywords + r")\b" + _CLAIM_GAP
                    + _AMOUNT + r"\s*" + _CURRENCY_SUFFIX + r"\b",
                    re.IGNORECASE),
         2, 1),
        # ₹99999 income / $99999 earned (directly adjacent only, so a
        # board line "income ₹0, cost ₹0" cannot cross-claim)
        (re.compile(_CURRENCY_PREFIX + r"\s*" + _AMOUNT
                    + r"\s+(?:was\s+|is\s+)?(?:" + keywords + r")\b",
                    re.IGNORECASE),
         1, 2),
        # 99999 rupees income
        (re.compile(_AMOUNT + r"\s+" + _CURRENCY_SUFFIX
                    + r"\s+(?:was\s+|is\s+)?(?:" + keywords + r")\b",
                    re.IGNORECASE),
         2, 1),
    )


_MONEY_PATTERNS = {base: _money_patterns(keywords)
                   for base, keywords in _CLAIM_KEYWORDS.items()}


def _parse_amount(raw):
    value = float(raw.replace(",", ""))
    return int(value) if value.is_integer() else value


def _currency_of(marker):
    marker = marker.casefold()
    return "usd" if marker in ("$", "usd", "dollar", "dollars") else "inr"


def _check_one_claim(check, key, claimed, ledger, line, display=None):
    """One extracted claim vs the ledger; None when it verifies."""
    shown = claimed if display is None else display
    if key not in ledger:
        # No exceptions, fractional money included: a recognised claim
        # with no ledger entry is unverifiable -> rework, never a
        # silent pass (export's self-check passes fractional keys).
        return _finding(
            check, "rework", "claim_unverifiable",
            f"claim {key}={shown} has no ledger entry to check "
            "against; add it to the ledger or drop the claim", line=line)
    actual = ledger[key]
    if not _is_number(actual):
        return _finding(
            check, "rework", "ledger_not_a_number",
            f"ledger value for {key!r} is {actual!r}, not a number",
            line=line)
    if claimed != actual:
        return _finding(
            check, "reject", "claim_mismatch",
            f"claim {key}={shown} but ledger says {actual}; "
            "fix the claim or fix reality, never publish the mismatch",
            line=line)
    return None


def _check_money_claim(check, base, claimed, currency, ledger, line):
    """Money claim in ``currency`` vs ``<base>_inr`` / ``<base>_usd``."""
    key = f"{base}_{currency}"
    if key in ledger:
        return _check_one_claim(check, key, claimed, ledger, line)
    other = "usd" if currency == "inr" else "inr"
    other_key = f"{base}_{other}"
    if other_key not in ledger:
        return _check_one_claim(check, key, claimed, ledger, line)
    actual = ledger[other_key]
    symbol = "$" if currency == "usd" else "₹"
    if not _is_number(actual):
        return _finding(
            check, "rework", "ledger_not_a_number",
            f"ledger value for {other_key!r} is {actual!r}, not a number",
            line=line)
    if (claimed == 0) != (actual == 0):
        # Zero in one currency is zero in every currency, so a
        # zero/non-zero disagreement is a plain mismatch: reject.
        return _finding(
            check, "reject", "claim_mismatch",
            f"claim {key}={symbol}{claimed} but ledger says "
            f"{other_key}={actual}; fix the claim or fix reality, "
            "never publish the mismatch", line=line)
    if claimed == 0:
        return None
    # Both non-zero, different currencies: no exchange rate is known
    # here, so the claim cannot be verified -- rework, never pass.
    return _finding(
        check, "rework", "claim_unverifiable",
        f"claim {key}={symbol}{claimed} cannot be checked against "
        f"ledger {other_key}={actual} without an exchange rate; add "
        f"{key} to the ledger or state the claim in the ledger "
        "currency", line=line)


def check_claim_text(text, ledger):
    """Extract headline numbers from text and check them against the ledger.

    ALL recognised claims are checked (a true first claim never
    shields a fake later one), after normalising Devanagari/Indic
    digits, fullwidth digits/slash/dollar and zero-width characters.
    Recognised: ``N/600`` / ``N of 600`` / ``N out of 600`` ->
    ``tasks_done``/``tasks_total``; ``cost``/``income`` keywords with
    ₹/Rs/Rs./INR/rupees/रुपये -> ``cost_inr``/``income_inr`` or
    $/USD/dollars -> ``cost_usd``/``income_usd`` (amount before or
    after the keyword, decimals included). Any mismatch is a reject
    finding; a claim with no ledger entry -- or a non-zero claim in a
    currency the ledger does not carry -- is unverifiable -> rework.
    Anything else numeric is not guessed at -- use
    :func:`check_claims_vs_ledger` for exact claims.
    """
    check = "claims"
    if not isinstance(text, str):
        return _bad_input(check, "text", text)
    if not isinstance(ledger, dict):
        return [_finding(check, "reject", "bad_input",
                         "ledger must be a dict of numbers")]
    normalized = _normalize_claim_text(text)

    def line_of(match):
        return normalized.count("\n", 0, match.start()) + 1

    # Collect (position, sequence, finding) so findings come back in
    # text order, deterministically, however patterns overlap.
    found = []
    sequence = 0
    for match in _TASKS_RE.finditer(normalized):
        for key, raw in (("tasks_done", match.group(1)),
                         ("tasks_total", match.group(2))):
            finding = _check_one_claim(
                check, key, int(raw.replace(",", "")), ledger,
                line_of(match))
            if finding:
                found.append((match.start(), sequence, finding))
            sequence += 1
    seen_amounts = set()
    for base, patterns in _MONEY_PATTERNS.items():
        for pattern, currency_group, amount_group in patterns:
            for match in pattern.finditer(normalized):
                # The same amount can match two shapes (e.g. keyword
                # before and after); check each amount once per base.
                identity = (base, match.start(amount_group))
                if identity in seen_amounts:
                    continue
                seen_amounts.add(identity)
                finding = _check_money_claim(
                    check, base, _parse_amount(match.group(amount_group)),
                    _currency_of(match.group(currency_group)), ledger,
                    line_of(match))
                if finding:
                    found.append((match.start(), sequence, finding))
                sequence += 1
    found.sort(key=lambda item: (item[0], item[1]))
    return [finding for _pos, _seq, finding in found]


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

def run_gates(text, required_sections=(), claims=None, ledger=None,
              allowlist=()):
    """Run all deterministic gates over worker output text.

    Returns ``{"verdict": PASS|REWORK|REJECT, "reasons": [str, ...],
    "findings": [...], "checks_run": [str, ...]}``. Never raises.
    """
    findings, checks_run = [], []
    try:
        findings += check_required_sections(text, required_sections)
        checks_run.append("required_sections")
        findings += check_placeholders(text, allowlist=allowlist)
        checks_run.append("placeholders")
        findings += check_secrets(text, allowlist=allowlist)
        checks_run.append("secrets")
        findings += check_hindi_integrity(text)
        checks_run.append("hindi_integrity")
        if claims is not None and ledger is None:
            findings.append(_finding(
                "claims", "rework", "claim_unverifiable",
                "claims were supplied with no ledger to check them against"))
            checks_run.append("claims")
        elif claims is not None:
            findings += check_claims_vs_ledger(claims, ledger)
            checks_run.append("claims")
        elif ledger is not None:
            findings += check_claim_text(text, ledger)
            checks_run.append("claims")
    except Exception as exc:  # fail closed, never raise
        findings.append(_finding(
            "gates", "reject", "gate_error",
            f"gate runner failed ({type(exc).__name__}); fail closed"))

    # Dedupe identical findings, keep first-seen (deterministic) order.
    seen, unique = set(), []
    for finding in findings:
        key = (finding["check"], finding["severity"], finding["code"],
               finding["message"], finding["line"])
        if key not in seen:
            seen.add(key)
            unique.append(finding)

    if any(f["severity"] == "reject" for f in unique):
        verdict = REJECT
    elif unique:
        verdict = REWORK
    else:
        verdict = PASS
    return {
        "verdict": verdict,
        "reasons": [f["message"] for f in unique],
        "findings": unique,
        "checks_run": checks_run,
    }
