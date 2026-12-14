"""Tests for the Kite auth module — all HTTP faked via the transport hook."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analyzer.stocks.auth import (
    KiteAuthClient,
    KiteAuthError,
    KiteCredentials,
    load_kite_credentials,
    save_access_token,
)

CREDENTIALS = KiteCredentials(api_key="test_key", api_secret="test_secret")


class TestChecksum:
    """The SHA256(api_key + request_token + api_secret) formula."""

    def test_known_vector(self) -> None:
        import hashlib

        expected = hashlib.sha256(b"test_keytoken123test_secret").hexdigest()
        assert CREDENTIALS.checksum("token123") == expected

    def test_changes_with_request_token(self) -> None:
        assert CREDENTIALS.checksum("a") != CREDENTIALS.checksum("b")


class TestLoginUrl:
    def test_contains_api_key(self) -> None:
        client = KiteAuthClient(CREDENTIALS)
        assert client.login_url == "https://kite.trade/connect/login?api_key=test_key"


class TestExchangeRequestToken:
    """exchange_request_token over a scripted transport."""

    @staticmethod
    def fake_transport(status: int, data: dict | None = None, body_text: str = ""):
        """Build a transport returning a canned response."""

        def transport(url: str, body: str, headers: dict[str, str]) -> tuple[int, str]:
            transport.calls.append({"url": url, "body": body, "headers": headers})
            payload = json.dumps({"status": "success", "data": data or {}}) if data is not None else body_text
            return status, payload

        transport.calls = []
        return transport

    def test_success_returns_session_and_sends_checksum(self) -> None:
        transport = self.fake_transport(
            200,
            data={"access_token": "tok_abc", "user_id": "AB1234", "public_token": "pub"},
        )
        client = KiteAuthClient(CREDENTIALS, transport=transport)

        session = client.exchange_request_token(" req_999 ")

        assert session.access_token == "tok_abc"
        assert session.user_id == "AB1234"
        call = transport.calls[0]
        assert call["url"] == "https://api.kite.trade/session/token"
        assert call["headers"]["X-Kite-Version"] == "3"
        assert "request_token=req_999" in call["body"]
        assert f"checksum={CREDENTIALS.checksum('req_999')}" in call["body"]

    def test_whitespace_is_stripped_from_token(self) -> None:
        transport = self.fake_transport(200, data={"access_token": "tok"})
        client = KiteAuthClient(CREDENTIALS, transport=transport)
        session = client.exchange_request_token("  spaced  ")
        assert session.access_token == "tok"

    def test_empty_token_is_rejected_without_http(self) -> None:
        transport = self.fake_transport(200, data={"access_token": "tok"})
        client = KiteAuthClient(CREDENTIALS, transport=transport)
        with pytest.raises(KiteAuthError, match="non-empty"):
            client.exchange_request_token("   ")
        assert transport.calls == []

    def test_http_error_raises_with_status(self) -> None:
        transport = self.fake_transport(403, body_text='{"message": "bad checksum"}')
        client = KiteAuthClient(CREDENTIALS, transport=transport)
        with pytest.raises(KiteAuthError, match="403"):
            client.exchange_request_token("req")

    def test_malformed_body_raises(self) -> None:
        transport = self.fake_transport(200, body_text="not json")
        client = KiteAuthClient(CREDENTIALS, transport=transport)
        with pytest.raises(KiteAuthError, match="Unexpected"):
            client.exchange_request_token("req")

    def test_missing_access_token_raises(self) -> None:
        transport = self.fake_transport(200, data={"user_id": "AB1234"})
        client = KiteAuthClient(CREDENTIALS, transport=transport)
        with pytest.raises(KiteAuthError, match="Unexpected"):
            client.exchange_request_token("req")


class TestLoadCredentials:
    """load_kite_credentials reads from a .env file."""

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep KITE_* variables from leaking between tests via os.environ."""
        for var in ("KITE_API_KEY", "KITE_API_SECRET", "KITE_ACCESS_TOKEN"):
            monkeypatch.delenv(var, raising=False)

    def test_reads_key_and_secret(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("KITE_API_KEY=k1\nKITE_API_SECRET=s1\n")
        creds = load_kite_credentials(env)
        assert creds == KiteCredentials("k1", "s1")

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(KiteAuthError, match="not found"):
            load_kite_credentials(tmp_path / ".env")

    def test_missing_values_raise(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("KITE_API_KEY=k1\n")
        with pytest.raises(KiteAuthError, match="KITE_API_SECRET"):
            load_kite_credentials(env)


class TestSaveAccessToken:
    """save_access_token updates .env in place."""

    def test_replaces_commented_placeholder(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text(
            "KITE_API_KEY=k1\n# KITE_ACCESS_TOKEN=\nKITE_API_SECRET=s1\n"
        )
        save_access_token("tok_x", env)
        text = env.read_text()
        assert "KITE_ACCESS_TOKEN=tok_x" in text
        assert "# KITE_ACCESS_TOKEN=" not in text
        assert "KITE_API_SECRET=s1" in text  # untouched

    def test_replaces_existing_value(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("KITE_API_KEY=k1\nKITE_ACCESS_TOKEN=old\n")
        save_access_token("new", env)
        assert env.read_text().count("KITE_ACCESS_TOKEN=new") == 1
        assert "old" not in env.read_text()

    def test_appends_when_absent(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_text("KITE_API_KEY=k1\n")
        save_access_token("tok", env)
        assert env.read_text().endswith("KITE_ACCESS_TOKEN=tok\n")

    def test_missing_file_raises(self, tmp_path: Path) -> None:
        with pytest.raises(KiteAuthError):
            save_access_token("tok", tmp_path / ".env")
