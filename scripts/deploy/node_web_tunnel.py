"""Manage the dedicated MF → yun STCP tunnel for the Node web candidates or the Python origin.

Use --origin python to restore Nginx attachment and fallback routes to MF:8000.

`start` installs or resumes the managed tunnel, `status` checks both ends, and
`stop` disables both ends. Switch the Nginx route back to Python before `stop`.
The MF task starts at user logon, like the existing CodeHub public tunnel.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import json
import os
from pathlib import Path
import secrets
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib


ROOT = Path(__file__).resolve().parents[2]
PORTS = (18081, 18082)


@dataclass(frozen=True)
class Tunnel:
    ports: tuple[int, ...]
    task: str
    directory: str

    @property
    def unit(self) -> str:
        return f'codeyun-{self.directory}.service'


NODE = Tunnel(PORTS, 'CodeYun-NodeWeb-Tunnel', 'node-web-tunnel')
PYTHON = Tunnel((8000,), 'CodeYun-Python-Origin-Tunnel', 'python-origin-tunnel')

MARKER = 'Managed by CodeYun node_web_tunnel.py'

REMOTE = r'''
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

action, unit, marker, encoded_ports, *arguments = sys.argv[1:]
ports = tuple(map(int, encoded_ports.split(',')))
config = Path('/etc/frp') / unit.removesuffix('.service') / 'frpc.toml'
service = Path('/etc/systemd/system') / unit
unit_text = f"""# {marker}
[Unit]
Description=CodeYun Node web candidate tunnel visitor
Wants=network-online.target
After=network-online.target frps.service

[Service]
DynamicUser=yes
LoadCredential=frpc.toml:{config}
ExecStart=/usr/local/bin/frpc -c %d/frpc.toml
NoNewPrivileges=yes
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
"""

def run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=15)

def checked(*args):
    if run(*args).returncode:
        raise RuntimeError('Yun command failed: ' + ' '.join(args[:2]))

def state():
    properties = run('systemctl', 'show', unit, '-p', 'ActiveState', '-p', 'MainPID').stdout
    values = dict(line.split('=', 1) for line in properties.splitlines() if '=' in line)
    return values.get('ActiveState', 'unknown'), values.get('MainPID', '0')

def listeners(pid):
    output = run('ss', '-H', '-ltnp').stdout.splitlines()
    sockets = {}
    for line in output:
        address = line.split()[3]
        _, _, port = address.rpartition(':')
        if port.isdigit() and int(port) in ports:
            sockets.setdefault(port, []).append((address, f'pid={pid},' in line))
    return sockets

def atomic_write(path, content, mode, verify=False):
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=path.suffix, delete=False) as target:
        staged = Path(target.name)
        try:
            target.write(content)
            target.close()
            staged.chmod(mode)
            if verify and run('/usr/local/bin/frpc', 'verify', '-c', str(staged)).returncode:
                raise RuntimeError('Yun visitor configuration failed FRP verification')
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)

def main():
    installed = service.is_file()
    if installed and not service.read_text().startswith(f'# {marker}\n'):
        raise RuntimeError('Yun systemd unit belongs to another installation')
    if action == 'start':
        staged_config = Path(arguments[0]).read_bytes()
        encoded_unit = unit_text.encode()
        existing_config = config.read_bytes() if config.is_file() else b''
        existing_unit = service.read_bytes() if installed else b''
        active, pid = state()
        was_active = active == 'active'
        if was_active and (existing_config != staged_config or existing_unit != encoded_unit):
            raise RuntimeError('Roll back the Nginx route and stop the tunnel before changing the visitor configuration')
        for entries in listeners(pid).values():
            if not all(owned for _, owned in entries):
                raise RuntimeError('A yun candidate port is already in use')
        if existing_config != staged_config:
            config.parent.mkdir(mode=0o700, exist_ok=True)
            if config.parent.is_symlink() or config.parent.stat().st_mode & 0o077:
                raise RuntimeError('Yun tunnel configuration directory must be private')
            atomic_write(config, staged_config, 0o600, verify=True)
        if existing_unit != encoded_unit:
            atomic_write(service, encoded_unit, 0o644)
            checked('systemctl', 'daemon-reload')
        checked('systemctl', 'enable', '--now', unit)
    elif action == 'stop' and installed:
        checked('systemctl', 'disable', '--now', unit)

    for attempt in range(40 if action == 'start' else 1):
        active, pid = state()
        sockets = listeners(pid)
        loopback = all(sockets.get(str(port)) == [(f'127.0.0.1:{port}', True)] for port in ports)
        if loopback or action != 'start':
            break
        time.sleep(.25)
    if action == 'start' and not loopback:
        if not was_active:
            checked('systemctl', 'disable', '--now', unit)
        raise RuntimeError('Yun visitor did not bind all requested ports exclusively on loopback')

    health = {}
    if loopback:
        opener = build_opener(ProxyHandler({}))
        for port in ports:
            try:
                path = '/api/health' if port == 8000 else '/health'
                with opener.open(f'http://127.0.0.1:{port}{path}', timeout=4) as response:
                    health[port] = response.status == 200 if port == 8000 else json.load(response).get('service') == 'codeyun-web'
            except (OSError, ValueError):
                health[port] = False
    print(json.dumps({'state': active, 'listeners': sockets, 'owned_loopback': loopback, ('origin_health' if ports == (8000,) else 'node_health'): health}))

try:
    main()
except RuntimeError as error:
    print(json.dumps({'error': str(error)}))
except Exception as error:
    print(json.dumps({'error': 'Yun tunnel operation failed (' + type(error).__name__ + ')'}))
'''


def tunnel_configs(server: str, server_port: int, token: str, keys: tuple[str, ...], tunnel: Tunnel = NODE) -> tuple[str, str]:
    """Render matched endpoint configs without a public FRP proxy port."""
    def common(address: str) -> str:
        return (
            f'serverAddr = {json.dumps(address)}\nserverPort = {server_port}\n'
            f'loginFailExit = false\nauth.method = "token"\nauth.token = {json.dumps(token)}\n'
        )

    mf = common(server)
    yun = common('127.0.0.1')
    for port, key in zip(tunnel.ports, keys, strict=True):
        name = f'codeyun-node-web-{port}'
        key_value = json.dumps(key)
        mf += (
            f'\n[[proxies]]\nname = "{name}"\ntype = "stcp"\nsecretKey = {key_value}\n'
            f'localIP = "127.0.0.1"\nlocalPort = {port}\n'
        )
        yun += (
            f'\n[[visitors]]\nname = "{name}-visitor"\ntype = "stcp"\n'
            f'serverName = "{name}"\nsecretKey = {key_value}\n'
            f'bindAddr = "127.0.0.1"\nbindPort = {port}\n'
        )
    return mf, yun


def ps_quote(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def powershell(script: str) -> str:
    command = "$ErrorActionPreference = 'Stop'\n[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n" + script
    encoded = base64.b64encode(command.encode('utf-16-le')).decode('ascii')
    from backend.core.services.launcher import run_quiet

    result = run_quiet(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded],
                       capture_output=True, encoding='utf-8', errors='replace', timeout=25)
    if result.returncode:
        raise RuntimeError('MF tunnel task operation failed: ' + result.stderr.strip())
    return result.stdout.strip()


def ensure_private(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink() or directory.is_junction():
        raise RuntimeError('MF tunnel configuration directory must not be a link')
    powershell(f'''
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls.exe {ps_quote(directory)} /inheritance:r /grant:r "*$($sid):(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) {{ throw 'Could not protect the MF tunnel directory' }}
''')


def mf_task(action: str, executable: Path, config: Path, tunnel: Tunnel) -> str:
    arguments = subprocess.list2cmdline(['-c', str(config)])
    launch = (
        f"$ErrorActionPreference = 'Stop'; "
        f'$process = Start-Process -FilePath {ps_quote(executable)} -ArgumentList {ps_quote(arguments)} '
        f'-WorkingDirectory {ps_quote(config.parent)} -WindowStyle Hidden -PassThru -Wait; '
        'exit $process.ExitCode'
    )
    encoded = base64.b64encode(launch.encode('utf-16-le')).decode('ascii')
    return powershell(f'''
$name = {ps_quote(tunnel.task)}
$marker = {ps_quote(MARKER)}
$task = Get-ScheduledTask -TaskPath '\\' -TaskName $name -ErrorAction SilentlyContinue
if ($task -and $task.Description -ne $marker) {{ throw 'MF task belongs to another installation' }}
if ({ps_quote(action)} -eq 'start') {{
    if (-not $task) {{
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" `
            -Argument '-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand {encoded}'
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        $task = Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal `
            -Settings $settings -Description $marker
    }}
    if ($task.State -eq 'Disabled') {{ Enable-ScheduledTask -InputObject $task | Out-Null }}
    if ($task.State -ne 'Running') {{ Start-ScheduledTask -TaskName $name }}
}} elseif ({ps_quote(action)} -eq 'stop' -and $task) {{
    Disable-ScheduledTask -InputObject $task | Out-Null
    if ($task.State -eq 'Running') {{ Stop-ScheduledTask -TaskName $name }}
}}
$task = Get-ScheduledTask -TaskPath '\\' -TaskName $name -ErrorAction SilentlyContinue
if ($task) {{ $task.State.ToString() }} else {{ 'Missing' }}
''')


def mf_processes(executable: Path, config: Path):
    """Identify only the dedicated frpc, since the live tunnel uses the same binary."""
    import psutil

    expected = (os.path.normcase(str(executable)), '-c', os.path.normcase(str(config)))
    for process in psutil.process_iter(['name', 'exe', 'cmdline']):
        info = process.info
        if info['name'] and info['name'].casefold() == 'frpc.exe' and info['exe'] and info['cmdline']:
            argv = (info['exe'], *info['cmdline'][1:])
            if tuple(map(os.path.normcase, argv)) == expected:
                yield process


def mf_endpoint(action: str, executable: Path, config: Path, tunnel: Tunnel) -> dict:
    import psutil

    state = mf_task(action, executable, config, tunnel)
    processes = list(mf_processes(executable, config))
    if action == 'start':
        for _ in range(20):
            if processes:
                break
            time.sleep(.25)
            processes = list(mf_processes(executable, config))
        if len(processes) != 1:
            raise RuntimeError('MF task failed to start a single dedicated frpc process')
        state = mf_task('status', executable, config, tunnel)
    elif action == 'stop':
        for process in processes:
            try:
                process.terminate()
                process.wait(timeout=5)
            except psutil.NoSuchProcess:
                continue
            except (psutil.AccessDenied, psutil.TimeoutExpired) as error:
                raise RuntimeError('MF task stopped but its dedicated frpc process could not be confirmed stopped') from error
        processes = list(mf_processes(executable, config))
        if processes:
            raise RuntimeError('A dedicated MF frpc process is still running')
    return {'task': state, 'pids': [process.pid for process in processes]}


def prepare_mf(executable: Path, source: Path, config: Path, tunnel: Tunnel) -> str:
    from backend.core.services.launcher import run_quiet

    with source.open('rb') as file:
        current = tomllib.load(file)
    if current['auth']['method'] != 'token' or not current['auth']['token']:
        raise RuntimeError('Expected the current MF tunnel to use FRP token authentication')
    if config.is_symlink():
        raise RuntimeError('MF tunnel configuration must not be a link')
    if config.exists():
        with config.open('rb') as file:
            installed = tomllib.load(file)
        keys = tuple(proxy['secretKey'] for proxy in installed['proxies'])
    else:
        keys = tuple(secrets.token_urlsafe(32) for _ in tunnel.ports)
    mf, yun = tunnel_configs(current['serverAddr'], current['serverPort'], current['auth']['token'], keys, tunnel)
    if config.is_file() and config.read_bytes() == mf.encode():
        return yun
    if mf_task('status', executable, config, tunnel) == 'Running' or any(mf_processes(executable, config)):
        raise RuntimeError('Roll back the Nginx route and stop the tunnel before changing the MF configuration')
    with tempfile.NamedTemporaryFile(dir=config.parent, suffix='.toml', delete=False) as file:
        stage = Path(file.name)
        try:
            file.write(mf.encode())
            file.close()
            result = run_quiet([str(executable), 'verify', '-c', str(stage)], capture_output=True, timeout=15)
            if result.returncode:
                raise RuntimeError('MF proxy configuration failed FRP verification')
            stage.replace(config)
        finally:
            stage.unlink(missing_ok=True)
    return yun


@contextmanager
def upload_visitor(client, config: str | None):
    if config is None:
        yield ()
        return
    with client.open_sftp() as sftp:
        path = f'/tmp/codeyun-node-web-{secrets.token_hex(16)}.toml'
        with sftp.open(path, 'wx') as file:
            try:
                sftp.chmod(path, 0o600)
                file.write(config)
                file.flush()
                yield (path,)
            finally:
                sftp.remove(path)


def yun_task(action: str, tunnel: Tunnel, config: str | None = None) -> dict:
    import paramiko
    from pyxllib.prog.xlenv import XlHosts

    link = XlHosts.find_link('xlpr0')
    password = XlHosts.find_passwd('xlpr0', 'ssh', 'chenkunze')
    try:
        with paramiko.SSHClient() as client:
            client.load_system_host_keys()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            client.connect(link['ip'], port=XlHosts.find_locator(link, 'ssh'), username='chenkunze', password=password,
                           timeout=15, allow_agent=False, look_for_keys=False)
            with upload_visitor(client, config) as files:
                args = ['python3', '-c', REMOTE, action, tunnel.unit, MARKER, ','.join(map(str, tunnel.ports)), *files]
                stdin, stdout, _ = client.exec_command("sudo -S -p '' " + shlex.join(args), timeout=30)
                stdin.write(password + '\n')
                stdin.flush()
                stdin.channel.shutdown_write()
                output = stdout.read()
                if stdout.channel.recv_exit_status() or not output:
                    raise RuntimeError('Yun tunnel command failed over SSH')
                result = json.loads(output)
    except (paramiko.SSHException, OSError, ValueError) as error:
        raise RuntimeError('Yun tunnel SSH operation failed (' + type(error).__name__ + ')') from error
    if 'error' in result:
        raise RuntimeError(result['error'])
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'status', 'stop'])
    parser.add_argument('--origin', choices=['node', 'python'], default='node')
    args = parser.parse_args()
    action = args.action
    tunnel = PYTHON if args.origin == 'python' else NODE
    if os.name != 'nt':
        parser.error('Run this command on the MF Windows host')
    sys.path[:0] = [str(ROOT), str(ROOT.parent / 'xlproject' / 'src')]
    import xlproject.loadenv  # noqa: F401
    from filelock import FileLock

    network = Path(os.environ['HOST_NETWORK_DIR'])
    executable = network.parent / 'frp_0.67.0_windows_amd64' / 'frpc.exe'
    directory = Path(os.environ['LOCALAPPDATA']) / 'CodeYun' / 'deploy' / tunnel.directory
    config = directory / 'frpc.toml'
    states = {}
    if action == 'start':
        ensure_private(directory)
    lock = FileLock(str(directory / '.lock'), timeout=5) if action != 'status' and directory.is_dir() else nullcontext()
    with lock:
        if action == 'start':
            payload = prepare_mf(executable, network / 'frpc.toml', config, tunnel)
            previous = mf_endpoint('status', executable, config, tunnel)
            try:
                states['mf'] = mf_endpoint('start', executable, config, tunnel)
                states['yun'] = yun_task('start', tunnel, payload)
            except RuntimeError as error:
                if previous['task'] in {'Missing', 'Disabled'}:
                    try:
                        mf_endpoint('stop', executable, config, tunnel)
                    except RuntimeError as rollback_error:
                        raise RuntimeError(f'{error}. MF rollback failed: {rollback_error}') from None
                raise
        else:
            for endpoint, apply in [('yun', lambda: yun_task(action, tunnel)), ('mf', lambda: mf_endpoint(action, executable, config, tunnel))]:
                try:
                    states[endpoint] = apply()
                except RuntimeError as error:
                    states[endpoint] = {'error': str(error)}
    print(json.dumps(states, ensure_ascii=False))
    if any(isinstance(state, dict) and 'error' in state for state in states.values()):
        raise SystemExit(1)


if __name__ == '__main__':
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
