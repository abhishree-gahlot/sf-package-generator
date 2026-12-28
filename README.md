# sfpkg — Salesforce Package (`package.xml`) and Release Generator CLI

`sfpkg` turns a Git diff between two Salesforce branches or commits into a ready-to-deploy release package using **Python standard library only** (zero third-party runtime dependencies).

It generates:
- `package.xml` (sorted A–Z, deduplicated, XML-escaped, UTF-8; skipped for destructive-only diffs)
- `destructiveChanges.xml` (created only when destructive items exist)
- `DEPLOYMENT_CHECKLIST.md` (commit summary, tickets, risk level, warnings, deploy command, manual tasks)
- Exact `sf project deploy start` command with appropriate `--test-level` flags
- Full relational release history in SQLite (`~/.sfpkg/sfpkg.db`)

## Architecture (3-Layer + OOP/SOLID)

```text
sfpkg/
├── main.py                    # Entry point (interactive menu & CLI router)
├── console/                   # Presentation layer (menus, argparse, tables, colors)
│   ├── cli_router.py
│   ├── interactive_menu.py
│   └── formatting.py
├── backend/                   # Business logic layer (OOP interfaces & services)
│   ├── interfaces.py          # ABCs: MetadataResolver, ArtifactExporter, IAIService
│   ├── models.py              # Dataclasses & DeploymentManifest
│   ├── repo_manager.py        # Module 1: Saved repos & sfdx-project.json
│   ├── git_client.py          # Module 2: Git subprocess wrapper & rename parsing
│   ├── metadata_resolvers.py  # Module 3a: 4 resolver classes (19 metadata types)
│   ├── integrity_checker.py   # Module 3b: Companion -meta.xml & bundle checks
│   ├── exporters.py           # Module 4a: 3 pure-Python ArtifactExporter classes
│   ├── command_builder.py     # Module 4b: sf project deploy start builder
│   ├── test_suggester.py      # Module 5a: Apex test matcher & @isTest scanner
│   ├── risk_engine.py         # Module 5b: Deterministic LOW / MEDIUM / HIGH engine
│   ├── ai_service.py          # GeminiRestAdapter (urllib.request) + offline fallback
│   ├── history_exporter.py    # Module 6: Release compare & CSV/JSON export
│   ├── doctor.py              # Environment diagnostics (`sfpkg doctor`)
│   └── deployment_service.py  # Facade orchestrating interfaces
├── database/                  # Persistence layer (SQLite + Repository pattern)
│   ├── schema.py              # 4 normalized tables + FKs + indexes
│   ├── connection.py          # Connection & atomic transaction manager
│   └── repository.py          # DeploymentRepository
└── tests/                     # Standard library `unittest` suite
```

## Requirements

- Python **3.10+** (zero third-party packages)
- `git` available on `PATH`
- Optional: Salesforce CLI (`sf`) to execute the generated deploy command
- Optional: `GEMINI_API_KEY` environment variable for AI-generated plain-English release notes (automatically falls back to `LocalFallbackAdapter` offline)

## Usage

### Interactive Menu Mode
```bash
python main.py
```

### Quick Command Mode (CI / Scripts)
```bash
# Generate from branch diff (base...target merge-base)
python main.py generate --repo /path/to/sfdx-repo --base main --target feature/my-ticket --non-interactive --force

# Generate from explicit commit range
python main.py generate --repo my-repo --commits abc1234..def5678 --output-dir ./release --non-interactive --force

# Override API version (validated XX.0 format)
python main.py generate --base main --target HEAD --api-version 62.0 --no-ai

# Repository management
python main.py repo add /path/to/sfdx-repo --name acme-crm --base-branch main
python main.py repo list
python main.py repo edit 1 --base-branch develop
python main.py repo remove 1

# History, re-export, lifecycle, compare & sprint reporting
python main.py history list --branch feature --query PROJ-101 --component AccountService
python main.py history show 1
python main.py history reexport 1 --output-dir ./out --force
python main.py history mark-deployed 1 --env UAT
python main.py history compare 1 2
python main.py history export --format csv --output sprint_releases.csv

# Checklist tasks
python main.py checklist list 1
python main.py checklist add 1 --phase PRE_DEPLOY --description "Backup permission set assignments"
python main.py checklist edit 1 --description "Updated task description"
python main.py checklist toggle 1 --done

# Environment diagnostics
python main.py doctor
```

### Exit Codes
- `0` — Success
- `1` — Error or no changes found
- `2` — Invalid or identical branch/commit reference

### Optional Environment Variables
| Variable | Purpose | Default |
| --- | --- | --- |
| `SFPKG_DB_PATH` | Override SQLite database path | `~/.sfpkg/sfpkg.db` |
| `GEMINI_API_KEY` | Optional Gemini REST API key for plain-English release notes | unset (offline fallback) |
| `SFPKG_AI_MODEL` | Gemini model name | `gemini-2.5-flash` |
| `SFPKG_AI_TIMEOUT` | HTTP timeout in seconds | `8` |
| `SFPKG_AI_DISABLED` | Set `1` to force offline fallback | unset |
| `NO_COLOR` | Disable ANSI terminal colors | unset |

## Supported Metadata Types (19)

| Resolver Class | Metadata API Type | SFDX Pattern | `<members>` Format |
| --- | --- | --- | --- |
| `SimpleFileResolver` | `ApexClass` | `classes/*.cls (+ .cls-meta.xml)` | `<ClassName>` |
| `SimpleFileResolver` | `ApexTrigger` | `triggers/*.trigger (+ .trigger-meta.xml)` | `<TriggerName>` |
| `SimpleFileResolver` | `ApexPage` | `pages/*.page (+ .page-meta.xml)` | `<PageName>` |
| `SimpleFileResolver` | `Flow` | `flows/*.flow-meta.xml` | `<FlowApiName>` |
| `SimpleFileResolver` | `PermissionSet` | `permissionsets/*.permissionset-meta.xml` | `<PermSetName>` |
| `SimpleFileResolver` | `Profile` | `profiles/*.profile-meta.xml` | `<ProfileName>` |
| `SimpleFileResolver` | `CustomLabels` | `labels/CustomLabels.labels-meta.xml` | `CustomLabels` |
| `SimpleFileResolver` | `Layout` | `layouts/*.layout-meta.xml` | `<Object>-<LayoutName>` |
| `SimpleFileResolver` | `FlexiPage` | `flexipages/*.flexipage-meta.xml` | `<PageName>` |
| `SimpleFileResolver` | `CustomObject` | `objects/<Obj>/<Obj>.object-meta.xml` | `<Obj>` |
| `BundleResolver` | `LightningComponentBundle` | `lwc/<name>/*` | `<name>` |
| `BundleResolver` | `AuraDefinitionBundle` | `aura/<name>/*` | `<name>` |
| `BundleResolver` | `StaticResource` | `staticresources/<name>/*` or `*.resource` | `<name>` |
| `FolderItemResolver` | `Report` | `reports/<Folder>/<Name>.report-meta.xml` | `<Folder>/<Name>` |
| `FolderItemResolver` | `Dashboard` | `dashboards/<Folder>/<Name>.dashboard-meta.xml` | `<Folder>/<Name>` |
| `ObjectChildResolver` | `CustomField` | `objects/<Obj>/fields/*.field-meta.xml` | `<Obj>.<Field>` |
| `ObjectChildResolver` | `ValidationRule` | `objects/<Obj>/validationRules/*.validationRule-meta.xml` | `<Obj>.<Rule>` |
| `ObjectChildResolver` | `ListView` | `objects/<Obj>/listViews/*.listView-meta.xml` | `<Obj>.<View>` |
| `ObjectChildResolver` | `RecordType` | `objects/<Obj>/recordTypes/*.recordType-meta.xml` | `<Obj>.<RecordType>` |

Files inside configured package directories that match no resolver (e.g., `experiences/`, `wave/`) are marked `UNSUPPORTED`, stored with `is_included = 0`, warned in console, and listed under **Manual Review Needed** in `DEPLOYMENT_CHECKLIST.md`. Non-metadata repo files (`README.md`, `.gitignore`, `sfdx-project.json`, `package.json`, legacy `src/`) are marked `IGNORED` and skipped.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## Optional Local Command Alias (`sfpkg`)

No dependencies are required, so you can optionally install the entry point with:

```bash
pip install --no-deps -e .
sfpkg doctor
```
