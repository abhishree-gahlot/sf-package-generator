from __future__ import annotations

from pathlib import Path

from backend.constants import VALID_TARGET_ENVS, VALID_TASK_PHASES
from backend.deployment_service import DeploymentService
from backend.doctor import run_doctor
from backend.exceptions import SfpkgError
from backend.git_client import GitClient
from backend.history_exporter import HistoryService
from backend.models import ChecklistTaskInput
from console.formatting import (
    confirm_overwrite_prompt,
    format_releases_table,
    format_table,
    format_tasks_table,
    green,
    print_banner,
    print_bundle_summary,
    print_doctor_report,
    print_release_comparison,
    prompt_text,
    prompt_toggle_component_exclusions,
    prompt_yes_no,
    red,
    yellow,
)
from database.repository import DeploymentRepository


class InteractiveMenu:

    def __init__(
        self,
        service: DeploymentService,
        history: HistoryService,
        repository: DeploymentRepository,
        *,
        db_path: Path | None = None,
    ) -> None:
        self._service = service
        self._history = history
        self._repo = repository
        self._db_path = db_path

    def run(self) -> None:
        while True:
            print_banner("sfpkg - Salesforce Package & Release Generator")
            print("  1. Generate release package (branch diff or commit range)")
            print("  2. Manage saved repositories")
            print("  3. View / search release history & re-export")
            print("  4. Manage checklist tasks (PRE_DEPLOY / POST_DEPLOY)")
            print("  5. Mark release as DEPLOYED (QA / UAT / PROD)")
            print("  6. Compare two past releases")
            print("  7. Export release history (CSV / JSON)")
            print("  8. Run sfpkg doctor")
            print("  0. Exit")

            choice = prompt_text("\nSelect an option", default="1")
            if choice == "0":
                print("Goodbye.")
                return

            try:
                if choice == "1":
                    self._flow_generate()
                elif choice == "2":
                    self._flow_repositories()
                elif choice == "3":
                    self._flow_history()
                elif choice == "4":
                    self._flow_checklist()
                elif choice == "5":
                    self._flow_mark_deployed()
                elif choice == "6":
                    self._flow_compare()
                elif choice == "7":
                    self._flow_export_history()
                elif choice == "8":
                    print_doctor_report(run_doctor(db_path=self._db_path))
                else:
                    print(yellow(f"Unknown option '{choice}'."))
            except (SfpkgError, ValueError) as exc:
                print(red(f"\nError: {exc}"))
            except EOFError:
                print("\nExiting.")
                return

    def _flow_generate(self) -> None:
        print_banner("Generate Release Package")
        repos = self._repo.list_repositories()
        if repos:
            rows = [
                [
                    repo["repo_id"],
                    repo["name"],
                    repo["default_base_branch"],
                    repo["default_api_version"],
                    repo["local_path"],
                ]
                for repo in repos
            ]
            print(format_table(["ID", "Name", "Base", "API", "Path"], rows))
            selector = prompt_text("Repo ID, name, path, or blank for current directory", default="")
        else:
            selector = prompt_text("Repository path (blank for current directory)", default="")

        repo_config, sfdx_warnings = self._service.repo_manager.resolve_repo_config(
            selector or None
        )

        mode = prompt_text("Comparison mode: [b]ranch diff or [c]ommit picker", default="b").lower()
        use_merge_base = True
        if mode.startswith("c"):
            git_client = GitClient(repo_config.local_path)
            recent = git_client.get_recent_commits(15)
            rows = [
                [index, commit.short_hash, commit.author, commit.subject]
                for index, commit in enumerate(recent, start=1)
            ]
            print("\nRecent commits:")
            print(format_table(["#", "Hash", "Author", "Subject"], rows))
            base_ref = prompt_text("Base commit hash")
            target_ref = prompt_text("Target commit hash", default="HEAD")
            use_merge_base = False
        else:
            base_ref = prompt_text("Base ref", default=repo_config.default_base_branch)
            target_ref = prompt_text("Target ref", default="HEAD")

        api_override = prompt_text(
            "API version override (blank to use sfdx-project.json/default)", default=""
        )
        title = prompt_text("Release title (blank to auto-generate)", default="")
        extra_tasks: list[ChecklistTaskInput] = []
        if prompt_yes_no("Add custom PRE_DEPLOY / POST_DEPLOY notes?", default=False):
            while True:
                note = prompt_text("Task description (blank to finish)", default="")
                if not note:
                    break
                phase = prompt_text("Phase (PRE_DEPLOY / POST_DEPLOY)", default="POST_DEPLOY").upper()
                if phase not in VALID_TASK_PHASES:
                    print(yellow("Invalid phase; defaulting to POST_DEPLOY."))
                    phase = "POST_DEPLOY"
                extra_tasks.append(ChecklistTaskInput(phase, note))

        bundle = self._service.scan_and_build(
            repo_config,
            base_ref=base_ref,
            target_ref=target_ref,
            release_title=title or None,
            api_version_override=api_override or None,
            use_merge_base=use_merge_base,
            extra_tasks=extra_tasks,
            sfdx_warnings=sfdx_warnings,
        )
        print_bundle_summary(bundle)

        if prompt_yes_no("\nExclude any component from XML output?", default=False):
            if prompt_toggle_component_exclusions(
                bundle, prompt_label="Comma-separated numbers to toggle"
            ):
                self._service.refresh_bundle_analysis(bundle)
                print_bundle_summary(bundle)

        output_dir = prompt_text("\nOutput directory", default=".")
        if prompt_yes_no("Write files and save release to SQLite?", default=True):
            written = self._service.write_artifacts(
                bundle,
                output_dir,
                force=False,
                confirm_overwrite=confirm_overwrite_prompt,
            )
            deployment_id = self._service.save_bundle(bundle)
            print(green(f"\nSaved release #{deployment_id}. Wrote:"))
            for path in written:
                print(f"  - {path}")

    def _flow_repositories(self) -> None:
        print_banner("Manage Saved Repositories")
        print("  1. List repositories")
        print("  2. Add repository")
        print("  3. Edit repository")
        print("  4. Remove repository")
        choice = prompt_text("Select action", default="1")
        if choice == "1":
            repos = self._repo.list_repositories()
            if not repos:
                print("No saved repositories.")
                return
            rows = [
                [
                    repo["repo_id"],
                    repo["name"],
                    repo["default_base_branch"],
                    repo["default_api_version"],
                    repo["local_path"],
                ]
                for repo in repos
            ]
            print(format_table(["ID", "Name", "Base", "API", "Path"], rows))
        elif choice == "2":
            path = prompt_text("Local repo path")
            name = prompt_text("Display name (blank for folder name)", default="")
            base = prompt_text("Default base branch", default="main")
            api = prompt_text("Default API version (blank to auto-read)", default="")
            record = self._service.repo_manager.add_repository(
                local_path=path,
                name=name or None,
                default_base_branch=base,
                default_api_version=api or None,
            )
            print(green(f"Added repository #{record['repo_id']} '{record['name']}'."))
        elif choice == "3":
            repo_id = int(prompt_text("Repository ID to edit"))
            name = prompt_text("New name (blank to keep)", default="")
            base = prompt_text("New base branch (blank to keep)", default="")
            api = prompt_text("New API version (blank to keep)", default="")
            updated = self._service.repo_manager.edit_repository(
                repo_id,
                name=name or None,
                default_base_branch=base or None,
                default_api_version=api or None,
            )
            print(green(f"Updated repository #{updated['repo_id']}."))
        elif choice == "4":
            repo_id = int(prompt_text("Repository ID to remove"))
            if prompt_yes_no(f"Delete repo #{repo_id} and its release history?", default=False):
                self._service.repo_manager.remove_repository(repo_id)
                print(green(f"Removed repository #{repo_id}."))

    def _flow_history(self) -> None:
        print_banner("Search Release History")
        branch = prompt_text("Filter by branch (blank for all)", default="")
        query = prompt_text("Filter by title/ticket (blank for all)", default="")
        component = prompt_text("Filter by component name/type (blank for all)", default="")
        rows = self._repo.search_deployments(
            branch=branch or None,
            title_or_ticket=query or None,
            component=component or None,
        )
        if not rows:
            print("No releases found.")
            return
        print(format_releases_table(rows))
        if prompt_yes_no("Re-export a release's saved artifacts?", default=False):
            deployment_id = int(prompt_text("Release ID"))
            output_dir = prompt_text("Output directory", default=".")
            written = self._service.reexport_deployment(
                deployment_id,
                output_dir,
                force=False,
                confirm_overwrite=confirm_overwrite_prompt,
            )
            print(green(f"Re-exported release #{deployment_id}:"))
            for path in written:
                print(f"  - {path}")

    def _flow_checklist(self) -> None:
        print_banner("Manage Checklist Tasks")
        deployment_id = int(prompt_text("Release ID"))
        tasks = self._repo.get_tasks_for_deployment(deployment_id)
        if tasks:
            print(format_tasks_table(tasks))
        else:
            print("No tasks yet.")

        action = prompt_text("Action: [a]dd, [e]dit, [t]oggle, or blank", default="").lower()
        if action == "a":
            phase = prompt_text("Phase (PRE_DEPLOY / POST_DEPLOY)", default="PRE_DEPLOY")
            description = prompt_text("Description")
            task = self._service.add_checklist_task(deployment_id, phase, description)
            print(green(f"Added task #{task['task_id']}."))
        elif action == "e":
            task_id = int(prompt_text("Task ID"))
            description = prompt_text("New description")
            task = self._service.edit_checklist_task(task_id, description=description)
            print(green(f"Updated task #{task['task_id']}."))
        elif action == "t":
            task_id = int(prompt_text("Task ID"))
            task = self._service.toggle_checklist_task(task_id)
            print(green(f"Task #{task['task_id']} marked {'DONE' if task['is_completed'] else 'OPEN'}."))

    def _flow_mark_deployed(self) -> None:
        print_banner("Mark Release DEPLOYED")
        deployment_id = int(prompt_text("Release ID"))
        env = prompt_text(f"Target environment ({'/'.join(VALID_TARGET_ENVS)})", default="QA")
        updated, open_pre = self._service.mark_release_deployed(deployment_id, env)
        if open_pre:
            print(yellow(f"WARNING: {len(open_pre)} PRE_DEPLOY task(s) still open:"))
            for task in open_pre:
                print(f"  - [#{task['task_id']}] {task['description']}")
        print(
            green(
                f"Release #{updated['deployment_id']} marked DEPLOYED to {updated['target_env']}."
            )
        )

    def _flow_compare(self) -> None:
        print_banner("Compare Two Releases")
        release_a_id = int(prompt_text("Release A ID"))
        release_b_id = int(prompt_text("Release B ID"))
        print_release_comparison(self._history.compare_releases(release_a_id, release_b_id))

    def _flow_export_history(self) -> None:
        print_banner("Export Release History")
        export_format = prompt_text("Format (csv / json)", default="csv")
        output = prompt_text(
            "Output file path", default=f"releases_report.{export_format.lower()}"
        )
        branch = prompt_text("Filter by branch (blank for all)", default="")
        target, count = self._history.export_history(
            output, export_format, branch=branch or None
        )
        print(green(f"Exported {count} release(s) to {target}."))
