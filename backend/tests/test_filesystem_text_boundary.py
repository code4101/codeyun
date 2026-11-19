"""Text file read/write compatibility using isolated temporary files."""
from pathlib import Path
import pytest
from fastapi import HTTPException
from backend.core.resources import filesystem_text as core


@pytest.fixture
def dataset(tmp_path):
    path = tmp_path / 'input'
    path.mkdir()
    return path


@pytest.mark.parametrize('encoding,text',[('utf-8','中文\nsecond'),('utf-16','wide text'),('gbk','中文'),('utf-8','')])
def test_create_read_overwrite_with_metadata(dataset,encoding,text):
    target=dataset/'document.txt'
    result=core.write_text_file(absolute_path=str(target),text=text,encoding=encoding)
    assert result['ok'] and result['encoding']==encoding
    assert result['absolute_path']==str(target.resolve())
    assert result['size']==target.stat().st_size
    assert result['modified_at']==int(target.stat().st_mtime*1000)
    read=core.read_text_file(absolute_path=str(target),encoding=encoding)
    assert read['text']==text and read['size']==result['size']
    core.write_text_file(absolute_path=str(target),text='replacement',encoding=encoding)
    assert core.read_text_file(absolute_path=str(target),encoding=encoding)['text']=='replacement'


def test_path_errors_do_not_create_parent_or_change_directory(dataset):
    for target,fn,status in [(dataset/'missing.txt',core.read_text_file,404),(dataset,core.read_text_file,400),(dataset,core.write_text_file,400),(dataset/'missing'/'child.txt',core.write_text_file,404)]:
        with pytest.raises(HTTPException) as error:fn(absolute_path=str(target))
        assert error.value.status_code==status
    assert list(dataset.iterdir())==[]


def test_decode_failure_preserves_data_and_correct_encoding_recovers(dataset):
    target=dataset/'encoded.txt';target.write_bytes('中文'.encode('gbk'));before=target.read_bytes()
    with pytest.raises(HTTPException) as error:core.read_text_file(absolute_path=str(target))
    assert error.value.status_code==400 and 'decode' in error.value.detail
    assert target.read_bytes()==before
    assert core.read_text_file(absolute_path=str(target),encoding='gbk')['text']=='中文'


@pytest.mark.parametrize('operation',['read','write'])
def test_io_failure_retains_original_error_contract_and_recovers(dataset,monkeypatch,operation):
    target=dataset/'document.txt';target.write_text('old',encoding='utf-8')
    method='read_text' if operation=='read' else 'write_text';original=getattr(Path,method)
    def fail(path,*args,**kwargs):
        if path==target:raise PermissionError('synthetic denied')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,method,fail)
    fn=core.read_text_file if operation=='read' else core.write_text_file
    with pytest.raises(HTTPException) as error:fn(absolute_path=str(target))
    assert error.value.status_code==500 and f'Failed to {operation} file' in error.value.detail
    monkeypatch.setattr(Path,method,original)
    assert target.read_text(encoding='utf-8')=='old'
    core.write_text_file(absolute_path=str(target),text='recovered')
    assert core.read_text_file(absolute_path=str(target))['text']=='recovered'


def test_stat_failure_after_write_does_not_claim_transactional_rollback(dataset,monkeypatch):
    target=dataset/'document.txt';target.write_text('old',encoding='utf-8');original=Path.stat
    original_write=Path.write_text;written=[]
    def write(path,*args,**kwargs):
        result=original_write(path,*args,**kwargs)
        if path==target:written.append(True)
        return result
    def stat(path,*args,**kwargs):
        if path==target and written:raise OSError('synthetic stat failure')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'write_text',write);monkeypatch.setattr(Path,'stat',stat)
    with pytest.raises(HTTPException) as error:core.write_text_file(absolute_path=str(target),text='new')
    assert error.value.status_code==500
    monkeypatch.setattr(Path,'stat',original)
    assert target.read_text(encoding='utf-8')=='new'


def test_scoped_path_keeps_identity_and_escape_protection(dataset,monkeypatch):
    from backend.core.resources import filesystem_paths as paths
    monkeypatch.setattr(paths,'resolve_root_path',lambda key:dataset)
    target=dataset/'scoped.txt';result=core.write_text_file('scope','scoped.txt',text='value')
    assert result['root']=='scope' and result['path']=='scoped.txt'
    assert core.read_text_file('scope','scoped.txt')['text']=='value'
    with pytest.raises(HTTPException):core.write_text_file('scope','../escape.txt',text='blocked')
    assert target.read_text(encoding='utf-8')=='value'
