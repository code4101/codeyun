"""Fixed native-document finalizer. AI may judge content, never execute code.

Existing dedicated finalizers handle datasets/archives. This lane promotes
verified native documents into data/, preserving bytes and keeping unsupported
inputs in originals/. No blanket conversion of JSON or listings into documents.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .content_api import BudgetReached, TransportDeferred, judge_document
from .doc_extract import extract_html
from .finalize import ensure_not_accepted, finalize_in_place, native_problem, sha256_file, verify_package
from .md_package import StemAllocator

KINDS = {'.pdf': 'pdf', '.docx': 'word', '.doc': 'word', '.xlsx': 'excel', '.xls': 'excel',
         '.pptx': 'presentation', '.ppt': 'presentation', '.html': 'html', '.htm': 'html'}


Deferred = BudgetReached


def adopt_download(hub, material_id: str, target: Path, *, staging_root: Path, final_root: Path) -> Path:
    """Move a verified local acquisition into its canonical package, without copying.

    Only the exact per-material staging directory is eligible. Both resolved
    boundaries and every download hash are checked before any filesystem change.
    """
    target = target.resolve()
    ensure_not_accepted(target, material_id)
    if target.exists():
        return target
    if not target.is_relative_to(final_root.resolve()) or not target.name.endswith('_' + material_id):
        raise ValueError('Destination is not the canonical per-material package')
    record = next((r for r in hub.acquisitions(material_id)
                   if r.get('device_id') == hub.device_id and r.get('availability') == 'windows_local'), None)
    if not record or not record.get('path'):
        raise ValueError('No local acquisition to adopt')
    source = Path(record['path']).resolve(strict=True)
    expected = (staging_root / material_id).resolve()
    if source != expected or source.name != material_id or source == staging_root.resolve():
        raise ValueError('Acquisition is not the exact per-material staging directory')
    manifest = source / 'manifest.json'
    if not record.get('manifest_sha256') or sha256_file(manifest) != record['manifest_sha256']:
        raise ValueError('Acquisition manifest hash mismatch')
    download = json.loads(manifest.read_text(encoding='utf-8'))
    if download.get('material_id') != material_id or not download.get('files'):
        raise ValueError('Invalid acquisition manifest')
    for entry in download['files'].values():
        path = (source / entry['path']).resolve(strict=True)
        if not path.is_relative_to(source) or sha256_file(path) != entry['sha256']:
            raise ValueError('Acquisition file hash mismatch or path escape')
    if any(p.name == '.git' or p.is_symlink() for p in source.rglob('*')):
        raise ValueError('Acquisition contains a repository or symlink')
    destination = target / 'originals' / material_id
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(destination))
    return target

def finalize(material_id: str, target: Path, *, cache_dir: Path, max_api_calls: int = 60) -> dict:
    target = target.resolve(strict=True)
    ensure_not_accepted(target, material_id)
    if (target / 'manifest.json').exists():
        check = verify_package(target)
        if check['status'] != 'verified' or check.get('package_status') != 'finalized':
            raise ValueError('Existing package needs explicit repair; no automatic overwrite')
        return check
    names, move, native, evidence = StemAllocator(), {}, {}, []
    calls = 0
    # Existing data/ is included for recovery after an interrupted promotion.
    for directory in ('data', 'originals'):
        for path in sorted((target / directory).rglob('*')):
            if not path.is_file():
                continue
            if path.is_symlink() or not path.resolve().is_relative_to(target):
                raise ValueError(f'Input escapes package: {path.name}')
            kind = KINDS.get(path.suffix.lower())
            if not kind:
                continue
            with path.open('rb') as fh:
                data = fh.read() if kind == 'html' else fh.read(1 << 20)
            rel = path.relative_to(target).as_posix()
            if why := native_problem(kind, data):
                evidence.append({'path': rel, 'usable': False, 'reason': why})
                continue
            title = path.stem
            if kind == 'html':
                doc = extract_html(data, None)
                result = judge_document(doc['text'], doc['title'] or title, cache_dir=cache_dir,
                                        allow_request=calls < max_api_calls)
                calls += not result.get('cached', False)
                evidence.append({'path': rel, **result})
                if not result['usable']:
                    continue
                title = result['title'] or title
            destination = rel if directory == 'data' else (
                'data/' + names.take('data', title, str(len(native))) + path.suffix.lower())
            # An interrupted previous run may already own this name.
            if directory != 'data' and (target / destination).exists():
                destination = 'data/' + names.take('data', title, str(len(native))) + path.suffix.lower()
                if (target / destination).exists():
                    raise ValueError('Conflicting delivery filename')
            if destination != rel:
                move[destination] = path
            native[destination] = kind
    if not native:
        raise ValueError('No usable native documents; dedicated extraction/adapter required')
    provenance = {'material_id': material_id, 'method': 'native-documents-direct-api-v1',
                  'moves': {k: v.relative_to(target).as_posix() for k, v in move.items()},
                  'judgments': evidence, 'note': 'Native bytes preserved; unsupported inputs remain in originals.'}
    write = {'evidence/content-api.json': json.dumps(provenance, ensure_ascii=False, indent=2).encode()}
    if not (target / 'provenance.json').exists():
        write['provenance.json'] = json.dumps(provenance, ensure_ascii=False, indent=2).encode()
    return finalize_in_place(target, material_id, move=move, native=native, write=write,
        scope={'summary': f'原生文档 {len(native)} 份；未支持或未通过内容判断的原件保留在 originals，采集覆盖范围不变'},
        status='finalized', source={'material_id': material_id, 'method': provenance['method']})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('material_id')
    parser.add_argument('--target', type=Path, required=True)
    args = parser.parse_args()
    from backend.core.settings import get_settings
    from backend.core.agents.policy import load_config
    cfg = load_config()['applications']['skilldep-materials']
    if cfg['transport'] != 'api':
        raise ValueError('SkillDep requires direct API transport')
    if not args.target.exists():
        from .codehub import CodeHubSkillDep
        from .storage_layout import FINAL_LOCAL_ROOT
        from . import materials_root
        adopt_download(CodeHubSkillDep(), args.material_id, args.target,
                       staging_root=materials_root(), final_root=FINAL_LOCAL_ROOT)
    try:
        out = finalize(args.material_id, args.target,
            cache_dir=get_settings().data_dir / 'skilldep-content-api' / 'cache',
            max_api_calls=cfg['max_api_calls_per_run'])
    except (Deferred, TransportDeferred) as exc:
        print(str(exc))
        return 75
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out['status'] in ('verified', 'unchanged') else 1


if __name__ == '__main__':
    raise SystemExit(main())
