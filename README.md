# target-sftp

A [Singer](https://www.singer.io/) target that receives RECORD messages from any tap and uploads them as files to an SFTP server. Built with the [Meltano Singer SDK](https://sdk.meltano.com/).

## Features

- Writes records as JSONL or CSV files to any SFTP-accessible server. Supports Atomic writes.
- Flexible path templating with per-stream partitioning by date, time, or run ID.
- Supports password auth and PEM-encoded private key auth (Ed25519, ECDSA, RSA).
- Automatic remote directory creation (`mkdir -p` behavior).
- Configurable host key verification with support for explicit known-host pinning.

## Requirements

- Python 3.9 or later
- [Meltano](https://meltano.com/) (optional, for use in a Meltano project)

## Installation

Install directly from the repository:

```bash
pip install -e .
```

Or add it to a Meltano project via `meltano.yml` with `pip_url: -e .`.

## Usage

### Standalone (Singer)

```bash
tap-some-source | target-sftp --config config.json
```

### With Meltano

```bash
meltano add loader target-sftp
meltano run tap-<source> target-sftp
```

## Configuration

All settings can be provided via a JSON config file or Meltano environment variables.

### Connection

| Setting | Type | Default | Description |
|---|---|---|---|
| `host` | string | required | Hostname or IP address of the SFTP server. |
| `port` | integer | `22` | SSH port of the SFTP server. |
| `username` | string | required | Username for SSH authentication. |

### Authentication

Provide either `password` or `private_key`. If both are present, the private key takes precedence.

| Setting | Type | Description |
|---|---|---|
| `password` | string (secret) | Password for password-based SSH authentication. |
| `private_key` | string (secret) | PEM-encoded private key as a raw string. Supports Ed25519, ECDSA, and RSA. |
| `private_key_passphrase` | string (secret) | Passphrase to decrypt the private key, if it is encrypted. |

### Host Key Verification

| Setting | Type | Default | Description |
|---|---|---|---|
| `host_key` | string | | Expected server host key in `<key-type> <base64>` format, e.g. `ssh-ed25519 AAAA...`. The connection is rejected if the server presents a different key. |
| `skip_host_key_verification` | boolean | `false` | Disable host key verification. Insecure; for development use only. |

### Output Path

| Setting | Type | Default | Description |
|---|---|---|---|
| `destination_path` | string | `/` | Base remote directory for uploaded files. |
| `path_template` | string | `{stream_name}/{datestamp}-{timestamp}.{extension}` | Template for the remote file path relative to `destination_path`. |

**Supported template variables:**

| Variable | Example | Description |
|---|---|---|
| `{stream_name}` | `orders` | Name of the Singer stream. |
| `{date}` | `2024-06-15` | UTC date in `YYYY-MM-DD` format. |
| `{datestamp}` | `20240615` | UTC date in `YYYYMMDD` format. |
| `{timestamp}` | `1718447445123` | Unix timestamp in milliseconds. |
| `{year}` | `2024` | UTC year. |
| `{month}` | `06` | UTC month (zero-padded). |
| `{day}` | `15` | UTC day (zero-padded). |
| `{uuid}` | `a1b2c3d4` | Short random identifier for the batch. |
| `{extension}` | `jsonl` | File extension matching the configured format. |

### Format

| Setting | Type | Default | Description |
|---|---|---|---|
| `file_format` | `jsonl` or `csv` | `jsonl` | Output file format. |
| `csv_delimiter` | string | `,` | Field delimiter for CSV output. |

### Behavior

| Setting | Type | Default | Description |
|---|---|---|---|
| `batch_size` | integer | `10000` | Maximum number of records per uploaded file. |
| `atomic_write` | boolean | `true` | Upload to a `.tmp` file and rename on completion. |
| `create_destination_path` | boolean | `true` | Automatically create missing remote directories before uploading. |
| `file_chmod` | integer | `420` (0o644) | POSIX permission bits applied to uploaded files. |
| `timeout` | integer | `30` | SSH connection timeout in seconds. |

## Example Config

```json
{
  "host": "sftp.example.com",
  "port": 22,
  "username": "deploy",
  "private_key": "-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----",
  "host_key": "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA...",
  "destination_path": "/data/incoming",
  "path_template": "{stream_name}/{year}/{month}/{day}/{datestamp}-{timestamp}-{uuid}.{extension}",
  "file_format": "jsonl",
  "batch_size": 5000,
  "atomic_write": true,
  "create_destination_path": true
}
```

## Development

Install the package and dev dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Run the test suite:

```bash
pytest
```

## License

Apache 2.0. See [LICENSE](LICENSE) for details.
