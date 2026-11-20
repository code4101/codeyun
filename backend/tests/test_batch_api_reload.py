"""Joint acceptance of stateless adapters; never invokes live jobs, GUI or bots."""
import ast
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core.access import auth, feature_access_guard
from backend.core.services.local_api_reload import LocalApiReload, LocalApiReloadMiddleware
from backend.core.services.reload_policy import LOCAL_APIS
from backend.db import get_session

CASES = [
 ('admin_downloads','GET','/catalog',{}),
 ('admin_feature_access','GET','/registry',{}),
 ('proxy_traffic_audit','GET','/summary',{}),
 ('local_jobs','GET','/types',{}),
 ('desktop_windows','GET','',{}),
 ('resources','GET','',{}),
 ('hardware_temperature','GET','',{}),
 ('web_outline','POST','/read',{'json':{'url':'https://example.com'}}),
 ('notes_preparation','GET','',{}),
 ('mystia','GET','/catalog',{}),
 ('guigubahuang','GET','/guide',{}),
 ('volcano_princess','GET','/audio/meta',{}),
 ('project_graph_runtime','GET','/latest',{}),
 ('common_sites','GET','/logo',{'params':{'site_url':'https://example.com'}}),
 ('wechat_bots','GET','',{}),
]


STATIC_APIS = {name: importlib.import_module('backend.api.'+name) for name, *_ in CASES}

def patch_provider(monkeypatch, module, name, value):
    provider=importlib.import_module(module)
    monkeypatch.setattr(provider,name,lambda *a,**kw:value)


def mark_handler(source, name, version):
    tree=ast.parse(source)
    # Keep the real handler, dependencies and response body; mark its response.
    tree.body.insert(next((i for i,n in enumerate(tree.body) if not isinstance(n,(ast.ImportFrom,ast.Import)) and not isinstance(n,ast.Expr)),0),
        ast.ImportFrom(module='fastapi',names=[ast.alias(name='Response',asname='ReloadTestResponse')],level=0))
    fn=next(n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name)
    response_name=next((arg.arg for arg in fn.args.args if isinstance(arg.annotation,ast.Name) and arg.annotation.id=='Response'),None)
    if response_name is None:
        response_name='reload_response'
        fn.args.kwonlyargs.append(ast.arg(arg=response_name,annotation=ast.Name(id='ReloadTestResponse',ctx=ast.Load())))
        fn.args.kw_defaults.append(None)
    fn.body.insert(1 if ast.get_docstring(fn) else 0,ast.parse(f"{response_name}.headers['X-Reload-Version'] = '{version}'").body[0])
    if name=='get_common_site_logo':
        for node in ast.walk(tree):
            if isinstance(node,ast.Dict) and any(isinstance(k,ast.Constant) and k.value=='Cache-Control' for k in node.keys):
                node.keys.append(ast.Constant('X-Reload-Version'));node.values.append(ast.Constant(version))
    return ast.unparse(ast.fix_missing_locations(tree))


@pytest.fixture
def make_host(tmp_path,monkeypatch):
    actor=SimpleNamespace(id=7,is_active=True,is_superuser=True)
    monkeypatch.setattr(feature_access_guard,'is_feature_access_allowed',lambda *a,**kw:True)
    patch_provider(monkeypatch,'backend.core.resources.admin_downloads','list_download_bundles',[])
    patch_provider(monkeypatch,'backend.core.access.feature_access','load_feature_access_registry',object())
    patch_provider(monkeypatch,'backend.core.access.feature_access','serialize_feature_access_registry',{'items':[]})
    patch_provider(monkeypatch,'backend.core.runtime.proxy_traffic_audit','summarize_proxy_traffic',{'items':[]})
    patch_provider(monkeypatch,'backend.core.jobs.local_runtime','list_local_job_specs',[])
    patch_provider(monkeypatch,'backend.core.devices.window_projection','list_projection_windows',[])
    patch_provider(monkeypatch,'backend.core.resources.catalog','list_owned_resources',[])
    patch_provider(monkeypatch,'backend.core.hardware_temperature','get_temperature_snapshot',{'items':[]})
    patch_provider(monkeypatch,'backend.core.web_content.reading','read_webpage_article',
                   {'url':'https://example.com','final_url':'https://example.com','title':'test','format':'text','content':'article'})
    preparation=importlib.import_module('backend.core.notes.preparation')
    monkeypatch.setattr(preparation,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path))
    monkeypatch.setattr(preparation.PreparationStore,'overview',lambda self:{'packets':[]})
    patch_provider(monkeypatch,'backend.core.mystia.catalog','load_mystia_catalog',{'stats':{}})
    patch_provider(monkeypatch,'backend.core.guigubahuang','load_guigubahuang_guide',{'guide':[]})
    patch_provider(monkeypatch,'backend.core.volcano_princess.catalog','load_audio_catalog',{'summary':{}})
    bridge=importlib.import_module('backend.core.project_graph.runtime_bridge')
    monkeypatch.setattr(bridge.runtime_snapshot_store,'latest',lambda:{'snapshot':None})
    bots=importlib.import_module('backend.core.messaging.wechat_bot_overview')
    for name,value in [('default_rows',[]),('edit_options',{}),('load_group_settings',{}),('load_group_order',[])]:
        monkeypatch.setattr(bots,name,lambda *a,_value=value,**kw:_value)
    monkeypatch.setattr(bots,'default_root',lambda:tmp_path)
    hosts=[]
    def make(name):
        spec=next(s for s in LOCAL_APIS if Path(s.source).stem == name)
        static_module=STATIC_APIS[name]
        if name=='admin_downloads':
            monkeypatch.setattr(auth,'get_current_user_from_token',lambda *a,**kw:actor)
        if name=='common_sites':
            # Only a temporary cache is written; no network traffic.
            import requests
            from backend.core import settings
            monkeypatch.setattr(settings,'get_settings',lambda:SimpleNamespace(data_dir=tmp_path))
            monkeypatch.setattr(requests,'get',lambda *a,**kw:SimpleNamespace(
                content=b'image',headers={'Content-Type':'image/png'},raise_for_status=lambda:None))
        source=tmp_path/spec.source;source.parent.mkdir(parents=True,exist_ok=True)
        original=(Path(__file__).resolve().parents[2]/spec.source).read_text(encoding='utf-8')
        source.write_text(original,encoding='utf-8')
        lifecycle=[]
        @asynccontextmanager
        async def lifespan(app):
            lifecycle.append('start');yield;lifecycle.append('stop')
        app=FastAPI(lifespan=lifespan)
        for dep in [auth.get_current_user_from_token,auth.get_optional_current_user_from_token]:
            app.dependency_overrides[dep]=lambda:actor
        app.dependency_overrides[auth.verify_api_token]=lambda:None
        app.dependency_overrides[auth.oauth2_scheme_optional]=lambda:'test'
        app.dependency_overrides[get_session]=lambda:None
        module=LocalApiReload(app,tmp_path,spec)
        app.add_middleware(LocalApiReloadMiddleware,modules=[module])
        client=TestClient(app,client=('127.0.0.1',123));client.__enter__()
        hosts.append((client,lifecycle))
        return SimpleNamespace(app=app,client=client,spec=spec,source=source,original=original,
                               module=module,actor=actor,lifecycle=lifecycle,static=static_module)
    yield make
    for client,lifecycle in hosts:
        client.__exit__(None,None,None)
        assert lifecycle==['start','stop']


@pytest.mark.parametrize('name,method,path,kwargs',CASES)
def test_real_handler_new_code_failed_candidate_and_recovery(make_host,name,method,path,kwargs):
    h=make_host(name)
    route=next(r for r in h.static.router.routes if r.path==path and method in r.methods)
    url=h.spec.prefix+path
    baseline=h.app.openapi()
    r=h.client.request(method,url,**kwargs);assert r.status_code==200,r.text
    h.source.write_text(mark_handler(h.original,route.endpoint.__name__,'v2'),encoding='utf-8')
    r=h.client.request(method,url,**kwargs);assert r.status_code==200,r.text
    assert r.headers['X-Reload-Version']=='v2'
    assert h.module.describe()['state']=='active'
    assert h.app.openapi()==baseline
    h.source.write_text('invalid python !!!',encoding='utf-8')
    r=h.client.request(method,url,**kwargs);assert r.status_code==200
    assert h.module.describe()['state']=='rejected'
    assert r.headers['X-Reload-Version']=='v2'
    h.source.write_text(h.original+'\n# recovered\n',encoding='utf-8')
    assert h.client.request(method,url,**kwargs).status_code==200
    assert h.module.describe()['state']=='active' and h.lifecycle==['start']


@pytest.mark.parametrize('name,path,payload,provider,function',[
 ('local_jobs','/runs',{'job_type':'sample','payload':{}},'backend.core.jobs.local_runtime','submit_local_job'),
 ('desktop_windows','/input',{'window_id':'window','token':'token','action':'click'},'backend.core.devices.window_projection','projection_input'),
 ('wechat_bots','/row',{'field':'nickname','value':'new'},'backend.core.messaging.wechat_bot_overview','update_entry'),
])
def test_inflight_commands_are_not_replayed(make_host,monkeypatch,name,path,payload,provider,function):
    shared=importlib.import_module(provider);entered,release=threading.Event(),threading.Event();calls=[]
    def command(*a,**kw):
        calls.append((a,kw));entered.set();assert release.wait(10);return {'accepted':True}
    monkeypatch.setattr(shared,function,command)
    if name=='local_jobs':
        monkeypatch.setattr(shared,'get_local_job_spec',lambda *a:SimpleNamespace(user_submittable=True))
        monkeypatch.setattr(shared,'serialize_local_job_run',lambda run:run)
    h=make_host(name)
    method='PATCH' if name=='wechat_bots' else 'POST'
    with ThreadPoolExecutor() as pool:
        request=pool.submit(h.client.request,method,h.spec.prefix+path,json=payload)
        try:
            assert entered.wait(5)
            h.source.write_text(h.original+'\n# next generation\n',encoding='utf-8')
            h.module.refresh()
            assert h.module.describe()['state']=='active'
        finally:release.set()
        assert request.result().json()=={'accepted':True}
    assert len(calls)==1 and h.lifecycle==['start']


def test_window_contract_is_shared_without_api_dependency():
    from backend.api.routes.codex.codex_sessions import ProjectionInput
    from backend.core.devices.window_contracts import WindowInput
    assert issubclass(ProjectionInput,WindowInput)


@pytest.mark.parametrize('name,path,status',[
    ('admin_downloads','/catalog',403),('admin_feature_access','/registry',400),
    ('desktop_windows','',403),('wechat_bots','',403),
])
def test_privilege_checks_survive_replacement(make_host,name,path,status):
    h=make_host(name)
    h.source.write_text(h.original+'\n# new authorization generation\n',encoding='utf-8')
    h.actor.is_superuser=False
    assert h.client.get(h.spec.prefix+path).status_code==status
    assert h.module.describe()['state']=='active'


def test_runtime_bridge_still_rejects_remote_clients(make_host):
    h=make_host('project_graph_runtime')
    h.source.write_text(h.original+'\n# new bridge generation\n',encoding='utf-8')
    remote=TestClient(h.app,client=('203.0.113.1',1234))
    assert remote.get(h.spec.prefix+'/latest').status_code==403


def test_whole_app_has_exactly_one_owner_per_batch_route():
    from backend.app import app
    for name,*_ in CASES:
        spec=next(s for s in LOCAL_APIS if Path(s.source).stem == name)
        for route in STATIC_APIS[name].router.routes:
            for method in route.methods:
                matches=[r for r in app.routes if getattr(r,'path',None)==spec.prefix+route.path
                         and method in getattr(r,'methods',set())]
                assert len(matches)==1,(name,route.path,method,len(matches))
