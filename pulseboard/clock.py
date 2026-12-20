"""Работа со временем: единый источник времени для сервера и тестов."""
from __future__ import annotations

import datetime as dt
import time

UTC = dt.timezone.utc
ISO_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def iso_from_ts(ts):
    return dt.datetime.fromtimestamp(float(ts), UTC).strftime(ISO_FORMAT)


def now_iso(ts=None):
    return iso_from_ts(time.time() if ts is None else ts)


def parse_iso(text):
    if not isinstance(text, str):
        raise ValueError("Ожидалась строка ISO 8601")
    value = text.strip()
    if not value:
        raise ValueError("Пустая строка ISO 8601")
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.timestamp()


def is_valid_iso(text):
    try:
        parse_iso(text)
    except (TypeError, ValueError):
        return False
    return True
