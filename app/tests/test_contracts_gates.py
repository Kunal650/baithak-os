"""Tests for baithak.contracts + baithak.gates (Wave 2, Task 10/600).

Stdlib unittest only. Run from anywhere:
    python3 -m unittest discover -s app/tests -v
    python3 app/tests/test_contracts_gates.py

Fake secrets / placeholder markers are built by concatenation so this file
itself stays clean under the very scans it tests. Nukta strings use explicit
\\u escapes: editors silently normalise literal Devanagari, which would
destroy the exact garbar cases under test.
"""

import copy
import os
import sys
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from baithak.contracts import (  # noqa: E402
    example_contract, is_valid_contract, validate_contract)
from baithak.gates import (  # noqa: E402
    PASS, REJECT, REWORK, check_claim_text, check_claims_vs_ledger,
    check_hindi_integrity, check_placeholders, check_required_sections,
    check_secrets, run_gates)

TODO_MARKER = "TO" + "DO"
FAKE_GH_TOKEN = "ghp" + "_" + "A" * 36
FAKE_AWS_KEY = "AK" + "IA" + "B" * 16
FAKE_GENERIC_SECRET = "abcd" + "1234" + "efgh" + "5678"
# क़ानून written correctly: base letter + combining nukta (NFC form).
GOOD_NUKTA = "क़ानून ज़रूर है"
# Same word with precomposed nukta letter U+0958 -- classic corruption.
BAD_NUKTA = "\u0958\u093e\u0928\u0942\u0928"
ORPHAN_NUKTA = "abc \u093c def"


def valid_contract():
    return copy.deepcopy(example_contract())


def codes(result):
    return {e["code"] for e in result["errors"]}


class ContractValidTests(unittest.TestCase):
    def test_example_contract_is_valid(self):
        result = validate_contract(example_contract())
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["errors"], [])
        self.assertTrue(is_valid_contract(example_contract()))

    def test_wave1_aliases_accepted(self):
        contract = valid_contract()
        contract["task_id"] = contract.pop("id")
        contract["acceptance"] = contract.pop("acceptance_criteria")
        contract["budget"] = {"money_inr": contract.pop("budget_inr")}
        self.assertTrue(validate_contract(contract)["ok"])

    def test_string_evidence_and_not_done_accepted(self):
        contract = valid_contract()
        contract["evidence_required"] = "test command + full output"
        contract["not_done"] = "CLI wiring not done yet"
        self.assertTrue(validate_contract(contract)["ok"])

    def test_r3_with_budget_is_valid(self):
        contract = valid_contract()
        contract["risk_tier"] = "R3"
        contract["budget_inr"] = 99
        self.assertTrue(validate_contract(contract)["ok"])

    def test_warnings_do_not_block(self):
        contract = valid_contract()
        contract["acceptance_criteria"] = [f"criterion {i}" for i in range(9)]
        contract["surprise_field"] = "boss ignores me"
        result = validate_contract(contract)
        self.assertTrue(result["ok"], result)
        warning_codes = {w["code"] for w in result["warnings"]}
        self.assertIn("too_many_criteria", warning_codes)
        self.assertIn("unknown_field", warning_codes)


class ContractGarbarTests(unittest.TestCase):
    def assert_invalid(self, contract, expected_code=None):
        result = validate_contract(contract)
        self.assertFalse(result["ok"], result)
        self.assertTrue(result["errors"])
        for error in result["errors"]:
            self.assertEqual(set(error), {"field", "code", "message"})
        if expected_code:
            self.assertIn(expected_code, codes(result))
        return result

    def test_never_raises_on_non_dict_garbar(self):
        for garbar in (None, [], "contract", 42, 3.14, object(), {1: "x"}):
            with self.subTest(garbar=type(garbar).__name__):
                self.assert_invalid(garbar)

    def test_missing_everything_reports_each_field(self):
        result = self.assert_invalid({}, "missing")
        missing = {e["field"] for e in result["errors"]}
        self.assertEqual(len(missing), 9)

    def test_not_done_is_mandatory(self):
        contract = valid_contract()
        del contract["not_done"]
        self.assert_invalid(contract, "missing")

    def test_vague_not_done_is_garbar(self):
        for vague in ("", "none", "Nothing", "n/a", ["-"]):
            contract = valid_contract()
            contract["not_done"] = vague
            with self.subTest(vague=vague):
                self.assert_invalid(contract)

    def test_vague_evidence_is_garbar(self):
        contract = valid_contract()
        contract["evidence_required"] = "done"
        self.assert_invalid(contract, "vague_value")

    def test_bad_id_formats(self):
        for bad_id in ("", "has space", "a/b", "-leading", "x" * 65, 10):
            contract = valid_contract()
            contract["id"] = bad_id
            with self.subTest(bad_id=bad_id):
                self.assert_invalid(contract)

    def test_placeholder_title_rejected(self):
        contract = valid_contract()
        contract["title"] = TODO_MARKER + ": decide title later"
        self.assert_invalid(contract, "placeholder")

    def test_empty_scope_and_criteria(self):
        for field in ("scope_in", "scope_out", "acceptance_criteria"):
            contract = valid_contract()
            contract[field] = []
            with self.subTest(field=field):
                self.assert_invalid(contract, "empty")

    def test_scope_wrong_types_and_empty_items(self):
        contract = valid_contract()
        contract["scope_in"] = "app/baithak/gates.py"  # string, not list
        self.assert_invalid(contract, "wrong_type")
        contract = valid_contract()
        contract["acceptance_criteria"] = ["tests pass", "  "]
        self.assert_invalid(contract, "empty")

    def test_scope_overlap_is_contradiction(self):
        contract = valid_contract()
        contract["scope_out"] = contract["scope_out"] + ["App/Baithak/Gates.py"]
        self.assert_invalid(contract, "scope_overlap")

    def test_bad_risk_tiers(self):
        for tier in ("R4", "r1", "high", "", 1, None):
            contract = valid_contract()
            contract["risk_tier"] = tier
            with self.subTest(tier=tier):
                self.assert_invalid(contract, "bad_value")

    def test_budget_garbar_types(self):
        for budget in (True, 0.0, "0", None, -1):
            contract = valid_contract()
            contract["budget_inr"] = budget
            with self.subTest(budget=budget):
                self.assert_invalid(contract)

    def test_spending_below_r3_rejected(self):
        contract = valid_contract()  # R1, budget 0
        contract["budget_inr"] = 500
        self.assert_invalid(contract, "budget_requires_r3")

    def test_conflicting_alias_rejected(self):
        contract = valid_contract()
        contract["task_id"] = "W2-999"  # disagrees with id W2-010
        self.assert_invalid(contract, "conflicting_alias")

    def test_errors_are_deterministic(self):
        contract = valid_contract()
        contract["risk_tier"] = "R9"
        contract["budget_inr"] = -5
        self.assertEqual(validate_contract(contract),
                         validate_contract(contract))


class SectionGateTests(unittest.TestCase):
    TEXT = "# Report\n\n## Scope\nDid the thing.\n\n## Not done\nCLI wiring.\n"

    def test_present_sections_pass(self):
        self.assertEqual(
            check_required_sections(self.TEXT, ["Scope", "Not done"]), [])

    def test_missing_section_is_rework(self):
        findings = check_required_sections(self.TEXT, ["Evidence"])
        self.assertEqual([f["code"] for f in findings], ["missing_section"])
        self.assertEqual(findings[0]["severity"], "rework")

    def test_empty_section_flagged(self):
        text = "## Scope\n\n## Not done\nCLI wiring.\n"
        findings = check_required_sections(text, ["Scope"])
        self.assertEqual([f["code"] for f in findings], ["empty_section"])

    def test_inline_section_body_counts(self):
        self.assertEqual(
            check_required_sections("Not done: CLI wiring.", ["Not done"]), [])

    def test_bad_input_never_raises(self):
        for garbar in (None, 42, ["x"]):
            self.assertEqual(
                check_required_sections(garbar, ["Scope"])[0]["severity"],
                "reject")
        self.assertEqual(
            check_required_sections("text", "Scope")[0]["code"], "bad_input")


class PlaceholderGateTests(unittest.TestCase):
    def test_markers_flagged_with_line_numbers(self):
        text = f"Real line.\n{TODO_MARKER}: finish this\n" + "lorem " + "ipsum dolor"
        findings = check_placeholders(text)
        self.assertEqual({f["line"] for f in findings}, {2, 3})
        self.assertTrue(all(f["severity"] == "rework" for f in findings))

    def test_template_braces_flagged(self):
        findings = check_placeholders("Hello {{" + "name" + "}}")
        self.assertEqual([f["code"] for f in findings], ["template_braces"])

    def test_clean_text_passes(self):
        self.assertEqual(check_placeholders("Sab kaam ho gaya, proof attached."), [])

    def test_allowlist_skips_boss_named_lines(self):
        text = f"scanner hunts {TODO_MARKER} markers"
        self.assertEqual(check_placeholders(text, allowlist=["scanner hunts"]), [])


class SecretGateTests(unittest.TestCase):
    def test_known_token_shapes_reject(self):
        for secret in (FAKE_GH_TOKEN, FAKE_AWS_KEY):
            findings = check_secrets(f"key is {secret} ok")
            self.assertTrue(findings)
            self.assertEqual(findings[0]["severity"], "reject")

    def test_private_key_block_rejects(self):
        text = "-----BEGIN " + "PRIVATE KEY-----\nabc"
        self.assertEqual(check_secrets(text)[0]["code"], "private_key_block")

    def test_generic_assignment_rejects(self):
        findings = check_secrets(f'api_key = "{FAKE_GENERIC_SECRET}"')
        self.assertEqual([f["code"] for f in findings],
                         ["generic_secret_assignment"])

    def test_obvious_non_secrets_pass(self):
        text = ('api_key = "example-key-here"\n'
                "password = os.environ\n"
                "token: redacted")
        self.assertEqual(check_secrets(text), [])

    def test_secret_value_never_echoed(self):
        result = run_gates(f"leak {FAKE_GH_TOKEN}")
        self.assertEqual(result["verdict"], REJECT)
        self.assertNotIn(FAKE_GH_TOKEN, repr(result))


class HindiGateTests(unittest.TestCase):
    def test_good_nukta_hindi_passes(self):
        self.assertEqual(check_hindi_integrity(GOOD_NUKTA), [])
        self.assertEqual(check_hindi_integrity("नमस्ते दुनिया hello"), [])

    def test_precomposed_nukta_flagged_not_fixed(self):
        findings = check_hindi_integrity(BAD_NUKTA)
        codes_found = {f["code"] for f in findings}
        self.assertIn("precomposed_nukta", codes_found)
        self.assertIn("not_nfc", codes_found)
        # Flag-only: findings carry no "fixed" replacement text.
        self.assertNotIn("fixed", repr(findings).casefold())

    def test_orphan_nukta_flagged(self):
        findings = check_hindi_integrity(ORPHAN_NUKTA)
        self.assertIn("orphan_nukta", {f["code"] for f in findings})

    def test_non_nfc_latin_flagged(self):
        findings = check_hindi_integrity("cafe\u0301")  # e + combining acute
        self.assertEqual([f["code"] for f in findings], ["not_nfc"])

    def test_replacement_char_flagged(self):
        findings = check_hindi_integrity("broken \ufffd text")
        self.assertIn("replacement_char", {f["code"] for f in findings})

    def test_bad_input_never_raises(self):
        self.assertEqual(check_hindi_integrity(None)[0]["severity"], "reject")


class ClaimGateTests(unittest.TestCase):
    LEDGER = {"tasks_done": 8, "tasks_total": 600, "cost_inr": 0,
              "income_inr": 0}

    def test_matching_claims_pass(self):
        self.assertEqual(
            check_claims_vs_ledger({"tasks_done": 8, "cost_inr": 0},
                                   self.LEDGER), [])

    def test_inflated_claim_rejects(self):
        findings = check_claims_vs_ledger({"tasks_done": 600}, self.LEDGER)
        self.assertEqual(findings[0]["code"], "claim_mismatch")
        self.assertEqual(findings[0]["severity"], "reject")
        self.assertIn("ledger says 8", findings[0]["message"])

    def test_unverifiable_claim_is_rework(self):
        findings = check_claims_vs_ledger({"users": 1000}, self.LEDGER)
        self.assertEqual(findings[0]["code"], "claim_unverifiable")
        self.assertEqual(findings[0]["severity"], "rework")

    def test_non_number_claims_and_ledger(self):
        self.assertEqual(
            check_claims_vs_ledger({"tasks_done": "8"}, self.LEDGER)[0]["code"],
            "claim_not_a_number")
        self.assertEqual(
            check_claims_vs_ledger({"tasks_done": True}, self.LEDGER)[0]["code"],
            "claim_not_a_number")
        self.assertEqual(
            check_claims_vs_ledger({"tasks_done": 8},
                                   {"tasks_done": "8"})[0]["code"],
            "ledger_not_a_number")

    def test_claim_text_board_matches_ledger(self):
        text = "Ledger board: tasks 8/600, cost ₹0, income ₹0."
        self.assertEqual(check_claim_text(text, self.LEDGER), [])

    def test_claim_text_inflated_board_rejects(self):
        text = "Ledger board: tasks 80/600, cost ₹0, income ₹5,000."
        findings = check_claim_text(text, self.LEDGER)
        self.assertEqual({f["code"] for f in findings}, {"claim_mismatch"})
        self.assertEqual(len(findings), 2)

    def test_claim_bad_input_never_raises(self):
        self.assertEqual(check_claims_vs_ledger(None, {})[0]["severity"],
                         "reject")
        self.assertEqual(check_claim_text(None, {})[0]["severity"], "reject")


class ClaimEvasionTests(unittest.TestCase):
    """Wave 5 Task 33 (red-team hole 3): every claim is checked, in
    every common format -- a true first claim shields nothing."""

    LEDGER = {"tasks_done": 8, "tasks_total": 600, "cost_inr": 0,
              "income_inr": 0}

    def assert_rejects(self, text, ledger=None):
        findings = check_claim_text(text, ledger or self.LEDGER)
        self.assertTrue(
            any(f["severity"] == "reject" for f in findings),
            f"fake claim evaded gate: {text!r} -> {findings}")
        return findings

    def test_true_first_claim_does_not_shield_fake_later_claim(self):
        text = ("8/600 done. cost ₹0, income ₹0. "
                "Actually 600/600 done, income ₹99999.")
        findings = self.assert_rejects(text)
        self.assertEqual([f["code"] for f in findings],
                         ["claim_mismatch", "claim_mismatch"])
        self.assertEqual(run_gates(text, ledger=self.LEDGER)["verdict"],
                         REJECT)

    def test_every_fake_match_is_reported_with_its_line(self):
        text = "income ₹11111\nincome ₹0\nincome Rs. 22222"
        findings = self.assert_rejects(text)
        self.assertEqual([f["line"] for f in findings], [1, 3])

    def test_format_evasions_reject(self):
        for text in (
                "600 of 600 tasks done",
                "600 out of 600 tasks done",
                "income Rs. 99999",
                "income Rs 99999",
                "income INR 99999",
                "income 99999 rupees",
                "₹99999 income",
                "income $99999",
                "cost $99999",
                "$99999 earned",
                "income 99999 dollars",
                # Devanagari digits: ६००/६०० and income ₹९९९९९
                "\u096c\u0966\u0966/\u096c\u0966\u0966 done",
                "income \u20b9\u096f\u096f\u096f\u096f\u096f",
                "600\uff0f600 done",          # fullwidth slash
                "\uff16\uff10\uff10\uff0f\uff16\uff10\uff10 done",
                "income \uff0499999",          # fullwidth dollar
        ):
            with self.subTest(text=text):
                self.assert_rejects(text)

    def test_true_claims_in_those_formats_pass(self):
        text = ("8 of 600 done, cost Rs. 0, income $0, "
                "\u096e/\u096c\u0966\u0966, 8\uff0f600, "
                "income \u20b9\u0966")
        self.assertEqual(check_claim_text(text, self.LEDGER), [])

    def test_board_line_does_not_cross_claim(self):
        # "income, cost ₹5" is a cost claim only; a board listing both
        # amounts must not attribute either amount to the other key.
        findings = check_claim_text("income, cost ₹5000", self.LEDGER)
        self.assertEqual(len(findings), 1)
        self.assertIn("cost_inr=5000", findings[0]["message"])
        self.assertEqual(
            check_claim_text("cost ₹0, income ₹0", self.LEDGER), [])

    def test_unverifiable_claim_is_rework_not_pass(self):
        findings = check_claim_text("income ₹99999",
                                    {"tasks_done": 8, "tasks_total": 600})
        self.assertEqual([(f["severity"], f["code"]) for f in findings],
                         [("rework", "claim_unverifiable")])

    def test_dollar_claim_against_rupee_ledger(self):
        ledger = dict(self.LEDGER, income_inr=5000)
        # Both non-zero, no exchange rate known: unverifiable.
        findings = check_claim_text("income $100", ledger)
        self.assertEqual([(f["severity"], f["code"]) for f in findings],
                         [("rework", "claim_unverifiable")])
        # Zero dollars against non-zero rupee income: mismatch.
        self.assert_rejects("income $0", ledger)
        # A USD ledger entry verifies dollar claims directly.
        usd_ledger = dict(self.LEDGER, income_usd=100)
        self.assertEqual(check_claim_text("income $100", usd_ledger), [])
        self.assert_rejects("income $99999", usd_ledger)

    def test_decimal_amounts_checked_exactly(self):
        self.assert_rejects("income ₹0.50")
        ledger = dict(self.LEDGER, cost_inr=10.5)
        self.assertEqual(
            check_claim_text("Total cost: ₹10.50", ledger), [])

    def test_fractional_claim_without_ledger_key_is_rework(self):
        # Wave 6 Task 44 (follow-up from Task 33): fractional money
        # used to be silently ignored when the ledger had no key for
        # it. Unverifiable is unverifiable, decimals included.
        ledger = {"tasks_done": 8, "tasks_total": 600}
        for text in ("income ₹999.99", "Total cost: ₹10.50",
                     "cost $0.50"):
            with self.subTest(text=text):
                findings = check_claim_text(text, ledger)
                self.assertEqual(
                    [(f["severity"], f["code"]) for f in findings],
                    [("rework", "claim_unverifiable")])
        self.assertEqual(
            run_gates("income ₹999.99", ledger=ledger)["verdict"], REWORK)


class RunGatesTests(unittest.TestCase):
    CLEAN = ("## Scope\nValidator + gates built.\n\n"
             "## Not done\nCLI wiring.\n\n" + GOOD_NUKTA)

    def test_clean_output_passes(self):
        result = run_gates(self.CLEAN, required_sections=["Scope", "Not done"],
                           claims={"tasks_done": 8},
                           ledger={"tasks_done": 8})
        self.assertEqual(result["verdict"], PASS)
        self.assertEqual(result["reasons"], [])
        self.assertIn("secrets", result["checks_run"])

    def test_fixable_garbar_is_rework(self):
        result = run_gates(f"## Scope\n{TODO_MARKER} finish",
                           required_sections=["Scope", "Not done"])
        self.assertEqual(result["verdict"], REWORK)
        self.assertTrue(result["reasons"])

    def test_reject_beats_rework(self):
        result = run_gates(f"{TODO_MARKER} and {FAKE_AWS_KEY}")
        self.assertEqual(result["verdict"], REJECT)

    def test_claims_without_ledger_fail_closed(self):
        result = run_gates("all good", claims={"tasks_done": 8})
        self.assertEqual(result["verdict"], REWORK)

    def test_ledger_only_runs_claim_text_check(self):
        result = run_gates("tasks 9/600", ledger={"tasks_done": 8})
        self.assertEqual(result["verdict"], REJECT)

    def test_bad_input_never_raises_and_rejects(self):
        for garbar in (None, 42, ["text"], {"text": 1}):
            with self.subTest(garbar=type(garbar).__name__):
                self.assertEqual(run_gates(garbar)["verdict"], REJECT)

    def test_deterministic_same_input_same_verdict(self):
        text = f"{TODO_MARKER}\n{BAD_NUKTA}\ntasks 9/600"
        first = run_gates(text, ledger={"tasks_done": 8})
        second = run_gates(text, ledger={"tasks_done": 8})
        self.assertEqual(first, second)
        self.assertEqual(first["verdict"], REJECT)


if __name__ == "__main__":
    unittest.main(verbosity=2)
