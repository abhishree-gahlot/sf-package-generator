from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Sequence

from backend.constants import METADATA_UNSUPPORTED
from backend.exceptions import NotFoundError
from backend.models import ReleaseComparison
from database.repository import DeploymentRepository


class HistoryService:

    EXPORT_COLUMNS: tuple[str, ...] = (
        "deployment_id",
        "repo_name",
        "release_title",
        "base_ref",
        "target_ref",
        "base_commit",
        "target_commit",
        "api_version",
        "risk_level",
        "status",
        "target_env",
        "deployed_at",
        "active_count",
        "destructive_count",
        "unsupported_count",
        "open_pre_deploy_tasks",
        "created_at",
    )

    def __init__(self, repository: DeploymentRepository) -> None:
        self._repo = repository

    @staticmethod
    def _index_included_items(
        items: Sequence[dict[str, Any]],
    ) -> dict[tuple[str, str], dict[str, Any]]:
        indexed: dict[tuple[str, str], dict[str, Any]] = {}
        for item in items:
            if item["metadata_type"] == METADATA_UNSUPPORTED or not item["is_included"]:
                continue
            key = (str(item["metadata_type"]), str(item["member_name"]))
            indexed[key] = item
        return indexed

    def compare_releases(self, deployment_id_a: int, deployment_id_b: int) -> ReleaseComparison:
        release_a = self._repo.get_deployment_by_id(deployment_id_a)
        if not release_a:
            raise NotFoundError(f"Release ID {deployment_id_a} not found.")
        release_b = self._repo.get_deployment_by_id(deployment_id_b)
        if not release_b:
            raise NotFoundError(f"Release ID {deployment_id_b} not found.")

        items_a = self._index_included_items(self._repo.get_deployment_items(deployment_id_a))
        items_b = self._index_included_items(self._repo.get_deployment_items(deployment_id_b))

        only_in_a: list[dict[str, object]] = []
        only_in_b: list[dict[str, object]] = []
        changed_in_both: list[dict[str, object]] = []
        unchanged_in_both: list[dict[str, object]] = []

        all_keys = sorted(set(items_a.keys()) | set(items_b.keys()))
        for metadata_type, member_name in all_keys:
            item_a = items_a.get((metadata_type, member_name))
            item_b = items_b.get((metadata_type, member_name))
            if item_a and not item_b:
                only_in_a.append(
                    {
                        "metadata_type": metadata_type,
                        "member_name": member_name,
                        "change_type": item_a["change_type"],
                        "is_destructive": bool(item_a["is_destructive"]),
                    }
                )
            elif item_b and not item_a:
                only_in_b.append(
                    {
                        "metadata_type": metadata_type,
                        "member_name": member_name,
                        "change_type": item_b["change_type"],
                        "is_destructive": bool(item_b["is_destructive"]),
                    }
                )
            elif item_a and item_b:
                signature_a = (
                    item_a["change_type"],
                    bool(item_a["is_destructive"]),
                    item_a["source_path"],
                )
                signature_b = (
                    item_b["change_type"],
                    bool(item_b["is_destructive"]),
                    item_b["source_path"],
                )
                entry = {
                    "metadata_type": metadata_type,
                    "member_name": member_name,
                    "change_type_a": item_a["change_type"],
                    "destructive_a": bool(item_a["is_destructive"]),
                    "change_type_b": item_b["change_type"],
                    "destructive_b": bool(item_b["is_destructive"]),
                }
                if signature_a != signature_b:
                    changed_in_both.append(entry)
                else:
                    unchanged_in_both.append(entry)

        return ReleaseComparison(
            release_a=release_a,
            release_b=release_b,
            only_in_a=only_in_a,
            only_in_b=only_in_b,
            changed_in_both=changed_in_both,
            unchanged_in_both=unchanged_in_both,
        )

    def format_csv(self, deployments: Sequence[dict[str, Any]]) -> str:
        buffer = io.StringIO()
        writer = csv.DictWriter(
            buffer,
            fieldnames=self.EXPORT_COLUMNS,
            extrasaction="ignore",
            lineterminator="\n",
        )
        writer.writeheader()
        for row in deployments:
            writer.writerow({col: row.get(col, "") for col in self.EXPORT_COLUMNS})
        return buffer.getvalue()

    def format_json(self, deployments: Sequence[dict[str, Any]]) -> str:
        payload = [
            {col: row.get(col) for col in self.EXPORT_COLUMNS}
            for row in deployments
        ]
        return json.dumps(payload, indent=2) + "\n"

    def export_history(
        self,
        output_path: str | Path,
        fmt: str,
        *,
        repo_id: int | None = None,
        branch: str | None = None,
        title_or_ticket: str | None = None,
        component: str | None = None,
        status: str | None = None,
        risk_level: str | None = None,
    ) -> tuple[Path, int]:
        rows = self._repo.search_deployments(
            repo_id=repo_id,
            branch=branch,
            title_or_ticket=title_or_ticket,
            component=component,
            status=status,
            risk_level=risk_level,
        )
        fmt_lower = fmt.strip().lower()
        if fmt_lower == "csv":
            content = self.format_csv(rows)
        elif fmt_lower == "json":
            content = self.format_json(rows)
        else:
            raise ValueError(f"Unsupported export format '{fmt}'. Use 'csv' or 'json'.")

        target = Path(output_path).expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target, len(rows)
