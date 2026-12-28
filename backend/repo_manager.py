from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.constants import (
    API_VERSION_PATTERN,
    DEFAULT_API_VERSION,
    DEFAULT_BASE_BRANCH,
    DEFAULT_PACKAGE_DIR,
)
from backend.exceptions import NotFoundError, ValidationError
from backend.models import RepoConfig
from database.repository import DeploymentRepository


def normalize_package_dir(raw_path: str) -> str:
    cleaned = raw_path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.strip("/")


def validate_api_version(version: str) -> str:
    cleaned = version.strip()
    if not API_VERSION_PATTERN.match(cleaned):
        raise ValidationError(
            f"Invalid API version '{version}'. Expected format like '61.0' (XX.0)."
        )
    return cleaned


def read_sfdx_project(repo_path: Path) -> tuple[str | None, tuple[str, ...], list[str]]:
    warnings: list[str] = []
    project_file = repo_path / "sfdx-project.json"
    if not project_file.is_file():
        warnings.append(
            "sfdx-project.json not found; using saved/default API version and package directory 'force-app'."
        )
        return None, (DEFAULT_PACKAGE_DIR,), warnings

    try:
        data = json.loads(project_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        warnings.append(
            f"Could not parse sfdx-project.json ({exc}); falling back to defaults."
        )
        return None, (DEFAULT_PACKAGE_DIR,), warnings

    raw_version = data.get("sourceApiVersion")
    api_version: str | None = None
    if raw_version is not None:
        candidate = str(raw_version).strip()
        if API_VERSION_PATTERN.match(candidate):
            api_version = candidate
        else:
            warnings.append(
                f"sfdx-project.json has invalid sourceApiVersion '{candidate}'; using saved default."
            )
    else:
        warnings.append(
            "sourceApiVersion missing from sfdx-project.json; using repo's saved default."
        )

    raw_directories = data.get("packageDirectories")
    parsed_directories: list[str] = []
    if isinstance(raw_directories, list):
        for entry in raw_directories:
            if isinstance(entry, dict) and entry.get("path"):
                normalized_dir = normalize_package_dir(str(entry["path"]))
                if normalized_dir and normalized_dir not in parsed_directories:
                    parsed_directories.append(normalized_dir)
    if not parsed_directories:
        parsed_directories = [DEFAULT_PACKAGE_DIR]
        warnings.append(
            "No packageDirectories entries found in sfdx-project.json; defaulting to 'force-app'."
        )

    return api_version, tuple(parsed_directories), warnings


def validate_salesforce_repo(repo_path: str | Path) -> Path:
    path = Path(repo_path).expanduser().resolve()
    if not path.is_dir():
        raise ValidationError(f"Repository path does not exist or is not a directory: {path}")

    git_marker = path / ".git"
    if not (git_marker.is_dir() or git_marker.is_file()):
        raise ValidationError(f"Not a valid Git repository (missing .git): {path}")

    project_file = path / "sfdx-project.json"
    default_pkg_dir = path / DEFAULT_PACKAGE_DIR
    if not project_file.is_file() and not default_pkg_dir.is_dir():
        raise ValidationError(
            f"Not a valid SFDX repository (missing sfdx-project.json and '{DEFAULT_PACKAGE_DIR}/'): {path}"
        )

    return path


class RepoManager:

    def __init__(self, repository: DeploymentRepository) -> None:
        self._repo = repository

    def list_repositories(self) -> list[dict[str, Any]]:
        return self._repo.list_repositories()

    def add_repository(
        self,
        *,
        local_path: str | Path,
        name: str | None = None,
        default_base_branch: str = DEFAULT_BASE_BRANCH,
        default_api_version: str | None = None,
    ) -> dict[str, Any]:
        resolved_path = validate_salesforce_repo(local_path)
        sfdx_api, _, _ = read_sfdx_project(resolved_path)
        api_version = (
            validate_api_version(default_api_version)
            if default_api_version
            else (sfdx_api or DEFAULT_API_VERSION)
        )
        repo_name = (name or resolved_path.name).strip()
        if not repo_name:
            raise ValidationError("Repository name cannot be empty.")

        existing = self._repo.get_repository_by_path(str(resolved_path))
        if existing:
            raise ValidationError(
                f"Repository path is already saved as '{existing['name']}' (ID {existing['repo_id']})."
            )

        base_branch = default_base_branch.strip() or DEFAULT_BASE_BRANCH
        return self._repo.add_repository(
            name=repo_name,
            local_path=str(resolved_path),
            default_base_branch=base_branch,
            default_api_version=api_version,
        )

    def edit_repository(
        self,
        repo_id: int,
        *,
        name: str | None = None,
        local_path: str | Path | None = None,
        default_base_branch: str | None = None,
        default_api_version: str | None = None,
    ) -> dict[str, Any]:
        existing = self._repo.get_repository_by_id(repo_id)
        if not existing:
            raise NotFoundError(f"Repository ID {repo_id} not found.")

        validated_path: str | None = None
        if local_path is not None:
            validated_path = str(validate_salesforce_repo(local_path))

        validated_api: str | None = None
        if default_api_version is not None:
            validated_api = validate_api_version(default_api_version)

        updated = self._repo.update_repository(
            repo_id,
            name=name,
            local_path=validated_path,
            default_base_branch=default_base_branch,
            default_api_version=validated_api,
        )
        if updated is None:
            raise NotFoundError(f"Repository ID {repo_id} not found.")
        return updated

    def remove_repository(self, repo_id: int) -> None:
        if not self._repo.delete_repository(repo_id):
            raise NotFoundError(f"Repository ID {repo_id} not found.")

    def resolve_repo_config(
        self,
        repo_selector: str | int | None = None,
        *,
        register_if_missing: bool = True,
    ) -> tuple[RepoConfig, list[str]]:
        record: dict[str, Any] | None = None
        if repo_selector is None or str(repo_selector).strip() == "":
            candidate_path = validate_salesforce_repo(Path.cwd())
            record = self._repo.get_repository_by_path(str(candidate_path))
            if record is None and register_if_missing:
                record = self.add_repository(local_path=candidate_path)
            path = candidate_path
        elif isinstance(repo_selector, int) or str(repo_selector).isdigit():
            record = self._repo.get_repository_by_id(int(repo_selector))
            if record is None:
                raise NotFoundError(f"Saved repository ID {repo_selector} not found.")
            path = validate_salesforce_repo(record["local_path"])
        else:
            selector_str = str(repo_selector).strip()
            record = self._repo.get_repository_by_name(selector_str)
            if record is not None:
                path = validate_salesforce_repo(record["local_path"])
            else:
                path = validate_salesforce_repo(selector_str)
                record = self._repo.get_repository_by_path(str(path))
                if record is None and register_if_missing:
                    record = self.add_repository(local_path=path)

        sfdx_api_version, package_dirs, warnings = read_sfdx_project(path)
        config = RepoConfig(
            repo_id=int(record["repo_id"]) if record else None,
            name=record["name"] if record else path.name,
            local_path=path,
            default_base_branch=(
                record["default_base_branch"] if record else DEFAULT_BASE_BRANCH
            ),
            default_api_version=(
                record["default_api_version"] if record else DEFAULT_API_VERSION
            ),
            package_directories=package_dirs,
            sfdx_api_version=sfdx_api_version,
        )
        return config, warnings

    @staticmethod
    def resolve_effective_api_version(
        config: RepoConfig,
        override_version: str | None = None,
    ) -> tuple[str, list[str]]:
        warnings: list[str] = []
        if override_version:
            validated = validate_api_version(override_version)
            if config.sfdx_api_version and validated != config.sfdx_api_version:
                warnings.append(
                    f"Runtime API version '{validated}' overrides sfdx-project.json "
                    f"sourceApiVersion '{config.sfdx_api_version}'."
                )
            return validated, warnings

        if config.sfdx_api_version:
            return config.sfdx_api_version, warnings

        return config.default_api_version, warnings
