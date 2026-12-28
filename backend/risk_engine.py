from __future__ import annotations

from typing import Callable

from backend.constants import (
    BATCHABLE_PATTERN,
    HIGH_RISK_CHANGE_TYPES,
    HIGH_RISK_DELETE_TYPES,
    MEDIUM_RISK_TYPES,
    RISK_HIGH,
    RISK_LOW,
    RISK_MEDIUM,
)
from backend.models import DeploymentItem, DeploymentManifest, RiskAssessment, TestSuggestion


class RiskEngine:

    def __init__(self, read_file: Callable[[str], str | None] | None = None) -> None:
        self._read_file = read_file

    def assess(
        self,
        manifest: DeploymentManifest,
        test_suggestion: TestSuggestion,
    ) -> RiskAssessment:
        active = manifest.active_items
        destructive = manifest.destructive_items

        reasons: list[str] = []
        high_items: list[str] = []
        level = RISK_LOW

        def escalate(new_level: str, reason: str, item_label: str | None = None) -> None:
            nonlocal level
            if reason not in reasons:
                reasons.append(reason)
            if item_label and item_label not in high_items:
                high_items.append(item_label)
            if new_level == RISK_HIGH:
                level = RISK_HIGH
            elif new_level == RISK_MEDIUM and level == RISK_LOW:
                level = RISK_MEDIUM

        for item in destructive:
            label = f"[DELETE] {item.metadata_type}: {item.member_name}"
            if item.metadata_type in HIGH_RISK_DELETE_TYPES:
                escalate(
                    RISK_HIGH,
                    f"Destructive deletion of {item.metadata_type} ({item.member_name}) can cause data loss.",
                    label,
                )
            else:
                escalate(
                    RISK_MEDIUM,
                    f"Destructive deletion of {item.metadata_type} ({item.member_name}).",
                )

        for item in active:
            label = f"{item.metadata_type}: {item.member_name}"
            if item.metadata_type in HIGH_RISK_CHANGE_TYPES:
                escalate(
                    RISK_HIGH,
                    f"{item.metadata_type} change ({item.member_name}) affects security or trigger execution.",
                    label,
                )
            elif item.metadata_type == "ApexClass" and self._is_batch_apex(item):
                escalate(
                    RISK_HIGH,
                    f"Batch Apex class ({item.member_name}) modifies asynchronous bulk processing.",
                    f"{label} (Batch Apex)",
                )
            elif item.metadata_type in MEDIUM_RISK_TYPES:
                escalate(
                    RISK_MEDIUM,
                    f"{item.metadata_type} change ({item.member_name}) contains executable logic or automation.",
                )

        if test_suggestion.apex_changed and test_suggestion.untested_classes:
            untested_list = ", ".join(test_suggestion.untested_classes)
            escalate(
                RISK_HIGH,
                f"Changed Apex with no matching test class: {untested_list}.",
            )
            for class_name in test_suggestion.untested_classes:
                label = f"Apex (No matching test): {class_name}"
                if label not in high_items:
                    high_items.append(label)

        if not reasons:
            reasons.append("No high-risk security, destructive schema, trigger, or untested Apex changes detected.")

        return RiskAssessment(
            level=level,
            reasons=tuple(reasons),
            high_risk_items=tuple(high_items),
        )

    def _is_batch_apex(self, item: DeploymentItem) -> bool:
        if self._read_file:
            class_path: str | None = None
            if item.source_path.endswith(".cls"):
                class_path = item.source_path
            elif item.source_path.endswith(".cls-meta.xml"):
                class_path = item.source_path[: -len("-meta.xml")]
            if class_path is not None:
                content = self._read_file(class_path)
                if content is not None:
                    return bool(BATCHABLE_PATTERN.search(content))
        return "batch" in item.member_name.lower()
