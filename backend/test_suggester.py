from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Callable, Sequence

from backend.constants import APEX_TEST_TARGET_TYPES
from backend.models import DeploymentItem, TestSuggestion

_IS_TEST_ANNOTATION = re.compile(r"@isTest\b", re.IGNORECASE)


class ApexTestSuggester:

    def __init__(
        self,
        list_files: Callable[[str], list[str]],
        read_file: Callable[[str], str | None],
    ) -> None:
        self._list_files = list_files
        self._read_file = read_file

    def suggest(
        self,
        active_items: Sequence[DeploymentItem],
        package_directories: Sequence[str],
    ) -> TestSuggestion:
        apex_items = [
            item for item in active_items if item.metadata_type in APEX_TEST_TARGET_TYPES
        ]
        if not apex_items:
            return TestSuggestion(test_level=None, apex_changed=False)

        class_paths = self._discover_apex_class_paths(package_directories)
        class_map: dict[str, str] = {
            PurePosixPath(path).stem: path for path in class_paths
        }
        class_lower_map: dict[str, str] = {
            name.lower(): name for name in class_map
        }

        matched_tests: set[str] = set()
        unmatched_targets: list[str] = []
        content_cache: dict[str, str] = {}

        def get_content(class_name: str) -> str:
            if class_name not in content_cache:
                path = class_map.get(class_name)
                content_cache[class_name] = (self._read_file(path) or "") if path else ""
            return content_cache[class_name]

        for item in apex_items:
            target_name = item.member_name

            if (
                item.metadata_type == "ApexClass"
                and self._is_test_class(target_name, get_content)
            ):
                matched_tests.add(target_name)
                continue

            found_for_item: set[str] = set()
            for candidate in (f"{target_name}Test", f"Test{target_name}"):
                canonical = class_lower_map.get(candidate.lower())
                if canonical:
                    found_for_item.add(canonical)

            if found_for_item:
                matched_tests.update(found_for_item)
            else:
                unmatched_targets.append(target_name)

        if unmatched_targets:
            test_class_names = [
                name
                for name in sorted(class_map.keys())
                if self._is_test_class(name, get_content)
            ]
            still_untested: list[str] = []
            for target_name in unmatched_targets:
                pattern = re.compile(rf"\b{re.escape(target_name)}\b")
                ref_hits = [
                    test_name
                    for test_name in test_class_names
                    if test_name != target_name and pattern.search(get_content(test_name))
                ]
                if ref_hits:
                    matched_tests.update(ref_hits)
                else:
                    still_untested.append(target_name)
        else:
            still_untested = []

        if matched_tests and not still_untested:
            return TestSuggestion(
                test_level="RunSpecifiedTests",
                test_classes=tuple(sorted(matched_tests)),
                apex_changed=True,
                warnings=(),
                untested_classes=(),
            )

        if matched_tests and still_untested:
            warning = (
                f"No matching test class found for: {', '.join(sorted(still_untested))}. "
                "Falling back to RunLocalTests for safe coverage."
            )
            return TestSuggestion(
                test_level="RunLocalTests",
                test_classes=tuple(sorted(matched_tests)),
                apex_changed=True,
                warnings=(warning,),
                untested_classes=tuple(sorted(still_untested)),
            )

        warning = (
            f"No matching test classes found for changed Apex ({', '.join(sorted(still_untested))}). "
            "Using RunLocalTests."
        )
        return TestSuggestion(
            test_level="RunLocalTests",
            test_classes=(),
            apex_changed=True,
            warnings=(warning,),
            untested_classes=tuple(sorted(still_untested)),
        )

    def _discover_apex_class_paths(self, package_directories: Sequence[str]) -> list[str]:
        discovered: dict[str, str] = {}
        for package_dir in package_directories:
            for file_path in self._list_files(package_dir):
                normalized_path = file_path.replace("\\", "/")
                if "/classes/" in f"/{normalized_path}" and normalized_path.endswith(".cls"):
                    stem = PurePosixPath(normalized_path).stem
                    discovered.setdefault(stem, normalized_path)
        return list(discovered.values())

    @staticmethod
    def _is_test_class(class_name: str, get_content: Callable[[str], str]) -> bool:
        content = get_content(class_name)
        if content and _IS_TEST_ANNOTATION.search(content):
            return True
        if not content:
            lower = class_name.lower()
            return lower.endswith("test") or lower.startswith("test")
        return False
