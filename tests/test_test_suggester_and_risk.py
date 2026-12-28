from __future__ import annotations

import unittest

from backend.models import DeploymentItem, DeploymentManifest, TestSuggestion
from backend.risk_engine import RiskEngine
from backend.test_suggester import ApexTestSuggester


class TestSuggesterAndRisk(unittest.TestCase):
    def test_no_apex_omits_test_level(self) -> None:
        suggester = ApexTestSuggester(list_files=lambda _: [], read_file=lambda _: None)
        result = suggester.suggest(
            [DeploymentItem("Report", "Sales/Rep1", "A", "reports/Sales/Rep1.report-meta.xml")],
            ("force-app",),
        )
        self.assertIsNone(result.test_level)
        self.assertFalse(result.apex_changed)

    def test_name_match_and_istest_reference_fallback(self) -> None:
        files = {
            "force-app/main/default/classes/AccountService.cls": "public class AccountService {}",
            "force-app/main/default/classes/AccountServiceTest.cls": "@isTest private class AccountServiceTest {}",
            "force-app/main/default/classes/BillingCalc.cls": "public class BillingCalc {}",
            "force-app/main/default/classes/FinanceIntegrationTest.cls": "@isTest class FinanceIntegrationTest { void t() { BillingCalc.run(); } }",
            "force-app/main/default/classes/UnrelatedClass.cls": "public class UnrelatedClass {}",
        }
        suggester = ApexTestSuggester(
            list_files=lambda _pkg: list(files.keys()),
            read_file=lambda p: files.get(p),
        )
        result = suggester.suggest(
            [
                DeploymentItem("ApexClass", "AccountService", "M", "force-app/main/default/classes/AccountService.cls"),
                DeploymentItem("ApexClass", "BillingCalc", "M", "force-app/main/default/classes/BillingCalc.cls"),
            ],
            ("force-app",),
        )
        self.assertEqual(result.test_level, "RunSpecifiedTests")
        self.assertEqual(result.test_classes, ("AccountServiceTest", "FinanceIntegrationTest"))

    def test_untested_apex_falls_back_to_run_local_tests_and_high_risk(self) -> None:
        files = {"force-app/main/default/classes/OrphanService.cls": "public class OrphanService {}"}
        suggester = ApexTestSuggester(
            list_files=lambda _pkg: list(files.keys()),
            read_file=lambda p: files.get(p),
        )
        items = [DeploymentItem("ApexClass", "OrphanService", "M", "force-app/main/default/classes/OrphanService.cls")]
        test_res = suggester.suggest(items, ("force-app",))
        self.assertEqual(test_res.test_level, "RunLocalTests")
        self.assertEqual(test_res.untested_classes, ("OrphanService",))

        manifest = DeploymentManifest("61.0")
        manifest.extend(items)
        risk = RiskEngine(read_file=lambda p: files.get(p)).assess(manifest, test_res)
        self.assertEqual(risk.level, "HIGH")
        self.assertTrue(any("OrphanService" in h for h in risk.high_risk_items))

    def test_risk_levels_low_medium_high(self) -> None:
        low_manifest = DeploymentManifest("61.0")
        low_manifest.add_item(DeploymentItem("Report", "Ops/Daily", "A", "reports/Ops/Daily.report-meta.xml"))
        self.assertEqual(
            RiskEngine().assess(low_manifest, TestSuggestion(None)).level,
            "LOW",
        )

        med_manifest = DeploymentManifest("61.0")
        med_manifest.add_item(DeploymentItem("Flow", "Lead_Route", "M", "flows/Lead_Route.flow-meta.xml"))
        self.assertEqual(
            RiskEngine().assess(med_manifest, TestSuggestion(None)).level,
            "MEDIUM",
        )

        del_manifest = DeploymentManifest("61.0")
        del_manifest.add_item(
            DeploymentItem("CustomField", "Account.Secret__c", "D", "objects/Account/fields/Secret__c.field-meta.xml", is_destructive=True)
        )
        self.assertEqual(
            RiskEngine().assess(del_manifest, TestSuggestion(None)).level,
            "HIGH",
        )

        batch_src = "global class SyncJob implements Database.Batchable<SObject> {}"
        batch_manifest = DeploymentManifest("61.0")
        batch_manifest.add_item(DeploymentItem("ApexClass", "SyncJob", "M", "classes/SyncJob.cls"))
        batch_risk = RiskEngine(read_file=lambda _: batch_src).assess(
            batch_manifest, TestSuggestion("RunSpecifiedTests", ("SyncJobTest",), True)
        )
        self.assertEqual(batch_risk.level, "HIGH")
        self.assertTrue(any("Batch Apex" in h for h in batch_risk.high_risk_items))


if __name__ == "__main__":
    unittest.main()
