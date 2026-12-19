"""Contexto compartilhado para analisadores determinísticos."""

from __future__ import annotations

from dataclasses import dataclass

from kubeoptix_core_ai.models.node import WorkNode
from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.inventory import PLATFORM_CA_CONFIGMAPS
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle, Workload


@dataclass(frozen=True)
class AnalysisContext:
    """Dados normalizados disponíveis para análise."""

    bundle: NamespaceWorkloadBundle
    nodes: tuple[WorkNode, ...]

    @property
    def namespace(self) -> str:
        return self.bundle.namespace

    @property
    def workloads(self) -> tuple[Workload, ...]:
        return self.bundle.workloads

    @property
    def pvcs(self) -> tuple[PersistentVolumeClaimSpec, ...]:
        return self.bundle.pvcs

    @property
    def persistent_volumes(self):
        return self.bundle.persistent_volumes

    @property
    def storage_classes(self):
        return self.bundle.storage_classes

    @property
    def volume_attachments(self):
        return self.bundle.volume_attachments

    @property
    def volume_snapshots(self):
        return self.bundle.volume_snapshots

    @property
    def storage_backups(self):
        return self.bundle.storage_backups

    @property
    def has_runtime_metrics(self) -> bool:
        return any(workload.metrics for workload in self.workloads) or any(
            series.resource in {"cpu", "memory"}
            for series in self.bundle.metric_series
        )

    @property
    def metric_series(self):
        return self.bundle.metric_series

    @property
    def services(self):
        return self.bundle.services

    @property
    def endpoints(self):
        return self.bundle.endpoints

    @property
    def routes(self):
        return self.bundle.routes

    @property
    def configmaps(self):
        return self.bundle.configmaps

    @property
    def secrets(self):
        return self.bundle.secrets

    @property
    def external_secrets(self):
        return self.bundle.external_secrets

    @property
    def resource_quotas(self):
        return self.bundle.resource_quotas

    @property
    def limit_ranges(self):
        return self.bundle.limit_ranges

    @property
    def dependencies(self):
        return self.bundle.dependencies

    @property
    def operators(self):
        return self.bundle.operators

    @property
    def events(self):
        return self.bundle.events

    @property
    def pod_logs(self):
        return self.bundle.pod_logs

    @property
    def secret_references(self):
        return self.bundle.secret_references

    @property
    def certificates(self):
        return self.bundle.certificates

    @property
    def assessment_certificates(self) -> tuple[CertificateSpec, ...]:
        return tuple(
            certificate for certificate in self.certificates
            if not (
                certificate.source.resource_kind == "ConfigMap"
                and certificate.source.resource_name in PLATFORM_CA_CONFIGMAPS
            )
        )

    @property
    def quantum_evidence(self):
        return self.bundle.quantum_evidence

    @property
    def rbac_roles(self):
        return self.bundle.rbac_roles

    @property
    def role_bindings(self):
        return self.bundle.role_bindings

    @property
    def service_accounts(self):
        return self.bundle.service_accounts

    @property
    def security_context_constraints(self):
        return self.bundle.security_context_constraints

    @property
    def network_policies(self):
        return self.bundle.network_policies
