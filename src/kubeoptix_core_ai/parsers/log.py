"""Parser de logs de pods (texto plano)."""

from __future__ import annotations

import re
from pathlib import Path

from kubeoptix_core_ai.models.evidence import CollectionState
from kubeoptix_core_ai.models.inventory import PodLogSummary

_LOG_LEVEL_RE = re.compile(r"\b(DEBUG|INFO|WARN|WARNING|ERROR|FATAL|TRACE)\b")
_RUNTIME_SIGNAL_PATTERNS: dict[str, re.Pattern[str]] = {
    "oracle.jdbc": re.compile(r"oracle\.jdbc\.driver", re.IGNORECASE),
    "dns_lookup_failure": re.compile(
        r"(?:getaddrinfo\s+ENOTFOUND|ENOTFOUND\s+\S+|fetch failed|dial\s+tcp.*lookup|lookup.*(?:ENOTFOUND|EAI_AGAIN))",
        re.IGNORECASE,
    ),
    "service_connectivity_failure": re.compile(
        r"(?:ECONNREFUSED|connection refused|connect ECONNREFUSED|dial tcp.*connection refused|fetch failed)",
        re.IGNORECASE,
    ),
    "http_5xx": re.compile(
        r'"\s*(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+\S+\s+HTTP/\d\.\d"\s+5\d\d\b',
        re.IGNORECASE,
    ),
    "postgres_trust_auth": re.compile(
        r"enabling\s+[\"']?trust[\"']?\s+authentication\s+for\s+local\s+connections|trust.*authentication",
        re.IGNORECASE,
    ),
    "database_connection_error": re.compile(
        r"(?:ECONNREFUSED|connection refused|connect ECONNREFUSED|dial tcp.*:5432|database.*(down|unreachable))",
        re.IGNORECASE,
    ),
}
_MAX_LINES = 5000


def _detect_runtime_signals(text: str) -> tuple[str, ...]:
    found: list[str] = []
    for signal_id, pattern in _RUNTIME_SIGNAL_PATTERNS.items():
        if pattern.search(text):
            found.append(signal_id)
    return tuple(sorted(found))


def parse_pod_log(file_path: Path, *, app_group: str | None = None) -> PodLogSummary:
    pod_dir = file_path.parent
    per_container = pod_dir.parent.name == "pod-logs"
    group = app_group or (pod_dir.parent.parent.name if per_container else pod_dir.parent.name)
    pod_name = pod_dir.name if per_container else file_path.stem
    container_name = file_path.stem.removesuffix(".previous") if per_container else None

    try:
        text = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return PodLogSummary(
            app_group=group,
            pod_name=pod_name,
            container_name=container_name,
            file_path=str(file_path),
            line_count=0,
            levels={},
            empty=False,
            collection_state=CollectionState.FAILED,
            collection_error=f"{type(exc).__name__}: {exc}",
        )

    lines = text.splitlines()
    if len(lines) > _MAX_LINES:
        lines = lines[:_MAX_LINES]

    if not lines or not text.strip():
        return PodLogSummary(
            app_group=group,
            pod_name=pod_name,
            container_name=container_name,
            file_path=str(file_path),
            line_count=0,
            levels={},
            empty=True,
            collection_state=CollectionState.EMPTY,
        )

    levels: dict[str, int] = {}
    for line in lines:
        for match in _LOG_LEVEL_RE.finditer(line):
            level = match.group(1)
            if level == "WARNING":
                level = "WARN"
            levels[level] = levels.get(level, 0) + 1

    return PodLogSummary(
        app_group=group,
        pod_name=pod_name,
        container_name=container_name,
        file_path=str(file_path),
        line_count=len(lines),
        levels=levels,
        empty=False,
        runtime_signals=_detect_runtime_signals(text),
    )
