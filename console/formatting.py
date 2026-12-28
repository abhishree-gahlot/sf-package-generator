from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Sequence

from backend.constants import METADATA_UNSUPPORTED
from backend.models import DeploymentBundle, DoctorCheck, ReleaseComparison


def _supports_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _paint(text: str, code: str) -> str:
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def bold(text: str) -> str:
    return _paint(text, "1")


def green(text: str) -> str:
    return _paint(text, "32")


def yellow(text: str) -> str:
    return _paint(text, "33")


def red(text: str) -> str:
    return _paint(text, "31")


def cyan(text: str) -> str:
    return _paint(text, "36")


def risk_badge(level: str) -> str:
    upper = level.upper()
    if upper == "HIGH":
        return red(bold(f"[{upper}]"))
    if upper == "MEDIUM":
        return yellow(bold(f"[{upper}]"))
    return green(bold(f"[{upper}]"))


def print_banner(title: str) -> None:
    line = "=" * max(40, len(title) + 6)
    print(f"\n{cyan(line)}")
    print(f"  {bold(title)}")
    print(f"{cyan(line)}")


def format_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    str_rows = [[str(cell) if cell is not None else "-" for cell in row] for row in rows]
    widths = [len(header) for header in headers]
    for row in str_rows:
        for index, cell in enumerate(row):
            if index < len(widths):
                widths[index] = max(widths[index], len(cell))

    def format_row(cells: Sequence[str]) -> str:
        return " | ".join(cell.ljust(widths[index]) for index, cell in enumerate(cells))

    separator = "-+-".join("-" * width for width in widths)
    lines = [format_row(headers), separator]
    lines.extend(format_row(row) for row in str_rows)
    return "\n".join(lines)


def prompt_text(label: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default is not None else ""
    raw = input(f"{label}{suffix}: ").strip()
    if not raw and default is not None:
        return default
    return raw


def prompt_yes_no(label: str, *, default: bool = False) -> bool:
    hint = "Y/n" if default else "y/N"
    raw = input(f"{label} ({hint}): ").strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes")


def confirm_overwrite_prompt(existing_paths: list[Path]) -> bool:
    print(yellow("\nThe following output file(s) already exist:"))
    for path in existing_paths:
        print(f"  - {path}")
    return prompt_yes_no("Overwrite existing file(s)?", default=False)


def print_bundle_summary(bundle: DeploymentBundle) -> None:
    manifest = bundle.manifest
    print_banner(f"Release Preview: {bundle.release_title}")
    print(f"Repository : {bundle.repo.name} ({bundle.repo.local_path})")
    print(
        f"Refs       : {bundle.base_ref} ({bundle.base_commit[:8]}) -> "
        f"{bundle.target_ref} ({bundle.target_commit[:8]})"
    )
    print(f"API Version: {bundle.api_version}")
    print(f"Risk Level : {risk_badge(bundle.risk.level)}")
    print(
        f"Components : {len(manifest.active_items)} active, "
        f"{len(manifest.destructive_items)} destructive, "
        f"{len(manifest.excluded_items)} excluded, "
        f"{len(manifest.unsupported_items)} unsupported, "
        f"{len(bundle.ignored_paths)} ignored"
    )
    if bundle.tickets:
        print(f"Tickets    : {', '.join(bundle.tickets)}")

    if bundle.general_warnings:
        print(f"\n{yellow('Warnings:')}")
        for warning in bundle.general_warnings:
            print(f"  - {warning}")

    if bundle.integrity_warnings:
        print(f"\n{yellow('Companion / Descriptor Warnings:')}")
        for warning in bundle.integrity_warnings:
            print(f"  - {warning.message}")

    if bundle.risk.high_risk_items:
        print(f"\n{red(bold('HIGH-RISK ITEMS HIGHLIGHTED:'))}")
        for item_label in bundle.risk.high_risk_items:
            print(f"  ! {red(item_label)}")

    if bundle.risk.reasons:
        print(f"\n{bold('Risk Reasons:')}")
        for reason in bundle.risk.reasons:
            print(f"  - {reason}")

    if manifest.active_items:
        print(f"\n{bold('Active Components (package.xml):')}")
        rows = [
            [item.change_type, item.metadata_type, item.member_name, item.source_path]
            for item in manifest.active_items
        ]
        print(format_table(["Chg", "Metadata Type", "Member Name", "Source Path"], rows))

    if manifest.destructive_items:
        print(f"\n{bold('Destructive Components (destructiveChanges.xml):')}")
        rows = [
            [item.change_type, item.metadata_type, item.member_name, item.source_path]
            for item in manifest.destructive_items
        ]
        print(format_table(["Chg", "Metadata Type", "Member Name", "Source Path"], rows))

    if manifest.unsupported_items:
        print(f"\n{yellow(bold('Unsupported Files (Manual Review Needed - Excluded):'))}")
        for item in manifest.unsupported_items:
            print(f"  - [{item.change_type}] {item.source_path}")

    print(f"\n{bold('Apex Test Strategy:')}")
    if bundle.test_suggestion.test_level:
        print(f"  Level: {bundle.test_suggestion.test_level}")
        if bundle.test_suggestion.test_classes:
            print(f"  Tests: {', '.join(bundle.test_suggestion.test_classes)}")
        for warn in bundle.test_suggestion.warnings:
            print(f"  {yellow('WARN')}: {warn}")
    else:
        print("  No Apex classes or triggers changed (--test-level omitted).")

    print(f"\n{bold('Summary Notes')} ({bundle.ai_source}):")
    print(f"  {bundle.ai_summary}")

    print(f"\n{bold('Deploy Command:')}")
    print(f"  {cyan(bundle.deploy_command)}")


def print_doctor_report(checks: Sequence[DoctorCheck]) -> None:
    print_banner("sfpkg doctor")
    rows = []
    for check in checks:
        if check.status == "OK":
            badge = green("OK")
        elif check.status == "WARN":
            badge = yellow("WARN")
        else:
            badge = red("FAIL")
        rows.append([badge, check.name, check.detail])
    print(format_table(["Status", "Check", "Detail"], rows))


def _print_unique_diff_section(heading: str, entries: Sequence[dict[str, object]]) -> None:
    print(f"\n{bold(f'{heading} ({len(entries)}):')}")
    if not entries:
        print("  (none)")
        return
    rows = [
        [
            entry["metadata_type"],
            entry["member_name"],
            entry["change_type"],
            "YES" if entry["is_destructive"] else "NO",
        ]
        for entry in entries
    ]
    print(format_table(["Type", "Member", "Change", "Destructive"], rows))


def print_release_comparison(comparison: ReleaseComparison) -> None:
    release_a = comparison.release_a
    release_b = comparison.release_b
    print_banner(
        f"Compare Release #{release_a['deployment_id']} vs #{release_b['deployment_id']}"
    )
    print(f"A: #{release_a['deployment_id']} - {release_a['release_title']} ({release_a['target_ref']})")
    print(f"B: #{release_b['deployment_id']} - {release_b['release_title']} ({release_b['target_ref']})")

    _print_unique_diff_section("Only in A", comparison.only_in_a)
    _print_unique_diff_section("Only in B", comparison.only_in_b)

    print(f"\n{bold(f'Changed in Both ({len(comparison.changed_in_both)}):')}")
    if comparison.changed_in_both:
        rows = [
            [
                entry["metadata_type"],
                entry["member_name"],
                f"{entry['change_type_a']} (del={entry['destructive_a']})",
                f"{entry['change_type_b']} (del={entry['destructive_b']})",
            ]
            for entry in comparison.changed_in_both
        ]
        print(format_table(["Type", "Member", "Release A", "Release B"], rows))
    else:
        print("  (none)")

    print(f"\nUnchanged in Both: {len(comparison.unchanged_in_both)}")


def format_releases_table(rows: Sequence[dict[str, object]]) -> str:
    table_rows = [
        [
            row["deployment_id"],
            row["repo_name"],
            row["release_title"],
            f"{row['base_ref']}..{row['target_ref']}",
            row["risk_level"],
            row["status"],
            row["target_env"] or "-",
            f"{row['active_count']}/{row['destructive_count']}",
        ]
        for row in rows
    ]
    return format_table(
        ["ID", "Repo", "Title", "Refs", "Risk", "Status", "Env", "Act/Del"],
        table_rows,
    )


def format_tasks_table(tasks: Sequence[dict[str, object]]) -> str:
    rows = [
        [
            task["task_id"],
            task["phase"],
            "DONE" if task["is_completed"] else "OPEN",
            task["completed_at"] or "-",
            task["description"],
        ]
        for task in tasks
    ]
    return format_table(["ID", "Phase", "State", "Completed At", "Description"], rows)


def prompt_toggle_component_exclusions(
    bundle: DeploymentBundle,
    prompt_label: str = "Numbers to toggle (blank to skip)",
) -> bool:
    items = [
        item for item in bundle.manifest.all_items if item.metadata_type != METADATA_UNSUPPORTED
    ]
    if not items:
        return False
    for index, item in enumerate(items, start=1):
        kind = "DELETE" if item.is_destructive else "ACTIVE"
        state = "IN" if item.is_included else "OUT"
        print(f"  {index:>3}. [{state}] [{kind}] {item.metadata_type}: {item.member_name}")
    raw = prompt_text(prompt_label, default="")
    if not raw:
        return False
    toggled = False
    for token in raw.split(","):
        token = token.strip()
        if not token.isdigit():
            continue
        position = int(token)
        if 1 <= position <= len(items):
            target = items[position - 1]
            bundle.manifest.set_included(target.dedup_key, not target.is_included)
            toggled = True
    return toggled
