"""Record serializers for target-sftp."""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def _default_serializer(obj: Any) -> str:
    """Fallback serializer for non-JSON-serializable types."""
    return str(obj)


def serialize_jsonl(records: list[dict]) -> bytes:
    """Serialize a list of records to newline-delimited JSON (JSONL) bytes."""
    lines = [
        json.dumps(record, default=_default_serializer, ensure_ascii=False)
        for record in records
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def serialize_csv(records: list[dict], delimiter: str = ",") -> bytes:
    """Serialize a list of records to CSV bytes with a header row.

    Column order is derived from the union of all record keys, preserving
    insertion order (Python 3.7+ dict ordering).
    """
    if not records:
        return b""

    # Build ordered fieldnames from all records so sparse rows are handled
    fieldnames: list[str] = []
    seen: set[str] = set()
    for record in records:
        for key in record:
            if key not in seen:
                fieldnames.append(key)
                seen.add(key)

    def _flatten(record: dict) -> dict:
        """JSON-encode any nested dict/list values so CSV cells stay readable."""
        return {
            k: json.dumps(v, default=_default_serializer, ensure_ascii=False)
            if isinstance(v, (dict, list))
            else v
            for k, v in record.items()
        }

    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=fieldnames,
        delimiter=delimiter,
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(_flatten(r) for r in records)
    return buf.getvalue().encode("utf-8")
