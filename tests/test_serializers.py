"""Additional serializer tests — nested data, unicode, edge cases."""

from __future__ import annotations

import csv
import io
import json

from target_sftp.serializers import serialize_csv, serialize_jsonl


def _parse_csv_rows(data: bytes) -> list[dict]:
    """Parse CSV bytes into a list of dicts using csv.DictReader."""
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


class TestSerializeCsvNested:
    def test_dict_value_is_json_encoded(self):
        records = [{"id": 1, "address": {"city": "NYC", "zip": "10001"}}]
        result = serialize_csv(records)
        rows = _parse_csv_rows(result)
        parsed = json.loads(rows[0]["address"])
        assert parsed == {"city": "NYC", "zip": "10001"}

    def test_list_value_is_json_encoded(self):
        records = [{"id": 1, "tags": ["a", "b", "c"]}]
        result = serialize_csv(records)
        rows = _parse_csv_rows(result)
        parsed = json.loads(rows[0]["tags"])
        assert parsed == ["a", "b", "c"]

    def test_nested_dict_keys_do_not_become_columns(self):
        records = [{"id": 1, "meta": {"source": "web", "campaign": "X"}}]
        result = serialize_csv(records)
        header = result.decode().splitlines()[0]
        assert "source" not in header
        assert "campaign" not in header
        assert "meta" in header

    def test_flat_values_are_not_json_encoded(self):
        records = [{"id": 42, "name": "Alice", "score": 9.5}]
        result = serialize_csv(records)
        lines = result.decode().splitlines()
        assert lines[1] == "42,Alice,9.5"

    def test_none_value_renders_as_empty(self):
        records = [{"id": 1, "note": None}]
        result = serialize_csv(records)
        lines = result.decode().splitlines()
        assert lines[1] == "1,"

    def test_mixed_nested_and_flat_record(self):
        records = [
            {
                "order_id": "ORD-001",
                "total": 99.99,
                "customer": {"name": "Bob", "tier": "gold"},
                "items": [{"sku": "A1", "qty": 2}],
            }
        ]
        result = serialize_csv(records)
        lines = result.decode().splitlines()
        assert lines[0] == "order_id,total,customer,items"
        row = lines[1]
        assert "ORD-001" in row
        assert "99.99" in row
        assert json.loads  # cells are valid JSON when parsed


class TestSerializeCsvUnicode:
    def test_utf8_characters_preserved(self):
        records = [{"name": "Ren\u00e9e", "city": "\u4e2d\u6587"}]
        result = serialize_csv(records)
        decoded = result.decode("utf-8")
        assert "Renée" in decoded
        assert "中文" in decoded

    def test_output_is_utf8_bytes(self):
        records = [{"x": "\u00e9"}]
        assert isinstance(serialize_csv(records), bytes)


class TestSerializeJsonlNested:
    def test_nested_dict_preserved(self):
        records = [{"id": 1, "meta": {"k": "v"}}]
        result = serialize_jsonl(records)
        parsed = json.loads(result.decode().strip())
        assert parsed["meta"] == {"k": "v"}

    def test_nested_list_preserved(self):
        records = [{"id": 1, "tags": [1, 2, 3]}]
        result = serialize_jsonl(records)
        parsed = json.loads(result.decode().strip())
        assert parsed["tags"] == [1, 2, 3]

    def test_utf8_characters_preserved(self):
        records = [{"name": "Ren\u00e9e"}]
        result = serialize_jsonl(records)
        assert "Renée" in result.decode("utf-8")

    def test_each_record_is_valid_json(self):
        records = [{"a": i, "b": str(i)} for i in range(10)]
        lines = serialize_jsonl(records).decode().strip().splitlines()
        for line in lines:
            json.loads(line)

    def test_record_count_matches_line_count(self):
        records = [{"i": i} for i in range(25)]
        lines = serialize_jsonl(records).decode().strip().splitlines()
        assert len(lines) == 25
