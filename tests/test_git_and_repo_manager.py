from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend.deployment_service import DeploymentService
from backend.exceptions import InvalidRefError
from backend.git_client import GitClient, parse_name_status_z
from database.connection import DatabaseManager
from database.repository import DeploymentRepository


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


class TestGitAndRepoManager(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo_path = Path(self._tmp.name) / "sample_sf_repo"
        self.repo_path.mkdir()
        self.db_path = Path(self._tmp.name) / "sfpkg.db"
        self.db = DatabaseManager(self.db_path)
        self.repository = DeploymentRepository(self.db)
        self.service = DeploymentService(self.repository)

        _git(self.repo_path, "init", "-b", "main")
        _git(self.repo_path, "config", "user.email", "dev@example.com")
        _git(self.repo_path, "config", "user.name", "Test Dev")

        (self.repo_path / "sfdx-project.json").write_text(
            json.dumps(
                {
                    "packageDirectories": [
                        {"path": "force-app", "default": True},
                        {"path": "extra-pkg", "default": False},
                    ],
                    "sourceApiVersion": "61.0",
                }
            ),
            encoding="utf-8",
        )
        cls_dir = self.repo_path / "force-app/main/default/classes"
        cls_dir.mkdir(parents=True)
        (cls_dir / "AccountService.cls").write_text("public class AccountService {}", encoding="utf-8")
        (cls_dir / "AccountService.cls-meta.xml").write_text("<ApexClass/>", encoding="utf-8")
        (cls_dir / "AccountServiceTest.cls").write_text("@isTest class AccountServiceTest {}", encoding="utf-8")
        (cls_dir / "AccountServiceTest.cls-meta.xml").write_text("<ApexClass/>", encoding="utf-8")
        (cls_dir / "OldClass.cls").write_text("public class OldClass {}", encoding="utf-8")
        (cls_dir / "OldClass.cls-meta.xml").write_text("<ApexClass/>", encoding="utf-8")
        (self.repo_path / "README.md").write_text("# Demo", encoding="utf-8")

        _git(self.repo_path, "add", ".")
        _git(self.repo_path, "commit", "-m", "Initial commit")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parse_name_status_z_with_rename_and_spaces(self) -> None:
        raw = b"R100\0force-app/main/default/classes/Old.cls\0force-app/main/default/classes/New.cls\0A\0force-app/main/default/layouts/Account-My Layout.layout-meta.xml\0"
        changes = parse_name_status_z(raw)
        self.assertEqual(len(changes), 2)
        self.assertEqual(changes[0].status, "R")
        self.assertEqual(changes[0].old_path, "force-app/main/default/classes/Old.cls")
        self.assertEqual(changes[0].path, "force-app/main/default/classes/New.cls")
        self.assertEqual(changes[1].path, "force-app/main/default/layouts/Account-My Layout.layout-meta.xml")

    def test_branch_diff_rename_split_multi_pkg_and_dirty_warning(self) -> None:
        _git(self.repo_path, "checkout", "-b", "feature/proj-77")

        cls_dir = self.repo_path / "force-app/main/default/classes"
        (cls_dir / "AccountService.cls").write_text("public class AccountService { void m(){} }", encoding="utf-8")

        _git(self.repo_path, "mv", "force-app/main/default/classes/OldClass.cls", "force-app/main/default/classes/RenamedClass.cls")
        _git(self.repo_path, "mv", "force-app/main/default/classes/OldClass.cls-meta.xml", "force-app/main/default/classes/RenamedClass.cls-meta.xml")

        extra_lwc = self.repo_path / "extra-pkg/main/default/lwc/banner"
        extra_lwc.mkdir(parents=True)
        (extra_lwc / "banner.js").write_text("export default class Banner {}", encoding="utf-8")

        wave_dir = self.repo_path / "force-app/main/default/wave"
        wave_dir.mkdir(parents=True)
        (wave_dir / "MyDash.wdash").write_text("{}", encoding="utf-8")

        (self.repo_path / "README.md").write_text("# Updated", encoding="utf-8")

        _git(self.repo_path, "add", ".")
        _git(self.repo_path, "commit", "-m", "PROJ-77 update service and rename class")

        (self.repo_path / "README.md").write_text("# Dirty", encoding="utf-8")

        repo_config, sfdx_warnings = self.service.repo_manager.resolve_repo_config(str(self.repo_path))
        self.assertEqual(repo_config.package_directories, ("force-app", "extra-pkg"))

        bundle = self.service.scan_and_build(
            repo_config,
            base_ref="main",
            target_ref="feature/proj-77",
            disable_ai=True,
            sfdx_warnings=sfdx_warnings,
        )

        self.assertEqual(bundle.tickets, ["PROJ-77"])
        self.assertTrue(any("uncommitted" in w.lower() for w in bundle.general_warnings))
        self.assertTrue(any(w.code == "MISSING_LWC_META" for w in bundle.integrity_warnings))
        self.assertEqual(len(bundle.manifest.unsupported_items), 1)
        self.assertFalse(bundle.manifest.unsupported_items[0].is_included)
        active_names = {(i.metadata_type, i.member_name) for i in bundle.manifest.active_items}
        del_names = {(i.metadata_type, i.member_name) for i in bundle.manifest.destructive_items}
        self.assertIn(("ApexClass", "AccountService"), active_names)
        self.assertIn(("ApexClass", "RenamedClass"), active_names)
        self.assertIn(("LightningComponentBundle", "banner"), active_names)
        self.assertIn(("ApexClass", "OldClass"), del_names)

        with self.assertRaises(InvalidRefError):
            GitClient(self.repo_path).validate_ref_pair("main", "main")


if __name__ == "__main__":
    unittest.main()
