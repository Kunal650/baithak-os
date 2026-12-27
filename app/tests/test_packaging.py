"""Tests for app/pyproject.toml packaging (Wave 4, Task 25/600).

Run:  python3 -m unittest discover -s app/tests -v
  or: python3 app/tests/test_packaging.py
Stdlib only. Parses pyproject.toml with tomllib; installs/publishes nothing.
"""

import importlib
import inspect
import sys
import tomllib
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
PYPROJECT = APP_DIR / "pyproject.toml"
sys.path.insert(0, str(APP_DIR))


def load_pyproject():
    with PYPROJECT.open("rb") as fh:
        return tomllib.load(fh)


class PackagingTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_pyproject()
        cls.project = cls.data.get("project", {})


class TestPyprojectParses(PackagingTestCase):
    def test_file_exists_and_parses(self):
        self.assertTrue(PYPROJECT.is_file())
        self.assertIsInstance(self.data, dict)
        self.assertIn("project", self.data)

    def test_name_and_version_present(self):
        self.assertEqual(self.project.get("name"), "baithak")
        version = self.project.get("version")
        self.assertIsInstance(version, str)
        self.assertTrue(version.strip())
        # Loose PEP 440 shape: dotted numeric release, optional suffix.
        self.assertRegex(version, r"^\d+(\.\d+)*([.!+a-zA-Z0-9_-]*)$")

    def test_requires_python_311_or_newer(self):
        self.assertEqual(self.project.get("requires-python"), ">=3.11")

    def test_mit_licence_metadata(self):
        licence = self.project.get("license")
        if isinstance(licence, dict):
            self.assertEqual(licence.get("text"), "MIT")
        else:  # SPDX string form
            self.assertEqual(licence, "MIT")
        classifiers = self.project.get("classifiers", [])
        self.assertIn("License :: OSI Approved :: MIT License", classifiers)

    def test_no_dependencies_declared(self):
        # Stdlib-only package: no runtime deps, required or optional.
        self.assertEqual(self.project.get("dependencies", []), [])
        for group, deps in self.project.get("optional-dependencies", {}).items():
            self.assertEqual(deps, [], f"optional-dependencies[{group!r}] not empty")

    def test_package_discovery_scoped_to_baithak(self):
        find = (
            self.data.get("tool", {})
            .get("setuptools", {})
            .get("packages", {})
            .get("find", {})
        )
        self.assertEqual(find.get("include"), ["baithak*"])
        self.assertTrue((APP_DIR / "baithak" / "__init__.py").is_file())


class TestEntryPoint(PackagingTestCase):
    def test_console_script_declared_exactly(self):
        scripts = self.project.get("scripts", {})
        self.assertEqual(scripts.get("baithak"), "baithak.cli:main")

    def test_entry_point_target_importable_and_callable(self):
        target = self.project["scripts"]["baithak"]
        module_name, _, attr = target.partition(":")
        module = importlib.import_module(module_name)
        func = getattr(module, attr)
        self.assertTrue(callable(func))

    def test_entry_point_callable_with_no_arguments(self):
        # Console scripts are invoked with zero arguments; cli.main's
        # argv parameter must therefore have a default (None).
        from baithak.cli import main

        params = inspect.signature(main).parameters.values()
        required = [
            p.name
            for p in params
            if p.default is inspect.Parameter.empty
            and p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        self.assertEqual(required, [])


if __name__ == "__main__":
    unittest.main()
