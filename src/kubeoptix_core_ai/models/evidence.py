"""Modelos para estados da coleta e classificação da evidência."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class Confidence(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class EvidenceStatus(str, Enum):
    CONFIRMED = "confirmed"
    PROBABLE = "probable"
    INVESTIGATION = "investigation"
    INSUFFICIENT = "insufficient"
    NOT_EVALUATED = "not_evaluated"


class CollectionState(str, Enum):
    COLLECTED = "collected"
    CONFIGURED = "configured"
    NOT_CONFIGURED = "not_configured"
    ABSENT_IN_MANIFEST = "absent_in_manifest"
    NOT_COLLECTED = "not_collected"
    NOT_AUTHORIZED = "not_authorized"
    NOT_AVAILABLE = "not_available"
    NOT_FOUND = "not_found"
    PARTIAL = "partial"
    EMPTY = "empty"
    FAILED = "failed"
    EXPIRED = "expired"
    OUT_OF_SCOPE = "out_of_scope"
    NOT_APPLICABLE = "not_applicable"
    UNKNOWN = "unknown"


class TemporalScope(str, Enum):
    SNAPSHOT = "snapshot"
    WINDOW = "window"
    SERIES = "series"


class EvidenceProvenance(BaseModel):
    """Localização da evidência sem persistir o valor bruto do campo."""

    model_config = ConfigDict(frozen=True)

    source_file: str
    field_path: str | None = None
    resource_kind: str | None = None
    resource_name: str | None = None
    namespace: str | None = None

    @field_validator("source_file")
    @classmethod
    def require_source_file(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_file must not be empty")
        return value

    @field_validator("field_path")
    @classmethod
    def require_field_path(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("field_path must not be empty")
        return value


class CollectionMetadata(BaseModel):
    """Estado e contexto temporal de uma coleta para um domínio."""

    model_config = ConfigDict(frozen=True)

    domain: str
    state: CollectionState = CollectionState.UNKNOWN
    collected_at: datetime | None = None
    collection_start: datetime | None = None
    collection_end: datetime | None = None
    timezone: str | None = None
    temporal_scope: TemporalScope = TemporalScope.SNAPSHOT
    provenance: tuple[EvidenceProvenance, ...] = ()
    freshness_seconds: float | None = Field(default=None, ge=0)
    completeness: float | None = Field(default=None, ge=0, le=1)
    rule_version: str | None = None
    model_version: str | None = None
    confidence: Confidence | None = None
    limitation: str | None = None

    @field_validator("domain")
    @classmethod
    def require_domain(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("domain must not be empty")
        return value

    @field_validator("timezone")
    @classmethod
    def require_timezone_name(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("timezone must not be empty")
        return value

    @field_validator("collected_at", "collection_start", "collection_end")
    @classmethod
    def require_timezone(
        cls, value: datetime | None
    ) -> datetime | None:
        if value is not None and (
            value.tzinfo is None or value.utcoffset() is None
        ):
            raise ValueError("collection timestamps must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_collection_window(self) -> CollectionMetadata:
        if (
            self.collection_start is not None
            and self.collection_end is not None
            and self.collection_end < self.collection_start
        ):
            raise ValueError("collection_end must not precede collection_start")
        return self
