"""Conservative labels for Route policy and admission observations."""

from __future__ import annotations

from kubeoptix_core_ai.models.inventory import RouteSpec


def tls_edge_label(route: RouteSpec) -> str:
    termination = route.tls_termination or "none"
    if route.tls_insecure_policy == "Allow":
        return f"TLS {termination} (política Allow; HTTP não verificado)"
    return f"TLS {termination}"


def route_admission_label(route: RouteSpec) -> str:
    if route.admitted is True:
        return "Admitted"
    if route.admitted is False:
        return f"Rejected: {route.admission_reason or 'unverified'}"
    return "Admission unverified"
