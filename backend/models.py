"""Domain dataclasses for sfpkg."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from backend.constants import (
    METADATA_UNSUPPORTED,
    RISK_LOW,
)


@dataclass(frozen=True)
class RepoConfig:
    """Saved or transient Salesforce repository configuration."""

    repo_id: int | None
    name: str
    local_path: Path
    default_base_branch: str
    default_api_version: str
    package_directories: tuple[str, ...] = ("force-app",)
    sfdx_api_version: str | None = None


@dataclass(frozen=True)
class CommitInfo:
    """Metadata for a single Git commit between base and target refs."""

    commit_hash: str
    short_hash: str
    author: str
    subject: str
    tickets: tuple[str, ...] = ()


@dataclass(frozen=True)
class GitChange:
    """Single file-level change parsed from `git diff --name-status`."""

    status: str  # 'A', 'M', 'D', 'R'
    path: str
    old_path: str | None = None


@dataclass(frozen=True)
class ResolvedMetadata:
    """Result returned by a MetadataResolver for a single SFDX path."""

    metadata_type: str
    member_name: str


@dataclass
class DeploymentItem:
    """Represents a resolved (or UNSUPPORTED) metadata item for a deployment."""

    metadata_type: str
    member_name: str
    change_type: str  # 'A', 'M', 'D', 'R'
    source_path: str
    is_destructive: bool = False
    is_included: bool = True

    @property
    def dedup_key(self) -> tuple[str, str, bool]:
        """Unique key matching SQLite UNIQUE(deployment_id, metadata_type, member_name, is_destructive)."""
        return (self.metadata_type, self.member_name, self.is_destructive)


@dataclass
class DeploymentManifest:
    """Encapsulates deduplication and Active vs. Destructive separation."""

    api_version: str
    _items: dict[tuple[str, str, bool], DeploymentItem] = field(default_factory=dict)

    def add_item(self, item: DeploymentItem) -> None:
        """Insert an item while deduplicating companion files and bundles."""
        key = item.dedup_key
        existing = self._items.get(key)
        if existing is None:
            self._items[key] = item
            return

        # Keep 'A' when merging companion files where one is Added and another Modified.
        if not item.is_destructive and existing.change_type != "A" and item.change_type == "A":
            existing.change_type = "A"
        # Preserve exclusion if previously excluded explicitly.
        if not item.is_included:
            existing.is_included = False

    def extend(self, items: Iterable[DeploymentItem]) -> None:
        """Add multiple items to the manifest."""
        for item in items:
            self.add_item(item)

    @property
    def all_items(self) -> list[DeploymentItem]:
        """All deduplicated items sorted deterministically."""
        return sorted(
            self._items.values(),
            key=lambda i: (i.is_destructive, i.metadata_type, i.member_name),
        )

    @property
    def active_items(self) -> list[DeploymentItem]:
        """Included non-destructive, supported items destined for package.xml."""
        return [
            item
            for item in self.all_items
            if item.is_included
            and not item.is_destructive
            and item.metadata_type != METADATA_UNSUPPORTED
        ]

    @property
    def destructive_items(self) -> list[DeploymentItem]:
        """Included destructive items destined for destructiveChanges.xml."""
        return [
            item
            for item in self.all_items
            if item.is_included
            and item.is_destructive
            and item.metadata_type != METADATA_UNSUPPORTED
        ]

    @property
    def unsupported_items(self) -> list[DeploymentItem]:
        """Unmatched files inside package directories requiring manual review."""
        return [
            item
            for item in self.all_items
            if item.metadata_type == METADATA_UNSUPPORTED
        ]

    @property
    def excluded_items(self) -> list[DeploymentItem]:
        """Supported items explicitly excluded by the developer."""
        return [
            item
            for item in self.all_items
            if not item.is_included and item.metadata_type != METADATA_UNSUPPORTED
        ]

    @property
    def is_deletion_only(self) -> bool:
        """True when there are destructive items to deploy but zero active items."""
        return not self.active_items and bool(self.destructive_items)

    def grouped_members(self, *, destructive: bool = False) -> dict[str, list[str]]:
        """Return `{metadata_type: [sorted unique member names]}` for XML export."""
        source = self.destructive_items if destructive else self.active_items
        grouped: dict[str, set[str]] = {}
        for item in source:
            grouped.setdefault(item.metadata_type, set()).add(item.member_name)
        return {
            md_type: sorted(members)
            for md_type, members in sorted(grouped.items())
        }

    def set_included(self, item_key: tuple[str, str, bool], included: bool) -> bool:
        """Toggle inclusion for a supported item; UNSUPPORTED items stay excluded."""
        item = self._items.get(item_key)
        if item is None or item.metadata_type == METADATA_UNSUPPORTED:
            return False
        item.is_included = included
        return True


@dataclass(frozen=True)
class IntegrityWarning:
    """Warning emitted by the companion-file / bundle descriptor checker."""

    code: str
    path: str
    message: str


@dataclass(frozen=True)
class TestSuggestion:
    """Result from the Apex test class suggester."""

    test_level: str | None  # 'RunSpecifiedTests', 'RunLocalTests', or None
    test_classes: tuple[str, ...] = ()
    apex_changed: bool = False
    warnings: tuple[str, ...] = ()
    untested_classes: tuple[str, ...] = ()


@dataclass(frozen=True)
class RiskAssessment:
    """Deterministic risk rating produced by RiskEngine."""

    level: str = RISK_LOW
    reasons: tuple[str, ...] = ()
    high_risk_items: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChecklistTaskInput:
    """Task seed item created during release generation."""

    phase: str  # 'PRE_DEPLOY' or 'POST_DEPLOY'
    description: str


@dataclass
class DeploymentBundle:
    """In-memory snapshot of a generated release ready for preview, export, and save."""

    repo: RepoConfig
    release_title: str
    base_ref: str
    target_ref: str
    base_commit: str
    target_commit: str
    api_version: str
    manifest: DeploymentManifest
    commits: list[CommitInfo]
    tickets: list[str]
    ignored_paths: list[str]
    general_warnings: list[str]
    integrity_warnings: list[IntegrityWarning]
    test_suggestion: TestSuggestion
    risk: RiskAssessment
    deploy_command: str
    ai_summary: str
    ai_source: str
    tasks: list[ChecklistTaskInput]
    artifacts: dict[str, str | None] = field(default_factory=dict)
    deployment_id: int | None = None


@dataclass(frozen=True)
class ReleaseComparison:
    """Structured diff between two saved deployments."""

    release_a: dict[str, object]
    release_b: dict[str, object]
    only_in_a: list[dict[str, object]]
    only_in_b: list[dict[str, object]]
    changed_in_both: list[dict[str, object]]
    unchanged_in_both: list[dict[str, object]]


@dataclass(frozen=True)
class DoctorCheck:
    """Single diagnostic check result for `sfpkg doctor`."""

    name: str
    status: str  # 'OK', 'WARN', 'FAIL'
    detail: str
