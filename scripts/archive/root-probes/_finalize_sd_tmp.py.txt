import json, shutil, re, hashlib
from pathlib import Path
from backend.core.skilldep_materials import storage_layout as layout
from backend.core.skilldep_materials.finalize import write_package, sha256_file, sha256_bytes, layout_source

MATERIAL_ID = 'sd-e2b2155630c9'
BASE = Path('F:/data/m2610skilldep/金融/消费金融/金融监管总局规章与规范性文件_sd-e2b2155630c9')
backup = BASE.parent / ('.backup-' + BASE.name)
if not BASE.exists() and backup.exists():
    ROOT = backup
else:
    ROOT = BASE
ORIG = ROOT / 'originals' / MATERIAL_ID
MANIFEST = ORIG / 'manifest.json'

staging_manifest_sha = sha256_file(MANIFEST)
smf = json.loads(MANIFEST.read_text(encoding='utf-8'))
assert smf['material_id'] == MATERIAL_ID
entries = list(smf['files'].values())
docs = [e for e in entries if e.get('kind') == 'doc']
print('docs', len(docs))

backup = BASE.parent / ('.backup-' + BASE.name)
if not BASE.exists() and backup.exists():
    print('using existing backup, target absent')
elif BASE.exists() and not backup.exists():
    BASE.rename(backup)
    print('renamed target to backup')
elif BASE.exists() and backup.exists():
    raise SystemExit('both base and backup exist')
else:
    raise SystemExit('neither base nor backup exists')

backup_orig = backup / 'originals' / MATERIAL_ID
backup_manifest = backup_orig / 'manifest.json'
assert sha256_file(backup_manifest) == staging_manifest_sha

files = {}
native = {}
used_names = set()
idx = 0
for e in docs:
    idx += 1
    src = backup_orig / e['path']
    if not src.is_file():
        raise SystemExit('missing file: ' + str(src))
    data = src.read_bytes()
    if len(data) != e['size_bytes'] or hashlib.sha256(data).hexdigest() != e['sha256']:
        raise SystemExit('hash mismatch: ' + e['path'])
    ext = (e.get('ext') or src.suffix.lstrip('.')).lower()
    title = (e.get('title') or src.stem).replace('\n', ' ').replace('\r', ' ')
    title = re.sub(r'\s+', ' ', title).strip()
    stem = layout.safe_name(title)
    stem = re.sub(r'\s+', '_', stem)
    if not stem:
        stem = 'untitled'
    stem = stem[:80].rstrip(' ._')
    if not stem:
        stem = 'untitled'
    kind = 'pdf' if ext == 'pdf' else ('word' if ext in ('doc','docx') else ('excel' if ext in ('xls','xlsx') else 'text'))
    fname = f"{idx:05d}_{stem}.{ext}"
    n = 1
    while fname.lower() in used_names:
        n += 1
        fname = f"{idx:05d}_{stem}_{n}.{ext}"
    used_names.add(fname.lower())
    rel = 'data/' + fname
    files[rel] = data
    native[rel] = kind

provenance = {
    'material_id': MATERIAL_ID,
    'title': '金融监管总局规章与规范性文件',
    'publisher': '国家金融监督管理总局',
    'catalog_url': 'https://www.nfra.gov.cn/cn/view/pages/ItemList.html?itemPId=923&itemId=928',
    'staging_manifest': str(backup_manifest).replace('\\', '/'),
    'staging_manifest_sha256': staging_manifest_sha,
    'documents': len(docs),
    'cleaning': ['packaged downloaded regulatory documents as native deliverables',
                 'removed password notes and encrypted archives (none present in staging)'],
}
files['provenance.json'] = (json.dumps(provenance, ensure_ascii=False, indent=1) + '\n').encode('utf-8')

note_path = backup / '说明.md'
if note_path.is_file():
    files['说明.md'] = note_path.read_bytes()

where = layout.resolve(MATERIAL_ID, layout.load_naming(layout.DEFAULT_NAMING), layout.FINAL_LOCAL_ROOT)
source = {'staging_manifest': str(backup_manifest).replace('\\', '/'),
          'staging_manifest_sha256': staging_manifest_sha}
source.update(layout_source(where))
scope = {'kind': 'native_source_files', 'files': len(docs)}

try:
    result = write_package(BASE, MATERIAL_ID, files, records={}, scope=scope, status='finalized',
                           source=source, native=native)
    print('write_package result:', json.dumps(result, ensure_ascii=False))
except Exception as ex:
    print('write_package failed:', repr(ex))
    if BASE.exists():
        shutil.rmtree(BASE)
    backup.rename(BASE)
    raise

shutil.rmtree(backup)
print('backup removed')
from backend.core.skilldep_materials.finalize import verify_package
check = verify_package(BASE)
print('verify:', check)
