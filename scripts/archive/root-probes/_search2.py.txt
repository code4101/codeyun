import pathlib
for root in [pathlib.Path('F:/CodeYun'), pathlib.Path('F:/data')]:
    if not root.exists(): continue
    for p in root.rglob('sd-e2b2155630c9'):
        print(p)
