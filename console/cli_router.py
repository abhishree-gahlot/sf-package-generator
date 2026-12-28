from __future__ import annotations

import argparse
import sys
from typing import Sequence

from backend.constants import (
    EXIT_ERROR,
    EXIT_INVALID_REF,
    EXIT_SUCCESS,
    VALID_TARGET_ENVS,
    VALID_TASK_PHASES,
)
from backend.deployment_service import DeploymentService
from backend.doctor import run_doctor
from backend.exceptions import (
    InvalidRefError,
    NoChangesError,
    NotFoundError,
    OverwriteAbortedError,
    SfpkgError,
    ValidationError,
)
from backend.history_exporter import HistoryService
from backend.models import ChecklistTaskInput, DeploymentBundle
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
    prompt_toggle_component_exclusions,
    prompt_yes_no,
    red,
    yellow,
)
from console.interactive_menu import InteractiveMenu
from database.connection import DatabaseManager
from database.repository import DeploymentRepository


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sfpkg",
        description="Salesforce Package (package.xml) and Release Generator CLI.",
    )
    parser.add_argument(
        "--db",
        dest="db_path",
        default=None,
        help="Optional override path for SQLite database (default: ~/.sfpkg/sfpkg.db).",
    )

    subparsers = parser.add_subparsers(dest="command")

    gen = subparsers.add_parser(
        "generate",
        help="Scan a Git diff and generate package.xml, destructiveChanges.xml, and checklist.",
    )
    gen.add_argument("--repo", default=None, help="Saved repo ID, name, or local path (default: cwd).")
    gen.add_argument("--base", default=None, help="Base branch/ref (default: repo default).")
    gen.add_argument("--target", default="HEAD", help="Target branch/ref/commit (default: HEAD).")
    gen.add_argument(
        "--commits",
        default=None,
        help="Explicit commit range in commitA..commitB format (uses two-dot diff).",
    )
    gen.add_argument("--title", default=None, help="Release title for history and checklist.")
    gen.add_argument("--api-version", default=None, help="Override API version (XX.0).")
    gen.add_argument(
        "--output-dir",
        default=".",
        help="Directory to write generated artifacts (default: current directory).",
    )
    gen.add_argument(
        "--non-interactive",
        action="store_true",
        help="Run without prompts using defaults (ideal for scripts/CI).",
    )
    gen.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing output files without prompting.",
    )
    gen.add_argument(
        "--no-ai",
        action="store_true",
        help="Skip optional AI call and use offline fallback summary.",
    )
    gen.add_argument(
        "--no-save",
        action="store_true",
        help="Generate files without persisting this release to SQLite.",
    )
    gen.add_argument(
        "--pre-task",
        action="append",
        default=[],
        help="Add a PRE_DEPLOY manual task (repeatable).",
    )
    gen.add_argument(
        "--post-task",
        action="append",
        default=[],
        help="Add a POST_DEPLOY manual task (repeatable).",
    )

    repo_parser = subparsers.add_parser("repo", help="Manage saved Salesforce Git repositories.")
    repo_sub = repo_parser.add_subparsers(dest="repo_command", required=True)

    repo_sub.add_parser("list", help="List saved repositories.")

    repo_add = repo_sub.add_parser("add", help="Validate and save a Salesforce repository.")
    repo_add.add_argument("path", help="Local path to Salesforce Git repository.")
    repo_add.add_argument("--name", default=None, help="Display name (default: folder name).")
    repo_add.add_argument("--base-branch", default="main", help="Default base branch (default: main).")
    repo_add.add_argument("--api-version", default=None, help="Default API version (XX.0).")

    repo_edit = repo_sub.add_parser("edit", help="Update a saved repository.")
    repo_edit.add_argument("repo_id", type=int, help="Repository ID.")
    repo_edit.add_argument("--name", default=None, help="New display name.")
    repo_edit.add_argument("--path", default=None, help="New local path.")
    repo_edit.add_argument("--base-branch", default=None, help="New default base branch.")
    repo_edit.add_argument("--api-version", default=None, help="New default API version (XX.0).")

    repo_rm = repo_sub.add_parser("remove", help="Delete a saved repository and its history.")
    repo_rm.add_argument("repo_id", type=int, help="Repository ID.")

    hist_parser = subparsers.add_parser("history", help="Search, compare, and export release history.")
    hist_sub = hist_parser.add_subparsers(dest="history_command", required=True)

    hist_list = hist_sub.add_parser("list", help="Search and list saved releases.")
    hist_list.add_argument("--repo-id", type=int, default=None)
    hist_list.add_argument("--branch", default=None)
    hist_list.add_argument("--query", default=None, help="Filter by release title or ticket.")
    hist_list.add_argument("--component", default=None, help="Filter by metadata type or member.")
    hist_list.add_argument("--status", choices=("GENERATED", "DEPLOYED"), default=None)
    hist_list.add_argument("--risk", choices=("LOW", "MEDIUM", "HIGH"), default=None)

    hist_show = hist_sub.add_parser("show", help="Show details of a saved release.")
    hist_show.add_argument("deployment_id", type=int)

    hist_reexp = hist_sub.add_parser("reexport", help="Re-export exact saved XML/Markdown files.")
    hist_reexp.add_argument("deployment_id", type=int)
    hist_reexp.add_argument("--output-dir", default=".")
    hist_reexp.add_argument("--force", action="store_true")

    hist_dep = hist_sub.add_parser("mark-deployed", help="Mark a release as DEPLOYED.")
    hist_dep.add_argument("deployment_id", type=int)
    hist_dep.add_argument("--env", required=True, choices=VALID_TARGET_ENVS)

    hist_cmp = hist_sub.add_parser("compare", help="Compare two saved releases.")
    hist_cmp.add_argument("release_a", type=int)
    hist_cmp.add_argument("release_b", type=int)

    hist_exp = hist_sub.add_parser("export", help="Export filtered release history to CSV or JSON.")
    hist_exp.add_argument("--format", required=True, choices=("csv", "json"))
    hist_exp.add_argument("--output", required=True, help="Output file path.")
    hist_exp.add_argument("--repo-id", type=int, default=None)
    hist_exp.add_argument("--branch", default=None)
    hist_exp.add_argument("--query", default=None)
    hist_exp.add_argument("--component", default=None)
    hist_exp.add_argument("--status", choices=("GENERATED", "DEPLOYED"), default=None)
    hist_exp.add_argument("--risk", choices=("LOW", "MEDIUM", "HIGH"), default=None)

    chk_parser = subparsers.add_parser("checklist", help="Manage PRE_DEPLOY / POST_DEPLOY tasks.")
    chk_sub = chk_parser.add_subparsers(dest="checklist_command", required=True)

    chk_list = chk_sub.add_parser("list", help="List checklist tasks for a release.")
    chk_list.add_argument("deployment_id", type=int)

    chk_add = chk_sub.add_parser("add", help="Add a checklist task.")
    chk_add.add_argument("deployment_id", type=int)
    chk_add.add_argument("--phase", required=True, choices=VALID_TASK_PHASES)
    chk_add.add_argument("--description", required=True)

    chk_edit = chk_sub.add_parser("edit", help="Edit a checklist task.")
    chk_edit.add_argument("task_id", type=int)
    chk_edit.add_argument("--phase", choices=VALID_TASK_PHASES, default=None)
    chk_edit.add_argument("--description", default=None)

    chk_toggle = chk_sub.add_parser("toggle", help="Toggle or set completion on a checklist task.")
    chk_toggle.add_argument("task_id", type=int)
    state_group = chk_toggle.add_mutually_exclusive_group()
    state_group.add_argument("--done", action="store_true")
    state_group.add_argument("--pending", action="store_true")

    subparsers.add_parser("doctor", help="Check Python, Git, SF CLI, SQLite DB, and AI settings.")

    return parser


def run_cli(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    db_manager = DatabaseManager(args.db_path)
    repository = DeploymentRepository(db_manager)
    service = DeploymentService(repository)
    history = HistoryService(repository)

    try:
        if args.command is None:
            menu = InteractiveMenu(service, history, repository, db_path=db_manager.db_path)
            menu.run()
            return EXIT_SUCCESS

        if args.command == "doctor":
            checks = run_doctor(db_path=db_manager.db_path)
            print_doctor_report(checks)
            return EXIT_ERROR if any(c.status == "FAIL" for c in checks) else EXIT_SUCCESS

        if args.command == "generate":
            return _handle_generate(args, service)

        if args.command == "repo":
            return _handle_repo(args, service)

        if args.command == "history":
            return _handle_history(args, service, history, repository)

        if args.command == "checklist":
            return _handle_checklist(args, service, repository)

        parser.print_help()
        return EXIT_ERROR

    except InvalidRefError as exc:
        print(red(f"Error: {exc}"), file=sys.stderr)
        return EXIT_INVALID_REF
    except NoChangesError as exc:
        print(yellow(f"No changes: {exc}"), file=sys.stderr)
        return EXIT_ERROR
    except (ValidationError, NotFoundError, OverwriteAbortedError, SfpkgError, ValueError) as exc:
        print(red(f"Error: {exc}"), file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return EXIT_ERROR


def _handle_generate(args: argparse.Namespace, service: DeploymentService) -> int:
    repo_config, sfdx_warnings = service.repo_manager.resolve_repo_config(
        args.repo, register_if_missing=not args.no_save
    )

    use_merge_base = True
    base_ref = args.base
    target_ref = args.target

    if args.commits:
        if ".." not in args.commits or "..." in args.commits:
            raise InvalidRefError(
                f"Invalid --commits range '{args.commits}'. Expected format: commitA..commitB"
            )
        left, right = args.commits.split("..", 1)
        if not left.strip() or not right.strip():
            raise InvalidRefError(
                f"Invalid --commits range '{args.commits}'. Both commits must be provided."
            )
        base_ref = left.strip()
        target_ref = right.strip()
        use_merge_base = False

    extra_tasks = [
        ChecklistTaskInput("PRE_DEPLOY", desc) for desc in (args.pre_task or []) if desc.strip()
    ] + [
        ChecklistTaskInput("POST_DEPLOY", desc) for desc in (args.post_task or []) if desc.strip()
    ]

    bundle = service.scan_and_build(
        repo_config,
        base_ref=base_ref,
        target_ref=target_ref,
        release_title=args.title,
        api_version_override=args.api_version,
        use_merge_base=use_merge_base,
        disable_ai=args.no_ai,
        extra_tasks=extra_tasks,
        sfdx_warnings=sfdx_warnings,
    )

    print_bundle_summary(bundle)

    if not args.non_interactive and sys.stdin.isatty():
        if prompt_yes_no("\nExclude any component before export?", default=False):
            _interactive_exclude(bundle, service, disable_ai=args.no_ai)
            print_bundle_summary(bundle)

    confirm_cb = None if args.non_interactive else confirm_overwrite_prompt
    written = service.write_artifacts(
        bundle,
        args.output_dir,
        force=args.force,
        confirm_overwrite=confirm_cb,
    )

    print(f"\n{green('Generated artifacts:')}")
    for path in written:
        print(f"  - {path}")

    if not args.no_save:
        deployment_id = service.save_bundle(bundle)
        print(green(f"Saved release #{deployment_id} to SQLite."))

    return EXIT_SUCCESS


def _interactive_exclude(
    bundle: DeploymentBundle,
    service: DeploymentService,
    *,
    disable_ai: bool,
) -> None:
    print("\nToggle inclusion by entering comma-separated item numbers:")
    if prompt_toggle_component_exclusions(bundle):
        service.refresh_bundle_analysis(bundle, disable_ai=disable_ai)


def _handle_repo(args: argparse.Namespace, service: DeploymentService) -> int:
    sub = args.repo_command
    if sub == "list":
        repos = service.repo_manager.list_repositories()
        if not repos:
            print("No saved repositories yet.")
            return EXIT_SUCCESS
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
        print(format_table(["ID", "Name", "Base Branch", "API", "Local Path"], rows))
        return EXIT_SUCCESS

    if sub == "add":
        record = service.repo_manager.add_repository(
            local_path=args.path,
            name=args.name,
            default_base_branch=args.base_branch,
            default_api_version=args.api_version,
        )
        print(green(f"Saved repository #{record['repo_id']} '{record['name']}' ({record['local_path']})."))
        return EXIT_SUCCESS

    if sub == "edit":
        record = service.repo_manager.edit_repository(
            args.repo_id,
            name=args.name,
            local_path=args.path,
            default_base_branch=args.base_branch,
            default_api_version=args.api_version,
        )
        print(green(f"Updated repository #{record['repo_id']} '{record['name']}'."))
        return EXIT_SUCCESS

    if sub == "remove":
        service.repo_manager.remove_repository(args.repo_id)
        print(green(f"Removed repository #{args.repo_id}."))
        return EXIT_SUCCESS

    return EXIT_ERROR


def _handle_history(
    args: argparse.Namespace,
    service: DeploymentService,
    history: HistoryService,
    repository: DeploymentRepository,
) -> int:
    sub = args.history_command
    if sub == "list":
        rows = repository.search_deployments(
            repo_id=args.repo_id,
            branch=args.branch,
            title_or_ticket=args.query,
            component=args.component,
            status=args.status,
            risk_level=args.risk,
        )
        if not rows:
            print("No matching releases found.")
            return EXIT_SUCCESS
        print(format_releases_table(rows))
        return EXIT_SUCCESS

    if sub == "show":
        record = repository.get_deployment_by_id(args.deployment_id)
        if not record:
            raise NotFoundError(f"Release ID {args.deployment_id} not found.")
        print_banner(f"Release #{record['deployment_id']}: {record['release_title']}")
        print(f"Repo      : {record['repo_name']}")
        print(f"Refs      : {record['base_ref']} ({record['base_commit'][:8]}) -> {record['target_ref']} ({record['target_commit'][:8]})")
        print(f"API / Risk: {record['api_version']} / {record['risk_level']}")
        print(f"Status    : {record['status']} ({record['target_env'] or '-'})")
        print(f"Summary   : {record.get('ai_summary') or '-'}")
        items = repository.get_deployment_items(args.deployment_id)
        if items:
            print("\nItems:")
            rows = [
                [
                    item["change_type"],
                    item["metadata_type"],
                    item["member_name"],
                    "YES" if item["is_destructive"] else "NO",
                    "YES" if item["is_included"] else "NO",
                ]
                for item in items
            ]
            print(format_table(["Chg", "Type", "Member", "Destructive", "Included"], rows))
        return EXIT_SUCCESS

    if sub == "reexport":
        confirm_cb = confirm_overwrite_prompt if sys.stdin.isatty() else None
        written = service.reexport_deployment(
            args.deployment_id,
            args.output_dir,
            force=args.force,
            confirm_overwrite=confirm_cb,
        )
        print(green(f"Re-exported release #{args.deployment_id}:"))
        for path in written:
            print(f"  - {path}")
        return EXIT_SUCCESS

    if sub == "mark-deployed":
        updated, open_pre = service.mark_release_deployed(args.deployment_id, args.env)
        if open_pre:
            print(
                yellow(
                    f"WARNING: {len(open_pre)} PRE_DEPLOY task(s) are still incomplete:"
                )
            )
            for task in open_pre:
                print(f"  - [#{task['task_id']}] {task['description']}")
        print(
            green(
                f"Release #{updated['deployment_id']} marked DEPLOYED to {updated['target_env']} "
                f"at {updated['deployed_at']}."
            )
        )
        return EXIT_SUCCESS

    if sub == "compare":
        comparison = history.compare_releases(args.release_a, args.release_b)
        print_release_comparison(comparison)
        return EXIT_SUCCESS

    if sub == "export":
        target, count = history.export_history(
            args.output,
            args.format,
            repo_id=args.repo_id,
            branch=args.branch,
            title_or_ticket=args.query,
            component=args.component,
            status=args.status,
            risk_level=args.risk,
        )
        print(green(f"Exported {count} release(s) to {target}."))
        return EXIT_SUCCESS

    return EXIT_ERROR


def _handle_checklist(
    args: argparse.Namespace,
    service: DeploymentService,
    repository: DeploymentRepository,
) -> int:
    sub = args.checklist_command
    if sub == "list":
        if not repository.get_deployment_by_id(args.deployment_id):
            raise NotFoundError(f"Release ID {args.deployment_id} not found.")
        tasks = repository.get_tasks_for_deployment(args.deployment_id)
        if not tasks:
            print("No checklist tasks found.")
            return EXIT_SUCCESS
        print(format_tasks_table(tasks))
        return EXIT_SUCCESS

    if sub == "add":
        task = service.add_checklist_task(args.deployment_id, args.phase, args.description)
        print(green(f"Added task #{task['task_id']} ({task['phase']})."))
        return EXIT_SUCCESS

    if sub == "edit":
        task = service.edit_checklist_task(
            args.task_id,
            phase=args.phase,
            description=args.description,
        )
        print(green(f"Updated task #{task['task_id']}."))
        return EXIT_SUCCESS

    if sub == "toggle":
        desired: bool | None = None
        if args.done:
            desired = True
        elif args.pending:
            desired = False
        task = service.toggle_checklist_task(args.task_id, completed=desired)
        state_label = "DONE" if task["is_completed"] else "OPEN"
        print(green(f"Task #{task['task_id']} is now {state_label}."))
        return EXIT_SUCCESS

    return EXIT_ERROR
