from __future__ import annotations

from backend.constants import DEFAULT_OUTPUT_FILES
from backend.models import DeploymentManifest, TestSuggestion


class SfCommandBuilder:

    @staticmethod
    def build_deploy_command(
        manifest: DeploymentManifest,
        test_suggestion: TestSuggestion,
        *,
        package_file: str = DEFAULT_OUTPUT_FILES["package"],
        destructive_file: str = DEFAULT_OUTPUT_FILES["destructive"],
    ) -> str:
        parts = ["sf", "project", "deploy", "start"]

        if manifest.active_items:
            parts.extend(["-x", package_file])

        if manifest.destructive_items:
            parts.extend(["--post-destructive-changes", destructive_file])

        if test_suggestion.test_level == "RunSpecifiedTests" and test_suggestion.test_classes:
            parts.extend(["--test-level", "RunSpecifiedTests", "--tests"])
            parts.extend(test_suggestion.test_classes)
        elif test_suggestion.test_level == "RunLocalTests":
            parts.extend(["--test-level", "RunLocalTests"])

        return " ".join(parts)
