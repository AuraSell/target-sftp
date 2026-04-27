"""SFTP connection management for target-sftp."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Generator

import paramiko
from paramiko.sftp_client import SFTPClient

logger = logging.getLogger(__name__)


def _load_private_key(
    key_str: str,
    passphrase: str | None = None,
) -> paramiko.PKey:
    """Try Ed25519, ECDSA, then RSA key types and return the first that succeeds."""
    from io import StringIO

    password = passphrase.encode() if passphrase else None
    key_types = [
        ("Ed25519", paramiko.Ed25519Key),
        ("ECDSA", paramiko.ECDSAKey),
        ("RSA", paramiko.RSAKey),
    ]
    last_exc: Exception | None = None
    for name, key_cls in key_types:
        try:
            key = key_cls.from_private_key(StringIO(key_str), password=password)
            logger.debug("Loaded private key as %s", name)
            return key
        except (paramiko.SSHException, ValueError) as exc:
            last_exc = exc
            logger.debug("Not a %s key: %s", name, exc)

    raise ValueError(
        "Unable to load private key as Ed25519, ECDSA, or RSA. "
        "Ensure the value is a valid PEM-encoded private key string."
    ) from last_exc


def mkdir_p(sftp: SFTPClient, remote_path: str) -> None:
    """Recursively create remote directories (equivalent to mkdir -p)."""
    if remote_path in ("", "/"):
        return

    parts = remote_path.lstrip("/").split("/")
    prefix = "/" if remote_path.startswith("/") else ""
    current = prefix

    for part in parts:
        current = f"{current}/{part}" if current and current != "/" else f"/{part}"
        try:
            sftp.stat(current)
            logger.debug("Remote directory already exists: %s", current)
        except FileNotFoundError:
            logger.debug("Creating remote directory: %s", current)
            sftp.mkdir(current)


@contextmanager
def sftp_session(config: dict) -> Generator[SFTPClient, None, None]:
    """Context manager that yields a connected paramiko SFTPClient.

    Applies host key policy, auth method, and SSH keepalives based on config.
    Closes sftp and SSH connection on exit.
    """
    client = paramiko.SSHClient()
    client.load_system_host_keys()

    skip_verification = config.get("skip_host_key_verification", False)
    host_key_str = config.get("host_key")

    if skip_verification:
        logger.warning(
            "Host key verification is DISABLED (skip_host_key_verification=true). "
            "This is insecure and should only be used in development environments."
        )
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    elif host_key_str:
        _add_host_key(client, config["host"], host_key_str)
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        client.set_missing_host_key_policy(paramiko.RejectPolicy())

    connect_kwargs: dict = {
        "hostname": config["host"],
        "port": config.get("port", 22),
        "username": config["username"],
        "timeout": config.get("timeout", 30),
    }

    private_key_str = config.get("private_key")
    password = config.get("password")

    if private_key_str:
        passphrase = config.get("private_key_passphrase")
        connect_kwargs["pkey"] = _load_private_key(private_key_str, passphrase)
    elif password:
        connect_kwargs["password"] = password

    logger.info(
        "Connecting to SFTP: %s@%s:%s",
        config["username"],
        config["host"],
        config.get("port", 22),
    )
    client.connect(**connect_kwargs)

    transport = client.get_transport()
    if transport:
        transport.set_keepalive(30)

    logger.info("SFTP connection established.")
    sftp = client.open_sftp()
    try:
        yield sftp
    finally:
        sftp.close()
        client.close()
        logger.debug("SFTP connection closed.")


def _add_host_key(ssh_client: paramiko.SSHClient, hostname: str, host_key_str: str) -> None:
    """Parse a host key string and register it for the given hostname."""
    parts = host_key_str.strip().split()
    if len(parts) < 2:
        raise ValueError(
            f"Invalid host_key format '{host_key_str}'. "
            "Expected '<key-type> <base64-key>' e.g. 'ssh-ed25519 AAAA...'"
        )

    key_type = parts[0]
    key_data = parts[1]
    import base64

    raw = base64.b64decode(key_data)
    key_type_map = {
        "ssh-ed25519": paramiko.Ed25519Key,
        "ecdsa-sha2-nistp256": paramiko.ECDSAKey,
        "ecdsa-sha2-nistp384": paramiko.ECDSAKey,
        "ecdsa-sha2-nistp521": paramiko.ECDSAKey,
        "ssh-rsa": paramiko.RSAKey,
    }
    key_cls = key_type_map.get(key_type)
    if key_cls is None:
        raise ValueError(f"Unsupported host key type: {key_type}")

    host_key = key_cls(data=raw)
    ssh_client.get_host_keys().add(hostname, key_type, host_key)
    logger.debug("Registered host key for %s (%s)", hostname, key_type)
