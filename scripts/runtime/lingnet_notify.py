"""Deliver a best-effort local desktop notification on macOS."""
import json
import subprocess
import sys


def _applescript_string(text: str) -> str:
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


def notify(title: str, body: str) -> None:
    script = f'display notification {_applescript_string(body[:200])} with title {_applescript_string(title[:80])}'
    try:
        subprocess.run(['osascript', '-e', script], capture_output=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass


def main() -> int:
    if sys.platform != 'darwin':
        return 3
    data = sys.stdin.buffer.read(8193)
    if len(data) > 8192:
        return 4
    try:
        message = json.loads(data)
    except (ValueError, UnicodeError):
        return 4
    if (not isinstance(message, dict) or set(message) != {'title', 'body'}
            or not isinstance(message['title'], str) or len(message['title']) > 80
            or not isinstance(message['body'], str) or len(message['body']) > 200):
        return 4
    notify(message['title'], message['body'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
