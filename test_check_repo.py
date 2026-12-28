import sys
import tempfile
import unittest
import contextlib
import io
import json
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_repo


class CheckRepoTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_reports_missing_node_tool(self):
        (self.repo / ".nvmrc").write_text("20.11.0\n", encoding="utf-8")
        with patch.object(check_repo.shutil, "which", return_value=None):
            missing, notes, ok = check_repo.check_repo(self.repo)
        self.assertEqual(missing, ["Node.js 20.11.0 (node not found)"])
        self.assertEqual(notes, [])
        self.assertEqual(ok, [])

    def test_reports_wrong_node_version(self):
        (self.repo / ".nvmrc").write_text("20.11.0\n", encoding="utf-8")
        with (
            patch.object(check_repo.shutil, "which", return_value="/usr/bin/node"),
            patch.object(check_repo.subprocess, "check_output", return_value="v22.0.0"),
        ):
            missing, notes, ok = check_repo.check_repo(self.repo)
        self.assertEqual(missing, ["Node.js 20.11.0 (found v22.0.0)"])
        self.assertEqual(notes, [])
        self.assertEqual(ok, [])

    def test_missing_config_files_add_note(self):
        missing, notes, ok = check_repo.check_repo(self.repo)
        self.assertEqual(missing, [])
        self.assertEqual(notes, ["No supported config files found"])
        self.assertEqual(ok, [])

    def test_reports_missing_npm_package(self):
        (self.repo / "package.json").write_text(json.dumps({"dependencies": {"example-package": "1.0"}}), encoding="utf-8")
        (self.repo / "node_modules").mkdir()
        missing, _, ok = check_repo.check_repo(self.repo)
        self.assertEqual(missing, ["npm package: example-package"])
        self.assertEqual(ok, [])

    def test_reports_missing_python_package(self):
        (self.repo / "requirements.txt").write_text("certainly-not-installed-test-package-9281==1.0\n", encoding="utf-8")
        with patch.object(check_repo, "installed_python_packages", return_value=set()):
            missing, _, ok = check_repo.check_repo(self.repo)
        self.assertEqual(missing, ["Python package: certainly-not-installed-test-package-9281"])
        self.assertEqual(ok, [])

    def test_requirements_options_and_urls_are_skipped_without_echoing_credentials(self):
        credential = "private-user:secret-token"
        requirements = f"-r base.txt\n--index-url https://{credential}@packages.example/simple\ngit+https://{credential}@example.org/repo.git#egg=hidden-name\n"
        (self.repo / "requirements.txt").write_text(requirements, encoding="utf-8")
        with patch.object(check_repo, "installed_python_packages", return_value=set()):
            missing, notes, _ = check_repo.check_repo(self.repo)
        self.assertEqual(missing, [])
        self.assertEqual(notes.count("Skipped a requirements.txt option line"), 2)
        self.assertEqual(notes.count("Skipped a URL requirement in requirements.txt"), 1)
        self.assertIn("Python packages checked against the current Python environment, not the repo's virtual environment", notes)
        self.assertNotIn(credential, "\n".join(missing + notes))

    def test_package_json_node_engine_ranges(self):
        for engine, actual, expected_missing in (
            (">=18", "v20.1.0", False),
            (">= 18", "v20.1.0", False),
            ("^20", "v20.11.0", False),
            ("18.x", "v19.0.0", True),
            (">=18 <23", "v23.0.0", True),
            ("20", "v20.13.2", False),
            ("20.11", "v20.11.7", False),
            ("20", "v21.0.0", True),
            ("20.11", "v20.12.0", True),
        ):
            with self.subTest(engine=engine):
                (self.repo / "package.json").write_text(json.dumps({"engines": {"node": engine}}), encoding="utf-8")
                with (
                    patch.object(check_repo.shutil, "which", return_value="/usr/bin/node"),
                    patch.object(check_repo.subprocess, "check_output", return_value=actual),
                ):
                    missing, notes, ok = check_repo.check_repo(self.repo)
                self.assertEqual(bool(missing), expected_missing)
                self.assertEqual(notes, [])
                if not expected_missing:
                    self.assertEqual(ok, [f"Node.js {actual} meets {engine}"])

    def test_complex_node_engine_range_adds_note(self):
        (self.repo / "package.json").write_text(json.dumps({"engines": {"node": ">=18 || ^20"}}), encoding="utf-8")
        with (
            patch.object(check_repo.shutil, "which", return_value="/usr/bin/node"),
            patch.object(check_repo.subprocess, "check_output", return_value="v20.0.0"),
        ):
            missing, notes, ok = check_repo.check_repo(self.repo)
        self.assertEqual(missing, [])
        self.assertEqual(notes, ["Could not check package.json engines.node range"])
        self.assertEqual(ok, [])

    def test_output_lists_passed_node_engine_check_in_ok_section(self):
        (self.repo / "package.json").write_text(json.dumps({"engines": {"node": ">= 18"}}), encoding="utf-8")
        output = io.StringIO()
        with (
            patch.object(check_repo.shutil, "which", return_value="/usr/bin/node"),
            patch.object(check_repo.subprocess, "check_output", return_value="v26.13.1"),
            patch.object(check_repo.sys, "argv", ["check_repo.py", str(self.repo)]),
            contextlib.redirect_stdout(output),
        ):
            check_repo.main()
        self.assertIn("OK:\n  Node.js v26.13.1 meets >= 18", output.getvalue())

    def test_unset_env_variable_name_is_printed_but_value_is_not(self):
        secret = "super-secret-sample-value"
        (self.repo / ".env.example").write_text(f"SAMPLE_TOKEN={secret}\n", encoding="utf-8")
        output = io.StringIO()
        with (
            patch.dict(check_repo.os.environ, {}, clear=True),
            patch.object(check_repo.sys, "argv", ["check_repo.py", str(self.repo)]),
            contextlib.redirect_stdout(output),
        ):
            check_repo.main()
        self.assertIn("Environment variable: SAMPLE_TOKEN", output.getvalue())
        self.assertNotIn(secret, output.getvalue())

    def test_env_file_definition_suppresses_missing_name_without_printing_value(self):
        secret = "private-local-value"
        (self.repo / ".env.example").write_text("SAMPLE_TOKEN=placeholder\n", encoding="utf-8")
        (self.repo / ".env").write_text(f"SAMPLE_TOKEN={secret}\n", encoding="utf-8")
        with patch.dict(check_repo.os.environ, {}, clear=True):
            missing, _, ok = check_repo.check_repo(self.repo)
        self.assertNotIn("Environment variable: SAMPLE_TOKEN", missing)
        self.assertNotIn(secret, "\n".join(missing))
        self.assertIn("Environment variable SAMPLE_TOKEN is defined", ok)

    def test_nvmrc_version_forms(self):
        for wanted, actual in (("20", "v20.11.0"), ("20.11", "v20.11.4"), ("v20.11.0", "v20.11.0"), ("lts/*", "v22.4.1")):
            with self.subTest(wanted=wanted):
                (self.repo / ".nvmrc").write_text(wanted + "\n", encoding="utf-8")
                with (
                    patch.object(check_repo.shutil, "which", return_value="/usr/bin/node"),
                    patch.object(check_repo.subprocess, "check_output", return_value=actual),
                ):
                    missing, _, ok = check_repo.check_repo(self.repo)
                self.assertEqual(missing, [])
                self.assertIn(f"Node.js {actual} matches .nvmrc ({wanted})", ok)

    def test_export_variable_in_env_example_is_checked_by_name(self):
        secret = "do-not-display-this"
        (self.repo / ".env.example").write_text(f"export API_TOKEN={secret}\n", encoding="utf-8")
        output = io.StringIO()
        with (
            patch.dict(check_repo.os.environ, {}, clear=True),
            patch.object(check_repo.sys, "argv", ["check_repo.py", str(self.repo)]),
            contextlib.redirect_stdout(output),
        ):
            check_repo.main()
        self.assertIn("Environment variable: API_TOKEN", output.getvalue())
        self.assertNotIn(secret, output.getvalue())


if __name__ == "__main__":
    unittest.main()
