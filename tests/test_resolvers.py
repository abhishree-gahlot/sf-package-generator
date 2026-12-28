from __future__ import annotations

import unittest

from backend.constants import METADATA_IGNORED, METADATA_UNSUPPORTED
from backend.metadata_resolvers import (
    BundleResolver,
    FolderItemResolver,
    ObjectChildResolver,
    ResolverChain,
    SimpleFileResolver,
)
from backend.models import ResolvedMetadata


class TestMetadataResolvers(unittest.TestCase):
    def setUp(self) -> None:
        self.chain = ResolverChain()
        self.pkg_dirs = ("force-app", "unpackaged/extra")

    def test_simple_file_resolver_all_ten_types(self) -> None:
        resolver = SimpleFileResolver()
        cases = [
            ("classes/AccountService.cls", "ApexClass", "AccountService"),
            ("classes/AccountService.cls-meta.xml", "ApexClass", "AccountService"),
            ("triggers/AccountTrigger.trigger", "ApexTrigger", "AccountTrigger"),
            ("triggers/AccountTrigger.trigger-meta.xml", "ApexTrigger", "AccountTrigger"),
            ("pages/OrderSummary.page", "ApexPage", "OrderSummary"),
            ("pages/OrderSummary.page-meta.xml", "ApexPage", "OrderSummary"),
            ("flows/Invoice_Approval.flow-meta.xml", "Flow", "Invoice_Approval"),
            ("permissionsets/Finance_User.permissionset-meta.xml", "PermissionSet", "Finance_User"),
            ("profiles/Admin.profile-meta.xml", "Profile", "Admin"),
            ("labels/CustomLabels.labels-meta.xml", "CustomLabels", "CustomLabels"),
            ("layouts/Account-Account Layout.layout-meta.xml", "Layout", "Account-Account Layout"),
            ("flexipages/Home_Page_Default.flexipage-meta.xml", "FlexiPage", "Home_Page_Default"),
            ("objects/Invoice__c/Invoice__c.object-meta.xml", "CustomObject", "Invoice__c"),
        ]
        for sfdx_path, expected_type, expected_member in cases:
            with self.subTest(path=sfdx_path):
                result = resolver.resolve(sfdx_path)
                self.assertEqual(result, ResolvedMetadata(expected_type, expected_member))

    def test_bundle_resolver_three_types(self) -> None:
        resolver = BundleResolver()
        cases = [
            ("lwc/invoiceTable/invoiceTable.js", "LightningComponentBundle", "invoiceTable"),
            ("lwc/invoiceTable/invoiceTable.html", "LightningComponentBundle", "invoiceTable"),
            ("lwc/invoiceTable/invoiceTable.js-meta.xml", "LightningComponentBundle", "invoiceTable"),
            ("aura/caseBanner/caseBanner.cmp", "AuraDefinitionBundle", "caseBanner"),
            ("aura/caseBanner/caseBannerController.js", "AuraDefinitionBundle", "caseBanner"),
            ("staticresources/brandAssets/logo.png", "StaticResource", "brandAssets"),
            ("staticresources/appStyles.resource", "StaticResource", "appStyles"),
            ("staticresources/appStyles.resource-meta.xml", "StaticResource", "appStyles"),
        ]
        for sfdx_path, expected_type, expected_member in cases:
            with self.subTest(path=sfdx_path):
                result = resolver.resolve(sfdx_path)
                self.assertEqual(result, ResolvedMetadata(expected_type, expected_member))

    def test_folder_item_resolver_including_nested_folders(self) -> None:
        resolver = FolderItemResolver()
        cases = [
            (
                "reports/SOVOS_Monitoring/Romania_Invoices.report-meta.xml",
                "Report",
                "SOVOS_Monitoring/Romania_Invoices",
            ),
            (
                "reports/Finance/EMEA/Monthly_AR.report-meta.xml",
                "Report",
                "Finance/EMEA/Monthly_AR",
            ),
            (
                "dashboards/Exec_Dashboards/Q4_Pipeline.dashboard-meta.xml",
                "Dashboard",
                "Exec_Dashboards/Q4_Pipeline",
            ),
        ]
        for sfdx_path, expected_type, expected_member in cases:
            with self.subTest(path=sfdx_path):
                result = resolver.resolve(sfdx_path)
                self.assertEqual(result, ResolvedMetadata(expected_type, expected_member))

    def test_object_child_resolver_four_types(self) -> None:
        resolver = ObjectChildResolver()
        cases = [
            (
                "objects/Account/fields/Billing_Region__c.field-meta.xml",
                "CustomField",
                "Account.Billing_Region__c",
            ),
            (
                "objects/Opportunity/validationRules/Require_Close_Date.validationRule-meta.xml",
                "ValidationRule",
                "Opportunity.Require_Close_Date",
            ),
            (
                "objects/Case/listViews/Open_Cases.listView-meta.xml",
                "ListView",
                "Case.Open_Cases",
            ),
            (
                "objects/Account/recordTypes/Enterprise.recordType-meta.xml",
                "RecordType",
                "Account.Enterprise",
            ),
        ]
        for sfdx_path, expected_type, expected_member in cases:
            with self.subTest(path=sfdx_path):
                result = resolver.resolve(sfdx_path)
                self.assertEqual(result, ResolvedMetadata(expected_type, expected_member))

    def test_ignored_non_metadata_and_legacy_src(self) -> None:
        ignored_paths = [
            "README.md",
            ".gitignore",
            "sfdx-project.json",
            "package.json",
            "docs/release_notes.md",
            "src/classes/LegacyClass.cls",
            "force-app/.eslintrc.json",
            "force-app/main/default/lwc/.eslintrc.json",
        ]
        for path in ignored_paths:
            with self.subTest(path=path):
                cls, resolved, _, _ = self.chain.classify_repo_path(path, self.pkg_dirs)
                self.assertEqual(cls, METADATA_IGNORED)
                self.assertIsNone(resolved)

    def test_unsupported_files_inside_package_directories(self) -> None:
        unsupported_paths = [
            "force-app/main/default/experiences/PartnerSite/routes/home.json",
            "force-app/main/default/wave/SalesDashboard.wdash",
            "force-app/main/default/contentassets/Logo.asset-meta.xml",
            "unpackaged/extra/main/default/unknownFolder/Foo.xml",
        ]
        for path in unsupported_paths:
            with self.subTest(path=path):
                cls, resolved, _, _ = self.chain.classify_repo_path(path, self.pkg_dirs)
                self.assertEqual(cls, METADATA_UNSUPPORTED)
                self.assertIsNone(resolved)

    def test_multi_package_directory_support(self) -> None:
        cls, resolved, pkg_prefix, sfdx_rel = self.chain.classify_repo_path(
            "unpackaged/extra/main/default/classes/ExtraHelper.cls",
            self.pkg_dirs,
        )
        self.assertEqual(cls, "RESOLVED")
        self.assertEqual(resolved, ResolvedMetadata("ApexClass", "ExtraHelper"))
        self.assertEqual(pkg_prefix, "unpackaged/extra/main/default")
        self.assertEqual(sfdx_rel, "classes/ExtraHelper.cls")


if __name__ == "__main__":
    unittest.main()
