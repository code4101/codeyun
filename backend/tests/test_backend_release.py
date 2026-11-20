"""Staged publication uses the real supervisor loop with isolated process doubles."""
from types import SimpleNamespace
from pathlib import Path
import os
import pytest
import dev
from scripts.deploy.backend_release_state import ReleaseState,read_status


def test_revisions_pending_failure_recovery_and_startup_race(tmp_path,monkeypatch):
    monkeypatch.setenv('TEMP',str(tmp_path))
    source=tmp_path/'module.py';source.write_text('version=1')
    state=ReleaseState(tmp_path,lambda root:[source])
    state.begin();first=state.observe(100,True)
    assert first['state']=='active'
    source.write_text('version=222')
    changed=state.observe(100,True)
    assert changed['state']=='pending' and changed['pending_files']==['module.py']
    assert changed['confirmed_launch_revision']==first['confirmed_launch_revision']
    state.begin();failed=state.observe(101,False,1)
    assert failed['state']=='failed' and failed['confirmed_launch_revision'] is None
    assert failed['last_healthy_revision']==first['confirmed_launch_revision']
    state.begin();source.write_text('version=33333')
    raced=state.observe(102,True)
    assert raced['state']=='unverified' and raced['confirmed_launch_revision'] is None
    state.begin();assert state.observe(103,True)['state']=='active'
    assert read_status(tmp_path)['stale'] is False


@pytest.mark.parametrize('failure',[None,'exit','unhealthy'])
def test_actual_supervisor_batches_changes_and_preserves_recovery(tmp_path,monkeypatch,failure):
    # No production app, processes, watcher or restart mailbox is touched.
    monkeypatch.setattr(dev,'__file__',str(tmp_path/'dev.py'))
    monkeypatch.setattr(dev.sys,'argv',['dev.py','--backend-reload-mode','staged'])
    source=tmp_path/'sample.py';source.write_text('v=1')
    monkeypatch.setattr(dev,'iter_backend_watch_files',lambda root:[str(source)])
    noop=lambda *a,**kw:None
    closable=SimpleNamespace(close=noop)
    guard=SimpleNamespace(register=noop,close=noop,stop=noop)
    for name in ('log','cleanup_stale_dev_environment','ensure_frontend_deps','cleanup_unmanaged_port_listeners','stop_process'):
        monkeypatch.setattr(dev,name,noop)
    monkeypatch.setattr(dev,'acquire_dev_instance_lock',lambda root:closable)
    monkeypatch.setattr(dev,'create_process_guard',lambda:guard)
    monkeypatch.setattr(dev,'setup_env',lambda root:({},'python','npm'))
    monkeypatch.setattr(dev,'is_console_host_enabled',lambda:False)
    monkeypatch.setattr(dev,'wait_for_tcp_port',lambda *a:True)
    monkeypatch.setattr(dev,'process_tree_pids',lambda proc:set())
    monkeypatch.setattr(dev,'probe_frontend_http',lambda *a:True)
    monkeypatch.setattr(dev,'lingnet_busy_count',lambda:0)
    monkeypatch.setattr(dev,'BACKEND_HEALTH_FAILURE_LIMIT',2)
    tick=[0];starts=[];processes=[];views=[]
    class Process:
        def __init__(self):self.pid=100+len(starts)
        def poll(self):
            return 1 if failure=='exit' and tick[0]==4 and self is processes[0] else None
    def launch(*a,**kw):
        proc=Process();starts.append(source.read_text());processes.append(proc);return proc
    monkeypatch.setattr(dev,'start_backend',launch)
    monkeypatch.setattr(dev,'restart_backend',launch)
    monkeypatch.setattr(dev,'start_frontend',lambda *a:SimpleNamespace(pid=200,poll=lambda:None))
    monkeypatch.setattr(dev,'probe_backend_http',lambda *a:not(failure=='unhealthy' and tick[0] in (3,4)))
    class Watcher:
        strategy='isolated'
        def __init__(self,*a):pass
        def poll(self):
            tick[0]+=1
            if tick[0] in (1,2,3):
                source.write_text('v='+str(tick[0])*3)
                return 'sample changed'
            return None
        def refresh(self):pass
        def close(self):pass
    monkeypatch.setattr(dev,'BackendChangeWatcher',Watcher)
    # One request repeatedly read from disk must cause exactly one publication.
    request={'request_id':'one-batch','requested_at':10**12,'source':'test'}
    monkeypatch.setattr(dev,'read_backend_restart_request',lambda root:request if tick[0]>=6 else None)
    def sleep(seconds):
        views.append(read_status(tmp_path))
        if tick[0]>=9:raise KeyboardInterrupt
    monkeypatch.setattr(dev.time,'sleep',sleep)
    dev.main()
    assert starts[0]=='v=1'
    assert len(starts)==(2 if failure is None else 3)
    assert all(v=='v=333' for v in starts[1:])
    assert views[-1]['state']=='active'
    assert any(v['pending_files']==['sample.py'] for v in views[:3])
    if failure=='unhealthy':
        assert any(v['state']=='unhealthy' for v in views)
        assert views[-1]['last_failure']['reason']=='health_failure_limit'
    if failure=='exit':
        assert views[-1]['last_failure']['exit_code']==1


def test_staged_requires_explicit_publish_even_after_max_wait():
    kwargs=dict(now=10000,first_change_at=0,last_change_at=1,quiet_seconds=60,max_wait_seconds=600,automatic=False)
    assert dev.backend_reload_trigger(**kwargs) is None
    assert dev.backend_reload_trigger(**kwargs,force_requested=True)=='manual force request'


def test_isolated_http_process_serves_old_until_publish_and_reports_failure(tmp_path):
    import subprocess,sys,urllib.request
    source=tmp_path/'version.txt';source.write_text('old')
    state=ReleaseState(tmp_path,lambda root:[source])
    worker='''import sys
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
version=Path(sys.argv[1]).read_bytes()
class Handler(BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(200);self.end_headers();self.wfile.write(version)
 def log_message(self,*a):pass
server=HTTPServer(('127.0.0.1',0),Handler)
print(server.server_port,flush=True)
server.serve_forever()
'''
    processes=[]
    def start():
        state.begin()
        p=subprocess.Popen([sys.executable,'-u','-c',worker,str(source)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        processes.append(p)
        port=int(p.stdout.readline())
        return p,f'http://127.0.0.1:{port}'
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def read(url):
        with opener.open(url,timeout=5) as response:return response.read().decode()
    try:
        first,url=start();assert read(url)=='old';state.observe(first.pid,True)
        for text in ('draft1','draft2','final'):
            source.write_text(text)
            assert state.observe(first.pid,True)['state']=='pending'
            assert read(url)=='old'
            assert dev.backend_reload_trigger(now=10000,first_change_at=0,last_change_at=1,
                quiet_seconds=60,max_wait_seconds=600,automatic=False) is None
        first.terminate();first.wait(timeout=5)
        second,url=start();assert read(url)=='final'
        assert state.observe(second.pid,True)['state']=='active'
        second.terminate();second.wait(timeout=5)
        state.begin()
        failed=subprocess.run([sys.executable,'-c','raise SystemExit(2)'],
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=5)
        assert state.observe(0,False,failed.returncode)['state']=='failed'
        recovered,url=start();assert read(url)=='final'
        assert state.observe(recovered.pid,True)['state']=='active'
    finally:
        for p in processes:
            if p.poll() is None:p.terminate()
            p.wait(timeout=5)
            p.stdout.close();p.stderr.close()


def test_watchdog_recovery_preserves_persisted_staged_policy(tmp_path,monkeypatch):
    from scripts.runtime import codeyun_watchdog
    from types import SimpleNamespace
    monkeypatch.setattr(codeyun_watchdog,'PROJECT_ROOT',tmp_path)
    monkeypatch.delenv(codeyun_watchdog.WATCHDOG_BACKEND_RELOAD_MODE_ENV,raising=False)
    (tmp_path/'.env').write_text('CODEYUN_WATCHDOG_BACKEND_RELOAD_MODE=staged\n')
    captured=[]
    monkeypatch.setattr(codeyun_watchdog,'_resolve_dev_start_command',lambda:['pythonw.exe','dev.py'])
    monkeypatch.setattr(codeyun_watchdog,'popen_service',lambda *a,**kw:captured.append(kw['env']) or SimpleNamespace(pid=123))
    codeyun_watchdog.start_detached_dev(tmp_path/'watch.log',tmp_path/'out.log',tmp_path/'err.log')
    assert captured[-1]['CODEYUN_DEV_BACKEND_RELOAD_MODE']=='staged'
    monkeypatch.setenv(codeyun_watchdog.WATCHDOG_BACKEND_RELOAD_MODE_ENV,'outer')
    codeyun_watchdog.start_detached_dev(tmp_path/'watch.log',tmp_path/'out.log',tmp_path/'err.log')
    assert captured[-1]['CODEYUN_DEV_BACKEND_RELOAD_MODE']=='outer'
