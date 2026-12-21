"""Foxglove links. Pure functions: no network, no account needed to build one.

Parameters follow https://docs.foxglove.dev/docs/visualization/shareable-links
(read 2026-12-21). Not yet opened against a live account.
"""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlencode

BASE = "https://app.foxglove.dev/~/view"


def rfc3339(ns: int) -> str:
    """Exact nanoseconds. datetime alone would drop the last three digits."""
    sec, frac = divmod(ns, 1_000_000_000)
    return datetime.fromtimestamp(sec, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:09d}Z"


def recording_key(run_id: str, job_id: str, attempt: int) -> str:
    """Unique per attempt: Foxglove de-duplicates uploads that share a key."""
    return f"refault/{run_id}/{job_id}/{attempt}"


def failure_link(key: str, at_ns: int, layout_id: str | None = None) -> str:
    q = [("ds", "foxglove-stream"), ("ds.recordingKey", key), ("time", rfc3339(at_ns))]
    if layout_id:
        q.append(("layoutId", layout_id))
    return f"{BASE}?{urlencode(q)}"


def source_link(recording_id: str, at_ns: int, layout_id: str | None = None) -> str:
    q = [("ds", "foxglove-stream"), ("ds.recordingId", recording_id), ("time", rfc3339(at_ns))]
    if layout_id:
        q.append(("layoutId", layout_id))
    return f"{BASE}?{urlencode(q)}"


def compare_link(source_id: str, output_id: str, layout_id: str | None = None) -> str:
    """Needs both recording IDs, so only after the import completes. Comparison mode is a paid
    feature. It starts every source at zero, so a clipped output also needs ds.compareStart;
    that is left out until its sign is confirmed against a live account."""
    q = [("ds", "foxglove-stream"), ("ds.recordingId", source_id), ("ds.recordingId", output_id),
         ("ds.compare", "true")]
    if layout_id:
        q.append(("layoutId", layout_id))
    return f"{BASE}?{urlencode(q)}"
