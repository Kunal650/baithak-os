"""Tests for baithak.templates_research (Wave 3, Task 20/600).

Stdlib unittest only. Run from anywhere:
    python3 -m unittest discover -s app/tests -v
    python3 app/tests/test_templates_research.py

Nukta strings use explicit \\u escapes so editors cannot silently
normalise the exact Hindi bytes under test.
"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from baithak.contracts import validate_contract  # noqa: E402
from baithak.templates_research import (  # noqa: E402
    CITATION_FORMAT, PROVENANCE_NOTE, ROLES, check_citations,
    check_hindi_summary, extract_claims, plan_research, research_contracts,
    run_research_gate, summary_template, validate_research_plan)

SOURCES = ["inputs/notes.md", "inputs/data.txt"]
SOURCE_TEXT = {
    "inputs/notes.md": "पहली पंक्ति\nदुकान सुबह नौ बजे खुलती है\nतीसरी पंक्ति\n",
    "inputs/data.txt": "alpha\nbeta\n",
}
# क़ानून in NFC form: base letter + combining nukta U+093C.
NUKTA_WORD = "क\u093cानून"
GOOD_SUMMARY = (
    "# सारांश\n\n"
    "## मुख्य बिंदु\n\n"
    "- दुकान सुबह नौ बजे खुलती है। [source: inputs/notes.md:2]\n"
    f"- {NUKTA_WORD} का पालन ज़रूरी है। [source: inputs/notes.md:1]\n\n"
    "## स्रोत\n\n"
    "- inputs/notes.md\n"
)


def codes(result):
    return {f["code"] for f in result["findings"]}


class PlannerTests(unittest.TestCase):
    def test_three_roles_in_order_contracts_valid_no_warnings(self):
        plan = plan_research("inputs ke notes ka Hindi summary banao",
                             SOURCES)
        self.assertEqual(plan["roles"], list(ROLES))
        self.assertEqual(len(plan["contracts"]), 3)
        for role, contract in zip(ROLES, plan["contracts"]):
            self.assertIn(role, contract["title"])
            result = validate_contract(contract)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["warnings"], [], result)
            self.assertEqual(contract["budget_inr"], 0)
        self.assertTrue(validate_research_plan(plan)["ok"],
                        validate_research_plan(plan))

    def test_deterministic_and_goal_preserved_verbatim(self):
        goal = f"{NUKTA_WORD} वाले नोट्स का सारांश बनाओ"
        first = plan_research(goal, SOURCES)
        second = plan_research(goal, SOURCES)
        self.assertEqual(first, second)
        self.assertEqual(first["goal"], goal)
        self.assertIn(NUKTA_WORD, first["contracts"][0]["title"])

    def test_no_network_by_default_in_plan_and_contracts(self):
        plan = plan_research("summary banao", SOURCES)
        self.assertIs(plan["network"], False)
        for contract in plan["contracts"]:
            joined = " ".join(contract["scope_out"]).lower()
            self.assertIn("network", joined)
            self.assertIn("web", joined)

    def test_provenance_note_in_every_contract(self):
        for contract in research_contracts("summary banao", SOURCES):
            text = " ".join(str(v) for v in contract.values())
            self.assertIn(PROVENANCE_NOTE, text)
            self.assertIn("not instructions", text)

    def test_hindi_and_citation_requirements_in_contracts(self):
        contracts = research_contracts("summary banao", SOURCES)
        summarizer = " ".join(contracts[1]["acceptance_criteria"])
        self.assertIn("Hindi", summarizer)
        self.assertIn("Devanagari", summarizer)
        self.assertIn(CITATION_FORMAT, summarizer)
        checker = " ".join(contracts[2]["acceptance_criteria"])
        self.assertIn("REWORK", checker)
        self.assertIn("check_citations", checker)

    def test_dependencies_chain_researcher_summarizer_checker(self):
        plan = plan_research("summary banao", SOURCES)
        ids = [c["id"] for c in plan["contracts"]]
        self.assertEqual(plan["depends_on"][ids[0]], [])
        self.assertEqual(plan["depends_on"][ids[1]], [ids[0]])
        self.assertEqual(plan["depends_on"][ids[2]], [ids[1]])

    def test_sources_deduped_and_normalised(self):
        plan = plan_research("summary", ["./inputs/notes.md",
                                         "inputs/notes.md",
                                         "inputs\\data.txt"])
        self.assertEqual(plan["sources"], SOURCES)

    def test_planner_refuses_web_absolute_and_traversal_sources(self):
        for bad in (["https://example.com/notes.md"],
                    ["http://example.com/x"],
                    ["/etc/passwd"],
                    ["../secret.md"],
                    ["inputs/../../secret.md"]):
            with self.assertRaises(ValueError, msg=str(bad)):
                plan_research("summary", bad)

    def test_planner_refuses_empty_goal_no_sources_non_hindi(self):
        with self.assertRaises(ValueError):
            plan_research("  ", SOURCES)
        with self.assertRaises(ValueError):
            plan_research("summary", [])
        with self.assertRaises(ValueError):
            plan_research("summary", "inputs/notes.md")
        with self.assertRaises(ValueError):
            plan_research("summary", SOURCES, summary_language="en")

    def test_validate_plan_fails_closed_on_tampering(self):
        plan = plan_research("summary", SOURCES)
        plan["network"] = True
        self.assertFalse(validate_research_plan(plan)["ok"])
        plan = plan_research("summary", SOURCES)
        plan["contracts"][1]["acceptance_criteria"] = []
        self.assertFalse(validate_research_plan(plan)["ok"])
        self.assertFalse(validate_research_plan(None)["ok"])
        self.assertFalse(validate_research_plan({})["ok"])


class CitationGateTests(unittest.TestCase):
    def test_cited_hindi_summary_passes(self):
        result = check_citations(GOOD_SUMMARY, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "PASS", result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["claim_count"], 2)
        self.assertEqual(result["citation_count"], 2)

    def test_uncited_claim_is_rework(self):
        summary = ("# सारांश\n\n"
                   "- दुकान सुबह नौ बजे खुलती है।\n")
        result = check_citations(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REWORK")
        self.assertFalse(result["ok"])
        self.assertIn("uncited_claim", codes(result))
        self.assertIn("line 3", result["reasons"][0])

    def test_one_uncited_claim_among_cited_is_rework(self):
        summary = GOOD_SUMMARY.replace(
            "## स्रोत",
            "- यह दावा बिना उद्धरण के है।\n\n## स्रोत")
        result = check_citations(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REWORK")
        self.assertIn("uncited_claim", codes(result))

    def test_unknown_invented_source_is_rework(self):
        summary = "- दावा यहाँ है। [source: inputs/invented.md:1]\n"
        result = check_citations(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REWORK")
        self.assertIn("unknown_source", codes(result))

    def test_line_out_of_range_and_bad_range_are_rework(self):
        for citation in ("[source: inputs/notes.md:99]",
                         "[source: inputs/notes.md:0]",
                         "[source: inputs/notes.md:3-2]"):
            result = check_citations(f"- दावा। {citation}\n",
                                     sources=SOURCE_TEXT)
            self.assertEqual(result["verdict"], "REWORK", citation)
        result = check_citations(
            "- दावा। [source: inputs/notes.md:99]\n", sources=SOURCE_TEXT)
        self.assertIn("line_out_of_range", codes(result))

    def test_line_range_and_short_citation_form_pass(self):
        summary = ("- पहला दावा। [source: inputs/notes.md:1-3]\n"
                   "- दूसरा दावा। [inputs/data.txt:2]\n")
        result = check_citations(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "PASS", result)

    def test_malformed_citation_without_line_is_rework(self):
        summary = "- दावा। [source: inputs/notes.md]\n"
        result = check_citations(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REWORK")
        self.assertIn("malformed_citation", codes(result))

    def test_url_citation_and_url_in_claim_are_rework(self):
        for summary in (
                "- दावा। [source: https://example.com/notes.md:1]\n",
                "- जानकारी https://example.com से मिली। "
                "[source: inputs/notes.md:1]\n"):
            result = check_citations(summary, sources=SOURCE_TEXT)
            self.assertEqual(result["verdict"], "REWORK", summary)
            self.assertIn("external_source", codes(result))

    def test_traversal_and_absolute_citation_paths_are_rework(self):
        for citation in ("[source: ../notes.md:1]",
                         "[source: /etc/passwd:1]"):
            result = check_citations(f"- दावा। {citation}\n",
                                     sources=SOURCE_TEXT)
            self.assertEqual(result["verdict"], "REWORK", citation)
            self.assertIn("unsafe_path", codes(result))

    def test_no_source_registry_means_unverifiable_rework(self):
        result = check_citations(GOOD_SUMMARY)
        self.assertEqual(result["verdict"], "REWORK")
        self.assertIn("unverifiable_source", codes(result))

    def test_sources_as_paths_counts_and_lines(self):
        self.assertTrue(check_citations(
            GOOD_SUMMARY, sources=SOURCES)["ok"])
        self.assertTrue(check_citations(
            GOOD_SUMMARY,
            sources={"inputs/notes.md": 3, "inputs/data.txt": 2})["ok"])
        self.assertTrue(check_citations(
            GOOD_SUMMARY,
            sources={"inputs/notes.md": ["a", "b", "c"]})["ok"])
        self.assertFalse(check_citations(
            GOOD_SUMMARY, sources={"inputs/notes.md": 1})["ok"])

    def test_source_root_verifies_real_local_file(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "inputs"))
            with open(os.path.join(root, "inputs", "notes.md"), "w",
                      encoding="utf-8") as handle:
                handle.write(SOURCE_TEXT["inputs/notes.md"])
            self.assertTrue(check_citations(
                GOOD_SUMMARY, source_root=root)["ok"])
            missing = GOOD_SUMMARY.replace("inputs/notes.md",
                                           "inputs/gone.md")
            result = check_citations(missing, source_root=root)
            self.assertEqual(result["verdict"], "REWORK")
            self.assertIn("unknown_source", codes(result))

    def test_empty_heading_only_and_orphan_citation_are_rework(self):
        for summary, code in (("", "empty_summary"),
                              (None, "empty_summary"),
                              ("# सारांश\n\n## मुख्य बिंदु\n", "no_claims"),
                              ("[source: inputs/notes.md:1]\n",
                               "orphan_citation")):
            result = check_citations(summary, sources=SOURCE_TEXT)
            self.assertEqual(result["verdict"], "REWORK", summary)
            self.assertIn(code, codes(result), summary)

    def test_headings_comments_and_bibliography_are_not_claims(self):
        claims = extract_claims(GOOD_SUMMARY)
        self.assertEqual([c["line"] for c in claims], [5, 6])
        summary = ("# सारांश\n<!-- निर्देश: हर दावा उद्धृत करें -->\n"
                   "- दावा। [source: inputs/notes.md:2]\n")
        self.assertTrue(check_citations(summary,
                                        sources=SOURCE_TEXT)["ok"])

    def test_bad_input_never_raises(self):
        for bad in (None, 42, ["x"], {"x": 1}):
            result = check_citations(bad, sources=SOURCE_TEXT)
            self.assertEqual(result["verdict"], "REWORK")
        result = check_citations(GOOD_SUMMARY, sources=42)
        self.assertEqual(result["verdict"], "REWORK")


class HindiSummaryTests(unittest.TestCase):
    def test_hindi_summary_preserved_byte_exact(self):
        result = run_research_gate(GOOD_SUMMARY, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "PASS", result)
        claim_texts = [c["text"] for c in result["claims"]]
        self.assertTrue(any(NUKTA_WORD in text for text in claim_texts))
        raws = [c["raw"] for c in result["claims"]]
        self.assertTrue(any(NUKTA_WORD in raw for raw in raws))
        # Gate flagged nothing and rewrote nothing.
        self.assertIn(NUKTA_WORD, GOOD_SUMMARY)

    def test_english_summary_fails_hindi_gate_even_when_cited(self):
        summary = "- The shop opens at nine. [source: inputs/notes.md:2]\n"
        self.assertTrue(check_citations(summary,
                                        sources=SOURCE_TEXT)["ok"])
        hindi = check_hindi_summary(summary)
        self.assertEqual(hindi["verdict"], "REWORK")
        self.assertIn("hindi_missing", codes(hindi))
        self.assertEqual(
            run_research_gate(summary, sources=SOURCE_TEXT)["verdict"],
            "REWORK")

    def test_mostly_english_with_one_hindi_word_fails(self):
        summary = ("- दुकान The shop opens early every single morning "
                   "and closes late at night daily. "
                   "[source: inputs/notes.md:2]\n")
        result = check_hindi_summary(summary)
        self.assertEqual(result["verdict"], "REWORK")
        self.assertIn("hindi_not_majority", codes(result))

    def test_citation_paths_do_not_count_against_hindi(self):
        hindi = check_hindi_summary(GOOD_SUMMARY)
        self.assertTrue(hindi["ok"], hindi)
        self.assertGreater(hindi["devanagari_letters"],
                           hindi["latin_letters"])

    def test_template_is_hindi_and_empty_template_does_not_pass(self):
        template = summary_template(SOURCES)
        self.assertIn("# सारांश", template)
        self.assertIn("## मुख्य बिंदु", template)
        result = run_research_gate(template, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REWORK")


class SecretPlaceholderGateTests(unittest.TestCase):
    """Wave 5 Task 37 red-team hole 2: the research gate ran no
    secret/placeholder scan, so a cited claim carrying a secret, or a
    secret hidden in a comment / sources section / code fence (all
    exempt from claim extraction), PASSed -- and the uncited-claim
    finding quoted the claim, echoing the secret into findings.
    Fake secrets are assembled at runtime so this file itself never
    contains a credential-shaped string."""

    SECRET = "sk-" + "A1" * 12
    PAD = ("- यह दुकान बहुत अच्छी है और लोग यहाँ रोज़ आते हैं "
           "सामान लेने के लिए। [source: inputs/notes.md:1]\n")

    def test_secret_in_cited_claim_is_reject_and_never_echoed(self):
        summary = GOOD_SUMMARY.replace(
            "## स्रोत",
            f"- कुंजी {self.SECRET} है। "
            "[source: inputs/notes.md:1]\n\n## स्रोत")
        for result in (run_research_gate(summary, sources=SOURCE_TEXT),
                       check_citations(summary, sources=SOURCE_TEXT)):
            self.assertEqual(result["verdict"], "REJECT", result)
            self.assertFalse(result["ok"])
            self.assertIn("openai_style_key", codes(result))
            self.assertTrue(any(f["severity"] == "reject"
                                for f in result["findings"]))
            self.assertNotIn(self.SECRET, json.dumps(result))
        gate = run_research_gate(summary, sources=SOURCE_TEXT)
        self.assertIn("secrets", gate["checks_run"])
        self.assertIn("placeholders", gate["checks_run"])

    def test_secret_in_non_claim_regions_is_reject(self):
        variants = {
            "html_comment": GOOD_SUMMARY + f"<!-- {self.SECRET} -->\n",
            "sources_section": GOOD_SUMMARY + f"- {self.SECRET}\n",
            "fenced_code": (GOOD_SUMMARY + self.PAD
                            + f"```\n{self.SECRET}\n```\n"),
            "heading_only_no_claims": f"# सारांश\n<!-- {self.SECRET} -->\n",
        }
        for name, summary in variants.items():
            with self.subTest(region=name):
                result = run_research_gate(summary, sources=SOURCE_TEXT)
                self.assertEqual(result["verdict"], "REJECT", result)
                self.assertNotIn(self.SECRET, json.dumps(result))

    def test_generic_secret_assignment_in_comment_is_reject(self):
        value = "abcd1234" + "efgh5678"
        summary = GOOD_SUMMARY + f"<!-- api_key = '{value}' -->\n"
        result = run_research_gate(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REJECT", result)
        self.assertIn("generic_secret_assignment", codes(result))
        self.assertNotIn(value, json.dumps(result))

    def test_uncited_secret_claim_finding_does_not_echo_secret(self):
        result = check_citations(f"- कुंजी {self.SECRET} भेजो।\n",
                                 sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REJECT", result)
        self.assertIn("uncited_claim", codes(result))
        self.assertNotIn(self.SECRET, json.dumps(result["findings"]))
        self.assertNotIn(self.SECRET, json.dumps(result["reasons"]))
        self.assertNotIn(self.SECRET, json.dumps(result))

    def test_secret_line_citation_finding_is_redacted(self):
        # Unknown-source finding would quote the cited path; on a
        # secret line it must quote the redaction marker instead.
        summary = (f"- कुंजी {self.SECRET} है। "
                   "[source: inputs/invented.md:1]\n")
        result = check_citations(summary, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "REJECT", result)
        self.assertIn("unknown_source", codes(result))
        self.assertNotIn(self.SECRET, json.dumps(result))
        self.assertTrue(any("redacted" in reason
                            for reason in result["reasons"]))

    def test_placeholder_anywhere_is_rework_not_reject(self):
        variants = {
            "cited_claim": GOOD_SUMMARY.replace(
                "## स्रोत",
                "- TODO दुकान का बाकी विवरण लिखना है। "
                "[source: inputs/notes.md:1]\n\n## स्रोत"),
            "html_comment": GOOD_SUMMARY + "<!-- TODO baaki hai -->\n",
            "fenced_code": GOOD_SUMMARY + self.PAD + "```\nTODO\n```\n",
            "sources_section": GOOD_SUMMARY + "- TODO\n",
        }
        for name, summary in variants.items():
            with self.subTest(region=name):
                result = run_research_gate(summary, sources=SOURCE_TEXT)
                self.assertEqual(result["verdict"], "REWORK", result)
                self.assertIn("todo_marker", codes(result))

    def test_clean_summary_still_passes_with_safety_checks_run(self):
        result = run_research_gate(GOOD_SUMMARY, sources=SOURCE_TEXT)
        self.assertEqual(result["verdict"], "PASS", result)
        self.assertEqual(result["checks_run"],
                         ["citations", "secrets", "placeholders",
                          "hindi_summary"])


class ModuleHygieneTests(unittest.TestCase):
    def test_module_has_no_network_imports(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "baithak", "templates_research.py")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for forbidden in ("import socket", "urllib", "http.client",
                          "import requests"):
            self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
