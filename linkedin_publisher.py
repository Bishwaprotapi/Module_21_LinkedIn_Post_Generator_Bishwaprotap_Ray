"""Publish a text post to the signed-in member's LinkedIn profile.

OAuth 2.0 authorization code flow, then the LinkedIn Posts API.
"""

import json
import os
import re
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
POSTS_URL = "https://api.linkedin.com/rest/posts"
API_VERSION = "202611"  # LinkedIn retires a version about a year after release
SCOPES = "openid profile w_member_social"
TOKEN_FILE = Path(__file__).with_name(".linkedin_token.json")
LOGIN_TIMEOUT = 180


def call(request: Request):
    """Send a request and return (headers, body); include LinkedIn's error text."""
    try:
        with urlopen(request, timeout=30) as response:
            return response.headers, response.read()
    except HTTPError as error:
        if error.code == 401:
            TOKEN_FILE.unlink(missing_ok=True)  # next run signs in again
        detail = error.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"LinkedIn returned {error.code}: {detail}") from error


def wait_for_code(redirect_uri: str, state: str, auth_url: str) -> str:
    """Open the consent page and receive the redirect on a local web server."""
    target = urlsplit(redirect_uri)
    if target.scheme != "http" or target.hostname not in ("localhost", "127.0.0.1"):
        raise RuntimeError("LINKEDIN_REDIRECT_URI must be an http://localhost URL")
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            query = {key: values[0] for key, values in parse_qs(url.query).items()}
            # Ignore other requests, including ones that do not carry our state.
            if url.path != target.path or query.get("state") != state:
                self.send_error(404)
                return
            result.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"LinkedIn sign-in finished. You can close this tab.")

        def log_message(self, *args):  # keep the authorization code off the console
            pass

    with HTTPServer((target.hostname, target.port or 80), Callback) as server:
        server.timeout = 1
        print(f"Sign in to LinkedIn in your browser. If it does not open, visit:\n{auth_url}")
        webbrowser.open(auth_url)
        deadline = time.monotonic() + LOGIN_TIMEOUT
        while not result and time.monotonic() < deadline:
            server.handle_request()

    if "code" not in result:
        reason = result.get("error_description") or "timed out waiting for sign-in"
        raise RuntimeError(f"LinkedIn sign-in failed: {reason}")
    return result["code"]


def sign_in() -> dict:
    """Return {token, author}, reusing the saved token until it expires."""
    names = ("LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET", "LINKEDIN_REDIRECT_URI")
    missing = [name for name in names if not os.getenv(name)]
    if missing:
        raise RuntimeError(f"Missing in .env: {', '.join(missing)}")
    client_id, client_secret, redirect_uri = (os.environ[name] for name in names)

    if TOKEN_FILE.exists():
        saved = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
        if saved["client_id"] == client_id and saved["expires_at"] > time.time() + 60:
            return saved

    state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": SCOPES,
        }
    )
    code = wait_for_code(redirect_uri, state, f"{AUTH_URL}?{query}")

    form = urlencode(
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        }
    ).encode()
    token = json.loads(call(Request(TOKEN_URL, data=form))[1])
    bearer = {"Authorization": f"Bearer {token['access_token']}"}
    user = json.loads(call(Request(USERINFO_URL, headers=bearer))[1])

    session = {
        "client_id": client_id,
        "token": token["access_token"],
        "expires_at": time.time() + token["expires_in"],
        "author": f"urn:li:person:{user['sub']}",
    }
    TOKEN_FILE.write_text(json.dumps(session), encoding="utf-8")
    return session


def escape(text: str) -> str:
    """Escape LinkedIn's "little text" reserved characters so text posts as written."""
    return re.sub(r"([\\|{}@\[\]()<>#*_~])", r"\\\1", text)


def publish(session: dict, text: str) -> str:
    """Publish a public post and return its URL. Never retried, to avoid duplicates."""
    body = {
        "author": session["author"],
        "commentary": escape(text),
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    headers = {
        "Authorization": f"Bearer {session['token']}",
        "Content-Type": "application/json",
        "Linkedin-Version": API_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
    }
    request = Request(POSTS_URL, data=json.dumps(body).encode(), headers=headers)
    response_headers, _ = call(request)
    return f"https://www.linkedin.com/feed/update/{response_headers['x-restli-id']}/"
