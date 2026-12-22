"""Domain exception hierarchy for sfpkg."""

from __future__ import annotations


class SfpkgError(Exception):
    """Base exception for all sfpkg application errors."""


class ValidationError(SfpkgError):
    """Raised when user input, repository structure, or config is invalid."""


class GitError(SfpkgError):
    """Raised when a Git command fails or returns unexpected output."""


class InvalidRefError(GitError):
    """Raised when a Git base/target ref is invalid or resolves to the same commit."""


class NoChangesError(SfpkgError):
    """Raised when no metadata changes are found between the compared refs."""


class OverwriteAbortedError(SfpkgError):
    """Raised when output files exist and overwriting is declined or disallowed."""


class NotFoundError(SfpkgError):
    """Raised when a requested repository, release, or task record does not exist."""
