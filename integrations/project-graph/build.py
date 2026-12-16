"""Build the pinned GPL editor separately from CodeYun's Vue application.

uv run python integrations/project-graph/build.py --checkout <upstream checkout>

Setup: clone upstream.json's repository into a dedicated checkout, checkout the exact
commit, then pass --install on the first build (Git, pnpm and Node are required).
The initial migration was verified with Node 24; upstream declares Node >=26.
To upgrade: change upstream.json, use a clean checkout of that commit, rebuild, run
the upstream type-check and smoke.cjs, then retain the previous build and documents
before deployment. Never auto-upgrade stored PRG content or use a moving branch.

Gallery v1 is a per-PRG module under gallery/index.msgpack and gallery/items/.
Canvas/gallery moves retain UUIDs and share document attachments. Native PG can
read the unchanged canvas format but its saves may discard the gallery namespace.
CodeYun preserves it in ordinary saves, exports, collaboration and atomic undo.

Runtime: /standalone/notes/project-graph. PG files live in the authenticated
server library with global ResourceIdentity numbers and ResourceAccessGrant rules.
GraphStorage is the editor boundary; the legacy IndexedDB store is read-only
migration input assigned to an explicitly designated owner. import_local.py uses
the shipped editor to upgrade local PRG copies, preserving the originals.
plate.html is an editor-only entry for Notes' format_type="plate". It shares
PlateDocumentEditor with PG node details but starts no graph/file services. Notes
persists a versioned codeyun.plate JSON envelope through its existing content API.
HTML remains a separate, unchanged body format. Notes never become PRG files.
Mermaid visual editing in the Markdown editor reuses the frontend's mermaid and
Visimer dependencies and the shared frontend/src/components/rich-text/mermaid
sources; install frontend dependencies before rebuilding the plugin.
A node body is either legacy inline Plate or a reference to an independent note
document (backend/core/project_graph/document_refs.py): one codeyun-document-ref
block in the native details field, so the pinned serializer, undo/redo, clipboard
and collaboration carry it unchanged. The host edits referenced bodies through
/api/note-docs; promotion/linking are explicit server-side graph edits, and
downloads use the portable export with readable document snapshots.
Protocol v1 is same-origin, frame/session scoped. It carries native PRG bytes and
status, not upstream private objects. Desktop file/account/extension workflows are
outside this browser entry. Ordinary files use revision-checked autosave. Explicit
collaboration uses CodeYun's shared object session, durable commits and leases;
the PG provider owns UUID/reference validation and canvas gestures. Browser drafts
assist reconnect recovery but do not guarantee recovery after device/storage loss.

Only overlay files are added; upstream source files are not rewritten. Runtime output
is generated under frontend/public/plugins/project-graph and is not checked into Git.
Keep this directory and upstream.json together when upgrading or packaging the plugin.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import zipfile
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True)
    parser.add_argument('--install', action='store_true')
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    manifest = json.loads((HERE / 'upstream.json').read_text())
    actual = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=checkout, text=True).strip()
    if actual != manifest['commit']:
        raise SystemExit(f'Upstream mismatch: expected {manifest["commit"]}, got {actual}')
    subprocess.run(['git', 'diff', '--quiet', 'HEAD'], cwd=checkout, check=True)
    app = checkout / 'app'
    destination = app / 'src' / 'codeyun'
    destination.mkdir(parents=True, exist_ok=True)
    for source in (HERE / 'overlay').iterdir():
        target = app / source.name if source.name in {'embed.html', 'plate.html', 'vite.embed.config.ts'} else destination / source.name
        shutil.copy2(source, target)
        if target.suffix in {'.ts', '.tsx'}:
            target.write_text(target.read_text(encoding='utf-8').replace(
                '../../../frontend/src/features/collaboration/', './shared/').replace(
                '../../../frontend/src/plugins/modules/project-graph/gallery.ts', './shared/gallery.ts').replace(
                '../../../frontend/src/plugins/modules/project-graph/graphClipboard.ts', './shared/graphClipboard.ts').replace(
                '../../../frontend/src/plugins/modules/project-graph/documentRefs.ts', './shared/documentRefs.ts'), encoding='utf-8')
    shared_collaboration = ROOT / 'frontend/src/features/collaboration'
    shutil.copytree(shared_collaboration, destination / 'shared', dirs_exist_ok=True)
    gallery_state = ROOT / 'frontend/src/plugins/modules/project-graph/gallery.ts'
    (destination / 'shared/gallery.ts').write_text(gallery_state.read_text(encoding='utf-8').replace(
        '../../../features/collaboration/objectState.ts', './objectState.ts'), encoding='utf-8')
    clipboard_state = ROOT / 'frontend/src/plugins/modules/project-graph/graphClipboard.ts'
    (destination / 'shared/graphClipboard.ts').write_text(clipboard_state.read_text(encoding='utf-8').replace(
        '../../../features/collaboration/objectState.ts', './objectState.ts'), encoding='utf-8')
    # Node body references (linked document vs inline) have one definition on both sides.
    shutil.copy2(ROOT / 'frontend/src/plugins/modules/project-graph/documentRefs.ts', destination / 'shared/documentRefs.ts')
    # The host and embedded editor share the same empty-body semantics.
    plate_value = ROOT / 'frontend/src/components/rich-text/plateValue.ts'
    shutil.copy2(plate_value, destination / 'plateValue.ts')
    # The Markdown editor's Mermaid visuals reuse the frontend's shared canvas.
    shared_mermaid = ROOT / 'frontend/src/components/rich-text/mermaid'
    shutil.copytree(shared_mermaid, destination / 'mermaid', dirs_exist_ok=True)
    if not (ROOT / 'frontend/node_modules/mermaid').is_dir() or not (ROOT / 'frontend/node_modules/@visimer/dom').is_dir():
        raise SystemExit('frontend dependencies are required: npm install --prefix frontend')
    pnpm_path = shutil.which('pnpm')
    corepack = shutil.which('corepack')
    pnpm = [pnpm_path] if pnpm_path else [corepack, 'pnpm'] if corepack else None
    if pnpm is None:
        raise SystemExit('pnpm is required')
    if args.install:
        subprocess.run([*pnpm, 'install', '--frozen-lockfile', '--ignore-scripts', '--config.engine-strict=false'], cwd=checkout, check=True)
    from lucide_subset import generate as generate_lucide_subset  # noqa: E402
    generate_lucide_subset(checkout, HERE / 'overlay', destination / 'lucideSubset.ts')
    subprocess.run([*pnpm, '--filter', '@graphif/project-graph', 'type-check'], cwd=checkout, check=True)
    vite_env = os.environ.copy()
    vite_env['CODEYUN_FRONTEND_NODE_MODULES'] = str(ROOT / 'frontend' / 'node_modules')
    subprocess.run([*pnpm, 'exec', 'vite', 'build', '--config', 'vite.embed.config.ts'], cwd=app, env=vite_env, check=True)
    output = ROOT / 'frontend/public/plugins/project-graph'
    output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    from backend.core.runtime.frontend_asset_inventory import synchronize_frontend_plugin
    synchronize_frontend_plugin(app / 'dist-codeyun', output)
    shutil.copy2(app / 'LICENSE', output / 'LICENSE.txt')
    # Stable host URL; keep the file icon aligned with the pinned upstream release.
    shutil.copy2(app / 'src/assets/icon.png', output / 'icon.png')
    (output / 'upstream.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    # Corresponding source: pinned upstream tracked files plus integration/build source.
    files = subprocess.check_output(['git', 'ls-files'], cwd=checkout, text=True).splitlines()
    with zipfile.ZipFile(output / 'source.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for filename in files:
            source = checkout / filename
            if source.is_file():
                archive.write(source, 'upstream/' + filename)
        for source in HERE.rglob('*'):
            if source.is_file() and '__pycache__' not in source.parts:
                archive.write(source, 'codeyun/integrations/project-graph/' + str(source.relative_to(HERE)))
        host = ROOT / 'frontend/src/plugins/modules/project-graph'
        for source in host.rglob('*'):
            if source.is_file():
                archive.write(source, 'codeyun/frontend/src/plugins/modules/project-graph/' + str(source.relative_to(host)))
        archive.write(plate_value, 'codeyun/frontend/src/components/rich-text/plateValue.ts')
        for source in shared_mermaid.rglob('*'):
            if source.is_file():
                archive.write(source, 'codeyun/frontend/src/components/rich-text/mermaid/' + str(source.relative_to(shared_mermaid)))
        for source in shared_collaboration.glob('*.ts'):
            archive.write(source, 'codeyun/frontend/src/features/collaboration/' + source.name)
    print(f'Built {manifest["commit"]}: {output}')


if __name__ == '__main__':
    main()
