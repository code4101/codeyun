"""DP acceptance against collaboration_server.py's disposable API.

Start that server with --output under the OS temporary directory, then run:
uv run python frontend/tests/projectGraphSaveMerge.browser.py <server.json>
"""
import sys, time, json, base64, io, zipfile
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO.parent / 'xlproject/src'))
import xlproject.loadenv
import requests, msgpack
from DrissionPage import Chromium, ChromiumOptions
from backend.core.devices.dp_browser import resolve_dp_browser_debug_address
from backend.core.project_graph.codec import import_prg
manifest=Path(sys.argv[1]).resolve()
root=manifest.parent
url=json.loads(manifest.read_text())['url']
s=requests.Session();s.trust_env=False; s.headers['Authorization']='Bearer '+s.get(url+'/fixture/sessions').json()['1']
def api(suffix='',method='GET',body=None):
 r=s.request(method,url+'/api/project-graph/files'+suffix,json=body,timeout=15); r.raise_for_status(); return r.json()
def body(a,b):return [{'type':'p','children':[{'text':a}]},{'type':'p','children':[{'text':b}]}]
buf=io.BytesIO()
with zipfile.ZipFile(buf,'w') as z:
 z.writestr('stage.msgpack',msgpack.packb([{'_':'TextNode','uuid':'a','text':'正文合并验收','details':body('甲段','乙段'),'createdAt':1000,'updatedAt':1000}],use_bin_type=True))
 z.writestr('metadata.msgpack',msgpack.packb({'version':'2.7.0'},use_bin_type=True))
rid=api('', 'POST', {'title':'正文合并验收-'+str(time.time_ns()),'content':base64.b64encode(buf.getvalue()).decode()})['id']
browser=Chromium(ChromiumOptions(read_file=False).set_address(resolve_dp_browser_debug_address()).existing_only())
tabs=[]
def wait(check,message):
 end=time.time()+50
 while time.time()<end:
  if check():return
  time.sleep(.15)
 raise AssertionError(message)
def open_tab():
 t=browser.new_tab(url+f'/?doc={rid}'); tabs.append(t)
 wait(lambda:t.run_js('return window.presented===true'), 'editor did not present')
 return t
def edit(t,value):t.run_js("send('details-change',{id:'a',value:JSON.parse(arguments[0])})",json.dumps(value))
def flush(t):
 t.run_js('window.done=false;window.flushGraph().then(()=>window.done=true).catch(e=>window.flushError=String(e))')
 wait(lambda:t.run_js('return window.done||!!window.flushError'), 'save did not finish')
 assert not t.run_js('return window.flushError'),t.run_js('return window.flushError')
def export(t):
 t.run_js('window.exportedBytes=null;window.exportGraph().then(b=>window.exportedBytes=b)')
 wait(lambda:t.run_js('return !!window.exportedBytes'),'export stalled')
 return import_prg(bytes(t.run_js('return window.exportedBytes')))
try:
 one,two=open_tab(),open_tab()
 edit(one,body('甲段修改','乙段'));flush(one)
 edit(two,body('甲段','乙段修改'));flush(two)
 expected=body('甲段修改','乙段修改')
 stored=api('/'+str(rid));assert import_prg(base64.b64decode(stored['content']))['a']['details']==expected
 assert export(two)['a']['details']==expected,'merged body not adopted into live editor'
 # Another edit from the merged canvas must preserve the other page's paragraph.
 edit(two,body('甲段修改','乙段再次修改'));flush(two)
 assert import_prg(base64.b64decode(api('/'+str(rid))['content']))['a']['details']==body('甲段修改','乙段再次修改')
 three,four=open_tab(),open_tab()
 edit(three,body('远端甲段','乙段再次修改'));flush(three)
 edit(four,body('本地甲段','乙段再次修改'))
 four.run_js('window.flushGraph().catch(e=>window.expectedConflict=String(e))')
 wait(lambda:four.run_js('return !!window.expectedConflict'),'expected overlapping conflict')
 assert 'details' in four.run_js('return window.expectedConflict')
 assert export(four)['a']['details']==body('本地甲段','乙段再次修改'),'local draft was lost'
 assert import_prg(base64.b64decode(api('/'+str(rid))['content']))['a']['details']==body('远端甲段','乙段再次修改')
 two.get_screenshot(path=str(root),name='merged.png',full_page=True)
 print(json.dumps({'ok':True,'cases':['two live editors merged separate body paragraphs','canonical body adopted without reload','subsequent edit retained merged content','overlap conflict retained local draft and server content']},ensure_ascii=False))
finally:
 for t in tabs:t.close()
