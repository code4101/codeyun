"""Give LingNet2 the host quota snapshot for the same native Codex account."""
from __future__ import annotations

import hmac
import json
import secrets
import threading
import tomllib
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


def _codex_account(home: Path) -> str | None:
    """Compare account IDs only. A custom endpoint or API key has a different quota."""
    try:
        config_file = home / "config.toml"
        config = tomllib.loads(config_file.read_text(encoding="utf-8")) if config_file.exists() else {}
        if config.get("model_provider", "openai") != "openai":
            return None
        base = config.get("model_providers", {}).get("openai", {}).get("base_url", "")
        if base and base.rstrip("/") != "https://api.openai.com/v1":
            return None
        if config.get("openai_base_url"):
            return None
        auth = json.loads((home / "auth.json").read_text(encoding="utf-8"))
        account = auth.get("tokens", {}).get("account_id")
        return account if auth.get("auth_mode") == "chatgpt" and isinstance(account, str) and account else None
    except (OSError, ValueError, AttributeError):
        return None


@contextmanager
def shared_codex_quota(settings: dict[str, str], original_home: Path):
    """Supply a read-only loopback feed for the lifespan of the launcher.

    The child receives an ephemeral bearer in its environment. The HTTP feed
    reads the existing collector output and never performs provider requests.
    An operator-provided feed takes precedence over automatic account binding.
    """
    codex_home = settings.get("LINGNET2_CODEX_HOME")
    if settings.get("LINGNET2_QUOTA_URL") or not codex_home or any(settings.get(key) for key in (
        "LINGNET2_CODEX_ENV_OPENAI_API_KEY", "LINGNET2_CODEX_ENV_OPENAI_BASE_URL",
        "LINGNET2_CODEX_ENV_CODEX_HOME",
    )):
        yield {}
        return

    def same_account() -> bool:
        original = _codex_account(original_home)
        return original is not None and original == _codex_account(Path(codex_home))

    if not same_account():
        yield {}
        return

    from backend.core.ai.providers.quota import resource_quota

    token = secrets.token_urlsafe(32)
    authorization = f"Bearer {token}".encode("ascii")

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, _format, *_args):
            pass

        def do_GET(self):
            supplied = self.headers.get("Authorization", "").encode("latin-1")
            if not hmac.compare_digest(supplied, authorization):
                self.send_error(403)
                return
            url = urlsplit(self.path)
            if url.query or unquote(url.path) != "/quota/account:codex":
                self.send_error(404)
                return
            if not same_account():
                self.send_error(410)
                return
            try:
                payload = json.dumps(resource_quota("account:codex", []), ensure_ascii=False).encode("utf-8")
            except (OSError, ValueError):
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True, name="lingnet2-quota-feed")
        worker.start()
        try:
            yield {
                "LINGNET2_QUOTA_URL": f"http://127.0.0.1:{server.server_port}/quota/{{resource}}",
                "LINGNET2_QUOTA_TOKEN": token,
                "LINGNET2_QUOTA_MAPPING": '{"codex":{"default":"account:codex"}}',
            }
        finally:
            server.shutdown()
            worker.join()
