"""Hourly pull into the authoritative CodeYun archive and Freebill."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

from filelock import FileLock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.attendance.sync_wechat_freebill_peer import encode, read, write


def save_chat(path, account, items, cursor):
    """Commit event versions and their transport cursor in one transaction."""
    from contextlib import closing

    with closing(sqlite3.connect(path, timeout=30)) as conn, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS source_state(account TEXT PRIMARY KEY, cursor TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS messages(
                account TEXT NOT NULL, id TEXT NOT NULL, chat TEXT NOT NULL, sent_at INTEGER NOT NULL,
                version TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(account,id,version));
            CREATE INDEX IF NOT EXISTS messages_chat ON messages(account,chat,sent_at);
        """)
        inserted = 0
        for event in items:
            body = json.dumps(event, ensure_ascii=False, sort_keys=True)
            version = hashlib.sha256(body.encode()).hexdigest()
            inserted += conn.execute("INSERT OR IGNORE INTO messages VALUES(?,?,?,?,?,?)",
                (account, event['message_id'], event['chat_id'], event['timestamp'], version, body)).rowcount
        conn.execute("INSERT OR REPLACE INTO source_state VALUES(?,?)", (account, json.dumps(cursor)))
        return inserted


def chat_cursor(path, account):
    from contextlib import closing

    if not path.is_file():
        return None
    with closing(sqlite3.connect(path)) as conn:
        row = conn.execute('SELECT cursor FROM source_state WHERE account=?', (account,)).fetchone()
    return json.loads(row[0]) if row else None


def save_pay(config, stream, items, cursor):
    from backend.core.freebill.core import archive_freebill_raw_bytes, get_freebill_work_dir, import_bill_records
    from backend.core.freebill.wechat_local_db import WECHAT_LOCAL_SNAPSHOT_FORMAT

    if get_freebill_work_dir().resolve() != Path(config['freebill']).resolve():
        raise ValueError('Incorrect Freebill destination')
    if any(r.get('source') != '微信' or not str(r.get('raw_sequence', '')).startswith('wechat-biz:')
           or not r.get('trade_no') for r in items):
        raise ValueError('Invalid WeChat Pay data')
    if not items:
        return 0
    payload = encode({'format': WECHAT_LOCAL_SNAPSHOT_FORMAT, 'records': items, 'stream': stream})
    name = 'RMI 微信支付通知增量.json'
    result = import_bill_records(items, filename=name)
    archive_freebill_raw_bytes(name, payload, source='微信', note=WECHAT_LOCAL_SNAPSHOT_FORMAT,
                              import_status='imported')
    return result['inserted']


def run(config, folder):
    from lingnet.config import ConfigStore
    from lingnet.errors import PeerError
    from lingnet.peers import PeerClient

    peer = ConfigStore(Path(config['lingnet_config'])).peer(config['peer'])
    base = peer['url'].rstrip('/')
    if base != config['peer_url'].rstrip('/') or not base.startswith('https://') or not base.endswith('/api/lingnet'):
        raise ValueError('Incorrect peer destination')
    client = PeerClient(base.removesuffix('/api/lingnet'), peer['token'], timeout=65, retry_seconds=0)
    path = folder / 'chat-archive.sqlite'
    state_path = folder / 'pull-pay.json'
    account = config['account']
    results = {}
    for stream in ('pay', 'chat'):
        cursor = read(state_path, None) if stream == 'pay' else chat_cursor(path, account)
        result = results[stream] = {'processed': 0, 'inserted': 0}
        for _ in range(24):
            try:
                page = client.request('POST', '/api/wechat-replication/' + stream, {'cursor': cursor})
            except PeerError as exc:
                if exc.status is None or exc.status in (502, 503, 504):
                    result['status'] = 'offline_or_unavailable'
                    break
                result.update(status='http_error', http_status=exc.status)
                break
            if page['account'] != account:
                raise ValueError('Wrong source account')
            items, following = page['items'], page['cursor']
            if page['has_more'] and cursor == following:
                raise ValueError('Source cursor did not advance')
            if stream == 'pay':
                added = save_pay(config, config['stream'], items, following)
                write(state_path, encode(following))
            else:
                added = save_chat(path, account, items, following)
            cursor = following
            result['processed'] += len(items)
            result['inserted'] += added
            if not page['has_more']:
                result['status'] = 'ok'
                break
        else:
            result['status'] = 'backlog'
    return results


if __name__ == '__main__':
    config_path = Path(sys.argv[1]).resolve()
    folder = config_path.parent
    with FileLock(str(folder / 'hourly.lock'), timeout=0):
        config = read(config_path, None)
        os.environ['CODEYUN_DATA_DIR'] = config['codeyun_data_dir']
        status = {'at': datetime.now(timezone(timedelta(hours=8))).isoformat()}
        try:
            status['streams'] = run(config, folder)
        except Exception as exc:
            status['error_type'] = type(exc).__name__
            raise
        finally:
            write(folder / 'hourly-status.json', encode(status))
            print(json.dumps(status))
