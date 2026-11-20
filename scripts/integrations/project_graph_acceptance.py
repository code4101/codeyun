"""End-to-end acceptance for ProjectGraph collaboration (headless Chromium, no desktop GUI).

Re-run after every ProjectGraph release (backend restarted, plugin rebuilt):
    uv run python scripts/integrations/project_graph_acceptance.py
Exit report: %TEMP%/codeyun/pg-acceptance/report.json, one {"pass": ...} entry per
<mode>-<step> (mode = ordinary | object), plus rollback/deleted. Screenshots alongside.
Needs the local dev stack (uv run dev.py) and Playwright Chromium.

Usage:  uv run python scripts/integrations/project_graph_acceptance.py [--base http://localhost:5173] [--api http://127.0.0.1:8000]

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
(f) object store: selecting never blocks another page's drag; drags send only geometry and an
    agent rename reaches other pages as a text+updatedAt field patch (no whole-object push).
(g) object store: field-level undo/redo of a drag, also after an agent rename; refused after an agent move.
(h) object store: a lost commit plus another page's edit of the same field shows a conflict marker; ↺ keeps theirs.
(i) object store: a closed tab's unsaved edit is adopted by a new tab, saved, and no draft is left.
"""
import argparse, json, sys, time, urllib.error, urllib.request, uuid
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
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

    def raw(self, method: str, path: str, body=None):
        """Any CodeYun API path (e.g. /api/note-docs/{id}) with the same token."""
        root = self.base.split('/api/')[0]
        request = urllib.request.Request(root + path, method=method, headers=self.headers,
                                         data=None if body is None else json.dumps(body).encode())
        return json.loads(urllib.request.urlopen(request, timeout=120).read() or b'null')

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
    # Only the on-screen editor counts: the inline editor stays mounted (0×0) for linked bodies.
    def editable():
        plate = visible_plate(page)
        return plate.locator('[contenteditable="true"]') if plate else None
    count = lambda: (lambda e: e.count() if e else 0)(editable())
    if not wait(lambda: count() > 0, 20): return False
    # The editor remounts once a new document loads: wait until it is present twice in a row.
    stable = 0
    for _ in range(30):
        stable = stable + 1 if count() else 0
        if stable >= 2: break
        pause(0.5)
    pause(1.0)
    for _ in range(5):
        try: editable().first.click(timeout=3000); break
        except Exception: pause(1)
    page.keyboard.type(line, delay=20)
    pause(0.5)
    # The typed line must be visible in the editor itself, else the input never landed.
    plate = visible_plate(page)
    return bool(plate and plate.evaluate(f"document.body.innerText.includes({json.dumps(line)})"))


def visible_plate(page):
    """The plate.html frame actually on screen (non-zero size), or None."""
    for frame in page.frames:
        if 'plate.html' not in frame.url: continue
        try: box = frame.frame_element().bounding_box()
        except Exception: continue
        if box and box['width'] > 0 and box['height'] > 0: return frame
    return None


def step_a_body(api, gid, page, title, mode):
    """Open the body tool for the new (selected) node, type one line: docId and text are saved."""
    line = f'正文-{mode}-{uuid.uuid4().hex[:6]}'
    try:
        if not write_body(page, line):
            page.screenshot(path=str(out_dir() / f'a-body-{mode}.png'))
            return {'pass': False, 'error': 'typed line not in the editor', 'typed_in_editor': False}
    except Exception as error:
        return {'pass': False, 'error': str(error)[:200]}
    node_id = nodes(api, gid)[title]['id']
    doc_id, text = None, False
    def written():
        nonlocal doc_id
        doc_id = doc_id or document_of(api, gid, node_id)
        return bool(doc_id) and line in json.dumps(api.raw('GET', f'/api/note-docs/{doc_id}'), ensure_ascii=False)
    text = wait(written, 30)
    page.screenshot(path=str(out_dir() / f'a-body-{mode}.png'))
    return {'pass': text, 'doc_id': doc_id, 'text_saved': text, 'typed_in_editor': True}


def out_dir():
    return codeyun_temp_root('pg-acceptance')


def document_of(api, gid, node_id):
    """The node's body document id, read from the graph (PRG stage) the server returns."""
    import base64, io, zipfile, msgpack
    content = api('GET', f'/{gid}').get('content')
    if not content: return None
    stage = msgpack.unpackb(zipfile.ZipFile(io.BytesIO(base64.b64decode(content))).read('stage.msgpack'), raw=False)
    node = next((item for item in stage if isinstance(item, dict) and item.get('uuid') == node_id), {})
    block = next((item for item in node.get('details') or [] if isinstance(item, dict) and item.get('id')), None)
    return str(block['id']) if block else None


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
    pause(1.5)  # camera settles after ?node=
    bx, by = center(dragger[1])
    dragger[1].mouse.move(bx, by); dragger[1].mouse.down(); dragger[1].mouse.move(bx + 120, by + 80, steps=12); dragger[1].mouse.up()
    def moved():
        node = node_by_id(api, gid, start['id'])
        return (node.get('x'), node.get('y')) != (start.get('x'), start.get('y')) and node.get('x') is not None
    ok = wait(moved, 20)
    dragger[1].screenshot(path=str(out / f'd-{mode}.png'))
    return {'pass': ok and editing, 'a_editing_body': editing, 'b_moved': ok, 'before': [start.get('x'), start.get('y')]}


def step_patches(api, gid, browser, base, token, out):
    """(f) object store: a selection never blocks a drag; edits travel as field patches only.
    A selects a fresh node; B drags it (no 423, B sends only geometry); an agent rename reaches A
    as a text(+updatedAt) patch. No whole-object edit is pushed for these edits."""
    node = str(uuid.uuid4())
    api.ops(gid, {'op': 'create_node', 'id': node, 'title': 'patch-node', 'x': 900, 'y': 900})
    def forms(frames):
        return [sorted(c['patch']) if 'patch' in c else ['<whole>' if c.get('before') else '<create>']
                for m in (json.loads(f) for f in frames if '"commit"' in f) for c in m.get('changes', []) if c.get('id') == node]
    a = open_page(browser, base, token, gid, node=node); pause(1.5)
    x, y = center(a[1]); a[1].mouse.click(x, y); pause(2.5)
    b = open_page(browser, base, token, gid, node=node); pause(3.5)  # camera settles after ?node=
    try:
        start = node_by_id(api, gid, node); mark_a, mark_b = len(a[2]), len(b[4])
        x, y = center(b[1]); b[1].mouse.move(x, y); b[1].mouse.down(); b[1].mouse.move(x + 120, y + 80, steps=12); b[1].mouse.up()
        moved = wait(lambda: (lambda n: (n['x'], n['y']) != (start['x'], start['y']))(node_by_id(api, gid, node)), 12)
        mark_rename = len(a[2])
        api.ops(gid, {'op': 'update_node', 'id': node, 'patch': {'title': 'patch-renamed'}})
        wait(lambda: any('"commit"' in f for f in a[2][mark_rename:]), 10)
        sent, renamed = forms(b[4][mark_b:]), forms(a[2][mark_rename:])
        errors = [f[:120] for f in b[2] if '"error"' in f]
        b[1].screenshot(path=str(out / 'f-patches.png'))
        drag_only_geometry = bool(sent) and all(set(f) <= {'collisionBox', 'updatedAt'} for f in sent)
        rename_only_text = ['text', 'updatedAt'] in renamed and all(f in (['text', 'updatedAt'], ['collisionBox', 'updatedAt']) for f in renamed)  # the drag echo may land late
        no_whole = not any('<whole>' in f for f in forms(a[2][mark_a:]))
        return {'pass': moved and not errors and drag_only_geometry and rename_only_text and no_whole, 'moved': moved,
                'errors': errors, 'b_sent': sent, 'a_rename': renamed, 'no_whole_push': no_whole}
    finally:
        a[0].close(); b[0].close()


def step_undo(api, gid, browser, base, token, out):
    """(g) object store, field-level undo/redo: a drag undoes and redoes alone; after an agent
    rename (text auto-fit resizes the node) undo still restores the position, keeps the title and
    redoes; after an agent move of the same node undo is refused naming 位置 (one sentence)."""
    node = str(uuid.uuid4())
    api.ops(gid, {'op': 'create_node', 'id': node, 'title': 'undo-node', 'x': 1800, 'y': 1800})
    xy = lambda: (lambda n: (n['x'], n['y']))(node_by_id(api, gid, node))
    a = open_page(browser, base, token, gid, node=node); pause(2)
    page = a[1]; x, y = center(page)
    def drag():
        start = xy(); page.mouse.move(x, y); page.mouse.down(); page.mouse.move(x + 120, y + 80, steps=12); page.mouse.up()
        wait(lambda: xy() != start, 12); pause(1.5)
        return start, xy()
    def key(combo, target):
        page.mouse.click(x + 120, y + 80); pause(0.4); page.keyboard.press(combo); return wait(lambda: xy() == target, 8)
    try:
        start, moved = drag()
        alone = key('Control+z', start) and key('Control+y', moved) and key('Control+z', start)
        start, moved = drag()
        api.ops(gid, {'op': 'update_node', 'id': node, 'patch': {'title': 'undo-node 被 Agent 改名得更长'}}); pause(2)
        rename = key('Control+z', start) and node_by_id(api, gid, node).get('title') == 'undo-node 被 Agent 改名得更长' and key('Control+y', moved)
        api.ops(gid, {'op': 'move_node', 'id': node, 'x': 2999, 'y': 2999}); pause(2)
        page.mouse.click(x + 120, y + 80); pause(0.4); page.keyboard.press('Control+z'); pause(2.5)
        toasts = next(f for f in page.frames if 'embed.html' in f.url).evaluate("[...document.querySelectorAll('[data-sonner-toast]')].map(t => t.innerText)")
        refused = xy() == (2999.0, 2999.0) and any(t.startswith('位置 已被其他人修改') for t in toasts)
        page.screenshot(path=str(out / 'g-undo.png'))
        return {'pass': bool(alone and rename and refused), 'alone': alone, 'after_agent_rename': rename, 'after_agent_move_refused': refused, 'toasts': toasts}
    finally:
        a[0].close()


BLOCK_COMMITS = """(() => { if (window.__blockInstalled) return; window.__blockInstalled = true;
  const send = WebSocket.prototype.send; WebSocket.prototype.send = function (data) {
    if (window.__blockCommits && typeof data === 'string' && data.includes('"type":"commit"')) { window.__dropped = (window.__dropped || 0) + 1; this.close(); return; }
    return send.call(this, data); }; })()"""


def _block(page, on):
    for frame in page.frames:
        try: frame.evaluate(BLOCK_COMMITS + f"; window.__blockCommits = {'true' if on else 'false'}")
        except Exception: pass


def step_conflict(api, gid, browser, base, token, out):
    """(h) object store: A's commit never arrives (socket drops), B moves the same node; after A
    reconnects the node shows a conflict marker (page not blocked); ↺ keeps B's value and clears it."""
    node = str(uuid.uuid4())
    api.ops(gid, {'op': 'create_node', 'id': node, 'title': 'conflict-node', 'x': 2600, 'y': 2600})
    xy = lambda: (lambda n: (n['x'], n['y']))(node_by_id(api, gid, node))
    a = open_page(browser, base, token, gid, node=node); pause(2)
    b = open_page(browser, base, token, gid, node=node); pause(2)
    try:
        x, y = center(a[1]); _block(a[1], True)
        a[1].mouse.move(x, y); a[1].mouse.down(); a[1].mouse.move(x + 150, y, steps=10); a[1].mouse.up(); pause(3)
        start = xy()
        b[1].mouse.move(x, y); b[1].mouse.down(); b[1].mouse.move(x, y + 150, steps=10); b[1].mouse.up()
        b_saved = wait(lambda: xy() != start, 12); b_pos = xy()
        _block(a[1], False); pause(6)
        embed = next(f for f in a[1].frames if 'embed.html' in f.url)
        markers = embed.evaluate("[...document.querySelectorAll('.collaboration-conflict span')].map(e => e.title)")
        a[1].screenshot(path=str(out / 'h-conflict.png'))
        if markers:
            embed.locator('.collaboration-conflict button[title="用服务器的版本"]').first.click(); pause(3)
        left = embed.evaluate("document.querySelectorAll('.collaboration-conflict').length")
        ok = b_saved and bool(markers) and markers[0].startswith('字段 位置') and left == 0 and xy() == b_pos
        return {'pass': bool(ok), 'b_saved': b_saved, 'markers': markers, 'markers_left': left, 'kept_b': xy() == b_pos}
    finally:
        a[0].close(); b[0].close()


def step_draft(api, gid, browser, base, token, out):
    """(i) object store: A's edit never reaches the server and A closes; a new tab of the same
    browser profile adopts A's recovery draft, commits it, and no draft is left behind."""
    node = str(uuid.uuid4())
    api.ops(gid, {'op': 'create_node', 'id': node, 'title': 'draft-node', 'x': 3200, 'y': 3200})
    xy = lambda: (lambda n: (n['x'], n['y']))(node_by_id(api, gid, node))
    a = open_page(browser, base, token, gid, node=node); pause(2)
    try:
        x, y = center(a[1]); start = xy(); _block(a[1], True)
        a[1].mouse.move(x, y); a[1].mouse.down(); a[1].mouse.move(x + 150, y + 60, steps=10); a[1].mouse.up(); pause(3)
        drafted = bool(a[1].evaluate("Object.keys(localStorage).filter(k => k.includes(':draft#') && !k.endsWith('@alive')).length"))
        unsaved = xy() == start
        a[1].close(); PUMP.remove(a[1])
        page = a[0].new_page(); PUMP.append(page)
        page.goto(f'{base}/notes/project-graph?doc={gid}&node={node}')
        page.wait_for_selector('iframe.project-graph-frame:not(.pending)', timeout=60000)
        restored = wait(lambda: xy() != start, 15); pause(3)
        left = page.evaluate("Object.keys(localStorage).filter(k => k.includes(':draft#') && !k.endsWith('@alive'))")
        page.screenshot(path=str(out / 'i-draft.png'))
        return {'pass': bool(drafted and unsaved and restored and not left), 'drafted': drafted, 'unsaved_before': unsaved,
                'restored_and_saved': restored, 'drafts_left': left}
    finally:
        a[0].close()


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
                    # (f) first: the graph still holds a single node, so ?node= centres it under the pointer.
                    try: report['object-f'] = step_patches(api, gid, browser, args.base, token, out)
                    except Exception as error: report['object-f'] = {'pass': False, 'error': str(error)[:300]}
                    try: report['object-g'] = step_undo(api, gid, browser, args.base, token, out)
                    except Exception as error: report['object-g'] = {'pass': False, 'error': str(error)[:300]}
                    try: report['object-h'] = step_conflict(api, gid, browser, args.base, token, out)
                    except Exception as error: report['object-h'] = {'pass': False, 'error': str(error)[:300]}
                    try: report['object-i'] = step_draft(api, gid, browser, args.base, token, out)
                    except Exception as error: report['object-i'] = {'pass': False, 'error': str(error)[:300]}
                title = f'验收-{mode}'
                steps = [('a', lambda: step_a(api, gid, one[1], one[3], title, 0 if mode == 'ordinary' else 160, out, mode))]
                one = open_page(browser, args.base, token, gid); pause(1.5)
                for name, run in steps:
                    try: report[f'{mode}-{name}'] = run()
                    except Exception as error: report[f'{mode}-{name}'] = {'pass': False, 'error': str(error)[:300]}
                one[0].close()
                one = open_page(browser, args.base, token, gid, track=True); two = open_page(browser, args.base, token, gid, track=True); pause(2)
                later = [('b', lambda: step_b(api, gid, [one, two], title, mode == 'object', out, mode))]
                if mode == 'object':
                    later.append(('c', lambda: step_c(api, gid, two, title, out)))
                def run_d():  # ?node= selects and centres a fresh node in both pages.
                    target = str(uuid.uuid4())
                    api.ops(gid, {'op': 'create_node', 'id': target, 'title': f'{title}-d', 'x': -2000, 'y': -2000})
                    pages = [open_page(browser, args.base, token, gid, node=target) for _ in range(2)]; pause(2)
                    try: return step_d(api, gid, pages[0], pages[1], f'{title}-d', out, mode)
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
        # Body documents the run created are test data too: delete each, confirm 404.
        report['documents'] = {}
        try:
            for item in api('GET', f'/{gid}/agent/nodes')['items']:
                doc_id = document_of(api, gid, item['id'])
                if not doc_id: continue
                try: api.raw('DELETE', f'/api/notes/{doc_id}')
                except Exception as error: report['documents'][doc_id] = str(error)[:120]; continue
                try: api.raw('GET', f'/api/note-docs/{doc_id}'); report['documents'][doc_id] = 'STILL ALIVE'
                except Exception as error: report['documents'][doc_id] = '404' if '404' in str(error) else str(error)[:120]
        except Exception as error: report['documents']['error'] = str(error)[:200]
        try: api('DELETE', f'/{gid}')
        except Exception as error: report['delete'] = str(error)[:200]
        try: api('GET', f'/{gid}/head'); report['deleted'] = f'{gid} STILL ALIVE'
        except Exception as error: report['deleted'] = f'{gid} {error}'
        (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
