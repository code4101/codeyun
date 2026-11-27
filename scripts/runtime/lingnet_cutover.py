"""Inspect, request or release local LingNet cutover holds."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'xlproject' / 'src'))
import xlproject.loadenv  # noqa: F401

from backend.core.runtime.lingnet_cutover import capture_cutover, hold_status, release_hold, request_hold


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('status', 'hold', 'release'):
        command = commands.add_parser(action)
        command.add_argument('target', choices=('legacy', 'native'))
        if action == 'release':
            command.add_argument('--hold-id', required=True)
    capture = commands.add_parser('capture')
    capture.add_argument('destination', type=Path)
    capture.add_argument('--legacy-hold-id', required=True)
    capture.add_argument('--native-hold-id', required=True)
    capture.add_argument('--reuse-from', type=Path)
    options = parser.parse_args()
    if options.action == 'capture':
        print(json.dumps(capture_cutover(options.destination, options.legacy_hold_id, options.native_hold_id, options.reuse_from)))
    elif options.action == 'hold':
        print(json.dumps({'holdId': request_hold(options.target)}))
    elif options.action == 'release':
        release_hold(options.target, options.hold_id)
        print(json.dumps({'released': True}))
    else:
        print(json.dumps(hold_status(options.target)))


if __name__ == '__main__':
    main()
