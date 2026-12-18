"""Parser de Events (core/v1 e events.k8s.io)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from kubeoptix_core_ai.errors import ParseError
from kubeoptix_core_ai.models.inventory import EventSpec
from kubeoptix_core_ai.models.source import source_from_document
from kubeoptix_core_ai.parsers.base import load_yaml_file


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _timestamp_window(
    first: str | None,
    last: str | None,
    *,
    event: str | None,
) -> tuple[bool, str]:
    values = [value for value in (event, first, last) if value is not None]
    if not values:
        return (
            True,
            "Snapshot de Events; timestamps ausentes impedem delimitar a janela deste evento.",
        )
    try:
        parsed = {
            label: datetime.fromisoformat(value.replace("Z", "+00:00"))
            for label, value in (
                ("event", event),
                ("first", first),
                ("last", last),
            )
            if value is not None
        }
    except ValueError:
        return (
            False,
            "Snapshot de Events; timestamp inválido impede validar a janela temporal.",
        )
    if any(
        value.tzinfo is None or value.utcoffset() is None
        for value in parsed.values()
    ):
        return (
            False,
            "Snapshot de Events; timestamp sem fuso horário impede validar a janela temporal.",
        )
    if first is not None and last is not None:
        first_dt = parsed["first"]
        last_dt = parsed["last"]
        if last_dt < first_dt:
            return (
                False,
                "Snapshot de Events; lastTimestamp antecede firstTimestamp.",
            )
    if (
        event is not None
        and "last" in parsed
        and parsed["last"] < parsed["event"]
    ):
        return (
            False,
            "Snapshot de Events; eventTime ocorre após lastTimestamp.",
        )
    return (
        True,
        "Snapshot de Events; a evidência não garante continuidade nem persistência.",
    )


def parse_event(file_path: Path) -> EventSpec:
    """Interpreta um arquivo YAML de Event."""
    document = load_yaml_file(file_path)
    kind = document.get("kind")
    if kind != "Event":
        raise ParseError(f"kind esperado 'Event', encontrado {kind!r}", file_path=file_path)

    source = source_from_document(file_path, document)
    metadata = document.get("metadata") or {}
    involved = document.get("involvedObject") or document.get("regarding") or {}
    if not isinstance(involved, dict):
        involved = {}
    series = document.get("series") or {}
    if not isinstance(series, dict):
        series = {}

    first_timestamp = (
        document.get("firstTimestamp")
        or document.get("deprecatedFirstTimestamp")
        or series.get("firstObservedTime")
    )
    last_timestamp = (
        document.get("lastTimestamp")
        or document.get("deprecatedLastTimestamp")
        or series.get("lastObservedTime")
    )
    event_timestamp = document.get("eventTime")
    first_value = str(first_timestamp) if first_timestamp is not None else None
    last_value = str(last_timestamp) if last_timestamp is not None else None
    event_value = str(event_timestamp) if event_timestamp is not None else None
    temporal_valid, limitation = _timestamp_window(
        first_value,
        last_value,
        event=event_value,
    )

    name = str(metadata.get("name", file_path.stem))
    namespace = str(
        metadata.get("namespace")
        or involved.get("namespace")
        or source.namespace
        or ""
    )

    return EventSpec(
        name=name,
        namespace=namespace,
        event_type=str(document["type"]) if document.get("type") is not None else None,
        reason=str(document["reason"]) if document.get("reason") is not None else None,
        message=(
            str(document["message"])
            if document.get("message") is not None
            else str(document["note"])
            if document.get("note") is not None
            else None
        ),
        count=_optional_int(
            document.get("count")
            if document.get("count") is not None
            else document.get("deprecatedCount")
            if document.get("deprecatedCount") is not None
            else series.get("count")
        ),
        involved_kind=str(involved["kind"]) if involved.get("kind") is not None else None,
        involved_name=str(involved["name"]) if involved.get("name") is not None else None,
        first_timestamp=first_value,
        last_timestamp=last_value,
        event_timestamp=event_value,
        temporal_window_valid=temporal_valid,
        limitation=limitation,
        source=source,
    )
