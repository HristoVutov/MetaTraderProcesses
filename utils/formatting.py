"""Utility helpers for parsing numeric values and formatting output."""

from __future__ import annotations

import json
import re
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable, List, Optional


def safe_float(value: Any) -> Optional[float]:
    """Best-effort conversion of a value to float, returning None on failure."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        stripped = stripped.replace(",", "")
        try:
            return float(stripped)
        except ValueError:
            match = re.search(r"-?(?:\d+(?:\.\d*)?|\.\d+)", stripped)
            if match:
                with suppress(ValueError):
                    return float(match.group(0))
    return None


def strip_code_fences(text: str) -> str:
    """Remove triple-backtick code fences, keeping enclosed content."""
    fence = "`" * 3
    if fence not in text:
        return text

    cleaned_lines: List[str] = []
    capture = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(fence):
            capture = not capture
            continue
        if capture:
            cleaned_lines.append(line)

    if cleaned_lines:
        return "\n".join(cleaned_lines)

    fence_with_json = fence + "json"
    return text.replace(fence_with_json, "").replace(fence, "")


def extract_first_json_object(text: str) -> Optional[str]:
    """Return the first JSON object literal found in the given text, if any."""
    in_string = False
    escape = False
    start_index: Optional[int] = None
    brace_depth = 0

    for index, char in enumerate(text):
        if start_index is None:
            if char == "{":
                start_index = index
                brace_depth = 1
            continue

        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
            continue
        if char == "{":
            brace_depth += 1
            continue
        if char == "}":
            brace_depth -= 1
            if brace_depth == 0 and start_index is not None:
                return text[start_index : index + 1]

    return None


def serialize_datetime(value: datetime) -> str:
    """Serialise a datetime to an ISO-8601 UTC string."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def parse_datetime(value: Optional[str]) -> datetime:
    """Parse ISO-8601 datetimes, defaulting to now in UTC on failure."""
    if not value:
        return datetime.now(UTC)
    with suppress(ValueError):
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    return datetime.now(UTC)


def normalize_price(value: Optional[float], digits: int) -> Optional[float]:
    """Normalise a price to the broker's precision."""
    if value is None:
        return None
    quant = Decimal("1").scaleb(-digits)
    try:
        return float(Decimal(value).quantize(quant, rounding=ROUND_HALF_UP))
    except Exception:  # noqa: BLE001 - defensive fallback
        return float(value)


def format_float(value: Optional[float], digits: int = 5) -> str:
    """Format a float with trailing zero trimming."""
    if value is None:
        return "n/a"
    quant = Decimal("1").scaleb(-digits)
    formatted = f"{Decimal(value).quantize(quant, rounding=ROUND_HALF_UP):.{digits}f}"
    formatted = formatted.rstrip("0").rstrip(".")
    return formatted or "0"


def format_volume(value: Optional[float]) -> str:
    """Format lot sizes, trimming trailing zeros."""
    if value is None:
        return "n/a"
    formatted = (
        f"{Decimal(value).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):.2f}"
    )
    return formatted.rstrip("0").rstrip(".") if "." in formatted else formatted


def format_money(value: Optional[float]) -> str:
    """Format monetary values to two decimal places."""
    if value is None:
        return "n/a"
    amount = Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{amount:.2f}"


def format_float_list(values: Iterable[Optional[float]]) -> str:
    """Format a sequence of floats, skipping missing entries."""
    if isinstance(values, (str, bytes)):
        return str(values)
    formatted = [format_float(item) for item in values if item is not None]
    return ", ".join(formatted) if formatted else "n/a"

