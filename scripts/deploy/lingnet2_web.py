"""Publish only the LingNet2 browser bundle on CodeYun, separately from the workspace takeover.

Use disable before verifying another sealed takeover: that check compares the
public bytes with the web bundle sealed in the new workspace candidate.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import sleep
from uuid import uuid4

import httpx

from scripts.deploy.lingnet2_ingress import production_route_config
from scripts.deploy.node_web_ingress import read_site, remote, switch_site

MOUNT = '/api/lingnet2/'
INTERNAL_INDEX = '/__codeyun_lingnet2_web_index.html'
PUBLIC = 'https://code4101.com'
ROOT = '/var/www/codeyun-lingnet2-web'
BEGIN = '    # BEGIN codeyun-lingnet2-web'
END = '    # END codeyun-lingnet2-web'
ANCHOR = '    location /api {'
MANAGED = re.compile(rf'^{re.escape(BEGIN)}\n.*?^{re.escape(END)}\n\n', re.M | re.S)
ASSET = re.compile(r'assets/[A-Za-z0-9_-]+\.(?:js|css)')


def route_config(config: str, release: str | None) -> str:
    matches = MANAGED.findall(config)
    if len(matches) > 1 or config.count(BEGIN) != len(matches) or config.count(END) != len(matches):
        raise ValueError('Unexpected LingNet2 web ingress markers')
    clean = MANAGED.sub('', config)
    if release is None:
        return clean
    if not re.fullmatch(r'[a-f0-9]{64}', release) or clean.count(ANCHOR) != 1 or re.search(
            r'(?m)^\s*location[^\n]* /api/lingnet2(?:/|[ \t]|$)', production_route_config(clean, False)):
        raise ValueError('Expected a fixed release ID and the standard API ingress')
    block = f'''{BEGIN}
    location = {MOUNT} {{
        rewrite ^ {INTERNAL_INDEX} last;
    }}
    location = {INTERNAL_INDEX} {{
        internal;
        alias {ROOT}/releases/{release}/index.html;
        default_type text/html;
        charset utf-8;
        add_header Cache-Control "no-cache" always;
        add_header Content-Security-Policy "frame-ancestors 'self'" always;
        add_header X-Content-Type-Options "nosniff" always;
    }}
    location ~ "^{MOUNT}assets/[A-Za-z0-9_-]+[.](js|css)$" {{
        root {ROOT};
        try_files $uri @codeyun_lingnet2_sealed_asset;
        add_header Cache-Control "public, max-age=31536000, immutable";
        add_header X-Content-Type-Options "nosniff" always;
    }}
    location @codeyun_lingnet2_sealed_asset {{
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
{END}

'''
    return clean.replace(ANCHOR, block + ANCHOR)


def read_bundle(directory: Path) -> tuple[str, dict[str, bytes]]:
    files = {f'assets/{path.name}': path.read_bytes() for path in (directory / 'assets').iterdir()
             if ASSET.fullmatch(f'assets/{path.name}') and path.is_file() and not path.is_symlink()}
    html = (directory / 'index.html').read_bytes()
    refs = re.findall(r'''(?:src|href)=["']\./(assets/[^"']+)["']''', html.decode())
    if not any(name.endswith('.js') for name in refs) or any(name not in files for name in refs):
        raise ValueError('LingNet2 index does not reference a complete browser bundle')
    files['index.html'] = html
    digest = sha256(json.dumps({name: sha256(body).hexdigest() for name, body in files.items()},
                              sort_keys=True).encode()).hexdigest()
    return digest, files


def stage_bundle(client, password: str, release: str, files: dict[str, bytes]) -> None:
    scratch = f'/tmp/codeyun-lingnet2-web-{uuid4().hex}'
    destinations = {name: f'{ROOT}/' + (f'releases/{release}/index.html' if name == 'index.html' else MOUNT.lstrip('/') + name)
                    for name in files}
    with client.open_sftp() as sftp:
        sftp.mkdir(scratch, mode=0o700)
        try:
            for name, body in files.items():
                with sftp.open(f'{scratch}/{Path(name).name}', 'wb') as stream:
                    stream.write(body)
            command = ['set -eu', f'install -d -m 0755 {ROOT}/releases/{release} {ROOT}{MOUNT}assets']
            for name, dest in destinations.items():
                source = f'{scratch}/{Path(name).name}'
                temporary = f'{dest}.{Path(scratch).name}.new'
                command.append(f'if test -e {dest}; then cmp -s {source} {dest}; else '
                               f'install -m 0644 {source} {temporary} && mv -T {temporary} {dest}; fi')
            remote(client, '\n'.join(command), password)
        finally:
            for name in sftp.listdir(scratch):
                sftp.remove(f'{scratch}/{name}')
            sftp.rmdir(scratch)


def request_path(name: str) -> str:
    return MOUNT + ('' if name == 'index.html' else name)


def read_public(client: httpx.Client, path: str) -> httpx.Response:
    """Retry read-only verification when the public connection briefly stalls."""
    for delay in (1, 2):
        try:
            response = client.get(path)
        except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
            pass
        else:
            if response.status_code not in (502, 503, 504):
                return response
        sleep(delay)
    return client.get(path)


def publish(client, password: str, directory: Path | None, expected: str | None = None,
            *, use_public_proxy: bool = False) -> dict:
    original = read_site(client)
    release, files = read_bundle(directory) if directory else (None, {})
    if expected and release != expected:
        raise RuntimeError('The browser bundle changed after verification')
    updated = route_config(original.decode(), release).encode()
    with httpx.Client(base_url=PUBLIC, timeout=15, trust_env=use_public_proxy,
                      headers={'Connection': 'close'}) as public:
        paths = {MOUNT: (200,), MOUNT + 'host-preview.js': (200,), MOUNT + 'api/overview': (401,)}
        state_path = '/api/lingnet-host/release'
        state = read_public(public, state_path).raise_for_status().json()
        if state.get('mode') != 'primary' or not state.get('acceptingHandoff'):
            raise RuntimeError('LingNet2 production workspace is not accepting requests')
        bridge = read_public(public, MOUNT + 'host-preview.js').raise_for_status().content
        if release:
            stage_bundle(client, password, release, files)
        targets = paths | {request_path(name): (200,) for name in files}
        if updated != original:
            switch_site(client, password, original, updated, targets, None,
                        backup_group='lingnet2-web', verify_runtime=False)
        try:
            for name, expected in files.items():
                received = read_public(public, request_path(name)).raise_for_status()
                content_type = received.headers.get('content-type', '').split(';', 1)[0]
                media = ('text/html',) if name == 'index.html' else (
                    ('application/javascript', 'text/javascript') if name.endswith('.js') else ('text/css',))
                if received.content != expected or content_type not in media:
                    raise RuntimeError(f'Public bytes differ for {name}')
            if (read_public(public, state_path).raise_for_status().json() != state or
                    read_public(public, MOUNT + 'host-preview.js').raise_for_status().content != bridge or
                    read_public(public, MOUNT + 'api/overview').status_code != 401):
                raise RuntimeError('LingNet2 workspace or host identity contract changed')
        except Exception:
            if updated != original:
                switch_site(client, password, updated, original, paths, None,
                            backup_group='lingnet2-web', verify_runtime=False)
            raise
    return {'release': release, 'verifiedFiles': sorted(files), 'workspaceRevision': state.get('revision')}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--use-public-proxy', action='store_true',
                        help='allow the configured HTTPS proxy for verification of the public URL')
    commands = parser.add_subparsers(dest='command', required=True)
    publish_command = commands.add_parser('publish')
    publish_command.add_argument('dist', type=Path)
    publish_command.add_argument('--expected', help='only publish this verified bundle digest')
    commands.add_parser('disable', help='restore the sealed frontend at the production entry')
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'xlproject' / 'src'))
    import xlproject.loadenv  # noqa: F401
    import paramiko
    from filelock import FileLock
    from pyxllib.prog.xlenv import XlHosts
    from backend.core.settings import get_settings

    lock = get_settings().data_dir / 'deploy' / 'lingnet2-web.lock'
    lock.parent.mkdir(parents=True, exist_ok=True)
    link = XlHosts.find_link('xlpr0')
    password = XlHosts.find_passwd('xlpr0', 'ssh', 'chenkunze')
    with FileLock(str(lock), timeout=60), paramiko.SSHClient() as client:
        client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(link['ip'], port=XlHosts.find_locator(link, 'ssh'), username='chenkunze', password=password,
                       timeout=15, allow_agent=False, look_for_keys=False)
        print(json.dumps(publish(client, password, args.dist if args.command == 'publish' else None,
                                 getattr(args, 'expected', None), use_public_proxy=args.use_public_proxy)))


if __name__ == '__main__':
    main()
