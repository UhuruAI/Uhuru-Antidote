"""Google Antigravity (Cloud Code Assist) provider for Antidote.

Provides free/subsidised access to Claude models via Google Cloud Code Assist,
authenticated with a standard Google OAuth2 PKCE flow.

Setup (one-time — run in the wizard or via CLI):
    antidote setup   →  choose "Google Antigravity" provider
    # or:
    python -m antidote.providers.antigravity login

After authentication, access/refresh tokens are stored in Antidote's
encrypted SecretStore and auto-refreshed before expiry.

Model IDs:
    claude-opus-4-6-thinking   (most capable)
    claude-sonnet-4-5
    claude-haiku-4-5

Based on the OAuth flow reverse-engineered in: https://github.com/openclaw/openclaw

API:
    Base URL:  https://cloudcode-pa.googleapis.com/v1beta
    Format:    OpenAI-compatible (LiteLLM openai/ prefix with custom api_base)
    Auth:      Authorization: Bearer <google_oauth_token>
    Headers:   X-Goog-User-Project: <project_id>
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread

import litellm

from antidote.config import Config
from antidote.providers.base import BaseProvider, LLMResponse, Message, ToolDefinition

logger = logging.getLogger(__name__)

litellm.suppress_debug_info = True

# ── OAuth constants (from OpenClaw google-antigravity-auth plugin) ────────────
_CLIENT_ID = (
    "1071006060591-tmhssin2h21lcre235vtolojh4g403ep"
    ".apps.googleusercontent.com"
)
_CLIENT_SECRET = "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"
_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
_TOKEN_URL = "https://oauth2.googleapis.com/token"
_USERINFO_URL = "https://www.googleapis.com/oauth2/v1/userinfo?alt=json"
_REDIRECT_URI = "http://localhost:51121/oauth-callback"
_CALLBACK_PORT = 51121
_SCOPES = " ".join([
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/cclog",
    "https://www.googleapis.com/auth/experimentsandconfigs",
])
_CODE_ASSIST_ENDPOINTS = [
    "https://cloudcode-pa.googleapis.com",
    "https://daily-cloudcode-pa.sandbox.googleapis.com",
]
_DEFAULT_PROJECT_ID = "rising-fact-p41fc"
_TOKEN_EXPIRY_BUFFER_S = 300  # refresh 5 minutes before expiry

# ── SecretStore keys ──────────────────────────────────────────────────────────
_KEY_ACCESS = "ANTIGRAVITY_ACCESS_TOKEN"
_KEY_REFRESH = "ANTIGRAVITY_REFRESH_TOKEN"
_KEY_EXPIRES = "ANTIGRAVITY_TOKEN_EXPIRES"
_KEY_PROJECT = "ANTIGRAVITY_PROJECT_ID"
_KEY_EMAIL = "ANTIGRAVITY_EMAIL"

# ── API endpoint ──────────────────────────────────────────────────────────────
_API_BASE = "https://cloudcode-pa.googleapis.com/v1beta"
_DEFAULT_MODEL = "claude-sonnet-4-5"


# ── PKCE helpers ──────────────────────────────────────────────────────────────

def _pkce() -> tuple[str, str]:
    """Return (verifier, S256-challenge) for OAuth PKCE."""
    verifier = secrets.token_hex(32)
    challenge = (
        hashlib.sha256(verifier.encode())
        .digest()
        .__class__.fromhex(
            hashlib.sha256(verifier.encode()).hexdigest()
        )
    )
    # Use standard base64url without padding
    import base64
    challenge_b64 = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    return verifier, challenge_b64


# ── Callback HTTP server ──────────────────────────────────────────────────────

class _CallbackHandler(BaseHTTPRequestHandler):
    """Captures the OAuth callback on localhost:51121."""
    result: str | None = None

    def do_GET(self) -> None:
        _CallbackHandler.result = self.path
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Antidote &mdash; Antigravity Auth</title></head>
<body style="font-family:sans-serif;text-align:center;padding:60px">
<h1>&#x2705; Authentication complete</h1>
<p>You can return to the terminal.</p>
</body></html>""")

    def log_message(self, *args) -> None:
        pass  # silence access logs


def _run_callback_server(ready: Event, timeout: int = 120) -> str | None:
    """Start a one-shot HTTP server and return the raw callback path."""
    _CallbackHandler.result = None
    server = HTTPServer(("127.0.0.1", _CALLBACK_PORT), _CallbackHandler)
    server.timeout = timeout
    ready.set()
    server.handle_request()  # handle exactly ONE request then exit
    server.server_close()
    return _CallbackHandler.result


# ── Token exchange helpers ────────────────────────────────────────────────────

def _http_post_form(url: str, data: dict) -> dict:
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def _http_get_json(url: str, token: str, extra_headers: dict | None = None) -> dict:
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("User-Agent", "Antidote/1.0")
    for k, v in (extra_headers or {}).items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read())


def _exchange_code(code: str, verifier: str) -> dict:
    """Exchange authorization code for access + refresh tokens."""
    return _http_post_form(_TOKEN_URL, {
        "client_id": _CLIENT_ID,
        "client_secret": _CLIENT_SECRET,
        "code": code,
        "grant_type": "authorization_code",
        "redirect_uri": _REDIRECT_URI,
        "code_verifier": verifier,
    })


def _refresh_access_token(refresh_token: str) -> dict:
    """Refresh an expired access token."""
    return _http_post_form(_TOKEN_URL, {
        "client_id": _CLIENT_ID,
        "client_secret": _CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    })


def _fetch_project_id(access_token: str) -> str:
    """Discover the Google Cloud project ID from Code Assist."""
    payload = json.dumps({
        "metadata": {
            "ideType": "IDE_UNSPECIFIED",
            "platform": "PLATFORM_UNSPECIFIED",
            "pluginType": "GEMINI",
        }
    }).encode()
    for endpoint in _CODE_ASSIST_ENDPOINTS:
        try:
            req = urllib.request.Request(
                f"{endpoint}/v1internal:loadCodeAssist",
                data=payload,
                method="POST",
            )
            req.add_header("Authorization", f"Bearer {access_token}")
            req.add_header("Content-Type", "application/json")
            req.add_header("User-Agent", "google-api-nodejs-client/9.15.1")
            req.add_header("X-Goog-Api-Client",
                           "google-cloud-sdk vscode_cloudshelleditor/0.1")
            req.add_header("Client-Metadata", json.dumps({
                "ideType": "IDE_UNSPECIFIED",
                "platform": "PLATFORM_UNSPECIFIED",
                "pluginType": "GEMINI",
            }))
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read())
                project_id = (
                    data.get("cloudaiCompanionProject")
                    or data.get("projectId")
                    or _DEFAULT_PROJECT_ID
                )
                logger.info("Antigravity project ID: %s", project_id)
                return project_id
        except Exception as exc:
            logger.debug("Code Assist endpoint %s failed: %s", endpoint, exc)
    logger.warning(
        "Could not discover project ID — using default: %s", _DEFAULT_PROJECT_ID
    )
    return _DEFAULT_PROJECT_ID


# ── Interactive login flow ────────────────────────────────────────────────────

def login_interactive(config: Config | None = None) -> dict:
    """Run the full Antigravity OAuth PKCE login flow interactively.

    Opens a browser (or prints the URL for headless/VPS servers) and waits
    for the OAuth callback on localhost:51121.

    Returns:
        dict with keys: access_token, refresh_token, expires, project_id, email
    Raises:
        RuntimeError on failure or user cancellation.
    """
    verifier, challenge = _pkce()
    state = secrets.token_hex(16)

    params = urllib.parse.urlencode({
        "client_id": _CLIENT_ID,
        "response_type": "code",
        "redirect_uri": _REDIRECT_URI,
        "scope": _SCOPES,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "access_type": "offline",
        "prompt": "consent",
    })
    auth_url = f"{_AUTH_URL}?{params}"

    print("\n  ── Antigravity OAuth Login ──────────────────────────────")
    print("  Opening your browser to authenticate with Google...")
    print(f"\n  URL (copy-paste if browser doesn't open):\n  {auth_url}\n")

    opened = webbrowser.open(auth_url)
    if not opened:
        print("  Could not open browser automatically.")
        print("  Please open the URL above in a browser on your local machine.")
        print("  If on a VPS, use SSH port forwarding:")
        print(f"    ssh -L {_CALLBACK_PORT}:localhost:{_CALLBACK_PORT} your-server")

    # Start callback server in a background thread
    ready = Event()
    result_holder: list[str | None] = [None]

    def _server_thread():
        result_holder[0] = _run_callback_server(ready, timeout=180)

    t = Thread(target=_server_thread, daemon=True)
    t.start()
    ready.wait(timeout=5)

    print(f"  Waiting for Google callback on localhost:{_CALLBACK_PORT}...")
    t.join(timeout=185)
    callback_path = result_holder[0]

    if not callback_path:
        raise RuntimeError(
            "OAuth callback timed out. "
            "Make sure port 51121 is reachable from your browser. "
            "For VPS: ssh -L 51121:localhost:51121 your-server"
        )

    # Parse callback URL
    parsed = urllib.parse.urlparse(callback_path)
    qs = urllib.parse.parse_qs(parsed.query)

    returned_state = qs.get("state", [None])[0]
    if returned_state != state:
        raise RuntimeError("OAuth state mismatch — possible CSRF. Please try again.")

    code = qs.get("code", [None])[0]
    if not code:
        error = qs.get("error", ["unknown"])[0]
        raise RuntimeError(f"OAuth authorization failed: {error}")

    print("  Authorization code received. Exchanging for tokens...")

    token_data = _exchange_code(code, verifier)
    access = token_data.get("access_token", "").strip()
    refresh = token_data.get("refresh_token", "").strip()
    expires_in = int(token_data.get("expires_in", 3600))

    if not access:
        raise RuntimeError("Token exchange returned no access_token")
    if not refresh:
        raise RuntimeError("Token exchange returned no refresh_token")

    expires_at = int(time.time()) + expires_in - _TOKEN_EXPIRY_BUFFER_S

    # Fetch user info
    email = ""
    try:
        info = _http_get_json(_USERINFO_URL, access)
        email = info.get("email", "")
        print(f"  Logged in as: {email}")
    except Exception as exc:
        logger.debug("Could not fetch user info: %s", exc)

    # Discover project ID
    print("  Discovering Cloud project ID...")
    project_id = _fetch_project_id(access)

    credentials = {
        "access_token": access,
        "refresh_token": refresh,
        "expires_at": expires_at,
        "project_id": project_id,
        "email": email,
    }

    # Persist to SecretStore if config is available
    if config is not None:
        _save_credentials(config, credentials)
        print("  Tokens saved to encrypted SecretStore.")

    print("  Antigravity OAuth login complete!\n")
    return credentials


def _save_credentials(config: Config, creds: dict) -> None:
    from antidote.security.secrets import SecretStore
    store = SecretStore()
    store.set_secret(_KEY_ACCESS, creds["access_token"])
    store.set_secret(_KEY_REFRESH, creds["refresh_token"])
    store.set_secret(_KEY_EXPIRES, str(creds["expires_at"]))
    store.set_secret(_KEY_PROJECT, creds["project_id"])
    if creds.get("email"):
        store.set_secret(_KEY_EMAIL, creds["email"])


# ── Provider class ────────────────────────────────────────────────────────────

class AntigravityProvider(BaseProvider):
    """Google Cloud Code Assist (Antigravity) LLM provider.

    Uses a Google OAuth2 access token to call the Code Assist API,
    which proxies Claude models for free (for eligible Google accounts).

    Tokens are auto-refreshed 5 minutes before expiry.
    """

    def __init__(self) -> None:
        self._config = Config()
        cfg = self._config.providers.get("antigravity", {})
        if hasattr(cfg, "to_dict"):
            cfg = cfg.to_dict()
        cfg = cfg or {}
        self._default_model = cfg.get("model", _DEFAULT_MODEL)

    def _load_credentials(self) -> tuple[str, str, int, str]:
        """Load stored credentials. Returns (access, refresh, expires_at, project_id)."""
        access = self._config.get_secret(_KEY_ACCESS) or ""
        refresh = self._config.get_secret(_KEY_REFRESH) or ""
        expires_str = self._config.get_secret(_KEY_EXPIRES) or "0"
        project_id = self._config.get_secret(_KEY_PROJECT) or _DEFAULT_PROJECT_ID
        try:
            expires_at = int(expires_str)
        except ValueError:
            expires_at = 0
        return access, refresh, expires_at, project_id

    def _get_valid_token(self) -> tuple[str, str]:
        """Return (access_token, project_id), refreshing if needed."""
        access, refresh, expires_at, project_id = self._load_credentials()

        if not access:
            raise ValueError(
                "Antigravity OAuth tokens not found. "
                "Run: antidote setup  (choose 'Google Antigravity' provider)"
            )

        # Refresh if expired (or within buffer)
        if time.time() >= expires_at:
            if not refresh:
                raise ValueError(
                    "Antigravity access token expired and no refresh token found. "
                    "Re-authenticate: antidote setup"
                )
            logger.info("Antigravity token expired — refreshing...")
            try:
                token_data = _refresh_access_token(refresh)
                access = token_data.get("access_token", "").strip()
                expires_in = int(token_data.get("expires_in", 3600))
                expires_at = int(time.time()) + expires_in - _TOKEN_EXPIRY_BUFFER_S
                # Persist refreshed token
                from antidote.security.secrets import SecretStore
                store = SecretStore()
                store.set_secret(_KEY_ACCESS, access)
                store.set_secret(_KEY_EXPIRES, str(expires_at))
                logger.info("Antigravity token refreshed successfully")
            except Exception as exc:
                raise RuntimeError(f"Token refresh failed: {exc}") from exc

        return access, project_id

    def _format_messages(self, messages: list[Message]) -> list[dict]:
        formatted = []
        for msg in messages:
            entry: dict = {"role": msg.role, "content": msg.content or ""}
            if msg.tool_calls is not None:
                entry["tool_calls"] = msg.tool_calls
            if msg.tool_call_id is not None:
                entry["tool_call_id"] = msg.tool_call_id
            formatted.append(entry)
        return formatted

    def _format_tools(self, tools: list[ToolDefinition]) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                },
            }
            for t in tools
        ]

    def _parse_tool_calls(self, raw_calls: list) -> list[dict]:
        return [
            {
                "id": call.id,
                "name": call.function.name,
                "arguments": call.function.arguments,
            }
            for call in raw_calls
        ]

    async def chat(
        self,
        messages: list[Message],
        tools: list[ToolDefinition] | None = None,
        model: str | None = None,
        temperature: float = 0.7,
    ) -> LLMResponse:
        """Send messages to Antigravity Code Assist API via LiteLLM."""
        access_token, project_id = self._get_valid_token()
        model_name = model or self._default_model

        # Use LiteLLM's openai-compatible mode pointed at the Code Assist base URL
        kwargs: dict = {
            "model": f"openai/{model_name}",
            "messages": self._format_messages(messages),
            "temperature": temperature,
            "timeout": 120,
            "api_key": access_token,
            "api_base": _API_BASE,
            "extra_headers": {
                "X-Goog-User-Project": project_id,
                "X-Goog-Api-Client": (
                    "google-cloud-sdk vscode_cloudshelleditor/0.1"
                ),
            },
        }

        if tools:
            kwargs["tools"] = self._format_tools(tools)

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = await litellm.acompletion(**kwargs)
                break
            except Exception as exc:
                last_error = exc
                error_str = str(exc).lower()
                retryable = any(
                    code in error_str
                    for code in ("429", "500", "502", "503", "504", "rate")
                )
                if not retryable or attempt == 2:
                    logger.error("Antigravity request failed: %s", exc)
                    raise
                wait = 2 ** attempt
                logger.warning(
                    "Antigravity error (attempt %d/3), retrying in %ds: %s",
                    attempt + 1, wait, exc,
                )
                await asyncio.sleep(wait)
        else:
            raise last_error  # type: ignore[misc]

        choice = response.choices[0]
        message = choice.message

        tool_calls = None
        if message.tool_calls:
            tool_calls = self._parse_tool_calls(message.tool_calls)

        usage = None
        if response.usage:
            usage = {
                "prompt_tokens": response.usage.prompt_tokens,
                "completion_tokens": response.usage.completion_tokens,
            }
            logger.info(
                "Token usage — prompt: %d, completion: %d (antigravity/%s)",
                usage["prompt_tokens"],
                usage["completion_tokens"],
                model_name,
            )

        return LLMResponse(
            content=message.content,
            tool_calls=tool_calls,
            usage=usage,
        )


# ── CLI entry point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    """Quick login: python -m antidote.providers.antigravity"""
    import sys
    from antidote.config import Config

    print("Antigravity OAuth Login")
    try:
        config = Config()
        creds = login_interactive(config)
        print(f"Success! Logged in as {creds.get('email', 'unknown')}")
        print(f"Project: {creds.get('project_id')}")
    except RuntimeError as e:
        print(f"Login failed: {e}", file=sys.stderr)
        sys.exit(1)
