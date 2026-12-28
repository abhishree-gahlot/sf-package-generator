from __future__ import annotations

import re

EXIT_SUCCESS = 0
EXIT_ERROR = 1
EXIT_INVALID_REF = 2

DEFAULT_BASE_BRANCH = "main"
DEFAULT_API_VERSION = "61.0"
DEFAULT_PACKAGE_DIR = "force-app"
DEFAULT_OUTPUT_FILES = {
    "package": "package.xml",
    "destructive": "destructiveChanges.xml",
    "checklist": "DEPLOYMENT_CHECKLIST.md",
}

SF_METADATA_XMLNS = "http://soap.sforce.com/2006/04/metadata"

API_VERSION_PATTERN = re.compile(r"^\d{2,3}\.0$")
TICKET_PATTERN = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
BATCHABLE_PATTERN = re.compile(r"\bDatabase\s*\.\s*Batchable\b", re.IGNORECASE)

VALID_TARGET_ENVS = ("QA", "UAT", "PROD")
VALID_TASK_PHASES = ("PRE_DEPLOY", "POST_DEPLOY")

METADATA_RESOLVED = "RESOLVED"
METADATA_IGNORED = "IGNORED"
METADATA_UNSUPPORTED = "UNSUPPORTED"

IGNORED_FILENAMES = frozenset(
    {
        ".gitignore",
        ".gitattributes",
        ".editorconfig",
        ".eslintignore",
        ".eslintrc",
        ".eslintrc.json",
        ".prettierignore",
        ".prettierrc",
        ".prettierrc.json",
        ".forceignore",
        "readme.md",
        "readme.txt",
        "license",
        "license.md",
        "changelog.md",
        "sfdx-project.json",
        "package.json",
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "jest.config.js",
        "jsconfig.json",
        "tsconfig.json",
        "pyproject.toml",
        "requirements.txt",
    }
)

RISK_LOW = "LOW"
RISK_MEDIUM = "MEDIUM"
RISK_HIGH = "HIGH"

HIGH_RISK_CHANGE_TYPES = frozenset({"Profile", "PermissionSet", "ApexTrigger"})
HIGH_RISK_DELETE_TYPES = frozenset({"CustomField", "CustomObject"})

MEDIUM_RISK_TYPES = frozenset(
    {
        "ApexClass",
        "Flow",
        "ValidationRule",
        "LightningComponentBundle",
        "AuraDefinitionBundle",
    }
)

APEX_TEST_TARGET_TYPES = frozenset({"ApexClass", "ApexTrigger"})

SIMPLE_COMPANION_FOLDERS = {
    "classes": ".cls",
    "triggers": ".trigger",
    "pages": ".page",
}

ENV_GEMINI_API_KEY = "GEMINI_API_KEY"
ENV_AI_MODEL = "SFPKG_AI_MODEL"
ENV_AI_TIMEOUT = "SFPKG_AI_TIMEOUT"
ENV_AI_DISABLED = "SFPKG_AI_DISABLED"
DEFAULT_AI_MODEL = "gemini-2.5-flash"
DEFAULT_AI_TIMEOUT_SECONDS = 8
