"""Verify CodeYun device credentials for the local LingNet2 node."""
from __future__ import annotations

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import re
import secrets
from threading import Thread


_DEVICE_TOKEN = re.compile(r'[\x21-\x7e]{1,512}')


@contextmanager
def shared_peer_verifier(verify=None):
    """Leave device token rotation and revocation with the CodeYun host."""
    if verify is None:
        yield {}
        return
    token = secrets.token_urlsafe(32)
    credential = ('Bearer ' + token).encode('ascii')

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_args):
            pass

        def do_GET(self):
            status = 403
            if hmac.compare_digest(self.headers.get('Authorization', '').encode('latin-1'), credential):
                status = 404
                if self.path == '/verify-peer':
                    value = self.headers.get('X-Device-Token', '')
                    status = 401
                    if _DEVICE_TOKEN.fullmatch(value):
                        try:
                            status = 204 if verify(value) else 401
                        except Exception:
                            status = 503
            self.send_response(status)
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True, name='lingnet2-peer-verifier')
        worker.start()
        try:
            yield {'LINGNET2_HOST_PEER_VERIFY_URL': f'http://127.0.0.1:{server.server_port}/verify-peer',
                   'LINGNET2_HOST_PEER_VERIFY_TOKEN': token}
        finally:
            server.shutdown()
            worker.join()
