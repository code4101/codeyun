"""Deliver a best-effort local notification through the original LingNet platform adapter."""
import json
import sys

from lingnet.platform import current_platform


def main() -> int:
    # The original host adapter exposes visible notifications on macOS.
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
    current_platform().notify(message['title'], message['body'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
