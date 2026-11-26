"""uv run --with playwright python frontend/tests/noteDocumentDraftRecovery.browser.py

Embedded independent document (LinkedDocumentPanel -> NoteDocumentEditor ->
SharedNoteEditor -> PlateEditor) against the running Vite dev server.

- Text inserted with Input.insertText and followed by an IMMEDIATE reload is
  recovered from the editor's local draft (page-hide keepalive is answered 503
  and never applied), saved back to the same document with the full Plate tree.
- The frame's synchronous snapshot contract (window.codeyunPlateSnapshot) only
  answers its own session and never a read-only load.

Isolated: own headless browser context, fake document IDs, every /api request
served by an in-test fixture; no user documents, tokens or tabs are touched.
"""
import asyncio
import sys
import json
import re
import urllib.request
from urllib.parse import urlparse

from playwright.async_api import async_playwright

BASE = 'http://localhost:5173'
DOC = '990000000001'
PHRASE = '刷新前最后一句必须恢复'


def plate(text):
    return json.dumps({'schema': 'codeyun.plate', 'version': 1, 'value': [
        {'type': 'h1', 'children': [{'text': '富文本标题', 'bold': True}]},
        {'type': 'codeyun-collapse', 'title': '折叠标题', 'collapsed': False,
         'children': [{'type': 'p', 'children': [{'text': '折叠内容'}]}]},
        {'type': 'p', 'children': [{'text': text}]}]}, ensure_ascii=False)


def dependency(path, name):
    source = urllib.request.urlopen(f'{BASE}{path}').read().decode()
    return re.search(r'"([^" ]*/deps/' + name + r'\.js[^" ]*)"', source).group(1)


PAGE = '''<div id="app" style="height:900px;display:flex"></div><script type="module">
import {createApp,h,ref} from 'VUE'; import {createPinia} from 'PINIA'; import {routerKey} from 'ROUTER';
import Panel from '/src/plugins/modules/project-graph/LinkedDocumentPanel.vue';
const reading = ref(new URLSearchParams(location.search).has('read'));
const graphReadonly = new URLSearchParams(location.search).has('graph-readonly');
window.panel = ref(); window.errors = [];
const app = createApp({setup: () => () => h(Panel, {ref: window.panel, documentId: 'DOC', reading: reading.value, readonly: graphReadonly})});
app.use(createPinia()); app.provide(routerKey, {resolve: path => ({href: path})});
app.config.errorHandler = e => window.errors.push(String(e)); app.mount('#app');
</script>'''

# Page hide keepalive goes through fetch(); record it but never apply it, so a
# passing reload can only come from the local draft. No live update socket.
INIT = '''(() => {
  const realFetch = window.fetch;
  window.fetch = (url, init) => String(url).includes('/api/note-docs/')
    ? (localStorage.setItem('test:keepalive', String(init?.body || '')), Promise.resolve(new Response('{}', {status: 503})))
    : realFetch(url, init);
  window.WebSocket = class { constructor() { this.readyState = 1; } close() { this.readyState = 3; } send() {} };
})()'''


async def main():
    bridge = '/src/standard/notes/components/mountNoteSheetGrid.ts'
    html = (PAGE.replace('VUE', dependency(bridge, 'vue')).replace('PINIA', dependency(bridge, 'pinia'))
            .replace('ROUTER', dependency(bridge, 'vue-router')).replace('DOC', DOC))
    now = 1_800_000_000
    doc = {'id': int(DOC), 'numeric_id': int(DOC), 'title': '草稿恢复验收', 'format_type': 'plate', 'content': plate('初始正文'),
           'version': 1, 'user_id': 1, 'weight': 0, 'private_level': 0, 'created_at': now, 'updated_at': now, 'start_at': now,
           'note_form': 'document', 'note_categories': [], 'primary_category': None, 'custom_fields': [], 'history': [],
           'can_edit': True, 'access': {'role': 'editor', 'capabilities': {'can_read': True, 'can_edit_content': True, 'can_manage_access': False}}}
    writes = []
    allowed = True

    async def api(route):
        request = route.request
        if request.url.split('?')[0].endswith(f'/api/note-docs/{DOC}'):
            if not allowed:
                return await route.fulfill(status=403, json={'detail': 'permission revoked'})
            if request.method == 'PUT':
                update = json.loads(request.post_data)
                if update.get('expected_fields', {}).get('content', doc['content']) != doc['content']:
                    return await route.fulfill(status=409, json={'detail': {'message': 'conflict', 'conflicting_fields': ['content']}})
                doc.update({k: v for k, v in update.items() if k not in {'base_version', 'expected_fields', 'mutation_id', 'client_instance_id'}})
                doc['version'] += 1
                writes.append(doc['content'])
            return await route.fulfill(json=doc)
        await route.fulfill(json=[])  # Anything else stays inside the fixture.

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            context = await browser.new_context()
            await context.add_init_script(INIT)
            page = await context.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            await page.route('**/__note-doc-draft-test*', lambda r: r.fulfill(content_type='text/html', body=html))
            # Only backend paths; Vite modules such as /src/api/notes.ts load normally.
            await page.route(lambda url: urlparse(url).path.startswith('/api/'), api)
            body = page.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')

            await page.goto(f'{BASE}/__note-doc-draft-test')
            await body.wait_for(timeout=45000)
            await body.get_by_text('初始正文').click()
            await page.keyboard.insert_text(PHRASE)  # CDP Input.insertText ...
            await page.reload()                     # ... and reload with no wait at all.

            await body.wait_for(timeout=45000)
            await page.frame_locator('iframe[title="Plate 正文编辑器"]').get_by_text(PHRASE).wait_for(timeout=20000)
            for _ in range(60):
                if any(PHRASE in content for content in writes):
                    break
                await page.wait_for_timeout(250)
            saved = json.loads(doc['content'])['value']
            assert any(PHRASE in content for content in writes), f'recovered draft not saved: {writes}'
            assert [block['type'] for block in saved[:2]] == ['h1', 'codeyun-collapse'], saved
            assert saved[0]['children'][0].get('bold') is True and saved[1]['title'] == '折叠标题', saved
            assert await page.evaluate("localStorage.getItem('test:keepalive')"), 'page hide keepalive was not attempted'
            print(f'PASS immediate reload recovered "{PHRASE}" with full Plate tree ({len(writes)} save(s))', flush=True)

            snapshot = '''wrong => { const frame = document.querySelector('iframe[title="Plate 正文编辑器"]');
              const session = new URL(frame.src).searchParams.get('session');
              const read = frame.contentWindow.codeyunPlateSnapshot;
              return {own: read(session), wrong: read(wrong), empty: read('')}; }'''
            result = await page.evaluate(snapshot, 'not-this-session')
            assert result['wrong'] is None and result['empty'] is None, result
            assert result['own'] and isinstance(result['own']['value'], list) and isinstance(result['own']['loadId'], int), result
            assert PHRASE in json.dumps(result['own']['value'], ensure_ascii=False)
            print('PASS snapshot answers only its own session', flush=True)

            before = len(writes)
            await page.goto(f'{BASE}/__note-doc-draft-test?read')
            await page.frame_locator('iframe[title="Plate 正文编辑器"]').get_by_text(PHRASE).wait_for(timeout=45000)
            result = await page.evaluate(snapshot, 'not-this-session')
            assert result['own'] is None, f'read-only load must not yield a snapshot: {result}'
            await page.reload()
            await page.frame_locator('iframe[title="Plate 正文编辑器"]').get_by_text(PHRASE).wait_for(timeout=45000)
            await page.wait_for_timeout(1500)
            assert len(writes) == before, f'read-only page wrote: {writes[before:]}'
            print('PASS read-only load yields no snapshot and no writes', flush=True)

            await page.goto(f'{BASE}/__note-doc-draft-test?graph-readonly')
            await page.frame_locator('iframe[title="Plate 正文编辑器"]').get_by_text(PHRASE).wait_for(timeout=45000)
            assert (await page.evaluate(snapshot, 'not-this-session'))['own'] is None
            assert len(writes) == before
            print('PASS graph read-only mode overrides the document editor role', flush=True)

            allowed = False
            await page.reload()
            await page.get_by_text('文档不存在或你没有读取权限。', exact=False).wait_for(timeout=20000)
            assert await page.locator('iframe[title="Plate 正文编辑器"]').count() == 0
            assert len(writes) == before
            print('PASS a revoked document does not mount its prior body', flush=True)
            assert not errors and not await page.evaluate('window.errors'), errors
        finally:
            await browser.close()


sys.stdout.reconfigure(encoding="utf-8")
asyncio.run(main())
