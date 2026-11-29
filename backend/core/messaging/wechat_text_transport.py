"""Run native text delivery out of process so a stalled provider cannot pin a chat."""
from __future__ import annotations

import json
import subprocess
import sys

from backend.core.services.launcher import python_module_service_command, run_quiet_tree_safe
from backend.core.settings import ROOT_DIR

_RESULT = 'WECHAT_TEXT_RECEIPT:'


class TextTransportError(RuntimeError):
    def __init__(self, message: str, *, committed: bool | None = None):
        super().__init__(message)
        self.committed = committed


def send_text(recipient: str, text: str, *, sender_account_id: str) -> dict:
    """One attempt, with bounded child lifetime; a timeout cannot prove non-delivery."""
    command = python_module_service_command(__name__, preferred_root=ROOT_DIR)
    try:
        proc = run_quiet_tree_safe(command, cwd=str(ROOT_DIR), timeout=45, capture_output=True,
                                   input=json.dumps({'recipient': recipient, 'text': text,
                                                     'sender_account_id': sender_account_id}),
                                   encoding='utf-8', errors='replace')
    except subprocess.TimeoutExpired as exc:
        raise TextTransportError('微信文本发送超时，送达待核验') from exc
    except OSError as exc:
        raise TextTransportError('无法启动微信文本发送子进程', committed=False) from exc
    for line in reversed(proc.stdout.splitlines()):
        if not line.startswith(_RESULT):
            continue
        try:
            receipt = json.loads(line[len(_RESULT):])
        except ValueError:
            break
        if not isinstance(receipt, dict):
            break
        if proc.returncode == 0 and isinstance(receipt.get('result'), dict):
            return receipt['result']
        if 'error' in receipt:
            raise TextTransportError(receipt['error'], committed=receipt.get('committed'))
    raise TextTransportError('微信文本发送子进程无有效回执，送达待核验')


def main():
    try:
        from backend.core.attendance.independent_engine_adapter import ensure_attendance_engine_importable

        ensure_attendance_engine_importable()
        import xlproject.loadenv  # noqa: F401
        from pyxllib.autogui.weixin4_instrumentation import send_text as native_send

        payload = json.load(sys.stdin)
    except Exception as exc:
        receipt = {'error': f'{type(exc).__name__}: {exc}'[:500], 'committed': False}
    else:
        try:
            receipt = {'result': native_send(**payload)}
        except Exception as exc:
            receipt = {'error': f'{type(exc).__name__}: {exc}'[:500],
                       'committed': getattr(exc, 'committed', None)}
    print(_RESULT + json.dumps(receipt), flush=True)


if __name__ == '__main__':
    main()
