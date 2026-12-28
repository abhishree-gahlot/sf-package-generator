from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.history_exporter import HistoryService
from database.connection import DatabaseManager
from database.repository import DeploymentRepository


class TestRepositoryAndHistory(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_sfpkg.db"
        self.db = DatabaseManager(self.db_path)
        self.repo = DeploymentRepository(self.db)
        self.history = HistoryService(self.repo)
        self.saved_repo = self.repo.add_repository(
            name="demo-org",
            local_path=str(Path(self._tmp.name) / "demo"),
            default_base_branch="main",
            default_api_version="61.0",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_atomic_rollback_on_constraint_failure(self) -> None:
        bad_items = [
            {
                "metadata_type": "ApexClass",
                "member_name": "GoodClass",
                "change_type": "A",
                "source_path": "classes/GoodClass.cls",
                "is_destructive": False,
                "is_included": True,
            },
            {
                "metadata_type": "ApexClass",
                "member_name": "BadClass",
                "change_type": "X",
                "source_path": "classes/BadClass.cls",
                "is_destructive": False,
                "is_included": True,
            },
        ]
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.save_deployment_atomic(
                {
                    "repo_id": self.saved_repo["repo_id"],
                    "release_title": "Should Rollback",
                    "base_ref": "main",
                    "target_ref": "feat/bad",
                    "base_commit": "aaa",
                    "target_commit": "bbb",
                    "api_version": "61.0",
                },
                bad_items,
                [{"phase": "PRE_DEPLOY", "description": "Task"}],
            )

        self.assertEqual(self.repo.search_deployments(), [])

    def test_full_crud_search_checklist_mark_deployed_compare_and_export(self) -> None:
        dep_a = self.repo.save_deployment_atomic(
            {
                "repo_id": self.saved_repo["repo_id"],
                "release_title": "PROJ-101 Billing Fix",
                "base_ref": "main",
                "target_ref": "feat/billing",
                "base_commit": "111",
                "target_commit": "222",
                "api_version": "61.0",
                "risk_level": "MEDIUM",
                "package_xml": "<Package/>",
            },
            [
                {
                    "metadata_type": "ApexClass",
                    "member_name": "BillingService",
                    "change_type": "M",
                    "source_path": "classes/BillingService.cls",
                    "is_destructive": False,
                    "is_included": True,
                },
                {
                    "metadata_type": "Report",
                    "member_name": "Finance/Old",
                    "change_type": "A",
                    "source_path": "reports/Finance/Old.report-meta.xml",
                    "is_destructive": False,
                    "is_included": True,
                },
            ],
            [{"phase": "PRE_DEPLOY", "description": "Run backup"}],
        )
        dep_b = self.repo.save_deployment_atomic(
            {
                "repo_id": self.saved_repo["repo_id"],
                "release_title": "PROJ-102 Billing v2",
                "base_ref": "main",
                "target_ref": "feat/billing-v2",
                "base_commit": "222",
                "target_commit": "333",
                "api_version": "61.0",
                "risk_level": "HIGH",
            },
            [
                {
                    "metadata_type": "ApexClass",
                    "member_name": "BillingService",
                    "change_type": "D",
                    "source_path": "classes/BillingService.cls",
                    "is_destructive": True,
                    "is_included": True,
                },
                {
                    "metadata_type": "Flow",
                    "member_name": "Invoice_Notify",
                    "change_type": "A",
                    "source_path": "flows/Invoice_Notify.flow-meta.xml",
                    "is_destructive": False,
                    "is_included": True,
                },
            ],
            [],
        )

        hits = self.repo.search_deployments(title_or_ticket="PROJ-101", component="BillingService")
        self.assertEqual([h["deployment_id"] for h in hits], [dep_a])

        open_tasks = self.repo.get_open_pre_deploy_tasks(dep_a)
        self.assertEqual(len(open_tasks), 1)
        toggled = self.repo.set_task_completed(open_tasks[0]["task_id"], True)
        self.assertEqual(toggled["is_completed"], 1)
        self.assertIsNotNone(toggled["completed_at"])
        self.assertEqual(self.repo.get_open_pre_deploy_tasks(dep_a), [])

        deployed = self.repo.mark_deployed(dep_a, "UAT")
        self.assertEqual(deployed["status"], "DEPLOYED")
        self.assertEqual(deployed["target_env"], "UAT")

        comparison = self.history.compare_releases(dep_a, dep_b)
        self.assertEqual(len(comparison.only_in_a), 1)
        self.assertEqual(comparison.only_in_a[0]["member_name"], "Finance/Old")
        self.assertEqual(len(comparison.only_in_b), 1)
        self.assertEqual(comparison.only_in_b[0]["member_name"], "Invoice_Notify")
        self.assertEqual(len(comparison.changed_in_both), 1)
        self.assertEqual(comparison.changed_in_both[0]["member_name"], "BillingService")

        csv_path = Path(self._tmp.name) / "report.csv"
        json_path = Path(self._tmp.name) / "report.json"
        _, csv_count = self.history.export_history(csv_path, "csv")
        _, json_count = self.history.export_history(json_path, "json")
        self.assertEqual(csv_count, 2)
        self.assertEqual(json_count, 2)

        parsed_csv = list(csv.DictReader(io.StringIO(csv_path.read_text(encoding="utf-8"))))
        self.assertEqual(len(parsed_csv), 2)
        parsed_json = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(len(parsed_json), 2)

        self.assertTrue(self.repo.delete_repository(self.saved_repo["repo_id"]))
        self.assertEqual(self.repo.search_deployments(), [])


if __name__ == "__main__":
    unittest.main()
