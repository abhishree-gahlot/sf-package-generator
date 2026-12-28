from __future__ import annotations

from abc import ABC, abstractmethod

from backend.models import DeploymentBundle, ResolvedMetadata


class MetadataResolver(ABC):

    @abstractmethod
    def resolve(self, sfdx_relative_path: str) -> ResolvedMetadata | None:
        pass


class ArtifactExporter(ABC):

    @property
    @abstractmethod
    def artifact_key(self) -> str:
        pass

    @property
    @abstractmethod
    def filename(self) -> str:
        pass

    @abstractmethod
    def export(self, bundle: DeploymentBundle) -> str | None:
        pass


class IAIService(ABC):

    @property
    @abstractmethod
    def provider_name(self) -> str:
        pass

    @abstractmethod
    def summarize_release(self, bundle: DeploymentBundle) -> str:
        pass
