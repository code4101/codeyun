p = '_finalize_sd_tmp.py'
s = open(p, encoding='utf-8').read()
old = """backup = BASE.parent / ('.backup-' + BASE.name)
if backup.exists():
    raise SystemExit('backup already exists: ' + str(backup))
BASE.rename(backup)
print('renamed target to backup')
"""
new = """backup = BASE.parent / ('.backup-' + BASE.name)
if not BASE.exists() and backup.exists():
    print('using existing backup, target absent')
elif BASE.exists() and not backup.exists():
    BASE.rename(backup)
    print('renamed target to backup')
elif BASE.exists() and backup.exists():
    raise SystemExit('both base and backup exist')
else:
    raise SystemExit('neither base nor backup exists')
"""
assert old in s, 'old not found'
s = s.replace(old, new)
open(p, 'w', encoding='utf-8').write(s)
print('patched')
