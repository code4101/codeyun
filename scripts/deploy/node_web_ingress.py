"""Stage the Node API entry and switch the selected ingress through yun."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import re
import shlex
import sys
import uuid

from scripts.deploy.lingnet_ingress import PRODUCTION_BLOCK, PRODUCTION_MOUNT, PRODUCTION_RELEASE, production_route_config
from scripts.deploy.node_web_release import (
    ACCESS_EVENTS_URL, ACCESS_EVENT_UPGRADE_HEADERS, ACCESS_REVISION_URL, ACCESS_ROUTES, ACCOUNT_USAGE_URL,
    AUDIO_ENTRY_PATTERN, AUDIO_ENTRY_ROUTE, AUDIO_URL, DEFAULT_API_PROBES, EBOOK_DETAIL_PROBE_URL, EBOOK_LIST_URL,
    EBOOK_RESOURCE_PROBE_URL, EXACT_ROUTES, EXCHANGE_URL, GUIDE_FILE,
    CALENDAR_MEMOS_URL, CALENDAR_SUMMARY_HEADER, CALENDAR_SUMMARY_PROBE, CALENDAR_SUMMARY_URL,
    CALENDAR_WORKLOAD_URL, CODEX_WEEKLY_QUOTA_URL, FREEBILL_DASHBOARD_URL, FREEBILL_FILTERS_URL, FREEBILL_RECORDS_URL,
    FREEBILL_RULES_URL, JOB_EXPORT_URL, MUSIC_INSTRUMENTS_URL, MUSIC_JOB_PROBE_URLS,
    NOTE_CATEGORY_PALETTE_URLS,
    PAPER_AUTHOR_SEARCH_URL, PAPER_DISCOVERY_URL, PDF_SEARCH_PROBE_URL, PREPARATION_EVIDENCE_PROBE_URL,
    PREPARATION_OVERVIEW_URL,
    MYSTIA_ASSET_PREFIX, MYSTIA_ASSET_ROUTE, MYSTIA_MISSING_ASSET, PYTHON_PORT,
    ROUTES, SKILL_BOOK_READING_URL, THEATER_IMAGE_PATTERN, THEATER_IMAGE_ROUTE, THEATER_MISSING_IMAGE, THEATER_URL,
    TCG_CARDS_URL, TCG_CATALOG_HEADER, TCG_META_URL, VIDEO_FILE_PROBES, VIDEO_GROUP_PROBE_URL,
    VIDEO_PERSONAL_SUBTITLE_PROBE_URL, VIDEO_VTT_PROBE_URL,
    HttpProbe, admin_download_baselines, author_resume_baselines, common_site_logo_baselines, default_api_baselines, expected_responses,
    local_http_baseline, release_content, tcg_image_baselines,
)

ROOT = Path(__file__).resolve().parents[2]
SITE = '/etc/nginx/sites-available/code4101.com'
DOMAIN = 'code4101.com'
SLOTS = (18081, 18082)
BEGIN = '    # BEGIN codeyun-node-web'
END = '    # END codeyun-node-web'
ANCHOR = '    location /api {'
BLOCK = re.compile(rf'^{re.escape(BEGIN)}\n.*?^{re.escape(END)}\n\n', re.MULTILINE | re.DOTALL)
DEFAULT_LOCATION = re.compile(r'^    location /api \{\n(?:.*\n)*?    \}$', re.MULTILINE)
DEFAULT_MARKER = '        # codeyun-node-web-default'
PYTHON_UPSTREAM = f'        proxy_pass http://127.0.0.1:{PYTHON_PORT};'
DEFAULT_UPSTREAM = re.compile(
    rf'^{re.escape(DEFAULT_MARKER)}\n        proxy_pass http://127\.0\.0\.1:(18081|18082);\n'
    r'        proxy_next_upstream off;$', re.MULTILINE,
)
EXACT_LOCATION = re.compile(r'^\s*location\s+=\s+(\S+)\s*\{', re.MULTILINE)
AUDIO_ENTRY_LOCATION = f'location ~ {AUDIO_ENTRY_PATTERN} {{'
THEATER_IMAGE_LOCATION = f'location ~ {THEATER_IMAGE_PATTERN} {{'
# A regex location leaves /asset without the slash on FastAPI's original 307 path.
MYSTIA_ASSET_LOCATION = f'location ~ ^{MYSTIA_ASSET_PREFIX} {{'
MYSTIA_ASSET_OLD_LOCATION = f'location ^~ {MYSTIA_ASSET_PREFIX} {{'
MYSTIA_ASSET_CONFLICT = re.compile(
    rf'^\s*location\s+(?:(?:\^~|~)\s+)?\^?{re.escape(MYSTIA_ASSET_PREFIX)}\s*\{{', re.MULTILINE,
)


def active_port(config: str) -> int | None:
    matches = BLOCK.findall(config)
    if len(matches) > 1 or config.count(BEGIN) != len(matches) or config.count(END) != len(matches):
        raise ValueError('Unexpected Node ingress markers')
    if not matches:
        return None
    ports = set(re.findall(r'proxy_pass http://127\.0\.0\.1:(18081|18082);', matches[0]))
    if len(ports) != 1:
        raise ValueError('Cannot identify the active Node slot')
    return int(ports.pop())


def active_routes(config: str) -> tuple[str, ...]:
    managed = BLOCK.search(config)
    if not managed:
        return ()
    exact = tuple(EXACT_LOCATION.findall(managed[0]))
    asset_locations = (MYSTIA_ASSET_LOCATION, MYSTIA_ASSET_OLD_LOCATION)
    audio = (AUDIO_ENTRY_ROUTE,) if AUDIO_ENTRY_LOCATION in managed[0] else ()
    assets = (MYSTIA_ASSET_ROUTE,) if any(location in managed[0] for location in asset_locations) else ()
    theater_images = (THEATER_IMAGE_ROUTE,) if THEATER_IMAGE_LOCATION in managed[0] else ()
    return (*exact, *audio, *assets, *theater_images)


def active_default_api(config: str) -> bool:
    clause = DEFAULT_LOCATION.search(config)
    match = DEFAULT_UPSTREAM.search(clause[0]) if clause else None
    if config.count(DEFAULT_MARKER) != int(match is not None) or (match and int(match[1]) != active_port(config)):
        raise ValueError('Unexpected default API gateway configuration')
    return match is not None


def route_config(config: str, port: int | None, *, default_api: bool = False) -> str:
    active_port(config)
    if active_default_api(config):
        config = DEFAULT_UPSTREAM.sub(PYTHON_UPSTREAM, config)
    clean = BLOCK.sub('', config)
    if (clean.count(ANCHOR) != 1 or set(EXACT_ROUTES).intersection(EXACT_LOCATION.findall(clean))
            or AUDIO_ENTRY_LOCATION in clean or THEATER_IMAGE_LOCATION in clean or MYSTIA_ASSET_CONFLICT.search(clean)):
        raise ValueError('Expected the standard API block and no conflicting Node Web routes')
    if port is None:
        return clean
    if port not in SLOTS:
        raise ValueError('Invalid Node slot')
    if default_api:
        clause = DEFAULT_LOCATION.search(clean)
        if (not clause or clause[0].count(PYTHON_UPSTREAM) != 1 or 'proxy_next_upstream ' in clause[0]
                or 'proxy_set_header X-Forwarded-Proto $scheme;' not in clause[0]
                or 'proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;' not in clause[0]):
            raise ValueError('Expected the original API upstream and its trusted forwarding headers')
        switched = clause[0].replace(PYTHON_UPSTREAM, f'''{DEFAULT_MARKER}
        proxy_pass http://127.0.0.1:{port};
        proxy_next_upstream off;''')
        clean = clean[:clause.start()] + switched + clean[clause.end():]
    locations = tuple(f'location = {path} {{' for path in EXACT_ROUTES) + (
        AUDIO_ENTRY_LOCATION, MYSTIA_ASSET_LOCATION, THEATER_IMAGE_LOCATION,
    )
    access_locations = {f'location = {path} {{' for path in ACCESS_ROUTES}
    event_location = f'location = {ACCESS_EVENTS_URL} {{'
    fallback = '        proxy_intercept_errors on;\n        error_page 502 503 504 = @codeyun_node_python;'
    websocket = '        proxy_set_header Upgrade $http_upgrade;\n        proxy_set_header Connection "upgrade";\n'
    proxies = ''.join(f'''    {location}
        proxy_pass http://127.0.0.1:{port};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_connect_timeout 2s;
        proxy_read_timeout {120 if location == event_location else 5}s;
{websocket if location == event_location else ''}{'        proxy_next_upstream off;' if location in access_locations else fallback}
    }}
''' for location in locations)
    block = f'''{BEGIN}
{proxies}    location @codeyun_node_python {{
        proxy_pass http://127.0.0.1:{PYTHON_PORT};
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}
{END}

'''
    return clean.replace(ANCHOR, block + ANCHOR)


def remote(client, command: str, password: str | None = None, *, timeout: int = 40) -> bytes:
    cmd = command if password is None else "sudo -S -p '' sh -c " + shlex.quote(command)
    stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
    if password is not None:
        stdin.write(password + '\n')
        stdin.flush()
    stdin.channel.shutdown_write()
    result, errors = stdout.read(), stderr.read()
    if stdout.channel.recv_exit_status():
        raise RuntimeError(errors.decode('utf-8', 'replace').strip() or 'Remote stage failed')
    return result


def read_site(client) -> bytes:
    with client.open_sftp() as sftp, sftp.open(SITE, 'rb') as stream:
        return stream.read()


def websocket_probe_args() -> str:
    return '--http1.1 ' + ' '.join(f'-H {shlex.quote(f"{name}: {value}")}' for name, value in ACCESS_EVENT_UPGRADE_HEADERS)


def calendar_summary_probe_args() -> str:
    return "-H 'Content-Type: application/json' --data-binary " + shlex.quote(CALENDAR_SUMMARY_PROBE)


def probe_slot(client, port: int, revision: str, expected: dict[str, HttpProbe]) -> None:
    for path, probe in expected.items():
        url = shlex.quote(f'http://127.0.0.1:{port}{path}')
        flags = websocket_probe_args() if path == ACCESS_EVENTS_URL else ''
        if path == CALENDAR_SUMMARY_URL:
            flags = calendar_summary_probe_args()
        # The catalogue probes compare complete multi-megabyte responses across STCP.
        try:
            wire = remote(client, f"curl -sSi --noproxy '*' --connect-timeout 5 --max-time 30 {flags} {url}")
        except RuntimeError as error:
            raise RuntimeError(f'Node slot request failed for {path}: {error}') from error
        metadata, separator, body = wire.partition(b'\r\n\r\n')
        header_items = [(key.strip().lower(), value.strip()) for key, _, value in
                        (line.partition(b':') for line in metadata.split(b'\r\n')[1:])]
        headers = dict(header_items)
        challenge = b', '.join(value for key, value in header_items if key == b'www-authenticate').decode('latin-1')
        if not probe.matches_authenticate(challenge):
            raise RuntimeError(f'Node slot authentication challenge differs from Python for {path}')
        status = metadata.split(maxsplit=2)[1:2]
        if (not separator or status != [str(probe.status).encode('ascii')] or headers.get(b'x-codeyun-web-runtime') != b'nodejs'
                or headers.get(b'x-codeyun-web-revision') != revision.encode('ascii')
                or (probe.native_header and headers.get(probe.native_header.lower().encode('ascii')) != b'typescript')
                or not probe.matches_body(body, headers.get(b'content-type', b'').decode('ascii', 'replace') or None)):
            raise RuntimeError(f'Node slot failed tunneled response verification for {path}')


def switch_site(client, password: str, original: bytes, updated: bytes,
                expected: dict[str, tuple[int, ...]], revision: str | None, *, backup_group: str = 'node-web',
                verify_runtime: bool = True) -> None:
    if backup_group not in ('node-web', 'lingnet-web'):
        raise ValueError('Unknown CodeYun ingress backup group')
    token = uuid.uuid4().hex
    staged = f'/tmp/codeyun-node-web-{token}.conf'
    site = shlex.quote(SITE)
    backup = shlex.quote(SITE + f'.{backup_group}.previous')
    temp = shlex.quote(SITE + f'.node-web-{token}.new')
    quote_stage = shlex.quote(staged)
    digest = hashlib.sha256(original).hexdigest()
    with client.open_sftp() as sftp, sftp.open(staged, 'w') as stream:
        sftp.chmod(staged, 0o600)
        stream.write(updated)
    curl = f"curl -sS --noproxy '*' --connect-timeout 4 --max-time 30 --resolve {DOMAIN}:443:127.0.0.1"
    guard = f'https://{DOMAIN}/api/fanxiu/kernel-scheduler/status'
    probes = ' '.join(shlex.quote(f"{','.join(map(str, statuses))}|https://{DOMAIN}{path}")
                      for path, statuses in expected.items())
    check_header = (f"grep -qi '^x-codeyun-web-revision: {revision}$'" if revision else
                    "awk 'tolower($1) == \"x-codeyun-web-runtime:\" { found=1 } END { exit found }'")
    if not verify_runtime:
        check_header = 'cat >/dev/null'
    default_path, default_status = DEFAULT_API_PROBES[0]
    python_default_probe = ''
    if revision and default_path not in expected:
        default_url = shlex.quote(f'https://{DOMAIN}{default_path}')
        python_default_probe = f'''
headers=$({curl} -o /dev/null -D - {default_url})
if [ "$(printf '%s\\n' "$headers" | awk 'NR == 1 {{print $2}}')" != {default_status} ] ||
   printf '%s\\n' "$headers" | grep -qi '^x-codeyun-web-runtime:'; then
    echo 'Default API did not return to Python' >&2; exit 1
fi
'''
    command = f'''set -eu
exec 9>/run/lock/codeyun-node-web-ingress.lock
flock -w 8 9
candidate={temp}
rollback={backup}
changed=0
cleanup() {{
    if [ "$changed" = 1 ]; then
        cp -p "$rollback" "$candidate"
        mv -f "$candidate" {site}
        nginx -t >/dev/null 2>&1 && systemctl reload nginx
    fi
    rm -f "$candidate" {quote_stage}
}}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
test ! -L {site}
test "$(sha256sum {site} | cut -d ' ' -f1)" = {digest}
before=$({curl} -o /dev/null -w '%{{http_code}}' {shlex.quote(guard)})
case "$before" in 401|403) ;; *) echo 'Cannot confirm baseline route permission' >&2; exit 1;; esac
cp -p {site} "$rollback"
cp -p {site} "$candidate"
cat {quote_stage} > "$candidate"
changed=1
mv -f "$candidate" {site}
if ! nginx -t >/dev/null 2>&1 || ! systemctl reload nginx; then
    echo 'Nginx validation or reload failed' >&2; exit 1
fi
ok=0
for i in 1 2 3 4 5 6; do
    ok=1
    for probe in {probes}; do
        url=${{probe#*|}}
        allowed=${{probe%%|*}}
        if [ "$url" = {shlex.quote(f'https://{DOMAIN}{ACCESS_EVENTS_URL}')} ]; then
            set -- {websocket_probe_args()}
        elif [ "$url" = {shlex.quote(f'https://{DOMAIN}{CALENDAR_SUMMARY_URL}')} ]; then
            set -- {calendar_summary_probe_args()}
        else
            set --
        fi
        if ! headers=$({curl} "$@" -o /dev/null -D - "$url") ||
           ! printf '%s\n' "$headers" | tr -d '\r' | {check_header}; then
            ok=0; break
        fi
        status=$(printf '%s\n' "$headers" | awk 'NR == 1 {{print $2}}')
        case ",$allowed," in
            *",$status,"*) ;;
            *) ok=0; break;;
        esac
        if [ "$url" = {shlex.quote(f'https://{DOMAIN}{CALENDAR_SUMMARY_URL}')} ] &&
           ! printf '%s\n' "$headers" | tr -d '\r' | grep -qi '^{CALENDAR_SUMMARY_HEADER}: typescript$'; then
            ok=0; break
        fi
    done
    if [ "$ok" = 1 ]; then break; fi
    sleep 0.25
done
if [ "$ok" != 1 ] || [ "$({curl} -o /dev/null -w '%{{http_code}}' {shlex.quote(guard)})" != "$before" ]; then
    echo 'Gateway route or permission probe failed' >&2; exit 1
fi
{python_default_probe}
changed=0
'''
    try:
        remote(client, command, password, timeout=120)
    finally:
        try:
            with client.open_sftp() as sftp:
                sftp.remove(staged)
        except FileNotFoundError:
            pass


def lingnet_origin_ready(client, port: int, mount: str = PRODUCTION_MOUNT) -> bool:
    """Test the tunnel from yun, where public Nginx connects to it."""
    origin = f'http://127.0.0.1:{port}'
    probes = ((PRODUCTION_RELEASE, 200), (mount + '/api/health', 200),
              (mount + '/api/overview', 401))
    curl = "curl -sS --noproxy '*' --connect-timeout 3 --max-time 5 -H 'Host: code4101.com' -H 'X-Forwarded-Proto: https'"
    commands = (f'''test "$({curl} -o /dev/null -w '%{{http_code}}' {shlex.quote(origin + path)} 2>/dev/null || true)" = {status}'''
                for path, status in probes)
    return remote(client, 'if ' + ' && '.join(commands) + '; then echo ready; else echo unavailable; fi',
                  timeout=18).strip() == b'ready'


def deploy(client, password: str, command: str) -> dict:
    from backend.core.services.launcher import run_quiet

    original = read_site(client)
    config = original.decode('utf-8')
    current = active_port(config)
    current_default = active_default_api(config)
    current_routes = active_routes(config)
    lingnet_origin = production_route_config(config, False) != config
    if command == 'recover-lingnet-origin':
        managed = PRODUCTION_BLOCK.search(config)
        bridge_only = bool(managed and 'return 307 /api/lingnet2/host-preview.js' in managed[0]
                           and f'location {PRODUCTION_MOUNT}/ {{' not in managed[0])
        origin = 'python-tunnel' if lingnet_origin else 'default'
        if bridge_only:
            origin = 'legacy-bridge'
        if not bridge_only and (not current_default or current is None):
            return {'lingnet_origin': origin, 'changed': False, 'reason': 'no-independent-node-tunnel'}
        default_port = current if current_default else PYTHON_PORT
        use_python = lingnet_origin and not bridge_only
        serving, alternate = (PYTHON_PORT, default_port) if use_python else (default_port, PYTHON_PORT)
        mount = '/api/lingnet2' if bridge_only else PRODUCTION_MOUNT
        if lingnet_origin_ready(client, serving, mount) or lingnet_origin_ready(client, serving, mount):
            return {'lingnet_origin': origin, 'changed': False, 'reason': 'serving-origin-available'}
        if not lingnet_origin_ready(client, alternate) or not lingnet_origin_ready(client, alternate):
            return {'lingnet_origin': origin, 'changed': False, 'reason': 'no-confirmed-healthy-alternate'}
        command = 'disable-lingnet-origin' if use_python else 'deploy-lingnet-origin'
    if command in ('deploy-lingnet-origin', 'disable-lingnet-origin'):
        enabled = command == 'deploy-lingnet-origin'
        updated = production_route_config(config, enabled, port=PYTHON_PORT).encode('utf-8')
        if updated != original:
            probes = {
                '/api/health': (200,),
                '/api/auth/me': (401,),
                PRODUCTION_RELEASE: (200,),
                PRODUCTION_MOUNT + '/': (200,),
                PRODUCTION_MOUNT + '/host-preview.js': (200,),
                PRODUCTION_MOUNT + '/api/health': (200,),
                PRODUCTION_MOUNT + '/api/overview': (401,),
                PRODUCTION_MOUNT + '/api/events': (401,),
                PRODUCTION_MOUNT + '/api/runtime/service/reload-launcher': (404,),
            }
            switch_site(client, password, original, updated, probes, None, verify_runtime=False)
        return {'lingnet_origin': 'python-tunnel' if enabled else 'default', 'changed': updated != original}
    if command == 'status' or (command == 'disable-gateway' and not current_default):
        return {'routes': current_routes, 'runtime': 'nodejs' if current else 'python', 'port': current,
                'default_api': 'nodejs' if current_default else 'python',
                'lingnet_origin': 'python-tunnel' if lingnet_origin else 'default'}
    if command == 'disable':
        updated = route_config(config, None).encode('utf-8')
        if updated != original:
            expected = {}
            for path in current_routes:
                if path == AUDIO_ENTRY_ROUTE:
                    expected[f'{AUDIO_URL}/0'] = (200, 403, 404)
                elif path in {THEATER_URL, AUDIO_URL, f'{AUDIO_URL}/meta'}:
                    expected[path] = (200, 403)
                elif path == EXCHANGE_URL:
                    expected[path] = (200, 503)
                elif path == ACCESS_REVISION_URL:
                    expected[path] = (401,)
                elif path == ACCESS_EVENTS_URL:
                    expected[path] = (403,)
                elif path == MUSIC_INSTRUMENTS_URL:
                    expected[path] = (200, 404)
                elif path == MYSTIA_ASSET_ROUTE:
                    expected[MYSTIA_MISSING_ASSET] = (404,)
                elif path == THEATER_IMAGE_ROUTE:
                    expected[THEATER_MISSING_IMAGE] = (403, 404)
                else:
                    expected[path] = (200,)
            if current_default:
                expected.update((path, (status,)) for path, status in DEFAULT_API_PROBES)
            switch_site(client, password, original, updated, expected, None)
        return {'routes': current_routes, 'runtime': 'python', 'previous_port': current}
    default_api = command == 'deploy-gateway' or (command == 'deploy' and current_default)
    revision, files = release_content(ROOT)
    probes = expected_responses(json.loads(files[GUIDE_FILE]), mystia=True, theater=True, theater_images=True, audio=True,
                                exchange=True, music_instruments=True, open_scores=True, multitrack_library=True,
                                mystia_assets=True, access_gateway=True, zaohua_furnaces=default_api,
                                open_score_details=default_api)
    if default_api:
        probes.update(default_api_baselines())
        probes.update(admin_download_baselines())
        probes.update(author_resume_baselines())
        probes.update(common_site_logo_baselines())
        probes[CALENDAR_WORKLOAD_URL] = local_http_baseline(CALENDAR_WORKLOAD_URL, {401})
        probes[CALENDAR_MEMOS_URL] = local_http_baseline(CALENDAR_MEMOS_URL, {200})
        calendar_summary = local_http_baseline(CALENDAR_SUMMARY_URL, {200}, json_body=CALENDAR_SUMMARY_PROBE)
        probes[CALENDAR_SUMMARY_URL] = replace(calendar_summary, native_header=CALENDAR_SUMMARY_HEADER)
        probes.update((path, local_http_baseline(path, {200})) for path in NOTE_CATEGORY_PALETTE_URLS)
        probes[CODEX_WEEKLY_QUOTA_URL] = local_http_baseline(CODEX_WEEKLY_QUOTA_URL, {401})
        probes[PAPER_DISCOVERY_URL] = local_http_baseline(PAPER_DISCOVERY_URL, {403})
        probes[PAPER_AUTHOR_SEARCH_URL] = local_http_baseline(PAPER_AUTHOR_SEARCH_URL, {403})
        probes[ACCOUNT_USAGE_URL] = local_http_baseline(ACCOUNT_USAGE_URL, {401})
        for path in (EBOOK_LIST_URL, EBOOK_DETAIL_PROBE_URL, EBOOK_RESOURCE_PROBE_URL, SKILL_BOOK_READING_URL, JOB_EXPORT_URL):
            probes[path] = local_http_baseline(path, {401})
        for path in (PREPARATION_OVERVIEW_URL, PREPARATION_EVIDENCE_PROBE_URL, VIDEO_VTT_PROBE_URL,
                     VIDEO_GROUP_PROBE_URL, VIDEO_PERSONAL_SUBTITLE_PROBE_URL):
            probes[path] = local_http_baseline(path, {401})
        for path in (PDF_SEARCH_PROBE_URL, *MUSIC_JOB_PROBE_URLS):
            probes[path] = local_http_baseline(path, {404})
        probes.update((path, local_http_baseline(path, {status})) for path, status in VIDEO_FILE_PROBES.items())
        for path in (TCG_META_URL, f'{TCG_CARDS_URL}?page_size=1'):
            tcg_catalog = local_http_baseline(path, {200})
            probes[path] = replace(tcg_catalog, native_header=TCG_CATALOG_HEADER)
        probes.update(tcg_image_baselines(probes[f'{TCG_CARDS_URL}?page_size=1'].body))
        probes['/api/paper-research/papers'] = local_http_baseline('/api/paper-research/papers', {403})
        paper_detail = '/api/paper-research/papers/__codeyun_gateway_probe__'
        probes[paper_detail] = local_http_baseline(paper_detail, {403})
        for suffix in ('pdf', 'zh', 'refs', 'refs/1.pdf', 'html', 'html/assets/example.png', 'faq', 'highlights', 'analysis'):
            path = f'{paper_detail}/{suffix}'
            probes[path] = local_http_baseline(path, {403})
        for endpoint in (FREEBILL_RULES_URL, FREEBILL_DASHBOARD_URL, FREEBILL_RECORDS_URL, FREEBILL_FILTERS_URL):
            path = f'{endpoint}?dataset=demo'
            probes[path] = local_http_baseline(path, {401, 403})
    default_runtime = 'nodejs' if default_api else 'python'
    if current is not None and current_default == default_api and current_routes == ROUTES and MYSTIA_ASSET_LOCATION in config:
        try:
            probe_slot(client, current, revision, probes)
            return {'routes': ROUTES, 'runtime': 'nodejs', 'port': current, 'revision': revision, 'status': 'unchanged',
                    'default_api': default_runtime}
        except (ValueError, RuntimeError):
            pass
    candidate = SLOTS[1] if current == SLOTS[0] else SLOTS[0]
    updated = route_config(config, candidate, default_api=default_api).encode('utf-8')
    args = [sys.executable, '-m', 'scripts.deploy.node_web_candidate', 'stage', '--port', str(candidate), '--python-gateway']
    if default_api:
        args.append('--default-api')
    result = run_quiet(args, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        try:
            detail = json.loads(result.stdout).get('error')
        except (AttributeError, ValueError):
            detail = None
        raise RuntimeError(f'Local Node candidate staging failed on port {candidate}: {detail or "no diagnostic"}')
    probe_slot(client, candidate, revision, probes)
    expected = {path: (probe.status,) for path, probe in probes.items() if path != '/health'}
    switch_site(client, password, original, updated, expected, revision)
    return {'routes': ROUTES, 'runtime': 'nodejs', 'port': candidate, 'revision': revision, 'previous_port': current,
            'default_api': default_runtime}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('status', 'deploy', 'deploy-gateway', 'disable-gateway', 'disable',
                                            'deploy-lingnet-origin', 'disable-lingnet-origin', 'recover-lingnet-origin'))
    args = parser.parse_args()

    sys.path.insert(0, str(ROOT.parent / 'xlproject' / 'src'))
    import xlproject.loadenv  # noqa: F401
    from filelock import FileLock
    import paramiko
    from pyxllib.prog.xlenv import XlHosts
    from backend.core.settings import get_settings

    lock_dir = get_settings().data_dir / 'deploy/node-web'
    lock_dir.mkdir(parents=True, exist_ok=True)
    link = XlHosts.find_link('xlpr0')
    password = XlHosts.find_passwd('xlpr0', 'ssh', 'chenkunze')
    with FileLock(lock_dir / 'ingress.lock', timeout=60), paramiko.SSHClient() as client:
        client.load_system_host_keys()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(link['ip'], port=XlHosts.find_locator(link, 'ssh'), username='chenkunze', password=password,
                       timeout=15, allow_agent=False, look_for_keys=False)
        print(json.dumps(deploy(client, password, args.command)))


if __name__ == '__main__':
    main()
