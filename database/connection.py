"""SQLite connection management and atomic transaction helper."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from database.schema import SCHEMA_SQL

DEFAULT_DB_PATH: Path = Path.home() / ".sfpkg" / "sfpkg.db"


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """Resolve the database path from explicit argument, env var, or default."""
    if db_path is not None:
        return Path(db_path).expanduser().resolve()
    env_path = os.environ.get("SFPKG_DB_PATH")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return DEFAULT_DB_PATH


class DatabaseManager:
    """Manages SQLite database initialization, connections, and transactions."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path: Path = resolve_db_path(db_path)

    def ensure_initialized(self) -> Path:
        """Create parent directories and initialize schema if missing."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
        return self.db_path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a SQLite connection with foreign keys and Row factory enabled."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection wrapped in an explicit atomic transaction.

        Uses `isolation_level=None` (manual transaction mode) so explicit
        BEGIN / COMMIT / ROLLBACK behave identically across all Python 3.10+ versions.
        """
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("BEGIN;")
        try:
            yield conn
            conn.execute("COMMIT;")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK;")
            raise
        finally:
            conn.close()
