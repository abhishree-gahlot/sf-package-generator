from __future__ import annotations

import subprocess
from pathlib import Path

from backend.constants import TICKET_PATTERN
from backend.exceptions import GitError, InvalidRefError
from backend.models import CommitInfo, GitChange


def extract_tickets(text: str) -> tuple[str, ...]:
    seen: set[str] = set()
    tickets: list[str] = []
    for match in TICKET_PATTERN.findall(text):
        if match not in seen:
            seen.add(match)
            tickets.append(match)
    return tuple(tickets)


def parse_name_status_z(raw_output: bytes) -> list[GitChange]:
    if not raw_output:
        return []

    tokens = raw_output.decode("utf-8", errors="replace").split("\0")
    while tokens and tokens[-1] == "":
        tokens.pop()

    changes: list[GitChange] = []
    index = 0
    while index < len(tokens):
        status_token = tokens[index].strip()
        index += 1
        if not status_token:
            continue

        code = status_token[0].upper()
        if code == "R":
            if index + 1 >= len(tokens):
                break
            old_path = tokens[index].replace("\\", "/")
            new_path = tokens[index + 1].replace("\\", "/")
            index += 2
            changes.append(GitChange(status="R", path=new_path, old_path=old_path))
        elif code == "C":
            if index + 1 >= len(tokens):
                break
            new_path = tokens[index + 1].replace("\\", "/")
            index += 2
            changes.append(GitChange(status="A", path=new_path))
        elif code in ("A", "M", "D", "T"):
            if index >= len(tokens):
                break
            path = tokens[index].replace("\\", "/")
            index += 1
            normalized_status = "M" if code == "T" else code
            changes.append(GitChange(status=normalized_status, path=path))
        else:
            if index < len(tokens):
                index += 1

    return changes


_COMMIT_LOG_FORMAT = "%H%x1f%h%x1f%an%x1f%s%x1e"


def _parse_commit_log(raw_output: str) -> list[CommitInfo]:
    commits: list[CommitInfo] = []
    for raw_record in raw_output.split("\x1e"):
        record = raw_record.strip("\r\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 4:
            continue
        full_hash, short_hash, author, subject = parts[:4]
        commits.append(
            CommitInfo(
                commit_hash=full_hash.strip(),
                short_hash=short_hash.strip(),
                author=author.strip(),
                subject=subject.strip(),
                tickets=extract_tickets(subject),
            )
        )
    return commits


class GitClient:

    def __init__(self, repo_path: str | Path) -> None:
        self.repo_path = Path(repo_path).resolve()

    def _run(
        self,
        args: list[str],
        *,
        check: bool = True,
        binary: bool = False,
    ) -> subprocess.CompletedProcess[bytes] | subprocess.CompletedProcess[str]:
        cmd = ["git", "-c", "core.quotePath=false", *args]
        try:
            proc = subprocess.run(
                cmd,
                cwd=str(self.repo_path),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                text=not binary,
                encoding=None if binary else "utf-8",
                errors=None if binary else "replace",
            )
        except OSError as exc:
            raise GitError(f"Failed to execute git command: {exc}") from exc

        if check and proc.returncode != 0:
            stderr = (
                proc.stderr.decode("utf-8", errors="replace").strip()
                if binary
                else proc.stderr.strip()
            )
            raise GitError(f"git {' '.join(args)} failed: {stderr or 'unknown error'}")
        return proc

    def resolve_ref(self, ref: str) -> str:
        cleaned = ref.strip()
        if not cleaned:
            raise InvalidRefError("Git reference cannot be empty.")
        proc = self._run(["rev-parse", "--verify", f"{cleaned}^{{commit}}"], check=False)
        if proc.returncode != 0:
            raise InvalidRefError(f"Invalid Git reference '{cleaned}'.")
        return proc.stdout.strip()

    def validate_ref_pair(self, base_ref: str, target_ref: str) -> tuple[str, str]:
        base_sha = self.resolve_ref(base_ref)
        target_sha = self.resolve_ref(target_ref)
        if base_sha == target_sha:
            raise InvalidRefError(
                f"Base ref '{base_ref}' and target ref '{target_ref}' point to the same commit ({base_sha[:8]})."
            )
        return base_sha, target_sha

    def get_uncommitted_changes(self) -> list[str]:
        proc = self._run(["status", "--porcelain"])
        return [line for line in proc.stdout.splitlines() if line.strip()]

    def diff_name_status(
        self,
        base_ref: str,
        target_ref: str,
        *,
        use_merge_base: bool = True,
    ) -> list[GitChange]:
        separator = "..." if use_merge_base else ".."
        range_spec = f"{base_ref}{separator}{target_ref}"
        proc = self._run(
            ["diff", "--name-status", "-M", "--no-ext-diff", "-z", range_spec],
            binary=True,
        )
        return parse_name_status_z(proc.stdout)

    def list_commits(
        self,
        base_ref: str,
        target_ref: str,
        *,
        max_count: int = 200,
    ) -> list[CommitInfo]:
        proc = self._run(
            [
                "log",
                f"--max-count={max_count}",
                f"--format={_COMMIT_LOG_FORMAT}",
                f"{base_ref}..{target_ref}",
            ]
        )
        return _parse_commit_log(proc.stdout)

    def get_recent_commits(self, limit: int = 15) -> list[CommitInfo]:
        proc = self._run(["log", f"--max-count={limit}", f"--format={_COMMIT_LOG_FORMAT}"])
        return _parse_commit_log(proc.stdout)

    def file_exists_at_ref(self, ref: str, repo_relative_path: str) -> bool:
        normalized_path = repo_relative_path.replace("\\", "/").lstrip("/")
        result = self._run(["cat-file", "-e", f"{ref}:{normalized_path}"], check=False)
        return result.returncode == 0

    def read_file_at_ref(self, ref: str, repo_relative_path: str) -> str | None:
        normalized_path = repo_relative_path.replace("\\", "/").lstrip("/")
        result = self._run(["show", f"{ref}:{normalized_path}"], check=False)
        if result.returncode != 0:
            return None
        return result.stdout

    def list_files_at_ref(self, ref: str, path_prefix: str | None = None) -> list[str]:
        args = ["ls-tree", "-r", "--name-only", ref]
        if path_prefix:
            args.extend(["--", path_prefix.replace("\\", "/").strip("/")])
        proc = self._run(args, check=False)
        if proc.returncode != 0:
            return []
        return [line.replace("\\", "/").strip() for line in proc.stdout.splitlines() if line.strip()]
