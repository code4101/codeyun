import pathlib
tmp=pathlib.Path(r'F:/data/m2610skilldep/金融/消费金融/.tmp-sd-e2b2155630c9')
data=tmp/'data'
files=list(data.rglob('*')) if data.exists() else []
print('data files', len([f for f in files if f.is_file()]))
print('size', sum(f.stat().st_size for f in files if f.is_file()))
