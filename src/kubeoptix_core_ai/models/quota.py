"""Modelos de quota e limites admission do namespace."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from kubeoptix_core_ai.models.source import DataSourceRef


class ResourceQuotaSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    scopes: tuple[str, ...] = ()
    scope_selector: dict[str, str] = Field(default_factory=dict)
    declared_hard: dict[str, str] = Field(default_factory=dict)
    hard: dict[str, str] = Field(default_factory=dict)
    used: dict[str, str] = Field(default_factory=dict)
    source: DataSourceRef


class LimitRangeItemSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    resource_type: str
    default: dict[str, str] = Field(default_factory=dict)
    default_request: dict[str, str] = Field(default_factory=dict)
    minimum: dict[str, str] = Field(default_factory=dict)
    maximum: dict[str, str] = Field(default_factory=dict)
    max_limit_request_ratio: dict[str, str] = Field(default_factory=dict)


class LimitRangeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    namespace: str
    limits: tuple[LimitRangeItemSpec, ...] = ()
    source: DataSourceRef
