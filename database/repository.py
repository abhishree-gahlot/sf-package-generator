"""Repository pattern implementation for all sfpkg SQLite operations."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any, Sequence

from database.connection import DatabaseManager


def _utc_now_iso() -> str:
    """Return current UTC timestamp formatted for SQLite storage."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class DeploymentRepository:
    """Encapsulates all SQL queries across the four sfpkg tables."""

    def __init__(self, db_manager: DatabaseManager) -> None:
        self._db = db_manager
        self._db.ensure_initialized()

    # ------------------------------------------------------------------
    # Repository CRUD (repositories table)
    # ------------------------------------------------------------------

    def add_repository(
        self,
        name: str,
        local_path: str,
        default_base_branch: str = "main",
        default_api_version: str = "61.0",
    ) -> dict[str, Any]:
        """Insert a new saved repository and return the stored record."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO repositories
                    (name, local_path, default_base_branch, default_api_version)
                VALUES (?, ?, ?, ?)
                """,
                (name.strip(), local_path, default_base_branch.strip(), default_api_version.strip()),
            )
            row_id = cursor.lastrowid
            row = conn.execute(
                "SELECT * FROM repositories WHERE repo_id = ?",
                (row_id,),
            ).fetchone()
        return dict(row)

    def get_repository_by_id(self, repo_id: int) -> dict[str, Any] | None:
        """Fetch a repository by primary key."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM repositories WHERE repo_id = ?",
                (repo_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_repository_by_path(self, local_path: str) -> dict[str, Any] | None:
        """Fetch a repository by normalized local path."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM repositories WHERE local_path = ?",
                (local_path,),
            ).fetchone()
        return dict(row) if row else None

    def get_repository_by_name(self, name: str) -> dict[str, Any] | None:
        """Fetch a repository by exact name (case-insensitive)."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM repositories WHERE LOWER(name) = LOWER(?)",
                (name.strip(),),
            ).fetchone()
        return dict(row) if row else None

    def list_repositories(self) -> list[dict[str, Any]]:
        """List all saved repositories ordered by name."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM repositories ORDER BY LOWER(name), repo_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def update_repository(
        self,
        repo_id: int,
        *,
        name: str | None = None,
        local_path: str | None = None,
        default_base_branch: str | None = None,
        default_api_version: str | None = None,
    ) -> dict[str, Any] | None:
        """Update specified fields on a saved repository."""
        updates: list[str] = []
        params: list[Any] = []
        if name is not None:
            updates.append("name = ?")
            params.append(name.strip())
        if local_path is not None:
            updates.append("local_path = ?")
            params.append(local_path)
        if default_base_branch is not None:
            updates.append("default_base_branch = ?")
            params.append(default_base_branch.strip())
        if default_api_version is not None:
            updates.append("default_api_version = ?")
            params.append(default_api_version.strip())

        if not updates:
            return self.get_repository_by_id(repo_id)

        params.append(repo_id)
        with self._db.transaction() as conn:
            cursor = conn.execute(
                f"UPDATE repositories SET {', '.join(updates)} WHERE repo_id = ?",
                tuple(params),
            )
            if cursor.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM repositories WHERE repo_id = ?",
                (repo_id,),
            ).fetchone()
        return dict(row) if row else None

    def delete_repository(self, repo_id: int) -> bool:
        """Delete a repository (cascading to its deployments, items, and tasks)."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM repositories WHERE repo_id = ?",
                (repo_id,),
            )
            return cursor.rowcount > 0

    # ------------------------------------------------------------------
    # Atomic Deployment Persistence (deployments, items, tasks)
    # ------------------------------------------------------------------

    def save_deployment_atomic(
        self,
        deployment_data: dict[str, Any],
        items: Sequence[dict[str, Any]],
        tasks: Sequence[dict[str, Any]],
    ) -> int:
        """Save a deployment, its items, and checklist tasks in one transaction.

        Rolls back the entire write if any insert or constraint check fails.
        """
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO deployments (
                    repo_id,
                    release_title,
                    base_ref,
                    target_ref,
                    base_commit,
                    target_commit,
                    api_version,
                    risk_level,
                    status,
                    target_env,
                    deployed_at,
                    package_xml,
                    destructive_xml,
                    checklist_md,
                    ai_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    deployment_data["repo_id"],
                    deployment_data["release_title"],
                    deployment_data["base_ref"],
                    deployment_data["target_ref"],
                    deployment_data["base_commit"],
                    deployment_data["target_commit"],
                    deployment_data["api_version"],
                    deployment_data.get("risk_level", "LOW"),
                    deployment_data.get("status", "GENERATED"),
                    deployment_data.get("target_env"),
                    deployment_data.get("deployed_at"),
                    deployment_data.get("package_xml"),
                    deployment_data.get("destructive_xml"),
                    deployment_data.get("checklist_md"),
                    deployment_data.get("ai_summary"),
                ),
            )
            deployment_id = int(cursor.lastrowid)

            if items:
                conn.executemany(
                    """
                    INSERT INTO deployment_items (
                        deployment_id,
                        metadata_type,
                        member_name,
                        change_type,
                        source_path,
                        is_destructive,
                        is_included
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            deployment_id,
                            item["metadata_type"],
                            item["member_name"],
                            item["change_type"],
                            item["source_path"],
                            int(bool(item.get("is_destructive", 0))),
                            int(bool(item.get("is_included", 1))),
                        )
                        for item in items
                    ],
                )

            if tasks:
                conn.executemany(
                    """
                    INSERT INTO checklist_tasks (
                        deployment_id,
                        phase,
                        description,
                        is_completed,
                        completed_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            deployment_id,
                            task["phase"],
                            task["description"],
                            int(bool(task.get("is_completed", 0))),
                            task.get("completed_at"),
                        )
                        for task in tasks
                    ],
                )

        return deployment_id

    def get_deployment_by_id(self, deployment_id: int) -> dict[str, Any] | None:
        """Fetch a single deployment joined with repository name and item counts."""
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    d.*,
                    r.name AS repo_name,
                    r.local_path AS repo_path,
                    (SELECT COUNT(*) FROM deployment_items i
                     WHERE i.deployment_id = d.deployment_id AND i.is_included = 1 AND i.is_destructive = 0) AS active_count,
                    (SELECT COUNT(*) FROM deployment_items i
                     WHERE i.deployment_id = d.deployment_id AND i.is_included = 1 AND i.is_destructive = 1) AS destructive_count,
                    (SELECT COUNT(*) FROM deployment_items i
                     WHERE i.deployment_id = d.deployment_id AND i.metadata_type = 'UNSUPPORTED') AS unsupported_count,
                    (SELECT COUNT(*) FROM checklist_tasks t
                     WHERE t.deployment_id = d.deployment_id AND t.phase = 'PRE_DEPLOY' AND t.is_completed = 0) AS open_pre_deploy_tasks
                FROM deployments d
                JOIN repositories r ON r.repo_id = d.repo_id
                WHERE d.deployment_id = ?
                """,
                (deployment_id,),
            ).fetchone()
        return dict(row) if row else None

    def get_deployment_items(self, deployment_id: int) -> list[dict[str, Any]]:
        """Return all deployment items for a given deployment."""
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM deployment_items
                WHERE deployment_id = ?
                ORDER BY is_destructive, metadata_type, member_name
                """,
                (deployment_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def search_deployments(
        self,
        *,
        repo_id: int | None = None,
        branch: str | None = None,
        title_or_ticket: str | None = None,
        component: str | None = None,
        status: str | None = None,
        risk_level: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Search release history with optional filters across repos, refs, titles, and items."""
        clauses: list[str] = []
        params: list[Any] = []

        if repo_id is not None:
            clauses.append("d.repo_id = ?")
            params.append(repo_id)
        if branch:
            like = f"%{branch.strip()}%"
            clauses.append("(d.base_ref LIKE ? OR d.target_ref LIKE ?)")
            params.extend([like, like])
        if title_or_ticket:
            like = f"%{title_or_ticket.strip()}%"
            clauses.append("(d.release_title LIKE ? OR COALESCE(d.checklist_md, '') LIKE ?)")
            params.extend([like, like])
        if component:
            like = f"%{component.strip()}%"
            clauses.append(
                """
                EXISTS (
                    SELECT 1 FROM deployment_items ci
                    WHERE ci.deployment_id = d.deployment_id
                      AND (ci.member_name LIKE ? OR ci.metadata_type LIKE ? OR ci.source_path LIKE ?)
                )
                """
            )
            params.extend([like, like, like])
        if status:
            clauses.append("d.status = ?")
            params.append(status.upper())
        if risk_level:
            clauses.append("d.risk_level = ?")
            params.append(risk_level.upper())

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, limit))

        query = f"""
            SELECT
                d.deployment_id,
                d.repo_id,
                r.name AS repo_name,
                d.release_title,
                d.base_ref,
                d.target_ref,
                d.base_commit,
                d.target_commit,
                d.api_version,
                d.risk_level,
                d.status,
                d.target_env,
                d.deployed_at,
                d.created_at,
                (SELECT COUNT(*) FROM deployment_items i
                 WHERE i.deployment_id = d.deployment_id AND i.is_included = 1 AND i.is_destructive = 0) AS active_count,
                (SELECT COUNT(*) FROM deployment_items i
                 WHERE i.deployment_id = d.deployment_id AND i.is_included = 1 AND i.is_destructive = 1) AS destructive_count,
                (SELECT COUNT(*) FROM deployment_items i
                 WHERE i.deployment_id = d.deployment_id AND i.metadata_type = 'UNSUPPORTED') AS unsupported_count,
                (SELECT COUNT(*) FROM checklist_tasks t
                 WHERE t.deployment_id = d.deployment_id AND t.phase = 'PRE_DEPLOY' AND t.is_completed = 0) AS open_pre_deploy_tasks
            FROM deployments d
            JOIN repositories r ON r.repo_id = d.repo_id
            {where_sql}
            ORDER BY d.deployment_id DESC
            LIMIT ?
        """
        with self._db.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def mark_deployed(
        self,
        deployment_id: int,
        target_env: str,
        deployed_at: str | None = None,
    ) -> dict[str, Any] | None:
        """Transition a deployment to DEPLOYED status for the target environment."""
        timestamp = deployed_at or _utc_now_iso()
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE deployments
                SET status = 'DEPLOYED',
                    target_env = ?,
                    deployed_at = ?
                WHERE deployment_id = ?
                """,
                (target_env.upper().strip(), timestamp, deployment_id),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_deployment_by_id(deployment_id)

    def update_deployment_checklist_md(self, deployment_id: int, checklist_md: str) -> None:
        """Persist updated checklist Markdown content."""
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE deployments SET checklist_md = ? WHERE deployment_id = ?",
                (checklist_md, deployment_id),
            )

    # ------------------------------------------------------------------
    # Checklist Task CRUD (checklist_tasks table)
    # ------------------------------------------------------------------

    def get_tasks_for_deployment(self, deployment_id: int) -> list[dict[str, Any]]:
        """List checklist tasks ordered by phase (PRE_DEPLOY first) and ID."""
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM checklist_tasks
                WHERE deployment_id = ?
                ORDER BY CASE phase WHEN 'PRE_DEPLOY' THEN 0 ELSE 1 END, task_id
                """,
                (deployment_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_task_by_id(self, task_id: int) -> dict[str, Any] | None:
        """Fetch a single checklist task by ID."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM checklist_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return dict(row) if row else None

    def add_task(self, deployment_id: int, phase: str, description: str) -> dict[str, Any]:
        """Add a PRE_DEPLOY or POST_DEPLOY checklist task."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO checklist_tasks (deployment_id, phase, description, is_completed)
                VALUES (?, ?, ?, 0)
                """,
                (deployment_id, phase.upper().strip(), description.strip()),
            )
            task_id = cursor.lastrowid
            row = conn.execute(
                "SELECT * FROM checklist_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return dict(row)

    def update_task(
        self,
        task_id: int,
        *,
        phase: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any] | None:
        """Edit an existing checklist task's phase and/or description."""
        updates: list[str] = []
        params: list[Any] = []
        if phase is not None:
            updates.append("phase = ?")
            params.append(phase.upper().strip())
        if description is not None:
            updates.append("description = ?")
            params.append(description.strip())

        if not updates:
            return self.get_task_by_id(task_id)

        params.append(task_id)
        with self._db.transaction() as conn:
            cursor = conn.execute(
                f"UPDATE checklist_tasks SET {', '.join(updates)} WHERE task_id = ?",
                tuple(params),
            )
            if cursor.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM checklist_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return dict(row) if row else None

    def set_task_completed(self, task_id: int, is_completed: bool) -> dict[str, Any] | None:
        """Mark a checklist task completed (storing timestamp) or pending."""
        completed_at = _utc_now_iso() if is_completed else None
        with self._db.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE checklist_tasks
                SET is_completed = ?,
                    completed_at = ?
                WHERE task_id = ?
                """,
                (1 if is_completed else 0, completed_at, task_id),
            )
            if cursor.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM checklist_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return dict(row) if row else None

    def delete_task(self, task_id: int) -> bool:
        """Delete a checklist task by ID."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM checklist_tasks WHERE task_id = ?",
                (task_id,),
            )
            return cursor.rowcount > 0

    def get_open_pre_deploy_tasks(self, deployment_id: int) -> list[dict[str, Any]]:
        """Return incomplete PRE_DEPLOY tasks for warning before marking deployed."""
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM checklist_tasks
                WHERE deployment_id = ?
                  AND phase = 'PRE_DEPLOY'
                  AND is_completed = 0
                ORDER BY task_id
                """,
                (deployment_id,),
            ).fetchall()
        return [dict(row) for row in rows]
