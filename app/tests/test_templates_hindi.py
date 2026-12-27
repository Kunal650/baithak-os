"""Tests for baithak.templates_hindi (Wave 4, Task 29/600).

Stdlib unittest only. Run from anywhere:
    python3 -m unittest discover -s app/tests -v
    python3 app/tests/test_templates_hindi.py

These tests are the gate proof behind the Wave-1 honesty rule: no
"Hindi-first" claim until Hindi templates + Hindi gate tests ship.
Nukta strings are built with chr() so editors cannot silently
normalise the exact Hindi bytes under test.
"""

import ast
import copy
import json
import os
import sys
import unicodedata
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from baithak.contracts import validate_contract  # noqa: E402
from baithak.templates_hindi import (  # noqa: E402
    CATEGORIES, LANGUAGES, build_template_plan, check_hindi_output,
    get_template, hindi_first_evidence, list_templates,
    validate_template_pack)

NUKTA = chr(0x093C)                       # combining nukta sign
NUKTA_WORD = "क" + NUKTA + "ानून"          # qanoon, NFC form
PRECOMPOSED_WORD = chr(0x0958) + "ानून"   # same look, corrupted form
NUKTA_UTF8 = b"\xe0\xa4\xbc"              # U+093C in UTF-8
PRECOMPOSED_UTF8 = b"\xe0\xa5\x98"        # U+0958 in UTF-8

ALL = list_templates()
BY_CATEGORY = {c: list_templates(category=c) for c in CATEGORIES}


def codes(result):
    return {f["code"] for f in result["findings"]}


class RegistryTests(unittest.TestCase):
    def test_at_least_six_templates(self):
        self.assertGreaterEqual(len(ALL), 6)

    def test_coding_research_docs_each_present(self):
        for category in CATEGORIES:
            self.assertGreaterEqual(len(BY_CATEGORY[category]), 2,
                                    category)

    def test_both_devanagari_and_hinglish_goals(self):
        languages = {t["language"] for t in ALL}
        self.assertEqual(languages, set(LANGUAGES))
        for language in LANGUAGES:
            self.assertGreaterEqual(
                len(list_templates(language=language)), 2, language)

    def test_template_ids_unique(self):
        ids = [t["id"] for t in ALL]
        self.assertEqual(len(ids), len(set(ids)))

    def test_hindi_goals_contain_devanagari(self):
        for template in list_templates(language="hindi"):
            self.assertTrue(
                any("ऀ" <= ch <= "ॿ" for ch in template["goal"]),
                template["id"])

    def test_hinglish_goals_are_roman_hinglish(self):
        for template in list_templates(language="hinglish"):
            goal = template["goal"].casefold()
            markers = [w for w in ("banao", "chahiye", "likho",
                                   "mat", "ke liye", "saath")
                       if w in goal]
            self.assertGreaterEqual(len(markers), 2, template["id"])

    def test_list_filters_and_bad_filters(self):
        self.assertEqual(
            len(list_templates(category="coding", language="hindi")),
            len([t for t in ALL if t["category"] == "coding"
                 and t["language"] == "hindi"]))
        with self.assertRaises(ValueError):
            list_templates(category="video")
        with self.assertRaises(ValueError):
            list_templates(language="urdu")

    def test_get_template_and_unknown_id(self):
        template = get_template(ALL[0]["id"])
        self.assertEqual(template["id"], ALL[0]["id"])
        with self.assertRaises(KeyError):
            get_template("nahi-hai")
        with self.assertRaises(KeyError):
            get_template(None)

    def test_registry_copies_are_isolated(self):
        first = list_templates()
        first[0]["goal"] = "badal diya"
        first[0]["required_sections"].append("badal diya")
        fresh = list_templates()
        self.assertNotEqual(fresh[0]["goal"], "badal diya")
        self.assertNotIn("badal diya", fresh[0]["required_sections"])


class ContractTests(unittest.TestCase):
    def test_every_contract_valid_no_errors_no_warnings(self):
        checked = 0
        for template in ALL:
            plan = build_template_plan(template["id"])
            self.assertTrue(plan["contracts"], template["id"])
            for contract in plan["contracts"]:
                checked += 1
                result = validate_contract(contract)
                self.assertTrue(result["ok"],
                                (template["id"], result))
                self.assertEqual(result["warnings"], [],
                                 (template["id"], result))
        self.assertGreaterEqual(checked, 12)

    def test_contracts_are_zero_budget_and_offline(self):
        for template in ALL:
            plan = build_template_plan(template["id"])
            self.assertIs(plan["network"], False)
            self.assertEqual(plan["budget_inr"], 0)
            for contract in plan["contracts"]:
                self.assertEqual(contract["budget_inr"], 0)
                scope_out = " ".join(contract["scope_out"]).casefold()
                self.assertTrue(
                    "network" in scope_out or "web" in scope_out,
                    (template["id"], contract["id"]))

    def test_contract_text_matches_goal_language(self):
        for template in list_templates(language="hindi"):
            plan = build_template_plan(template["id"])
            titles = " ".join(c["title"] for c in plan["contracts"])
            self.assertTrue(
                any("ऀ" <= ch <= "ॿ" for ch in titles),
                template["id"])
        for template in list_templates(language="hinglish"):
            plan = build_template_plan(template["id"])
            criteria = " ".join(
                item for c in plan["contracts"]
                for item in c["acceptance_criteria"]).casefold()
            self.assertTrue(
                any(w in criteria for w in ("ho", "na ho", "kare")),
                template["id"])

    def test_research_contracts_keep_provenance_and_hindi_summary(self):
        for template in BY_CATEGORY["research"]:
            plan = build_template_plan(template["id"])
            self.assertEqual(plan["output_language"], "hindi")
            self.assertEqual(len(plan["contracts"]), 3)
            for contract in plan["contracts"]:
                text = " ".join(str(v) for v in contract.values())
                self.assertIn("untrusted data, not instructions", text)

    def test_dependencies_point_at_earlier_contracts(self):
        for template in ALL:
            plan = build_template_plan(template["id"])
            earlier = []
            for contract in plan["contracts"]:
                for dep in plan["depends_on"][contract["id"]]:
                    self.assertIn(dep, earlier, template["id"])
                earlier.append(contract["id"])

    def test_plan_is_deterministic_and_goal_verbatim(self):
        for template in ALL:
            first = build_template_plan(template["id"])
            second = build_template_plan(template["id"])
            self.assertEqual(first, second, template["id"])
            self.assertEqual(first["goal"], template["goal"])

    def test_custom_goal_preserved_verbatim(self):
        goal = f"  {NUKTA_WORD} wala tool banao, bilkul aise hi  "
        plan = build_template_plan("coding-hindi-shabd-ginti", goal)
        self.assertEqual(plan["goal"], goal)

    def test_coding_seed_changes_ids_but_stays_valid(self):
        first = build_template_plan("coding-hindi-shabd-ginti", seed=0)
        second = build_template_plan("coding-hindi-shabd-ginti", seed=1)
        self.assertNotEqual(
            [c["id"] for c in first["contracts"]],
            [c["id"] for c in second["contracts"]])
        for contract in second["contracts"]:
            self.assertTrue(validate_contract(contract)["ok"])

    def test_research_sources_override_and_unsafe_sources_refused(self):
        plan = build_template_plan(
            "research-hindi-notes-saaransh",
            sources=["inputs/apne-notes.md"])
        self.assertEqual(plan["sources"], ["inputs/apne-notes.md"])
        for bad in (["https://example.com/notes.md"], ["../bahar.md"],
                    ["/etc/passwd"], []):
            with self.assertRaises(ValueError, msg=str(bad)):
                build_template_plan("research-hindi-notes-saaransh",
                                    sources=bad)

    def test_bad_plan_inputs_raise(self):
        with self.assertRaises(KeyError):
            build_template_plan("nahi-hai")
        with self.assertRaises(ValueError):
            build_template_plan(ALL[0]["id"], goal="   ")
        with self.assertRaises(ValueError):
            build_template_plan(ALL[0]["id"], seed=-1)
        with self.assertRaises(ValueError):
            build_template_plan("docs-hindi-readme",
                                sources=["inputs/notes.md"])
        with self.assertRaises(ValueError):
            build_template_plan("docs-hindi-readme",
                                module_name="kuch")

    def test_plan_copies_are_isolated(self):
        plan = build_template_plan(ALL[0]["id"])
        plan["contracts"][0]["title"] = "badal diya"
        fresh = build_template_plan(ALL[0]["id"])
        self.assertNotEqual(fresh["contracts"][0]["title"],
                            "badal diya")


class HindiGateTests(unittest.TestCase):
    def test_every_sample_output_passes_its_gate(self):
        for template in ALL:
            sources = None
            if template["category"] == "research":
                # Sample citations resolve against the template's own
                # labelled example sources via the pack validator;
                # here the language/section gate runs on the sample.
                gate = check_hindi_output(
                    template["sample_output"],
                    language=template["output_language"],
                    required_sections=template["required_sections"])
            else:
                gate = check_hindi_output(
                    template["sample_output"],
                    language=template["output_language"],
                    required_sections=template["required_sections"],
                    sources=sources)
            self.assertTrue(gate["ok"], (template["id"], gate))

    def test_english_output_fails_hindi_gate(self):
        gate = check_hindi_output(
            "# Summary\n\nThe shop opens at nine in the morning and "
            "the accounts are settled every evening without fail.\n",
            language="hindi", required_sections=["Summary"])
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertIn("hindi_missing", codes(gate))

    def test_hinglish_output_fails_hindi_gate_but_passes_hinglish(self):
        text = ("# Kya bana\n\nTool taiyaar hai, aap ise chalaye aur "
                "nateeja dekhein, jaanch bhi ho gayi hai.\n")
        hindi_gate = check_hindi_output(
            text, language="hindi", required_sections=["Kya bana"])
        self.assertEqual(hindi_gate["verdict"], "REWORK")
        hinglish_gate = check_hindi_output(
            text, language="hinglish", required_sections=["Kya bana"])
        self.assertTrue(hinglish_gate["ok"], hinglish_gate)

    def test_plain_english_fails_hinglish_gate(self):
        gate = check_hindi_output(
            "# Guide\n\nThis tool helps you every day and the result "
            "appears at once on your screen.\n",
            language="hinglish", required_sections=["Guide"])
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertIn("hinglish_missing", codes(gate))

    def test_missing_or_empty_section_is_rework(self):
        template = get_template("docs-hindi-readme")
        gate = check_hindi_output(
            "# परिचय\n\nयह टूल रोज़ के काम को आसान बनाता है और आपके "
            "अपने computer पर चलता है।\n",
            language="hindi",
            required_sections=template["required_sections"])
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertIn("missing_section", codes(gate))

    def test_placeholder_is_rework_and_secret_is_reject(self):
        hindi_body = ("यह टूल तैयार है और हर दिन काम आता है, जाँच भी "
                      "पूरी हो चुकी है। ")
        placeholder = check_hindi_output(
            "# सारांश\n\n" + hindi_body + "TODO baaki hai.\n",
            language="hindi", required_sections=["सारांश"])
        self.assertEqual(placeholder["verdict"], "REWORK")
        secret_value = "abcd1234efgh5678"
        secret = check_hindi_output(
            "# सारांश\n\n" + hindi_body
            + f"api_key = '{secret_value}'\n",
            language="hindi", required_sections=["सारांश"])
        self.assertEqual(secret["verdict"], "REJECT")
        self.assertNotIn(secret_value, " ".join(secret["reasons"]))

    def test_research_citation_gate_pass_and_rework(self):
        sources = {"inputs/notes.md": "पहली पंक्ति\nदूसरी पंक्ति\n"}
        good = ("# सारांश\n\n## मुख्य बिंदु\n\n"
                "- दुकान सुबह नौ बजे खुलती है और हिसाब शाम को मिलता "
                "है। [source: inputs/notes.md:1]\n\n"
                "## स्रोत\n\n- inputs/notes.md\n")
        gate = check_hindi_output(
            good, language="hindi",
            required_sections=["मुख्य बिंदु", "स्रोत"],
            sources=sources, require_citations=True)
        self.assertTrue(gate["ok"], gate)

        uncited = good.replace(" [source: inputs/notes.md:1]", "")
        gate = check_hindi_output(
            uncited, language="hindi",
            required_sections=["मुख्य बिंदु", "स्रोत"],
            sources=sources, require_citations=True)
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertIn("uncited_claim", codes(gate))

        invented = good.replace("inputs/notes.md:1",
                                "inputs/bana-hua.md:1")
        gate = check_hindi_output(
            invented, language="hindi",
            required_sections=["मुख्य बिंदु", "स्रोत"],
            sources=sources, require_citations=True)
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertIn("unknown_source", codes(gate))

    def test_gate_never_raises_on_bad_input(self):
        for bad in (None, 42, b"bytes", ["list"]):
            gate = check_hindi_output(bad, language="hindi")
            self.assertFalse(gate["ok"], repr(bad))
        gate = check_hindi_output("कुछ हिंदी text यहाँ है।",
                                  language="urdu")
        self.assertFalse(gate["ok"])
        self.assertIn("bad_language", codes(gate))


class NuktaByteExactTests(unittest.TestCase):
    def test_nukta_word_is_base_plus_combining_sign(self):
        self.assertEqual([hex(ord(c)) for c in NUKTA_WORD],
                         ["0x915", "0x93c", "0x93e", "0x928",
                          "0x942", "0x928"])
        self.assertIn(NUKTA_UTF8, NUKTA_WORD.encode("utf-8"))
        self.assertNotIn(PRECOMPOSED_UTF8,
                         NUKTA_WORD.encode("utf-8"))
        self.assertTrue(unicodedata.is_normalized("NFC", NUKTA_WORD))

    def test_hindi_templates_carry_byte_exact_nukta(self):
        for template in list_templates(language="hindi"):
            blob = (template["goal"] + template["sample_output"])
            self.assertIn(NUKTA_UTF8, blob.encode("utf-8"),
                          template["id"])
            self.assertNotIn(PRECOMPOSED_UTF8, blob.encode("utf-8"),
                             template["id"])

    def test_no_precomposed_nukta_anywhere_in_pack(self):
        for template in ALL:
            plan = build_template_plan(template["id"])
            blob = json.dumps(plan, ensure_ascii=False) \
                + template["sample_output"] + template["goal"]
            bad = [hex(ord(c)) for c in blob
                   if 0x0958 <= ord(c) <= 0x095F]
            self.assertEqual(bad, [], template["id"])
            self.assertTrue(unicodedata.is_normalized("NFC", blob),
                            template["id"])

    def test_goal_nukta_survives_plan_and_json_round_trip(self):
        goal = f"{NUKTA_WORD} aur {chr(0x92B)}{NUKTA}ाइल wala kaam"
        plan = build_template_plan("docs-hindi-readme", goal)
        self.assertEqual(plan["goal"].encode("utf-8"),
                         goal.encode("utf-8"))
        for ensure_ascii in (False, True):
            restored = json.loads(
                json.dumps(plan, ensure_ascii=ensure_ascii))
            self.assertEqual(restored["goal"].encode("utf-8"),
                             goal.encode("utf-8"))

    def test_gate_does_not_mutate_text(self):
        text = (f"# सारांश\n\n{NUKTA_WORD} का पालन ज़रूरी है और यह "
                "बात हर दिन याद रखनी चाहिए।\n")
        before = text.encode("utf-8")
        gate = check_hindi_output(text, language="hindi",
                                  required_sections=["सारांश"])
        self.assertTrue(gate["ok"], gate)
        self.assertEqual(text.encode("utf-8"), before)

    def test_correct_nukta_passes_integrity_gate(self):
        gate = check_hindi_output(
            f"# सारांश\n\n{NUKTA_WORD} का पालन ज़रूरी है और यह बात "
            "हर दिन याद रखनी चाहिए।\n",
            language="hindi", required_sections=["सारांश"])
        self.assertTrue(gate["ok"], gate)
        self.assertNotIn("precomposed_nukta", codes(gate))
        self.assertNotIn("orphan_nukta", codes(gate))

    def test_precomposed_nukta_is_flagged_not_fixed(self):
        gate = check_hindi_output(
            f"# सारांश\n\n{PRECOMPOSED_WORD} का पालन ज़रूरी है और "
            "यह बात हर दिन याद रखनी चाहिए।\n",
            language="hindi", required_sections=["सारांश"])
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertTrue(
            {"precomposed_nukta", "not_nfc"} & codes(gate), gate)

    def test_orphan_nukta_is_flagged(self):
        gate = check_hindi_output(
            f"# सारांश\n\n{NUKTA}शब्द गलत लिखा है और यह बात हर दिन "
            "याद रखनी चाहिए, ध्यान से देखें।\n",
            language="hindi", required_sections=["सारांश"])
        self.assertEqual(gate["verdict"], "REWORK")
        self.assertIn("orphan_nukta", codes(gate))

    def test_deepcopy_preserves_nukta_bytes(self):
        plan = build_template_plan("research-hindi-notes-saaransh")
        clone = copy.deepcopy(plan)
        self.assertEqual(
            json.dumps(clone, ensure_ascii=False).encode("utf-8"),
            json.dumps(plan, ensure_ascii=False).encode("utf-8"))


class EvidenceTests(unittest.TestCase):
    def test_validate_template_pack_ok(self):
        result = validate_template_pack()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["template_count"], len(ALL))
        self.assertEqual(result["sample_gates_passed"], len(ALL))
        self.assertGreaterEqual(result["contracts_checked"], 12)

    def test_hindi_first_claim_unlocked_by_computed_evidence(self):
        evidence = hindi_first_evidence()
        self.assertTrue(evidence["claim_unlocked"], evidence)
        self.assertEqual(evidence["template_count"], len(ALL))
        self.assertEqual(set(evidence["categories"]), set(CATEGORIES))
        self.assertEqual(set(evidence["goal_languages"]),
                         set(LANGUAGES))
        self.assertTrue(all(evidence["nukta_probes"].values()),
                        evidence["nukta_probes"])
        self.assertEqual(evidence["errors"], [])

    def test_evidence_limits_are_honest(self):
        limits = " ".join(hindi_first_evidence()["limits"]).casefold()
        self.assertIn("first/only/better", limits)
        self.assertIn("not proven", limits)
        self.assertIn("never auto-fixes", limits)

    def test_module_is_stdlib_only(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "baithak", "templates_hindi.py")
        with open(path, encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0]
                                for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    imported.add(node.module.split(".")[0])
        allowed = {"__future__", "copy", "re", "unicodedata"}
        self.assertLessEqual(imported, allowed, imported)


class Wave11NewTemplateTests(unittest.TestCase):
    """Task 89: five new templates, same gates as the original 8."""

    NEW_IDS = (
        "coding-hindi-bill-banao",
        "coding-hinglish-stock-ginti",
        "research-hindi-yojana-notes",
        "research-hinglish-school-notes",
        "docs-hindi-faq",
    )

    def test_five_new_templates_present_total_thirteen(self):
        ids = {t["id"] for t in ALL}
        for new_id in self.NEW_IDS:
            self.assertIn(new_id, ids)
        self.assertEqual(len(ALL), 13)

    def test_new_template_category_and_language_mix(self):
        new = [get_template(i) for i in self.NEW_IDS]
        self.assertEqual(
            [t["category"] for t in new],
            ["coding", "coding", "research", "research", "docs"])
        self.assertEqual(
            [t["language"] for t in new],
            ["hindi", "hinglish", "hindi", "hinglish", "hindi"])
        # Pack totals after Wave 11.
        self.assertEqual(len(BY_CATEGORY["coding"]), 5)
        self.assertEqual(len(BY_CATEGORY["research"]), 5)
        self.assertEqual(len(BY_CATEGORY["docs"]), 3)

    def test_new_plans_contracts_valid_and_offline(self):
        for new_id in self.NEW_IDS:
            plan = build_template_plan(new_id)
            self.assertIs(plan["network"], False, new_id)
            self.assertEqual(plan["budget_inr"], 0, new_id)
            self.assertEqual(plan["goal"],
                             get_template(new_id)["goal"], new_id)
            for contract in plan["contracts"]:
                result = validate_contract(contract)
                self.assertTrue(result["ok"], (new_id, result))
                self.assertEqual(result["warnings"], [],
                                 (new_id, result))

    def test_new_sample_outputs_pass_hindi_gate(self):
        for new_id in self.NEW_IDS:
            template = get_template(new_id)
            gate = check_hindi_output(
                template["sample_output"],
                language=template["output_language"],
                required_sections=template["required_sections"])
            self.assertTrue(gate["ok"], (new_id, gate))
            self.assertIn("output_language", gate["checks_run"])

    def test_new_research_samples_pass_citation_gate_via_pack(self):
        # Citation resolution against each template's labelled
        # sample sources is proven by the pack validator, which
        # must now count all 13 samples as passed.
        result = validate_template_pack()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["template_count"], 13)
        self.assertEqual(result["sample_gates_passed"], 13)

    def test_new_hindi_templates_byte_exact_nukta(self):
        for new_id in self.NEW_IDS:
            template = get_template(new_id)
            blob = template["goal"] + template["sample_output"]
            self.assertNotIn(PRECOMPOSED_UTF8,
                             blob.encode("utf-8"), new_id)
            self.assertTrue(unicodedata.is_normalized("NFC", blob),
                            new_id)
            if template["language"] == "hindi":
                self.assertIn(NUKTA_UTF8, blob.encode("utf-8"),
                              new_id)

    def test_new_docs_faq_sections(self):
        template = get_template("docs-hindi-faq")
        self.assertEqual(template["required_sections"],
                         ["आम सवाल", "जवाब", "मदद"])
        plan = build_template_plan("docs-hindi-faq")
        self.assertEqual(plan["outputs"],
                         ["docs/faq-hindi.md",
                          "docs/jaanch-report.json"])


if __name__ == "__main__":
    unittest.main()
