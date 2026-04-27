"""Singer target definition for target-sftp."""

from __future__ import annotations

from singer_sdk import Target
from singer_sdk import typing as th

from target_sftp.sinks import SFTPSink


class TargetSFTP(Target):
    """Singer target that uploads records as files to an SFTP server."""

    name = "target-sftp"
    default_sink_class = SFTPSink

    config_jsonschema = th.PropertiesList(
        th.Property(
            "host",
            th.StringType,
            required=True,
            description="Hostname or IP address of the SFTP server.",
        ),
        th.Property(
            "port",
            th.IntegerType,
            default=22,
            description="SSH port of the SFTP server.",
        ),
        th.Property(
            "username",
            th.StringType,
            required=True,
            description="Username for SSH authentication.",
        ),
        th.Property(
            "password",
            th.StringType,
            secret=True,
            description="Password for password-based SSH authentication.",
        ),
        th.Property(
            "private_key",
            th.StringType,
            secret=True,
            description=(
                "PEM-encoded private key as a raw string (not a file path). "
                "Supports Ed25519, ECDSA, and RSA key types."
            ),
        ),
        th.Property(
            "private_key_passphrase",
            th.StringType,
            secret=True,
            description="Passphrase to decrypt the private key, if encrypted.",
        ),
        th.Property(
            "host_key",
            th.StringType,
            description=(
                "Expected server host key in '<key-type> <base64>' format, "
                "e.g. 'ssh-ed25519 AAAA...'. When provided, the connection is "
                "rejected if the server presents a different key."
            ),
        ),
        th.Property(
            "skip_host_key_verification",
            th.BooleanType,
            default=False,
            description=(
                "Disable host key verification. INSECURE — for development use only."
            ),
        ),
        th.Property(
            "destination_path",
            th.StringType,
            default="/",
            description="Base remote directory for uploaded files.",
        ),
        th.Property(
            "path_template",
            th.StringType,
            default="{stream_name}/{datestamp}-{timestamp}.{extension}",
            description=(
                "Template for the remote file path relative to destination_path. "
                "Supported variables: {stream_name}, {date}, {datestamp}, "
                "{timestamp}, {year}, {month}, {day}, {uuid}, {extension}."
            ),
        ),
        th.Property(
            "file_format",
            th.StringType,
            default="jsonl",
            allowed_values=["jsonl", "csv"],
            description="Output file format. One of: jsonl, csv.",
        ),
        th.Property(
            "csv_delimiter",
            th.StringType,
            default=",",
            description="Field delimiter for CSV output.",
        ),
        th.Property(
            "batch_size",
            th.IntegerType,
            default=10000,
            description="Maximum number of records per uploaded file.",
        ),
        th.Property(
            "atomic_write",
            th.BooleanType,
            default=True,
            description=(
                "Write to a .tmp file and rename on completion to prevent "
                "consumers from reading partial files."
            ),
        ),
        th.Property(
            "create_destination_path",
            th.BooleanType,
            default=True,
            description=(
                "Automatically create missing remote directories (mkdir -p) "
                "before uploading."
            ),
        ),
        th.Property(
            "file_chmod",
            th.IntegerType,
            default=0o644,
            description="POSIX permission bits applied to uploaded files (octal integer).",
        ),
        th.Property(
            "timeout",
            th.IntegerType,
            default=30,
            description="SSH connection timeout in seconds.",
        ),
    ).to_dict()


if __name__ == "__main__":
    TargetSFTP.cli()
