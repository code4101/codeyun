"""Hold LingNet runtimes and prepare a verified CodeYun cutover candidate."""
import argparse
import json
from pathlib import Path
import sys

repository = Path(__file__).resolve().parents[2]
for source in (repository, repository.parent / 'xlproject' / 'src'):
    sys.path.insert(0, str(source))
import xlproject.loadenv  # noqa: F401

from backend.core.runtime.lingnet_cutover import (
    arm_takeover, audit_candidate_folder_defaults, capture_cutover, change_takeover, estimate_cutover, hold_status, prepare_cutover, prepare_cutover_accounts,
    release_hold, request_hold, require_cutover_gateway, serve_cutover_mirror, verify_cutover_suppliers,
)
from backend.core.runtime.lingnet_cutover_job import run_cutover_job, start_cutover_job, verify_published_entry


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
    estimate = commands.add_parser('estimate', help='check capture capacity and validate the optional precopy without holding either runtime')
    estimate.add_argument('destination', type=Path)
    estimate.add_argument('--reuse-from', type=Path)
    commands.add_parser('accounts').add_argument('destination', type=Path)
    commands.add_parser('suppliers', help='rehearse binding the current original suppliers')
    folders = commands.add_parser('audit-folder-defaults', help='verify defaults from the original held source')
    folder_output = folders.add_mutually_exclusive_group()
    folder_output.add_argument('--proof', type=Path)
    folder_output.add_argument('--stage', action='store_true', help='stage verified defaults for the next candidate start')
    commands.add_parser('verify-gateway', help='verify the running CodeYun host can route to a takeover candidate')
    verify = commands.add_parser('verify-entry', help='verify the released candidate and original session links on the public entry')
    verify.add_argument('sessions', metavar='harness/session', nargs='+')
    retire = commands.add_parser('retire-settled', help='verify or retire a stranded, already-settled Codex worker')
    retire.add_argument('run_id')
    retire.add_argument('--apply', action='store_true')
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
    prepare.add_argument('--include-node', action='store_true', help='seal the identity, peers and task history for a held rehearsal')
    commands.add_parser('arm').add_argument('prepared', type=Path)
    for action in ('promote', 'open', 'abort'):
        commands.add_parser(action).add_argument('--hold-id', required=True)
    for action in ('start-job', 'run-job'):
        job = commands.add_parser(action, help='rehearse in an independent process, or publish after verification')
        job.add_argument('directory', type=Path)
        job.add_argument('--publish', action='store_true')
        job.add_argument('--reuse-from', type=Path)
        job.add_argument('--idle-timeout', type=float, default=3600,
                         help='seconds to wait for both runtimes to become idle with writes open')
        job.add_argument('--drain-timeout', type=float, default=900)
        job.add_argument('--work-timeout', type=float, default=1800)
        job.add_argument('--mirror-port', type=int, default=8796)
    options = parser.parse_args()
    if options.action in ('start-job', 'run-job'):
        run = start_cutover_job if options.action == 'start-job' else run_cutover_job
        print(json.dumps(run(options.directory, publish=options.publish, reuse_from=options.reuse_from,
                             idle_timeout=options.idle_timeout, drain_timeout=options.drain_timeout, work_timeout=options.work_timeout,
                             mirror_port=options.mirror_port)))
    elif options.action == 'retire-settled':
        from backend.core.runtime.lingnet_cutover_workers import retire_settled_codex_worker

        print(json.dumps(retire_settled_codex_worker(options.run_id, apply=options.apply)))
    elif options.action == 'capture':
        print(json.dumps(capture_cutover(options.destination, options.legacy_hold_id, options.native_hold_id, options.reuse_from)))
    elif options.action == 'estimate':
        print(json.dumps(estimate_cutover(options.destination, options.reuse_from)))
    elif options.action == 'accounts':
        print(json.dumps(prepare_cutover_accounts(options.destination)))
    elif options.action == 'suppliers':
        print(json.dumps(verify_cutover_suppliers()))
    elif options.action == 'audit-folder-defaults':
        print(json.dumps(audit_candidate_folder_defaults(options.proof, stage=options.stage)))
    elif options.action == 'verify-gateway':
        print(json.dumps({'verified': require_cutover_gateway()}))
    elif options.action == 'verify-entry':
        print(json.dumps(verify_published_entry(options.sessions)))
    elif options.action == 'serve-mirror':
        serve_cutover_mirror(options.capture, options.roster, options.port)
    elif options.action == 'prepare':
        print(json.dumps(prepare_cutover(options.capture, options.destination, options.legacy_python, options.mirror, options.mapping,
                                         supplier_mapping=options.supplier_mapping, combinations=options.combinations,
                                         checkpoints=options.native_checkpoints, reuse_suppliers=options.reuse_suppliers,
                                         include_node=options.include_node)))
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
