"""Tests for target_sftp.client."""

from __future__ import annotations

import base64
import io
import logging
from contextlib import contextmanager
from unittest.mock import MagicMock, call, patch

import paramiko
import pytest

from target_sftp.client import _add_host_key, _load_private_key, mkdir_p, sftp_session


@pytest.fixture(scope="module")
def rsa_pem() -> str:
    """Return a fresh unencrypted RSA private key in PEM format."""
    key = paramiko.RSAKey.generate(2048)
    buf = io.StringIO()
    key.write_private_key(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def ecdsa_pem() -> str:
    """Return a fresh unencrypted ECDSA private key in PEM format."""
    key = paramiko.ECDSAKey.generate()
    buf = io.StringIO()
    key.write_private_key(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def ecdsa_host_key_str() -> str:
    """Return a valid ecdsa-sha2-nistp256 host key string for testing."""
    key = paramiko.ECDSAKey.generate()
    return f"ecdsa-sha2-nistp256 {base64.b64encode(key.asbytes()).decode()}"


def _mock_ssh_client():
    """Build a fully wired mock SSHClient that mimics paramiko's API."""
    mock_transport = MagicMock()
    mock_sftp = MagicMock()
    mock_client = MagicMock()
    mock_client.get_transport.return_value = mock_transport
    mock_client.open_sftp.return_value = mock_sftp
    mock_client.get_host_keys.return_value = MagicMock()
    return mock_client, mock_transport, mock_sftp


class TestLoadPrivateKey:
    def test_loads_rsa_key(self, rsa_pem):
        key = _load_private_key(rsa_pem)
        assert isinstance(key, paramiko.RSAKey)

    def test_loads_ecdsa_key(self, ecdsa_pem):
        key = _load_private_key(ecdsa_pem)
        assert isinstance(key, paramiko.ECDSAKey)

    def test_invalid_pem_raises_value_error(self):
        with pytest.raises(ValueError, match="Unable to load private key"):
            _load_private_key("this is not a valid PEM key")

    def test_encrypted_rsa_key_with_correct_passphrase(self):
        key = paramiko.RSAKey.generate(2048)
        buf = io.StringIO()
        key.write_private_key(buf, password=b"s3cr3t")
        encrypted_pem = buf.getvalue()

        loaded = _load_private_key(encrypted_pem, passphrase="s3cr3t")
        assert isinstance(loaded, paramiko.RSAKey)

    def test_encrypted_rsa_key_wrong_passphrase_raises(self):
        key = paramiko.RSAKey.generate(2048)
        buf = io.StringIO()
        key.write_private_key(buf, password=b"correct")
        encrypted_pem = buf.getvalue()

        with pytest.raises(ValueError, match="Unable to load private key"):
            _load_private_key(encrypted_pem, passphrase="wrong")

    def test_no_passphrase_defaults_to_none(self, rsa_pem):
        key = _load_private_key(rsa_pem)
        assert key is not None

    def test_empty_string_raises(self):
        with pytest.raises(ValueError):
            _load_private_key("")


class TestAddHostKey:
    def test_adds_ecdsa_key_to_known_hosts(self, ecdsa_host_key_str):
        mock_client = MagicMock()
        host_keys = paramiko.HostKeys()
        mock_client.get_host_keys.return_value = host_keys

        _add_host_key(mock_client, "sftp.example.com", ecdsa_host_key_str)

        assert "sftp.example.com" in host_keys

    def test_malformed_key_only_one_part_raises(self):
        mock_client = MagicMock()
        with pytest.raises(ValueError, match="Invalid host_key format"):
            _add_host_key(mock_client, "sftp.example.com", "ssh-ed25519")

    def test_empty_string_raises(self):
        mock_client = MagicMock()
        with pytest.raises(ValueError):
            _add_host_key(mock_client, "sftp.example.com", "")

    def test_unsupported_key_type_raises(self):
        mock_client = MagicMock()
        with pytest.raises(ValueError, match="Unsupported host key type"):
            _add_host_key(mock_client, "sftp.example.com", "ssh-xyzzy AAAA")

    def test_rsa_host_key_accepted(self):
        rsa = paramiko.RSAKey.generate(2048)
        host_key_str = f"ssh-rsa {base64.b64encode(rsa.asbytes()).decode()}"

        mock_client = MagicMock()
        host_keys = paramiko.HostKeys()
        mock_client.get_host_keys.return_value = host_keys

        _add_host_key(mock_client, "sftp.example.com", host_key_str)
        assert "sftp.example.com" in host_keys


class TestSftpSession:
    def _base_config(self, **overrides) -> dict:
        return {
            "host": "sftp.example.com",
            "port": 22,
            "username": "user",
            "password": "secret",
            "skip_host_key_verification": True,
            **overrides,
        }

    def test_skip_verification_uses_auto_add_policy(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()
        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(self._base_config(skip_host_key_verification=True)):
                pass

        mock_client.set_missing_host_key_policy.assert_called_once()
        policy_arg = mock_client.set_missing_host_key_policy.call_args[0][0]
        assert isinstance(policy_arg, paramiko.AutoAddPolicy)

    def test_skip_verification_emits_warning(self, caplog):
        mock_client, _, _ = _mock_ssh_client()
        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with caplog.at_level(logging.WARNING, logger="target_sftp.client"):
                with sftp_session(self._base_config(skip_host_key_verification=True)):
                    pass

        assert any("DISABLED" in r.message for r in caplog.records)

    def test_explicit_host_key_uses_reject_policy(self, ecdsa_host_key_str):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()
        mock_client.get_host_keys.return_value = paramiko.HostKeys()

        config = self._base_config(
            skip_host_key_verification=False,
            host_key=ecdsa_host_key_str,
        )
        config.pop("password", None)
        config["private_key"] = None

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client), \
             patch("target_sftp.client._load_private_key", return_value=MagicMock()):
            config["password"] = "pw"
            with sftp_session(config):
                pass

        policies = [
            type(c[0][0]).__name__
            for c in mock_client.set_missing_host_key_policy.call_args_list
        ]
        assert "RejectPolicy" in policies

    def test_no_host_key_uses_reject_policy(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()
        config = self._base_config(
            skip_host_key_verification=False,
        )
        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(config):
                pass

        policy_arg = mock_client.set_missing_host_key_policy.call_args[0][0]
        assert isinstance(policy_arg, paramiko.RejectPolicy)

    def test_password_auth_passed_to_connect(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()
        config = self._base_config(password="hunter2")

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(config):
                pass

        connect_kwargs = mock_client.connect.call_args[1]
        assert connect_kwargs.get("password") == "hunter2"
        assert "pkey" not in connect_kwargs

    def test_private_key_auth_preferred_over_password(self, rsa_pem):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()
        config = self._base_config(
            password="also-present",
            private_key=rsa_pem,
        )

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(config):
                pass

        connect_kwargs = mock_client.connect.call_args[1]
        assert "pkey" in connect_kwargs
        assert "password" not in connect_kwargs

    def test_connect_uses_configured_port(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(self._base_config(port=2222)):
                pass

        connect_kwargs = mock_client.connect.call_args[1]
        assert connect_kwargs["port"] == 2222

    def test_connect_uses_configured_timeout(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(self._base_config(timeout=60)):
                pass

        connect_kwargs = mock_client.connect.call_args[1]
        assert connect_kwargs["timeout"] == 60

    def test_keepalive_set_on_transport(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(self._base_config()):
                pass

        mock_transport.set_keepalive.assert_called_once_with(30)

    def test_sftp_and_client_closed_on_clean_exit(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(self._base_config()):
                pass

        mock_sftp.close.assert_called_once()
        mock_client.close.assert_called_once()

    def test_sftp_and_client_closed_on_exception(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with pytest.raises(RuntimeError):
                with sftp_session(self._base_config()):
                    raise RuntimeError("boom")

        mock_sftp.close.assert_called_once()
        mock_client.close.assert_called_once()

    def test_yields_sftp_client(self):
        mock_client, mock_transport, mock_sftp = _mock_ssh_client()

        with patch("target_sftp.client.paramiko.SSHClient", return_value=mock_client):
            with sftp_session(self._base_config()) as sftp:
                assert sftp is mock_sftp
