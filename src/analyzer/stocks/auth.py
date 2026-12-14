"""Zerodha Kite Connect authentication.

This module ports the crude bot's login snippet (``auth.txt``) into the
analyzer as a small, testable client.  The flow is the standard Kite
Connect "request token" handshake:

    1. Send the user to ``login_url()`` in a browser.
    2. Kite redirects back with a one-time ``request_token``.
    3. ``exchange_request_token()`` POSTs
       ``SHA256(api_key + request_token + api_secret)`` to
       ``https://api.kite.trade/session/token``.
    4. The response carries the day's ``access_token``.

Secrets never live in source code: they are read from the ``.env`` file
(``KITE_API_KEY``, ``KITE_API_SECRET``; see ``.env.sample``).  The module
depends only on the standard library plus ``python-dotenv`` — the raw
``requests`` call of the snippet became a ``urllib`` transport that is
injectable, so tests run without any network access.

Security notes:
    * ``.env`` is git-ignored; commit only ``.env.sample`` (placeholders).
    * ``auth.txt`` in the repo root contains live credentials and is
      git-ignored too — treat it as local-only and consider rotating the
      API secret since it was pasted in plaintext.

Public API:
    KiteCredentials: the api_key/api_secret pair.
    KiteSession: the tokens returned by a successful login.
    KiteAuthError: raised for any authentication failure.
    KiteAuthClient: the handshake client.
    load_kite_credentials: read credentials from .env.
    main: interactive CLI helper (``uv run analyzer-kite-login``).
"""

from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
import os

#: Kite Connect REST endpoints.
LOGIN_BASE_URL = "https://kite.trade/connect/login"
SESSION_URL = "https://api.kite.trade/session/token"

#: Kite requires this header on every API call.
KITE_VERSION_HEADER = "3"

#: Default .env location: the repository root (parent of ``src``).
DEFAULT_ENV_PATH = Path(__file__).resolve().parents[3] / ".env"


class KiteAuthError(RuntimeError):
    """Raised when Kite authentication cannot be completed."""


@dataclass(frozen=True, slots=True)
class KiteCredentials:
    """The Kite Connect app credentials.

    Attributes:
        api_key: the app's public API key.
        api_secret: the app's secret, used only to sign the checksum.
    """

    api_key: str
    api_secret: str

    def checksum(self, request_token: str) -> str:
        """Compute the login checksum for ``request_token``.

        Args:
            request_token: the one-time token from the browser redirect.

        Returns:
            ``SHA256(api_key + request_token + api_secret)`` as hex.

        Examples:
            >>> KiteCredentials("key", "secret").checksum("tok")
            '...'
        """
        raw = f"{self.api_key}{request_token}{self.api_secret}"
        return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class KiteSession:
    """Tokens returned by a successful Kite login.

    Attributes:
        access_token: the day's API access token.
        user_id: the logged-in Zerodha user id (``""`` when absent).
        public_token: broker-assigned public token (``""`` when absent).
        raw: the full ``data`` payload from the response.
    """

    access_token: str
    user_id: str = ""
    public_token: str = ""
    raw: dict[str, object] | None = None


def load_kite_credentials(env_path: Path | None = None) -> KiteCredentials:
    """Read Kite credentials from the ``.env`` file.

    Args:
        env_path: explicit path to a ``.env`` file; defaults to the
            repository root's ``.env``.

    Returns:
        A :class:`KiteCredentials` with the values of ``KITE_API_KEY``
        and ``KITE_API_SECRET``.

    Raises:
        KiteAuthError: when the file or either variable is missing.
    """
    path = env_path or DEFAULT_ENV_PATH
    if not path.exists():
        raise KiteAuthError(
            f"{path} not found. Copy .env.sample to .env and add your "
            "KITE_API_KEY / KITE_API_SECRET."
        )
    load_dotenv(path)
    api_key = os.environ.get("KITE_API_KEY", "").strip()
    api_secret = os.environ.get("KITE_API_SECRET", "").strip()
    missing = [name for name, value in (("KITE_API_KEY", api_key), ("KITE_API_SECRET", api_secret)) if not value]
    if missing:
        raise KiteAuthError(f"Missing {', '.join(missing)} in {path}")
    return KiteCredentials(api_key=api_key, api_secret=api_secret)


def load_kite_api_session(env_path: Path | None = None) -> tuple[str, str]:
    """Read the API key and the day's access token from the ``.env`` file.

    Args:
        env_path: explicit path to a ``.env`` file; defaults to the
            repository root's ``.env``.

    Returns:
        ``(api_key, access_token)`` — the pair the REST adapters need
        in their ``Authorization: token key:token`` header.

    Raises:
        KiteAuthError: when the file is missing, or ``KITE_API_KEY``
            / ``KITE_ACCESS_TOKEN`` is absent — the latter usually means
            ``uv run analyzer-kite-login`` has not been run today.
    """
    path = env_path or DEFAULT_ENV_PATH
    if not path.exists():
        raise KiteAuthError(
            f"{path} not found. Copy .env.sample to .env and add your "
            "KITE_API_KEY / KITE_API_SECRET."
        )
    load_dotenv(path)
    api_key = os.environ.get("KITE_API_KEY", "").strip()
    access_token = os.environ.get("KITE_ACCESS_TOKEN", "").strip()
    if not api_key:
        raise KiteAuthError(f"Missing KITE_API_KEY in {path}")
    if not access_token:
        raise KiteAuthError(
            f"Missing KITE_ACCESS_TOKEN in {path} — run "
            "`uv run analyzer-kite-login` to obtain today's token."
        )
    return api_key, access_token


class KiteAuthClient:
    """Client for the Kite Connect request-token login handshake.

    The HTTP call is behind an injectable ``transport`` callable so tests
    can fake the wire without sockets.  The default transport performs the
    ``POST`` with :mod:`urllib` — no third-party HTTP dependency.

    Args:
        credentials: the app's api_key / api_secret pair.
        session_url: the session-token endpoint (overridable in tests).
        transport: optional callable
            ``(url, body, headers) -> (status, text)`` replacing HTTP.
    """

    def __init__(
        self,
        credentials: KiteCredentials,
        session_url: str = SESSION_URL,
        transport: Callable[[str, str, dict[str, str]], "tuple[int, str]"] | None = None,
    ) -> None:
        """Store credentials and the (optional) test transport.

        Args:
            credentials: the app's credentials.
            session_url: endpoint override for tests.
            transport: optional HTTP stand-in for tests.
        """
        self._credentials = credentials
        self._session_url = session_url
        self._transport = transport

    @property
    def login_url(self) -> str:
        """Return the browser login URL for this app's API key.

        Returns:
            e.g. ``https://kite.trade/connect/login?api_key=...``.
        """
        query = urllib.parse.urlencode({"api_key": self._credentials.api_key})
        return f"{LOGIN_BASE_URL}?{query}"

    def exchange_request_token(self, request_token: str) -> KiteSession:
        """Exchange a browser ``request_token`` for an access token.

        Args:
            request_token: the one-time token captured from the
                redirect URL after the user logs in.

        Returns:
            A :class:`KiteSession` with the day's access token.

        Raises:
            KiteAuthError: when the token is empty, the network call
                fails, or Kite returns a non-200 / malformed response.
        """
        request_token = request_token.strip()
        if not request_token:
            raise KiteAuthError("request_token must be a non-empty string")

        payload = urllib.parse.urlencode(
            {
                "api_key": self._credentials.api_key,
                "request_token": request_token,
                "checksum": self._credentials.checksum(request_token),
            }
        )
        headers = {
            "X-Kite-Version": KITE_VERSION_HEADER,
            "Content-Type": "application/x-www-form-urlencoded",
        }

        status, text = self._post(self._session_url, payload, headers)
        if status != 200:
            raise KiteAuthError(f"Kite login failed (HTTP {status}): {text[:500]}")

        try:
            body = json.loads(text)
            data = body["data"]
            access_token = str(data["access_token"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise KiteAuthError(f"Unexpected Kite response: {text[:500]}") from exc

        return KiteSession(
            access_token=access_token,
            user_id=str(data.get("user_id", "")),
            public_token=str(data.get("public_token", "")),
            raw=data if isinstance(data, dict) else None,
        )

    def _post(self, url: str, body: str, headers: dict[str, str]) -> tuple[int, str]:
        """Perform the session-token POST via the transport.

        Args:
            url: the endpoint to call.
            body: urlencoded form body.
            headers: request headers.

        Returns:
            ``(http_status, response_text)``.

        Raises:
            KiteAuthError: when the network itself fails.
        """
        if self._transport is not None:
            return self._transport(url, body, headers)
        try:
            request = urllib.request.Request(url, data=body.encode(), headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode(errors="replace")
        except urllib.error.URLError as exc:
            raise KiteAuthError(f"Could not reach {url}: {exc}") from exc


def save_access_token(access_token: str, env_path: Path | None = None) -> None:
    """Persist ``KITE_ACCESS_TOKEN`` into the ``.env`` file.

    Updates an existing line in place, or appends one; keeps every other
    line untouched.  This is what makes the login valid "once per day":
    later runs just read the token from the environment.

    Args:
        access_token: the token returned by
            :meth:`KiteAuthClient.exchange_request_token`.
        env_path: explicit ``.env`` path; defaults to the repo root's.

    Raises:
        KiteAuthError: when the ``.env`` file does not exist.
    """
    path = env_path or DEFAULT_ENV_PATH
    if not path.exists():
        raise KiteAuthError(f"{path} not found; create it from .env.sample first")

    lines = path.read_text().splitlines()
    replaced = False
    new_lines = []
    for line in lines:
        content = line.strip().lstrip("#").strip()
        if "=" not in content:
            new_lines.append(line)
            continue
        if content.split("=", 1)[0].strip() == "KITE_ACCESS_TOKEN":
            if not replaced:
                new_lines.append(f"KITE_ACCESS_TOKEN={access_token}")
                replaced = True
            # drop any duplicate (or commented) lines
            continue
        new_lines.append(line)
    if not replaced:
        new_lines.append(f"KITE_ACCESS_TOKEN={access_token}")
    path.write_text("\n".join(new_lines) + "\n")


def main() -> None:
    """Interactive login helper (``uv run analyzer-kite-login``).

    Loads credentials from ``.env``, prints the browser login URL, waits
    for the user to paste the ``request_token`` from the redirect URL,
    exchanges it for an access token, and writes
    ``KITE_ACCESS_TOKEN=<token>`` back into ``.env``.

    Raises:
        SystemExit: on any authentication failure, with a non-zero code.
    """
    print("== Kite Connect login ==")
    try:
        credentials = load_kite_credentials()
    except KiteAuthError as exc:
        print(f"❌ {exc}")
        raise SystemExit(1)

    client = KiteAuthClient(credentials)
    print(f"\n1. Open this URL in your browser and log in:\n   {client.login_url}")
    print("2. After the redirect, copy the value of request_token= ... &")
    request_token = input("3. Paste the request_token here: ").strip()

    try:
        session = client.exchange_request_token(request_token)
    except KiteAuthError as exc:
        print(f"❌ FAILED! {exc}")
        raise SystemExit(1)

    save_access_token(session.access_token)
    print("\n✅ SUCCESS!")
    print(f"Access token: {session.access_token}")
    if session.user_id:
        print(f"User: {session.user_id}")
    print("Saved KITE_ACCESS_TOKEN to .env (valid for one trading day).")
