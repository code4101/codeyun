from contextlib import contextmanager
from types import SimpleNamespace
import pytest
from backend.core.baidu_netdisk import web_directories as w

@pytest.mark.parametrize('source,target', [('/','/dest'),('/a','/a/b'),('/a','/a'),('/p/a','/p')])
def test_move_refuses_invalid_destination(source,target):
    with pytest.raises(ValueError): w.move_directory(source,target,'123')

@pytest.mark.parametrize('source_id,target_id,expected', [('123','456','target_exists'),('456',None,'id_mismatch'),(None,'123','already_moved')])
def test_move_preflight_never_opens_mutation_ui(monkeypatch,source_id,target_id,expected):
    @contextmanager
    def context(): yield SimpleNamespace(main_tab=lambda: object())
    def listing(path,**kw):
        ident=target_id if path=='/dest' else source_id
        return {'status':'listed','entries':[{'id':ident,'name':'a','is_dir':True}] if ident else []}
    from backend.core.baidu_netdisk import listing as provider
    monkeypatch.setattr(provider,'list_directory',listing)
    assert w.move_directory('/source/a','/dest','123',context=context)['status']==expected

