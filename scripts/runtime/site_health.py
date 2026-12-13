"""Record CodeYun's public, host, and LingNet health without changing service state."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys
from time import monotonic
from urllib.parse import urljoin, urlsplit

import httpx

PUBLIC = 'https://code4101.com'
HOST = 'http://127.0.0.1:8000'
HOST_RELEASE = '/api/lingnet-host/release'
ACCESS_CONTEXT = '/api/access/context'
LINGNET_MOUNT = '/lingnet'


def public_checks(mount: str) -> dict:
    return {
        'website_html': (PUBLIC + '/cluster/lingnet', 'html'),
        'website_api': (PUBLIC + '/api/health', 'json'),
        'public_access_context': (PUBLIC + ACCESS_CONTEXT, 'access_context'),
        'public_host_api': (PUBLIC + HOST_RELEASE, 'release'),
        'public_lingnet_api': (PUBLIC + mount + '/api/health', 'json'),
        'lingnet_html': (PUBLIC + mount + '/', 'html'),
        'lingnet_bridge': (PUBLIC + mount + '/host-preview.js', 'javascript', 'HEAD'),
        'website_lingnet_bridge': (PUBLIC + LINGNET_MOUNT + '/host-preview.js', 'bridge'),
    }


PUBLIC_CHECKS = public_checks(LINGNET_MOUNT)
PUBLIC_FIRST_BYTE_MS = 2500
LOCAL_FIRST_BYTE_MS = 500


def recheck_method(name: str) -> str:
    route = PUBLIC_CHECKS.get(name, ())
    return route[2] if len(route) > 2 else 'GET'


# Nginx writes a valid upstream HTTP 503 to the access log even when its error log is empty.
# The combined log provides aggregate failures and an optional timestamp for an exact stop route.
ACCESS_FAILURE_COUNTS = r'''
    BEGIN { months = "JanFebMarAprMayJunJulAugSepOctNovDec" }
    $4 ~ /^\[[0-9][0-9]\/[A-Za-z][A-Za-z][A-Za-z]\/[0-9][0-9][0-9][0-9]:/ {
        month = index(months, substr($4,5,3))
        if (!month) next
        stamp = substr($4,9,4) sprintf("-%02d-", (month+2)/3) substr($4,2,2) "T" substr($4,14,8)
        if (stamp < since) exit
        if (stamp > until) next
        if (stop_path && $7 == stop_path && $6 == "\"POST" && $9 == 200 && !stopped)
            stopped = stamp substr($5,1,5)
        if ($9 !~ /^5[0-9][0-9]$/) next
        path = $7
        sub(/[?].*$/, "", path)
        if (($6 == "\"GET" || $6 == "\"HEAD") && (path == context_path || path == context_path "/revision" || path == release_path)) {
            shell[path]++
            if (!shell_last[path]) shell_last[path] = stamp
            shell_first[path] = stamp
            next
        }
        if ($7 != mount && index($7, mount "/") != 1 && index($7, mount "?") != 1) next
        if ($6 == "\"GET" || $6 == "\"HEAD") reads++
        else {
            other_methods++
            if ($6 == "\"POST" && path == mount "/api/host-session") host_sessions++
            if ($6 == "\"POST" && path == mount "/api/submissions") submissions++
        }
        if ($9 == 503) unavailable++
        if (!first_failure || stamp < first_failure) first_failure = stamp
        if (stamp > last_failure) last_failure = stamp
    }
    END { print reads+0, other_methods+0, unavailable+0, (first_failure ? first_failure : "-"), (last_failure ? last_failure : "-"), host_sessions+0, submissions+0
          if (stopped) print "stop", stopped
          for (path in shell) print "shell", path, shell[path], shell_first[path], shell_last[path] }
'''
SCRIPT = re.compile(r'<script\b[^>]*\bsrc="((?:/|\./)?assets/[\w.-]+\.js)"')
TRANSPORT_PHASES = {'connect_tcp': 'dns_and_tcp', 'start_tls': 'tls', 'receive_response_headers': 'response_headers'}


def live_binding(client: httpx.Client, log: Path, origin: str, mount: str) -> tuple[str, str]:
    """A staged checkout may describe the next release. Prefer the mount registered on the running host."""
    try:
        response = client.get(HOST + mount + '/api/health')
        if response.is_success:
            health = response.json()
            if isinstance(health, dict) and (health.get('ok') is True or health.get('status') == 'ok'):
                return origin, mount
        elif response.status_code != 404:
            # A registered but unhealthy mount must still produce an incident.
            release = client.get(HOST + HOST_RELEASE)
            if release.is_success:
                return origin, mount
    except (httpx.HTTPError, ValueError):
        pass
    # The live binding was measured by this probe. Retain it while the host is unavailable or
    # still serves the earlier release. Never route the monitoring credential off loopback.
    for path in (log, log.with_suffix(log.suffix + '.1')):
        if not path.is_file():
            continue
        for line in reversed(path.read_bytes().splitlines()):
            try:
                sample = json.loads(line)
            except ValueError:
                continue
            binding = sample.get('lingnet_binding') or {}
            old_origin, old_mount = binding.get('origin'), binding.get('mount')
            if ('sessions' in (sample.get('queue_health') or {}) and isinstance(old_origin, str)
                    and re.fullmatch(r'http://127\.0\.0\.1:[1-9][0-9]{0,4}', old_origin)
                    and int(old_origin.rsplit(':', 1)[1]) <= 65535 and isinstance(old_mount, str)
                    and re.fullmatch(r'(?:/[a-zA-Z0-9_-]+)+', old_mount)):
                return old_origin, old_mount
    return origin, mount


def probe(client: httpx.Client, url: str, kind: str = 'json', method: str = 'GET') -> tuple[dict, httpx.Response | None]:
    """Check the expected response shape so a proxy error or SPA fallback cannot pass."""
    start = monotonic()
    result: dict = {'status': None, 'ok': False}
    if kind == 'javascript' and method == 'GET':
        result['asset_path'] = urlsplit(url).path
    response = None
    phase_starts: dict[str, float] = {}
    phase_ms: dict[str, int] = {}

    def record_phase(event: str, _info: dict) -> None:
        # Capture the original sample; a fresh curl connection can be fast after a slow request.
        operation, _, state = event.rpartition('.')
        phase = TRANSPORT_PHASES.get(operation.rsplit('.', 1)[-1])
        if phase is None:
            return
        if state == 'started':
            phase_starts[phase] = monotonic()
        elif phase in phase_starts and state in ('complete', 'failed'):
            elapsed = monotonic() - phase_starts.pop(phase)
            phase_ms[phase] = phase_ms.get(phase, 0) + round(elapsed * 1000)

    extensions = {'trace': record_phase} if url.startswith(PUBLIC + '/') else None
    try:
        with client.stream(method, url, extensions=extensions, follow_redirects=kind == 'bridge') as response:
            result.update(status=response.status_code, first_byte_ms=round((monotonic() - start) * 1000))
            content_type = response.headers.get('content-type', '').split(';', 1)[0]
            if response.status_code == 200:
                if kind == 'bridge' and content_type in ('text/javascript', 'application/javascript'):
                    response.read()
                    result['ok'] = (response.url.copy_with(path='/', query=None, fragment=None) == PUBLIC + '/'
                                    and 'createHostPreview' in response.text)
                elif kind == 'javascript':
                    if content_type in ('text/javascript', 'application/javascript'):
                        if method == 'HEAD':
                            result['ok'] = True
                        else:
                            # Read through EOF. A 200 header can precede a truncated or stalled bundle.
                            result['content_encoding'] = response.headers.get('content-encoding', 'identity')
                            try:
                                result['ok'] = sum(len(chunk) for chunk in response.iter_bytes()) > 0
                            finally:
                                result['download_bytes'] = response.num_bytes_downloaded
                elif kind == 'html' and content_type == 'text/html':
                    response.read()
                    result['ok'] = SCRIPT.search(response.text) is not None
                elif kind in ('json', 'release', 'access_context') and content_type == 'application/json':
                    response.read()
                    data = response.json()
                    if isinstance(data, dict) and kind == 'release':
                        result['ok'] = data.get('mode') in ('enabled', 'primary')
                        result['revision'] = data.get('revision')
                    elif isinstance(data, dict) and kind == 'access_context':
                        # The shell reads this before opening a session. Measure a guest read and log no access data.
                        result['ok'] = (isinstance(data.get('subject'), dict)
                                        and isinstance(data.get('effective_keys'), list)
                                        and isinstance(data.get('navigation_revision'), str))
                    elif isinstance(data, dict):
                        result['ok'] = data.get('ok') is True or data.get('status') == 'ok'
    except (httpx.HTTPError, ValueError) as error:
        result['error'] = type(error).__name__
    result['total_ms'] = round((monotonic() - start) * 1000)
    if phase_ms:
        result['phase_ms'] = phase_ms
    return result, response


def resolve_public(family: socket.AddressFamily) -> dict:
    """Time the system resolver alongside the request, before the DNS cache is warm."""
    start = monotonic()
    try:
        records = socket.getaddrinfo(urlsplit(PUBLIC).hostname, 443, family, socket.SOCK_STREAM)
        result = {'addresses': len({r[4][0] for r in records})}
    except OSError as error:
        result = {'resolver_error': error.errno}
    return {**result, 'ms': round((monotonic() - start) * 1000)}


def compare_dns_resolvers() -> dict:
    """Compare the configured resolver and an independent public resolver without changing either."""
    from backend.core.services.launcher import run_quiet

    helper = Path(__file__).with_name('site_dns_compare.mjs')
    try:
        response = run_quiet(['node', str(helper), urlsplit(PUBLIC).hostname],
                             capture_output=True, text=True, check=True, timeout=5)
        return json.loads(response.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return {'error': type(error).__name__}


def orphaned_dispatcher(origin: str):
    """Identify the production Node listener even while its launcher source is being replaced."""
    import psutil

    port = urlsplit(origin).port
    listener = next((c for c in psutil.net_connections(kind='tcp4') if c.status == psutil.CONN_LISTEN
                     and c.laddr == ('127.0.0.1', port) and c.pid), None)
    if listener:
        try:
            node = psutil.Process(listener.pid)
            if node.name().lower() == 'node.exe' and node.parent() is None:
                entry = Path(node.cwd()) / 'server' / 'main.ts'
                if any(Path(a) == entry for a in node.cmdline()[1:]):
                    return node.pid
        except psutil.NoSuchProcess:
            pass
    return None


def run_probe(lingnet_origin: str, mount: str = LINGNET_MOUNT) -> dict:
    checks = {
        **public_checks(mount),
        'local_host_api': (HOST + '/api/health', 'json'),
        'local_access_context': (HOST + ACCESS_CONTEXT, 'access_context'),
        'local_host_route': (HOST + HOST_RELEASE, 'release'),
        'local_lingnet_gateway': (HOST + mount + '/api/health', 'json'),
        'local_lingnet_api': (lingnet_origin + mount + '/api/health', 'json'),
    }
    # Time the same dual-stack lookup used by new HTTP connections. On Windows
    # it can take seconds even when a cached IPv4-only lookup is immediate.
    families = {'system': socket.AF_UNSPEC, 'ipv4': socket.AF_INET, 'ipv6': socket.AF_INET6}
    with (httpx.Client(trust_env=False, timeout=6, headers={'User-Agent': 'CodeYun-site-health/1'}) as client,
          ThreadPoolExecutor(max_workers=len(checks) + len(families) + 1) as pool):
        probes = {name: pool.submit(probe, client, *args) for name, args in checks.items()}
        dns = {label: pool.submit(resolve_public, family) for label, family in families.items()}
        # A later recheck often hits a warm cache after a six-second Windows DNS stall.
        _, pending_dns = wait([dns['system']], timeout=1)
        wire_dns = pool.submit(compare_dns_resolvers) if pending_dns else None
        measured = {name: job.result() for name, job in probes.items()}
        assets = {}
        for name in ('website_html', 'lingnet_html'):
            item, response = measured[name]
            if item['ok'] and response is not None:
                match = SCRIPT.search(response.text)
                assert match is not None
                asset = urljoin(checks[name][0], match[1])
                assets[name.replace('_html', '_entry_js')] = pool.submit(probe, client, asset, 'javascript')
        measured.update((name, job.result()) for name, job in assets.items())
    results = {name: item for name, (item, _) in measured.items()}
    return {
        'at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'checks': results,
        'accept_encoding': client.headers['accept-encoding'],
        'public_dns': {name: job.result() for name, job in dns.items()},
        **({'dns_during_delay': wire_dns.result()} if wire_dns else {}),
        'failed': [name for name, item in results.items() if not item['ok']],
        'slow': [name for name, item in results.items() if item['ok'] and
                 item['total_ms' if 'download_bytes' in item else 'first_byte_ms'] > (
            LOCAL_FIRST_BYTE_MS if name.startswith('local_') else PUBLIC_FIRST_BYTE_MS)],
    }


def recent_ingress_errors(now: datetime, *, check_edge: bool = False, mount: str = LINGNET_MOUNT,
                          assets: dict[str, str] | None = None, stop_session: str | None = None,
                          accept_encoding: str = 'gzip') -> dict:
    """Retry a timed-out read once, preserving the window and the first failure."""
    options = dict(check_edge=check_edge, mount=mount, assets=assets, stop_session=stop_session,
                   accept_encoding=accept_encoding)
    result = _read_ingress_errors(now, **options)
    if result.get('error') == 'TimeoutError':
        result = _read_ingress_errors(now, **options)
        result['first_error'] = 'TimeoutError'
    return result


def _read_ingress_errors(now: datetime, *, check_edge: bool, mount: str, assets: dict[str, str] | None,
                         stop_session: str | None = None, accept_encoding: str = 'gzip') -> dict:
    """Return aggregate errors and, when requested, one session's successful stop timestamp."""
    import paramiko
    from pyxllib.prog.xlenv import XlHosts
    from scripts.deploy.node_web_ingress import remote

    # Cover the half-hour schedule plus startup jitter. Read newest first across
    # rotation so unrelated traffic cannot crowd earlier errors out of the window.
    since = now - timedelta(minutes=35)
    command = rf'''log=/var/log/nginx/error.log
        test -r "$log" || exit 1
        set -- "$log"
        if test -r "$log.1"; then set -- "$log" "$log.1"; fi
        tac "$@" | awk -v since='{since:%Y/%m/%d %H:%M:%S}' -v until='{now:%Y/%m/%d %H:%M:%S}' '
        /^[0-9][0-9][0-9][0-9]\// && substr($0,1,19) < since {{exit}}
        substr($0,1,19) >= since && substr($0,1,19) <= until && /server: code4101[.]com,/ && /upstream/ {{
            if ($0 ~ /request: "[A-Z]+ \/(api\/)?lingnet/) {{
                lingnet++;
                if ($0 ~ /while (reading response header from|connecting to) upstream/) {{
                    if ($0 ~ /request: "(GET|HEAD) /) read_error++;
                    else other_method_error++;
                }}
            }}
            else other++;
        }} END {{print lingnet+0, other+0, read_error+0, other_method_error+0}}' '''
    stop_path = mount + '/api/sessions/' + stop_session + '/stop' if stop_session else ''
    command += f'''
        log=/var/log/nginx/access.log
        test -r "$log" || exit 1
        set -- "$log"
        if test -r "$log.1"; then set -- "$log" "$log.1"; fi
        tac "$@" | awk -v mount={shlex.quote(mount)} -v stop_path={shlex.quote(stop_path)} \
            -v context_path={shlex.quote(ACCESS_CONTEXT)} -v release_path={shlex.quote(HOST_RELEASE)} \
            -v since="$(date -d @{int(since.timestamp())} +%Y-%m-%dT%H:%M:%S)" \
            -v until="$(date -d @{int(now.timestamp())} +%Y-%m-%dT%H:%M:%S)" {shlex.quote(ACCESS_FAILURE_COUNTS)}
    '''
    if check_edge:
        # At the edge, skip public DNS and the external TCP path while still using Nginx and its real route.
        # Let Nginx select the same cached representation as the original HTTPX request.
        targets = {'website_html': PUBLIC + '/cluster/lingnet', 'lingnet_api': PUBLIC + mount + '/api/health',
                   'access_context': PUBLIC + ACCESS_CONTEXT}
        # Keep historical control names. The bridge checks share a URL but exercise HEAD and GET.
        seen = {(recheck_method(name), url) for name, url in targets.items()}
        for name, url in (assets or {}).items():
            request = (recheck_method(name), url)
            if request not in seen:
                targets[name] = url
                seen.add(request)
        command += '\nencoding=' + shlex.quote('Accept-Encoding: ' + accept_encoding)
        arguments = [(name, url, '--head' if recheck_method(name) == 'HEAD' else '--get')
                     for name, url in targets.items()]
        command += '\nset -- ' + shlex.join(arg for target in arguments for arg in target) + r'''
        while [ "$#" -ge 3 ]; do
            (metrics=$(curl -sS --noproxy '*' --max-time 5 --resolve code4101.com:443:127.0.0.1 -o /dev/null \
                "$3" -H "$encoding" -w '%{http_code} %{time_starttransfer} %{time_total} %{size_download}' \
                "$2" 2>/dev/null); printf '%s %s %s\n' "$1" "$?" "$metrics") &
            shift 3
        done
        wait'''
    try:
        link = XlHosts.find_link('xlpr0')
        password = XlHosts.find_passwd('xlpr0', 'ssh', 'chenkunze')
        with paramiko.SSHClient() as client:
            client.load_system_host_keys()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(link['ip'], port=XlHosts.find_locator(link, 'ssh'), username='chenkunze',
                           password=password, timeout=6, banner_timeout=6, auth_timeout=6,
                           allow_agent=False, look_for_keys=False)
            lines = remote(client, command, password, timeout=9).decode('ascii').splitlines()
            lingnet, other, reads, other_methods = map(int, lines[0].split())
            read_count, other_count, count_503, first_failure, last_failure, host_sessions, submissions = lines[1].split()
            failed_reads, failed_other, unavailable = map(int, (read_count, other_count, count_503))
            result = {'since': since.isoformat(timespec='seconds'), 'lingnet': lingnet, 'other': other,
                      'before_response_headers': {'reads': reads, 'other_methods': other_methods},
                      'http_5xx': {'reads': failed_reads, 'other_methods': failed_other, 'status_503': unavailable}}
            if first_failure != '-':
                result['http_5xx_window'] = {'first': first_failure, 'last': last_failure}
            if failed_other:
                # A failed host login and a rejected message submission need different recovery checks.
                result['http_5xx']['other_methods_by_endpoint'] = {
                    'host_session_post': int(host_sessions), 'submissions_post': int(submissions),
                    'other': failed_other - int(host_sessions) - int(submissions),
                }
            if stop_session and len(lines) > 2 and lines[2].startswith('stop '):
                result['stop_at'] = round(datetime.fromisoformat(lines.pop(2)[5:]).timestamp() * 1000)
            edge = {}
            for line in lines[2:]:
                if line.startswith('shell '):
                    _, path, count, first, last = line.split()
                    result.setdefault('host_shell_read_failures', {})[path] = {
                        'count': int(count), 'first': first, 'last': last}
                elif check_edge:
                    name, exit_code, code, first_byte, total, size = line.split()
                    status = int(code) or None
                    edge[name] = {'status': status, 'exit_code': int(exit_code), 'download_bytes': int(size),
                                  'first_byte_ms': round(float(first_byte) * 1000) if status else None,
                                  'total_ms': round(float(total) * 1000)}
            if check_edge:
                result['edge_recheck'] = edge
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, paramiko.SSHException) as error:
        return {'error': type(error).__name__}
    return result


def external_connection(url: str, accept_encoding: str = 'gzip', *, method: str = 'GET') -> dict:
    """Measure which connection phase completes on a fresh direct connection."""
    from backend.core.services.launcher import run_quiet

    command = ['curl.exe' if sys.platform == 'win32' else 'curl', '--noproxy', '*',
               '--silent', '--connect-timeout', '8', '--max-time', '8', '--output', 'NUL' if sys.platform == 'win32' else '/dev/null',
               '--header', 'Accept-Encoding: ' + accept_encoding,
               '--write-out', '%{http_code} %{size_download} %{time_namelookup} %{time_connect} %{time_appconnect} %{time_starttransfer} %{time_total}', url]
    if method == 'HEAD':
        command.insert(1, '--head')
    try:
        response = run_quiet(command, capture_output=True, text=True, timeout=10)
        status, size, *timings = response.stdout.split()
        http_status = int(status) or None
        dns, tcp, tls, first_byte, total = (round(float(item) * 1000) for item in timings)
        return {
            'status': http_status, 'exit_code': response.returncode, 'download_bytes': int(size), 'dns_end_ms': dns,
            'tcp_end_ms': tcp or None, 'tls_end_ms': tls or None,
            'first_byte_ms': first_byte if http_status and first_byte else None, 'total_ms': total,
        }
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        return {'error': type(error).__name__}


def external_recheck_targets(abnormal: list[str], checks: dict, mount: str = LINGNET_MOUNT) -> dict[str, str]:
    """Repeat the affected routes and exact versioned bundles alongside the control page."""
    routes_by_name = public_checks(mount)
    targets = {'website_html': routes_by_name['website_html'][0]}
    for name in abnormal:
        if name in routes_by_name:
            url = routes_by_name[name][0]
        elif name in ('lingnet_entry_js', 'website_entry_js'):
            url = PUBLIC + checks[name]['asset_path']
        else:
            continue
        targets[name] = url
    return targets


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-log', action='store_true', help='print a sample without adding it to history')
    parser.add_argument('--ingress-errors', action='store_true', help='count recent Nginx upstream errors on yun')
    args = parser.parse_args()
    repository = Path(__file__).resolve().parents[2]
    for source in (repository, repository.parent / 'xlproject' / 'src'):
        sys.path.insert(0, str(source))
    import xlproject.loadenv  # noqa: F401

    from backend.core.runtime.lingnet_service import MOUNT, ORIGIN
    from backend.core.settings import get_settings

    log = get_settings().data_dir / 'logs' / 'site-health.jsonl'
    with httpx.Client(trust_env=False, timeout=3) as client:
        origin, mount = live_binding(client, log, ORIGIN, MOUNT)
    report = run_probe(origin, mount)
    report['lingnet_binding'] = {'origin': origin, 'mount': mount}
    if sys.platform == 'win32':
        import psutil

        try:
            orphan = orphaned_dispatcher(origin)
        except psutil.AccessDenied:
            report['launcher_check'] = {'error': 'AccessDenied'}
        else:
            if orphan is not None:
                report['launcher_check'] = {'error': 'OrphanedDispatcher', 'pid': orphan}
                report['failed'].append('local_lingnet_launcher')
    abnormal = report['failed'] + report['slow']
    compare_edge = bool(abnormal) and all(not name.startswith('local_') for name in abnormal)
    with ThreadPoolExecutor(max_workers=4) as pool:
        from scripts.runtime.lingnet_queue_health import check_queues

        # Inspect the queue selected by the live host. During a gateway outage inspect the worker directly.
        queue_origin = HOST if report['checks']['local_lingnet_gateway']['ok'] else origin
        def read_stop(session: str, revision: int) -> int | None:
            until = datetime.fromtimestamp((revision + 5000) / 1000).astimezone()
            return recent_ingress_errors(until, mount=mount, stop_session=session).get('stop_at')

        queues = pool.submit(check_queues, queue_origin, log, mount, read_stop=read_stop if args.ingress_errors else None)
        targets = external_recheck_targets(abnormal, report['checks'], mount) if compare_edge else {}
        accept_encoding = report['accept_encoding']
        ingress = (pool.submit(recent_ingress_errors, datetime.fromisoformat(report['at']),
                               check_edge=compare_edge, mount=mount, assets=targets, accept_encoding=accept_encoding)
                   if args.ingress_errors else None)
        if compare_edge:
            checks = {name: pool.submit(external_connection, url, accept_encoding, method=recheck_method(name))
                      for name, url in targets.items()}
            report['external_recheck'] = {name: task.result() for name, task in checks.items()}
        if ingress is not None:
            report['ingress_errors'] = ingress.result()
            if report['ingress_errors'].get('error'):
                report['failed'].append('recent_ingress_observation')
            elif (any(report['ingress_errors'].get('before_response_headers', {}).values())
                    or any(report['ingress_errors'].get('http_5xx', {}).values())):
                report['failed'].append('recent_lingnet_upstream')
            if report['ingress_errors'].get('host_shell_read_failures'):
                report['failed'].append('recent_host_shell_reads')
        try:
            report['queue_health'] = queues.result()
        except (httpx.HTTPError, OSError, KeyError, ValueError, RuntimeError) as error:
            report['queue_health'] = {'error': type(error).__name__}
        if report['queue_health'].get('error') or report['queue_health'].get('findings'):
            report['failed'].append('local_lingnet_queues')
    evidence = json.dumps(report, ensure_ascii=False)
    if not args.no_log:
        log.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log, maxBytes=2_000_000, backupCount=1, encoding='utf-8')
        try:
            handler.handle(logging.LogRecord(__name__, logging.INFO, __file__, 0, evidence, (), None))
        finally:
            handler.close()
    print(evidence)


if __name__ == '__main__':
    main()
