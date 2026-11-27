"""Hold LingNet runtimes and prepare a verified CodeYun cutover candidate."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'xlproject' / 'src'))
import xlproject.loadenv  # noqa: F401

from backend.core.runtime.lingnet_cutover import (
    arm_takeover, capture_cutover, change_takeover, hold_status, prepare_cutover, prepare_cutover_accounts,
    release_hold, request_hold, serve_cutover_mirror, verify_cutover_suppliers,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('status', 'hold', 'release'):
        command = commands.add_parser(action)
        command.add_argument('target', choices=('legacy', 'native', 'candidate', 'entry') if action == 'status' else ('legacy', 'native'))
        if action == 'release':
            command.add_argument('--hold-id', required=True)
    capture = commands.add_parser('capture')
    capture.add_argument('destination', type=Path)
    capture.add_argument('--legacy-hold-id', required=True)
    capture.add_argument('--native-hold-id', required=True)
    capture.add_argument('--reuse-from', type=Path)
    commands.add_parser('accounts').add_argument('destination', type=Path)
    commands.add_parser('suppliers', help='rehearse binding the current original suppliers')
    mirror = commands.add_parser('serve-mirror')
    mirror.add_argument('capture', type=Path)
    mirror.add_argument('roster', type=Path)
    mirror.add_argument('--port', type=int, default=8796)
    prepare = commands.add_parser('prepare')
    prepare.add_argument('capture', type=Path)
    prepare.add_argument('destination', type=Path)
    prepare.add_argument('--legacy-python', required=True, type=Path)
    prepare.add_argument('--mirror', required=True)
    prepare.add_argument('--mapping', required=True, type=Path)
    prepare.add_argument('--supplier-mapping', type=Path)
    prepare.add_argument('--combinations', type=Path)
    prepare.add_argument('--native-checkpoints', type=Path)
    prepare.add_argument('--reuse-suppliers', action='store_true', help='bind the original supplier resources to the candidate')
    commands.add_parser('arm').add_argument('prepared', type=Path)
    for action in ('promote', 'open', 'abort'):
        commands.add_parser(action).add_argument('--hold-id', required=True)
    options = parser.parse_args()
    if options.action == 'capture':
        print(json.dumps(capture_cutover(options.destination, options.legacy_hold_id, options.native_hold_id, options.reuse_from)))
    elif options.action == 'accounts':
        print(json.dumps(prepare_cutover_accounts(options.destination)))
    elif options.action == 'suppliers':
        print(json.dumps(verify_cutover_suppliers()))
    elif options.action == 'serve-mirror':
        serve_cutover_mirror(options.capture, options.roster, options.port)
    elif options.action == 'prepare':
        print(json.dumps(prepare_cutover(options.capture, options.destination, options.legacy_python, options.mirror, options.mapping,
                                         supplier_mapping=options.supplier_mapping, combinations=options.combinations,
                                         checkpoints=options.native_checkpoints, reuse_suppliers=options.reuse_suppliers)))
    elif options.action == 'hold':
        print(json.dumps({'holdId': request_hold(options.target)}))
    elif options.action == 'release':
        release_hold(options.target, options.hold_id)
        print(json.dumps({'released': True}))
    elif options.action == 'arm':
        print(json.dumps(arm_takeover(options.prepared)))
    elif options.action in ('promote', 'open', 'abort'):
        print(json.dumps(change_takeover(options.action, options.hold_id)))
    else:
        print(json.dumps(hold_status(options.target)))


if __name__ == '__main__':
    main()
