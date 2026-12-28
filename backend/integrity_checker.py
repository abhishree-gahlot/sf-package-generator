from __future__ import annotations

from typing import Callable, Sequence

from backend.constants import SIMPLE_COMPANION_FOLDERS
from backend.metadata_resolvers import extract_sfdx_relative_path, normalize_posix_path
from backend.models import GitChange, IntegrityWarning


_BUNDLE_DESCRIPTORS: dict[str, tuple[str, str, str]] = {
    "lwc": (".js-meta.xml", "MISSING_LWC_META", "LWC"),
    "aura": (".cmp", "MISSING_AURA_CMP", "Aura"),
}


class IntegrityChecker:

    def __init__(self, file_exists: Callable[[str], bool]) -> None:
        self._file_exists = file_exists

    def check_changes(
        self,
        changes: Sequence[GitChange],
        package_directories: Sequence[str],
    ) -> list[IntegrityWarning]:
        warnings: list[IntegrityWarning] = []
        seen_keys: set[tuple[str, str]] = set()
        checked_bundles: set[tuple[str, str, str]] = set()

        for change in changes:
            if change.status == "D":
                continue

            normalized_path = normalize_posix_path(change.path)
            package_prefix, sfdx_relative_path = extract_sfdx_relative_path(
                normalized_path, package_directories
            )
            if package_prefix is None or sfdx_relative_path is None:
                continue

            parts = sfdx_relative_path.split("/")
            if len(parts) < 2:
                continue

            folder = parts[0]
            if folder in SIMPLE_COMPANION_FOLDERS and len(parts) == 2:
                self._check_simple_companion(
                    warnings, seen_keys, package_prefix, folder, parts[1], normalized_path
                )
            elif folder in _BUNDLE_DESCRIPTORS and len(parts) >= 3:
                self._check_bundle_descriptor(
                    warnings, seen_keys, checked_bundles, package_prefix, folder, parts[1]
                )

        return warnings

    @staticmethod
    def _add_warning(
        warnings: list[IntegrityWarning],
        seen_keys: set[tuple[str, str]],
        code: str,
        target_path: str,
        warning_path: str,
        message: str,
    ) -> None:
        key = (code, target_path)
        if key not in seen_keys:
            seen_keys.add(key)
            warnings.append(IntegrityWarning(code=code, path=warning_path, message=message))

    def _check_simple_companion(
        self,
        warnings: list[IntegrityWarning],
        seen_keys: set[tuple[str, str]],
        package_prefix: str,
        folder: str,
        filename: str,
        normalized_path: str,
    ) -> None:
        extension = SIMPLE_COMPANION_FOLDERS[folder]
        if filename.endswith(extension) and not filename.endswith(f"{extension}-meta.xml"):
            meta_path = f"{package_prefix}/{folder}/{filename}-meta.xml"
            if not self._file_exists(meta_path):
                self._add_warning(
                    warnings,
                    seen_keys,
                    "MISSING_META",
                    meta_path,
                    normalized_path,
                    f"[WARN: Missing companion meta file '{meta_path}']",
                )
        elif filename.endswith(f"{extension}-meta.xml"):
            code_filename = filename[: -len("-meta.xml")]
            code_path = f"{package_prefix}/{folder}/{code_filename}"
            if not self._file_exists(code_path):
                self._add_warning(
                    warnings,
                    seen_keys,
                    "MISSING_SOURCE",
                    code_path,
                    normalized_path,
                    f"[WARN: Missing companion source file '{code_path}']",
                )

    def _check_bundle_descriptor(
        self,
        warnings: list[IntegrityWarning],
        seen_keys: set[tuple[str, str]],
        checked_bundles: set[tuple[str, str, str]],
        pkg_prefix: str,
        folder: str,
        bundle_name: str,
    ) -> None:
        bundle_key = (pkg_prefix, folder, bundle_name)
        if bundle_key in checked_bundles:
            return
        checked_bundles.add(bundle_key)

        descriptor_ext, code, label = _BUNDLE_DESCRIPTORS[folder]
        descriptor = f"{pkg_prefix}/{folder}/{bundle_name}/{bundle_name}{descriptor_ext}"
        if not self._file_exists(descriptor):
            self._add_warning(
                warnings,
                seen_keys,
                code,
                descriptor,
                f"{pkg_prefix}/{folder}/{bundle_name}",
                f"[WARN: Missing {label} descriptor '{descriptor}']",
            )
