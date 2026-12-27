"""Tests for baithak.templates_coding (Wave 3, Task 19/600).

Run:  python -m unittest discover -s app/tests -v
  or: python app/tests/test_templates_coding.py
"""

import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # app/

from baithak.contracts import validate_contract  # noqa: E402
from baithak.templates_coding import (  # noqa: E402
    DEMO_GOAL,
    ROLES,
    demo_example,
    plan_coding_goal,
    validate_plan,
)

ENGLISH_GOAL = "Build a CSV sorter that sorts names and handles empty rows."
HINGLISH_GOAL = "CSV se Hindi naam sort karne wala tool banao, test ke saath."
# Devanagari with nukta (क़) and a ZWJ: byte-exact preservation matters.
HINDI_GOAL = "एक क़िताब-सूची वाला टूल बनाओ: हिन्दी‍ नाम क्रम में लगाओ।"


class TestDemoExample(unittest.TestCase):
    def test_demo_goal_is_the_mvp_word_counter_goal(self):
        self.assertEqual(
            DEMO_GOAL,
            "Ek Hindi word-counter tool banao: Devanagari aur English "
            "dono gine, test ke saath, aur ek chhota README bhi.",
        )

    def test_demo_example_plans_word_counter_team(self):
        plan = demo_example()
        self.assertEqual(plan["goal"], DEMO_GOAL)
        self.assertEqual(plan["language"], "hinglish")
        self.assertEqual(plan["module_name"], "word_counter")
        self.assertEqual(
            plan["outputs"],
            ["word_counter.py", "test_word_counter.py", "README.md"],
        )
        self.assertEqual([t["role"] for t in plan["tasks"]],
                         ["coder", "tester", "docs"])
        self.assertEqual([t["worker"] for t in plan["tasks"]],
                         ["Coder", "Tester", "Docs"])

    def test_demo_criteria_name_the_objective_hindi_case(self):
        plan = demo_example()
        coder = plan["tasks"][0]["contract"]["acceptance_criteria"]
        tester = plan["tasks"][1]["contract"]["acceptance_criteria"]
        self.assertTrue(any("नमस्ते दुनिया hello" in c and "== 3" in c
                            for c in coder))
        self.assertTrue(any("नमस्ते दुनिया hello" in c for c in tester))
        self.assertTrue(any(
            "python -m unittest test_word_counter -v" in c
            for c in tester))

    def test_demo_example_is_fresh_each_call(self):
        first = demo_example()
        first["tasks"][0]["outputs"].append("garbar.py")
        first["goal"] = "changed"
        second = demo_example()
        self.assertEqual(second["goal"], DEMO_GOAL)
        self.assertEqual(second["tasks"][0]["outputs"],
                         ["word_counter.py"])


class TestContractsValid(unittest.TestCase):
    def assert_plan_contracts_valid(self, plan):
        self.assertTrue(validate_plan(plan)["ok"],
                        validate_plan(plan)["errors"])
        for task in plan["tasks"]:
            result = validate_contract(task["contract"])
            self.assertTrue(result["ok"],
                            f"{task['role']}: {result['errors']}")
            self.assertEqual(result["errors"], [])
            self.assertEqual(result["warnings"], [],
                             f"{task['role']}: {result['warnings']}")
            self.assertEqual(task["contract"]["id"], task["id"])
            self.assertEqual(task["contract"]["budget_inr"], 0)
            self.assertEqual(task["contract"]["risk_tier"], "R1")

    def test_demo_contracts_valid(self):
        self.assert_plan_contracts_valid(demo_example())

    def test_english_hinglish_hindi_contracts_valid(self):
        for goal in (ENGLISH_GOAL, HINGLISH_GOAL, HINDI_GOAL):
            with self.subTest(goal=goal):
                self.assert_plan_contracts_valid(plan_coding_goal(goal))

    def test_goal_with_placeholder_word_still_valid(self):
        # The verbatim goal must not poison its own contract.
        plan = plan_coding_goal("Ek tool banao jo TODO list sambhale.")
        self.assert_plan_contracts_valid(plan)
        self.assertIn("TODO", plan["goal"])

    def test_acceptance_criteria_are_objective_gates(self):
        plan = plan_coding_goal(ENGLISH_GOAL, module_name="csv_sorter")
        by_role = {t["role"]: t["contract"]["acceptance_criteria"]
                   for t in plan["tasks"]}
        for role, criteria in by_role.items():
            self.assertGreaterEqual(len(criteria), 3, role)
            self.assertLessEqual(len(criteria), 7, role)
            self.assertTrue(all(c.strip() for c in criteria), role)
        self.assertTrue(any("py_compile csv_sorter.py" in c
                            and "exits 0" in c
                            for c in by_role["coder"]))
        self.assertTrue(any("python -m unittest test_csv_sorter -v" in c
                            and "exits 0" in c
                            for c in by_role["tester"]))
        self.assertTrue(any("example command" in c and "exits 0" in c
                            for c in by_role["docs"]))


class TestDeclaredOutputs(unittest.TestCase):
    def test_outputs_declared_per_role_and_unique(self):
        plan = plan_coding_goal(HINGLISH_GOAL, module_name="naam_sort")
        expected = {
            "coder": ["naam_sort.py"],
            "tester": ["test_naam_sort.py"],
            "docs": ["README.md"],
        }
        for task in plan["tasks"]:
            self.assertEqual(task["outputs"], expected[task["role"]])
            # Declared outputs are exactly the contract's scope_in.
            self.assertEqual(task["contract"]["scope_in"],
                             task["outputs"])
            # Other workers' outputs are explicitly out of scope.
            for other in plan["outputs"]:
                if other not in task["outputs"]:
                    self.assertIn(other, task["contract"]["scope_out"])
            self.assertTrue(
                set(task["contract"]["scope_in"]).isdisjoint(
                    task["contract"]["scope_out"]))
        self.assertEqual(len(plan["outputs"]),
                         len(set(plan["outputs"])))

    def test_default_module_names(self):
        self.assertEqual(plan_coding_goal(ENGLISH_GOAL)["outputs"],
                         ["main.py", "test_main.py", "README.md"])
        self.assertEqual(
            plan_coding_goal("Write a word counter in Python.")
            ["module_name"], "word_counter")

    def test_dependencies_point_at_earlier_tasks(self):
        plan = demo_example()
        coder, tester, docs = plan["tasks"]
        self.assertEqual(coder["depends_on"], [])
        self.assertEqual(tester["depends_on"], [coder["id"]])
        self.assertEqual(docs["depends_on"], [coder["id"], tester["id"]])


class TestDeterministicPlanner(unittest.TestCase):
    def test_same_goal_same_seed_identical_plan(self):
        for goal in (DEMO_GOAL, ENGLISH_GOAL, HINDI_GOAL):
            with self.subTest(goal=goal):
                first = plan_coding_goal(goal, seed=7)
                second = plan_coding_goal(goal, seed=7)
                self.assertEqual(first, second)
                self.assertEqual(
                    json.dumps(first, ensure_ascii=False, sort_keys=True),
                    json.dumps(second, ensure_ascii=False, sort_keys=True),
                )

    def test_different_seed_changes_ids_not_structure(self):
        first = plan_coding_goal(DEMO_GOAL, seed=0)
        second = plan_coding_goal(DEMO_GOAL, seed=1)
        self.assertNotEqual([t["id"] for t in first["tasks"]],
                            [t["id"] for t in second["tasks"]])
        self.assertEqual(first["outputs"], second["outputs"])
        self.assertEqual([t["role"] for t in first["tasks"]],
                         [t["role"] for t in second["tasks"]])
        self.assertTrue(validate_plan(second)["ok"])

    def test_mutating_a_plan_does_not_affect_the_next(self):
        plan = plan_coding_goal(ENGLISH_GOAL)
        plan["tasks"][0]["contract"]["scope_in"].append("evil.py")
        plan["outputs"].clear()
        fresh = plan_coding_goal(ENGLISH_GOAL)
        self.assertEqual(fresh["tasks"][0]["contract"]["scope_in"],
                         ["main.py"])
        self.assertEqual(len(fresh["outputs"]), 3)


class TestGoalPreservedByteExact(unittest.TestCase):
    def test_hindi_goal_byte_exact_everywhere(self):
        plan = plan_coding_goal(HINDI_GOAL)
        self.assertEqual(plan["language"], "hindi")
        self.assertEqual(plan["goal"].encode("utf-8"),
                         HINDI_GOAL.encode("utf-8"))
        for task in plan["tasks"]:
            self.assertEqual(task["goal"].encode("utf-8"),
                             HINDI_GOAL.encode("utf-8"))
            self.assertIn(HINDI_GOAL, task["brief"])

    def test_whitespace_and_newlines_preserved(self):
        goal = "  Ek tool banao:\n  naam sort karo,  test ke saath.  \n"
        plan = plan_coding_goal(goal)
        self.assertEqual(plan["goal"], goal)
        self.assertTrue(all(t["goal"] == goal for t in plan["tasks"]))
        self.assertEqual(plan["language"], "hinglish")

    def test_language_detection(self):
        self.assertEqual(plan_coding_goal(ENGLISH_GOAL)["language"],
                         "english")
        self.assertEqual(plan_coding_goal(HINGLISH_GOAL)["language"],
                         "hinglish")
        self.assertEqual(plan_coding_goal(HINDI_GOAL)["language"],
                         "hindi")


class TestValidatePlan(unittest.TestCase):
    def test_tampered_output_fails(self):
        plan = demo_example()
        plan["tasks"][0]["outputs"] = []
        result = validate_plan(plan)
        self.assertFalse(result["ok"])
        self.assertTrue(result["errors"])

    def test_tampered_contract_fails(self):
        plan = demo_example()
        plan["tasks"][1]["contract"]["budget_inr"] = -5
        self.assertFalse(validate_plan(plan)["ok"])

    def test_tampered_goal_fails(self):
        plan = demo_example()
        plan["tasks"][2]["goal"] = "transliterated goal"
        self.assertFalse(validate_plan(plan)["ok"])

    def test_self_dependency_fails(self):
        plan = demo_example()
        plan["tasks"][0]["depends_on"] = [plan["tasks"][0]["id"]]
        self.assertFalse(validate_plan(plan)["ok"])

    def test_garbage_input_never_raises(self):
        for bad in (None, "plan", 42, {}, {"goal": DEMO_GOAL},
                    {"goal": DEMO_GOAL, "tasks": [None, None, None]}):
            with self.subTest(bad=repr(bad)):
                result = validate_plan(bad)
                self.assertFalse(result["ok"])
                self.assertTrue(result["errors"])


class TestBadInput(unittest.TestCase):
    def test_bad_goals_raise(self):
        with self.assertRaises(TypeError):
            plan_coding_goal(None)
        with self.assertRaises(TypeError):
            plan_coding_goal(123)
        with self.assertRaises(ValueError):
            plan_coding_goal("")
        with self.assertRaises(ValueError):
            plan_coding_goal("   \n  ")
        with self.assertRaises(ValueError):
            plan_coding_goal("tool\x00banao")

    def test_bad_seed_raises(self):
        with self.assertRaises(TypeError):
            plan_coding_goal(DEMO_GOAL, seed=True)
        with self.assertRaises(TypeError):
            plan_coding_goal(DEMO_GOAL, seed="0")
        with self.assertRaises(ValueError):
            plan_coding_goal(DEMO_GOAL, seed=-1)

    def test_bad_module_name_raises(self):
        for name in ("", "Main", "my-tool", "2cool", "class",
                     "test_main", "../escape", "a/b"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    plan_coding_goal(ENGLISH_GOAL, module_name=name)
        with self.assertRaises(TypeError):
            plan_coding_goal(ENGLISH_GOAL, module_name=42)

    def test_roles_constant_matches_plan_order(self):
        self.assertEqual(ROLES, ("coder", "tester", "docs"))
        plan = copy.deepcopy(demo_example())
        self.assertEqual(tuple(t["role"] for t in plan["tasks"]), ROLES)


if __name__ == "__main__":
    unittest.main()
