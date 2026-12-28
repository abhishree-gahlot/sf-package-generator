from __future__ import annotations


class SfpkgError(Exception):
    pass


class ValidationError(SfpkgError):
    pass


class GitError(SfpkgError):
    pass


class InvalidRefError(GitError):
    pass


class NoChangesError(SfpkgError):
    pass


class OverwriteAbortedError(SfpkgError):
    pass


class NotFoundError(SfpkgError):
    pass
