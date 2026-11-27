"""Expose the host's existing read-only observer contract to its LingNet2 process."""
from __future__ import annotations

import hmac
import json
import secrets
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


@contextmanager
def shared_trigger_observations(observe):
    token = secrets.token_urlsafe(32)
    credential = f"Bearer {token}".encode("ascii")

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, _format, *_args):
            pass

        def do_GET(self):
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode("latin-1"), credential):
                self.send_error(403)
                return
            url = urlsplit(self.path)
            if url.path != "/observation":
                self.send_error(404)
                return
            try:
                names = parse_qs(url.query, max_num_fields=1).get("name", [])
                if len(names) != 1 or len(names[0]) > 200:
                    self.send_error(400)
                    return
                observed = observe(names[0])
                facts = {key: observed[key] for key in ("busy", "eligible", "engineering") if type(observed.get(key)) is bool}
                if isinstance(observed.get("error"), str) and observed["error"]:
                    facts["error"] = observed["error"][:4096]
                payload = json.dumps(facts, ensure_ascii=False).encode("utf-8")
            except Exception:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True, name="lingnet2-trigger-observations")
        thread.start()
        try:
            yield {"LINGNET2_TRIGGER_OBSERVER_URL": f"http://127.0.0.1:{server.server_port}/observation",
                   "LINGNET2_TRIGGER_OBSERVER_TOKEN": token}
        finally:
            server.shutdown()
            thread.join()
