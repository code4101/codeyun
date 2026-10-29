"""Final package writer, layout and both finalizers on synthetic inputs (no staging, no F:)."""

import csv
import io
import json
import zipfile

import openpyxl
import pytest

from backend.core.skilldep_materials import finalize, mathdial_finalizer as md, safe_finalizer as sf
from backend.core.skilldep_materials import storage_layout as layout


def test_layout_paths_and_legacy_mapping():
    assert layout.relative_dir('EDU', '学生学习与AI辅导', 'A/B', 'sd-0123456789ab') ==         '教育/学生学习与AI辅导/A_B_sd-0123456789ab'
    assert layout.cloud_from_legacy('/data/m2610skilldependency/sources/法律/a/b') == '/data/m2610skilldep/法律/a/b'
    assert layout.cloud_from_legacy('/other') is None
    with pytest.raises(ValueError):
        layout.relative_dir('XX', 'x', 'x', 'sd-0123456789ab')


def naming_file(tmp_path, **override):
    rec = {'material_id': 'sd-0123456789ab', 'domain': 'EDU', 'label': 'EDU2', 'name': 'M', 'via': 'crawl',
           'desired_local_dir': 'F:/data/m2610skilldep/教育/学生学习与AI辅导/M_sd-0123456789ab',
           'desired_cloud_dir': '/data/m2610skilldep/教育/学生学习与AI辅导/M_sd-0123456789ab', 'error': None}
    path = tmp_path / 'naming.json'
    path.write_text(json.dumps({'schema_id': layout.NAMING_SCHEMA, 'count': 1, 'items': [rec | override]}),
                    encoding='utf-8')
    return layout.load_naming(path)


def test_resolve_uses_typed_naming_and_fails_instead_of_placeholder(tmp_path):
    where = layout.resolve('sd-0123456789ab', naming_file(tmp_path), root=tmp_path / 'final')
    assert where['local_dir'] == tmp_path / 'final' / '教育' / '学生学习与AI辅导' / 'M_sd-0123456789ab'
    assert where['subdomain'] == '学生学习与AI辅导' and len(where['naming_sha256']) == 64
    with pytest.raises(LookupError):
        layout.resolve('sd-ffffffffffff', naming_file(tmp_path))
    with pytest.raises(LookupError):
        layout.resolve('sd-0123456789ab', naming_file(tmp_path, error='no label'))
    bad = 'F:/data/m2610skilldep/金融/x/M_sd-0123456789ab'  # domain mismatch
    with pytest.raises(ValueError):
        layout.resolve('sd-0123456789ab', naming_file(tmp_path, desired_local_dir=bad))


def package(tmp_path, data=b'{"a":1}\n'):
    files = {'data/x.jsonl': data, 'schema.json': b'{}', 'provenance.json': b'{}'}
    return finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', files, records={'data/x.jsonl': 1},
                                  scope={'kind': 'full'}, status='finalized', source={})


def test_package_atomic_idempotent_and_never_overwrites(tmp_path):
    first = package(tmp_path)
    assert first['status'] == 'verified' and first['records_total'] == 1
    assert package(tmp_path)['status'] == 'unchanged'
    assert package(tmp_path, b'{"a":2}\n')['status'] == 'conflict'
    assert (tmp_path / 'p' / 'data' / 'x.jsonl').read_bytes() == b'{"a":1}\n'
    rev = finalize.revise_manifest(tmp_path / 'p', {'source': {'x': 1}}, reason='test')
    assert rev['revision'] == 2 and (tmp_path / 'p' / 'manifest-history').is_dir()
    assert finalize.verify_package(tmp_path / 'p')['status'] == 'verified'
    with pytest.raises(ValueError):
        finalize.revise_manifest(tmp_path / 'p', {'files': []}, reason='x')
    (tmp_path / 'p' / 'data' / 'x.jsonl').write_bytes(b'tampered')
    assert finalize.verify_package(tmp_path / 'p')['bad'] == ['data/x.jsonl']


def test_safe_parse_keeps_published_text_and_marks_gaps():
    rows = [['日期', '美元', '泰铢'], ['2025-12-31', '702.88', ''], ['1994-01-01', '870.0', '-']]
    cur, by_date = sf.parse_part(rows, 'history')
    assert cur == ['美元', '泰铢']
    assert by_date['2025-12-31'] == [('702.88', '702.88', 'published'), (None, None, 'blank_in_source')]
    assert by_date['1994-01-01'] == [('870.0', '870', 'published'), (None, None, 'not_published')]
    with pytest.raises(ValueError):
        sf.parse_part(rows + [['1994-01-01', '1', '1']], 'history')  # duplicate date
    with pytest.raises(ValueError):
        sf.parse_part([['日期', '美元'], ['2025-01-01', 'abc']], 'history')


def test_safe_build_end_to_end(tmp_path):
    base = tmp_path / 'sd'
    wb = openpyxl.Workbook()
    for r in [['日期', '美元', '欧元'], ['2025-12-31', '702.88', '823.55'], ['2025-12-30', '703.48', '-']]:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    xlsx = buf.getvalue()
    parts = []
    for key in sf.PARTS:  # second part reuses the xlsx format with a later date
        data = xlsx if key == sf.PARTS[0] else _xlsx([['日期', '美元', '欧元'], ['2026-01-05', '702.3', '820.27']])
        p = base / 'parts' / key / 'f.raw'
        p.parent.mkdir(parents=True)
        p.write_bytes(data)
        parts.append({'key': key, 'path': f'parts/{key}/f.raw', 'sha256': finalize.sha256_bytes(data),
                      'format': 'xlsx', 'url': 'u', 'label': 'l', 'fetched_at': 't'})
    mf = base / 'manifests' / 'm.json'
    mf.parent.mkdir()
    mf.write_text(json.dumps({'complete': True, 'files': parts}), encoding='utf-8')
    built = sf.build(mf, finalize.sha256_file(mf))
    assert built['scope']['dates'] == 3 and built['scope']['cells'] == 6
    lines = built['files']['data/rates_long.jsonl'].decode().splitlines()
    assert json.loads(lines[0])['date'] == '2025-12-30' and len(lines) == 6
    assert '2025-12-30,703.48,-' in built['files']['data/rates_wide.csv'].decode()
    with pytest.raises(ValueError):
        sf.build(mf, '0' * 64)


def _xlsx(rows):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_mathdial_turns_and_dedup(tmp_path):
    turns, empty = md.parse_turns('Teacher: (probing)Why?|EOM|Steven: Because.|EOM|Teacher: (20-5) ok|EOM|odd|EOM|')
    assert [t['speaker_role'] for t in turns] == ['teacher', 'student', 'teacher', 'unknown']
    assert turns[0]['teacher_move'] == 'probing' and turns[0]['text'] == 'Why?'
    assert turns[2]['teacher_move'] is None and turns[2]['text'] == '(20-5) ok'
    assert empty == 1

    train = [md_rec(1, 'Teacher: (focus)a'), md_rec(1, 'Teacher: (focus)a'), md_rec(1, 'Teacher: (focus)b')]
    test = [md_rec(2, 'Teacher: (focus)c')]
    built = md.build(*md_zip(tmp_path, train, test))
    scope = built['scope']
    assert scope['dialogues'] == 3 and scope['exact_duplicates_removed'] == 1
    assert scope['qid_with_multiple_dialogues'] == 1
    first = next(md_rows(built))
    assert first['dialogue_id'] == 'mathdial-train-0001' and 'self_correctness' in first


def md_rec(qid, conv, **kw):
    return {k: None for k in md.FIELDS} | {'qid': qid, 'scenario': 1, 'conversation': conv} | kw


def md_zip(tmp_path, train, test):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for split, rows in (('train', train), ('test', test)):
            z.writestr(f'{md.PREFIX}{split}.jsonl', ''.join(json.dumps(r) + '\n' for r in rows))
            z.writestr(f'{md.PREFIX}{split}.csv', 'conversation\n' + ''.join(f'"{r["conversation"]}"\n' for r in rows))
        z.writestr('mathdial-HEAD/README.md', 'x')
    zp = tmp_path / 'm.zip'
    zp.write_bytes(buf.getvalue())
    return zp, finalize.sha256_bytes(buf.getvalue())


def md_rows(built):
    return csv.DictReader(io.StringIO(built['files'][md.DATA_FILE].decode('utf-8-sig'), newline=''))


def md_sample(tmp_path):
    full = {'question': 'q, "x"\nline2', 'ground_truth': 'g', 'student_incorrect_solution': 's',
            'student_profile': 'p', 'teacher_described_confusion': 'c', 'self-correctness': 'Yes',
            'self-typical-confusion': 4.0, 'self-typical-interactions': None}
    train = [md_rec(7, 'Teacher: (probing)Why?|EOM|Kayla: Because, 3.|EOM|Teacher: (telling)', **full),
             md_rec(7, 'Teacher: (focus)a|EOM|odd'), md_rec(7, 'Teacher: (focus)a|EOM|odd')]
    test = [md_rec(8, 'Teacher: (focus)a|EOM|odd')]  # same conversation as a train dialogue
    return md_zip(tmp_path, train, test), train, test


def test_mathdial_single_csv_keeps_every_source_field_and_rebuilds_turns(tmp_path):
    (zp, zsha), train, test = md_sample(tmp_path)
    built = md.build(zp, zsha)
    assert sorted(p for p in built['files'] if p.startswith('data/')) == [md.DATA_FILE]
    assert built['records'] == {md.DATA_FILE: 2} and built['scope']['turns'] == 5
    assert built['scope']['exact_duplicates_removed'] == 1 and built['scope']['conversation_duplicates_removed'] == 1
    assert built['extra']['data_quality']['public_data_files'] == [md.DATA_FILE]
    assert built['extra']['data_quality']['empty_text_turns'] == 1
    schema = json.loads(built['files']['schema.json'])
    assert list(schema['files']) == [md.DATA_FILE]
    rows = list(md_rows(built))
    assert [r['dialogue_id'] for r in rows] == ['mathdial-train-0001', 'mathdial-train-0002']
    for row, src in zip(rows, train):  # every upstream field verbatim (null -> empty cell)
        for k in md.FIELDS:
            col = 'conversation_raw' if k == 'conversation' else md.snake(k)
            want = src[k]
            assert row[col] == ('' if want is None else str(want)), k
        assert row['turn_count'] == str(len(md.parse_turns(src['conversation'])[0]))
    turns = md.turns_from_csv(built['files'][md.DATA_FILE])
    assert len(turns) == 5 and turns[1] == {'dialogue_id': 'mathdial-train-0001', 'turn_index': 1,
                                            'speaker_role': 'student', 'speaker_label': 'Kayla',
                                            'teacher_move': None, 'text': 'Because, 3.'}
    assert md.build(zp, zsha)['files'] == built['files']  # deterministic re-run


def test_mathdial_correct_existing_package_backs_up_and_is_idempotent(tmp_path, monkeypatch):
    (zp, zsha), _, _ = md_sample(tmp_path)
    built = md.build(zp, zsha)
    legacy = built['files'] | {'data/dialogues.jsonl': b'{"a":1}\n{"a":2}\n', 'data/turns.csv': b'x\n1\n'}
    target, backup = tmp_path / 'final' / 'pkg', tmp_path / 'backup'
    finalize.write_package(target, md.MATERIAL_ID, legacy, scope={}, status='finalized', source={},
                           records=built['records'] | {'data/dialogues.jsonl': 2, 'data/turns.csv': 5})
    before = {p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob('*') if p.is_file()}
    kw = dict(records=built['records'], scope=built['scope'], status='finalized', source=built['source'],
              extra=built['extra'], reason='single csv', backup_dir=backup, preserve=md.PRESERVE)

    real_replace = finalize.os.replace

    def fail_on_manifest(src, dst):
        if str(dst).endswith('manifest.json'):
            raise OSError('disk full')
        return real_replace(src, dst)
    monkeypatch.setattr(finalize.os, 'replace', fail_on_manifest)
    with pytest.raises(OSError):
        finalize.rewrite_package(target, built['files'], **kw)
    monkeypatch.setattr(finalize.os, 'replace', real_replace)
    after_fail = {p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob('*') if p.is_file()}
    assert after_fail == before and finalize.verify_package(target)['status'] == 'verified'

    with pytest.raises(ValueError, match='preserved'):  # data CSV must keep its bytes
        finalize.rewrite_package(target, built['files'] | {md.DATA_FILE: b'\xef\xbb\xbfx\n1\n'}, **kw)
    assert {p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob('*') if p.is_file()} == before

    res = finalize.rewrite_package(target, built['files'], **kw)
    assert res['status'] == 'rewritten' and res['removed'] == ['data/dialogues.jsonl', 'data/turns.csv']
    assert set(res['kept']) == {md.DATA_FILE, 'originals/mathdial-HEAD.zip', 'schema.json', 'provenance.json'}
    assert sorted(p.name for p in (target / 'data').iterdir()) == ['dialogues.csv']
    assert (target / md.DATA_FILE).read_bytes() == before[md.DATA_FILE]
    check = finalize.verify_package(target)
    assert check['status'] == 'verified' and check['records_total'] == 2
    manifest = json.loads((target / 'manifest.json').read_text(encoding='utf-8'))
    assert manifest['manifest_revision'] == 2 and manifest['data_quality']['public_data_files'] == [md.DATA_FILE]
    saved = backup / res['backup'].rsplit('/', 1)[1]
    for rel in ('data/dialogues.jsonl', 'data/turns.csv', 'manifest.json'):
        assert (saved / rel).read_bytes() == before[rel]
    assert (target / 'manifest-history' / f"r1-{res['previous_manifest_sha256']}.json").read_bytes() == \
        before['manifest.json']
    again = finalize.rewrite_package(target, built['files'], **kw)
    assert again['status'] == 'unchanged' and again['unlisted'] == []

    record = md.finalization_record(target, {'source_acquisition_device_id': 'dev'})
    files = [p for p in target.rglob('*') if p.is_file()]
    assert record['file_count'] == len(files) == 6 and record['size_bytes'] == sum(p.stat().st_size for p in files)
    assert record['manifest_sha256'] == finalize.sha256_file(target / 'manifest.json')
    assert record['finished_at'].endswith('Z')

    class Hub:
        items = [{'material_id': md.MATERIAL_ID, 'root': 'local', 'source_acquisition_device_id': 'dev'}]

        def finalizations(self):
            return {'items': self.items}

        def put_finalization(self, mid, root, rec):
            self.items = [rec | {'material_id': mid, 'root': root}]
            return {'ok': True}
    ack = md.register(Hub(), target)
    assert ack['ack'] and ack['read_back']['source_acquisition_device_id'] == 'dev'


def test_package_rejects_traversal_reserved_and_metadata_only(tmp_path):
    base = {'schema.json': b'{}', 'provenance.json': b'{}'}
    for bad in ('../evil.jsonl', '/abs.jsonl', 'C:/x.jsonl', 'data/../../x', 'data\\x.jsonl', 'manifest.json',
                'manifest-history/r1.json', '.tmp-x/a', 'data/./x'):
        with pytest.raises(ValueError):
            finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', {**base, bad: b'x\n'}, records={bad: 1},
                                   scope={}, status='finalized', source={})
    with pytest.raises(ValueError):  # schema/provenance only is not a finalized dataset
        finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', base, records={}, scope={},
                               status='finalized', source={})
    with pytest.raises(ValueError):  # record counts must name packaged files
        finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', {**base, 'data/x.jsonl': b'1\n'},
                               records={'data/x.jsonl': 1, 'data/y.jsonl': 1}, scope={}, status='finalized', source={})
    assert not (tmp_path / 'p').exists() and not list(tmp_path.glob('.tmp-*'))
    assert not (tmp_path.parent / 'evil.jsonl').exists()


def test_existing_package_is_reverified_before_unchanged(tmp_path):
    assert package(tmp_path)['status'] == 'verified'
    data = tmp_path / 'p' / 'data' / 'x.jsonl'
    data.write_bytes(b'{"a":9}\n')  # same size, different content
    result = package(tmp_path)
    assert result['status'] == 'corrupt' and result['bad'] == ['data/x.jsonl']
    assert data.read_bytes() == b'{"a":9}\n'  # left untouched for inspection
    data.write_bytes(b'{"a":1}\n')
    manifest = tmp_path / 'p' / 'manifest.json'
    m = json.loads(manifest.read_text(encoding='utf-8'))
    m['files'][0]['records'] = 5  # fingerprint no longer covers the listed files
    manifest.write_text(json.dumps(m), encoding='utf-8')
    assert package(tmp_path)['reason'] == 'fingerprint_mismatch'
    del m['content_fingerprint']
    manifest.write_text(json.dumps(m), encoding='utf-8')
    assert package(tmp_path)['reason'] == 'manifest_incomplete'


def test_native_excel_is_the_deliverable_unchanged_and_shells_are_not_upgraded(tmp_path):
    wb = openpyxl.Workbook()
    wb.active['A1'], wb.active['A2'], wb.active['A3'] = 'x', 2, '=A2*3'
    wb.create_sheet('Notes')['B1'] = 'note'
    buf = io.BytesIO()
    wb.save(buf)
    xlsx = buf.getvalue()
    article = ('<html><body><nav><a href="/">首页</a></nav><div>' + '正文内容。' * 60 + '</div></body></html>').encode()
    files = {'data/source.xlsx': xlsx, 'data/notice.html': article, 'provenance.json': b'{}'}
    native = {'data/source.xlsx': 'excel', 'data/notice.html': 'html'}
    result = finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', files, records={}, native=native,
                                    scope={'kind': 'full'}, status='finalized', source={})
    assert result['status'] == 'verified' and result['package_status'] == 'finalized'
    assert (tmp_path / 'p' / 'data' / 'source.xlsx').read_bytes() == xlsx  # no conversion, schema or row count
    entries = json.loads((tmp_path / 'p' / 'manifest.json').read_text(encoding='utf-8'))['files']
    assert [(e['path'], e.get('kind'), e['records']) for e in entries] == [
        ('data/notice.html', 'html', None), ('data/source.xlsx', 'excel', None), ('provenance.json', None, None)]
    back = openpyxl.load_workbook(tmp_path / 'p' / 'data' / 'source.xlsx')
    assert back.sheetnames == ['Sheet', 'Notes'] and back['Sheet']['A3'].value == '=A2*3'

    listing = ('<html><head><title>栏目列表</title></head><body><nav>导航</nav><ul>'
               + ''.join(f'<li><a href="/a{i}.html">第{i}篇通知标题很长很长</a></li>' for i in range(80))
               + '</ul><div>共80条 下一页</div></body></html>').encode()
    error_as_xls = b'<!DOCTYPE html><html><body>404 Not Found</body></html>'
    for path, data, kind in (('data/list.html', listing, 'html'), ('data/fake.xls', error_as_xls, 'excel'),
                             ('data/fake.csv', error_as_xls, 'data'), ('data/empty.pdf', b'', 'pdf')):
        with pytest.raises(ValueError, match='not usable native'):
            finalize.write_package(tmp_path / 'q', 'sd-0123456789ab', {path: data, 'provenance.json': b'{}'},
                                   records={}, native={path: kind}, scope={}, status='finalized', source={})
    with pytest.raises(ValueError):  # undeclared raw bytes are not silently a finalized deliverable
        finalize.write_package(tmp_path / 'q', 'sd-0123456789ab', {'data/list.html': listing, 'provenance.json': b'{}'},
                               records={}, scope={}, status='finalized', source={})
    assert not (tmp_path / 'q').exists()


def nested_package(tmp_path):
    files = {'data/old/deep/x.jsonl': b'{"a":1}\n', 'data/keep/y.jsonl': b'{"b":1}\n',
             'data/keep/sub/z.jsonl': b'{"c":1}\n', 'provenance.json': b'{}', 'schema.json': b'{}'}
    records = {p: 1 for p in files if p.startswith('data/')}
    target = tmp_path / 'p'
    finalize.write_package(target, 'sd-0123456789ab', files, records=records, scope={}, status='finalized', source={})
    return target, files, records


def tree(target):
    return {p.relative_to(target).as_posix(): (p.read_bytes() if p.is_file() else None) for p in target.rglob('*')}


def test_rewrite_prunes_dirs_emptied_by_rename_and_keeps_nonempty(tmp_path):
    target, files, records = nested_package(tmp_path)
    (target / 'data' / 'keep' / 'sub' / 'empty-before').mkdir()  # unrelated empty dir: not ours to prune
    moved = {k: v for k, v in files.items() if k not in ('data/old/deep/x.jsonl', 'data/keep/sub/z.jsonl')}
    moved |= {'data/x.jsonl': files['data/old/deep/x.jsonl'], 'data/keep/z.jsonl': files['data/keep/sub/z.jsonl']}
    kw = dict(records={p: 1 for p in moved if p.startswith('data/')}, scope={}, status='finalized', source={},
              reason='flatten', backup_dir=tmp_path / 'backup')
    res = finalize.rewrite_package(target, moved, **kw)
    assert res['status'] == 'rewritten' and res['removed'] == ['data/keep/sub/z.jsonl', 'data/old/deep/x.jsonl']
    assert res['pruned'] == ['data/old', 'data/old/deep']
    assert not (target / 'data' / 'old').exists() and (target / 'data' / 'keep' / 'sub' / 'empty-before').is_dir()
    assert (target / 'data' / 'keep' / 'y.jsonl').is_file() and (target / 'manifest-history').is_dir()
    assert finalize.verify_package(target)['status'] == 'verified'
    saved = tmp_path / 'backup' / res['backup'].rsplit('/', 1)[1]
    assert (saved / 'data/old/deep/x.jsonl').read_bytes() == files['data/old/deep/x.jsonl']
    before = tree(target)
    assert finalize.rewrite_package(target, moved, **kw)['status'] == 'unchanged' and tree(target) == before


def test_rewrite_prune_never_removes_data_root_or_follows_links(tmp_path):
    target, files, records = nested_package(tmp_path)
    outside = tmp_path / 'outside' / 'empty'
    outside.mkdir(parents=True)
    link = target / 'data' / 'old' / 'link'
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        _winapi = pytest.importorskip('_winapi')
        _winapi.CreateJunction(str(outside), str(link))
    only = {k: v for k, v in files.items() if not k.startswith('data/old/')}
    res = finalize.rewrite_package(target, only, records={p: 1 for p in only if p.startswith('data/')}, scope={},
                                   status='finalized', source={}, reason='drop', backup_dir=tmp_path / 'backup',
                                   strip_shells=False)
    assert res['pruned'] == ['data/old/deep'] and (link.is_symlink() or link.is_junction()) and outside.is_dir()
    meta = {k: v for k, v in only.items() if not k.startswith('data/')}
    res = finalize.rewrite_package(target, meta, records={}, scope={}, status='partial', source={}, reason='no data',
                                   backup_dir=tmp_path / 'backup2', pending=['awaiting source'],
                                   strip_shells=False)
    assert res['pruned'] == ['data/keep', 'data/keep/sub'] and (target / 'data').is_dir()
    assert (link.is_symlink() or link.is_junction()) and outside.is_dir()


def test_rewrite_rollback_removes_new_dirs_and_restores_old(tmp_path, monkeypatch):
    target, files, records = nested_package(tmp_path)
    before = tree(target)
    moved = {k: v for k, v in files.items() if k != 'data/old/deep/x.jsonl'} | {'data/new/a/x.jsonl': b'{"a":2}\n'}
    real_replace = finalize.os.replace

    def fail_on_manifest(src, dst):
        if str(dst).endswith('manifest.json'):
            raise OSError('disk full')
        return real_replace(src, dst)
    monkeypatch.setattr(finalize.os, 'replace', fail_on_manifest)
    with pytest.raises(OSError):
        finalize.rewrite_package(target, moved, records={p: 1 for p in moved if p.startswith('data/')}, scope={},
                                 status='finalized', source={}, reason='x', backup_dir=tmp_path / 'backup')
    after = tree(target)
    assert {k: v for k, v in after.items() if k.startswith('data')} == {k: v for k, v in before.items()
                                                                         if k.startswith('data')}
    assert set(after) - set(before) <= {'manifest-history'} and finalize.verify_package(target)['status'] == 'verified'


def test_shell_layers_peel_single_child_dirs_until_files_or_siblings():
    paths = ['data/店铺Y737【skon】/→【您拍的资料在这里】包/【01】/a.pptx', 'data/店铺Y737【skon】/→【您拍的资料在这里】包/【02】/b.docx',
             'originals/seller-ad-backup/店铺Y737【skon】/ad.png', 'originals/seller-ad-backup/店铺Y737【skon】/x/ad.png',
             'provenance.json']
    renames, stripped = finalize.shell_renames(paths)
    assert renames == {paths[0]: 'data/【01】/a.pptx', paths[1]: 'data/【02】/b.docx',
                       paths[2]: 'originals/seller-ad-backup/ad.png', paths[3]: 'originals/seller-ad-backup/x/ad.png'}
    assert [s['layers'] for s in stripped] == [['店铺Y737【skon】', '→【您拍的资料在这里】包'], ['店铺Y737【skon】']]
    assert finalize.shell_layers(['data/a.csv', 'data/sub/b.csv'], 'data/') == []
    assert finalize.shell_layers(['data/a/b.csv', 'data/c/d.csv'], 'data/') == []


def test_write_package_strips_shells_and_records_them_in_provenance(tmp_path):
    prov = {'transformations': 'none', 'gaps': ['店铺/资料/sub/b.txt']}
    files = {'data/店铺/资料/a.txt': b'a', 'data/店铺/资料/sub/b.txt': b'b',
             'provenance.json': json.dumps(prov).encode()}
    res = finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', files, records={}, scope={}, status='finalized',
                                 source={}, native={'data/店铺/资料/a.txt': 'text', 'data/店铺/资料/sub/b.txt': 'text'})
    assert res['status'] == 'verified'
    manifest = json.loads((tmp_path / 'p' / 'manifest.json').read_text(encoding='utf-8'))
    assert [e['path'] for e in manifest['files']] == ['data/a.txt', 'data/sub/b.txt', 'provenance.json']
    out = json.loads((tmp_path / 'p' / 'provenance.json').read_text(encoding='utf-8'))
    assert out['shell_dirs_stripped'] == [{'root': 'data/', 'removed_prefix': 'data/店铺/资料/', 'layers': ['店铺', '资料']}]
    assert 'data/店铺/资料/ -> data/' in out['transformations'] and out['gaps'] == ['sub/b.txt']
    assert finalize.write_package(tmp_path / 'p', 'sd-0123456789ab', files, records={}, scope={}, status='finalized',
                                  source={}, native={'data/店铺/资料/a.txt': 'text',
                                                     'data/店铺/资料/sub/b.txt': 'text'})['status'] == 'unchanged'


def test_strip_package_shells_in_place_by_rename_and_rolls_back(tmp_path, monkeypatch):
    files = {'data/S/S/a.txt': b'a', 'data/S/S/S/b.txt': b'b', 'originals/seller-ad-backup/S/ad.png': b'\x89PNG\r\n\x1a\nx',
             'provenance.json': b'{"transformations": "none"}'}
    target = tmp_path / 'p'
    finalize.write_package(target, 'sd-0123456789ab', files, records={}, scope={}, status='finalized', source={},
                           native={'data/S/S/a.txt': 'text'}, strip_shells=False)
    before = sorted((e['bytes'], e['sha256']) for e in json.loads((target / 'manifest.json').read_bytes())['files']
                    if e['path'] != 'provenance.json')

    real_rmdir = finalize.os.rmdir
    monkeypatch.setattr(finalize.os, 'rmdir', lambda d: (_ for _ in ()).throw(OSError('boom')))
    with pytest.raises(OSError):
        finalize.strip_package_shells(target, reason='test')
    assert (target / 'data/S/S/S/b.txt').read_bytes() == b'b' and not list(target.glob('manifest-history/*'))
    assert finalize.verify_package(target)['status'] == 'verified'
    monkeypatch.setattr(finalize.os, 'rmdir', real_rmdir)

    res = finalize.strip_package_shells(target, reason='test')
    assert res['status'] == 'stripped' and [s['removed_prefix'] for s in res['stripped']] == [
        'data/S/S/', 'originals/seller-ad-backup/S/']
    assert sorted(p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()
                  and 'manifest-history' not in p.parts) == [
        'data/S/b.txt', 'data/a.txt', 'manifest.json', 'originals/seller-ad-backup/ad.png', 'provenance.json']
    manifest = json.loads((target / 'manifest.json').read_bytes())
    assert manifest['manifest_revision'] == 2 and finalize.verify_package(target)['status'] == 'verified'
    assert sorted((e['bytes'], e['sha256']) for e in manifest['files'] if e['path'] != 'provenance.json') == before
    assert finalize.strip_package_shells(target, reason='again')['status'] == 'unchanged'


def test_finalize_in_place_moves_landed_downloads_without_copying(tmp_path):
    pkg = tmp_path / '名称_sd-x1'
    landed = pkg / 'originals' / 'sd-x1' / 'files'
    landed.mkdir(parents=True)
    pdf = b'%PDF-1.4 body'
    (landed / 'a.pdf').write_bytes(pdf)
    (landed / 'page.html').write_bytes(b'<html><body>x</body></html>')
    ino = (landed / 'a.pdf').stat().st_ino
    res = finalize.finalize_in_place(
        pkg, 'sd-x1', move={'data/标准.pdf': landed / 'a.pdf'}, write={'provenance.json': b'{}'},
        native={'data/标准.pdf': 'pdf'}, scope={}, status='finalized', source={})
    assert res['status'] == 'verified'
    assert (pkg / 'data/标准.pdf').stat().st_ino == ino  # renamed, not rewritten
    paths = [e['path'] for e in json.loads((pkg / 'manifest.json').read_text(encoding='utf-8'))['files']]
    assert paths == ['data/标准.pdf', 'originals/sd-x1/files/page.html', 'provenance.json']
    with pytest.raises(ValueError, match='already has a manifest'):
        finalize.finalize_in_place(pkg, 'sd-x1', scope={}, status='finalized', source={})


def test_finalize_in_place_refuses_stray_files(tmp_path):
    pkg = tmp_path / 'n_sd-x2'
    (pkg / 'tmp').mkdir(parents=True)
    (pkg / 'tmp' / 'junk.txt').write_bytes(b'x')
    with pytest.raises(ValueError, match='outside deliverable'):
        finalize.finalize_in_place(pkg, 'sd-x2', write={'provenance.json': b'{}', 'data/a.txt': b'hello'},
                                   native={'data/a.txt': 'text'}, scope={}, status='finalized', source={})


def test_finalize_in_place_trusts_download_manifest_hashes_but_checks_size(tmp_path):
    pkg = tmp_path / 'n_sd-x3'
    (pkg / 'data').mkdir(parents=True)
    body = b'%PDF-1.4 known'
    (pkg / 'data' / 'a.pdf').write_bytes(body)
    sha = finalize.sha256_bytes(body)
    with pytest.raises(ValueError, match='download manifest says'):
        finalize.finalize_in_place(pkg, 'sd-x3', write={'provenance.json': b'{}'}, native={'data/a.pdf': 'pdf'},
                                   known={'data/a.pdf': (sha, len(body) + 1)}, scope={}, status='finalized', source={})
    (pkg / 'manifest.json').unlink(missing_ok=True)
    res = finalize.finalize_in_place(pkg, 'sd-x3', native={'data/a.pdf': 'pdf'}, known={'data/a.pdf': (sha, len(body))},
                                     scope={}, status='finalized', source={})
    assert res['status'] == 'verified' and res['hashed'] == 1  # only provenance.json was hashed
    assert finalize.verify_package(pkg)['status'] == 'verified'


@pytest.mark.skipif(not finalize.shutil.which('7z'), reason='needs 7z')
def test_unpack_encrypted_archives_in_place_and_password_guard(tmp_path):
    src = tmp_path / 'src' / 'Game'
    (src / '.git').mkdir(parents=True)
    (src / 'main.js').write_bytes(b'js')
    (src / '.git' / 'HEAD').write_bytes(b'ref')
    (src / '解压密码.txt').write_bytes(b'inner')
    archive = tmp_path / 'game.7z'
    finalize.subprocess.run(['7z', 'a', '-pPW', '-mhe=on', str(archive), str(src)], check=True, capture_output=True)
    assert finalize.archive_encrypted(archive) and finalize.is_password_note('data/x/解压密码.txt')
    assert not finalize.is_password_note('data/密码技术应用员.pdf')

    files = {'data/a/game.7z': archive.read_bytes(), 'data/a/note.txt': b'n', '说明.md': b'old',
             'provenance.json': b'{"transformations": "none"}'}
    with pytest.raises(ValueError, match='password notes'):
        finalize.write_package(tmp_path / 'x', 'sd-0123456789ab', files | {'data/a/解压密码.txt': b'PW'},
                               records={}, scope={}, status='finalized', source={}, native={'data/a/note.txt': 'text'})
    target = tmp_path / 'p'
    finalize.write_package(target, 'sd-0123456789ab', files, records={}, scope={}, status='finalized', source={},
                           native={'data/a/note.txt': 'text'}, strip_shells=False)
    (target / 'data/a/解压密码.txt').write_bytes(b'PW')
    with pytest.raises(ValueError, match='unlisted'):
        finalize.unpack_encrypted_archives(target, {'data/a/game.7z': 'PW'}, reason='t')
    (target / 'data/a/解压密码.txt').unlink()

    with pytest.raises(ValueError, match='7z failed'):
        finalize.unpack_encrypted_archives(target, {'data/a/game.7z': 'wrong'}, reason='t')
    assert finalize.verify_package(target)['status'] == 'verified' and not (tmp_path / '.unpack-sd-0123456789ab').exists()

    res = finalize.unpack_encrypted_archives(target, {'data/a/game.7z': 'PW'}, reason='t', write={'说明.md': b'new'})
    assert res['status'] == 'unpacked' and res['removed'] == ['data/a/game.7z']
    assert res['unpacked'][0]['extracted_to'] == 'data/a/Game/'
    assert sorted(res['unpacked'][0]['dropped_entries']) == ['Game/.git', 'Game/解压密码.txt']
    assert finalize.verify_package(target)['status'] == 'verified'
    assert (target / 'data/a/Game/main.js').read_bytes() == b'js' and not (target / 'data/a/game.7z').exists()
    assert (target / '说明.md').read_bytes() == b'new'
    prov = json.loads((target / 'provenance.json').read_bytes())
    assert prov['archives_unpacked'][0]['password_protected'] and 'PW' not in json.dumps(prov)
    assert json.loads((target / 'manifest.json').read_bytes())['manifest_revision'] == 2
    assert finalize.password_problems(target, ['data/a/Game/main.js']) == []


def test_unpack_encrypted_archives_nested(tmp_path):
    def seven(archive, src, pw):
        finalize.subprocess.run(['7z', 'a', f'-p{pw}', str(archive), str(src)], check=True, capture_output=True)

    (tmp_path / 'in1' / 'Mahjong').mkdir(parents=True)
    (tmp_path / 'in1' / 'Mahjong' / 'a.js').write_bytes(b'a')
    (tmp_path / 'in2').mkdir()
    (tmp_path / 'in2' / 'b.js').write_bytes(b'b')
    outer = tmp_path / 'Outer'
    (outer / 'qp').mkdir(parents=True)
    seven(outer / 'qp' / 'mj.zip', tmp_path / 'in1' / 'Mahjong', 'inner.cc')
    seven(outer / 'qp' / 'lost.zip', tmp_path / 'in2' / 'b.js', 'nobody')
    (outer / 'qp' / '解压密码=inner.cc.txt').write_bytes(b'')
    seven(tmp_path / 'outer.7z', outer, 'OUT')
    assert finalize.note_passwords(outer / 'qp' / '解压密码=inner.cc.txt') == ['inner.cc']

    target = tmp_path / 'p'
    files = {'data/outer.7z': (tmp_path / 'outer.7z').read_bytes(), 'data/n.txt': b'n', '说明.md': b'old',
             'provenance.json': b'{}'}
    finalize.write_package(target, 'sd-0123456789ab', files, records={}, scope={}, status='finalized', source={},
                           native={'data/n.txt': 'text'}, strip_shells=False)
    res = finalize.unpack_encrypted_archives(target, {'data/outer.7z': 'OUT'}, reason='t',
                                             write={'说明.md': lambda u: str(len(u[0]['nested_unopened'])).encode()})
    assert res['status'] == 'unpacked' and finalize.verify_package(target)['status'] == 'verified'
    assert (target / 'data/Outer/qp/Mahjong/a.js').read_bytes() == b'a'
    assert res['unopened'] == ['evidence/unopened-encrypted/data/Outer/qp/lost.zip']
    assert not (target / 'data/Outer/qp/lost.zip').exists() and not (target / 'data/Outer/qp/mj.zip').exists()
    nested = res['unpacked'][0]['nested_unpacked']
    assert [(n['archive'], n['extracted_to'], n['password_index']) for n in nested] == [
        ('data/Outer/qp/mj.zip', 'data/Outer/qp/Mahjong/', 1)]
    rels = [e['path'] for e in json.loads((target / 'manifest.json').read_bytes())['files']]
    assert finalize.password_problems(target, [r for r in rels if r.startswith('data/')]) == []
    assert (target / '说明.md').read_bytes() == b'1'
