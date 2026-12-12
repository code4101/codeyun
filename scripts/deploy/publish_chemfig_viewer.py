"""把 chemfig 在线预览页以精确公网路径发布，并以无登录请求校验。

页面内容仍由本机后端 /static 提供；这里只给远端 nginx 加两条精确 location，
使其不落入 SPA 权限路由，也不放开其他后端静态文件。
改配置前备份，nginx -t 通过才 reload，失败自动回滚。
运行：uv run python scripts/deploy/publish_chemfig_viewer.py
"""
from __future__ import annotations

import hashlib
import json
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent / 'xlproject/src'))

PAGES = [
    ('/static/chemfig.html', ROOT / 'backend/static/chemfig.html'),
    ('/static/chemfig.js', ROOT / 'backend/static/chemfig.js'),
]

LOCATIONS = '''    # Public chemfig -> SVG viewer (exact paths only).
    location = /static/chemfig.html {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        add_header Cache-Control "no-cache" always;
    }

    location = /static/chemfig.js {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        add_header Cache-Control "no-cache" always;
    }

'''


def main() -> None:
    import xlproject.loadenv  # noqa: F401
    import paramiko
    from pyxllib.prog.xlenv import XlHosts

    targets = [{'path': p, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
               for p, path in PAGES]
    parameters = json.dumps({'targets': targets, 'locations': LOCATIONS})

    remote = r'''
import datetime,hashlib,json,pathlib,subprocess,urllib.request
p=json.loads(PARAMETERS)
config=pathlib.Path('/etc/nginx/sites-available/code4101.com')
original=config.read_text()
block=p['locations']
needed=[t for t in p['targets'] if ('location = '+t['path']+' {') not in original]
changed=False
if needed:
    marker='    location ^~ /static/attachments/ {'
    assert original.count(marker)==1,'Expected attachments location not found'
    updated=original.replace(marker,block+marker,1)
    backup_dir=pathlib.Path('/etc/nginx/backups/chemfig-viewer');backup_dir.mkdir(parents=True,exist_ok=True)
    backup=backup_dir/('code4101.com-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    backup.write_text(original)
    config.write_text(updated)
    try:
        subprocess.run(['nginx','-t'],check=True,capture_output=True)
        subprocess.run(['systemctl','reload','nginx'],check=True,capture_output=True)
    except Exception:
        config.write_text(original)
        subprocess.run(['nginx','-t'],check=True,capture_output=True)
        subprocess.run(['systemctl','reload','nginx'],check=True,capture_output=True)
        raise
    changed=True
checks=[]
for t in p['targets']:
    url='https://code4101.com'+t['path']
    # 不带 cookie / authorization，等价游客访问
    with urllib.request.urlopen(url,timeout=20) as response:
        content=response.read();sha=hashlib.sha256(content).hexdigest()
        assert sha==t['sha256'],'Public URL served different content: '+url
        checks.append({'url':url,'status':response.status,
                       'content_type':response.headers.get_content_type(),
                       'bytes':len(content),'sha256':sha})
print(json.dumps({'changed':changed,'guest_checks':checks}))
'''
    remote = remote.replace('PARAMETERS', repr(parameters))
    connection = XlHosts.find_link('xlpr0')
    password = XlHosts.find_passwd('xlpr0', 'ssh', 'chenkunze')
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(connection['ip'], port=XlHosts.find_locator(connection, 'ssh'),
                       username='chenkunze', password=password, timeout=20,
                       allow_agent=False, look_for_keys=False)
        stdin, stdout, stderr = client.exec_command('sudo -S -p "" python3 -c ' + shlex.quote(remote), timeout=90)
        stdin.write(password + '\n'); stdin.flush(); stdin.channel.shutdown_write()
        result, error = stdout.read().decode(), stderr.read().decode()
        if stdout.channel.recv_exit_status() != 0:
            raise RuntimeError(error or 'Public page verification failed')
        print(result.strip())
    finally:
        client.close()


if __name__ == '__main__':
    main()
