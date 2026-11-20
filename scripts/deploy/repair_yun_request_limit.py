"""Apply CodeYun's 50 MiB request limit to every route, including note saves.

The former project-graph/files-only limit left note-docs at Nginx's 1 MiB
default. Keep one site-wide directive so new API routes inherit the same limit.
Back up, validate and reload atomically; restore on validation/reload failure.
"""
from __future__ import annotations

import hashlib
import re
import shlex
import socket
import sys
import time
from pathlib import Path


def request_limit_config(config: str) -> str:
    anchor = '    server_name code4101.com;'
    if config.count(anchor) != 1:
        raise ValueError('Expected one CodeYun HTTPS server')
    # Only this site's configuration is passed here; leave other domains alone.
    config = re.sub(r'^\s*client_max_body_size\s+50m;[^\S\n]*\n', '', config, flags=re.M)
    return config.replace(anchor, anchor + '\n    client_max_body_size 50m;')


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'xlproject' / 'src'))
    import xlproject.loadenv  # noqa: F401
    import paramiko
    from pyxllib.prog.xlenv import XlHosts

    link = XlHosts.find_link('xlpr0')
    password = XlHosts.find_passwd('xlpr0', 'ssh', 'chenkunze')
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(socket.gethostbyname(link['ip']), port=XlHosts.find_locator(link, 'ssh'),
                   username='chenkunze', password=password, timeout=15,
                   allow_agent=False, look_for_keys=False)
    site = '/etc/nginx/sites-available/code4101.com'
    try:
        with client.open_sftp() as sftp:
            with sftp.open(site, 'rb') as f:
                original = f.read()
            updated = request_limit_config(original.decode()).encode()
            if updated == original:
                print('Site-wide 50 MiB limit already configured')
                return
            stamp = time.strftime('%Y%m%d%H%M%S')
            staged = f'/tmp/codeyun-request-limit-{stamp}.conf'
            backup = site + '.backup-request-limit-' + stamp
            with sftp.open(staged, 'wb') as f:
                f.write(updated)
        expected = hashlib.sha256(original).hexdigest()
        command = f'''set -eu
test "$(sha256sum {shlex.quote(site)} | cut -d ' ' -f 1)" = {shlex.quote(expected)}
cp {shlex.quote(site)} {shlex.quote(backup)}
cp {shlex.quote(staged)} {shlex.quote(site)}
if nginx -t && systemctl reload nginx; then
    echo {shlex.quote('Configured site-wide 50 MiB; backup: ' + backup)}
else
    cp {shlex.quote(backup)} {shlex.quote(site)}
    nginx -t && systemctl reload nginx
    exit 1
fi
'''
        stdin, stdout, stderr = client.exec_command("sudo -S -p '' sh -c " + shlex.quote(command), timeout=30)
        stdin.write(password + '\n')
        stdin.flush()
        stdin.channel.shutdown_write()
        output, error = stdout.read().decode(), stderr.read().decode()
        if stdout.channel.recv_exit_status():
            raise RuntimeError(error)
        print(output.strip())
        print(error.strip())
    finally:
        client.close()


if __name__ == '__main__':
    main()
