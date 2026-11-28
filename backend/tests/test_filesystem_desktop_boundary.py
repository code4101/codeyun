"""Desktop file adapters: platform launches are always replaced, never real GUI."""
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from backend.core.resources import filesystem_desktop as core
from backend.core.runtime import resource_leases as leases


@pytest.fixture
def target(tmp_path,monkeypatch):
    directory=tmp_path/'input';directory.mkdir();path=directory/'file name.txt';path.write_text('synthetic',encoding='utf-8')
    monkeypatch.setattr(core,'popen_service',lambda *a,**k:pytest.fail('unexpected process'))
    monkeypatch.setattr(core.os,'startfile',lambda *a:pytest.fail('unexpected desktop'),raising=False)
    monkeypatch.setattr(core.webbrowser,'open_new_tab',lambda *a:pytest.fail('unexpected browser'))
    monkeypatch.setattr(core.shutil,'which',lambda *a:None)
    return path


def platform(monkeypatch,name):
    monkeypatch.setattr(core,'sys',SimpleNamespace(platform=name))


@pytest.mark.parametrize('name,expected',[('win32','explorer'),('darwin','open'),('linux','xdg-open')])
def test_file_manager_platform_commands_and_projection(target,monkeypatch,name,expected):
    platform(monkeypatch,name);monkeypatch.setattr(core,'_has_desktop_session',lambda:True)
    monkeypatch.setattr(core.shutil,'which',lambda command:'xdg-open')
    calls=[];monkeypatch.setattr(core,'popen_service',lambda cmd,**kw:calls.append((cmd,kw)))
    result=core.reveal_scoped_entry(absolute_path=str(target))
    assert result['ok'] and result['launched'] and result['supported'] and result['method']==expected
    assert result['target_path']==str(target.resolve()) and result['directory_path']==str(target.parent.resolve())
    command=calls[0][0]
    assert command==(['explorer','/select,',str(target)] if name=='win32' else ['open','-R',str(target)] if name=='darwin' else ['xdg-open',str(target.parent)])
    calls.clear();core.reveal_scoped_entry(absolute_path=str(target.parent))
    assert calls[0][0]==[expected,str(target.parent)]


def test_headless_and_missing_opener_return_unsupported_without_launch(target,monkeypatch):
    platform(monkeypatch,'linux');monkeypatch.setattr(core,'_has_desktop_session',lambda:False)
    assert not core.reveal_scoped_entry(absolute_path=str(target))['supported']
    assert not core.open_scoped_file_in_local_browser(absolute_path=str(target))['supported']
    monkeypatch.setattr(core,'_has_desktop_session',lambda:True)
    assert not core.reveal_scoped_entry(absolute_path=str(target))['supported']


def test_windows_browser_fallback_order_and_recovery(target,monkeypatch):
    platform(monkeypatch,'win32');calls=[]
    monkeypatch.setattr(core.os,'startfile',lambda url:calls.append(('startfile',url)))
    first=core.open_scoped_file_in_local_browser(absolute_path=str(target));assert first['method']=='startfile'
    assert calls==[('startfile',target.as_uri())]
    def failed(*a,**k):raise OSError('synthetic launch failure')
    monkeypatch.setattr(core.os,'startfile',failed)
    monkeypatch.setattr(core,'popen_service',lambda cmd,**kw:calls.append(('process',cmd)))
    assert core.open_scoped_file_in_local_browser(absolute_path=str(target))['method']=='rundll32'
    assert calls[-1][1]==['rundll32.exe','url.dll,FileProtocolHandler',target.as_uri()]
    monkeypatch.setattr(core,'popen_service',failed);monkeypatch.setattr(core.webbrowser,'open_new_tab',lambda url:False)
    result=core.open_scoped_file_in_local_browser(absolute_path=str(target))
    assert not result['ok'] and result['supported'] and result['method']=='webbrowser' and 'synthetic' in result['detail']
    monkeypatch.setattr(core.webbrowser,'open_new_tab',lambda url:True)
    assert core.open_scoped_file_in_local_browser(absolute_path=str(target))['ok']


@pytest.mark.parametrize('name,opener,method',[('darwin',None,'open'),('linux','xdg-open','xdg-open'),('linux',None,'webbrowser')])
def test_browser_platform_dispatch_uses_file_uri(target,monkeypatch,name,opener,method):
    platform(monkeypatch,name);monkeypatch.setattr(core,'_has_desktop_session',lambda:True)
    monkeypatch.setattr(core.shutil,'which',lambda cmd:opener)
    calls=[];monkeypatch.setattr(core,'popen_service',lambda cmd,**kw:calls.append(cmd))
    monkeypatch.setattr(core.webbrowser,'open_new_tab',lambda url:calls.append(url) or True)
    result=core.open_scoped_file_in_local_browser(absolute_path=str(target))
    assert result['method']==method and result['launched']
    assert calls==[target.as_uri() if method=='webbrowser' else [method,target.as_uri()]]


def test_launch_errors_do_not_poison_following_requests(target,monkeypatch):
    platform(monkeypatch,'darwin')
    def fail(*a,**k):raise OSError('synthetic fail')
    monkeypatch.setattr(core,'popen_service',fail)
    result=core.reveal_scoped_entry(absolute_path=str(target));assert not result['ok'] and not result['supported']
    result=core.open_scoped_file_in_local_browser(absolute_path=str(target));assert not result['ok'] and result['supported']
    monkeypatch.setattr(core,'popen_service',lambda *a,**k:None)
    assert core.reveal_scoped_entry(absolute_path=str(target))['ok']


def test_invalid_paths_never_launch(target):
    for fn,path,code in [(core.reveal_scoped_entry,target.parent/'absent',404),(core.open_scoped_file_in_local_browser,target.parent/'absent',404),(core.open_scoped_file_in_local_browser,target.parent,400)]:
        with pytest.raises(HTTPException) as error:fn(absolute_path=str(path))
        assert error.value.status_code==code


def test_lingnet_file_manager_requires_the_desktop_lease(target, tmp_path, monkeypatch):
    monkeypatch.setattr(leases, 'get_settings', lambda: SimpleNamespace(data_dir=tmp_path))
    monkeypatch.delenv(leases.SESSION_TOKEN_ENV, raising=False)
    store = leases.ResourceLeaseStore()
    grant = store.acquire(leases.DESKTOP_GUI_RESOURCE, 'other-desktop-task')
    with pytest.raises(leases.LeaseError, match='resource_busy'):
        core.reveal_local_path(target)
    assert store.release(leases.DESKTOP_GUI_RESOURCE, grant['token'])

    calls = []
    platform(monkeypatch, 'win32')

    def select(path):
        leases.require_held(leases.DESKTOP_GUI_RESOURCE)
        calls.append(path)
        return True

    monkeypatch.setattr(core, '_select_windows_item', select)
    assert core.reveal_local_path(target.resolve())
    with pytest.raises(FileNotFoundError):
        core.reveal_local_path(target.parent / 'removed')
    assert calls == [target.resolve()]
    following = store.acquire(leases.DESKTOP_GUI_RESOURCE, 'following-task')
    assert store.release(leases.DESKTOP_GUI_RESOURCE, following['token'])
