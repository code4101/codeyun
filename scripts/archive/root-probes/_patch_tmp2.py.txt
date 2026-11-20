p = '_finalize_sd_tmp.py'
s = open(p, encoding='utf-8').read()
old = """ORIG = BASE / 'originals' / MATERIAL_ID
MANIFEST = ORIG / 'manifest.json'
"""
new = """backup = BASE.parent / ('.backup-' + BASE.name)
if not BASE.exists() and backup.exists():
    ROOT = backup
else:
    ROOT = BASE
ORIG = ROOT / 'originals' / MATERIAL_ID
MANIFEST = ORIG / 'manifest.json'
"""
assert old in s
s = s.replace(old, new)
# remove later duplicate backup assignment? The script later defines backup again; okay but ROOT used.
open(p, 'w', encoding='utf-8').write(s)
print('patched')
