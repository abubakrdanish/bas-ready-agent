"""Xero OAuth 2.0 PKCE login (no client secret) with token storage and auto-refresh.

    .venv/bin/python -m app.xero_auth login    # opens the browser, waits on localhost:8080/callback
    .venv/bin/python -m app.xero_auth status   # shows expiry and connected orgs (never the tokens)

Tokens live in .xero_tokens.json (gitignored, mode 600). Nothing here prints a token.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
TOKEN_FILE = ROOT / ".xero_tokens.json"
REDIRECT_URI = "http://localhost:8080/callback"
AUTHORIZE_URL = "https://login.xero.com/identity/connect/authorize"
TOKEN_URL = "https://identity.xero.com/connect/token"
CONNECTIONS_URL = "https://api.xero.com/connections"
REFRESH_MARGIN_S = 120

# Read-only scopes only. Granular scopes (apps created from 29 Apr 2026) first, then legacy.
SCOPE_SETS = [
    "offline_access accounting.banktransactions.read accounting.invoices.read "
    "accounting.manualjournals.read accounting.settings.read",
    "offline_access accounting.transactions.read accounting.settings.read",
]


def _client_id() -> str:
    load_dotenv(ROOT / ".env")
    cid = os.getenv("XERO_CLIENT_ID")
    if not cid:
        raise SystemExit("XERO_CLIENT_ID is not set in .env")
    return cid


def _save(tok: dict) -> None:
    tok["expires_at"] = int(time.time()) + int(tok.get("expires_in", 1800))
    TOKEN_FILE.touch(mode=0o600, exist_ok=True)
    os.chmod(TOKEN_FILE, 0o600)
    TOKEN_FILE.write_text(json.dumps(tok))


def _load() -> dict:
    if not TOKEN_FILE.exists():
        raise SystemExit("No Xero tokens yet: run  .venv/bin/python -m app.xero_auth login")
    return json.loads(TOKEN_FILE.read_text())


def _authorize_once(client_id: str, scopes: str, timeout_s: int) -> dict:
    """Run one browser round-trip. Returns the token response or {'error': ...}."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    result: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            url = urlparse(self.path)
            if url.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if q.get("state") != state:
                result["error"] = "state_mismatch"
            elif "error" in q:
                result["error"] = q["error"]
            else:
                result["code"] = q.get("code")
            ok = "code" in result
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = ("Xero login complete. You can close this tab." if ok
                   else f"Xero login failed: {result.get('error')}. Return to the terminal.")
            self.wfile.write(f"<html><body><p>{msg}</p></body></html>".encode())

        def log_message(self, *args):  # keep the code out of logs
            pass

    server = HTTPServer(("localhost", 8080), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    server.timeout = timeout_s
    thread.start()
    url = AUTHORIZE_URL + "?" + urlencode({
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT_URI,
        "scope": scopes, "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256",
    })
    print("Opening the browser for Xero login (choose Demo Company (AU))...", flush=True)
    webbrowser.open(url)
    thread.join(timeout_s + 5)
    server.server_close()
    if "code" not in result:
        return {"error": result.get("error", "timeout")}
    r = httpx.post(TOKEN_URL, data={
        "grant_type": "authorization_code", "client_id": client_id, "code": result["code"],
        "redirect_uri": REDIRECT_URI, "code_verifier": verifier,
    }, timeout=30)
    if r.status_code != 200:
        return {"error": f"token exchange failed ({r.status_code}): {r.json().get('error', '?')}"}
    tok = r.json()
    tok["requested_scopes"] = scopes
    return tok


def login(timeout_s: int = 600) -> None:
    client_id = _client_id()
    for scopes in SCOPE_SETS:
        tok = _authorize_once(client_id, scopes, timeout_s)
        if tok.get("error") == "invalid_scope":
            print("Xero rejected these scopes; retrying with the legacy read-only set.", flush=True)
            continue
        if "error" in tok:
            raise SystemExit(f"Login failed: {tok['error']}")
        _save(tok)
        print("Login OK; tokens saved to .xero_tokens.json")
        return
    raise SystemExit("Login failed: no scope set accepted")


def get_access_token() -> str:
    """Return a valid access token, refreshing (and re-saving the rotated refresh token) if needed."""
    tok = _load()
    if tok.get("expires_at", 0) - time.time() > REFRESH_MARGIN_S:
        return tok["access_token"]
    r = httpx.post(TOKEN_URL, data={
        "grant_type": "refresh_token", "client_id": _client_id(),
        "refresh_token": tok["refresh_token"],
    }, timeout=30)
    if r.status_code != 200:
        raise SystemExit(f"Token refresh failed ({r.status_code}): {r.json().get('error', '?')}; "
                         "run  .venv/bin/python -m app.xero_auth login")
    new = r.json()
    new["requested_scopes"] = tok.get("requested_scopes")
    _save(new)
    return new["access_token"]


def connections() -> list[dict]:
    r = httpx.get(CONNECTIONS_URL, headers={"Authorization": f"Bearer {get_access_token()}"}, timeout=30)
    r.raise_for_status()
    return r.json()


def status() -> None:
    token = get_access_token()
    tok = _load()
    print(f"access token valid for {int(tok['expires_at'] - time.time())}s "
          f"(length {len(token)}); scopes: {tok.get('scope') or tok.get('requested_scopes')}")
    for c in connections():
        print(f"- {c.get('tenantName')} ({c.get('tenantType')})")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    {"login": login, "status": status}.get(cmd, lambda: sys.exit(f"unknown command {cmd}"))()
