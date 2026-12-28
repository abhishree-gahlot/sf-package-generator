from __future__ import annotations

import unittest

from backend.integrity_checker import IntegrityChecker
from backend.models import GitChange


class TestIntegrityChecker(unittest.TestCase):
    def test_missing_companion_meta_files_warned(self) -> None:
        existing = {
            "force-app/main/default/classes/GoodClass.cls",
            "force-app/main/default/classes/GoodClass.cls-meta.xml",
            "force-app/main/default/classes/BadClass.cls",
            "force-app/main/default/triggers/BadTrigger.trigger",
            "force-app/main/default/pages/BadPage.page",
        }
        checker = IntegrityChecker(file_exists=lambda p: p in existing)
        changes = [
            GitChange(status="A", path="force-app/main/default/classes/GoodClass.cls"),
            GitChange(status="M", path="force-app/main/default/classes/BadClass.cls"),
            GitChange(status="A", path="force-app/main/default/triggers/BadTrigger.trigger"),
            GitChange(status="A", path="force-app/main/default/pages/BadPage.page"),
            GitChange(status="D", path="force-app/main/default/classes/DeletedClass.cls"),
        ]
        warnings = checker.check_changes(changes, ("force-app",))
        self.assertEqual(len(warnings), 3)
        messages = [w.message for w in warnings]
        self.assertTrue(any("BadClass.cls-meta.xml" in m for m in messages))
        self.assertTrue(any("BadTrigger.trigger-meta.xml" in m for m in messages))
        self.assertTrue(any("BadPage.page-meta.xml" in m for m in messages))
        self.assertTrue(all("[WARN: Missing companion meta file" in m for m in messages))

    def test_missing_lwc_and_aura_descriptors(self) -> None:
        existing = {
            "force-app/main/default/lwc/goodCmp/goodCmp.js",
            "force-app/main/default/lwc/goodCmp/goodCmp.js-meta.xml",
            "force-app/main/default/lwc/badCmp/badCmp.js",
            "force-app/main/default/aura/badAura/badAuraController.js",
        }
        checker = IntegrityChecker(file_exists=lambda p: p in existing)
        changes = [
            GitChange(status="M", path="force-app/main/default/lwc/goodCmp/goodCmp.js"),
            GitChange(status="A", path="force-app/main/default/lwc/badCmp/badCmp.js"),
            GitChange(status="A", path="force-app/main/default/aura/badAura/badAuraController.js"),
        ]
        warnings = checker.check_changes(changes, ("force-app",))
        codes = {w.code for w in warnings}
        self.assertEqual(codes, {"MISSING_LWC_META", "MISSING_AURA_CMP"})


if __name__ == "__main__":
    unittest.main()
