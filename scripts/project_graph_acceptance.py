"""End-to-end acceptance for ProjectGraph collaboration (headless Chromium, no desktop GUI).

Re-run after every ProjectGraph release (backend restarted, plugin rebuilt):
    uv run python scripts/project_graph_acceptance.py
Exit report: %TEMP%/codeyun/pg-acceptance/report.json, one {"pass": ...} entry per
<mode>-<step> (mode = ordinary | object), plus rollback/deleted. Screenshots alongside.
Needs the local dev stack (uv run dev.py) and Playwright Chromium.

Usage:  uv run python scripts/project_graph_acceptance.py [--base http://localhost:5173] [--api http://127.0.0.1:8000]

Creates a temporary graph through the public API and runs, on the ordinary PRG graph
a, b, d, then migrates it to the object store and runs a, b, c, d, then rolls back and
deletes it (and checks the delete with a 404). Only the temporary graph is touched.
Authentication: a short-lived (1 h) token for the local owner account, kept in memory
only (authorized by the user for this script). Screenshots and report.json go to
%TEMP%/codeyun/pg-acceptance.

(a) double-click blank canvas and type at once: saved, file tree not reloaded, camera stable.
(b) another editor renames / moves / adds a linked node: both open pages receive it.
(c) object store: the collaboration socket is closed; reconnect replays operations only.
(d) page A is editing the node's text while page B drags the same node: the move is saved.
"""
import argparse, json, sys, time, urllib.error, urllib.request, uuid
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.core.temp_paths import codeyun_temp_root  # noqa: E402

OWNER_GRAPH = 823759660277147  # Only its owner id is read, never its content.
SOCKET_TRACKER = ("window.__sockets = []; const Native = window.WebSocket; "
                  "window.WebSocket = class extends Native { constructor(...a) { super(...a); window.__sockets.push(this) } }")


def owner_token() -> str:
    from sqlmodel import Session
    from backend.core.access.auth import create_user_access_token
    from backend.db import engine
    from backend.models import GraphResource, User
    with Session(engine) as session:
        user = session.get(User, session.get(GraphResource, OWNER_GRAPH).owner_id)
        return create_user_access_token(user, expires_delta=timedelta(hours=1))


class Api:
    def __init__(self, base: str, token: str):
        self.base, self.headers = base.rstrip('/') + '/api/project-graph/files', {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'}

    def __call__(self, method: str, path: str = '', body=None):
        request = urllib.request.Request(self.base + path, method=method, headers=self.headers,
                                         data=None if body is None else json.dumps(body).encode())
        try:
            return json.loads(urllib.request.urlopen(request, timeout=120).read() or b'null')
        except urllib.error.HTTPError as error:  # Keep the provider's reason in the report.
            raise RuntimeError(f'{method} {path} -> {error.code} {error.read().decode("utf-8", "replace")[:300]}') from None

    def ops(self, gid, *ops):
        return self('POST', f'/{gid}/ops', {'ops': list(ops), 'opId': uuid.uuid4().hex})


def open_page(browser, base, token, gid, track=False, node=''):
    context = browser.new_context(viewport={'width': 1400, 'height': 900}, color_scheme='dark')
    if track: context.add_init_script(SOCKET_TRACKER)
    page = context.new_page()
    frames, requests, sent = [], [], []
    def socket(ws):
        ws.on('framereceived', lambda payload: frames.append(payload if isinstance(payload, str) else ''))
        ws.on('framesent', lambda payload: sent.append(payload if isinstance(payload, str) else ''))
    page.on('websocket', socket)
    page.on('request', lambda r: requests.append(r.url))
    page.goto(base + '/'); page.evaluate(f"localStorage.setItem('token', {token!r})")
    page.goto(f'{base}/notes/project-graph?doc={gid}' + (f'&node={node}' if node else ''))
    page.wait_for_selector('iframe.project-graph-frame:not(.pending)', timeout=60000)
    PUMP.append(page)
    return context, page, frames, requests, sent


PUMP = []  # Live pages: Playwright's sync API only delivers events while it is called.


def pause(seconds):
    for page in reversed(PUMP):
        try:
            if not page.is_closed(): return page.wait_for_timeout(seconds * 1000)
        except Exception:
            pass
    time.sleep(seconds)


def wait(check, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if check(): return True
        pause(0.25)
    return False


def center(page):
    box = page.locator('iframe.project-graph-frame').bounding_box()
    return box['x'] + box['width'] / 2, box['y'] + box['height'] / 2


def nodes(api, gid):
    return {n['title']: n for n in api('GET', f'/{gid}/agent/nodes')['items']}


def node_by_id(api, gid, node_id):
    """Includes x/y (the /agent/nodes listing does not)."""
    return next((n for n in api('GET', f'/{gid}/agent/graph')['nodes'] if n['id'] == node_id), {})


def view_state(page):
    """Camera persistence the canvas keeps in localStorage (same origin as the frame)."""
    return page.evaluate("Object.fromEntries(Object.entries(localStorage).filter(([k]) => k.startsWith('codeyun.pg') && !k.endsWith(':draft')))")


def step_a(api, gid, page, requests, title, offset, out, mode):
    x, y = center(page); mark = len(requests)
    page.mouse.dblclick(x, y + offset); pause(0.6)
    page.keyboard.type(title, delay=30); page.keyboard.press('Escape')
    saved = wait(lambda: title in nodes(api, gid), 20)
    before = view_state(page); pause(1.5); after = view_state(page)
    reloads = [u for u in requests[mark:] if u.split('?')[0].rstrip('/').endswith('/api/project-graph/files')]
    body = step_a_body(api, gid, page, title, mode)
    page.screenshot(path=str(out / f'a-{mode}.png'))
    return {'pass': saved and not reloads and before == after and body['pass'], 'body': body, 'saved': saved, 'file_tree_reloads': len(reloads), 'camera_stable': before == after}


def write_body(page, line):
    """Body tool → edit mode → type into the plate.html editor frame. False if it never became editable."""
    if not page.locator('.node-details').count():
        page.locator('[title="正文"], [aria-label="正文"]').first.click(timeout=5000); pause(1.5)
    mode = page.locator('button.details-mode')
    if not wait(lambda: mode.count() > 0, 10): return False
    if mode.get_attribute('aria-pressed') != 'true': mode.click()
    wait(lambda: any('plate.html' in f.url for f in page.frames), 15)
    plate = next((f for f in page.frames if 'plate.html' in f.url), None)
    if not plate: return False
    editable = plate.locator('[contenteditable="true"]')
    if not wait(lambda: editable.count() > 0, 15): return False
    pause(1.5)  # The editor remounts once a new document loads: retry on a detached node.
    for _ in range(5):
        try: editable.first.click(timeout=3000); break
        except Exception: pause(1)
    page.keyboard.type(line, delay=20)
    return True


def step_a_body(api, gid, page, title, mode):
    """Open the body tool for the new (selected) node, type one line: docId and text are saved."""
    line = f'正文-{mode}-{uuid.uuid4().hex[:6]}'
    try:
        if not write_body(page, line): return {'pass': False, 'error': 'body editor never became editable'}
    except Exception as error:
        return {'pass': False, 'error': str(error)[:200]}
    node_id = nodes(api, gid)[title]['id']
    text = wait(lambda: line in api('GET', f'/{gid}/agent/nodes/{node_id}').get('text', ''), 20)
    doc_id = None
    try:  # Ordinary graph: the PRG node carries the document reference.
        import base64, io, zipfile, msgpack
        entry = api('GET', f'/{gid}')
        if entry.get('content'):
            stage = msgpack.unpackb(zipfile.ZipFile(io.BytesIO(base64.b64decode(entry['content']))).read('stage.msgpack'), raw=False)
            doc_id = next((item.get('details') for item in stage if isinstance(item, dict) and item.get('uuid') == node_id), None)
    except Exception as error:
        doc_id = f'unreadable: {error}'[:120]
    return {'pass': text, 'text_saved': text, 'details_ref': doc_id if not isinstance(doc_id, list) else 'inline'}


def step_b(api, gid, pages, title, collaborative, out, mode):
    node = nodes(api, gid)[title]; result = {}
    placed = node_by_id(api, gid, node['id']); x, y = placed['x'], placed['y']
    extra = str(uuid.uuid4())
    try:
      for name, op in [('title', {'op': 'update_node', 'id': node['id'], 'patch': {'title': title + '-改'}}),
                     ('move', {'op': 'move_node', 'id': node['id'], 'x': x + 40, 'y': y + 40}),
                     ('edge', {'op': 'create_node', 'id': extra, 'title': f'连线目标-{mode}', 'parentId': node['id'], 'x': x + 400, 'y': y})]:
        marks = [(len(p[2]), len(p[3])) for p in pages]
        api.ops(gid, op)
        if collaborative:
            ok = all(wait(lambda p=p, m=m: any('"commit"' in f for f in p[2][m[0]:])) for p, m in zip(pages, marks))
        else:  # Ordinary graph: the head pull fetches the new revision.
            ok = all(wait(lambda p=p, m=m: any(f'/files/{gid}' in r and '/head' not in r for r in p[3][m[1]:]), 20) for p, m in zip(pages, marks))
        result[name] = ok
      pages[0][1].screenshot(path=str(out / f'b-{mode}.png'))
    finally:
        api.ops(gid, {'op': 'update_node', 'id': node['id'], 'patch': {'title': title}}, {'op': 'move_node', 'id': node['id'], 'x': x, 'y': y})
        if node_by_id(api, gid, extra):
            api.ops(gid, {'op': 'delete_node', 'id': extra})
    return {'pass': all(result.values()), **result}


def step_c(api, gid, page_set, title, out):
    context, page, frames, requests, sent = page_set
    node = nodes(api, gid)[title]
    try:
      closed = sum(frame.evaluate("(window.__sockets || []).filter(s => s.url.includes('/collaboration/socket')).map(s => (s.close(), 1)).length") for frame in page.frames)
      mark_f, mark_r, mark_s = len(frames), len(requests), len(sent)
      api.ops(gid, {'op': 'update_node', 'id': node['id'], 'patch': {'title': title + '-离线'}})
      rejoined = wait(lambda: any('"joined"' in f for f in frames[mark_f:]) or any('/ops?since=' in r for r in requests[mark_r:]), 30)
      snapshot = any('"joined"' in f and '"objects"' in f for f in frames[mark_f:]) or any(r.split('?')[0].endswith(f'/files/{gid}') for r in requests[mark_r:])
      page.screenshot(path=str(out / 'c-object.png'))
    finally:
        api.ops(gid, {'op': 'update_node', 'id': node['id'], 'patch': {'title': title}})
    auth = [json.loads(f) for f in sent[mark_s:] if '"auth"' in f]
    joined = [json.loads(f) for f in frames[mark_f:] if '"joined"' in f]
    since = bool(auth) and all('since' in a for a in auth)
    resumed = bool(joined) and all(j.get('resumed') for j in joined)
    return {'pass': bool(closed and rejoined and not snapshot and since and resumed), 'sockets_closed': closed, 'rejoined': rejoined,
            'full_snapshot': snapshot, 'auth_since': since, 'joined_resumed': resumed}


def step_d(api, gid, editor, dragger, title, out, mode):
    start = node_by_id(api, gid, nodes(api, gid)[title]['id'])
    editing = write_body(editor[1], f'正文-{mode}-拖动中')  # A writes the body; nothing is clicked on A's canvas.
    pause(1.5)  # B's ?node= camera move settles.
    bx, by = center(dragger[1])
    dragger[1].mouse.move(bx, by); dragger[1].mouse.down(); dragger[1].mouse.move(bx + 120, by + 80, steps=12); dragger[1].mouse.up()
    def moved():
        node = node_by_id(api, gid, start['id'])
        return (node.get('x'), node.get('y')) != (start.get('x'), start.get('y')) and node.get('x') is not None
    ok = wait(moved, 20)
    dragger[1].screenshot(path=str(out / f'd-{mode}.png'))
    return {'pass': ok and editing, 'a_editing_body': editing, 'b_moved': ok, 'before': [start.get('x'), start.get('y')]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--base', default='http://localhost:5173')
    parser.add_argument('--api', default='http://127.0.0.1:8000')
    args = parser.parse_args()
    out = codeyun_temp_root('pg-acceptance'); out.mkdir(parents=True, exist_ok=True)
    token = owner_token(); api = Api(args.api, token)
    report = {}
    gid = api('POST', '', {'title': f'acceptance-{int(time.time())}', 'parentId': 0})['id']
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for mode in ('ordinary', 'object'):
                if mode == 'object':
                    api('POST', f'/{gid}/collaboration', {'expectedRevision': api('GET', f'/{gid}/head')['revision']})
                title = f'验收-{mode}'
                steps = [('a', lambda: step_a(api, gid, one[1], one[3], title, 0 if mode == 'ordinary' else 160, out, mode))]
                one = open_page(browser, args.base, token, gid); pause(1.5)
                for name, run in steps:
                    try: report[f'{mode}-{name}'] = run()
                    except Exception as error: report[f'{mode}-{name}'] = {'pass': False, 'error': str(error)[:300]}
                one[0].close()
                one = open_page(browser, args.base, token, gid, track=True); two = open_page(browser, args.base, token, gid, track=True); pause(2)
                later = [('b', lambda: step_b(api, gid, [one, two], title, mode == 'object', out, mode))]
                if mode == 'object': later.append(('c', lambda: step_c(api, gid, two, title, out)))
                def run_d():  # ?node= selects and centres the node in both pages.
                    target = nodes(api, gid)[title]['id']
                    pages = [open_page(browser, args.base, token, gid, node=target) for _ in range(2)]; pause(2)
                    try: return step_d(api, gid, pages[0], pages[1], title, out, mode)
                    finally:
                        for page in pages: page[0].close()
                later.append(('d', run_d))
                for name, run in later:
                    try: report[f'{mode}-{name}'] = run()
                    except Exception as error: report[f'{mode}-{name}'] = {'pass': False, 'error': str(error)[:300]}
                one[0].close(); two[0].close()
            browser.close()
    finally:
        try: api('DELETE', f'/{gid}/collaboration'); report['rollback'] = True
        except Exception as error: report['rollback'] = str(error)[:200]
        try: api('DELETE', f'/{gid}')
        except Exception as error: report['delete'] = str(error)[:200]
        try: api('GET', f'/{gid}/head'); report['deleted'] = f'{gid} STILL ALIVE'
        except Exception as error: report['deleted'] = f'{gid} {error}'
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
