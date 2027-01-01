from __future__ import annotations

from base64 import b64encode
from pathlib import Path
from textwrap import dedent

import pytest

from kubeoptix_core_ai.analysis.context import AnalysisContext
from kubeoptix_core_ai.analysis.dependencies import build_dependency_edges
from kubeoptix_core_ai.analysis.findings_builder import FindingBuilder
from kubeoptix_core_ai.analysis.secrets import analyze_secrets
from kubeoptix_core_ai.config import AnalyzerConfig
from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.loaders.workload_loader import WorkloadLoader
from kubeoptix_core_ai.models.certificate import CertificateSpec
from kubeoptix_core_ai.models.inventory import (
    DependencyStatus,
    RouteSpec,
    SecretSpec,
    WorkloadResourceReference,
)
from kubeoptix_core_ai.models.security import ServiceAccountSpec
from kubeoptix_core_ai.models.source import DataSourceRef, FieldRef
from kubeoptix_core_ai.models.storage import PersistentVolumeClaimSpec
from kubeoptix_core_ai.models.workload import NamespaceWorkloadBundle, Workload
from kubeoptix_core_ai.parsers.endpoints import parse_endpoint_slice, parse_endpoints
from kubeoptix_core_ai.parsers.route import parse_route
from kubeoptix_core_ai.parsers.secret import parse_secret
from kubeoptix_core_ai.parsers.service import parse_service
from kubeoptix_core_ai.parsers.workload_controller import parse_workload_controller
from kubeoptix_core_ai.visualization.route_labels import tls_edge_label


def _write(path: Path, content: str) -> Path:
    path.write_text(dedent(content), encoding="utf-8")
    return path


def test_route_preserves_tls_policy_and_observed_admission(tmp_path: Path) -> None:
    route = parse_route(
        _write(
            tmp_path / "route.yaml",
            """
            apiVersion: route.openshift.io/v1
            kind: Route
            metadata:
              name: api
              namespace: demo
            spec:
              host: api.example.test
              to:
                kind: Service
                name: api
              tls:
                termination: edge
                insecureEdgeTerminationPolicy: Allow
            status:
              ingress:
              - routerName: router-default
                conditions:
                - type: Admitted
                  status: "False"
                  reason: RejectedHost
            """,
        )
    )

    assert route.admitted is False
    assert route.admission_reason == "RejectedHost"
    assert route.tls_insecure_policy == "Allow"
    assert "HTTP não verificado" in tls_edge_label(route)


def test_secret_parser_never_retains_values(tmp_path: Path) -> None:
    encoded_token = b64encode(b"fixture-token").decode("ascii")
    secret = parse_secret(
        _write(
            tmp_path / "secret.yaml",
            f"""
            apiVersion: v1
            kind: Secret
            metadata:
              name: credentials
              namespace: demo
            type: Opaque
            stringData:
              password: fixture-password
            data:
              token: {encoded_token}
            """,
        )
    )

    serialized = secret.model_dump_json()
    assert secret.keys == ("password", "token")
    assert "fixture-password" not in serialized
    assert encoded_token not in serialized


def test_secret_parser_error_does_not_expose_values(tmp_path: Path) -> None:
    secret_file = _write(
        tmp_path / "invalid-secret.yaml",
        """
        apiVersion: v1
        kind: Secret
        metadata:
          name: credentials
        stringData:
          password: ultra-secret-value
          broken: [value
        """,
    )

    try:
        parse_secret(secret_file)
    except ParseError as exc:
        assert "ultra-secret-value" not in str(exc)
    else:
        raise AssertionError("Secret YAML inválido deveria falhar")


def test_endpoints_and_endpoint_slice_preserve_runtime_targets(tmp_path: Path) -> None:
    endpoints = parse_endpoints(
        _write(
            tmp_path / "endpoints.yaml",
            """
            apiVersion: v1
            kind: Endpoints
            metadata:
              name: api
              namespace: demo
            subsets:
            - addresses:
              - ip: 10.0.0.10
                targetRef:
                  kind: Pod
                  name: api-abc
                  uid: pod-uid
              ports:
              - name: http
                port: 8080
            - notReadyAddresses:
              - ip: 10.0.0.11
            """,
        )
    )
    endpoint_slice = parse_endpoint_slice(
        _write(
            tmp_path / "slice.yaml",
            """
            apiVersion: discovery.k8s.io/v1
            kind: EndpointSlice
            metadata:
              name: api-abc
              namespace: demo
              labels:
                kubernetes.io/service-name: api
            addressType: IPv4
            ports:
            - name: http
              port: 8080
            endpoints:
            - addresses: [10.0.0.10]
              conditions:
                ready: true
              targetRef:
                kind: Pod
                name: api-abc
            """,
        )
    )

    assert endpoints.service_name == "api"
    assert endpoints.addresses[0].target_name == "api-abc"
    assert endpoints.addresses[1].ready is False
    assert endpoint_slice.service_name == "api"
    assert endpoint_slice.ready_addresses[0].address == "10.0.0.10"


def test_endpoint_slice_requires_explicit_service_label(tmp_path: Path) -> None:
    endpoint_slice = parse_endpoint_slice(
        _write(
            tmp_path / "slice.yaml",
            """
            apiVersion: discovery.k8s.io/v1
            kind: EndpointSlice
            metadata:
              name: api
              namespace: demo
            addressType: IPv4
            endpoints:
            - addresses: [10.0.0.10]
            """,
        )
    )

    assert endpoint_slice.service_name == ""


def test_collected_certificate_secret_matches_workload_and_route_dependencies() -> None:
    secret_name = "assessment-tls-rsa"
    source = DataSourceRef(
        file_path="/tmp/certificate.yaml",
        resource_kind="Secret",
        resource_name=secret_name,
        namespace="demo",
    )
    certificate = CertificateSpec(
        name=f"Secret/{secret_name}#1",
        namespace="demo",
        secret_name=secret_name,
        source=source,
    )
    workload_source = DataSourceRef(
        file_path="/tmp/deployment.yaml",
        resource_kind="Deployment",
        resource_name="api",
        namespace="demo",
    )
    workload = Workload(
        namespace="demo",
        name="api",
        app_group="api",
        kind="Deployment",
        resource_references=(
            WorkloadResourceReference(
                resource_kind="Secret",
                name=secret_name,
                usage="volume",
                source=FieldRef(
                    file_path=workload_source.file_path,
                    field_path="spec.template.spec.volumes[0].secret",
                ),
            ),
        ),
        source=workload_source,
    )
    route = RouteSpec(
        name="api",
        namespace="demo",
        tls_secret=secret_name,
        source=DataSourceRef(
            file_path="/tmp/route.yaml",
            resource_kind="Route",
            resource_name="api",
            namespace="demo",
        ),
    )
    dependencies = build_dependency_edges(
        namespace="demo",
        workloads=(workload,),
        services=(),
        endpoints=(),
        routes=(route,),
        configmaps=(),
        secrets=(),
        pvcs=(),
        certificates=(certificate,),
    )
    secret_edges = [edge for edge in dependencies if edge.target_kind == "Secret"]

    assert len(secret_edges) == 2
    assert all(edge.status is DependencyStatus.MATCHED for edge in secret_edges)

    builder = FindingBuilder()
    analyze_secrets(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(workload,),
                dependencies=dependencies,
                certificates=(certificate,),
            ),
            nodes=(),
        ),
        builder,
    )
    assert not builder.findings


@pytest.mark.parametrize(
    "secret_name",
    ["default-dockercfg-abc12", "builder-token-abc12"],
)
def test_openshift_managed_image_pull_secrets_emit_one_info_finding(
    secret_name: str,
) -> None:
    service_accounts = (
        ServiceAccountSpec(
            name="default",
            namespace="demo",
            image_pull_secret_names=(secret_name,),
            source=DataSourceRef(
                file_path="/tmp/default.yaml",
                resource_kind="ServiceAccount",
                resource_name="default",
            ),
        ),
        ServiceAccountSpec(
            name="builder",
            namespace="demo",
            image_pull_secret_names=(secret_name,),
            source=DataSourceRef(
                file_path="/tmp/builder.yaml",
                resource_kind="ServiceAccount",
                resource_name="builder",
            ),
        ),
    )
    dependencies = build_dependency_edges(
        namespace="demo",
        workloads=(),
        services=(),
        endpoints=(),
        routes=(),
        configmaps=(),
        secrets=(),
        pvcs=(),
        service_accounts=service_accounts,
    )
    builder = FindingBuilder()

    analyze_secrets(
        AnalysisContext(
            bundle=NamespaceWorkloadBundle(
                namespace="demo",
                workloads=(),
                secrets=(
                    SecretSpec(
                        name=secret_name,
                        namespace="demo",
                        secret_type="kubernetes.io/dockercfg",
                        source=DataSourceRef(
                            file_path="/tmp/secret.yaml",
                            resource_kind="Secret",
                            resource_name=secret_name,
                        ),
                    ),
                ),
                service_accounts=service_accounts,
                dependencies=dependencies,
            ),
            nodes=(),
        ),
        builder,
    )

    findings = builder.findings
    assert len(findings) == 1
    assert findings[0].severity.value == "INFO"
    assert "2 origem(ns)" in findings[0].analysis
    expected = {f"Secret/{secret_name}", "ServiceAccount/default", "ServiceAccount/builder"}
    assert set(findings[0].affected_resources) == expected
    assert {f"{src.resource_kind}/{src.resource_name}" for src in findings[0].sources} == expected
    assert len(findings[0].sources) == len(expected)


def test_workload_resource_refs_include_usage_and_no_secret_value(tmp_path: Path) -> None:
    workload = parse_workload_controller(
        _write(
            tmp_path / "deployment.yaml",
            """
            apiVersion: apps/v1
            kind: Deployment
            metadata:
              name: api
              namespace: demo
            spec:
              selector:
                matchLabels:
                  app: api
              template:
                metadata:
                  labels:
                    app: api
                spec:
                  imagePullSecrets:
                  - name: registry-auth
                  volumes:
                  - name: data
                    persistentVolumeClaim:
                      claimName: data
                  - name: projected
                    projected:
                      sources:
                      - configMap:
                          name: app-config
                          items:
                          - key: settings.yaml
                            path: settings.yaml
                      - secret:
                          name: app-secret
                  containers:
                  - name: api
                    image: api:latest
                    env:
                    - name: TOKEN
                      valueFrom:
                        secretKeyRef:
                          name: app-secret
                          key: token
                    envFrom:
                    - configMapRef:
                        name: app-config
            """,
        )
    )

    usages = {(ref.resource_kind, ref.name, ref.usage) for ref in workload.resource_references}
    assert ("PersistentVolumeClaim", "data", "volume") in usages
    assert ("ConfigMap", "app-config", "projectedVolumeKey") in usages
    assert next(
        ref
        for ref in workload.resource_references
        if ref.resource_kind == "ConfigMap" and ref.usage == "projectedVolumeKey"
    ).key == "settings.yaml"
    assert ("Secret", "registry-auth", "imagePullSecrets") in usages
    assert ("Secret", "app-secret", "envKeyRef") in usages


def test_dependency_edges_classify_matched_unmatched_ambiguous_and_stale(
    tmp_path: Path,
) -> None:
    source = DataSourceRef(
        file_path=str(tmp_path / "workload.yaml"),
        resource_kind="Deployment",
        resource_name="api",
        namespace="demo",
    )
    service = parse_service(
        _write(
            tmp_path / "service.yaml",
            """
            apiVersion: v1
            kind: Service
            metadata:
              name: custom-api
              namespace: demo
            spec:
              ports:
              - name: http
                port: 8080
            """,
        )
    )
    endpoint = parse_endpoints(
        _write(
            tmp_path / "endpoints.yaml",
            """
            apiVersion: v1
            kind: Endpoints
            metadata:
              name: custom-api
              namespace: demo
            subsets:
            - addresses:
              - ip: 10.0.0.10
                targetRef:
                  kind: Pod
                  name: old-api-pod
            """,
        )
    )
    workload = Workload(
        namespace="demo",
        name="api",
        app_group="api",
        kind="Deployment",
        resource_references=(
            _reference("ConfigMap", "missing", source),
            _reference("Secret", "ambiguous", source),
            _reference("PersistentVolumeClaim", "data", source),
        ),
        source=source,
    )
    secret_a = secret_metadata("ambiguous", tmp_path / "secret-a.yaml")
    secret_b = secret_metadata("ambiguous", tmp_path / "secret-b.yaml")
    pvc = pvc_metadata("data", tmp_path / "pvc.yaml")

    edges = build_dependency_edges(
        namespace="demo",
        workloads=(workload,),
        services=(service,),
        endpoints=(endpoint,),
        routes=(),
        configmaps=(),
        secrets=(secret_a, secret_b),
        pvcs=(pvc,),
    )

    assert service.backend_kind == "Custom"
    status_by_target = {(edge.target_kind, edge.target_name): edge.status for edge in edges}
    assert status_by_target[("ConfigMap", "missing")] is DependencyStatus.UNMATCHED
    assert status_by_target[("Secret", "ambiguous")] is DependencyStatus.AMBIGUOUS
    assert status_by_target[("PersistentVolumeClaim", "data")] is DependencyStatus.MATCHED
    assert status_by_target[("Pod", "old-api-pod")] is DependencyStatus.STALE
    assert all(edge.evidence and edge.sources for edge in edges)


def test_route_target_port_matches_exposed_service_port_only(tmp_path: Path) -> None:
    source = DataSourceRef(
        file_path=str(tmp_path / "workload.yaml"),
        resource_kind="Deployment",
        resource_name="api",
        namespace="demo",
    )
    service = parse_service(
        _write(
            tmp_path / "service.yaml",
            """
            apiVersion: v1
            kind: Service
            metadata:
              name: api
              namespace: demo
            spec:
              ports:
              - name: web
                port: 80
                targetPort: 8080
            """,
        )
    )
    route = parse_route(
        _write(
            tmp_path / "route.yaml",
            """
            apiVersion: route.openshift.io/v1
            kind: Route
            metadata:
              name: api
              namespace: demo
            spec:
              to:
                kind: Service
                name: api
              port:
                targetPort: 8080
            """,
        )
    )

    edges = build_dependency_edges(
        namespace="demo",
        workloads=(Workload(
            namespace="demo",
            name="api",
            app_group="api",
            kind="Deployment",
            source=source,
        ),),
        services=(service,),
        endpoints=(),
        routes=(route,),
        configmaps=(),
        secrets=(),
        pvcs=(),
    )

    route_edge = next(edge for edge in edges if edge.source_kind == "Route")
    assert route_edge.status is DependencyStatus.STALE


def test_loader_discovers_endpoints_secrets_and_dependency_edges(tmp_path: Path) -> None:
    namespace = tmp_path / "demo"
    app = namespace / "apps" / "api"
    (app / "deployments").mkdir(parents=True)
    (app / "deployments" / "api.yaml").write_text(
        dedent(
            """
            apiVersion: apps/v1
            kind: Deployment
            metadata:
              name: api
              namespace: demo
            spec:
              selector:
                matchLabels:
                  app: api
              template:
                metadata:
                  labels:
                    app: api
                spec:
                  imagePullSecrets:
                  - name: registry-auth
                  containers:
                  - name: api
                    image: api:latest
            """
        ),
        encoding="utf-8",
    )
    resources = namespace / "resources"
    for directory in (
        "services",
        "endpoints",
        "endpointslices.discovery.k8s.io",
        "secrets",
    ):
        (resources / directory).mkdir(parents=True)
    _write(
        resources / "services" / "api.yaml",
        """
        apiVersion: v1
        kind: Service
        metadata:
          name: api
          namespace: demo
        spec:
          selector:
            app: api
          ports:
          - port: 8080
        """,
    )
    _write(
        resources / "endpoints" / "api.yaml",
        """
        apiVersion: v1
        kind: Endpoints
        metadata:
          name: api
          namespace: demo
        subsets:
        - addresses:
          - ip: 10.0.0.10
        """,
    )
    _write(
        resources / "endpointslices.discovery.k8s.io" / "api-one.yaml",
        """
        apiVersion: discovery.k8s.io/v1
        kind: EndpointSlice
        metadata:
          name: api-one
          namespace: demo
          labels:
            kubernetes.io/service-name: api
        addressType: IPv4
        endpoints:
        - addresses: [10.0.0.10]
          conditions:
            ready: true
        """,
    )
    _write(
        resources / "secrets" / "registry-auth.yaml",
        """
        apiVersion: v1
        kind: Secret
        metadata:
          name: registry-auth
          namespace: demo
        data:
          .dockerconfigjson: e30=
        """,
    )

    bundle = WorkloadLoader(AnalyzerConfig(workloads_base=tmp_path)).load_namespace(
        "demo"
    )

    assert {item.resource_kind for item in bundle.endpoints} == {
        "Endpoints",
        "EndpointSlice",
    }
    assert bundle.secrets[0].keys == (".dockerconfigjson",)
    assert any(
        edge.source_kind == "Service"
        and edge.target_kind in {"Endpoints", "EndpointSlice"}
        and edge.status is DependencyStatus.MATCHED
        for edge in bundle.dependencies
    )
    assert any(
        edge.target_kind == "Secret"
        and edge.target_name == "registry-auth"
        and edge.status is DependencyStatus.MATCHED
        for edge in bundle.dependencies
    )


def _reference(kind: str, name: str, source: DataSourceRef):
    return WorkloadResourceReference(
        resource_kind=kind,
        name=name,
        usage="envFrom",
        source=FieldRef(file_path=source.file_path, field_path="spec.template.spec"),
    )


def secret_metadata(name: str, path: Path):
    return SecretSpec(
        name=name,
        namespace="demo",
        keys=(),
        source=DataSourceRef(
            file_path=str(path),
            resource_kind="Secret",
            resource_name=name,
            namespace="demo",
        ),
    )


def pvc_metadata(name: str, path: Path):
    return PersistentVolumeClaimSpec(
        name=name,
        namespace="demo",
        phase="Bound",
        source=DataSourceRef(
            file_path=str(path),
            resource_kind="PersistentVolumeClaim",
            resource_name=name,
            namespace="demo",
        ),
    )
