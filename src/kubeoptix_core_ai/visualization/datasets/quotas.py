"""Parsing helpers for observed Kubernetes resource quota quantities."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_QUOTA_FACTORS = {
    "": Decimal(1),
    "m": Decimal("0.001"),
    "k": Decimal(1_000),
    "M": Decimal(1_000_000),
    "G": Decimal(1_000_000_000),
    "T": Decimal(1_000_000_000_000),
    "P": Decimal(1_000_000_000_000_000),
    "E": Decimal(1_000_000_000_000_000_000),
    "Ki": Decimal(1024),
    "Mi": Decimal(1024**2),
    "Gi": Decimal(1024**3),
    "Ti": Decimal(1024**4),
    "Pi": Decimal(1024**5),
    "Ei": Decimal(1024**6),
}


def parse_quota_quantity(raw: str) -> Decimal | None:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([A-Za-z]*)", raw.strip())
    if match is None:
        return None
    factor = _QUOTA_FACTORS.get(match.group(2))
    if factor is None:
        return None
    try:
        return Decimal(match.group(1)) * factor
    except InvalidOperation:
        return None
