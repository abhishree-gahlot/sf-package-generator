"""SQLite schema definition for the sfpkg database.

Matches the 4 normalized tables specified in the architecture:
repositories, deployments, deployment_items, checklist_tasks.
"""

from __future__ import annotations

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS repositories (
    repo_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    local_path TEXT NOT NULL UNIQUE,
    default_base_branch TEXT NOT NULL DEFAULT 'main',
    default_api_version TEXT NOT NULL DEFAULT '61.0',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS deployments (
    deployment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL,
    release_title TEXT NOT NULL,
    base_ref TEXT NOT NULL,
    target_ref TEXT NOT NULL,
    base_commit TEXT NOT NULL,
    target_commit TEXT NOT NULL,
    api_version TEXT NOT NULL,
    risk_level TEXT NOT NULL DEFAULT 'LOW' CHECK(risk_level IN ('LOW', 'MEDIUM', 'HIGH')),
    status TEXT NOT NULL DEFAULT 'GENERATED' CHECK(status IN ('GENERATED', 'DEPLOYED')),
    target_env TEXT NULL,
    deployed_at TEXT NULL,
    package_xml TEXT NULL,
    destructive_xml TEXT NULL,
    checklist_md TEXT NULL,
    ai_summary TEXT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (repo_id) REFERENCES repositories(repo_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS deployment_items (
    item_id INTEGER PRIMARY KEY AUTOINCREMENT,
    deployment_id INTEGER NOT NULL,
    metadata_type TEXT NOT NULL,
    member_name TEXT NOT NULL,
    change_type TEXT NOT NULL CHECK(change_type IN ('A', 'M', 'D', 'R')),
    source_path TEXT NOT NULL,
    is_destructive INTEGER NOT NULL DEFAULT 0 CHECK(is_destructive IN (0, 1)),
    is_included INTEGER NOT NULL DEFAULT 1 CHECK(is_included IN (0, 1)),
    UNIQUE(deployment_id, metadata_type, member_name, is_destructive),
    FOREIGN KEY (deployment_id) REFERENCES deployments(deployment_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_items_deployment
    ON deployment_items(deployment_id);

CREATE INDEX IF NOT EXISTS idx_items_component
    ON deployment_items(metadata_type, member_name);

CREATE TABLE IF NOT EXISTS checklist_tasks (
    task_id INTEGER PRIMARY KEY AUTOINCREMENT,
    deployment_id INTEGER NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('PRE_DEPLOY', 'POST_DEPLOY')),
    description TEXT NOT NULL,
    is_completed INTEGER NOT NULL DEFAULT 0 CHECK(is_completed IN (0, 1)),
    completed_at TEXT NULL,
    FOREIGN KEY (deployment_id) REFERENCES deployments(deployment_id) ON DELETE CASCADE
);
"""
