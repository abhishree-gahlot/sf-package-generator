from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from backend.ai_service import is_ai_disabled
from backend.constants import ENV_GEMINI_API_KEY
from backend.models import DoctorCheck
from backend.repo_manager import read_sfdx_project
from database.connection import resolve_db_path


def _check_python_version() -> DoctorCheck:
    python_version = (
        f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    if sys.version_info >= (3, 10):
        return DoctorCheck("Python version", "OK", f"Python {python_version}")
    return DoctorCheck(
        "Python version", "FAIL", f"Python {python_version} (requires 3.10+)"
    )


def _check_git_cli() -> DoctorCheck:
    git_executable = shutil.which("git")
    if not git_executable:
        return DoctorCheck("Git CLI", "FAIL", "git executable not found in PATH")
    try:
        result = subprocess.run(
            ["git", "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
            timeout=5,
        )
        detail = result.stdout.strip() or git_executable
        return DoctorCheck("Git CLI", "OK", detail)
    except (OSError, subprocess.SubprocessError) as error:
        return DoctorCheck("Git CLI", "FAIL", f"Found but failed: {error}")


def _check_sf_cli() -> DoctorCheck:
    sf_executable = shutil.which("sf")
    if sf_executable:
        return DoctorCheck("Salesforce CLI (sf)", "OK", f"Found at {sf_executable}")
    return DoctorCheck(
        "Salesforce CLI (sf)",
        "WARN",
        "Optional: `sf` not found in PATH (needed only to run generated deploy command)",
    )


def _check_database(db_path: str | Path | None) -> DoctorCheck:
    resolved_db = resolve_db_path(db_path)
    try:
        resolved_db.parent.mkdir(parents=True, exist_ok=True)
        if os.access(str(resolved_db.parent), os.W_OK):
            exists_note = (
                "exists" if resolved_db.exists() else "will be created on first run"
            )
            return DoctorCheck("SQLite database", "OK", f"{resolved_db} ({exists_note})")
        return DoctorCheck(
            "SQLite database",
            "FAIL",
            f"Directory not writable: {resolved_db.parent}",
        )
    except OSError as error:
        return DoctorCheck("SQLite database", "FAIL", f"{resolved_db}: {error}")


def _check_sfdx_project(work_dir: Path) -> DoctorCheck:
    sfdx_file = work_dir / "sfdx-project.json"
    if not sfdx_file.is_file():
        return DoctorCheck(
            "Current directory SFDX",
            "WARN",
            f"No sfdx-project.json in {work_dir} (pass --repo or choose a saved repo)",
        )
    api_version, package_dirs, warnings = read_sfdx_project(work_dir)
    status = "WARN" if warnings else "OK"
    detail = f"API {api_version or 'default'}, packageDirectories={list(package_dirs)}"
    if warnings:
        detail = f"{detail} ({warnings[0]})"
    return DoctorCheck("Current directory SFDX", status, detail)


def _check_ai_configuration() -> DoctorCheck:
    if is_ai_disabled():
        return DoctorCheck(
            "AI summary",
            "OK",
            "Disabled via SFPKG_AI_DISABLED (using LocalFallbackAdapter)",
        )
    if os.environ.get(ENV_GEMINI_API_KEY, "").strip():
        return DoctorCheck(
            "AI summary",
            "OK",
            "GEMINI_API_KEY configured (GeminiRestAdapter with offline fallback)",
        )
    return DoctorCheck(
        "AI summary",
        "OK",
        "No GEMINI_API_KEY set (offline LocalFallbackAdapter active)",
    )


def run_doctor(
    db_path: str | Path | None = None,
    cwd: Path | None = None,
) -> list[DoctorCheck]:
    work_dir = (cwd or Path.cwd()).resolve()
    return [
        _check_python_version(),
        _check_git_cli(),
        _check_sf_cli(),
        _check_database(db_path),
        _check_sfdx_project(work_dir),
        _check_ai_configuration(),
    ]
