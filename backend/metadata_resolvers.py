from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Sequence

from backend.constants import (
    IGNORED_FILENAMES,
    METADATA_IGNORED,
    METADATA_RESOLVED,
    METADATA_UNSUPPORTED,
)
from backend.interfaces import MetadataResolver
from backend.models import ResolvedMetadata


def normalize_posix_path(path: str) -> str:
    cleaned = path.replace("\\", "/").strip()
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned.lstrip("/")


def extract_sfdx_relative_path(
    repo_relative_path: str,
    package_directories: Sequence[str],
) -> tuple[str | None, str | None]:
    normalized_path = normalize_posix_path(repo_relative_path)
    if not normalized_path:
        return None, None

    sorted_dirs = sorted(
        (
            normalize_posix_path(package_dir).rstrip("/")
            for package_dir in package_directories
            if package_dir.strip()
        ),
        key=len,
        reverse=True,
    )

    for package_dir in sorted_dirs:
        prefix = f"{package_dir}/"
        if not normalized_path.startswith(prefix):
            continue

        remainder = normalized_path[len(prefix):]
        if PurePosixPath(remainder).name.lower() in IGNORED_FILENAMES and "/" not in remainder:
            return None, None

        if remainder.startswith("main/default/"):
            return f"{package_dir}/main/default", remainder[len("main/default/"):]
        return package_dir, remainder

    return None, None


def is_ignored_repo_file(repo_relative_path: str) -> bool:
    norm = normalize_posix_path(repo_relative_path)
    if not norm:
        return True
    name_lower = PurePosixPath(norm).name.lower()
    if name_lower in IGNORED_FILENAMES:
        return True
    parts = norm.split("/")
    if any(part.startswith(".") for part in parts):
        return True
    return False


class SimpleFileResolver(MetadataResolver):

    SIMPLE_MAPPINGS: tuple[tuple[str, tuple[str, ...], str, str | None], ...] = (
        ("classes", (".cls-meta.xml", ".cls"), "ApexClass", None),
        ("triggers", (".trigger-meta.xml", ".trigger"), "ApexTrigger", None),
        ("pages", (".page-meta.xml", ".page"), "ApexPage", None),
        ("flows", (".flow-meta.xml",), "Flow", None),
        ("permissionsets", (".permissionset-meta.xml",), "PermissionSet", None),
        ("profiles", (".profile-meta.xml",), "Profile", None),
        ("labels", (".labels-meta.xml",), "CustomLabels", "CustomLabels"),
        ("layouts", (".layout-meta.xml",), "Layout", None),
        ("flexipages", (".flexipage-meta.xml",), "FlexiPage", None),
    )

    _CUSTOM_OBJECT_PATTERN = re.compile(
        r"^objects/([^/]+)/([^/]+)\.object-meta\.xml$"
    )

    def resolve(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        norm = normalize_posix_path(sfdx_relative_path)
        parts = norm.split("/")
        if len(parts) < 2:
            return None

        obj_match = self._CUSTOM_OBJECT_PATTERN.match(norm)
        if obj_match:
            folder_obj, file_obj = obj_match.group(1), obj_match.group(2)
            if folder_obj == file_obj:
                return ResolvedMetadata("CustomObject", folder_obj)
            return None

        if len(parts) != 2:
            return None

        folder, filename = parts[0], parts[1]
        for target_folder, suffixes, metadata_type, fixed_member in self.SIMPLE_MAPPINGS:
            if folder != target_folder:
                continue
            for suffix in suffixes:
                if filename.endswith(suffix):
                    if metadata_type == "CustomLabels":
                        if filename != "CustomLabels.labels-meta.xml":
                            return None
                        return ResolvedMetadata(metadata_type, fixed_member or "CustomLabels")
                    member = filename[: -len(suffix)]
                    if not member:
                        return None
                    return ResolvedMetadata(metadata_type, member)

        return None


class BundleResolver(MetadataResolver):

    BUNDLE_FOLDERS: dict[str, str] = {
        "lwc": "LightningComponentBundle",
        "aura": "AuraDefinitionBundle",
        "staticresources": "StaticResource",
    }

    _STATIC_SINGLE_SUFFIXES: tuple[str, ...] = (".resource-meta.xml", ".resource")

    def resolve(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        norm = normalize_posix_path(sfdx_relative_path)
        parts = norm.split("/")
        if len(parts) < 2:
            return None

        folder = parts[0]
        metadata_type = self.BUNDLE_FOLDERS.get(folder)
        if metadata_type is None:
            return None

        if folder == "staticresources" and len(parts) == 2:
            filename = parts[1]
            for suffix in self._STATIC_SINGLE_SUFFIXES:
                if filename.endswith(suffix):
                    member = filename[: -len(suffix)]
                    return ResolvedMetadata(metadata_type, member) if member else None
            return None

        if len(parts) >= 3:
            bundle_name = parts[1].strip()
            if not bundle_name or bundle_name.startswith("."):
                return None
            return ResolvedMetadata(metadata_type, bundle_name)

        return None


class FolderItemResolver(MetadataResolver):

    FOLDER_MAPPINGS: tuple[tuple[str, str, str], ...] = (
        ("reports", ".report-meta.xml", "Report"),
        ("dashboards", ".dashboard-meta.xml", "Dashboard"),
    )

    def resolve(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        norm = normalize_posix_path(sfdx_relative_path)
        parts = norm.split("/")
        if len(parts) < 3:
            return None

        root_folder = parts[0]
        for target_root, suffix, metadata_type in self.FOLDER_MAPPINGS:
            if root_folder != target_root:
                continue
            rel_inside = "/".join(parts[1:])
            if rel_inside.endswith(suffix):
                member = rel_inside[: -len(suffix)]
                if member and not member.endswith("/"):
                    return ResolvedMetadata(metadata_type, member)
        return None


class ObjectChildResolver(MetadataResolver):

    CHILD_MAPPINGS: dict[str, tuple[str, str]] = {
        "fields": (".field-meta.xml", "CustomField"),
        "validationRules": (".validationRule-meta.xml", "ValidationRule"),
        "listViews": (".listView-meta.xml", "ListView"),
        "recordTypes": (".recordType-meta.xml", "RecordType"),
    }

    def resolve(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        norm = normalize_posix_path(sfdx_relative_path)
        parts = norm.split("/")
        if len(parts) != 4 or parts[0] != "objects":
            return None

        object_name, child_folder, filename = parts[1], parts[2], parts[3]
        mapping = self.CHILD_MAPPINGS.get(child_folder)
        if mapping is None:
            return None

        suffix, metadata_type = mapping
        if not filename.endswith(suffix):
            return None

        child_name = filename[: -len(suffix)]
        if not object_name or not child_name:
            return None
        return ResolvedMetadata(metadata_type, f"{object_name}.{child_name}")


def build_default_resolvers() -> tuple[MetadataResolver, ...]:
    return (
        ObjectChildResolver(),
        FolderItemResolver(),
        BundleResolver(),
        SimpleFileResolver(),
    )


class ResolverChain:

    def __init__(self, resolvers: Sequence[MetadataResolver] | None = None) -> None:
        self.resolvers: tuple[MetadataResolver, ...] = (
            tuple(resolvers) if resolvers is not None else build_default_resolvers()
        )

    def resolve_sfdx_path(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        for resolver in self.resolvers:
            result = resolver.resolve(sfdx_relative_path)
            if result is not None:
                return result
        return None

    def classify_repo_path(
        self,
        repo_relative_path: str,
        package_directories: Sequence[str],
    ) -> tuple[str, ResolvedMetadata | None, str | None, str | None]:
        normalized_path = normalize_posix_path(repo_relative_path)
        package_prefix, sfdx_relative_path = extract_sfdx_relative_path(
            normalized_path, package_directories
        )
        if package_prefix is None or sfdx_relative_path is None:
            return METADATA_IGNORED, None, None, None

        filename = PurePosixPath(sfdx_relative_path).name.lower()
        if filename in IGNORED_FILENAMES and not sfdx_relative_path.startswith(
            ("lwc/", "aura/", "staticresources/")
        ):
            return METADATA_IGNORED, None, package_prefix, sfdx_relative_path

        resolved = self.resolve_sfdx_path(sfdx_relative_path)
        if resolved is not None:
            return METADATA_RESOLVED, resolved, package_prefix, sfdx_relative_path

        if filename.startswith("."):
            return METADATA_IGNORED, None, package_prefix, sfdx_relative_path

        return METADATA_UNSUPPORTED, None, package_prefix, sfdx_relative_path
