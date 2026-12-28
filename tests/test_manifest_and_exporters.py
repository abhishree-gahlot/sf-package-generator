from __future__ import annotations

import unittest
from pathlib import Path

from backend.command_builder import SfCommandBuilder
from backend.exporters import (
    ChecklistMarkdownExporter,
    DestructiveXmlExporter,
    PackageXmlExporter,
    escape_xml,
)
from backend.models import (
    ChecklistTaskInput,
    CommitInfo,
    DeploymentBundle,
    DeploymentItem,
    DeploymentManifest,
    IntegrityWarning,
    RepoConfig,
    RiskAssessment,
    TestSuggestion,
)


def _sample_bundle(manifest: DeploymentManifest, test_suggestion: TestSuggestion | None = None) -> DeploymentBundle:
    repo = RepoConfig(
        repo_id=1,
        name="acme-sf",
        local_path=Path("/tmp/acme-sf"),
        default_base_branch="main",
        default_api_version="61.0",
    )
    ts = test_suggestion or TestSuggestion(test_level=None, apex_changed=False)
    return DeploymentBundle(
        repo=repo,
        release_title="Sprint 14 Release",
        base_ref="main",
        target_ref="feature/sprint-14",
        base_commit="1111111122222222",
        target_commit="aaaaaaaabbbbbbbb",
        api_version=manifest.api_version,
        manifest=manifest,
        commits=[CommitInfo("aaaaaaaabbbbbbbb", "aaaaaaaa", "Dev", "PROJ-42 add billing", ("PROJ-42",))],
        tickets=["PROJ-42"],
        ignored_paths=["README.md"],
        general_warnings=[],
        integrity_warnings=[IntegrityWarning("MISSING_META", "classes/Foo.cls", "[WARN: Missing companion meta file 'classes/Foo.cls-meta.xml']")],
        test_suggestion=ts,
        risk=RiskAssessment(level="MEDIUM", reasons=("ApexClass change",)),
        deploy_command=SfCommandBuilder.build_deploy_command(manifest, ts),
        ai_summary="Offline summary text.",
        ai_source="LocalFallbackAdapter (offline)",
        tasks=[ChecklistTaskInput("PRE_DEPLOY", "Verify auth")],
    )


class TestManifestAndExporters(unittest.TestCase):
    def test_dedup_sorting_and_xml_escaping(self) -> None:
        manifest = DeploymentManifest(api_version="61.0")
        manifest.extend(
            [
                DeploymentItem("ApexClass", "ZetaService", "M", "classes/ZetaService.cls"),
                DeploymentItem("ApexClass", "ZetaService", "A", "classes/ZetaService.cls-meta.xml"),
                DeploymentItem("ApexClass", "Alpha&Beta<1>", "A", "classes/Alpha.cls"),
                DeploymentItem("Report", "Sales/Q1", "M", "reports/Sales/Q1.report-meta.xml"),
                DeploymentItem("UNSUPPORTED", "force-app/wave/x.wdash", "A", "force-app/wave/x.wdash", is_included=False),
            ]
        )
        zeta = [i for i in manifest.active_items if i.member_name == "ZetaService"]
        self.assertEqual(len(zeta), 1)
        self.assertEqual(zeta[0].change_type, "A")

        bundle = _sample_bundle(manifest, TestSuggestion("RunSpecifiedTests", ("ZetaServiceTest",), True))
        pkg_xml = PackageXmlExporter().export(bundle)
        assert pkg_xml is not None
        self.assertIn('<?xml version="1.0" encoding="UTF-8"?>', pkg_xml)
        self.assertIn('<Package xmlns="http://soap.sforce.com/2006/04/metadata">', pkg_xml)
        self.assertIn("<members>Alpha&amp;Beta&lt;1&gt;</members>", pkg_xml)
        self.assertIn("<version>61.0</version>", pkg_xml)
        self.assertLess(pkg_xml.index("Alpha&amp;Beta"), pkg_xml.index("ZetaService"))
        self.assertLess(pkg_xml.index("<name>ApexClass</name>"), pkg_xml.index("<name>Report</name>"))
        self.assertNotIn("wave/x.wdash", pkg_xml)
        self.assertIsNone(DestructiveXmlExporter().export(bundle))

    def test_deletion_only_skips_package_xml(self) -> None:
        manifest = DeploymentManifest(api_version="61.0")
        manifest.add_item(
            DeploymentItem("CustomField", "Account.Old__c", "D", "objects/Account/fields/Old__c.field-meta.xml", is_destructive=True)
        )
        self.assertTrue(manifest.is_deletion_only)
        bundle = _sample_bundle(manifest)
        self.assertIsNone(PackageXmlExporter().export(bundle))
        dest_xml = DestructiveXmlExporter().export(bundle)
        assert dest_xml is not None
        self.assertIn("<members>Account.Old__c</members>", dest_xml)
        self.assertIn("--post-destructive-changes destructiveChanges.xml", bundle.deploy_command)
        self.assertNotIn("-x package.xml", bundle.deploy_command)

    def test_checklist_markdown_contains_manual_review_and_command(self) -> None:
        manifest = DeploymentManifest(api_version="61.0")
        manifest.add_item(DeploymentItem("ApexClass", "Foo", "A", "classes/Foo.cls"))
        manifest.add_item(
            DeploymentItem("UNSUPPORTED", "force-app/main/default/wave/MyDash.wdash", "A", "force-app/main/default/wave/MyDash.wdash", is_included=False)
        )
        bundle = _sample_bundle(manifest, TestSuggestion("RunLocalTests", (), True, ("No tests found",), ("Foo",)))
        md = ChecklistMarkdownExporter().export(bundle)
        assert md is not None
        self.assertIn("# Deployment Checklist: Sprint 14 Release", md)
        self.assertIn("Manual Review Needed", md)
        self.assertIn("force-app/main/default/wave/MyDash.wdash", md)
        self.assertIn("sf project deploy start -x package.xml --test-level RunLocalTests", md)
        self.assertIn("PROJ-42", md)

    def test_escape_xml_all_entities(self) -> None:
        self.assertEqual(escape_xml("""a&b<c>d"e'f"""), "a&amp;b&lt;c&gt;d&quot;e&apos;f")


if __name__ == "__main__":
    unittest.main()
