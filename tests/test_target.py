"""Tests for target-sftp."""

from __future__ import annotations

import io
import json
from contextlib import contextmanager
from datetime import datetime, timezone
from unittest.mock import MagicMock, call, patch

import pytest

from target_sftp.client import mkdir_p
from target_sftp.serializers import serialize_csv, serialize_jsonl


MINIMAL_CONFIG = {
    "host": "sftp.example.com",
    "username": "user",
    "password": "secret",
    "skip_host_key_verification": True,
}


def _make_sink(extra_config: dict | None = None):
    """Instantiate an SFTPSink with a mocked target and merged config."""
    from target_sftp.sinks import SFTPSink

    config = {**MINIMAL_CONFIG, **(extra_config or {})}

    target_mock = MagicMock()
    target_mock.config = config
    target_mock.logger = MagicMock()

    sink = SFTPSink.__new__(SFTPSink)
    sink._config = config
    sink.stream_name = "test_stream"
    sink.logger = MagicMock()
    return sink


class TestSerializeJsonl:
    def test_basic_records(self):
        records = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]
        result = serialize_jsonl(records)
        lines = result.decode("utf-8").strip().splitlines()
        assert len(lines) == 2
        assert json.loads(lines[0]) == {"id": 1, "name": "Alice"}
        assert json.loads(lines[1]) == {"id": 2, "name": "Bob"}

    def test_output_is_bytes(self):
        assert isinstance(serialize_jsonl([{"a": 1}]), bytes)

    def test_non_serializable_types_use_str(self):
        from datetime import date

        records = [{"d": date(2024, 1, 1)}]
        result = serialize_jsonl(records)
        parsed = json.loads(result.decode().strip())
        assert parsed["d"] == "2024-01-01"

    def test_trailing_newline(self):
        result = serialize_jsonl([{"x": 1}])
        assert result.endswith(b"\n")

    def test_empty_list(self):
        result = serialize_jsonl([])
        # Empty list produces a single trailing newline (join of empty list + "\n")
        assert result == b"\n"


class TestSerializeCsv:
    def test_header_and_rows(self):
        records = [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}]
        result = serialize_csv(records)
        lines = result.decode("utf-8").splitlines()
        assert lines[0] == "id,name"
        assert lines[1] == "1,Alice"
        assert lines[2] == "2,Bob"

    def test_output_is_bytes(self):
        assert isinstance(serialize_csv([{"a": 1}]), bytes)

    def test_custom_delimiter(self):
        records = [{"a": 1, "b": 2}]
        result = serialize_csv(records, delimiter="\t")
        lines = result.decode().splitlines()
        assert lines[0] == "a\tb"
        assert lines[1] == "1\t2"

    def test_empty_list_returns_empty_bytes(self):
        assert serialize_csv([]) == b""

    def test_sparse_records_get_empty_cells(self):
        records = [{"a": 1, "b": 2}, {"a": 3}]
        result = serialize_csv(records)
        lines = result.decode().splitlines()
        assert lines[0] == "a,b"
        assert lines[1] == "1,2"
        assert lines[2] == "3,"


class TestMkdirP:
    def test_creates_nested_directories(self):
        sftp = MagicMock()
        sftp.stat.side_effect = FileNotFoundError

        mkdir_p(sftp, "/a/b/c")

        assert sftp.mkdir.call_count == 3
        sftp.mkdir.assert_any_call("/a")
        sftp.mkdir.assert_any_call("/a/b")
        sftp.mkdir.assert_any_call("/a/b/c")

    def test_skips_existing_directories(self):
        sftp = MagicMock()
        # stat succeeds (directory exists) for all paths
        sftp.stat.return_value = MagicMock()

        mkdir_p(sftp, "/a/b/c")

        sftp.mkdir.assert_not_called()

    def test_creates_only_missing_leaf(self):
        sftp = MagicMock()

        def stat_side_effect(path):
            if path in ("/a", "/a/b"):
                return MagicMock()
            raise FileNotFoundError(path)

        sftp.stat.side_effect = stat_side_effect

        mkdir_p(sftp, "/a/b/c")

        sftp.mkdir.assert_called_once_with("/a/b/c")

    def test_root_path_is_noop(self):
        sftp = MagicMock()
        mkdir_p(sftp, "/")
        sftp.stat.assert_not_called()
        sftp.mkdir.assert_not_called()

    def test_empty_path_is_noop(self):
        sftp = MagicMock()
        mkdir_p(sftp, "")
        sftp.stat.assert_not_called()
        sftp.mkdir.assert_not_called()


class TestResolvePath:
    def test_default_template_contains_stream_name(self):
        sink = _make_sink()
        path = sink._resolve_path("jsonl")
        assert "test_stream" in path

    def test_default_template_contains_extension(self):
        sink = _make_sink()
        path = sink._resolve_path("csv")
        assert path.endswith(".csv")

    def test_custom_template_all_variables(self):
        template = (
            "{stream_name}/{year}/{month}/{day}/"
            "{date}/{datestamp}/{timestamp}/{uuid}.{extension}"
        )
        sink = _make_sink({"path_template": template})

        fixed_now = datetime(2024, 6, 15, 12, 30, 45, tzinfo=timezone.utc)
        with patch("target_sftp.sinks.datetime") as mock_dt, \
             patch("target_sftp.sinks.uuid") as mock_uuid:
            mock_dt.now.return_value = fixed_now
            mock_uuid.uuid4.return_value = MagicMock(__str__=lambda s: "abcd1234-xxxx")

            path = sink._resolve_path("jsonl")

        assert "test_stream" in path
        assert "2024" in path
        assert "06" in path
        assert "15" in path
        assert "2024-06-15" in path
        assert "20240615" in path
        # {timestamp} should be a Unix epoch integer string
        expected_unix_ts = str(int(fixed_now.timestamp() * 1000))
        assert expected_unix_ts in path
        assert path.endswith(".jsonl")

    def test_destination_path_prepended(self):
        sink = _make_sink({"destination_path": "/uploads/data"})
        path = sink._resolve_path("jsonl")
        assert path.startswith("/uploads/data/")

    def test_default_destination_path_is_root(self):
        sink = _make_sink()
        path = sink._resolve_path("jsonl")
        assert path.startswith("/")

    def test_no_double_slashes(self):
        sink = _make_sink({"destination_path": "/uploads/"})
        path = sink._resolve_path("jsonl")
        assert "//" not in path


class TestProcessBatch:
    def _mock_sftp_session(self):
        """Return a context manager that yields a mock SFTPClient."""
        mock_sftp = MagicMock()

        @contextmanager
        def _session(config):
            yield mock_sftp

        return _session, mock_sftp

    def test_atomic_write_uses_putfo_and_rename(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink({"atomic_write": True})

        records = [{"id": i} for i in range(5)]

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})

        mock_sftp.putfo.assert_called_once()
        # putfo target must be the .tmp path
        tmp_path = mock_sftp.putfo.call_args[0][1]
        assert tmp_path.endswith(".tmp")
        # rename must be called to the final path (without .tmp)
        mock_sftp.rename.assert_called_once()
        rename_args = mock_sftp.rename.call_args[0]
        assert rename_args[0] == tmp_path
        assert rename_args[1] == tmp_path[: -len(".tmp")]

    def test_non_atomic_write_skips_rename(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink({"atomic_write": False})

        records = [{"id": 1}]

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})

        mock_sftp.putfo.assert_called_once()
        mock_sftp.rename.assert_not_called()

    def test_putfo_receives_bytes_io(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink({"atomic_write": False})

        records = [{"val": "hello"}]

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})

        buf_arg = mock_sftp.putfo.call_args[0][0]
        assert isinstance(buf_arg, io.BytesIO)

    def test_mkdir_p_called_when_create_destination_path_true(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink({"create_destination_path": True, "destination_path": "/out"})

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p") as mock_mkdir:
            sink.process_batch({"records": [{"x": 1}]})

        mock_mkdir.assert_called_once()

    def test_mkdir_p_not_called_when_disabled(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink({"create_destination_path": False})

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p") as mock_mkdir:
            sink.process_batch({"records": [{"x": 1}]})

        mock_mkdir.assert_not_called()

    def test_empty_batch_skips_upload(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink()

        with patch("target_sftp.sinks.sftp_session", session_cm) as mock_cm:
            sink.process_batch({"records": []})

        # sftp_session should never be entered for an empty batch
        mock_sftp.putfo.assert_not_called()

    def test_csv_format_dispatched_correctly(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        sink = _make_sink({"file_format": "csv", "atomic_write": False})

        records = [{"a": 1, "b": 2}]

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})

        buf_arg: io.BytesIO = mock_sftp.putfo.call_args[0][0]
        content = buf_arg.read().decode("utf-8")
        assert "a,b" in content

    def test_chmod_failure_is_logged_as_warning_not_exception(self):
        session_cm, mock_sftp = self._mock_sftp_session()
        mock_sftp.chmod.side_effect = OSError("permission denied")
        sink = _make_sink({"atomic_write": False})

        records = [{"id": 1}]

        # Should not raise
        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})
