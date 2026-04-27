"""SFTP sink for target-sftp."""

from __future__ import annotations

import io
import logging
import posixpath
import uuid
from datetime import datetime, timezone
from typing import Any

from singer_sdk.sinks import BatchSink

from target_sftp.client import mkdir_p, sftp_session
from target_sftp.serializers import serialize_csv, serialize_jsonl

logger = logging.getLogger(__name__)


class SFTPSink(BatchSink):
    """Singer BatchSink that serializes records and uploads them to an SFTP server."""

    @property
    def max_size(self) -> int:
        """Return the configured batch size."""
        return self.config.get("batch_size", 10000)

    def _resolve_path(self, extension: str) -> str:
        """Render the path template and return the full remote POSIX path."""
        now = datetime.now(timezone.utc)
        short_uuid = str(uuid.uuid4())[:8]

        variables = {
            "stream_name": self.stream_name,
            "date": now.strftime("%Y-%m-%d"),
            "datestamp": now.strftime("%Y%m%d"),
            "timestamp": str(int(now.timestamp() * 1000)),
            "year": now.strftime("%Y"),
            "month": now.strftime("%m"),
            "day": now.strftime("%d"),
            "uuid": short_uuid,
            "extension": extension,
        }

        template = self.config.get(
            "path_template",
            "{stream_name}/{datestamp}-{timestamp}.{extension}",
        )
        rendered = template.format(**variables)

        base = self.config.get("destination_path", "/").rstrip("/") or "/"
        return posixpath.join(base, rendered)

    def _serialize(self, records: list[dict]) -> tuple[bytes, str]:
        """Serialize records to bytes and return (data, extension)."""
        file_format = self.config.get("file_format", "jsonl")
        if file_format == "csv":
            delimiter = self.config.get("csv_delimiter", ",")
            return serialize_csv(records, delimiter=delimiter), "csv"
        return serialize_jsonl(records), "jsonl"

    def process_batch(self, context: dict) -> None:
        """Upload the current batch of records to the SFTP server."""
        records: list[dict] = context.get("records", [])
        if not records:
            logger.debug("Empty batch for stream '%s', skipping upload.", self.stream_name)
            return

        data, extension = self._serialize(records)
        remote_path = self._resolve_path(extension)
        remote_dir = posixpath.dirname(remote_path)
        byte_size = len(data)

        logger.info(
            "Uploading %d records (%d bytes) to '%s'",
            len(records),
            byte_size,
            remote_path,
        )

        atomic = self.config.get("atomic_write", True)
        create_dirs = self.config.get("create_destination_path", True)
        chmod_mode = self.config.get("file_chmod", 0o644)

        with sftp_session(self.config) as sftp:
            if create_dirs:
                mkdir_p(sftp, remote_dir)

            buf = io.BytesIO(data)

            if atomic:
                tmp_path = remote_path + ".tmp"
                logger.debug("Atomic write: uploading to temp path '%s'", tmp_path)
                sftp.putfo(buf, tmp_path)
                _safe_chmod(sftp, tmp_path, chmod_mode)
                logger.debug("Renaming '%s' → '%s'", tmp_path, remote_path)
                sftp.rename(tmp_path, remote_path)
            else:
                sftp.putfo(buf, remote_path)
                _safe_chmod(sftp, remote_path, chmod_mode)

        logger.info("Upload complete: '%s'", remote_path)


def _safe_chmod(sftp: Any, remote_path: str, mode: int) -> None:
    """Attempt to chmod a remote file, warning if the server rejects it."""
    try:
        sftp.chmod(remote_path, mode)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Could not chmod '%s' to %o: %s. Some SFTP servers do not support this operation.",
            remote_path,
            mode,
            exc,
        )
