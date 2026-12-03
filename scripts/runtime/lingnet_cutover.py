"""Hold LingNet runtimes and prepare a verified CodeYun cutover candidate."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from secrets import token_hex
import sys
from time import sleep

repository = Path(__file__).resolve().parents[2]
for source in (repository, repository.parent / 'xlproject' / 'src'):
    sys.path.insert(0, str(source))
import xlproject.loadenv  # noqa: F401

from backend.core.runtime.lingnet_cutover import (
    arm_takeover, audit_candidate_folder_defaults, candidate_workspace, capture_cutover, change_takeover, estimate_cutover, hold_status, open_live_node_transport, prepare_cutover, prepare_cutover_accounts,
    read_takeover_selection,
    release_hold, request_hold, request_live_node_launcher_reload, require_cutover_gateway, serve_cutover_mirror,
    stage_live_node_transport, stage_live_web, verify_cutover_suppliers,
)
from backend.core.runtime.lingnet_cutover_job import run_cutover_job, start_cutover_job, verify_published_entry


def bind_node_threads(*, apply: bool) -> dict:
    """Check the sealed original's Claude profile against the selected production receiver."""
    import httpx
    from lingnet.migration_copy import read_migration_copy
    from backend.core.access.auth import create_local_owner_session
    from backend.core.runtime.lingnet2_service import CANDIDATE_ORIGIN, MOUNT
    from backend.core.settings import get_settings

    data = get_settings().data_dir
    selection = read_takeover_selection(data)
    if not selection or selection['state'] != 'live':
        raise RuntimeError('节点线程绑定要求已启用的接管工作区')
    workspace = candidate_workspace(data)
    seal = (workspace.parent / 'prepared.json').read_bytes()
    if sha256(seal).hexdigest() != selection['preparedSha256']:
        raise RuntimeError('工作区验封已变更')
    prepared = json.loads(seal)
    source = workspace.parents[1] / 'capture' / 'legacy'
    captured = read_migration_copy(source)
    before = hold_status('legacy')
    if (captured.get('mode') != 'stopped-copy' or captured.get('copy_id') != prepared['legacyCopyId'] or
            captured.get('sourceRuntimeInstance') != prepared['instances']['legacy'] or before['state'] != 'held' or
            before.get('instance') != prepared['instances']['legacy'] or before.get('holdId') != prepared['holds']['legacy']):
        raise RuntimeError('旧节点停写副本和原工作区不符')
    profile = source / 'runner-home' / '.claude'
    if profile.resolve(strict=True) != profile or not profile.is_dir():
        raise RuntimeError('原 Claude Code 配置目录无效')
    capability = token_hex(32)
    control = workspace / '.peer-thread-binding-token'
    bearer = create_local_owner_session(username='code4101', expires_minutes=5)['access_token']
    with os.fdopen(os.open(control, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w', encoding='ascii') as file:
        file.write(capability)
    try:
        with httpx.Client(base_url=CANDIDATE_ORIGIN + MOUNT, trust_env=False, timeout=100,
                          headers={'Authorization': 'Bearer ' + bearer, 'X-LingNet-Launcher-Control': capability}) as client:
            response = client.post('api/runtime/legacy-peer-task-threads', json={'source': str(profile), 'apply': apply})
            response.raise_for_status()
        after = hold_status('legacy')
        if read_takeover_selection(data) != selection or any(after.get(key) != before.get(key) for key in ('state', 'instance', 'holdId')):
            raise RuntimeError('节点线程核对期间接管入口或停写状态变更')
        return response.json()
    finally:
        control.unlink(missing_ok=True)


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
    commands.add_parser('stage-node-transport', help='seal original node credentials and task history for the selected workspace')
    commands.add_parser('stage-web', help='publish the LingNet2 browser bundle without restarting its backend')
    commands.add_parser('open-node-transport', help='admit verified native node receivers on the original protocol URLs')
    commands.add_parser('reload-node-launcher', help='drain the selected node and release its host launcher')
    bind_threads = commands.add_parser('bind-node-threads', help='verify native thread ownership for migrated node tasks')
    bind_threads.add_argument('--apply', action='store_true', help='record verified bindings in the existing workspace')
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
    elif options.action == 'stage-node-transport':
        print(json.dumps(stage_live_node_transport()))
    elif options.action == 'stage-web':
        while True:
            result = stage_live_web()
            if 'retryAfterSeconds' not in result:
                print(json.dumps(result))
                break
            # Release the publisher locks while waiting, then read the latest build.
            sleep(result['retryAfterSeconds'])
    elif options.action == 'open-node-transport':
        print(json.dumps(open_live_node_transport()))
    elif options.action == 'reload-node-launcher':
        print(json.dumps(request_live_node_launcher_reload()))
    elif options.action == 'bind-node-threads':
        print(json.dumps(bind_node_threads(apply=options.apply)))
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
