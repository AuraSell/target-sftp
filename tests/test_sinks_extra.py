"""Additional sink tests — max_size, _serialize, mkdir_p path, batch file format."""

from __future__ import annotations

import io
import json
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from target_sftp.serializers import serialize_csv, serialize_jsonl


MINIMAL_CONFIG = {
    "host": "sftp.example.com",
    "username": "user",
    "password": "secret",
    "skip_host_key_verification": True,
}


def _make_sink(extra_config: dict | None = None):
    from target_sftp.sinks import SFTPSink

    config = {**MINIMAL_CONFIG, **(extra_config or {})}
    sink = SFTPSink.__new__(SFTPSink)
    sink._config = config
    sink.stream_name = "test_stream"
    sink.logger = MagicMock()
    return sink


def _mock_sftp_session():
    mock_sftp = MagicMock()

    @contextmanager
    def _session(config):
        yield mock_sftp

    return _session, mock_sftp


class TestMaxSize:
    def test_default_is_10000(self):
        sink = _make_sink()
        assert sink.max_size == 10000

    def test_reads_batch_size_from_config(self):
        sink = _make_sink({"batch_size": 500})
        assert sink.max_size == 500

    def test_batch_size_1(self):
        sink = _make_sink({"batch_size": 1})
        assert sink.max_size == 1


class TestSerializeDispatch:
    def test_jsonl_format_returns_jsonl_extension(self):
        sink = _make_sink({"file_format": "jsonl"})
        data, ext = sink._serialize([{"a": 1}])
        assert ext == "jsonl"

    def test_csv_format_returns_csv_extension(self):
        sink = _make_sink({"file_format": "csv"})
        data, ext = sink._serialize([{"a": 1}])
        assert ext == "csv"

    def test_jsonl_output_is_valid_json(self):
        sink = _make_sink({"file_format": "jsonl"})
        data, _ = sink._serialize([{"x": 1}, {"x": 2}])
        lines = data.decode().strip().splitlines()
        assert all(json.loads(line) for line in lines)

    def test_csv_output_has_header(self):
        sink = _make_sink({"file_format": "csv"})
        data, _ = sink._serialize([{"col1": "a", "col2": "b"}])
        first_line = data.decode().splitlines()[0]
        assert first_line == "col1,col2"

    def test_default_format_is_jsonl(self):
        sink = _make_sink()
        _, ext = sink._serialize([{"z": 1}])
        assert ext == "jsonl"

    def test_csv_uses_configured_delimiter(self):
        sink = _make_sink({"file_format": "csv", "csv_delimiter": "\t"})
        data, _ = sink._serialize([{"a": 1, "b": 2}])
        lines = data.decode().splitlines()
        assert "\t" in lines[0]


class TestProcessBatchMkdirPath:
    def test_mkdir_p_receives_directory_of_resolved_path(self):
        """mkdir_p should be called with the directory part of the remote path."""
        session_cm, mock_sftp = _mock_sftp_session()
        sink = _make_sink({
            "destination_path": "/data",
            "path_template": "{stream_name}/file.{extension}",
            "create_destination_path": True,
            "atomic_write": False,
        })

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p") as mock_mkdir:
            sink.process_batch({"records": [{"id": 1}]})

        mkdir_path = mock_mkdir.call_args[0][1]
        assert mkdir_path == "/data/test_stream"

    def test_process_batch_passes_sftp_to_mkdir_p(self):
        session_cm, mock_sftp = _mock_sftp_session()
        sink = _make_sink({"create_destination_path": True})

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p") as mock_mkdir:
            sink.process_batch({"records": [{"id": 1}]})

        mkdir_sftp_arg = mock_mkdir.call_args[0][0]
        assert mkdir_sftp_arg is mock_sftp


class TestProcessBatchContent:
    def test_uploaded_jsonl_content_matches_records(self):
        session_cm, mock_sftp = _mock_sftp_session()
        sink = _make_sink({"file_format": "jsonl", "atomic_write": False})
        records = [{"id": 1, "val": "hello"}, {"id": 2, "val": "world"}]

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})

        buf: io.BytesIO = mock_sftp.putfo.call_args[0][0]
        lines = buf.read().decode().strip().splitlines()
        assert len(lines) == 2
        assert json.loads(lines[0]) == {"id": 1, "val": "hello"}

    def test_uploaded_csv_content_matches_records(self):
        session_cm, mock_sftp = _mock_sftp_session()
        sink = _make_sink({"file_format": "csv", "atomic_write": False})
        records = [{"name": "Alice", "score": 10}]

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": records})

        buf: io.BytesIO = mock_sftp.putfo.call_args[0][0]
        lines = buf.read().decode().splitlines()
        assert lines[0] == "name,score"
        assert lines[1] == "Alice,10"

    def test_atomic_path_ends_with_tmp_before_rename(self):
        session_cm, mock_sftp = _mock_sftp_session()
        sink = _make_sink({"atomic_write": True})

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": [{"x": 1}]})

        upload_path = mock_sftp.putfo.call_args[0][1]
        final_path = mock_sftp.rename.call_args[0][1]
        assert upload_path == final_path + ".tmp"

    def test_file_chmod_passed_to_chmod(self):
        session_cm, mock_sftp = _mock_sftp_session()
        sink = _make_sink({"atomic_write": False, "file_chmod": 0o600})

        with patch("target_sftp.sinks.sftp_session", session_cm), \
             patch("target_sftp.sinks.mkdir_p"):
            sink.process_batch({"records": [{"x": 1}]})

        chmod_mode = mock_sftp.chmod.call_args[0][1]
        assert chmod_mode == 0o600
