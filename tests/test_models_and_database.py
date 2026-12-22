"""Unit tests for domain models and the SQLite persistence layer."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.models import DeploymentItem, DeploymentManifest
from database import DatabaseManager


def make_item(change_type: str, *, destructive: bool = False) -> DeploymentItem:
    return DeploymentItem(
        metadata_type="ApexClass",
        member_name="Hello",
        change_type=change_type,
        source_path="force-app/main/default/classes/Hello.cls",
        is_destructive=destructive,
    )


class DeploymentManifestTest(unittest.TestCase):
    def test_companion_files_are_merged_and_added_wins(self) -> None:
        manifest = DeploymentManifest(api_version="61.0")
        manifest.extend([make_item("M"), make_item("A")])
        self.assertEqual(["A"], [item.change_type for item in manifest.all_items])

    def test_destructive_only_manifest_is_deletion_only(self) -> None:
        manifest = DeploymentManifest(api_version="61.0")
        manifest.add_item(make_item("D", destructive=True))
        self.assertTrue(manifest.is_deletion_only)

    def test_excluded_item_is_not_active(self) -> None:
        manifest = DeploymentManifest(api_version="61.0")
        item = make_item("M")
        manifest.add_item(item)
        self.assertTrue(manifest.set_included(item.dedup_key, False))
        self.assertEqual([], manifest.active_items)


class DatabaseManagerTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.manager = DatabaseManager(Path(directory.name) / "test.db")
        self.manager.ensure_initialized()

    def test_failed_transaction_is_rolled_back(self) -> None:
        with self.assertRaises(RuntimeError):
            with self.manager.transaction() as conn:
                conn.execute("CREATE TABLE scratch (id INTEGER)")
                raise RuntimeError("abort")
        with self.manager.connect() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE name = 'scratch'"
            ).fetchone()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
