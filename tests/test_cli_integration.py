from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from console.cli_router import run_cli


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )


class TestCliIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.db_path = self.base / "cli.db"
        self.out_dir = self.base / "out"
        self.repo_path = self.base / "sfdx_repo"
        self.repo_path.mkdir()

        _git(self.repo_path, "init", "-b", "main")
        _git(self.repo_path, "config", "user.email", "ci@example.com")
        _git(self.repo_path, "config", "user.name", "CI Bot")

        (self.repo_path / "sfdx-project.json").write_text(
            json.dumps({"packageDirectories": [{"path": "force-app", "default": True}], "sourceApiVersion": "61.0"}),
            encoding="utf-8",
        )
        cls_dir = self.repo_path / "force-app/main/default/classes"
        cls_dir.mkdir(parents=True)
        (cls_dir / "Hello.cls").write_text("public class Hello {}", encoding="utf-8")
        (cls_dir / "Hello.cls-meta.xml").write_text("<ApexClass/>", encoding="utf-8")
        (cls_dir / "HelloTest.cls").write_text("@isTest class HelloTest {}", encoding="utf-8")
        (cls_dir / "HelloTest.cls-meta.xml").write_text("<ApexClass/>", encoding="utf-8")
        _git(self.repo_path, "add", ".")
        _git(self.repo_path, "commit", "-m", "init")

        _git(self.repo_path, "checkout", "-b", "feat/hello")
        (cls_dir / "Hello.cls").write_text("public class Hello { public static String hi() { return 'hi'; } }", encoding="utf-8")
        _git(self.repo_path, "add", ".")
        _git(self.repo_path, "commit", "-m", "PROJ-99 update Hello")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_generate_exit_codes_and_artifacts(self) -> None:
        code = run_cli(
            [
                "--db", str(self.db_path),
                "generate",
                "--repo", str(self.repo_path),
                "--base", "does-not-exist",
                "--target", "feat/hello",
                "--non-interactive",
            ]
        )
        self.assertEqual(code, 2)

        code = run_cli(
            [
                "--db", str(self.db_path),
                "generate",
                "--repo", str(self.repo_path),
                "--base", "main",
                "--target", "main",
                "--non-interactive",
            ]
        )
        self.assertEqual(code, 2)

        code = run_cli(
            [
                "--db", str(self.db_path),
                "generate",
                "--repo", str(self.repo_path),
                "--base", "main",
                "--target", "feat/hello",
                "--output-dir", str(self.out_dir),
                "--non-interactive",
                "--no-ai",
            ]
        )
        self.assertEqual(code, 0)
        self.assertTrue((self.out_dir / "package.xml").is_file())
        self.assertTrue((self.out_dir / "DEPLOYMENT_CHECKLIST.md").is_file())
        self.assertFalse((self.out_dir / "destructiveChanges.xml").exists())

        code = run_cli(
            [
                "--db", str(self.db_path),
                "generate",
                "--repo", str(self.repo_path),
                "--base", "main",
                "--target", "feat/hello",
                "--output-dir", str(self.out_dir),
                "--non-interactive",
                "--no-ai",
            ]
        )
        self.assertEqual(code, 1)

        code = run_cli(
            [
                "--db", str(self.db_path),
                "generate",
                "--repo", str(self.repo_path),
                "--base", "main",
                "--target", "feat/hello",
                "--output-dir", str(self.out_dir),
                "--non-interactive",
                "--force",
                "--no-ai",
            ]
        )
        self.assertEqual(code, 0)

    def test_doctor_command(self) -> None:
        code = run_cli(["--db", str(self.db_path), "doctor"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
