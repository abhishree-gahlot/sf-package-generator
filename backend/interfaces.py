"""Abstract base classes defining the three core OOP contracts.

- MetadataResolver: maps an SFDX-relative path to (MetadataType, MemberName).
- ArtifactExporter: renders a DeploymentBundle into a deployable artifact string.
- IAIService: produces plain-English release notes with offline fallback.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from backend.models import DeploymentBundle, ResolvedMetadata


class MetadataResolver(ABC):
    """Abstract base class for SFDX path-to-Salesforce metadata resolvers."""

    @abstractmethod
    def resolve(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        """Return ResolvedMetadata if this resolver handles the path, else None.

        Args:
            sfdx_relative_path: Forward-slash path relative to the SFDX source
                root (for example, `classes/AccountService.cls`).
        """


class ArtifactExporter(ABC):
    """Abstract base class for release artifact generators."""

    @property
    @abstractmethod
    def artifact_key(self) -> str:
        """Logical key used to store rendered content (e.g. 'package_xml')."""

    @property
    @abstractmethod
    def filename(self) -> str:
        """Target output filename (e.g. 'package.xml')."""

    @abstractmethod
    def export(self, bundle: DeploymentBundle) -> str | None:
        """Render the artifact content, or return None if it should not be written."""


class IAIService(ABC):
    """Abstract base class for optional AI release summary providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable name of the AI provider or fallback adapter."""

    @abstractmethod
    def summarize_release(self, bundle: DeploymentBundle) -> str:
        """Return a concise plain-English release summary (never generates XML)."""
