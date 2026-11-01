import pathlib
needles = ['000001.pdf','manifest.json']
roots = [pathlib.Path('F:/CodeYun/materials'), pathlib.Path('F:/data')]
for root in roots:
    if not root.exists(): continue
    for p in root.rglob('000001.pdf'):
        print(p)
