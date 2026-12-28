from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

from backend.ai_service import create_ai_service
from backend.command_builder import SfCommandBuilder
from backend.constants import (
    DEFAULT_OUTPUT_FILES,
    METADATA_IGNORED,
    METADATA_RESOLVED,
    METADATA_UNSUPPORTED,
    VALID_TARGET_ENVS,
    VALID_TASK_PHASES,
)
from backend.exceptions import (
    NoChangesError,
    NotFoundError,
    OverwriteAbortedError,
    ValidationError,
)
from backend.exporters import build_default_exporters
from backend.git_client import GitClient
from backend.integrity_checker import IntegrityChecker
from backend.interfaces import ArtifactExporter, IAIService, MetadataResolver
from backend.metadata_resolvers import ResolverChain, build_default_resolvers
from backend.models import (
    ChecklistTaskInput,
    CommitInfo,
    DeploymentBundle,
    DeploymentItem,
    DeploymentManifest,
    GitChange,
    RepoConfig,
    ResolvedMetadata,
    RiskAssessment,
    TestSuggestion,
)
from backend.repo_manager import RepoManager
from backend.risk_engine import RiskEngine
from backend.test_suggester import ApexTestSuggester
from database.repository import DeploymentRepository

_EMPTY_TEST_PLACEHOLDER = TestSuggestion(test_level=None, apex_changed=False)
_EMPTY_RISK_PLACEHOLDER = RiskAssessment()


class DeploymentService:

    def __init__(
        self,
        repository: DeploymentRepository,
        *,
        resolvers: Sequence[MetadataResolver] | None = None,
        exporters: Sequence[ArtifactExporter] | None = None,
        ai_service: IAIService | None = None,
    ) -> None:
        self._repo = repository
        self.repo_manager = RepoManager(repository)
        self._resolver_chain = ResolverChain(resolvers or build_default_resolvers())
        self._exporters: tuple[ArtifactExporter, ...] = tuple(
            exporters or build_default_exporters()
        )
        self._ai_service: IAIService | None = ai_service

    def scan_and_build(
        self,
        repo_config: RepoConfig,
        *,
        base_ref: str | None = None,
        target_ref: str = "HEAD",
        release_title: str | None = None,
        api_version_override: str | None = None,
        use_merge_base: bool = True,
        disable_ai: bool = False,
        extra_tasks: Sequence[ChecklistTaskInput] | None = None,
        sfdx_warnings: Sequence[str] | None = None,
    ) -> DeploymentBundle:
        effective_base = (base_ref or repo_config.default_base_branch).strip()
        effective_target = target_ref.strip() or "HEAD"

        git_client = GitClient(repo_config.local_path)
        base_commit, target_commit = git_client.validate_ref_pair(
            effective_base, effective_target
        )

        general_warnings: list[str] = list(sfdx_warnings or [])

        api_version, api_warnings = self.repo_manager.resolve_effective_api_version(
            repo_config, api_version_override
        )
        general_warnings.extend(api_warnings)

        uncommitted = git_client.get_uncommitted_changes()
        if uncommitted:
            general_warnings.append(
                f"Working tree has {len(uncommitted)} uncommitted file(s); "
                "uncommitted edits are not included in the Git ref diff."
            )

        raw_changes = git_client.diff_name_status(
            effective_base,
            effective_target,
            use_merge_base=use_merge_base,
        )
        if not raw_changes:
            raise NoChangesError(
                f"No file changes found between '{effective_base}' and '{effective_target}'."
            )

        manifest, ignored_paths, active_or_renamed_new_changes = self._build_manifest(
            raw_changes=raw_changes,
            api_version=api_version,
            package_directories=repo_config.package_directories,
        )
        if (
            not manifest.active_items
            and not manifest.destructive_items
            and not manifest.unsupported_items
        ):
            raise NoChangesError(
                f"No Salesforce metadata changes found between '{effective_base}' and '{effective_target}' "
                f"({len(ignored_paths)} non-metadata file(s) ignored)."
            )

        if manifest.is_deletion_only:
            general_warnings.append(
                "Destructive-only deployment detected (no active components); package.xml will be skipped."
            )

        if manifest.unsupported_items:
            general_warnings.append(
                f"{len(manifest.unsupported_items)} unsupported file(s) inside package directories "
                "were excluded and flagged under 'Manual Review Needed'."
            )

        commits = git_client.list_commits(effective_base, effective_target)
        tickets = self._collect_unique_tickets(commits)

        integrity_checker = IntegrityChecker(
            file_exists=lambda path: git_client.file_exists_at_ref(target_commit, path)
        )
        integrity_warnings = integrity_checker.check_changes(
            active_or_renamed_new_changes,
            repo_config.package_directories,
        )

        title = (release_title or "").strip()
        if not title:
            ticket_prefix = f"{tickets[0]} - " if tickets else ""
            title = f"{ticket_prefix}{effective_target} ({effective_base}..{effective_target})"

        tasks = self._build_default_tasks(extra_tasks)

        bundle = DeploymentBundle(
            repo=repo_config,
            release_title=title,
            base_ref=effective_base,
            target_ref=effective_target,
            base_commit=base_commit,
            target_commit=target_commit,
            api_version=api_version,
            manifest=manifest,
            commits=commits,
            tickets=tickets,
            ignored_paths=ignored_paths,
            general_warnings=general_warnings,
            integrity_warnings=integrity_warnings,
            test_suggestion=_EMPTY_TEST_PLACEHOLDER,
            risk=_EMPTY_RISK_PLACEHOLDER,
            deploy_command="",
            ai_summary="",
            ai_source="",
            tasks=tasks,
        )

        self.refresh_bundle_analysis(bundle, disable_ai=disable_ai, git_client=git_client)
        return bundle

    def refresh_bundle_analysis(
        self,
        bundle: DeploymentBundle,
        *,
        disable_ai: bool = False,
        git_client: GitClient | None = None,
    ) -> DeploymentBundle:
        client = git_client or GitClient(bundle.repo.local_path)

        test_suggester = ApexTestSuggester(
            list_files=lambda package_dir: client.list_files_at_ref(bundle.target_commit, package_dir),
            read_file=lambda path: client.read_file_at_ref(bundle.target_commit, path),
        )
        bundle.test_suggestion = test_suggester.suggest(
            bundle.manifest.active_items, bundle.repo.package_directories
        )

        risk_engine = RiskEngine(
            read_file=lambda path: client.read_file_at_ref(bundle.target_commit, path)
        )
        bundle.risk = risk_engine.assess(bundle.manifest, bundle.test_suggestion)

        bundle.deploy_command = SfCommandBuilder.build_deploy_command(
            bundle.manifest, bundle.test_suggestion
        )

        ai_adapter = (
            self._ai_service
            if (self._ai_service is not None and not disable_ai)
            else create_ai_service(disable_ai=disable_ai)
        )
        bundle.ai_summary = ai_adapter.summarize_release(bundle)
        bundle.ai_source = ai_adapter.provider_name

        artifacts: dict[str, str | None] = {}
        for exporter in self._exporters:
            artifacts[exporter.artifact_key] = exporter.export(bundle)
        bundle.artifacts = artifacts

        return bundle

    def write_artifacts(
        self,
        bundle: DeploymentBundle,
        output_dir: str | Path,
        *,
        force: bool = False,
        confirm_overwrite: Callable[[list[Path]], bool] | None = None,
    ) -> list[Path]:
        target_dir = Path(output_dir).expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        planned: list[tuple[Path, str]] = []
        for exporter in self._exporters:
            content = bundle.artifacts.get(exporter.artifact_key)
            if content is None:
                continue
            planned.append((target_dir / exporter.filename, content))

        return self._write_planned_artifacts(
            planned, force=force, confirm_overwrite=confirm_overwrite
        )

    def save_bundle(self, bundle: DeploymentBundle) -> int:
        if bundle.repo.repo_id is None:
            saved_repo = self.repo_manager.add_repository(
                local_path=bundle.repo.local_path,
                name=bundle.repo.name,
                default_base_branch=bundle.repo.default_base_branch,
                default_api_version=bundle.repo.default_api_version,
            )
            repo_id = int(saved_repo["repo_id"])
        else:
            repo_id = bundle.repo.repo_id

        deployment_data = {
            "repo_id": repo_id,
            "release_title": bundle.release_title,
            "base_ref": bundle.base_ref,
            "target_ref": bundle.target_ref,
            "base_commit": bundle.base_commit,
            "target_commit": bundle.target_commit,
            "api_version": bundle.api_version,
            "risk_level": bundle.risk.level,
            "status": "GENERATED",
            "package_xml": bundle.artifacts.get("package_xml"),
            "destructive_xml": bundle.artifacts.get("destructive_xml"),
            "checklist_md": bundle.artifacts.get("checklist_md"),
            "ai_summary": bundle.ai_summary,
        }
        items_payload = [
            {
                "metadata_type": item.metadata_type,
                "member_name": item.member_name,
                "change_type": item.change_type,
                "source_path": item.source_path,
                "is_destructive": item.is_destructive,
                "is_included": item.is_included,
            }
            for item in bundle.manifest.all_items
        ]
        tasks_payload = [
            {"phase": task.phase, "description": task.description, "is_completed": False}
            for task in bundle.tasks
        ]

        deployment_id = self._repo.save_deployment_atomic(
            deployment_data, items_payload, tasks_payload
        )
        bundle.deployment_id = deployment_id
        return deployment_id

    def reexport_deployment(
        self,
        deployment_id: int,
        output_dir: str | Path,
        *,
        force: bool = False,
        confirm_overwrite: Callable[[list[Path]], bool] | None = None,
    ) -> list[Path]:
        record = self._repo.get_deployment_by_id(deployment_id)
        if not record:
            raise NotFoundError(f"Release ID {deployment_id} not found.")

        target_dir = Path(output_dir).expanduser().resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        candidates = [
            (DEFAULT_OUTPUT_FILES["package"], record.get("package_xml")),
            (DEFAULT_OUTPUT_FILES["destructive"], record.get("destructive_xml")),
            (DEFAULT_OUTPUT_FILES["checklist"], record.get("checklist_md")),
        ]
        planned = [(target_dir / name, str(content)) for name, content in candidates if content]
        if not planned:
            raise ValidationError(f"Release ID {deployment_id} has no saved artifacts to export.")

        return self._write_planned_artifacts(
            planned, force=force, confirm_overwrite=confirm_overwrite
        )

    def mark_release_deployed(
        self,
        deployment_id: int,
        target_env: str,
    ) -> tuple[dict[str, object], list[dict[str, object]]]:
        env_upper = target_env.strip().upper()
        if env_upper not in VALID_TARGET_ENVS:
            raise ValidationError(
                f"Invalid environment '{target_env}'. Must be one of: {', '.join(VALID_TARGET_ENVS)}."
            )

        existing = self._repo.get_deployment_by_id(deployment_id)
        if not existing:
            raise NotFoundError(f"Release ID {deployment_id} not found.")

        open_pre_tasks = self._repo.get_open_pre_deploy_tasks(deployment_id)
        updated = self._repo.mark_deployed(deployment_id, env_upper)
        if updated is None:
            raise NotFoundError(f"Release ID {deployment_id} not found.")
        return updated, open_pre_tasks

    @staticmethod
    def _validate_task_phase(phase: str) -> str:
        normalized_phase = phase.strip().upper()
        if normalized_phase not in VALID_TASK_PHASES:
            raise ValidationError(
                f"Invalid task phase '{phase}'. Must be one of: {', '.join(VALID_TASK_PHASES)}."
            )
        return normalized_phase

    @staticmethod
    def _validate_task_description(description: str) -> str:
        cleaned = description.strip()
        if not cleaned:
            raise ValidationError("Task description cannot be empty.")
        return cleaned

    def add_checklist_task(
        self,
        deployment_id: int,
        phase: str,
        description: str,
    ) -> dict[str, object]:
        validated_phase = self._validate_task_phase(phase)
        validated_description = self._validate_task_description(description)
        if not self._repo.get_deployment_by_id(deployment_id):
            raise NotFoundError(f"Release ID {deployment_id} not found.")
        return self._repo.add_task(deployment_id, validated_phase, validated_description)

    def edit_checklist_task(
        self,
        task_id: int,
        *,
        phase: str | None = None,
        description: str | None = None,
    ) -> dict[str, object]:
        validated_phase = self._validate_task_phase(phase) if phase is not None else None
        validated_description = (
            self._validate_task_description(description) if description is not None else None
        )
        updated = self._repo.update_task(
            task_id, phase=validated_phase, description=validated_description
        )
        if updated is None:
            raise NotFoundError(f"Task ID {task_id} not found.")
        return updated

    def toggle_checklist_task(
        self,
        task_id: int,
        completed: bool | None = None,
    ) -> dict[str, object]:
        existing = self._repo.get_task_by_id(task_id)
        if existing is None:
            raise NotFoundError(f"Task ID {task_id} not found.")
        new_state = (not bool(existing["is_completed"])) if completed is None else completed
        updated = self._repo.set_task_completed(task_id, new_state)
        if updated is None:
            raise NotFoundError(f"Task ID {task_id} not found.")
        return updated

    def _build_manifest(
        self,
        raw_changes: Sequence[GitChange],
        api_version: str,
        package_directories: Sequence[str],
    ) -> tuple[DeploymentManifest, list[str], list[GitChange]]:
        manifest = DeploymentManifest(api_version=api_version)
        ignored_paths: list[str] = []
        active_changes_for_integrity: list[GitChange] = []

        for change in raw_changes:
            if change.status == "R" and change.old_path is not None:
                old_classification, old_resolved, _, _ = self._resolver_chain.classify_repo_path(
                    change.old_path, package_directories
                )
                new_classification, new_resolved, _, _ = self._resolver_chain.classify_repo_path(
                    change.path, package_directories
                )

                if (
                    old_classification == METADATA_RESOLVED
                    and new_classification == METADATA_RESOLVED
                    and old_resolved == new_resolved
                    and new_resolved is not None
                ):
                    manifest.add_item(
                        DeploymentItem(
                            metadata_type=new_resolved.metadata_type,
                            member_name=new_resolved.member_name,
                            change_type="M",
                            source_path=change.path,
                            is_destructive=False,
                            is_included=True,
                        )
                    )
                    active_changes_for_integrity.append(
                        GitChange(status="M", path=change.path)
                    )
                    continue

                self._record_classified_change(
                    manifest, ignored_paths, old_classification, old_resolved, change.old_path, "D"
                )
                self._record_classified_change(
                    manifest, ignored_paths, new_classification, new_resolved, change.path, "A"
                )
                active_changes_for_integrity.append(GitChange(status="A", path=change.path))
                continue

            classification, resolved, _, _ = self._resolver_chain.classify_repo_path(
                change.path, package_directories
            )
            self._record_classified_change(
                manifest, ignored_paths, classification, resolved, change.path, change.status
            )
            if change.status in ("A", "M"):
                active_changes_for_integrity.append(change)

        return manifest, ignored_paths, active_changes_for_integrity

    @staticmethod
    def _write_planned_artifacts(
        planned: Sequence[tuple[Path, str]],
        *,
        force: bool,
        confirm_overwrite: Callable[[list[Path]], bool] | None,
    ) -> list[Path]:
        existing = [path for path, _ in planned if path.exists()]
        if existing and not force:
            if confirm_overwrite is None:
                names = ", ".join(p.name for p in existing)
                raise OverwriteAbortedError(
                    f"Output file(s) already exist ({names}). Re-run with --force to overwrite."
                )
            if not confirm_overwrite(existing):
                raise OverwriteAbortedError("Overwrite cancelled by user.")

        written: list[Path] = []
        for path, content in planned:
            path.write_text(content, encoding="utf-8")
            written.append(path)
        return written

    @staticmethod
    def _collect_unique_tickets(commits: Sequence[CommitInfo]) -> list[str]:
        tickets: list[str] = []
        seen: set[str] = set()
        for commit in commits:
            for ticket in commit.tickets:
                if ticket not in seen:
                    seen.add(ticket)
                    tickets.append(ticket)
        return tickets

    @staticmethod
    def _record_classified_change(
        manifest: DeploymentManifest,
        ignored_paths: list[str],
        classification: str,
        resolved: ResolvedMetadata | None,
        path: str,
        status: str,
    ) -> None:
        if classification == METADATA_IGNORED:
            ignored_paths.append(path)
            return

        if classification == METADATA_UNSUPPORTED or resolved is None:
            manifest.add_item(
                DeploymentItem(
                    metadata_type=METADATA_UNSUPPORTED,
                    member_name=path,
                    change_type=status,
                    source_path=path,
                    is_destructive=False,
                    is_included=False,
                )
            )
            return

        manifest.add_item(
            DeploymentItem(
                metadata_type=resolved.metadata_type,
                member_name=resolved.member_name,
                change_type=status,
                source_path=path,
                is_destructive=(status == "D"),
                is_included=True,
            )
        )

    @staticmethod
    def _build_default_tasks(
        extra_tasks: Sequence[ChecklistTaskInput] | None = None,
    ) -> list[ChecklistTaskInput]:
        tasks = [
            ChecklistTaskInput(
                "PRE_DEPLOY",
                "Confirm target org authentication and review generated XML and warnings.",
            ),
            ChecklistTaskInput(
                "POST_DEPLOY",
                "Run smoke tests and verify deployed components in target org.",
            ),
        ]
        if extra_tasks:
            tasks.extend(extra_tasks)
        return tasks
