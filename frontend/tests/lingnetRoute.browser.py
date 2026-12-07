"""Verify host navigation and account teardown with simulated Lingnet APIs."""
import asyncio
import os
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/lingnet'
PERMISSION = 'cluster.lingnet'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountLingnetPanels(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')
VUE_RUNTIME = re.compile(r'/assets/(?:vue-runtime|vue-router|pinia)-[^/]+\.js(?:\?|$)')
ADMIN = '/api/lingnet/admin/'


async def attach(page, *, allowed=True, pause=None, skill_gate=None, collection=None, superuser=False):
    calls, chunks = [], []
    await page.add_init_script("localStorage.setItem('token', 'lingnet-navigation-fixture')")
    page.on('request', lambda request: chunks.append(request.url) if BRIDGE.search(request.url) else None)

    if pause is not None:
        async def hold(route):
            await pause.wait()
            await route.continue_()
        await page.route(BRIDGE, hold)

    async def mock(route):
        path = urlsplit(route.request.url).path
        if path == '/api/access/context':
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'lingnet-fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 71, 'is_superuser': superuser},
                'effective_keys': [PERMISSION] if allowed else [],
                'flat_items': {PERMISSION: {'visible': allowed, 'effective_value': allowed}},
            })
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'lingnet-fixture', 'user_id': 71})
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 71, 'username': 'lingnet-fixture', 'is_superuser': superuser})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path.startswith(ADMIN):
            calls.append((path.removeprefix(ADMIN), route.request.method))
            if path == ADMIN + 'skills' and skill_gate is not None:
                await skill_gate.wait()
            if collection is not None and await collection(route):
                return
            mocked = {
                'code-sync': {'available': False},
                'sessions': {'web': [], 'terminal': [], 'auto': [], 'folders': [], 'terminal_label': '终端'},
                'sessions/history': {'items': [], 'has_more': False},
                'combos': {'apps': [], 'editable': False, 'source': '模拟宿主', 'cli': 'lingnet', 'errors': [],
                           'harnesses': [], 'resources': [], 'models': [], 'families': [], 'shown_families': [],
                           'all_families': [], 'family_models': {}, 'served': {}, 'harness_families': {},
                           'defaults': {}, 'tries': {}, 'layout': {}, 'routes': {}, 'options': {}},
                'collection/counts': {'favorite': 1, 'comment': 0, 'tags': []},
                'collection': {'total': 1, 'items': [{'kind': 'favorite', 'id': 'evidence', 'ai': 'codex',
                    'session_id': 'linked-fixture', 'message_id': 'item', 'role': 'assistant', 'updated_at': 1,
                    'snapshot': {'text': '模拟收藏'}}]},
            }
            return await route.fulfill(json=mocked.get(path.removeprefix(ADMIN), []))
        return await route.fulfill(status=404, json={})

    await page.route(API, mock)
    await page.route_web_socket(API, lambda _: None)
    return calls, chunks


async def expect_frame_hash(page, hash, timeout=10_000):
    await page.wait_for_function("""hash => {
      const frame = document.querySelector('iframe[title="灵网二代"]');
      return frame?.contentDocument?.readyState === 'complete' && frame.contentWindow.location.hash === hash;
    }""", arg=hash, timeout=timeout)


async def check_unsent_legacy_draft(browser, width):
    from base64 import b64decode
    from email.parser import BytesParser
    from email.policy import default
    from json import loads

    dist = Path(__file__).resolve().parents[3] / 'lingnet2' / 'dist'
    original = 'unstaged-browser-draft'
    imported = 'legacy-browser-' + original
    prior = f'#sessions/codex/new/{original}'
    old_url = BASE + PATH + '?lingnet=legacy' + prior
    resumed = f'#sessions/codex/draft/{imported}'
    content_key = f'lingnet:chat:codex:draft:new/{original}'
    drafts_key = 'lingnet:session-drafts:/api'
    file_key = content_key.replace(':draft:', ':draft-files:')
    original_text = '旧草稿的原始正文'
    title = '旧草稿自定义名'
    original_png = b64decode('iVBORw0KGgoAAAANSUhEUgAAABQAAAAUCAIAAAAC64paAAAAGklEQVR4nGNw6bhANmIY1TyqeVTzqOaB1QwAc1eD3ydiKd0AAAAASUVORK5CYII=')
    page = await browser.new_page(viewport={'width': width, 'height': 900}, has_touch=width < 500, is_mobile=width < 500)
    try:
        await attach(page)
        await page.add_init_script(f"""(() => {{
          if (localStorage.getItem('unsent-draft-fixture-ready')) return;
          localStorage.setItem('unsent-draft-fixture-ready', 'yes');
          localStorage.setItem('{drafts_key}', JSON.stringify([{{ ai: 'codex', id: '{original}', folder: 'work', name: '{title}',
            parent: {{ ai: 'codex', id: 'draft-parent' }} }}]));
          localStorage.setItem('{content_key}', '{original_text}');
          localStorage.setItem('{file_key}', JSON.stringify([{{ path: 'attached-image', name: '旧草稿图片.png', size: {len(original_png)},
            media_type: 'image/png', kind: 'image' }}]));
        }})()""")
        await page.route('**/api/lingnet-host/release', lambda route: route.fulfill(
            json={'mode': 'primary', 'revision': 'unsent-fixture', 'acceptingHandoff': True}))
        file_ready = False
        edit_during_download = None
        fetched = []
        submitted = []
        first_messages = {}
        accepted = set()
        original_owner = '71'
        archive_can_reopen = False
        archive = {'ai': 'codex', 'id': 'archived-composer', 'folder': 'old-archive', 'name': '原归档会话', 'updated': 1, 'archived': True}
        view = {'mode': 'native', 'viewer': {'id': '72', 'name': '测试账号'}, 'harnesses': ['codex'],
                'sessions': [{'ai': 'codex', 'id': 'draft-parent', 'folder': 'work', 'name': '原父会话', 'updated': 1}],
                'folders': [{'id': 'work', 'name': '旧草稿分组', 'writable': False, 'harness': 'codex', 'color': '#3b6088'}]}

        async def attachment(route):
            nonlocal edit_during_download
            assert route.request.headers['authorization'] == 'Bearer lingnet-navigation-fixture'
            assert parse_qs(urlsplit(route.request.url).query) == {'path': ['attached-image']}
            fetched.append(file_ready)
            if edit_during_download:
                await page.evaluate("([key, text]) => localStorage.setItem(key, text)", edit_during_download)
                edit_during_download = None
            if file_ready:
                return await route.fulfill(body=original_png, content_type='image/png')
            await route.fulfill(status=404)

        async def runtime(route):
            name = urlsplit(route.request.url).path.removeprefix('/api/lingnet2/')
            if name == 'api/host-session':
                return await route.fulfill(status=204)
            if name == 'api/overview':
                return await route.fulfill(json=view)
            if name == 'api/submissions':
                if first_messages:
                    request = route.request
                    header = ('Content-Type: ' + request.headers['content-type'] + '\r\n\r\n').encode()
                    form = BytesParser(policy=default).parsebytes(header + request.post_data_buffer)
                    payload = loads(next(part for part in form.iter_parts() if part.get_param('name', header='content-disposition') == 'payload')
                                    .get_payload(decode=True))
                    request_id = payload['id']
                    if request_id in first_messages:
                        assert payload['text'] == first_messages[request_id]
                        assert payload['target']['draft']['id'] == 'legacy-draft-' + request_id
                        submitted.append(request_id)
                        accepted.add(request_id)
                        return await route.abort('connectionreset')
                submitted.append('unexpected')
                return await route.fulfill(status=409)
            receipt = re.fullmatch(r'api/legacy-browser-drafts/codex/(legacy-draft-([\w-]+))/([\w-]+)', name)
            if receipt and receipt[2] == receipt[3] and receipt[3] in first_messages:
                session = {'ai': 'codex', 'id': receipt[1]} if receipt[3] in accepted else None
                return await route.fulfill(json={'session': session})
            if name.startswith('api/sessions/codex/'):
                row = next((row for row in view['sessions'] if name == 'api/sessions/codex/' + row['id']), None)
                if name == 'api/sessions/codex/' + archive['id']:
                    row = archive
                if row:
                    if route.request.method == 'HEAD':
                        return await route.fulfill(status=204, headers={'X-LingNet-Session-Probe': '1'})
                    return await route.fulfill(json={'session': row, 'messages': [], 'queue': [], 'turn': None, 'memos': [], 'excerpts': [],
                                                     'canReopenArchive': row is archive and archive_can_reopen})
            if not name.startswith('api/') and (not name or name == 'host-preview.js' or re.fullmatch(r'assets/[\w.-]+', name)):
                if urlsplit(BASE).hostname not in ('127.0.0.1', 'localhost'):
                    return await route.continue_()
                return await route.fulfill(path=dist / (name or 'index.html'))
            await route.fallback()

        await page.route('**/api/lingnet2/**', runtime)
        await page.route('**/api/lingnet/admin/chat/uploads/file?*', attachment)
        await page.goto(old_url, wait_until='domcontentloaded')
        resume = page.get_by_role('button', name='在二代继续编辑', exact=True)
        await resume.click(timeout=30_000)
        await expect(page.get_by_text('当前账号无法接续旧草稿', exact=True)).to_be_visible()
        assert fetched == []
        view['viewer']['id'] = original_owner
        await resume.click()
        await expect(page.get_by_text('原分组或父会话当前不可编辑', exact=True)).to_be_visible()
        assert fetched == []
        view['folders'][0]['writable'] = True
        await resume.click()
        await expect(page.get_by_text('旧草稿附件暂不可用：旧草稿图片.png', exact=True)).to_be_visible()
        await expect(page).to_have_url(old_url)
        file_ready = True
        await resume.click()
        await expect(page).to_have_url(BASE + PATH + resumed)
        frame = page.get_by_title('灵网二代', exact=True).content_frame
        composer = frame.get_by_role('textbox', name='消息', exact=True)
        await expect(frame.get_by_role('heading', name=title, exact=True)).to_be_visible()
        await expect(composer).to_have_value(original_text)
        await frame.get_by_role('button', name='查看原图', exact=True).click()
        picture = frame.get_by_role('dialog', name='草稿原图').get_by_role('img')
        await expect(picture).to_be_visible()
        assert await picture.evaluate('(image) => image.decode().then(() => image.naturalWidth)') == 20
        await frame.get_by_role('button', name='关闭原图', exact=True).click()
        await composer.fill('在二代接着写')
        await page.reload(wait_until='domcontentloaded')
        await expect(composer).to_have_value('在二代接着写')
        legacy = page.get_by_role('link', name='旧版会话', exact=True)
        await expect(legacy).to_have_attribute('href', PATH + '?lingnet=legacy' + prior)
        await legacy.click()
        await expect(page).to_have_url(old_url)
        await resume.click()
        await expect(page).to_have_url(BASE + PATH + resumed)
        await expect(composer).to_have_value('在二代接着写')
        assert await page.evaluate('(key) => localStorage.getItem(key)', content_key) == original_text
        assert await page.evaluate('(key) => JSON.parse(localStorage.getItem(key))[0].path', file_key) == 'attached-image'
        assert await page.evaluate("""() => JSON.parse(localStorage.getItem('lingnet2:session-drafts:native/71/'))[0].parent""") == {
            'ai': 'codex', 'id': 'draft-parent',
        }
        assert fetched == [False, True] and submitted == []

        fresh, existing, racing = 'fresh-composer', 'existing-composer', 'racing-composer'
        ids = [fresh, existing, racing]
        view['sessions'].extend({'ai': 'codex', 'id': key, 'folder': 'work', 'name': '会话 ' + key, 'updated': 1} for key in ids)
        await page.evaluate("""([keys, size]) => {
          for (const id of keys) {
            localStorage.setItem('lingnet:chat:codex:draft:' + id, '原会话旧正文');
            localStorage.setItem('lingnet:chat:codex:draft-files:' + id, JSON.stringify([
              { path: 'attached-image', name: '旧草稿图片.png', size, media_type: 'image/png', kind: 'image' },
            ]));
          }
        }""", [ids, len(original_png)])
        old = lambda key: BASE + PATH + '?lingnet=legacy#sessions/codex/' + key
        native = lambda key: BASE + PATH + '#sessions/codex/' + key
        await page.goto(old(fresh), wait_until='domcontentloaded')
        view['folders'][0]['writable'] = False
        await resume.click()
        await expect(page.get_by_text('原会话当前不可编辑', exact=True)).to_be_visible()
        assert fetched == [False, True]
        view['folders'][0]['writable'] = True
        await resume.click()
        await expect(page).to_have_url(native(fresh))
        await expect(composer).to_have_value('原会话旧正文')
        await expect(frame.get_by_role('list', name='草稿附件').get_by_role('img', name='旧草稿图片.png')).to_be_visible()

        await page.goto(native(existing), wait_until='domcontentloaded')
        await composer.fill('二代已有正文')
        await frame.locator('.composer-area input[type=file]:not([accept])').set_input_files(
            {'name': '二代附原件.txt', 'mimeType': 'text/plain', 'buffer': b'two'})
        draft_files = frame.get_by_role('list', name='草稿附件')
        await expect(draft_files.get_by_text('二代附原件.txt', exact=True)).to_be_visible()
        await page.goto(old(existing), wait_until='domcontentloaded')
        await resume.click()
        await expect(page.get_by_text('二代已有草稿。合并会把旧正文加到末尾，并保留两边的附件。')).to_be_visible()
        assert fetched == [False, True, True]
        await page.get_by_role('button', name='只打开二代草稿').click()
        await expect(page).to_have_url(native(existing))
        await expect(composer).to_have_value('二代已有正文')
        await expect(draft_files.get_by_text('二代附原件.txt', exact=True)).to_be_visible()
        await expect(draft_files.get_by_role('img')).to_have_count(0)
        await page.goto(old(existing), wait_until='domcontentloaded')
        await resume.click()
        merge = page.get_by_role('button', name='合并并打开', exact=True)
        await merge.click()
        await expect(page).to_have_url(native(existing))
        await expect(composer).to_have_value('二代已有正文\n\n原会话旧正文')
        await expect(draft_files.get_by_text('二代附原件.txt', exact=True)).to_be_visible()
        await expect(draft_files.get_by_role('img', name='旧草稿图片.png')).to_have_count(1)
        await page.goto(old(existing), wait_until='domcontentloaded')
        await resume.click()
        await expect(page).to_have_url(native(existing))
        await expect(composer).to_have_value('二代已有正文\n\n原会话旧正文')
        await expect(draft_files.get_by_role('img', name='旧草稿图片.png')).to_have_count(1)
        assert fetched == [False, True, True, True]

        edit_during_download = [f'lingnet2:draft:native/71/codex/{racing}', '下载期间在二代输入']
        await page.goto(old(racing), wait_until='domcontentloaded')
        await resume.click()
        await expect(merge).to_be_visible()
        await expect(page).to_have_url(old(racing))
        await merge.click()
        await expect(page).to_have_url(native(racing))
        await expect(composer).to_have_value('下载期间在二代输入\n\n原会话旧正文')
        await page.reload(wait_until='domcontentloaded')
        await expect(composer).to_have_value('下载期间在二代输入\n\n原会话旧正文')
        assert await page.evaluate('(id) => localStorage.getItem("lingnet:chat:codex:draft:" + id)', racing) == '原会话旧正文'
        assert fetched == [False, True, True, True, True, True] and submitted == []

        await page.evaluate('(id) => localStorage.setItem("lingnet:chat:codex:draft:" + id, "归档输入草稿")', archive['id'])
        await page.goto(old(archive['id']), wait_until='domcontentloaded')
        await resume.click()
        await expect(page.get_by_text('原会话当前不可编辑', exact=True)).to_be_visible()
        archive_can_reopen = True
        await resume.click()
        await expect(page).to_have_url(native(archive['id']))
        await expect(composer).to_have_value('归档输入草稿')
        assert fetched == [False, True, True, True, True, True] and submitted == []

        async def opening(request_id, following, first_text='发出的首条消息'):
            original_id = 'old-' + request_id
            destination = 'legacy-draft-' + request_id
            first_messages[request_id] = first_text
            view['sessions'].append({'ai': 'codex', 'id': destination, 'folder': 'work', 'name': '交接后会话', 'updated': 1})
            await page.evaluate("""([id, draftId, nextText, firstText, size]) => {
              localStorage.setItem('lingnet:chat:codex:draft:new/' + draftId, nextText);
              localStorage.setItem('lingnet:chat:codex:draft-files:new/' + draftId, JSON.stringify([
                { path: 'attached-image', name: '旧草稿图片.png', size, media_type: 'image/png', kind: 'image' },
              ]));
              localStorage.setItem('lingnet:local-outbox', JSON.stringify([{
                id, ai: 'codex', owner: '71', draft_id: draftId, draft_folder: 'work', thread_id: id, session_id: null,
                text: firstText, attachments: [], steer: false, options: {}, created_at: 1,
              }]));
            }""", [request_id, original_id, following, first_text, len(original_png)])
            origin = BASE + PATH + '#sessions/codex/new/' + original_id
            await page.goto(origin, wait_until='domcontentloaded')
            return origin, destination

        original_url, restored = await opening('automatic-follow-up', '等首条回执时写的下一条')
        await expect(page).to_have_url(native(restored), timeout=30_000)
        await expect(composer).to_have_value('等首条回执时写的下一条')
        await expect(draft_files.get_by_role('img', name='旧草稿图片.png')).to_have_count(1)
        assert await page.evaluate("""() => localStorage.getItem('lingnet:chat:codex:draft:new/old-automatic-follow-up')""") == '等首条回执时写的下一条'
        await page.goto(original_url, wait_until='domcontentloaded')
        await expect(page).to_have_url(native(restored))
        await expect(composer).to_have_value('等首条回执时写的下一条')
        assert submitted == ['automatic-follow-up']

        conflict_id = 'conflicting-follow-up'
        await page.evaluate('(id) => localStorage.setItem("lingnet2:draft:native/71/codex/legacy-draft-" + id, "二代现存草稿")', conflict_id)
        conflict_url, conflicted = await opening(conflict_id, '旧页等待合并的下一条')
        await expect(merge).to_be_visible(timeout=30_000)
        await expect(page).to_have_url(conflict_url)
        await page.get_by_role('button', name='只打开二代草稿').click()
        await expect(page).to_have_url(native(conflicted))
        await expect(composer).to_have_value('二代现存草稿')
        await page.get_by_role('button', name='恢复旧页草稿', exact=True).click()
        await merge.click()
        await expect(composer).to_have_value('二代现存草稿\n\n旧页等待合并的下一条')
        await expect(draft_files.get_by_role('img', name='旧草稿图片.png')).to_have_count(1)
        await expect(page.get_by_role('button', name='恢复旧页草稿', exact=True)).to_have_count(0)

        stale_url, stale = await opening('stale-follow-up', '可能是尚未清理的首条消息',
                                        '可能是尚未清理的首条消息\n\n【本条偏好】\n分析探讨')
        await expect(page.get_by_role('button', name='只打开二代会话', exact=True)).to_be_visible(timeout=30_000)
        await expect(page).to_have_url(stale_url)
        await page.get_by_role('button', name='只打开二代会话', exact=True).click()
        await expect(page).to_have_url(native(stale))
        await expect(composer).to_have_value('')
        await expect(page.get_by_role('button', name='恢复旧页草稿', exact=True)).to_be_visible()
        assert submitted == ['automatic-follow-up', conflict_id, 'stale-follow-up']
        assert fetched == [False, True, True, True, True, True, True, True]

        earlier = 'earlier-handoff'
        view['sessions'].append({'ai': 'codex', 'id': earlier, 'folder': 'work', 'name': '此前接续的会话', 'updated': 1})
        await page.evaluate("""id => {
          const key = 'lingnet:handoff-drafts:71';
          const aliases = JSON.parse(localStorage.getItem(key));
          aliases['codex/old-previous'] = id;
          localStorage.setItem(key, JSON.stringify(aliases));
          localStorage.setItem('lingnet:chat:codex:draft:new/old-previous', '此前交接留在旧页的草稿');
        }""", earlier)
        await page.goto(native(earlier), wait_until='domcontentloaded')
        await page.get_by_role('button', name='恢复旧页草稿', exact=True).click()
        await expect(composer).to_have_value('此前交接留在旧页的草稿')
        await expect(page.get_by_role('button', name='恢复旧页草稿', exact=True)).to_have_count(0)
        assert submitted == ['automatic-follow-up', conflict_id, 'stale-follow-up']
    finally:
        await page.close()


async def check_host_bridge_retry(browser, width):
    page = await browser.new_page(viewport={'width': width, 'height': 900})
    bridge_urls = []
    try:
        await attach(page)
        await page.route('**/api/lingnet-host/release', lambda route: route.fulfill(json={'mode': 'primary'}))
        await page.route('**/api/lingnet2/api/sessions/codex/current', lambda route: route.fulfill(
            status=204, headers={'X-LingNet-Session-Probe': '1'}))

        async def load_bridge(route):
            bridge_urls.append(route.request.url)
            if len(bridge_urls) == 1:
                return await route.fulfill(status=503)
            await route.fulfill(content_type='text/javascript', body="""
              export const createHostPreview = publish => ({
                update: async () => publish('/__lingnet2_fixture_frame', ''),
                dispose: async () => {},
              })
            """)

        await page.route(re.compile(r'/api/lingnet2/host-preview\.js(?:\?|$)'), load_bridge)
        await page.route('**/__lingnet2_fixture_frame', lambda route: route.fulfill(
            content_type='text/html', body='<main>灵网已恢复</main>'))
        address = BASE + PATH + '#sessions/codex/current'
        await page.goto(address, wait_until='commit')
        frame = page.get_by_title('灵网二代', exact=True)
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/current')
        await expect(frame.content_frame.get_by_text('灵网已恢复')).to_be_visible()
        await expect(page).to_have_url(address)
        assert len(bridge_urls) == 2 and bridge_urls[0] != bridge_urls[1]
    finally:
        await page.close()


async def check_primary_handoff(browser, width=1280):
    page = await browser.new_page(viewport={'width': width, 'height': 900})
    entered, finish = asyncio.Event(), asyncio.Event()
    next_entered, next_ready = asyncio.Event(), asyncio.Event()
    return_entered, return_ready = asyncio.Event(), asyncio.Event()
    checked = []
    runtime = []
    frame_loads = []
    release = {'mode': 'primary'}
    release_down = False
    retry_probes = 0
    try:
        _calls, legacy = await attach(page)
        page.on('request', lambda request: runtime.append(request.url) if VUE_RUNTIME.search(request.url) else None)
        async def read_release(route):
            if release_down:
                return await route.fulfill(status=503)
            return await route.fulfill(json=release)
        await page.route('**/api/lingnet-host/release', read_release)
        await page.route(re.compile(r'/api/lingnet2/host-preview\.js(?:\?|$)'), lambda route: route.fulfill(
            content_type='text/javascript', body="""
            export const createHostPreview = (publish, hash) => ({
              update: async () => publish('/__lingnet2_fixture_frame' + hash, ''),
              dispose: async () => {},
            })
            """))
        async def load_frame(route):
            frame_loads.append(route.request.url)
            await route.fulfill(content_type='text/html', body="""
          <input aria-label="待发草稿"><output></output>
          <script>window.addEventListener('message', event => {
            if (event.data?.type === 'lingnet2:reconnect') document.querySelector('output').textContent = '已重连'
          })</script>
        """)
        await page.route('**/__lingnet2_fixture_frame', load_frame)

        async def session(route):
            nonlocal retry_probes
            path = urlsplit(route.request.url).path
            method = route.request.method
            assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
            checked.append((path.rsplit('/', 1)[-1], method))
            probe = {'X-LingNet-Session-Probe': '1'}
            if path.endswith('/retired'):
                entered.set()
                await finish.wait()
                return await route.fulfill(status=404, headers=probe)
            if path.endswith('/next'):
                next_entered.set()
                await next_ready.wait()
                if method == 'HEAD':
                    return await route.fulfill(status=404)
            if path.endswith('/next-conversation'):
                return_entered.set()
                await return_ready.wait()
            if path.endswith('/retry') and method == 'HEAD':
                retry_probes += 1
                if retry_probes == 1:
                    return await route.fulfill(status=503, headers=probe)
            if method == 'HEAD':
                return await route.fulfill(status=204, headers=probe)
            return await route.fulfill(json={'session_id': path.rsplit('/', 1)[-1]})

        await page.route('**/api/lingnet2/api/sessions/codex/*', session)
        await page.goto(BASE + PATH + '#sessions/codex/current', wait_until='commit')
        frame = page.get_by_title('灵网二代', exact=True)
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/current')
        assert not legacy and not runtime
        content = frame.content_frame
        await content.get_by_role('textbox', name='待发草稿').fill('切换时保留的草稿')
        release['revision'] = '1234567890abcdef'
        await expect(content.locator('output')).to_have_text('已重连', timeout=12_000)
        await expect(content.get_by_role('textbox', name='待发草稿')).to_have_value('切换时保留的草稿')
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/current')

        await page.evaluate("location.hash = '#sessions/codex/retired'")
        await asyncio.wait_for(entered.wait(), timeout=15)
        await expect(page.get_by_role('status').filter(has_text='正在连接灵网')).to_be_visible()
        await expect(frame).to_have_count(0)
        assert not legacy and not runtime
        finish.set()
        await expect(page.get_by_role('navigation', name='灵网主导航')).to_be_visible()
        await page.wait_for_function("() => Boolean(document.querySelector('.lingnet-panels')?.firstElementChild)")
        assert legacy
        await page.evaluate("location.hash = '#sessions/codex/next'")
        await asyncio.wait_for(next_entered.wait(), timeout=15)
        await expect(page.get_by_role('status').filter(has_text='正在连接灵网')).to_be_visible()
        await expect(page.get_by_role('navigation', name='灵网主导航')).to_have_count(0)
        next_ready.set()
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/next')
        assert checked == [('current', 'HEAD'), ('current', 'HEAD'), ('retired', 'HEAD'), ('next', 'HEAD'), ('next', 'GET')]

        nav = page.get_by_role('navigation', name='灵网主导航')
        for tab in ('会话', '评论收藏', '技能', '记忆', 'AI 搭配', '设备设置'):
            await expect(nav.get_by_role('link', name=tab, exact=True)).to_be_visible()
        draft = frame.content_frame.get_by_role('textbox', name='待发草稿')
        await draft.fill('保留二代上下文')
        viewport = await frame.content_frame.locator('body').evaluate('() => [innerWidth, innerHeight]')
        standalone_loads = len(frame_loads)
        legacy_mounts = len(legacy)
        await nav.get_by_role('link', name='评论收藏', exact=True).click()
        await expect(nav.get_by_role('link', name='评论收藏', exact=True)).to_have_attribute('aria-current', 'page')
        await expect_frame_hash(page, '#collection/codex/next')
        await frame.content_frame.locator('body').evaluate("""() => {
          history.replaceState(null, '', '#sessions/codex/selected-from-collection');
          parent.postMessage({ type: 'lingnet2:route', hash: location.hash }, location.origin);
        }""")
        await expect(nav.get_by_role('link', name='会话', exact=True)).to_have_attribute('aria-current', 'page')
        await expect(page).to_have_url(BASE + PATH + '#sessions/codex/selected-from-collection')
        await nav.get_by_role('link', name='技能').click()
        await expect(frame).to_have_count(1)
        await expect(frame).to_be_hidden()
        assert await frame.content_frame.locator('body').evaluate('() => [innerWidth, innerHeight]') == viewport
        await page.go_back()
        await expect(page).to_have_url(BASE + PATH + '#sessions/codex/selected-from-collection')
        await expect(frame).to_be_visible()
        await page.go_forward()
        await expect(page).to_have_url(BASE + PATH + '#skills')
        if width < 600:
            await page.get_by_role('button', name='选择技能', exact=True).click()
        search = page.get_by_placeholder('搜索名字、说明', exact=True)
        await search.fill('保留技能检索')
        await expect(nav.get_by_role('link', name='会话', exact=True)).to_have_attribute('href', PATH + '#sessions/codex/selected-from-collection')
        await nav.get_by_role('link', name='记忆', exact=True).click()
        await expect(nav.get_by_role('link', name='记忆', exact=True)).to_have_attribute('aria-current', 'page')
        await nav.get_by_role('link', name='AI 搭配', exact=True).click()
        await expect(nav.get_by_role('link', name='AI 搭配', exact=True)).to_have_attribute('aria-current', 'page')
        await page.get_by_role('button', name='这一页的说明', exact=True).click()
        help_dialog = page.get_by_role('dialog', name='这一页的说明', exact=True)
        await expect(help_dialog).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(help_dialog).to_be_hidden()
        await nav.get_by_role('link', name='技能', exact=True).click()
        await expect(search).to_have_value('保留技能检索')
        await frame.content_frame.locator('body').evaluate("""() => {
          history.replaceState(null, '', '#sessions/codex/next-conversation');
          parent.postMessage({ type: 'lingnet2:route', hash: location.hash }, location.origin);
        }""")
        await expect(nav.get_by_role('link', name='会话', exact=True)).to_have_attribute('href', PATH + '#sessions/codex/next-conversation')
        await expect(page).to_have_url(BASE + PATH + '#skills')
        await nav.get_by_role('link', name='会话', exact=True).click()
        await asyncio.wait_for(return_entered.wait(), timeout=10)
        await expect(frame).to_have_count(1)
        await expect(frame).to_be_hidden()
        return_ready.set()
        await expect_frame_hash(page, '#sessions/codex/next-conversation')
        await expect(frame).to_be_visible()
        await expect(draft).to_have_value('保留二代上下文')
        assert ('next-conversation', 'HEAD') in checked
        await page.go_back()
        await expect(page).to_have_url(BASE + PATH + '#skills')
        await expect(search).to_have_value('保留技能检索')
        await expect(frame).to_be_hidden()
        await page.go_forward()
        await expect(page).to_have_url(BASE + PATH + '#sessions/codex/next-conversation')
        await expect(frame).to_be_visible()
        await expect(draft).to_have_value('保留二代上下文')
        assert len(frame_loads) == standalone_loads
        assert len(legacy) == legacy_mounts
        sent, attempts = set(), []

        async def receipt(route):
            request_id = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
            # 没有账号标记的旧记录按当前账号处理，回执直接确认后应当自动移除。
            await route.fulfill(json={'accepted': request_id in sent or request_id == 'pending-unowned', 'archived': False})

        await page.route('**/legacy-browser-submission/pending-*', receipt)
        await page.route('**/api/lingnet2/api/sessions/codex/permission-session', lambda route: route.fulfill(
            json={'continuationPermission': 'read-only'}))

        async def submit(route):
            request = route.request.post_data
            if 'pending-original' in request or 'pending-behind' in request:
                item = 'pending-original' if 'pending-original' in request else 'pending-behind'
                assert item not in sent
                if item == 'pending-behind':
                    assert 'pending-original' in sent
                sent.add(item)
                await route.abort()  # Read the same stable receipt after both lost responses.
                return
            assert 'pending-permission' in request and '原权限受限的旧消息' in request
            chosen = '"continuationPermission":"read-only"' in request
            attempts.append(chosen)
            if not chosen:
                await route.fulfill(status=422, json={'detail': '旧版会话权限未开放，请选择本条运行权限'})
                return
            sent.add('pending-permission')
            await route.abort()  # The next receipt check must retire this item without another submission.

        await page.route('**/api/lingnet2/api/submissions', submit)
        await page.evaluate("""() => localStorage.setItem('lingnet:local-outbox', JSON.stringify([{
          id: 'pending-original', owner: '71', ai: 'codex', session_id: 'review-session', text: '旧版待发样本',
          attachments: [], steer: false, options: {}, uncertain: true, created_at: 1,
        }, {
          id: 'pending-delivered', owner: '71', ai: 'codex', session_id: 'review-session', text: '已在会话中找到的消息',
          attachments: [], steer: false, options: {}, uncertain: true, created_at: 1,
        }, {
          id: 'pending-behind', owner: '71', ai: 'codex', session_id: 'review-session', text: '排在待确认消息之后',
          attachments: [], steer: false, options: {}, created_at: 1,
        }, {
          id: 'pending-permission', owner: '71', ai: 'codex', session_id: 'permission-session', text: '原权限受限的旧消息',
          attachments: [], steer: false, options: {}, created_at: 2,
        }, {
          id: 'pending-other-owner', owner: '72', ai: 'codex', session_id: 'next', text: '其他账号的待发原文',
          attachments: [], steer: false, options: {}, created_at: 3,
        }, {
          id: 'pending-unowned', ai: 'codex', session_id: 'next', text: '未绑定账号的原文',
          attachments: [], steer: false, options: {}, created_at: 4,
        }]))""")
        release['acceptingHandoff'] = True
        await expect(page.get_by_text('2 条待核对', exact=True)).to_be_visible(timeout=12_000)
        await page.get_by_text('2 条待核对', exact=True).click()
        popup = await page.locator('.lingnet-handoff-details').bounding_box()
        toolbar = await nav.locator('..').bounding_box()
        assert toolbar['x'] <= popup['x'] and popup['x'] + popup['width'] <= toolbar['x'] + toolbar['width']
        assert popup['x'] + popup['width'] <= width
        uncertain = page.locator('.lingnet-handoff-message').filter(has_text='旧版待发样本')
        await expect(uncertain.get_by_text('原投递结果待确认')).to_be_visible()
        await expect(page.get_by_text('2 条消息等待同一会话的前一条处理。')).to_be_visible()
        original = uncertain.get_by_role('link', name='打开原会话', exact=True)
        await expect(original).to_have_attribute('href', PATH + '#sessions/codex/review-session')
        await expect(page.get_by_text('其他账号的待发原文')).to_have_count(0)
        await expect(page.get_by_text('未绑定账号的原文')).to_have_count(0)
        await page.wait_for_function("!localStorage.getItem('lingnet:local-outbox').includes('pending-unowned')")
        assert not any(attempts) and attempts
        await original.click()
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/review-session')
        await page.get_by_text('2 条待核对', exact=True).click()
        await uncertain.get_by_role('button', name='核对投递结果').click()
        dialog = page.get_by_role('dialog', name='核对旧消息投递结果')
        await expect(dialog).to_be_visible()
        await dialog.get_by_role('button', name='取消', exact=True).click()
        await expect(dialog).to_have_count(0)
        assert not sent
        await page.get_by_role('button', name='使用只读权限接续').click()
        await expect(page.get_by_text('1 条待核对', exact=True)).to_be_visible(timeout=12_000)
        await page.wait_for_function("!localStorage.getItem('lingnet:local-outbox').includes('pending-permission')")
        assert attempts.count(True) == 1
        remaining = await page.evaluate("JSON.parse(localStorage.getItem('lingnet:local-outbox')).map(record => record.id)")
        assert remaining == ['pending-original', 'pending-delivered', 'pending-behind', 'pending-other-owner']
        await uncertain.get_by_role('button', name='核对投递结果').click()
        await dialog.get_by_role('button', name='确认未发出，重试').click()
        await expect(uncertain).to_have_count(0)
        delivered = page.locator('.lingnet-handoff-message').filter(has_text='已在会话中找到的消息')
        await delivered.get_by_role('button', name='核对投递结果').click(timeout=20_000)
        assert sent == {'pending-original', 'pending-permission'}
        await dialog.get_by_role('button', name='确认已发出，移除记录').click()
        await page.wait_for_function("!localStorage.getItem('lingnet:local-outbox').includes('pending-behind')", timeout=20_000)
        assert sent == {'pending-original', 'pending-behind', 'pending-permission'}
        remaining = await page.evaluate("JSON.parse(localStorage.getItem('lingnet:local-outbox')).map(record => record.id)")
        assert remaining == ['pending-other-owner']
        await expect(page.locator('.lingnet-handoff')).to_have_count(0)
        await page.evaluate("location.hash = '#sessions/codex/retry'")
        await expect(page.get_by_text('灵网暂时无法连接，正在重试', exact=True)).to_be_visible()
        await expect(page.locator('.lingnet-panels')).to_have_count(0)
        await page.evaluate("window.dispatchEvent(new Event('online'))")
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/retry')
        assert [method for name, method in checked if name == 'retry'] == ['HEAD', 'HEAD']
        release_down = True
        await page.reload(wait_until='commit')
        await expect(page.get_by_text('灵网暂时无法连接，正在重试', exact=True)).to_be_visible()
        await expect(page.locator('.lingnet-panels')).to_have_count(0)
        release_down = False
        await page.evaluate("window.dispatchEvent(new Event('online'))")
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/retry')

        await page.route('**/legacy-browser-drafts/codex/legacy-draft-style-submission/style-submission',
                         lambda route: route.fulfill(json={'session': {'ai': 'codex', 'id': 'adopted-style'}}))
        await page.evaluate("""() => {
          const items = JSON.parse(localStorage.getItem('lingnet:local-outbox'));
          items.push({ id: 'style-submission', owner: '71', ai: 'codex', session_id: null,
            thread_id: 'style-submission', draft_id: 'old-style', text: '原草稿', error: '等待回执',
            attachments: [], steer: false, options: {}, uncertain: true, created_at: 5 });
          localStorage.setItem('lingnet:local-outbox', JSON.stringify(items));
          localStorage.setItem('lingnet:turn-style:/api:codex:draft/old-style', JSON.stringify({ action: .25, planning: 1 }));
          location.hash = '#sessions/codex/new/old-style';
        }""")
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/codex/adopted-style', timeout=15_000)
        assert await page.evaluate("JSON.parse(localStorage.getItem('lingnet2:turn-style:native/71/codex/adopted-style'))") == {
            'action': .25, 'planning': 1,
        }
        assert await page.evaluate("localStorage.getItem('lingnet2:turn-style:native/72/codex/adopted-style')") is None

        peer_probes = []

        async def peer_probe(route):
            key = urlsplit(route.request.url).path.rsplit('/', 1)[-1]
            peer_probes.append((key, route.request.method))
            if key == 'migrated-node':
                await route.fulfill(status=204, headers={'X-LingNet-Session-Probe': '1'})
            else:
                await route.fulfill(status=405)

        await page.route('**/api/lingnet2/api/peer-messages/*', peer_probe)
        await page.evaluate("location.hash = '#sessions/device/migrated-node'")
        await expect(frame).to_have_attribute('src', '/__lingnet2_fixture_frame#sessions/device/migrated-node')
        await frame.content_frame.locator('body').evaluate(
            "() => parent.postMessage({ type: 'lingnet2:route', hash: '#sessions/device/legacy-node' }, location.origin)")
        await expect(page).to_have_url(BASE + PATH + '#sessions/device/legacy-node')
        await expect(frame).to_have_count(0)
        await page.wait_for_function("() => Boolean(document.querySelector('.lingnet-panels')?.firstElementChild)")
        assert peer_probes == [('migrated-node', 'HEAD'), ('legacy-node', 'HEAD')]
    finally:
        finish.set()
        next_ready.set()
        return_ready.set()
        await page.close()


async def check_native_device_settings(browser, width, *, secondary):
    page = await browser.new_page(viewport={'width': width, 'height': 900})
    path = PATH + '2' if secondary else PATH
    try:
        calls, _chunks = await attach(page, superuser=True)
        await page.route('**/api/lingnet-host/release', lambda route: route.fulfill(
            json={'mode': 'primary', 'nativeNodeTransport': not secondary}))
        await page.route('**/api/lingnet2/api/sessions/codex/device-return', lambda route: route.fulfill(
            status=200, headers={'X-LingNet-Session-Probe': '1'}))
        await page.route(re.compile(r'/api/lingnet2/host-preview\.js(?:\?|$)'), lambda route: route.fulfill(
            content_type='text/javascript', body="""
            export const createHostPreview = publish => ({
              update: async () => publish('/__lingnet2_device_frame', ''), dispose: async () => {},
            })
            """))
        await page.route('**/__lingnet2_device_frame', lambda route: route.fulfill(
            content_type='text/html', body='<title>Node settings fixture</title>'))
        await page.goto(BASE + path + '#sessions/codex/device-return', wait_until='commit')
        nav = page.get_by_role('navigation', name='灵网主导航')
        frame = page.get_by_title('灵网二代', exact=True)
        device = nav.get_by_role('link', name='设备设置', exact=True)
        await expect_frame_hash(page, '#sessions/codex/device-return')
        body = frame.content_frame.locator('body')
        await body.evaluate('() => { window.originalDeviceFrame = true }')
        await expect(device).to_have_attribute('href', path + '#node')
        await device.click()
        await expect(page).to_have_url(BASE + path + '#node')
        await expect(device).to_have_attribute('aria-current', 'page')
        await expect_frame_hash(page, '#node/codex/device-return')
        await nav.get_by_role('link', name='会话', exact=True).click()
        await expect_frame_hash(page, '#sessions/codex/device-return')
        assert await body.evaluate('() => window.originalDeviceFrame') is True
        if secondary:
            await nav.get_by_role('link', name='技能', exact=True).click()
            await expect(page).to_have_url(BASE + path + '#skills')
            await expect(frame).to_be_hidden()
            await nav.get_by_role('link', name='会话', exact=True).click()
            await expect_frame_hash(page, '#sessions/codex/device-return')
            assert await body.evaluate('() => window.originalDeviceFrame') is True
        assert not any(path in ('node', 'peers') for path, _method in calls)
    finally:
        await page.close()


async def check_hosted_session_resources(browser, width):
    page = await browser.new_page(viewport={'width': width, 'height': 900})
    scopes = []

    def skill(name, root, agent='codex'):
        return {'id': name, 'name': name, 'agent': agent, 'source': 'project', 'source_label': '项目',
                'owner': f'C:/{root}', 'path': f'C:/{root}/skills/{name}', 'description': '',
                'link': '', 'enabled': True, 'editable': True, 'override': ''}

    async def resource(route):
        parsed = urlsplit(route.request.url)
        name = parsed.path.removeprefix(ADMIN)
        if name in ('skills', 'memories'):
            scopes.append((name, parse_qs(parsed.query).get('cwd', [''])[0]))
        if name == 'skills':
            await route.fulfill(json=[skill('当前工程技能', 'alpha'), skill('其他工程技能', 'beta'),
                                      skill('其他运行器技能', 'alpha', 'claude')])
        elif name.endswith('/files'):
            await route.fulfill(json=['SKILL.md'])
        elif name.startswith('skills/') and name.endswith('/file'):
            await route.fulfill(json={'name': 'SKILL.md', 'text': '# 当前工程技能正文\n\n现有技能内容',
                                      'mtime': 1, 'editable': True})
        elif name == 'memories':
            def item(identifier, label):
                return {'id': identifier, 'name': label, 'path': f'C:/alpha/{identifier}.md',
                        'description': '', 'type': '', 'enabled': True, 'toggle': False, 'editable': False}
            await route.fulfill(json={'agents': [{'key': 'codex', 'label': 'Codex', 'switches': [],
                'groups': [{'key': 'codex/instructions', 'label': '指令组', 'items': [item('rules', '当前工程指令')]},
                           {'key': 'codex/memory', 'label': '记忆组', 'items': [item('recall', '当前工程记忆')]}]}], 'types': {}})
        elif name in ('memories/rules/file', 'memories/recall/file'):
            label = '当前工程指令正文' if '/rules/' in name else '当前工程记忆正文'
            await route.fulfill(json={'text': f'# {label}', 'mtime': 1, 'editable': False})
        else:
            return False
        return True

    try:
        await attach(page, superuser=True, collection=resource)
        await page.route('**/api/lingnet-host/release', lambda route: route.fulfill(json={'mode': 'primary'}))
        await page.route(re.compile(r'/api/lingnet2/host-preview\.js(?:\?|$)'), lambda route: route.fulfill(
            content_type='text/javascript', body="""
            export const createHostPreview = publish => ({
              update: async () => publish('/__lingnet2_resource_fixture', ''), dispose: async () => {},
            })
            """))
        await page.route('**/__lingnet2_resource_fixture', lambda route: route.fulfill(content_type='text/html; charset=utf-8', body="""
          <input aria-label="会话草稿">
          <button onclick="parent.postMessage({ type: 'lingnet2:session-resources', ai: 'codex',
            id: 'alpha', cwd: 'C:/wrong' }, location.origin)">工程资源</button>
        """))
        async def get_session(route):
            assert route.request.headers['authorization'] == 'Bearer lingnet-navigation-fixture'
            await route.fulfill(json={'session': {'ai': 'codex', 'id': 'alpha', 'cwd': 'C:/alpha/src'}})

        await page.route('**/api/lingnet2/api/sessions/codex/alpha', get_session)
        await page.goto(BASE + PATH + '#sessions/codex/alpha', wait_until='commit')
        frame = page.get_by_title('灵网二代', exact=True).content_frame
        await frame.get_by_role('textbox', name='会话草稿').fill('保留草稿')
        await page.evaluate("""postMessage({ type: 'lingnet2:session-resources', ai: 'codex',
          id: 'alpha', cwd: 'C:/wrong' }, location.origin)""")
        panel = page.get_by_role('dialog', name='当前会话的工程资源')
        await expect(panel).to_have_count(0)
        await frame.get_by_role('button', name='工程资源').click()
        await expect(panel.get_by_role('heading', name='当前工程技能正文', exact=True)).to_be_visible()
        await expect(panel.get_by_role('button', name='其他工程技能', exact=True)).to_have_count(0)
        await expect(panel.get_by_role('button', name='其他运行器技能', exact=True)).to_have_count(0)
        if width > 650:
            await expect(panel.get_by_role('navigation', name='Markdown 标题目录')).to_be_visible()
        await panel.get_by_role('button', name='编辑', exact=True).click()
        editor = panel.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
        await expect(editor).to_contain_text('现有技能内容')
        await editor.press('End')
        await page.keyboard.insert_text('保留未保存修改')
        await expect(editor).to_contain_text('保留未保存修改')
        page.once('dialog', lambda dialogue: dialogue.dismiss())
        await panel.get_by_role('button', name='指令', exact=True).click()
        await expect(editor).to_contain_text('保留未保存修改')
        page.once('dialog', lambda dialogue: dialogue.accept())
        await panel.get_by_role('button', name='指令', exact=True).click()
        await expect(panel.get_by_role('heading', name='当前工程指令正文', exact=True)).to_be_visible()
        await panel.get_by_role('button', name='记忆', exact=True).click()
        heading = panel.get_by_role('heading', name='当前工程记忆正文', exact=True)
        await expect(heading).to_be_visible()
        await expect(heading).to_have_css('font-size', '22px')
        assert scopes == [('skills', 'C:/alpha/src'), ('memories', 'C:/alpha/src'), ('memories', 'C:/alpha/src')]
        await panel.get_by_role('button', name='关闭', exact=True).click()
        await expect(panel).to_have_count(0)
        await expect(frame.get_by_role('textbox', name='会话草稿')).to_have_value('保留草稿')
    finally:
        await page.close()


async def check_navigation(browser):
    page = await browser.new_page()
    pause = asyncio.Event()
    calls, chunks = await attach(page, pause=pause)
    await page.goto(BASE + PATH + '?keep=1#sessions/codex/initial-fixture', wait_until='commit')
    nav = page.get_by_role('navigation', name='灵网主导航')
    sessions = nav.get_by_role('link', name='会话')
    await expect(sessions).to_have_attribute('aria-current', 'page')
    await expect(nav.get_by_role('link', name='技能')).to_have_attribute('href', PATH + '?keep=1#skills')
    assert all(name == 'code-sync' for name, _ in calls), calls
    pause.set()
    await page.get_by_role('button', name='这一页的说明').click()
    help_dialog = page.get_by_role('dialog', name='这一页的说明')
    await expect(help_dialog.get_by_role('heading', name='会话', exact=True)).to_be_visible()
    await page.keyboard.press('Escape')
    await expect(help_dialog).not_to_be_visible()
    await nav.get_by_role('link', name='技能').click()
    search = page.get_by_placeholder('搜索名字、说明', exact=True)
    await search.fill('保留检索')
    await sessions.click()
    await expect(page).to_have_url(BASE + PATH + '?keep=1#sessions/codex/initial-fixture')
    await nav.get_by_role('link', name='技能').click()
    await expect(search).to_have_value('保留检索')
    await nav.get_by_role('link', name='评论收藏').click()
    await page.get_by_role('link', name='打开会话').click()
    await expect(page).to_have_url(BASE + PATH + '?keep=1#sessions/codex/linked-fixture')
    await page.go_back()
    await expect(page).to_have_url(BASE + PATH + '?keep=1#collection')
    assert chunks and ('sessions', 'GET') in calls and ('skills', 'GET') in calls
    assert all(method == 'GET' for _, method in calls), calls
    await page.close()


async def check_collection(browser):
    page = await browser.new_page(viewport={'width': 1080, 'height': 760})
    vue_requests = []
    page.on('request', lambda request: vue_requests.append(request.url) if VUE_RUNTIME.search(request.url) else None)
    search_delayed = asyncio.Event()
    comment = {'kind': 'comment', 'id': 'comment-1', 'ai': 'codex', 'session_id': 'fixture#1',
               'message_id': 'message-1', 'role': 'assistant', 'updated_at': 1,
               'snapshot': {'text': '回答正文', 'prompt': '原始问题'}, 'rating': '',
               'categories': [], 'comment': '', 'expected': '', 'remark': '原始评论',
               'tag': '记录', 'comment_type': 'issue', 'feedback_scope': 'general'}
    saved = []
    sync_started = False
    removed = False
    category = {'key': 'legacy', 'label': '旧类别', 'description': '', 'archived': False, 'count': 1}

    async def collection(route):
        nonlocal removed, sync_started
        url = urlsplit(route.request.url)
        method = route.request.method
        if url.path == ADMIN + 'code-sync':
            if method == 'POST':
                sync_started = True
                await route.fulfill(json={'available': True, 'running': True, 'step': '正在同步'})
            elif sync_started:
                await route.fulfill(json={'available': True, 'running': False, 'last': {
                    'ok': True, 'step': 'done', 'at': 1, 'notes': ['模拟同步完成']}})
            else:
                await route.fulfill(json={'available': True, 'running': False, 'changed': True})
        elif url.path == ADMIN + 'collection':
            query = parse_qs(url.query)
            if query.get('q') == ['失效请求']:
                await search_delayed.wait()
                await route.fulfill(json={'total': 0, 'items': []})
            elif query.get('q') == ['请求失败']:
                await route.fulfill(status=503, json={'detail': '模拟网络失败'})
            else:
                await route.fulfill(json={'total': 0, 'items': []} if removed else {'total': 1, 'items': [comment]})
        elif url.path == ADMIN + 'collection/counts':
            await route.fulfill(json={'favorite': 0, 'comment': 1, 'tags': [{'tag': '记录', 'count': 1}]})
        elif url.path == ADMIN + 'feedback/tags':
            await route.fulfill(json=['记录', '待查'])
        elif url.path == ADMIN + 'feedback/categories':
            await route.fulfill(json=[category])
        elif url.path == ADMIN + 'feedback/categories/legacy' and method == 'PUT':
            category['label'] = route.request.post_data_json['label']
            await route.fulfill(json=category)
        elif url.path == ADMIN + 'feedback' and method == 'POST':
            saved.append(route.request.post_data_json)
            comment.update(remark=saved[-1]['remark'], feedback_scope=saved[-1]['feedback_scope'])
            await route.fulfill(json={'item': comment})
        elif url.path == ADMIN + 'feedback/comment-1' and method == 'DELETE':
            removed = True
            await route.fulfill(json={'ok': True})
        elif url.path == ADMIN + 'feedback/export':
            assert parse_qs(url.query) == {'q': ['新检索']}
            await route.fulfill(status=200, body='{"id":"comment-1"}\n',
                                headers={'content-disposition': 'attachment; filename="fixture.jsonl"',
                                         'content-type': 'application/x-ndjson'})
        else:
            return False
        return True

    calls, chunks = await attach(page, collection=collection)
    await page.goto(BASE + PATH + '?keep=1#collection', wait_until='commit')
    card = page.get_by_role('article')
    await expect(card.get_by_text('原始评论')).to_be_visible()
    assert not chunks and not any(name == 'sessions' for name, _ in calls)
    await expect(card.get_by_role('link', name='打开会话')).to_have_attribute('href', PATH + '?keep=1#sessions/codex/fixture%231')
    await card.get_by_role('button', name='问：原始问题').click()
    await expect(card.get_by_text('回答正文')).to_be_visible()
    search = page.get_by_role('searchbox', name='搜索评论和消息原文')
    await search.fill('请求失败')
    await expect(page.get_by_role('alert')).to_contain_text('模拟网络失败')
    async with page.expect_request(lambda request: parse_qs(urlsplit(request.url).query).get('q') == ['失效请求']):
        await search.fill('失效请求')
    async with page.expect_response(lambda response: parse_qs(urlsplit(response.url).query).get('q') == ['新检索']):
        await search.fill('新检索')
    await expect(page.get_by_role('alert')).not_to_be_visible()
    await expect(page.get_by_role('article')).to_be_visible()
    async with page.expect_event('requestfinished', predicate=lambda request:
                                 parse_qs(urlsplit(request.url).query).get('q') == ['失效请求']):
        search_delayed.set()
    await expect(page.get_by_role('article')).to_be_visible()
    await card.get_by_role('button', name='修改').click()
    await card.get_by_role('textbox', name='评论', exact=True).fill('修改后的评论')
    await card.get_by_role('button', name='个人偏好未对齐').click()
    await card.get_by_role('button', name='保存').click()
    await expect(card.get_by_text('修改后的评论')).to_be_visible()
    assert saved[-1]['id'] == 'comment-1' and saved[-1]['feedback_scope'] == 'personal'
    await page.get_by_role('button', name=re.compile('旧类别')).dblclick()
    rename = page.get_by_role('textbox', name='重命名 旧类别')
    await rename.fill('新版类别')
    await rename.press('Enter')
    await expect(page.get_by_role('button', name=re.compile('新版类别'))).to_be_visible()
    await page.get_by_role('button', name=re.compile('^评论')).click()
    await expect(card).to_be_visible()
    async with page.expect_download() as download:
        await page.get_by_role('button', name='导出评论 JSONL').click()
    assert (await download.value).suggested_filename == 'fixture.jsonl'
    await page.get_by_role('button', name='↑1').click()
    await expect(page.get_by_role('button', name='正在同步')).to_be_disabled()
    await expect(page.get_by_role('status').filter(has_text='模拟同步完成')).to_be_visible()
    assert sync_started
    page.once('dialog', lambda dialog: dialog.accept())
    await card.get_by_role('button', name='删除', exact=True).click()
    await expect(card).to_have_count(0)
    assert removed
    await page.set_viewport_size({'width': 430, 'height': 760})
    await expect(page.get_by_role('combobox', name='评论收藏分类')).to_be_visible()
    await expect(page.get_by_role('complementary', name='评论收藏分类')).not_to_be_visible()
    assert not chunks and not vue_requests, (chunks, vue_requests)
    await page.close()


async def check_memory(browser):
    page = await browser.new_page(viewport={'width': 1150, 'height': 780})
    vue_requests, saves = [], []
    page.on('request', lambda request: vue_requests.append(request.url) if VUE_RUNTIME.search(request.url) else None)
    writable = {'id': 'a', 'name': '工程偏好', 'path': '/memory/a.md', 'description': '前端约定',
                'type': 'user', 'enabled': True, 'toggle': True, 'editable': True}
    other = {'id': 'b', 'name': '只读索引', 'path': '/memory/b.md', 'description': '',
             'type': '', 'enabled': True, 'toggle': False, 'editable': False}
    view = {'agents': [{'key': 'claude', 'label': 'Claude Code', 'switches': [],
                       'groups': [{'key': 'global', 'label': '常驻记忆', 'items': [writable, other]}]}],
            'types': {'user': '用户偏好'}}
    file = {'text': '原始记忆', 'mtime': 10, 'editable': True}
    reads = 0

    async def memory(route):
        nonlocal reads
        path = urlsplit(route.request.url).path
        if path == ADMIN + 'memories':
            await route.fulfill(json=view)
        elif path == ADMIN + 'memories/a/enabled':
            writable.update(enabled=route.request.post_data_json['enabled'], path='/off/a.md')
            await route.fulfill(json=view)
        elif path == ADMIN + 'memories/a/file':
            if route.request.method == 'GET':
                reads += 1
                await route.fulfill(json=file)
            else:
                saves.append(route.request.post_data_json)
                if len(saves) == 1:
                    file.update(text='外部更新正文', mtime=11)
                    await route.fulfill(status=409, json={'detail': '文件已更新'})
                else:
                    file.update(text=saves[-1]['text'], mtime=12)
                    await route.fulfill(json=file)
        elif path == ADMIN + 'memories/b/file':
            await route.fulfill(json={'text': '索引正文', 'mtime': 12, 'editable': False})
        else:
            return False
        return True

    calls, chunks = await attach(page, collection=memory)
    await page.goto(BASE + PATH + '#memory', wait_until='commit')
    await expect(page.get_by_text('原始记忆')).to_be_visible()
    search = page.get_by_role('searchbox', name='搜索记忆')
    await search.fill('前端')
    await expect(page.get_by_role('button', name='只读索引')).to_have_count(0)
    await search.fill('')
    toggle = page.get_by_role('switch', name='启用 工程偏好')
    await toggle.click()
    await expect(page.get_by_text('/off/a.md', exact=True)).to_be_visible()
    await expect(toggle).not_to_be_checked()
    await expect(page.get_by_text('原始记忆')).to_be_visible()
    assert reads == 2
    await page.get_by_role('button', name='编辑', exact=True).click()
    body = page.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(body).to_contain_text('原始记忆')
    await body.press('End')
    await page.keyboard.insert_text('修订记忆正文')
    await expect(body).to_contain_text('修订记忆正文')
    await page.get_by_role('button', name='保存', exact=True).click()
    await expect(page.get_by_role('alert')).to_contain_text('文件已更新')
    await expect(body).to_contain_text('修订记忆正文')
    page.once('dialog', lambda dialog: dialog.dismiss())
    await page.get_by_role('button', name='只读索引', exact=True).click()
    await expect(body).to_contain_text('修订记忆正文')
    page.once('dialog', lambda dialog: dialog.accept())
    await page.get_by_role('button', name='只读索引', exact=True).click()
    await expect(page.get_by_text('索引正文')).to_be_visible()
    await page.get_by_role('button', name='工程偏好', exact=True).click()
    await expect(page.get_by_text('外部更新正文')).to_be_visible()
    await page.get_by_role('button', name='编辑', exact=True).click()
    await expect(body).to_contain_text('外部更新正文')
    await body.press('End')
    await page.keyboard.insert_text('修订记忆正文')
    await page.get_by_role('button', name='保存', exact=True).click()
    await expect(page.get_by_text('修订记忆正文')).to_be_visible()
    assert [saved['mtime'] for saved in saves] == [10, 11]
    await page.set_viewport_size({'width': 430, 'height': 760})
    await page.get_by_role('searchbox', name='搜索记忆').fill('索引')
    await page.get_by_role('combobox', name='选择记忆').select_option('b')
    await expect(page.get_by_text('索引正文')).to_be_visible()
    await expect(page.get_by_role('button', name='编辑', exact=True)).to_have_count(0)
    assert ('memories', 'GET') in calls and not chunks and not vue_requests, (chunks, vue_requests)
    await page.close()


async def check_skills(browser):
    page = await browser.new_page(viewport={'width': 1150, 'height': 780})
    vue_requests, saves = [], []
    page.on('request', lambda request: vue_requests.append(request.url) if VUE_RUNTIME.search(request.url) else None)
    user = {'id': 'my', 'agent': 'claude', 'source': 'user', 'source_label': '用户',
            'owner': 'fixture', 'name': '笔记技能', 'description': '文档索引', 'path': '/skills/my', 'link': '',
            'override': 'name-only', 'enabled': True, 'editable': True}
    bundled = {'id': 'built', 'agent': 'codex', 'source': 'plugin', 'source_label': '插件',
               'owner': 'fixture@local', 'name': '内置说明', 'description': '只读插件', 'path': '/skills/built',
               'link': '/real/built', 'override': '', 'enabled': True, 'editable': False}
    reference = {'name': 'refs/readme.md', 'text': '参考说明', 'mtime': 20, 'editable': True}

    async def skills(route):
        path = urlsplit(route.request.url)
        resource = path.path.removeprefix(ADMIN)
        if resource == 'skills':
            await route.fulfill(json=[user, bundled])
        elif resource == 'skills/my/enabled':
            user['enabled'] = route.request.post_data_json['enabled']
            await route.fulfill(json=user)
        elif resource == 'skills/my/files':
            await route.fulfill(json=['SKILL.md', reference['name']])
        elif resource == 'skills/built/files':
            await route.fulfill(json=['SKILL.md'])
        elif resource == 'skills/my/file' and route.request.method == 'PUT':
            saves.append(route.request.post_data_json)
            reference.update(text=saves[-1]['text'], mtime=21)
            await route.fulfill(json=reference)
        elif resource == 'skills/my/file':
            name = parse_qs(path.query)['name'][0]
            await route.fulfill(json=reference if name == reference['name'] else
                                {'name': 'SKILL.md', 'text': '笔记正文', 'mtime': 10, 'editable': True})
        elif resource == 'skills/built/file':
            await route.fulfill(json={'name': 'SKILL.md', 'text': '插件正文', 'mtime': 12, 'editable': False})
        else:
            return False
        return True

    calls, chunks = await attach(page, collection=skills)
    await page.goto(BASE + PATH + '#skills', wait_until='commit')
    await expect(page.get_by_text('笔记正文')).to_be_visible()
    await expect(page.get_by_text('只列名字')).to_be_visible()
    toggle = page.get_by_role('switch', name='启用 笔记技能')
    await toggle.click()
    await expect(toggle).not_to_be_checked()
    await page.get_by_role('button', name='readme.md', exact=True).click()
    await expect(page.get_by_text('参考说明')).to_be_visible()
    await page.get_by_role('button', name='编辑', exact=True).click()
    body = page.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(body).to_contain_text('参考说明')
    await body.get_by_text('参考说明', exact=True).click()
    await body.press('Control+End')
    await page.keyboard.insert_text('补充测试')
    await expect(body).to_contain_text('参考说明补充测试')
    await page.get_by_role('button', name='保存', exact=True).click()
    await expect(page.get_by_text('参考说明补充测试')).to_be_visible()
    assert len(saves) == 1 and saves[0]['name'] == 'refs/readme.md' and saves[0]['mtime'] == 20
    await page.set_viewport_size({'width': 430, 'height': 760})
    picker = page.get_by_role('button', name='选择技能')
    await picker.click()
    await page.get_by_role('searchbox', name='搜索技能').fill('只读插件')
    await page.get_by_role('button', name='内置说明', exact=True).click()
    await expect(picker).to_have_attribute('aria-expanded', 'false')
    await expect(page.get_by_text('插件正文')).to_be_visible()
    await expect(page.get_by_text('/real/built')).to_be_visible()
    await expect(page.get_by_role('button', name='编辑', exact=True)).to_have_count(0)
    assert ('skills', 'GET') in calls and not chunks and not vue_requests, (chunks, vue_requests)
    await page.close()


async def check_device_settings(browser):
    page = await browser.new_page(viewport={'width': 1100, 'height': 760})
    vue_requests, writes = [], []
    page.on('request', lambda request: vue_requests.append(request.url) if VUE_RUNTIME.search(request.url) else None)
    await page.add_init_script("""Object.defineProperty(navigator, 'clipboard', { value: {
        readText: async () => '', writeText: async text => { window.copiedDeviceFixture = JSON.parse(text) },
    } })""")
    config = {'node_id': 'node-fixture', 'token': 'local-fixture-token', 'enabled': False, 'public_url': '',
              'display_name': '测试主机', 'runtime': 'claude-code', 'role': 'default',
              'permission_mode': 'bypassPermissions', 'model': '', 'cwd': '', 'timeout_seconds': 180,
              'device_role': '', 'local_context': '', 'responsibilities': '', 'role_notes': '', 'inbox_dir': '',
              'share_files': False, 'remote_control': False, 'notify': False}
    service = {'pid': 100, 'started_at': 1, 'detached_chats': True, 'running_turns': 0, 'running_chats': 0}
    node = {'config': config, 'display_name': config['display_name'], 'status': 'disabled',
            'endpoint': '', 'platform': {'os': 'Windows', 'arch': 'x64'}, 'service': service,
            'runtime': {'available': True, 'executable': 'test', 'permission_modes': ['bypassPermissions', 'default']},
            'runtimes': [{'id': 'claude-code', 'label': 'Claude Code'}], 'roles': [{'id': 'default', 'label': '默认'}]}
    peer = {'id': 'peer-id', 'name': '模拟设备', 'url': 'https://example.invalid', 'token': 'peer-fixture-token',
            'status': 'unknown', 'checked_at': None, 'manifest': {}}

    async def devices(route):
        path = urlsplit(route.request.url).path.removeprefix(ADMIN)
        method = route.request.method
        if path == 'node':
            if method == 'PUT':
                writes.append(route.request.post_data_json)
                config.update(writes[-1])
            await route.fulfill(json=node)
        elif path == 'peers':
            await route.fulfill(json=[])
        elif path == 'node/token' and method == 'POST':
            config['token'] = 'rotated-fixture-token'
            await route.fulfill(json=node)
        elif path == 'node/export':
            await route.fulfill(json={'url': 'https://host.example.invalid', 'token': config['token']})
        elif path == 'service/restart' and method == 'POST':
            await route.fulfill(json=service)
        elif path == 'peers/import':
            assert route.request.post_data_json == {'config': 'https://example.invalid#peer-fixture-token'}
            await route.fulfill(json=peer)
        elif path == 'peers/peer-id/check':
            await route.fulfill(json={**peer, 'status': 'available', 'checked_at': 1})
        elif path == 'peers/peer-id' and method == 'PUT':
            peer.update(route.request.post_data_json)
            await route.fulfill(json=peer)
        elif path == 'peers/peer-id' and method == 'DELETE':
            await route.fulfill(json={})
        else:
            return False
        return True

    calls, chunks = await attach(page, collection=devices)
    await page.goto(BASE + PATH + '#node', wait_until='commit')
    local = page.get_by_role('region', name='本机')
    token = local.get_by_label('本机令牌')
    await expect(token).not_to_have_text('local-fixture-token')
    await local.get_by_role('button', name='显示', exact=True).click()
    await expect(token).to_have_text('local-fixture-token')
    nav = page.get_by_role('navigation', name='灵网主导航')
    await nav.get_by_role('link', name='记忆').click()
    await nav.get_by_role('link', name='设备设置').click()
    await expect(token).not_to_have_text('local-fixture-token')
    await local.get_by_role('textbox', name='地址').fill('https://host.example.invalid')
    enabled = local.get_by_role('switch', name='接待其他设备')
    page.once('dialog', lambda dialog: dialog.dismiss())
    await enabled.click()
    await expect(enabled).not_to_be_checked()
    assert not writes
    page.once('dialog', lambda dialog: dialog.accept())
    await enabled.click()
    await expect(enabled).to_be_checked()
    assert writes == [{'enabled': True}]
    await local.get_by_role('button', name='保存', exact=True).click()
    await expect(page.get_by_role('status').filter(has_text='已保存')).to_be_visible()
    assert writes[-1] == {'public_url': 'https://host.example.invalid'}
    regenerate = local.get_by_role('button', name='重新生成', exact=True)
    page.once('dialog', lambda dialog: dialog.dismiss())
    await regenerate.click()
    assert ('node/token', 'POST') not in calls
    page.once('dialog', lambda dialog: dialog.accept())
    await regenerate.click()
    await expect(page.get_by_role('status').filter(has_text='已生成新令牌')).to_be_visible()
    await expect(token).not_to_have_text('rotated-fixture-token')
    await page.get_by_role('button', name='复制本机配置', exact=True).click()
    await page.wait_for_function("window.copiedDeviceFixture?.token === 'rotated-fixture-token'")
    await local.get_by_role('button', name='重启管理服务', exact=True).click()
    await expect(page.get_by_role('status').filter(has_text='会话继续运行')).to_be_visible()
    await page.get_by_role('button', name='添加设备', exact=True).click()
    dialog = page.get_by_role('dialog', name='添加设备')
    await dialog.get_by_role('textbox', name='粘贴设备配置').fill('https://example.invalid#peer-fixture-token')
    await dialog.get_by_role('button', name='添加并检查连通').click()
    await expect(dialog).not_to_be_visible()
    check = page.get_by_role('button', name='检查 模拟设备 连通性')
    await check.click()
    await expect(check).to_have_text('在线')
    await page.get_by_role('button', name='编辑', exact=True).click()
    dialog = page.get_by_role('dialog', name='编辑设备')
    await expect(dialog.get_by_label('令牌', exact=True)).to_have_attribute('type', 'password')
    await dialog.get_by_role('textbox', name='名称').fill('更新设备')
    await dialog.get_by_role('button', name='保存并检查连通').click()
    await expect(page.get_by_role('button', name='检查 更新设备 连通性')).to_be_visible()
    page.once('dialog', lambda dialog: dialog.accept())
    await page.get_by_role('button', name='断开', exact=True).click()
    await expect(page.get_by_role('button', name='检查 更新设备 连通性')).to_have_count(0)
    assert ('node', 'GET') in calls and not chunks and not vue_requests, (chunks, vue_requests)
    await page.close()


async def check_session_documents(browser, capture=None):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    legacy_assets = []
    page.on('request', lambda request: legacy_assets.append(request.url) if re.search(
        r'/(?:MemoryPanel|SkillsPanel|SessionMemosPanel|SessionExcerptsPanel|VuePlateEditorHost|VuePlateEditorHarness)(?:-[^.]+)?\.(?:vue|ts|js)(?:\?|$)',
        request.url) else None)
    sessions = [{'id': name, 'ai': 'codex', 'group': 'terminal', 'name': name, 'cwd': f'C:/{name}/src',
                 'updated_at': 1, 'status': 'idle', 'run_id': None, 'pid': None, 'control': False}
                for name in ['alpha', 'beta']]
    observed = []
    memos = [{'id': 'memo-1', 'text': '待办事项'}]
    memo_writes = []
    excerpt = {'message_id': 'message-1', 'role': 'assistant',
               'text': '摘录正文\n\n```mermaid\nflowchart LR\nA --> B\n```', 'ts': None}
    removed_excerpt = False

    def skill(name, owner, agent='codex'):
        return {'id': name, 'name': name, 'agent': agent, 'source': 'project', 'source_label': '项目',
                'owner': f'C:/{owner}', 'path': f'C:/{owner}/skills/{name}', 'description': '', 'link': '',
                'enabled': True, 'editable': True, 'override': ''}

    async def documents(route):
        nonlocal removed_excerpt
        parsed = urlsplit(route.request.url)
        path = parsed.path.removeprefix(ADMIN)
        query = parse_qs(parsed.query)
        if path == 'sessions':
            await route.fulfill(json={'web': [], 'auto': [], 'folders': [], 'terminal': sessions, 'terminal_label': '终端'})
        elif path == 'skills':
            observed.append((path, query.get('cwd', [''])[0]))
            await route.fulfill(json=[skill('alpha-skill', 'alpha'), skill('beta-skill', 'beta'),
                                      skill('other-agent', 'alpha', 'claude')])
        elif path.startswith('skills/') and path.endswith('/files'):
            await route.fulfill(json=['SKILL.md'])
        elif path.startswith('skills/') and path.endswith('/file'):
            name = path.split('/')[1]
            await route.fulfill(json={'name': 'SKILL.md', 'text': f'# {name} 标题\n\n技能正文',
                                      'mtime': 1, 'editable': True})
        elif path == 'memories':
            observed.append((path, query.get('cwd', [''])[0]))
            item = lambda name: {'id': name, 'name': name, 'path': f'C:/alpha/{name}.md',
                                 'description': '', 'type': '', 'enabled': True, 'toggle': False, 'editable': False}
            await route.fulfill(json={'agents': [{'key': 'codex', 'label': 'Codex', 'switches': [],
                'groups': [{'key': 'codex/instructions', 'label': '指令组', 'items': [item('项目指令')]},
                           {'key': 'codex/memory', 'label': '记忆组', 'items': [item('项目记忆')]}]}], 'types': {}})
        elif path.startswith('memories/') and path.endswith('/file'):
            name = unquote(path.split('/')[1])
            await route.fulfill(json={'text': f'# {name} 标题', 'mtime': 1, 'editable': False})
        elif path == 'chat/codex/sessions/beta/memos':
            if route.request.method == 'POST':
                text = route.request.post_data_json['text']
                memo_writes.append(text)
                if len(memo_writes) == 1:
                    await route.fulfill(status=403, json={'detail': '当前账号没有写权限'})
                else:
                    memo = {'id': 'memo-2', 'text': text}
                    memos.insert(0, memo)
                    await route.fulfill(json=memo)
            else:
                await route.fulfill(json=memos)
        elif path == 'chat/codex/sessions/beta/memos/memo-1':
            if route.request.method == 'DELETE':
                memos[:] = [memo for memo in memos if memo['id'] != 'memo-1']
                await route.fulfill(json={})
            else:
                memos[-1]['text'] = route.request.post_data_json['text']
                await route.fulfill(json=memos[-1])
        elif path == 'chat/codex/sessions/beta/excerpts':
            await route.fulfill(json=[] if removed_excerpt else [{**excerpt, 'text': '摘录摘要'}])
        elif path == 'chat/codex/sessions/beta/excerpts/message-1':
            if route.request.method == 'DELETE':
                removed_excerpt = True
                await route.fulfill(json={})
            else:
                await route.fulfill(json=excerpt)
        elif path == 'chat/codex/sessions/beta/excerpts/message-1/text':
            excerpt['text'] = route.request.post_data_json['text']
            await route.fulfill(json=excerpt)
        else:
            return False
        return True

    await attach(page, collection=documents)
    await page.goto(BASE + PATH + '#sessions/codex/alpha', wait_until='commit')
    details = page.locator('.document-target')
    outline = page.get_by_role('navigation', name='Markdown 标题目录')
    await page.get_by_role('button', name='工程技能', exact=True).click()
    await expect(details.get_by_role('heading', name='alpha-skill 标题')).to_be_visible()
    await expect(outline.get_by_role('button', name='alpha-skill 标题')).to_be_visible()
    listing = page.locator('[data-dock-tool="project-skills"]')
    await expect(listing.get_by_role('button', name='beta-skill', exact=True)).to_have_count(0)
    await expect(listing.get_by_role('button', name='other-agent', exact=True)).to_have_count(0)
    if capture:
        await capture_conversation_control(listing, capture, 'skills', directory='lingnet-session-panels')
        await capture_conversation_control(details, capture, 'skill-document', directory='lingnet-session-panels')
    await details.get_by_role('button', name='编辑', exact=True).click()
    body = details.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(body).to_contain_text('技能正文')
    await body.press('End')
    await page.keyboard.insert_text('未保存更改')
    await expect(body).to_contain_text('未保存更改')
    page.once('dialog', lambda dialog: dialog.dismiss())
    await page.evaluate("location.hash = 'sessions/codex/beta'")
    switch_scope = page.get_by_role('button', name='切换到当前会话')
    await expect(switch_scope).to_be_visible()
    await expect(body).to_contain_text('未保存更改')
    assert ('skills', 'C:/beta/src') not in observed
    page.once('dialog', lambda dialog: dialog.accept())
    await switch_scope.click()
    await expect(details.get_by_role('heading', name='beta-skill 标题')).to_be_visible()
    await expect(outline.get_by_role('button', name='alpha-skill 标题')).to_have_count(0)
    await page.get_by_role('button', name='指令', exact=True).click()
    await expect(details.get_by_role('heading', name='项目指令 标题')).to_be_visible()
    await expect(details.get_by_role('button', name='编辑', exact=True)).to_have_count(0)
    await page.get_by_role('button', name='记忆', exact=True).click()
    await expect(details.get_by_role('heading', name='项目记忆 标题')).to_be_visible()
    if capture:
        await capture_conversation_control(details, capture, 'memory', directory='lingnet-session-panels')
    await page.get_by_role('button', name='备忘', exact=True).click()
    memo_panel = page.locator('[data-dock-tool="session-memos"]')
    if capture:
        await expect(memo_panel.get_by_role('button', name='待办事项')).to_be_visible()
        await capture_conversation_control(memo_panel, capture, 'memos', directory='lingnet-session-panels')
    await memo_panel.get_by_role('button', name='待办事项').click()
    memo_body = memo_panel.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(memo_body).to_contain_text('待办事项')
    await memo_body.press('End')
    await page.keyboard.insert_text('补充')
    await expect(memo_body).to_contain_text('补充')
    await memo_body.press('Enter')
    await memo_panel.get_by_role('button', name='待办事项补充').click()
    await memo_panel.get_by_role('button', name='删除', exact=True).click()
    await memo_panel.get_by_role('button', name='返回', exact=True).click()
    await expect(memo_body).to_contain_text('待办事项补充')
    await memo_panel.get_by_role('button', name='删除', exact=True).click()
    await memo_panel.get_by_role('button', name='确认删除').click()
    await expect(memo_panel.get_by_role('button', name='待办事项补充')).to_have_count(0)
    await memo_panel.get_by_role('button', name='添加卡片').click()
    await expect(memo_panel.locator('iframe[title="Plate 正文编辑器"]')).to_have_attribute('aria-busy', 'false')
    await memo_body.click()
    await page.keyboard.insert_text('新备忘')
    await expect(memo_body).to_contain_text('新备忘')
    await memo_panel.get_by_role('button', name='保存', exact=True).click()
    await expect(memo_panel.get_by_role('alert')).to_contain_text('当前账号没有写权限')
    await expect(memo_body).to_contain_text('新备忘')
    await memo_panel.get_by_role('button', name='保存', exact=True).click()
    await expect(memo_panel.get_by_role('button', name='新备忘')).to_be_visible()
    assert memo_writes == ['新备忘', '新备忘']
    await page.get_by_role('button', name='会话摘录', exact=True).click()
    excerpt_panel = page.locator('[data-dock-tool="session-excerpts"]')
    await excerpt_panel.get_by_role('button', name=re.compile('摘录摘要')).click()
    await expect(excerpt_panel.get_by_text('摘录正文')).to_be_visible()
    diagram = excerpt_panel.get_by_role('img', name='Mermaid 图表')
    await expect(diagram).to_be_visible()
    assert await diagram.evaluate('element => element.querySelector("svg") !== null')
    assert await diagram.evaluate('element => element.getBoundingClientRect().width > 0')
    if capture:
        await capture_conversation_control(excerpt_panel, capture, 'excerpts', directory='lingnet-session-panels')
    await excerpt_panel.get_by_role('button', name='编辑', exact=True).click()
    dialog = page.get_by_role('dialog', name='编辑摘录')
    excerpt_body = dialog.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(excerpt_body).to_contain_text('摘录正文')
    excerpt_text = excerpt_body.get_by_text('摘录正文', exact=True)
    await excerpt_text.click()
    await excerpt_text.evaluate("""line => {
      const walker = line.ownerDocument.createTreeWalker(line, NodeFilter.SHOW_TEXT);
      let text = walker.nextNode();
      while (walker.nextNode()) text = walker.currentNode;
      line.ownerDocument.getSelection().collapse(text, text.length);
      return new Promise(done => requestAnimationFrame(done));
    }""")
    await page.keyboard.insert_text('补充')
    await expect(excerpt_body).to_contain_text('摘录正文补充')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(excerpt_panel.get_by_text('摘录正文补充')).to_be_visible()
    await excerpt_panel.get_by_role('button', name='移除摘录').click()
    await expect(excerpt_panel.get_by_text('右键消息可加入摘录。')).to_be_visible()
    assert ('skills', 'C:/alpha/src') in observed and ('skills', 'C:/beta/src') in observed
    assert ('memories', 'C:/beta/src') in observed and not legacy_assets, legacy_assets
    await page.close()


async def check_session_info(browser, capture=None):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    fallback = []
    page.on('request', lambda request: fallback.append(request.url) if re.search(
        r'/(?:SessionContextPanel|SessionAgentsPanel)(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    sessions = [{'id': key, 'name': key, 'ai': 'codex', 'group': 'web', 'folder': 'context-fixture', 'cwd': f'C:/{key}',
                 'status': 'idle', 'updated_at': 1, 'run_id': None, 'pid': None, 'control': False}
                for key in ('context-alpha', 'context-beta')]
    alpha = [
        {'kind': 'user', 'text': '只是提到 MENTION-ONLY/CLAUDE.md'},
        {'kind': 'tool', 'id': 'read', 'name': 'Read', 'input': {'file_path': 'C:/context-alpha/AGENTS.md'}},
        {'kind': 'tool_result', 'tool_use_id': 'read', 'content': '读取完成', 'is_error': False},
        {'kind': 'tool', 'id': 'skill', 'name': 'Skill', 'input': {'skill': 'fixture-skill'}},
        {'kind': 'tool_result', 'tool_use_id': 'skill', 'content': '找不到技能', 'is_error': True},
        {'kind': 'subagent', 'agent_id': 'agent-01', 'status': 'completed', 'label': '审阅任务',
         'task': '核对读取记录', 'model': 'fixture-model', 'summary': '完成审阅'},
    ]
    beta = [{'kind': 'tool', 'id': 'other', 'name': 'read_file', 'input': {'path': 'C:/context-beta/SKILL.md'}}]

    async def context_fixture(route):
        path = urlsplit(route.request.url).path.removeprefix(ADMIN)
        if path == 'sessions':
            terminal = {**sessions[0], 'id': 'context-terminal', 'name': 'context-terminal', 'group': 'terminal'}
            await route.fulfill(json={'web': sessions, 'terminal': [terminal], 'auto': [],
                                      'folders': [{'id': 'context-fixture', 'name': '测试项目'}], 'terminal_label': '终端'})
        elif path == 'chat':
            await route.fulfill(json=[{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True,
                                      'executable': 'fixture', 'default_mode': 'read-only',
                                      'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}])
        elif path.endswith('/context-alpha/messages'):
            await route.fulfill(json={'items': alpha, 'start': 5, 'total': 11, 'active_run': None})
        elif path.endswith('/context-beta/messages'):
            await route.fulfill(json={'items': beta, 'start': 0, 'total': 1, 'active_run': None})
        elif path.endswith('/outbox'):
            await route.fulfill(json={'items': [], 'paused': False})
        elif path.endswith('/goal'):
            await route.fulfill(json={'goal': None})
        elif path.endswith('/settings'):
            await route.fulfill(json={'settings': {}})
        elif path.endswith('/channels'):
            await route.fulfill(json={'channels': []})
        else:
            return False
        return True

    await attach(page, collection=context_fixture)
    await page.goto(BASE + PATH + '#sessions/codex/context-alpha', wait_until='commit')
    await page.get_by_role('button', name='会话上下文', exact=True).click()
    context = page.locator('[data-dock-tool="session-context"]')
    await expect(context.get_by_text('C:/context-alpha/AGENTS.md', exact=True)).to_be_visible()
    await expect(context.get_by_text('Read · 有成功记录', exact=True)).to_be_visible()
    await expect(context.get_by_text('Skill · 调用失败', exact=True)).to_be_visible()
    await expect(context.get_by_text('仅包含已加载的消息片段。', exact=False)).to_be_visible()
    await expect(context.get_by_text('MENTION-ONLY/CLAUDE.md', exact=False)).to_have_count(0)
    if capture:
        await capture_conversation_control(context, capture, 'context', directory='lingnet-session-panels')
    await page.get_by_role('button', name='子代理', exact=True).click()
    agents = page.locator('[data-dock-tool="session-agents"]')
    await agents.get_by_text('审阅任务', exact=True).click()
    await expect(agents.get_by_text('已完成', exact=True)).to_be_visible()
    await expect(agents.get_by_text('fixture-model · agent-01', exact=True)).to_be_visible()
    await expect(agents.get_by_text('完成审阅', exact=True)).to_be_visible()
    if capture:
        await capture_conversation_control(agents, capture, 'agents', directory='lingnet-session-panels')
    await page.evaluate("location.hash = 'sessions/codex/context-beta'")
    await expect(agents.get_by_text('已加载的记录中没有子代理', exact=True)).to_be_visible()
    await expect(agents.get_by_text('审阅任务', exact=True)).to_have_count(0)
    await page.get_by_role('button', name='会话上下文', exact=True).click()
    await expect(context.get_by_text('C:/context-beta/SKILL.md', exact=True)).to_be_visible()
    await expect(context.get_by_text('read_file · 等待结果', exact=True)).to_be_visible()
    await expect(context.get_by_text('C:/context-alpha/AGENTS.md', exact=True)).to_have_count(0)
    await page.evaluate("location.hash = 'sessions/codex/context-terminal'")
    await page.get_by_role('button', name='子代理', exact=True).click()
    await expect(agents.get_by_text('此会话未提供子代理状态')).to_be_visible()
    assert not fallback, fallback
    await page.close()


async def check_side_questions(browser, capture=None):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    fallback, prompts, closed = [], [], []
    page.on('request', lambda request: fallback.append(request.url) if re.search(
        r'/BtwPanel(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    await page.add_init_script("""localStorage.setItem('lingnet:btw', JSON.stringify({
      'codex/side-alpha': [{ id: 1, question: '旧未归属记录', answer: '旧私有回答', pending: false }],
    }))""")
    release = asyncio.Event()
    viewer = 'owner-one'
    sessions = [{'ai': ai, 'id': sid, 'name': sid, 'group': 'terminal', 'cwd': f'C:/{sid}',
                 'updated_at': 1, 'run_id': None, 'pid': None, 'control': False, 'status': 'idle'}
                for ai, sid in [('codex', 'side-alpha'), ('codex', 'side-beta'), ('claude-code', 'side-claude')]]

    async def fixture(route):
        path = urlsplit(route.request.url).path.removeprefix(ADMIN)
        if path == 'sessions':
            await route.fulfill(json={'web': [], 'terminal': sessions, 'auto': [], 'folders': [],
                'viewer': {'id': viewer, 'name': viewer, 'superuser': False}, 'terminal_label': '终端'})
        elif path.endswith('/btw'):
            data = route.request.post_data_json
            prompts.append((viewer, path, data))
            if data['question'] == '带图问题':
                await release.wait()
            await route.fulfill(json={'answer': '答案 ' + data['question'],
                'side_id': f'{viewer}-branch' if '/codex/' in path else ''})
        elif '/side/' in path and route.request.method == 'DELETE':
            closed.append(path)
            await route.fulfill(json={})
        else:
            return False
        return True

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/codex/side-alpha', wait_until='commit')
    await page.get_by_role('button', name='旁问', exact=True).click()
    panel = page.get_by_role('complementary', name='旁问')
    composer = panel.get_by_role('textbox', name='旁问内容')
    await expect(composer).to_be_visible()
    await expect(panel.get_by_text('旧未归属记录')).to_have_count(0)
    await composer.evaluate("""element => {
      const bytes = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aXioAAAAASUVORK5CYII='), c => c.charCodeAt(0))
      const transfer = new DataTransfer()
      transfer.items.add(new File([bytes], 'sample.png', { type: 'image/png' }))
      element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: transfer, bubbles: true, cancelable: true }))
    }""")
    await expect(panel.get_by_role('img', name='待发送图片 1')).to_be_visible()
    await composer.fill('带图问题')
    async with page.expect_request(lambda request: urlsplit(request.url).path.endswith('/side-alpha/btw')):
        await composer.press('Enter')
    await expect(panel.get_by_text('在读会话上下文…')).to_be_visible()
    assert prompts[0][2]['images'][0]['media_type'] == 'image/png'
    assert prompts[0][2]['cwd'] == 'C:/side-alpha' and prompts[0][2]['side_id'] == ''
    await page.evaluate("location.hash = 'sessions/codex/side-beta'")
    await expect(panel.get_by_text('带图问题')).to_have_count(0)
    release.set()
    await page.wait_for_function("""JSON.parse(localStorage.getItem('lingnet:btw:v2:owner-one') || '{}')
      ['codex/side-alpha']?.some(row => row.answer === '答案 带图问题')""")
    await page.evaluate("location.hash = 'sessions/codex/side-alpha'")
    await expect(panel.get_by_text('答案 带图问题')).to_be_visible()
    await composer.fill('再问一次')
    await composer.press('Enter')
    await expect(panel.get_by_text('答案 再问一次')).to_be_visible()
    assert prompts[-1][2]['side_id'] == 'owner-one-branch'
    if capture:
        await capture_conversation_control(panel, capture, 'side-questions', directory='lingnet-session-panels')

    await page.reload(wait_until='commit')
    await expect(panel.get_by_text('答案 再问一次')).to_be_visible()
    await expect(panel.get_by_text('[图片 ×1]', exact=False)).to_be_visible()
    await expect(panel.get_by_role('img', name='提问图片 1')).to_have_count(0)
    await page.get_by_role('button', name='重新开始', exact=True).click()
    await expect(panel.get_by_text('答案 再问一次')).to_have_count(0)
    assert closed == ['sessions/codex/side-alpha/side/owner-one-branch']
    await composer.fill('甲账号问题')
    await composer.press('Enter')
    await expect(panel.get_by_text('答案 甲账号问题')).to_be_visible()
    assert prompts[-1][2]['side_id'] == ''

    viewer = 'owner-two'
    await page.reload(wait_until='commit')
    await expect(composer).to_be_visible()
    await expect(panel.get_by_text('答案 甲账号问题')).to_have_count(0)
    await composer.fill('乙账号问题')
    await composer.press('Enter')
    await expect(panel.get_by_text('答案 乙账号问题')).to_be_visible()
    assert prompts[-1][0] == 'owner-two' and prompts[-1][2]['side_id'] == ''
    await page.evaluate("location.hash = 'sessions/claude-code/side-claude'")
    await expect(page.get_by_text('/btw · 单轮', exact=True)).to_be_visible()
    await composer.fill('单轮问题')
    await composer.press('Enter')
    await expect(panel.get_by_text('答案 单轮问题')).to_be_visible()
    assert prompts[-1][1].endswith('/claude-code/side-claude/btw') and prompts[-1][2]['side_id'] == ''
    assert not fallback, fallback
    await page.close()


async def check_device_messages(browser, capture=None):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    fallbacks, writes = [], []
    upload_started, finish_upload = asyncio.Event(), asyncio.Event()
    page.on('request', lambda request: fallbacks.append(request.url) if re.search(
        r'/MessagesPanel(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    peers = [
        {'key': 'device-one', 'peer_id': 'peer-1', 'name': '甲设备', 'status': 'available', 'capabilities': ['messages']},
        {'key': 'device-two', 'peer_id': None, 'name': '乙设备', 'status': 'unknown', 'capabilities': []},
    ]

    def row(mid, *, key='device-one', text='', status='received', kind='text', direction='in', name=''):
        return {'id': mid, 'peer_key': key, 'peer_name': '对端', 'direction': direction, 'kind': kind,
                'text': text, 'status': status, 'sender': {}, 'file_name': name,
                'file_path': f'C:/inbox/{name}' if name else '', 'file_size': 20 if name else 0,
                'done_bytes': 8, 'read_at': None, 'created_at': 1, 'updated_at': 1, 'error': ''}

    messages = {'device-one': [row('incoming', text='甲设备的消息'),
                               row('received-file', kind='file', name='已收到.txt'),
                               row('moving-file', kind='file', name='传输中.txt', status='receiving')],
                'device-two': [row('history', key='device-two', text='乙设备的历史', direction='out')]}
    messages['device-two'].extend(row(f'old-{i}', key='device-two', text=f'历史 {i}', direction='out') for i in range(36))

    async def fixture(route):
        request = route.request
        path = urlsplit(request.url).path.removeprefix(ADMIN)
        if path == 'messages':
            await route.fulfill(json=peers)
        elif path == 'files/upload':
            assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
            assert '跨会话.txt' in request.post_data
            upload_started.set()
            await finish_upload.wait()
            await route.fulfill(json={'path': 'C:/uploads/fixture.txt', 'name': '跨会话.txt', 'size': 1})
        elif path.startswith('transfers/'):
            writes.append((path, None))
            if path.endswith('/download'):
                assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                await route.fulfill(body='fixture', content_type='text/plain')
            else:
                if path.endswith('/cancel'):
                    next(item for item in messages['device-one'] if item['id'] == 'moving-file')['status'] = 'cancelled'
                await route.fulfill(json={})
        elif path.startswith('messages/'):
            _, key, *action = path.split('/')
            if not action:
                await route.fulfill(json=messages[key])
            else:
                result = await device_write(request, path, key, action[0])
                await route.fulfill(json=result)
        else:
            return False
        return True

    async def device_write(request, path, key, action):
        payload = request.post_data_json if request.post_data else None
        writes.append((path, payload))
        if action == 'read':
            for item in messages[key]:
                item['read_at'] = 2
        elif action == 'text':
            sent = row('sent', text=payload['text'], status='sent', direction='out')
            messages[key].append(sent)
            return sent
        elif action == 'speedtest':
            return {'rtt_ms': {'min': 5, 'avg': 7}, 'streams': {'download': 4, 'upload': 2},
                    'download_mbps': {'single': 12, 'parallel': 20}, 'upload_mbps': {'single': 8, 'parallel': 10}}
        return {}

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/device/device-one', wait_until='commit')
    panel = page.get_by_role('region', name='设备消息')
    await expect(panel.get_by_text('甲设备的消息')).to_be_visible()
    await expect(panel.locator('.stream')).to_have_attribute('data-overflow', 'false')
    if capture:
        await capture_conversation_control(panel, capture, 'device-messages', directory='lingnet-session-panels')
    assert ('messages/device-one/read', None) in writes
    composer = panel.get_by_role('textbox', name='消息内容')
    await composer.fill('文字测试')
    await composer.press('Enter')
    await expect(panel.get_by_text('文字测试', exact=True)).to_be_visible()
    assert ('messages/device-one/text', {'text': '文字测试'}) in writes

    await panel.get_by_role('button', name='测速', exact=True).click()
    await expect(panel.get_by_text('延迟 5ms', exact=False)).to_be_visible()
    await expect(panel.get_by_role('progressbar', name='传输中.txt')).to_have_attribute('value', '40')
    await panel.get_by_role('button', name='取消', exact=True).click()
    await expect(panel.get_by_text('已取消', exact=True)).to_be_visible()
    async with page.expect_download() as downloaded:
        await panel.get_by_role('button', name='下载', exact=True).click()
    assert (await downloaded.value).suggested_filename == '已收到.txt'
    async with page.expect_response(lambda r: r.url.endswith('/received-file/reveal')):
        await panel.get_by_role('button', name='在文件夹中显示').click()

    await panel.get_by_role('button', name='文件', exact=False).filter(has_text='⌄').click()
    await panel.get_by_role('button', name='从对方取回…').click()
    dialog = panel.get_by_role('dialog', name='从 甲设备 取回')
    await dialog.get_by_role('textbox', name='绝对路径').fill('C:/fixture/remote.txt')
    async with page.expect_response(lambda r: r.url.endswith('/device-one/fetch')):
        await dialog.get_by_role('button', name='确定').click()
    assert ('messages/device-one/fetch', {'path': 'C:/fixture/remote.txt'}) in writes

    await composer.fill('甲设备草稿')
    await composer.evaluate("""element => {
      const transfer = new DataTransfer()
      transfer.items.add(new File(['x'], '跨会话.txt', {type: 'text/plain'}))
      element.dispatchEvent(new ClipboardEvent('paste', {clipboardData: transfer, bubbles: true, cancelable: true}))
    }""")
    await asyncio.wait_for(upload_started.wait(), 10)
    await expect(panel.get_by_text('读入本机')).to_be_visible()
    await page.evaluate("location.hash = 'sessions/device/device-two'")
    await expect(panel.get_by_text('乙设备的历史')).to_be_visible()
    await expect(panel.locator('.stream')).to_have_attribute('data-overflow', 'true')
    assert await panel.locator('.stream').evaluate("""box => {
      const styles = getComputedStyle(box)
      const height = box.clientHeight - parseFloat(styles.paddingTop) - parseFloat(styles.paddingBottom)
      return Math.abs(parseFloat(getComputedStyle(box, '::after').height) - height * 0.2) < 2
    }""")
    await expect(composer).to_be_disabled()
    await expect(composer).to_have_value('')
    async with page.expect_response(lambda r: r.url.endswith('/device-one/file')):
        finish_upload.set()
    assert ('messages/device-one/file', {'path': 'C:/uploads/fixture.txt', 'text': ''}) in writes
    assert not any(path.startswith('messages/device-two/') for path, _ in writes)
    await expect(panel.get_by_text('甲设备的消息')).to_have_count(0)

    upload_started.clear()
    finish_upload.clear()
    await page.evaluate("location.hash = 'sessions/device/device-one'")
    await expect(composer).to_be_enabled()
    await panel.locator('input[type=file]').set_input_files({'name': '跨会话.txt', 'mimeType': 'text/plain', 'buffer': b'x'})
    await asyncio.wait_for(upload_started.wait(), 10)
    await page.get_by_role('button', name='账号：lingnet-fixture').click()
    async with page.expect_event('requestfailed', lambda r: r.url.endswith('/files/upload')):
        await page.get_by_role('menuitem', name='退出登录').click()
    finish_upload.set()
    await expect(panel).to_have_count(0)
    assert sum(path == 'messages/device-one/file' for path, _ in writes) == 1
    assert not fallbacks, fallbacks
    await page.close()


async def check_combos(browser, width=1280, phase=None):
    page = await browser.new_page(viewport={'width': width, 'height': 900}, has_touch=width < 500)
    discoverable = [f'gpt-test-{index:03d}' for index in range(1, 188)]
    channel = {'id': 'fixture-api', 'provider': 'fixture-provider', 'provider_label': '测试供应',
               'label': '测试供应', 'kind': 'openai_compatible', 'protocols': ['openai'],
               'supplier_group': 'fixture-provider', 'supplier_group_label': '测试供应',
               'models': ['gpt-5', 'gpt-4'], 'default_model': 'gpt-5', 'key_hint': '•••',
               'base_url': 'https://example.invalid/v1', 'model_catalog': {'available': discoverable, 'updated_at': 9999999999},
               'model_families': [{'family': 'GPT', 'enabled': True, 'models': discoverable}]}
    account = {'id': 'fixture-gpt', 'provider': 'fixture-provider', 'provider_label': '测试供应',
               'label': 'gpt', 'kind': 'account', 'harness': 'codex', 'protocols': [], 'models': [],
               'default_model': '', 'key_hint': '', 'base_url': '', 'supplier_group': 'fixture-provider',
               'supplier_group_label': '测试供应', 'supplier_name': 'gpt', 'supplier_label': '测试供应 gpt'}
    opencode_go = {'id': 'fixture-go', 'provider': 'fixture-go', 'provider_label': 'OpenCode Go',
                   'label': 'OpenCode Go', 'kind': 'openai_compatible', 'protocols': ['openai'], 'models': [],
                   'default_model': '', 'key_hint': '•••', 'base_url': 'https://example.invalid/v1',
                   'supplier_group': 'fixture-opencode', 'supplier_group_label': 'OpenCode',
                   'supplier_name': 'go', 'supplier_label': 'OpenCode go'}
    opencode_free = {'id': 'fixture-free', 'provider': 'fixture-free', 'provider_label': 'OpenCode 免费',
                     'label': 'OpenCode 免费', 'kind': 'builtin', 'harness': 'opencode', 'protocols': [], 'models': [],
                     'default_model': '', 'key_hint': '', 'base_url': '', 'supplier_group': 'fixture-opencode',
                     'supplier_group_label': 'OpenCode', 'supplier_name': '免费', 'supplier_label': 'OpenCode 免费'}
    app = {'id': 'fixture-app', 'label': '应用甲', 'harness': 'codex', 'family': 'GPT', 'model': 'gpt-5',
           'resource': 'fixture-api', 'error': '', 'chosen': {'model': 'gpt-5', 'resource': 'fixture-api'},
           'options': {'harness': ['codex'], 'family': ['GPT'], 'model': ['gpt-5', 'gpt-4'], 'resource': ['fixture-api']}}
    family = [{'id': 'gpt-5', 'enabled': True}, {'id': 'gpt-4', 'enabled': True}]
    view = {'apps': [app], 'editable': True, 'source': '测试宿主', 'cli': 'lingnet', 'errors': [],
            'harnesses': [{'id': 'codex', 'label': 'Codex', 'installed': True, 'path': 'fixture', 'version': '1',
                           'group': 'agent', 'protocols': ['openai'], 'account': None}],
            'resources': [channel, account, opencode_go, opencode_free],
            'models': ['gpt-5', 'gpt-4'], 'families': ['GPT'], 'shown_families': ['GPT'],
            'all_families': ['GPT'], 'family_models': {'GPT': family}, 'served': {'codex': ['gpt-5', 'gpt-4']},
            'harness_families': {'codex': 'GPT'}, 'defaults': {}, 'tries': {}, 'layout': {},
            'routes': {'@GPT': {'cells': {'codex': ['fixture-api']}}, 'gpt-4': {'cells': {}}},
            'options': {'@GPT': {'codex': [{'resource': 'fixture-api', 'status': 'ok', 'verification': 'passed'}]},
                        'gpt-4': {'codex': [{'resource': 'fixture-api', 'status': 'ok', 'verification': 'unverified'}]}}}
    view['harnesses'].extend({**view['harnesses'][0], 'id': f'fixture-{idx}', 'label': f'Harness {idx}'} for idx in range(1, 4))
    writes, runtime_modules = [], []
    page.on('request', lambda request: runtime_modules.append(request.url) if VUE_RUNTIME.search(request.url) else None)

    async def fixture(route):
        request = route.request
        path = unquote(urlsplit(request.url).path.removeprefix(ADMIN))
        if path == 'combos':
            await route.fulfill(json=view)
            return True
        if not path.startswith('combos/'):
            return False
        payload = request.post_data_json if request.post_data else None
        writes.append((path, payload))
        result = {'ok': True}
        if path == 'combos/apps/fixture-app':
            app['chosen'] = payload
            app['model'] = payload.get('model', 'gpt-5')
        elif path == 'combos/routes/gpt-4':
            view['routes']['gpt-4'] = payload
        elif path == 'combos/try':
            if sum(item[0] == path for item in writes) == 1:
                result = {'ok': False, 'detail': '测试供应未通过', 'seconds': 1}
            else:
                result = {'ok': True, 'detail': '', 'seconds': 1}
                view['options']['gpt-4']['codex'][0]['verification'] = 'passed'
        elif path == 'combos/family-models/GPT':
            view['family_models']['GPT'] = [{'id': model, 'enabled': model in payload['enabled']} for model in payload['order']]
        elif path == 'combos/providers/fixture-provider/enabled':
            channel['disabled'] = not payload['enabled']
        elif path == 'combos/keywire':
            wrapped = await page.evaluate("""async jwk => {
              const key = await crypto.subtle.importKey('jwk', jwk, {name:'RSA-OAEP',hash:'SHA-256'},false,['encrypt']);
              const data = await crypto.subtle.encrypt({name:'RSA-OAEP'}, key, new Uint8Array(32).fill(7));
              return btoa(String.fromCharCode(...new Uint8Array(data)));
            }""", payload['public_key'])
            result = {'sid': 'fixture-box', 'key': wrapped}
        await route.fulfill(json=result)
        return True

    _, bridge = await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#combos', wait_until='commit')
    panel = page.get_by_role('region', name='AI 搭配')
    app_model = panel.get_by_role('combobox', name='应用甲 模型')
    await expect(app_model).to_be_visible()
    await page.wait_for_function("""() => {
      const table = document.querySelector('[aria-label="模型搭配表"]');
      if (!table?.firstElementChild) return false;
      const overflow = table.firstElementChild.scrollWidth > table.clientWidth + 1;
      const tail = parseFloat(table.style.getPropertyValue('--combo-tail'));
      return overflow === (window.innerWidth <= 640) && Math.abs(tail - (overflow ? table.clientWidth * .2 : 0)) < 1;
    }""")
    supply = panel.get_by_role('region', name='供应', exact=True)
    await expect(supply.locator('h3')).to_have_count(0)
    await expect(supply.get_by_role('columnheader', name='供应', exact=True)).to_be_visible()
    await expect(supply.get_by_role('button', name='测试供应 2', exact=True)).to_be_visible()
    await expect(supply.get_by_role('button', name='api', exact=True)).to_be_visible()
    await expect(supply.get_by_text('gpt', exact=True)).to_be_visible()
    await expect(supply.get_by_role('button', name='OpenCode 2', exact=True)).to_be_visible()
    await expect(supply.get_by_role('button', name='go', exact=True)).to_be_visible()
    await expect(supply.get_by_text('免费', exact=True)).to_be_visible()
    # 坐标各占一格：列字母在表头，行号从 1 开始；移除键平时隐藏，悬停这一行才出现。
    await expect(panel.get_by_role('columnheader', name='A', exact=True)).to_be_visible()
    await expect(panel.get_by_role('columnheader', name='B', exact=True)).to_be_visible()
    await expect(panel.locator('.combo-row-number').first).to_have_text('1')
    remove = panel.get_by_role('button', name='移除 gpt-4')
    await expect(remove).to_have_css('opacity', '0')
    if width >= 500:
        await panel.get_by_role('button', name='gpt-4 · Codex · B2').hover()
        await expect(remove).to_have_css('opacity', '1')
    if phase:
        images = Path(os.environ['TEMP']) / 'codeyun' / 'combos'
        images.mkdir(parents=True, exist_ok=True)
        await panel.screenshot(path=images / f'{phase}-hover-{width}.png', animations='disabled')
        await page.mouse.move(0, 0)
        await expect(remove).to_have_css('opacity', '0')
        await panel.screenshot(path=images / f'{phase}-idle-{width}.png', animations='disabled')
    # 同父节点下的多个独立供应各管各的开关，不能用一个父开关只改到第一项。
    await expect(supply.get_by_role('switch', name='OpenCode go 启用', exact=True)).to_be_visible()
    await expect(supply.get_by_role('switch', name='OpenCode 免费 启用', exact=True)).to_be_visible()
    tag = supply.get_by_role('button', name='GPT 187', exact=True)
    preview = page.get_by_role('region', name='GPT 供应型号')
    if width >= 500:
        await tag.hover()
    else:
        await tag.focus()
        await tag.press('ArrowDown')
    await expect(preview.get_by_text('gpt-test-001', exact=True)).to_be_visible()
    assert await preview.evaluate("el => { const r = el.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth }")
    await preview.get_by_role('button', name='下一页').click()
    await expect(preview.get_by_text('gpt-test-001', exact=True)).to_have_count(0)
    search = preview.get_by_role('searchbox', name='搜索模型')
    await search.fill('TEST-187')
    await expect(preview.get_by_role('listitem')).to_have_text(['gpt-test-187'])
    await search.fill('无匹配')
    await expect(preview.get_by_text('没有匹配的模型')).to_be_visible()
    await search.press('Escape')
    await expect(preview).to_have_count(0)
    await expect(tag).to_be_focused()
    await (tag.tap() if width < 500 else tag.click())
    family_settings = page.get_by_role('dialog', name='测试供应 · 模型家族')
    await expect(family_settings).to_be_visible()
    await family_settings.get_by_role('button', name='关闭').click()
    await expect(family_settings).to_have_count(0)
    await app_model.select_option('gpt-4')
    await expect(app_model.locator('option:checked')).to_have_text('gpt-4')
    assert ('combos/apps/fixture-app', {'model': 'gpt-4'}) in writes
    await app_model.select_option('')
    await expect(app_model.locator('option:checked')).to_have_text('gpt-5')
    assert ('combos/apps/fixture-app', {}) in writes

    cell = panel.get_by_role('button', name='gpt-4 · Codex · B2')
    await expect(cell).to_have_attribute('data-inherited', 'true')
    await cell.click()
    editor = page.get_by_role('dialog', name='B2 · gpt-4 · Codex')
    checkbox = editor.get_by_role('checkbox', name='测试供应')
    await checkbox.click()
    await expect(editor.get_by_role('alert')).to_have_text('测试供应未通过')
    assert not any(path == 'combos/routes/gpt-4' for path, _ in writes)
    await expect(checkbox).to_be_enabled()
    await checkbox.click()
    await expect(checkbox).to_be_checked()
    assert ('combos/try', {'model': 'gpt-4', 'harness': 'codex', 'resource': 'fixture-api', 'force': False}) in writes
    assert ('combos/routes/gpt-4', {'cells': {'codex': ['fixture-api']}}) in writes
    await editor.get_by_role('button', name='关闭').click()
    await expect(cell).to_have_attribute('data-inherited', 'false')

    await panel.get_by_role('button', name='GPT', exact=True).first.click()
    catalog = page.get_by_role('dialog', name='GPT 型号')
    await catalog.get_by_role('checkbox', name='gpt-4').click()
    await expect(catalog.get_by_role('checkbox', name='gpt-4')).not_to_be_checked()
    assert ('combos/family-models/GPT', {'order': ['gpt-5', 'gpt-4'], 'enabled': ['gpt-5']}) in writes
    await page.keyboard.press('Escape')
    await expect(catalog).to_have_count(0)

    provider = panel.get_by_role('switch', name='测试供应 启用')
    await provider.click()
    await expect(provider).not_to_be_checked()
    assert ('combos/providers/fixture-provider/enabled', {'enabled': False}) in writes
    await panel.get_by_role('button', name='+ 新增', exact=True).click()
    channel_editor = page.get_by_role('dialog', name='新供应')
    await channel_editor.get_by_role('textbox', name='名称').fill('新通道')
    await channel_editor.get_by_role('textbox', name='地址').fill('https://example.invalid/v1')
    await channel_editor.get_by_label('Key', exact=True).fill('dummy-key-do-not-send-cleartext')
    await channel_editor.get_by_role('textbox', name='模型', exact=True).fill('gpt-4')
    await channel_editor.get_by_role('button', name='保存', exact=True).click()
    await expect(channel_editor).to_have_count(0)
    saved = next(payload for path, payload in writes if path == 'combos/channels/_new')
    assert saved['key_box']['sid'] == 'fixture-box' and saved['key_box']['tag']
    assert 'dummy-key-do-not-send-cleartext' not in repr(saved) and saved['default_model'] == 'gpt-4'
    assert not bridge and not runtime_modules, (bridge, runtime_modules)
    await page.close()


async def check_new_session_control(browser, phase=None):
    for width in (1440, 390) if phase else (1440,):
        page = await browser.new_page(viewport={'width': width, 'height': 860}, has_touch=width == 390)
        folder = {'id': 'chooser', 'name': '会话类型测试', 'permission': 'manage', 'settings': {'harness': 'codex'}}
        readonly = {'id': 'chooser-read', 'name': '只读类型分组', 'permission': 'read'}
        session = {'id': 'chooser-session', 'name': '当前测试会话', 'ai': 'codex', 'group': 'web', 'folder': folder['id'],
                   'cwd': '', 'status': 'idle', 'updated_at': 1, 'control': False}
        saved = []
        await page.add_init_script("localStorage.setItem('lingnet:sessions:opened-shared:/api', '[\"chooser-read\"]')")

        async def fixture(route):
            request = route.request
            path = urlsplit(request.url).path.removeprefix(ADMIN)
            if path == 'sessions':
                result = {'web': [session], 'terminal': [], 'auto': [], 'folders': [folder, readonly], 'terminal_label': '终端'}
            elif path == 'chat':
                result = [{'id': key, 'label': label, 'cwd': '', 'available': available, 'executable': 'fixture',
                           'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}
                          for key, label, available in [('codex', 'Codex', True), ('claude-code', 'Claude Code', True),
                                                        ('dsh', 'DeepSeek', False)]]
            elif path == 'sessions/folders/chooser/settings' and request.method == 'PUT':
                assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                folder['settings'] = request.post_data_json
                saved.append(folder['settings'])
                result = {'settings': folder['settings']}
            elif path.endswith('/messages'):
                result = {'items': [], 'start': 0, 'total': 0, 'active_run': None}
            elif path.endswith('/settings'):
                result = {'settings': {}}
            elif path.endswith('/channels'):
                result = {'channels': [], 'auto': {}}
            elif path.startswith('outbox/'):
                result = {'items': [], 'paused': False}
            else:
                return False
            await route.fulfill(json=result)
            return True

        try:
            await attach(page, collection=fixture)
            await page.goto(BASE + PATH + '#sessions/codex/chooser-session', wait_until='commit')
            if width == 390:
                await page.get_by_role('button', name='会话', exact=True).click()
            group = page.locator('.group-head').filter(has_text='会话类型测试')
            control = group.locator('.new-session')
            arrow = control.get_by_role('button', name='选择新会话类型', exact=True)
            primary = control.get_by_role('button', name='新建 Codex 会话', exact=True)
            await expect(primary).to_be_enabled()
            if width == 1440:
                await group.hover()
            if phase:
                images = Path(os.environ['TEMP']) / 'codeyun' / 'new-session-control'
                images.mkdir(parents=True, exist_ok=True)
                await control.screenshot(path=images / f'{phase}-control-{width}.png', animations='disabled')
            await arrow.click()
            menu = page.locator('.new-session-menu:visible')
            option = menu.get_by_text('Claude Code', exact=True)
            await expect(option).to_be_visible()
            if phase:
                await menu.screenshot(path=images / f'{phase}-menu-{width}.png', animations='disabled')
            if phase == 'before':
                continue
            await expect(menu.get_by_role('menuitemradio', name='Codex')).to_have_attribute('aria-checked', 'true')
            await expect(menu.get_by_role('menuitemradio', name='DeepSeek')).to_be_disabled()
            await arrow.press('Escape')
            await expect(menu).to_have_count(0)
            await expect(arrow).to_be_focused()
            if width == 1440:
                await arrow.press('ArrowDown')
                await expect(menu.get_by_role('menuitemradio', name='Codex')).to_be_focused()
                await group.locator('.head-label').click(button='right')
                await expect(menu).to_have_count(0)
                await expect(page.get_by_role('menu', name='分组菜单')).to_be_visible()
                await page.keyboard.press('Escape')
            if width == 390:
                await open_by_long_press(page, primary, option)
            else:
                await primary.click(button='right')
            await expect(option).to_be_visible()
            assert not saved
            async with page.expect_response('**/sessions/folders/chooser/settings'):
                await option.click()
            assert saved == [{'harness': 'claude-code'}]
            await expect(page).to_have_url(re.compile(r'#sessions/codex/chooser-session$'))
            await expect(menu).to_have_count(0)
            readonly_group = page.locator('.group-head').filter(has_text='只读类型分组')
            await expect(readonly_group).to_be_visible()
            await expect(readonly_group.locator('.new-session')).to_have_count(0)
            await control.get_by_role('button', name='新建 Claude Code 会话', exact=True).press('Enter')
            await expect(page.get_by_role('textbox', name='消息')).to_be_visible()
            await expect(page).to_have_url(re.compile(r'#sessions/claude-code/new/'))
        finally:
            await page.close()


async def check_sidebar_menus(browser, phase=None, feedback_capture=None):
    for width in (1440, 390) if phase or feedback_capture else (1440,):
        page = await browser.new_page(viewport={'width': width, 'height': 860}, has_touch=width == 390)
        owner = {'id': 'owner', 'name': '当前用户', 'superuser': False}
        folders = [{'id': 'menu-manage', 'name': '可管理分组', 'permission': 'manage', 'owner': 'owner',
                    'settings': {'harness': 'codex'}},
                   {'id': 'menu-read', 'name': '只读分组', 'permission': 'read', 'owner': 'guest'},
                   {'id': 'menu-hidden', 'name': '隐藏的分组', 'permission': 'manage', 'owner': 'owner'}]
        session = {'id': 'menu-session', 'name': '测试菜单会话', 'ai': 'codex', 'group': 'web', 'folder': 'menu-manage',
                   'cwd': '', 'status': 'idle', 'updated_at': 1, 'control': False}
        sort_edits, folder_deletes, folder_orders = [], [], []
        await page.add_init_script("localStorage.setItem('lingnet:sessions:hidden-folders:/api', '[\"menu-hidden\"]')")
        await page.add_init_script("localStorage.setItem('lingnet:sessions:opened-shared:/api', '[\"menu-read\"]')")
        if phase != 'before' and width == 1440:
            await page.add_init_script("""localStorage.setItem('lingnet:session-drafts:/api', JSON.stringify([
              {id:'menu-draft', ai:'codex', folder:'menu-manage', name:'测试菜单草稿', cwd:'', at:Date.now()}
            ])); localStorage.setItem('lingnet:chat:codex:draft:new/menu-draft', '待删除的测试正文')""")

        async def fixture(route):
            path = urlsplit(route.request.url).path.removeprefix(ADMIN)
            if path == 'sessions':
                result = {'web': [session], 'terminal': [], 'auto': [], 'folders': folders, 'viewer': owner,
                          'terminal_label': '终端', 'users': [owner]}
            elif path == 'chat/codex/sessions/menu-session/messages' and feedback_capture:
                result = {'items': [{'kind': 'user', 'text': '复制测试提问', 'mid': 'copy-question'}],
                          'start': 0, 'total': 1, 'active_run': None}
            elif path == 'chat':
                result = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                           'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
            elif path.endswith('/messages'):
                result = {'items': [], 'start': 0, 'total': 0, 'active_run': None}
            elif path.endswith('/settings'):
                result = {'settings': {}}
            elif path.endswith('/channels'):
                result = {'channels': [], 'auto': {}}
            elif path.startswith('outbox/'):
                result = {'items': [], 'paused': False}
            elif path == 'sessions/folders/menu-manage' and route.request.method == 'DELETE':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                folder_deletes.append(path)
                await route.fulfill(status=403, json={'detail': '测试拒绝删除分组'})
                return True
            elif path in ('sessions/folder-sort', 'sessions/web-order') and route.request.method == 'PUT':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                if path == 'sessions/folder-sort':
                    sort_edits.append(route.request.post_data_json)
                result = {'ok': True}
            elif path == 'sessions/folders/order' and route.request.method == 'PUT':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                ids = route.request.post_data_json['ids']
                folder_orders.append(ids)
                folders.sort(key=lambda folder: ids.index(folder['id']))
                result = {'ok': True}
            else:
                return False
            await route.fulfill(json=result)
            return True

        async def capture(menu, name):
            if phase:
                folder = Path(os.environ['TEMP']) / 'codeyun' / 'sidebar-menus'
                folder.mkdir(parents=True, exist_ok=True)
                await menu.screenshot(path=folder / f'{phase}-{name}-{width}.png', animations='disabled')

        try:
            await attach(page, collection=fixture)
            await page.goto(BASE + PATH + '#sessions/codex/menu-session', wait_until='commit')
            if width == 390:
                await page.get_by_role('button', name='会话', exact=True).click()
            group = page.locator('.group-head').filter(has_text='可管理分组')
            if feedback_capture:
                if width == 1440:
                    composer = page.get_by_role('textbox', name='消息', exact=True)
                    await composer.fill('原有草稿')
                    copy = page.get_by_role('button', name='复制并修改提问')
                    await page.locator('.user-bubble').hover()
                    await copy.click()
                    draft_prompt = page.get_by_role('dialog', name='复制并修改提问')
                    await draft_prompt.get_by_role('button', name='取消').click()
                    await expect(composer).to_have_value('原有草稿')
                    await page.locator('.user-bubble').hover()
                    await copy.click()
                    await draft_prompt.get_by_role('button', name='替换草稿').click()
                    await expect(composer).to_have_value('复制测试提问')

                async def open_confirmation():
                    await group.click(button='right')
                    await page.get_by_role('menuitem', name='删除分组', exact=True).click()
                    dialog = page.get_by_role('dialog', name='删除分组')
                    await expect(dialog.get_by_text('删除“可管理分组”并将组内 1 个会话移入归档？')).to_be_visible()
                    return dialog

                confirmation = await open_confirmation()
                card = page.locator('.el-message-box, dialog.lingnet-feedback-dialog')
                await capture_conversation_control(card, feedback_capture, f'confirm-{width}', directory='lingnet-host-feedback')
                await page.keyboard.press('Escape')
                await expect(confirmation).not_to_be_visible()
                assert not folder_deletes
                confirmation = await open_confirmation()
                await confirmation.get_by_role('button', name='归档并删除').click()
                toast = page.get_by_text('测试拒绝删除分组', exact=True)
                await expect(toast).to_be_visible()
                assert len(folder_deletes) == 1
                notice = page.locator('.el-message, .lingnet-feedback-notice').filter(has=toast)
                await capture_conversation_control(notice, feedback_capture, f'notice-{width}', directory='lingnet-host-feedback')
                continue
            sort = page.get_by_role('menuitem', name='排序', exact=True)
            await group.click(button='right')
            await expect(sort).to_be_visible()
            await capture(page.get_by_role('menu').filter(has=sort), 'group')
            await sort.click()
            ordering = page.get_by_role('menu', name='排序', exact=True)
            await expect(ordering.get_by_role('menuitemradio', name='升序')).to_be_visible()
            await expect(ordering.get_by_role('menuitemradio', name='创建时间')).to_have_attribute('aria-checked', 'true')
            await capture(ordering, 'sort')
            if phase != 'before' and width == 1440:
                await ordering.get_by_role('menuitemradio', name='创建时间').focus()
                await page.keyboard.press('ArrowLeft')
                await expect(ordering).to_have_count(0)
                await expect(sort).to_be_focused()
                await page.keyboard.press('ArrowRight')
                await expect(ordering.get_by_role('menuitemradio', name='创建时间')).to_be_focused()
                updated = ordering.get_by_role('menuitemradio', name='更新时间')
                await page.keyboard.press('ArrowDown')
                await expect(updated).to_be_focused()
                async with page.expect_response('**/sessions/folder-sort'):
                    await page.keyboard.press('Enter')
                assert sort_edits == [{'folder': 'menu-manage', 'sort': 'updated-asc'}]
                await expect(sort).to_have_count(0)
            else:
                await page.mouse.click(4, 4)
            readonly = page.locator('.group-head').filter(has_text='只读分组')
            await readonly.click(button='right')
            await expect(page.get_by_role('menuitem', name='隐藏分组', exact=True)).to_be_visible()
            await expect(page.get_by_role('menuitem', name='删除分组', exact=True)).to_have_count(0)
            await expect(page.get_by_role('menuitem', name='分享权限...', exact=True)).to_have_count(0)

            row = page.locator('a.row').filter(has_text='测试菜单会话')
            copy = page.get_by_role('menuitem', name='复制ID', exact=True)
            if width == 390 and phase != 'before':
                await open_by_long_press(page, row, copy)
            else:
                await row.click(button='right')
            await expect(copy).to_be_visible()
            await capture(page.get_by_role('menu').filter(has=copy), 'row')
            if phase != 'before':
                await page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
                await copy.click()
                assert await page.evaluate('navigator.clipboard.readText()') == 'menu-session'
            else:
                await page.mouse.click(4, 4)

            await page.locator('.side .list:visible').click(button='right', position={'x': 6, 'y': 180})
            show = page.get_by_role('checkbox', name='隐藏的分组', exact=True)
            await expect(show).to_be_visible()
            await capture(page.get_by_role('menu').filter(has=show), 'background')
            await show.check()
            await expect(show).to_be_checked()
            await expect(page.locator('.group-head').filter(has_text='隐藏的分组')).to_be_visible()
            if phase != 'before':
                await page.keyboard.press('Escape')
                await expect(show).to_have_count(0)
                if width == 1440:
                    draft = page.locator('a.draft-row:visible').filter(has_text='测试菜单草稿')
                    await draft.click(button='right')
                    await page.get_by_role('menuitem', name='删除草稿', exact=True).click()
                    await expect(draft).to_have_count(0)
                    assert await page.evaluate("localStorage.getItem('lingnet:chat:codex:draft:new/menu-draft')") is None
            if phase is None and width == 1440:
                await expect(readonly.get_by_role('button', name='只读分组')).to_have_attribute('draggable', 'false')
                target = page.locator('.group-head').filter(has_text='隐藏的分组')
                bounds = await target.bounding_box()
                assert bounds
                async with page.expect_response('**/sessions/folders/order'):
                    await group.get_by_role('button', name='可管理分组').drag_to(target, target_position={
                        'x': bounds['width'] / 2, 'y': bounds['height'] - 3,
                    })
                assert folder_orders == [['menu-read', 'menu-hidden', 'menu-manage']], folder_orders
        finally:
            await page.close()


async def capture_sidebar_dialog(dialog, phase, name, width):
    if phase:
        folder = Path(os.environ['TEMP']) / 'codeyun' / 'sidebar-dialogs'
        folder.mkdir(parents=True, exist_ok=True)
        await dialog.screenshot(path=folder / f'{phase}-{name}-{width}.png', animations='disabled')


async def check_folder_dialogs(browser, phase=None, width=1280):
    page = await browser.new_page(viewport={'width': width, 'height': 900}, has_touch=True)
    folder = {'id': 'fixture-folder', 'name': '迁移分组', 'owner': 'owner', 'permission': 'manage', 'default_cwd': ''}
    users = [{'id': uid, 'name': name, 'superuser': admin}
             for uid, name, admin in [('owner', '分组拥有者', False), ('guest', '阅读成员', False), ('root', '后台超管', True)]]
    members = {'manage': ['owner'], 'edit': [], 'read': ['guest']}
    web = [{'id': sid, 'name': name, 'ai': 'codex', 'group': 'web', 'folder': folder['id'], 'cwd': '',
            'updated_at': 1, 'status': 'idle', 'run_id': None, 'pid': None, 'control': False}
           for sid, name in [('source', '来源会话'), ('child', '原有子会话'), ('target', '目标会话')]]
    web[1]['parent'] = {'ai': 'codex', 'id': 'source'}
    reads, writes = [], []
    allow_permissions = False
    await page.add_init_script("""(() => {
      const key = 'lingnet:sessions:folder-writes:/api';
      const mutation = (folder,cwd) => [{kind:'directory',folder,cwd}];
      localStorage.setItem(key, JSON.stringify(mutation('fixture-folder','C:/unscoped')));
      localStorage.setItem(`${key}:v2:another-user`, JSON.stringify(mutation('fixture-folder','C:/other-account')));
      localStorage.setItem(`${key}:v2:owner`, JSON.stringify(mutation('fixture-folder','C:/restored')));
      localStorage.setItem('lingnet:directories:recent', JSON.stringify(['C:/unscoped-recent']));
      localStorage.setItem('lingnet:directories:v2:recent:another-user', JSON.stringify(['C:/foreign-recent']));
    })()""")

    async def fixture(route):
        request = route.request
        parsed = urlsplit(request.url)
        path = parsed.path.removeprefix(ADMIN)
        method = request.method
        if path == 'sessions':
            await route.fulfill(json={'web': web, 'terminal': [], 'auto': [], 'folders': [folder],
                                      'terminal_label': '终端', 'viewer': users[0], 'users': users})
        elif path == 'sessions/folders/fixture-folder/permissions':
            if method == 'GET':
                reads.append(path)
                if not allow_permissions:
                    await route.fulfill(status=403, json={'detail': '当前访问被拒绝'})
                    return True
            else:
                writes.append((path, request.post_data_json))
                members.update(request.post_data_json)
            await route.fulfill(json={'id': folder['id'], 'permissions': members, 'owner': 'owner'})
        elif path == 'sessions/folders/fixture-folder/directory':
            body = request.post_data_json
            writes.append((path, body))
            folder['default_cwd'] = body['cwd']
            await route.fulfill(json={'id': folder['id'], 'default_cwd': folder['default_cwd']})
        elif path == 'directories/projects':
            await route.fulfill(json={'paths': ['C:/project']})
        elif path == 'directories':
            address = parse_qs(parsed.query).get('path', [''])[0]
            reads.append((path, address))
            if address == 'bad-path':
                await route.fulfill(status=422, json={'detail': '目录无效'})
            else:
                address = address or 'C:/'
                await route.fulfill(json={'path': address, 'root': 'C:/', 'parent': 'C:/', 'truncated': False,
                                          'breadcrumbs': [], 'roots': [{'name': 'C:', 'path': 'C:/'}],
                                          'directories': [{'name': '项目子目录', 'path': 'C:/project/child'}]})
        elif path == 'sessions/codex/source/placement':
            body = request.post_data_json
            writes.append((path, body))
            web[0]['parent'] = body['parent']
            await route.fulfill(json={'ok': True})
        else:
            return False
        return True

    await attach(page, collection=fixture)
    async with page.expect_response(lambda r: r.url.endswith('/fixture-folder/directory') and r.request.method == 'PUT'):
        await page.goto(BASE + PATH + '#sessions', wait_until='commit')
    if width == 390:
        await page.get_by_role('button', name='会话', exact=True).click()
    directory_write = 'sessions/folders/fixture-folder/directory'
    assert writes == [(directory_write, {'cwd': 'C:/restored'})]

    group = page.locator('.group-head').filter(has_text='迁移分组')
    await group.click(button='right')
    await page.get_by_text('分享权限...', exact=True).click()
    access = page.get_by_role('dialog', name='分享「迁移分组」')
    await expect(access.get_by_role('alert')).to_contain_text('当前访问被拒绝')
    await expect(access.get_by_role('button', name='保存')).to_be_disabled()
    allow_permissions = True
    await access.get_by_role('button', name='重试').click()
    await expect(access.get_by_text('分组拥有者')).to_be_visible()
    await capture_sidebar_dialog(access, phase, 'permissions', width)
    editor = access.get_by_role('combobox', name='编辑：添加成员')
    await editor.click()
    await expect(access.get_by_role('option', name='后台超管')).to_have_count(0)
    await editor.fill('GUEST')
    await editor.press('Enter')
    await expect(access.get_by_role('button', name='移除编辑权限：阅读成员')).to_be_visible()
    await expect(access.get_by_role('button', name='移除只读权限：阅读成员')).to_have_count(0)
    async with page.expect_response(lambda r: r.url.endswith('/fixture-folder/permissions') and r.request.method == 'PUT'):
        await access.get_by_role('button', name='保存').click()
    assert members == {'manage': ['owner'], 'edit': ['guest'], 'read': []}

    await group.click(button='right')
    await page.get_by_text('工作目录...', exact=True).click()
    directory = page.get_by_role('dialog', name='工作目录')
    editor = directory.get_by_role('textbox', name='目录路径')
    await expect(editor).to_have_value('C:/restored')
    await capture_sidebar_dialog(directory, phase, 'directory', width)
    await directory.get_by_role('button', name='常用和最近目录').click()
    await expect(directory.get_by_role('button', name='C:/project', exact=True)).to_be_visible()
    await expect(directory.get_by_text('C:/unscoped-recent', exact=True)).to_have_count(0)
    await expect(directory.get_by_text('C:/foreign-recent', exact=True)).to_have_count(0)
    await editor.fill('bad-path')
    await editor.press('Enter')
    await expect(directory.get_by_role('alert')).to_contain_text('目录无效')
    assert ('directories', 'bad-path') in reads and folder['default_cwd'] == 'C:/restored'
    await editor.fill('C:/project')
    await directory.get_by_role('button', name='浏览本机目录').click()
    browser_dialog = page.get_by_role('dialog', name='选择目录')
    await browser_dialog.get_by_role('button', name='项目子目录').click()
    async with page.expect_response(lambda r: r.url.endswith('/fixture-folder/directory') and r.request.method == 'PUT'):
        await browser_dialog.get_by_role('button', name='选择此目录').click()
    await expect(editor).to_have_value('C:/project/child')
    assert folder['default_cwd'] == 'C:/project/child'
    async with page.expect_response(lambda r: r.url.endswith('/fixture-folder/directory') and r.request.method == 'PUT'):
        await directory.get_by_role('button', name='清除默认目录').click()
    await expect(editor).to_have_value('')
    await directory.get_by_role('button', name='完成').click()

    source = page.locator('a.row').filter(has_text='来源会话')
    await source.click(button='right')
    await page.get_by_role('menuitem', name='调整父会话', exact=True).click()
    placement = page.get_by_role('dialog', name='调整父会话')
    await expect(placement.get_by_role('button', name='分组顶层')).to_have_attribute('aria-pressed', 'true')
    await capture_sidebar_dialog(placement, phase, 'placement', width)
    await expect(placement.get_by_role('button', name='原有子会话')).to_have_count(0)
    await placement.get_by_role('searchbox', name='筛选父会话').fill('目标')
    await placement.get_by_role('button', name='目标会话').click()
    async with page.expect_response(lambda r: r.url.endswith('/source/placement')):
        await placement.get_by_role('button', name='移动').click()
    assert web[0]['parent'] == {'ai': 'codex', 'id': 'target'}
    assert all(body.get('cwd') not in ('C:/unscoped', 'C:/other-account') for _, body in writes)
    await page.close()


async def check_session_file_browser(browser, capture=None):
    page = await browser.new_page(viewport={'width': 1280, 'height': 900})
    session = {'id': 'file-fixture', 'name': '文件会话', 'ai': 'codex', 'group': 'web', 'folder': '',
               'cwd': 'C:/fixture', 'updated_at': 1, 'status': 'idle', 'run_id': None, 'pid': None, 'control': False}
    docs, writes, browses, removed, downloads, legacy = [], [], [], [], [], []
    page.on('request', lambda request: legacy.append(request.url) if re.search(
        r'/SessionDocumentsPanel(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    superuser = False
    reject_first_read = True
    hold_download = False
    release_download = asyncio.Event()

    async def fixture(route):
        nonlocal reject_first_read
        request = route.request
        parsed = urlsplit(request.url)
        path = parsed.path.removeprefix(ADMIN)
        if path == 'sessions':
            viewer = {'id': 'file-admin' if superuser else 'file-user', 'name': '测试', 'superuser': superuser}
            await route.fulfill(json={'viewer': viewer, 'web': [session], 'auto': [], 'terminal': [], 'folders': [], 'terminal_label': '终端'})
        elif path == 'chat':
            await route.fulfill(json=[{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                                      'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}])
        elif path.endswith('/documents'):
            if request.method == 'POST':
                writes.append(request.post_data_json)
                docs.append({**writes[-1], 'name': writes[-1]['path'].split('/')[-1]})
                await route.fulfill(json=docs[-1])
            elif request.method == 'DELETE':
                where = parse_qs(parsed.query)['path'][0]
                removed.append(where)
                docs[:] = [row for row in docs if row['path'] != where]
                await route.fulfill(json={'ok': True})
            elif reject_first_read:
                reject_first_read = False
                await route.fulfill(status=503, json={'detail': '测试暂不可读'})
            else:
                await route.fulfill(json=docs)
        elif path == 'chat/files':
            assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
            downloads.append(parse_qs(parsed.query)['path'][0])
            if hold_download:
                await release_download.wait()
            await route.fulfill(body='safe test document', content_type='text/markdown')
        elif path == 'directories':
            query = parse_qs(parsed.query)
            browses.append(query)
            await route.fulfill(json={'path': query.get('path', ['C:/fixture'])[0], 'parent': 'C:/', 'truncated': False,
                                      'breadcrumbs': [], 'roots': [], 'directories': [{'name': '资料目录', 'path': 'C:/fixture/reference'}],
                                      'files': [{'name': 'fixture.md', 'path': 'C:/fixture/fixture.md'}] if 'include_files' in query else []})
        elif path.endswith('/messages'):
            await route.fulfill(json={'items': [], 'start': 0, 'total': 0, 'active_run': None})
        elif path.endswith('/outbox'):
            await route.fulfill(json={'items': [], 'paused': False})
        elif path.endswith('/settings'):
            await route.fulfill(json={'settings': {}})
        elif path.endswith('/channels'):
            await route.fulfill(json={'channels': []})
        else:
            return False
        return True

    calls, _ = await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/codex/file-fixture', wait_until='commit')
    await page.get_by_role('button', name='文档目录', exact=True).click()
    surface = page.locator('.document-surface')
    await expect(surface).to_be_visible()
    await page.wait_for_function("""JSON.parse(localStorage.getItem('lingnet:sessions:cache:/api') || '{}')
        .view?.viewer?.id === 'file-user'""")
    await expect(surface.get_by_role('region', name='会话文件')).to_have_count(0)
    assert not any(path.endswith('/documents') for path, _ in calls)

    superuser = True
    await page.reload(wait_until='commit')
    documents = surface.get_by_role('region', name='会话文件')
    await expect(documents.get_by_role('alert')).to_contain_text('测试暂不可读')
    await documents.get_by_role('button', name='重试').click()
    await expect(documents.get_by_text('右键或长按，添加会话文件或目录')).to_be_visible()
    await surface.click(button='right', position={'x': 25, 'y': 60})
    menu = page.get_by_role('menu', name='会话文件菜单')
    await expect(menu.get_by_role('menuitem', name='从会话移除')).to_have_count(0)
    await menu.get_by_role('menuitem', name='添加文件', exact=True).click()
    dialog = page.get_by_role('dialog', name='选择文件')
    if capture:
        await expect(dialog.get_by_role('button', name='fixture.md', exact=True)).to_be_visible()
        await capture_conversation_control(dialog, capture, 'file-browser', directory='lingnet-session-panels')
    await dialog.get_by_role('button', name='fixture.md', exact=True).dblclick()
    await expect(surface.get_by_role('button', name='fixture.md', exact=True)).to_be_visible()
    assert writes == [{'path': 'C:/fixture/fixture.md', 'kind': 'file'}]
    assert browses[0]['include_files'] == ['true']
    file = surface.get_by_role('button', name='fixture.md', exact=True)
    if capture:
        await capture_conversation_control(documents, capture, 'session-files', directory='lingnet-session-panels')
    async with page.expect_download() as downloaded:
        await file.click()
    assert (await downloaded.value).suggested_filename == 'fixture.md'
    assert downloads == ['C:/fixture/fixture.md']

    await file.press('Shift+F10')
    remove = menu.get_by_role('menuitem', name='从会话移除', exact=True)
    await expect(remove).to_be_visible()
    await page.keyboard.press('End')
    await page.keyboard.press('Enter')
    await expect(file).to_have_count(0)
    assert removed == ['C:/fixture/fixture.md']
    await surface.evaluate("""node => {
      const rect = node.getBoundingClientRect();
      node.dispatchEvent(new PointerEvent('pointerdown', {pointerType:'touch', pointerId:19,
        isPrimary:true, bubbles:true, clientX:rect.left+25, clientY:rect.top+50}));
    }""")
    await expect(menu).to_be_visible()
    await surface.dispatch_event('pointerup', {'pointerType': 'touch', 'pointerId': 19, 'isPrimary': True, 'bubbles': True})
    await menu.get_by_role('menuitem', name='添加目录').click()
    dialog = page.get_by_role('dialog', name='选择目录')
    await dialog.get_by_role('button', name='资料目录').click()
    await dialog.get_by_role('button', name='选择此目录').click()
    reference = surface.get_by_role('button', name='reference', exact=True)
    await expect(reference).to_be_visible()
    assert writes[-1] == {'path': 'C:/fixture/reference', 'kind': 'directory'}
    assert not legacy, legacy

    await reference.click()
    dialog = page.get_by_role('dialog', name='选择文件')
    await dialog.get_by_role('button', name='fixture.md', exact=True).dblclick()
    await expect(file).to_be_visible()
    assert browses[-1]['path'] == ['C:/fixture/reference']
    hold_download = True
    async with page.expect_request(lambda r: urlsplit(r.url).path == ADMIN + 'chat/files'):
        await file.click()
    await page.get_by_role('button', name='账号：lingnet-fixture').click()
    async with page.expect_event('requestfailed', lambda r: urlsplit(r.url).path == ADMIN + 'chat/files'):
        await page.get_by_role('menuitem', name='退出登录').click()
    release_download.set()
    await expect(surface).to_have_count(0)
    await page.close()


async def check_session_docking(browser, phase=None):
    async def fixture(route):
        if urlsplit(route.request.url).path != ADMIN + 'sessions':
            return False
        await route.fulfill(json={'web': [], 'terminal': [], 'auto': [], 'terminal_label': '终端',
                                  'folders': [{'id': 'dock-fixture', 'name': '停靠测试分组', 'permission': 'manage'}]})
        return True

    for width in (1440, 390):
        page = await browser.new_page(viewport={'width': width, 'height': 860}, has_touch=width == 390)
        try:
            calls, _ = await attach(page, collection=fixture)
            await page.goto(BASE + PATH + '#sessions', wait_until='commit')
            workspace = page.locator('.sessions-panel .dock-workspace')
            await expect(workspace).to_be_visible()
            if width == 390:
                button = workspace.get_by_role('button', name='会话', exact=True)
                await button.click()
                panel = workspace.get_by_role('region', name='会话', exact=True).filter(
                    has=page.get_by_role('button', name='关闭工具', exact=True))
                await expect(panel.get_by_role('navigation', name='会话分类')).to_be_visible()
                tool_content = workspace.locator('[data-dock-tool="web"]')
                marker = await tool_content.element_handle()
                if phase:
                    await capture_conversation_control(workspace, phase, 'mobile-overlay', directory='lingnet-docking')
                await page.keyboard.press('Escape')
                await expect(panel).not_to_be_visible()
                await expect(button).to_be_focused()
                await button.click()
                await expect(tool_content).to_be_visible()
                assert await tool_content.evaluate('(element, original) => element === original', marker)
            else:
                context_tool = workspace.get_by_role('button', name='会话上下文', exact=True)
                memo_tool = workspace.get_by_role('button', name='备忘', exact=True)
                await context_tool.click()
                await memo_tool.click(modifiers=['Control'])
                splitter = workspace.get_by_role('separator', name='调整会话上下文与备忘比例')
                await expect(splitter).to_have_attribute('aria-valuenow', '50')
                if phase:
                    await expect(workspace.get_by_text('选择一个会话查看上下文。', exact=True)).to_be_visible()
                    await capture_conversation_control(workspace, phase, 'desktop-docked', directory='lingnet-docking')
                await splitter.press('ArrowDown')
                await expect(splitter).to_have_attribute('aria-valuenow', '55')
                left = workspace.get_by_role('region', name='左侧工具区')
                edge = left.get_by_role('separator', name='调整左侧区域大小')
                before, bounds = await left.bounding_box(), await edge.bounding_box()
                assert before and bounds
                x, y = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
                await page.mouse.move(x, y)
                await page.mouse.down()
                await page.mouse.move(x + 30, y, steps=4)
                await page.mouse.up()
                after = await left.bounding_box()
                assert after and abs(after['width'] - before['width'] - 30) <= 1
                bounds = await edge.bounding_box()
                assert bounds
                x = bounds['x'] + bounds['width'] / 2
                await page.mouse.move(x, y)
                await page.mouse.down()
                await expect(workspace).to_have_class(re.compile(r'\bis-resizing\b'))
                await page.evaluate("window.dispatchEvent(new Event('blur'))")
                await expect(workspace).not_to_have_class(re.compile(r'\bis-resizing\b'))
                await page.mouse.move(x + 30, y)
                await page.mouse.up()
                assert (await left.bounding_box())['width'] == after['width']

                context = workspace.locator('[data-dock-tool="session-context"]')
                marker = await context.element_handle()
                await context_tool.click(button='right')
                menu = page.get_by_role('menu', name='会话上下文工具菜单')
                await menu.get_by_role('menuitem', name='移动', exact=True).press('ArrowRight')
                await menu.get_by_role('menuitem', name='底部', exact=True).click()
                bottom = workspace.get_by_role('region', name='底部工具区')
                await expect(bottom.locator('[data-dock-tool="session-context"]')).to_be_visible()
                assert await context.evaluate('(element, original) => element === original', marker)
                await page.reload(wait_until='commit')
                relocated = bottom.get_by_role('button', name='会话上下文', exact=True)
                await expect(relocated).to_have_attribute('aria-pressed', 'true')
                await relocated.drag_to(left.get_by_role('button', name='会话', exact=True))
                await expect(left.locator('[data-dock-tool="session-context"]')).to_be_visible()
            assert all(method == 'GET' for _, method in calls), calls
        finally:
            await page.close()


async def check_sidebar_settings(browser, phase=None, width=1280, state_capture=None):
    page = await browser.new_page(viewport={'width': width, 'height': 900}, has_touch=width == 390)
    config = {'chat_retry_max': 2, 'chat_retry_delay_seconds': 90}
    attempts, sessions = [], []
    deny_read = True
    states = [
        ('运行中', {'status': 'busy', 'agents': 2, 'tokens_per_sec': 40, 'memo_count': 2, 'queue_count': 3, 'unread': 7}),
        ('终端运行中', {'status': 'shell', 'queue_count': 1}),
        ('等待审批', {'status': 'waiting', 'unread': 7}),
        ('未读消息', {'unread': 4, 'failed': True}),
        ('运行中断', {'failed': True, 'unseen': True}),
        ('有未读回复', {'unseen': True}),
        ('已归档', {'status': 'closed'}),
    ]

    async def fixture(route):
        parsed = urlsplit(route.request.url)
        path = parsed.path.removeprefix(ADMIN)
        if path == 'sessions':
            sessions.append(parse_qs(parsed.query))
            web = [{'id': f'status-{index}', 'name': label, 'ai': 'codex', 'group': 'web',
                    'folder': 'settings-fixture', 'cwd': '', 'status': 'idle', 'updated_at': 1, **overrides}
                   for index, (label, overrides) in enumerate(states)] if state_capture else []
            await route.fulfill(json={'web': web, 'terminal': [], 'auto': [], 'terminal_label': '终端',
                                      'folders': [{'id': 'settings-fixture', 'name': '设置测试分组', 'permission': 'manage'}]})
            return True
        if path != 'node':
            return False
        if route.request.method == 'GET' and deny_read:
            await route.fulfill(status=403, json={'detail': '节点设置暂不可读取'})
        elif route.request.method == 'PUT':
            attempts.append(route.request.post_data_json)
            if len(attempts) == 1:
                await route.fulfill(status=403, json={'detail': '节点拒绝写入'})
            else:
                config.update(attempts[-1])
                await route.fulfill(json={'config': config})
        else:
            await route.fulfill(json={'config': config})
        return True

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions', wait_until='commit')
    if width == 390:
        await page.get_by_role('button', name='会话', exact=True).click()
    if state_capture:
        group = page.locator('.group').filter(has=page.get_by_role('button', name='设置测试分组', exact=True))
        heading = group.get_by_role('button', name='设置测试分组', exact=True)
        if await heading.get_attribute('aria-expanded') == 'false':
            await heading.click()
        cells = group.locator('.group-body .state')

        def row_state(label):
            return group.get_by_title(label, exact=True).locator('.state')

        await expect(cells).to_have_count(len(states))
        busy = row_state('运行中')
        await expect(busy.get_by_title('2 条备忘，3 条排队任务')).to_have_text('2/3')
        await expect(busy.locator('circle')).to_have_attribute('stroke-dasharray', '6.68 6.68')
        await expect(busy.locator('svg')).to_have_css('animation-duration', '0.5s')
        await expect(row_state('终端运行中').locator('svg')).to_have_css('animation-duration', '4s')
        await expect(row_state('等待审批').locator('.ask')).to_be_visible()
        await expect(row_state('未读消息').locator('.badge')).to_have_text('4')
        await expect(row_state('运行中断').locator('.failed')).to_be_visible()
        await expect(row_state('运行中断').locator('.unseen')).to_have_count(0)
        await expect(row_state('有未读回复').locator('.unseen')).to_be_visible()
        await expect(row_state('已归档')).to_have_css('opacity', '0.55')
        await capture_conversation_control(group, state_capture, f'states-{width}', directory='lingnet-session-states')
        if state_capture.startswith('workspace-'):
            await capture_conversation_control(page.locator('.sessions-panel .side:visible'),
                                               state_capture.removeprefix('workspace-'), f'sidebar-{width}',
                                               directory='lingnet-sessions-workspace')
    await page.get_by_title('会话栏配置').click()
    settings = page.get_by_role('dialog', name='会话栏设置')
    await expect(settings.get_by_role('alert')).to_contain_text('节点设置暂不可读取')
    await settings.get_by_role('radio', name='6 小时', exact=True).check()
    await settings.get_by_role('radio', name='模型输出', exact=True).check()
    await settings.get_by_role('radio', name='引导', exact=True).check()
    spin = settings.get_by_role('spinbutton', name='转速（token/圈）')
    await spin.fill('65')
    await spin.press('Enter')
    await page.wait_for_function("""localStorage.getItem('lingnet:sessions:axis-hours') === '6'
      && localStorage.getItem('lingnet:sessions:span-kind') === 'model'
      && localStorage.getItem('lingnet:sessions:spin-tokens') === '65'
      && localStorage.getItem('lingnet:send-behavior') === 'steer'""")
    if state_capture:
        await expect(busy.locator('svg')).to_have_css('animation-duration', '1.63s')
    assert attempts == []

    deny_read = False
    await settings.get_by_role('button', name='重试').click()
    count = settings.get_by_role('spinbutton', name='自动继续次数')
    await expect(count).to_have_value('2')
    await capture_sidebar_dialog(settings, phase, 'settings', width)
    await count.fill('6')
    await count.press('Enter')
    await expect(settings.get_by_role('alert')).to_contain_text('节点拒绝写入')
    await expect(count).to_have_value('2')
    delay = settings.get_by_role('spinbutton', name='重试间隔（秒）')
    await delay.fill('115')
    await delay.press('Enter')
    await expect(delay).to_have_value('115')
    assert attempts == [{'chat_retry_max': 6}, {'chat_retry_delay_seconds': 115}]
    assert any(query.get('spans') == ['model'] for query in sessions)
    await settings.get_by_role('button', name='完成').click()
    await expect(settings).to_have_count(0)
    await page.reload(wait_until='commit')
    if width == 390:
        await page.get_by_role('button', name='会话', exact=True).click()
    await page.get_by_title('会话栏配置').click()
    await expect(settings.get_by_role('radio', name='6 小时', exact=True)).to_be_checked()
    await expect(spin).to_have_value('65')
    await expect(delay).to_have_value('115')
    await page.close()


async def capture_conversation_control(locator, phase, name, *, directory='lingnet-conversation-controls'):
    folder = Path(os.environ['TEMP']) / 'codeyun' / directory
    folder.mkdir(parents=True, exist_ok=True)
    await locator.screenshot(path=folder / f'{phase}-{name}.png', animations='disabled')


async def check_queued_rows(browser, capture=None, width=1440):
    page = await browser.new_page(viewport={'width': width, 'height': 900})
    legacy = []
    page.on('request', lambda request: legacy.append(request.url) if re.search(
        r'/(?:Queued(?:Message|Text|Image|Comments)|ModelConfiguration|ChannelPicker|SessionTriggers|SessionQueue|QueueControl|QueueModelEditor|QueuePlan|QueuePlanActions|QueueRowMenu)(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    session = {'id': 'queue-react', 'name': '队列会话', 'ai': 'codex', 'group': 'web', 'folder': 'queue-fixture',
               'cwd': 'C:/fixture', 'status': 'idle', 'updated_at': 1, 'run_id': None, 'pid': None, 'control': False}
    readonly_session = {**session, 'id': 'queue-readonly', 'name': '只读队列会话', 'folder': 'queue-read'}
    outbox = 'outbox/codex/queue-react'
    terminal = {**session, 'id': 'queue-terminal', 'ai': 'claude-code', 'group': 'terminal', 'control': True}
    terminal_outbox = 'outbox/claude-code/queue-terminal'
    terminal_plan_writes = []
    terminal_retries = []
    rows = [{'id': id, 'ai': 'codex', 'session_id': 'queue-react', 'channel': 'chat', 'kind': 'message',
             'control': {}, 'text': text, 'attachments': [], 'state': 'pending', 'error': '', 'steer': False,
             'created_at': 1, 'updated_at': 1, 'sent_at': 0}
            for id, text in [('qa', '测试排队文本'), ('qb', '第二项测试')]]
    rows[0]['comments'] = [{'id': 'comment', 'remark': '保留的排队评论', 'tag': '评论', 'created_at': 1}]
    control_row = {**rows[0], 'id': 'queue-model', 'kind': 'model', 'text': '', 'comments': [],
                   'control': {'resource': 'fixture-supplier', 'model': 'fixture-model', 'effort': 'high'}}
    control_writes = []
    models = [{'id': id, 'label': label, 'efforts': ['high'], 'default_effort': 'high'}
              for id, label in [('fixture-model', '队列样例模型'), ('fixture-alt', '队列备用模型')]]
    terminal_row = {**rows[0], 'id': 'terminal-message', 'ai': 'claude-code', 'session_id': 'queue-terminal', 'channel': 'terminal',
                    'text': '终端排队 [Image #1]', 'comments': [],
                    'attachments': [{'path': 'C:/fixture/old.png', 'name': 'old.png', 'kind': 'image', 'tag': '[Image #1]'}]}
    trigger = {'name': 'rule', 'label': '排队规则', 'ai': 'codex', 'session_id': 'queue-react', 'message': '打开测试规则',
               'interval_seconds': 1800, 'enabled': True, 'mode': 'idle', 'observer': '', 'next_check': None}
    edits, orders, deleted, uploads, previews, readonly_writes = [], [], [], [], [], []
    release_edit = asyncio.Event()

    async def fixture(route):
        request = route.request
        parsed = urlsplit(request.url)
        path = parsed.path.removeprefix(ADMIN)
        method = request.method
        response = {}
        if path == 'sessions':
            response = {'web': [session, readonly_session], 'terminal': [terminal], 'auto': [], 'terminal_label': '终端',
                        'folders': [{'id': 'queue-fixture', 'name': '队列分组', 'permission': 'manage'},
                                    {'id': 'queue-read', 'name': '只读队列分组', 'permission': 'read'}]}
        elif path == 'chat':
            response = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                         'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
        elif path == outbox:
            response = {'items': rows, 'paused': True}
        elif path == terminal_outbox:
            response = {'items': [terminal_row], 'paused': True, 'plan': {'state': 'done', 'summary': '终端排程结果'},
                        'autoplan': not terminal_plan_writes}
        elif path == terminal_outbox + '/autoplan' and method == 'PUT':
            on = request.post_data_json['on']
            terminal_plan_writes.append(on)
            response = {'autoplan': on}
        elif path == terminal_outbox + '/terminal-message/resend' and method == 'POST':
            terminal_retries.append(path)
            terminal_row['state'] = 'pending'
            response = {'item': terminal_row, 'run': None}
        elif path.startswith('outbox/codex/queue-readonly'):
            if method != 'GET':
                readonly_writes.append((method, path))
                await route.fulfill(status=403, json={'detail': '只读会话'})
                return True
            response = {'items': [{**control_row, 'id': 'readonly-model', 'session_id': 'queue-readonly'},
                                  {**control_row, 'id': 'readonly-message', 'session_id': 'queue-readonly',
                                   'kind': 'message', 'control': {}, 'text': '只读排队文本',
                                   'comments': [{'id': 'readonly-comment', 'remark': '只读评论', 'tag': '评论'}]}],
                        'paused': True,
                        'plan': {'state': 'done', 'summary': '只读会话排程结果'}, 'autoplan': True}
        elif path.endswith('/queue-react/triggers'):
            response = [trigger]
        elif path.endswith('/queue-react/triggers/rule') and method == 'PUT':
            trigger.update(request.post_data_json)
            response = trigger
        elif '/queue-readonly/triggers' in path:
            if method != 'GET':
                readonly_writes.append((method, path))
                await route.fulfill(status=403, json={'detail': '只读会话'})
                return True
            response = [{**trigger, 'session_id': 'queue-readonly', 'label': '只读定时规则', 'enabled': True}]
        elif '/queue-readonly/goal' in path:
            if method != 'GET':
                readonly_writes.append((method, path))
                await route.fulfill(status=403, json={'detail': '只读会话'})
                return True
            response = {'goal': {'objective': '保留只读目标信息', 'status': 'active', 'tokens_used': 20}}
        elif path == f'{terminal_outbox}/terminal-message' and method == 'PUT':
            edit = request.post_data_json
            edits.append(edit)
            terminal_row.update(edit, updated_at=terminal_row['updated_at'] + 1)
            response = {'item': terminal_row, 'run': None}
        elif path == f'{outbox}/order':
            ids = request.post_data_json['ids']
            orders.append(ids)
            rows.sort(key=lambda row: ids.index(row['id']))
            response = {'items': rows}
        elif path == f'{outbox}/controls/queue-model' and method == 'PUT':
            control_writes.append(request.post_data_json)
            control_row.update(request.post_data_json, updated_at=control_row['updated_at'] + 1)
            response = {'item': control_row, 'run': None}
        elif path.startswith(outbox + '/') and method == 'PUT':
            row = next(row for row in rows if row['id'] == path.rsplit('/', 1)[-1])
            edit = request.post_data_json
            edits.append(edit)
            if edit.get('editing') is True:
                await release_edit.wait()
            row.update(edit, updated_at=row['updated_at'] + 1)
            response = {'item': row, 'run': None}
        elif path.startswith(outbox + '/') and method == 'DELETE':
            id = path.rsplit('/', 1)[-1]
            deleted.append(id)
            rows[:] = [row for row in rows if row['id'] != id]
            response = {'ok': True}
        elif path == 'chat/uploads':
            uploads.append(request.post_data)
            if len(uploads) == 1:
                await route.fulfill(status=422, json={'detail': '测试上传失败'})
                return True
            name = 'terminal.png' if 'terminal.png' in request.post_data else 'queue.png'
            response = [{'path': f'C:/fixture/{name}', 'name': name, 'kind': 'image'}]
        elif path == 'chat/files':
            previews.append(parse_qs(parsed.query)['path'][0])
            assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
            await route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>')
            return True
        elif path == 'terminals/queue-terminal/items':
            response = {'items': [], 'start': 0, 'offset': 0}
        elif path == 'terminals/queue-terminal/screen':
            response = {'text': ''}
        elif path.endswith('/messages'):
            response = {'items': [], 'start': 0, 'total': 0, 'active_run': None}
        elif path.endswith('/settings'):
            assert method == 'GET', 'A queue draft must not write live conversation settings'
            response = {'settings': {}}
        elif path.endswith('/channels'):
            response = {'channels': [{'resource': 'fixture-supplier', 'label': '队列供应', 'account': False,
                'families': [{'family': '模型', 'models': [row['id'] for row in models]}]}], 'auto': {}, 'models': models}
        else:
            return False
        await route.fulfill(json=response)
        return True

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/codex/queue-react', wait_until='commit')
    queued = page.locator('.session-queue .lingnet-queued-row')
    row = queued.first
    await expect(row.get_by_text('测试排队文本', exact=True)).to_be_visible()
    rule = page.locator('.session-triggers .lingnet-queued-row')
    if capture:
        await expect(rule.get_by_role('button', name='暂停排队规则')).to_be_visible()
        toolbar = page.locator('.lingnet-chat .composer-controls:visible')
        await expect(toolbar.locator('.lingnet-model-config')).to_be_visible()
        await capture_conversation_control(toolbar, capture, f'composer-{width}')
        await capture_conversation_control(rule, capture, f'trigger-{width}')
        assert not legacy, legacy
        await page.close()
        return
    await rule.get_by_role('button', name='暂停排队规则').click()
    await expect(rule.get_by_role('button', name='恢复排队规则')).to_be_visible()
    composer = page.locator('.lingnet-chat:visible .composer')
    await composer.evaluate("""footer => {
      const files = new DataTransfer();
      files.items.add(new File(['attachment'], 'drag.txt', {type: 'text/plain'}));
      footer.dispatchEvent(new DragEvent('dragover', {bubbles: true, cancelable: true, dataTransfer: files}));
    }""")
    await expect(composer).to_have_class(re.compile(r'\bdragging\b'))
    await composer.evaluate("""footer => {
      const messages = footer.closest('.lingnet-chat').querySelector('.messages');
      footer.dispatchEvent(new DragEvent('dragleave', {bubbles: true, relatedTarget: messages}));
    }""")
    await expect(composer).to_have_class('composer')
    await row.get_by_role('button', name=re.compile('评.*1')).click()
    comment = page.get_by_role('tooltip', name=re.compile('保留的排队评论'))
    await expect(comment).to_be_visible()
    await comment.get_by_role('button', name='收起', exact=True).click()
    editor = row.get_by_role('textbox', name='编辑排队提问')
    async with page.expect_request(lambda r: r.method == 'PUT' and r.url.endswith('/queue-react/qa')):
        await row.locator('.queued-text').dblclick()
    # 编辑保护还在途中，编辑器已按本地快照立即出现，不等待往返。
    await expect(editor).to_be_visible()
    await expect(editor).to_be_focused()
    await expect(editor).to_have_value('测试排队文本')
    release_edit.set()
    await editor.fill('已修改的排队文本')
    await row.locator('input[type=file]').set_input_files({'name': 'queue.png', 'mimeType': 'image/png', 'buffer': b'image-test'})
    retry_upload = row.get_by_role('button', name='queue.png · 上传失败，点击重传', exact=True)
    await expect(retry_upload).to_be_enabled()
    await editor.press('Enter')
    await expect(page.get_by_text('请等待附件上传完成，或移除上传失败的附件')).to_be_visible()
    assert edits == [{'editing': True}]
    await retry_upload.click()
    await expect(row.get_by_role('button', name='预览 queue.png')).to_be_visible()
    async with page.expect_response(lambda r: r.url.endswith('/queue-react/qa') and r.request.method == 'PUT'):
        await editor.press('Enter')
    await expect(row.get_by_text('已修改的排队文本', exact=True)).to_be_visible()
    assert edits[-1]['editing'] is False and edits[-1]['text'] == '已修改的排队文本'
    assert edits[-1]['attachments'][0]['path'] == 'C:/fixture/queue.png'
    assert len(uploads) == 2 and all('queue.png' in payload for payload in uploads)
    await row.get_by_role('button', name='预览 queue.png').hover()
    await expect(page.get_by_role('tooltip').get_by_role('img', name='queue.png')).to_be_visible()
    assert previews == ['C:/fixture/queue.png']

    async with page.expect_response(lambda r: r.url.endswith('/queue-react/order') and r.request.method == 'PUT'):
        await row.locator('.queued-state').drag_to(queued.nth(1).locator('.queued-state'))
    await expect(queued.first.get_by_text('第二项测试', exact=True)).to_be_visible()
    assert orders == [['qb', 'qa']]
    async with page.expect_response(lambda r: r.url.endswith('/queue-react/qb') and r.request.method == 'DELETE'):
        await queued.first.get_by_role('button', name='删除排队提问').click()
    await expect(queued).to_have_count(1)
    assert deleted == ['qb']
    rows.append(control_row)
    model_row = page.locator('.session-queue .queue-control.model')
    await expect(model_row.locator('.lingnet-model-config')).to_contain_text('队列样例模型')
    await model_row.dblclick()
    draft = page.get_by_role('dialog', name='调整模型切换')
    effort = draft.get_by_role('combobox', name='思考强度')
    await effort.click()
    await expect(draft.get_by_role('listbox', name='思考强度')).to_be_visible()
    await effort.press('Escape')
    await expect(draft.get_by_role('listbox', name='思考强度')).to_have_count(0)
    await expect(draft).to_be_visible()
    await draft.get_by_role('button', name='选择模型：队列样例模型', exact=True).click()
    await page.get_by_role('button', name='队列备用模型', exact=True).click()
    assert control_writes == [{'editing': True}], control_writes
    await draft.get_by_role('button', name='取消', exact=True).click()
    await expect(draft).to_have_count(0)
    await expect(model_row.locator('.lingnet-model-config')).to_contain_text('队列样例模型')
    await model_row.dblclick()
    await draft.get_by_role('button', name='选择模型：队列样例模型', exact=True).click()
    await page.get_by_role('button', name='队列备用模型', exact=True).click()
    await draft.get_by_role('button', name='保存', exact=True).click()
    await expect(model_row.locator('.lingnet-model-config')).to_contain_text('队列备用模型')
    assert control_writes == [{'editing': True}, {'editing': False}, {'editing': True},
                              {'editing': False, 'control': {'resource': 'fixture-supplier', 'model': 'fixture-alt', 'effort': 'high'}}]
    async with page.expect_response(lambda r: r.url.endswith('/queue-react/order') and r.request.method == 'PUT'):
        await model_row.drag_to(queued.first.locator('.queued-state'))
    assert orders[-1] == ['queue-model', 'qa']
    await page.get_by_role('button', name='添加队列项', exact=True).click()
    pause_menu = page.get_by_role('menuitem', name='暂停器', exact=True)
    await expect(pause_menu).to_be_visible()
    await page.evaluate("location.hash = 'sessions/claude-code/queue-terminal'")
    await expect(pause_menu).to_have_count(0)
    terminal_view = page.locator('.lingnet-queued-row:visible').last
    await expect(terminal_view.get_by_role('button', name='预览 [Image #1]', exact=True)).to_be_visible()
    await terminal_view.locator('.queued-text').dblclick(position={'x': 8, 'y': 8})
    editor = terminal_view.get_by_role('textbox', name='编辑排队提问')
    await expect(editor).to_be_focused()
    await terminal_view.locator('input[type=file]').set_input_files({
        'name': 'terminal.png', 'mimeType': 'image/png', 'buffer': b'terminal-image'})
    await expect(editor).to_have_value('终端排队 [Image #1] [Image #2]')
    async with page.expect_response(lambda r: r.url.endswith('/queue-terminal/terminal-message') and r.request.method == 'PUT'):
        await editor.press('Enter')
    await expect(terminal_view.get_by_role('button', name='预览 [Image #2]', exact=True)).to_be_visible()
    assert terminal_row['attachments'][-1]['tag'] == '[Image #2]'
    await expect(page.locator('.session-queue:visible').get_by_text('终端排程结果', exact=True)).to_be_visible()
    await terminal_view.locator('.queued-text').click(button='right')
    plan_menu = page.get_by_role('menu', name='队列操作')
    await plan_menu.get_by_role('menuitem', name='评论', exact=True).click()
    terminal_comment = page.get_by_role('tooltip').filter(has=page.get_by_role('textbox', name='评论', exact=True))
    await expect(terminal_comment).to_be_visible()
    await terminal_comment.get_by_role('button', name='收起', exact=True).click()
    await terminal_view.locator('.queued-text').click(button='right')
    await expect(plan_menu.get_by_role('menuitem', name=re.compile('^AI 排程'))).to_be_disabled()
    async with page.expect_response(lambda response: response.url.endswith('/queue-terminal/autoplan') and response.request.method == 'PUT'):
        await plan_menu.get_by_role('menuitem', name=re.compile('^✓ AI 调度')).click()
    assert terminal_plan_writes == [False]
    terminal_row['state'] = 'uncertain'
    retry = terminal_view.get_by_role('button', name='重试', exact=True)
    await retry.click()
    confirmation = page.get_by_role('dialog', name='可能已经发过')
    await expect(confirmation).to_be_visible()
    await confirmation.get_by_role('button', name='取消', exact=True).click()
    assert terminal_retries == []
    await retry.click()
    await confirmation.get_by_role('button', name='重试', exact=True).click()
    await expect(retry).to_have_count(0)
    assert len(terminal_retries) == 1
    await page.evaluate("location.hash = 'sessions/codex/queue-readonly'")
    readonly_chat = page.locator('.lingnet-chat .composer:visible')
    field = readonly_chat.get_by_role('textbox', name='消息', exact=True)
    await expect(field).to_have_attribute('readonly', '')
    await expect(readonly_chat.locator('.lingnet-composer-field-host textarea')).to_have_count(1)
    await expect(readonly_chat.get_by_role('separator', name='调整输入框高度')).to_have_count(0)
    await expect(readonly_chat.get_by_role('button', name='添加图片或文件', exact=True)).to_be_disabled()
    await expect(readonly_chat.get_by_role('button', name='添加队列项', exact=True)).to_be_disabled()
    await expect(readonly_chat.get_by_role('combobox', name='审批模式', exact=True)).to_be_disabled()
    readonly_rule = readonly_chat.locator('.lingnet-session-triggers-host .lingnet-queued-row')
    await expect(readonly_rule).to_be_visible()
    await expect(readonly_rule.get_by_role('button')).to_have_count(0)
    await readonly_rule.press('Enter')
    await readonly_rule.press('Delete')
    await expect(page.get_by_role('dialog', name='定时入队规则')).to_have_count(0)
    readonly_goal = readonly_chat.locator('.lingnet-goal-host .goal')
    await expect(readonly_goal.get_by_text('保留只读目标信息')).to_be_visible()
    await expect(readonly_goal.get_by_role('button')).to_have_count(0)
    readonly_queue = readonly_chat.locator('.session-queue').filter(has_text='只读排队文本')
    readonly_model = readonly_queue.locator('.lingnet-queue-control-host .queue-control.model')
    await expect(readonly_model).to_be_visible()
    await expect(readonly_model).to_have_attribute('draggable', 'false')
    await expect(readonly_model.get_by_role('button')).to_have_count(0)
    await readonly_model.dblclick()
    await expect(page.get_by_role('dialog', name='调整模型切换')).to_have_count(0)
    readonly_plan = readonly_queue.locator('.lingnet-queue-planning-host .plan')
    await expect(readonly_plan.get_by_text('只读会话排程结果', exact=True)).to_be_visible()
    await expect(readonly_plan.get_by_role('button')).to_have_count(0)
    await readonly_model.click(button='right')
    await expect(page.get_by_role('menu', name='队列操作')).to_have_count(0)
    readonly_message = readonly_queue.get_by_text('只读排队文本', exact=True)
    await expect(readonly_message).to_be_visible()
    await readonly_message.click(button='right')
    await expect(page.get_by_role('menu', name='队列操作')).to_have_count(0)
    await expect(readonly_queue.get_by_role('button', name='评1', exact=True)).to_have_count(0)
    send = readonly_chat.get_by_role('button', name='发送', exact=True)
    await expect(send).to_have_attribute('aria-disabled', 'true')
    await send.evaluate('button => button.click()')
    upload_count = len(uploads)
    await field.evaluate("""field => {
      const attachment = new DataTransfer();
      attachment.items.add(new File(['attachment'], '只读附件.txt', {type: 'text/plain'}));
      field.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, clipboardData: attachment}));
      const composer = field.closest('.composer');
      composer.dispatchEvent(new DragEvent('dragover', {bubbles: true, dataTransfer: attachment}));
      composer.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: attachment}));
    }""")
    await expect(readonly_chat.locator('.pending-files')).to_have_count(0)
    assert len(uploads) == upload_count
    assert not readonly_writes, readonly_writes
    assert not legacy, legacy
    await page.close()


async def check_retained_web_panes(browser):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    sessions = [
        {'id': f'pane-{index}', 'name': f'会话 {index}', 'ai': 'codex', 'group': 'web',
         'folder': 'pane-fixture', 'cwd': 'C:/fixture', 'status': 'idle', 'updated_at': index}
        for index in range(1, 8)
    ]
    old_hosts = []
    page.on('request', lambda request: old_hosts.append(request.url)
            if re.search(r'/(?:mountChatWorkspace|chatSessionVue)(?:[-.])', request.url) else None)

    async def fixture(route):
        path = urlsplit(route.request.url).path.removeprefix(ADMIN)
        if path == 'sessions':
            response = {'web': sessions, 'terminal': [], 'auto': [],
                        'folders': [{'id': 'pane-fixture', 'name': '保活测试', 'permission': 'manage'}]}
        elif path == 'chat':
            response = [{'id': 'codex', 'label': 'Codex', 'available': True, 'cwd': '',
                         'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': []}]
        elif match := re.fullmatch(r'chat/codex/sessions/(pane-\d+)/messages', path):
            text = f'{match[1]} 的提问'
            response = {'items': [{'kind': 'user', 'text': text, 'mid': text}], 'start': 0, 'total': 1}
        elif path.endswith('/settings'):
            response = {'settings': {}}
        elif path.endswith('/goal'):
            response = {'goal': None}
        elif path.endswith('/channels'):
            response = {'channels': [], 'auto': {}}
        elif path.startswith('outbox/'):
            response = {'items': [], 'paused': False}
        else:
            return False
        await route.fulfill(json=response)
        return True

    field = page.locator('.lingnet-chat').get_by_role('textbox', name='消息', exact=True)

    async def select(index):
        await page.evaluate("(hash) => { location.hash = hash }", f'sessions/codex/pane-{index}')
        await expect(page.locator('.lingnet-chat .messages').get_by_text(f'pane-{index} 的提问', exact=True)).to_be_visible()
        await expect(page.locator('.lingnet-chat')).to_have_count(1)
        await expect(field).to_be_enabled()

    try:
        await attach(page, collection=fixture)
        await page.goto(BASE + PATH + '#sessions/codex/pane-1', wait_until='commit')
        await select(1)
        await field.fill('第一个会话的草稿')
        await field.evaluate("(element) => { element.dataset.paneMarker = 'first' }")
        await select(2)
        await expect(field).to_have_value('')
        await field.fill('第二个会话的草稿')
        await field.evaluate("(element) => { element.dataset.paneMarker = 'second' }")
        await select(1)
        await expect(field).to_have_value('第一个会话的草稿')
        await expect(field).to_have_attribute('data-pane-marker', 'first')
        for index in range(3, 8):
            await select(index)
            await expect(field).to_have_value('')
        await select(1)
        await expect(field).to_have_attribute('data-pane-marker', 'first')
        await select(2)
        await expect(field).to_have_value('第二个会话的草稿')
        await expect(field).not_to_have_attribute('data-pane-marker', 'second')
        assert not old_hosts, old_hosts
    finally:
        await page.close()


async def check_transcript_navigation(browser, capture=None):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    legacy = []
    page.on('request', lambda request: legacy.append(request.url) if re.search(
        r'/(?:StickyPrompt|PromptRail|DraftImagePreview)(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    web = {'id': 'transcript-web', 'name': '导航网页会话', 'ai': 'codex', 'group': 'web', 'folder': 'transcript-fixture',
           'cwd': 'C:/fixture', 'status': 'idle', 'updated_at': 1, 'run_id': None, 'pid': None, 'control': False}
    terminal = {**web, 'id': 'transcript-terminal', 'name': '导航终端会话', 'ai': 'claude-code', 'group': 'terminal'}
    messages = []
    for index in range(1, 4):
        ts = 1700000000000 + index * 86400000 * 2
        messages.extend([{'kind': 'user', 'text': f'导航提问 {index}', 'mid': f'u{index}', 'ts': ts},
                         {'kind': 'text', 'text': '\n\n'.join(f'回复 {index} 第 {paragraph} 段' for paragraph in range(68)),
                          'mid': f'a{index}', 'ts': ts + 1000}])

    async def fixture(route):
        parsed = urlsplit(route.request.url)
        path = parsed.path.removeprefix(ADMIN)
        if path == 'sessions':
            response = {'web': [web], 'terminal': [terminal], 'auto': [], 'terminal_label': '终端',
                        'folders': [{'id': 'transcript-fixture', 'name': '导航分组', 'permission': 'manage'}]}
        elif path == 'chat':
            response = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                         'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
        elif path == 'chat/codex/sessions/transcript-web/messages':
            response = {'items': messages, 'start': 0, 'total': len(messages), 'active_run': None}
        elif path == 'terminals/transcript-terminal/items':
            query = parse_qs(parsed.query)
            response = {'items': [] if 'after' in query or 'before' in query else messages, 'start': 0, 'offset': len(messages)}
        elif path == 'terminals/transcript-terminal/screen':
            response = {'text': ''}
        elif path == 'chat/uploads':
            files = [name.decode('ascii') for name in re.findall(rb'filename="(draft-[12]\.png)"', route.request.post_data_buffer or b'')]
            response = [{'path': f'C:/fixture/{name}', 'name': name, 'kind': 'image'} for name in files]
        elif path.endswith('/settings'):
            response = {'settings': {}}
        elif path.endswith('/channels'):
            response = {'channels': []}
        elif path.startswith('outbox/'):
            response = {'items': [], 'paused': False}
        else:
            return False
        await route.fulfill(json=response)
        return True

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/codex/transcript-web', wait_until='commit')
    rail = page.get_by_role('navigation', name='提问概览')
    marks = rail.locator('.lingnet-rail-mark')
    await expect(marks).to_have_count(3)
    await expect(rail.locator('.lingnet-rail-tick')).to_have_count(2)
    scroller = page.locator('.messages:visible')
    sticky = scroller.locator('.lingnet-sticky-prompt button')
    # The prompt rail can appear before the lazy Markdown replies take up their full height.
    await expect(scroller.locator('.assistant .lingnet-react-markdown')).to_have_count(3)
    await page.evaluate('() => document.fonts.ready')
    await scroller.hover()
    distance = await scroller.evaluate("""el => {
      const first = el.querySelector('.user-bubble').getBoundingClientRect();
      return Math.round(first.bottom - el.getBoundingClientRect().top + 140);
    }""")
    await page.mouse.wheel(0, distance)
    await expect(sticky).to_contain_text('导航提问 1')
    if capture:
        await capture_conversation_control(sticky, capture, 'sticky-prompt-1440')
    await sticky.click()
    await expect(sticky).to_have_count(0)

    second = rail.get_by_role('button', name='导航提问 2', exact=True)
    await second.hover()
    await expect(rail.get_by_role('tooltip')).to_contain_text('回复 2 第 0 段')
    if capture:
        await capture_conversation_control(rail.get_by_role('tooltip'), capture, 'prompt-rail-1440')
    await second.click()
    await page.wait_for_function("""() => {
      const box = [...document.querySelectorAll('.messages')].find(el => el.offsetHeight > 0);
      const question = box?.querySelectorAll('.user-bubble')[1];
      return question && Math.abs(question.getBoundingClientRect().top - box.getBoundingClientRect().top) < 30;
    }""")
    before = await scroller.evaluate('el => el.scrollTop')
    bounds = await second.bounding_box()
    x, y = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y + 48, steps=6)
    await page.mouse.up()
    assert await scroller.evaluate('el => el.scrollTop') > before + 80

    from base64 import b64decode
    png = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aXioAAAAASUVORK5CYII=')
    await page.locator('.composer input[type=file]:not([accept])').set_input_files([
        {'name': f'draft-{number}.png', 'mimeType': 'image/png', 'buffer': png} for number in (1, 2)])
    previews = page.get_by_role('button', name='查看原图', exact=True)
    await expect(previews).to_have_count(2)
    await previews.nth(1).click()
    gallery = page.get_by_role('dialog', name='草稿原图')
    await expect(gallery.get_by_role('img', name='draft-2.png')).to_be_visible()
    if capture:
        await capture_conversation_control(gallery, capture, 'draft-gallery-1440')
    await gallery.get_by_role('button', name='放大', exact=True).click()
    await expect(gallery.get_by_role('button', name='复位缩放与旋转')).to_have_text('120%')
    await gallery.get_by_role('button', name='顺时针旋转', exact=True).click()
    await expect(gallery.get_by_role('img')).to_have_attribute('style', re.compile(r'rotate\(90deg\)'))
    await page.keyboard.press('ArrowLeft')
    await expect(gallery.get_by_text('1 / 2', exact=True)).to_be_visible()
    await expect(gallery.get_by_role('button', name='复位缩放与旋转')).to_have_text('100%')
    await page.keyboard.press('Escape')
    await expect(gallery).to_have_count(0)

    await page.evaluate("location.hash = 'sessions/claude-code/transcript-terminal'")
    scroller = page.locator('.terminal .messages:visible')
    sticky = scroller.locator('.lingnet-sticky-prompt button')
    await expect(scroller.locator('.user-bubble')).to_have_count(3)
    await expect(rail).to_have_count(1)
    await expect(marks).to_have_count(3)
    await expect(scroller.get_by_role('status', name='正在加载会话记录')).to_have_count(0)
    await scroller.evaluate("""el => {
      const first = el.querySelector('.user-bubble').getBoundingClientRect();
      el.scrollTop += first.bottom - el.getBoundingClientRect().top + 140;
    }""")
    await expect(sticky).to_contain_text('导航提问 1')
    await sticky.click()
    await expect(sticky).to_have_count(0)
    assert not legacy, legacy
    await page.close()


async def check_execution_steps(browser, capture=None, process_capture=None, width=1440):
    page = await browser.new_page(viewport={'width': width, 'height': 900})
    legacy, reads = [], []
    allow_full_output = asyncio.Event()
    page.on('request', lambda request: legacy.append(request.url) if re.search(
        r'/(?:ToolGroup|ToolCard|ThinkingBlock|ToolIcon)(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    web = {'id': 'execution-web', 'name': '执行记录网页', 'ai': 'codex', 'group': 'web', 'folder': 'execution-fixture',
           'cwd': 'C:/fixture', 'status': 'idle', 'updated_at': 1, 'run_id': None, 'pid': None, 'control': False}
    terminal = {**web, 'id': 'execution-terminal', 'name': '执行记录终端', 'ai': 'claude-code', 'group': 'terminal'}
    history = [
        {'kind': 'user', 'text': '验证执行记录', 'mid': 'question'},
        {'kind': 'tool', 'id': 'read', 'name': 'Read', 'input': {'file_path': 'fixture.txt'}},
        {'kind': 'tool_result', 'tool_use_id': 'read', 'content': '输出开头', 'is_error': False, 'truncated': 9000, 'index': 2},
        {'kind': 'thinking', 'text': '先核对样例结果'},
        {'kind': 'tool', 'id': 'edit', 'name': 'Edit', 'input': {'file_path': 'fixture.txt', 'old_string': 'before', 'new_string': 'after'}},
        {'kind': 'tool_result', 'tool_use_id': 'edit', 'content': '写入被拒绝', 'is_error': True},
        {'kind': 'text', 'text': '本轮执行结束', 'mid': 'reply'},
    ]
    terminal_items = history + [{'kind': 'tool', 'id': 'pending', 'name': 'Bash', 'input': {'command': 'echo fixture'}}]

    async def fixture(route):
        parsed = urlsplit(route.request.url)
        path = parsed.path.removeprefix(ADMIN)
        if path == 'sessions':
            response = {'web': [web], 'terminal': [terminal], 'auto': [], 'terminal_label': '终端',
                        'folders': [{'id': 'execution-fixture', 'name': '执行分组', 'permission': 'manage'}]}
        elif path == 'chat':
            response = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                         'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
        elif path == 'chat/codex/sessions/execution-web/messages':
            response = {'items': history, 'start': 0, 'total': len(history), 'active_run': None}
        elif path == 'chat/codex/sessions/execution-web/items/2':
            reads.append(route.request.method)
            if len(reads) == 1:
                await route.fulfill(status=403, json={'detail': '没权限'})
                return True
            await allow_full_output.wait()
            response = {'content': '已授权的完整输出 <b>纯文本</b>'}
        elif path == 'terminals/execution-terminal/items':
            items = [] if parse_qs(parsed.query).keys() & {'after', 'before'} else terminal_items
            response = {'items': items, 'offset': len(terminal_items), 'start': 0}
        elif path == 'terminals/execution-terminal/screen':
            response = {'text': ''}
        elif path.endswith('/settings'):
            response = {'settings': {}}
        elif path.endswith('/channels'):
            response = {'channels': []}
        elif path.startswith('outbox/'):
            response = {'items': [], 'paused': False}
        else:
            return False
        await route.fulfill(json=response)
        return True

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/codex/execution-web', wait_until='commit')
    messages = page.locator('.lingnet-chat .messages:visible')
    process = messages.locator('.process').filter(has_text='处理过程')
    toggle = process.get_by_role('button', name='处理过程', exact=True)
    await expect(toggle).to_be_visible()
    if process_capture:
        await capture_conversation_control(process, process_capture, f'web-closed-{width}', directory='lingnet-transcript-process')
    await toggle.click()
    if process_capture != 'before':
        await expect(toggle).to_have_attribute('aria-expanded', 'true')
    group = messages.locator('.lingnet-execution-group')
    await group.get_by_role('button', name='已读取 1 个文件、编辑 1 个文件（1 次失败）', exact=True).click()
    assert not reads
    read = group.get_by_role('button', name='读取完成 fixture.txt', exact=True)
    async with page.expect_response(lambda response: response.url.endswith('/execution-web/items/2') and response.status == 403):
        await read.click()
    await expect(group.get_by_text('全文没取回，只显示开头', exact=False)).to_be_visible()
    await read.click()
    async with page.expect_request(lambda request: request.url.endswith('/execution-web/items/2')):
        await read.click()
    await expect(group.get_by_text('正在取回全文', exact=False)).to_be_visible()
    await read.click()
    await read.click()
    allow_full_output.set()
    output = group.get_by_text('已授权的完整输出 <b>纯文本</b>', exact=True)
    await expect(output).to_be_visible()
    await read.click()
    await read.click()
    await expect(output).to_be_visible()
    await group.get_by_role('button', name='已思考', exact=True).click()
    await expect(group.get_by_text('先核对样例结果', exact=True)).to_be_visible()
    await group.get_by_role('button', name='编辑失败 fixture.txt', exact=True).click()
    await expect(group.locator('[data-state=error] .execution-output')).to_have_text('写入被拒绝')
    if process_capture:
        await capture_conversation_control(process, process_capture, f'web-open-{width}', directory='lingnet-transcript-process')
    await toggle.click()
    await expect(process.locator('.process-body')).to_have_count(0)
    assert reads == ['GET', 'GET']
    if capture:
        await capture_conversation_control(group, capture, 'execution-1440')

    await page.evaluate("location.hash = 'sessions/claude-code/execution-terminal'")
    terminal_view = page.locator('.terminal .messages:visible')
    await expect(terminal_view.get_by_role('button', name='运行状态待确认 echo fixture', exact=True)).to_be_visible()
    await expect(terminal_view.get_by_role('status', name='正在加载会话记录')).to_have_count(0)
    await terminal_view.get_by_role('button', name='运行状态待确认 echo fixture', exact=True).click()
    await expect(terminal_view.get_by_text('$ echo fixture', exact=True)).to_be_visible()
    await terminal_view.get_by_role('button', name='处理过程', exact=True).click()
    await expect(terminal_view.locator('.lingnet-execution-group')).to_be_visible()
    if process_capture:
        await capture_conversation_control(terminal_view.locator('.process'), process_capture, f'terminal-open-{width}',
                                           directory='lingnet-transcript-process')
    assert reads == ['GET', 'GET'] and not legacy, (reads, legacy)
    await page.close()


async def check_permission_cards(browser, capture=None, workspace_phase=None):
    for width in (1440, 390) if capture or workspace_phase else (1440,):
        page = await browser.new_page(viewport={'width': width, 'height': 900}, reduced_motion='reduce')
        answers = []
        page.on('request', lambda req: answers.append((req.url.rsplit('/', 1)[-1], req.post_data_json))
                if req.method == 'POST' and '/runs/approval-run/permissions/' in req.url else None)
        await page.add_init_script("""(() => {
          const fetch = window.fetch.bind(window);
          window.fetch = (input, options) => String(input).includes('/runs/approval-run/events')
            ? Promise.resolve(new Response(new ReadableStream(), {headers: {'Content-Type': 'text/event-stream'}}))
            : fetch(input, options);
        })()""")
        web = {'id': 'approval-web', 'name': '审批测试', 'ai': 'codex', 'group': 'web', 'folder': 'approval-fixture',
               'cwd': 'C:/fixture', 'status': 'running', 'updated_at': 1, 'run_id': 'approval-run', 'pid': None, 'control': False}
        permissions = [
            {'type': 'permission', 'request_id': 'file', 'tool_name': 'Write', 'title': '写入样例文件',
             'description': '需要你确认保存位置', 'decision_reason': '目标文件需要确认',
             'input': {'file_path': 'C:/fixture/approval.txt', 'content': '审批样例内容'}},
            {'type': 'permission', 'request_id': 'plan', 'tool_name': 'ExitPlanMode', 'title': '批准样例计划',
             'input': {'plan': '**工作范围**\n\n核对样例，再汇总。'}},
            {'type': 'permission', 'request_id': 'questions', 'tool_name': 'AskUserQuestion',
             'input': {'questions': [
                 {'id': 'scope', 'question': '确定范围', 'header': '范围', 'multiSelect': True,
                  'options': [{'label': '正文', 'description': '包含正文'}, {'label': '附录'}]},
                 {'id': 'alias', 'question': '填写临时代号', 'isSecret': True},
             ]}},
        ]
        run = {'ai': 'codex', 'run_id': 'approval-run', 'session_id': web['id'], 'done': False, 'prompt': '',
               'permission_mode': 'read-only', 'pending_permissions': permissions, 'event_count': 0}
        retry = asyncio.Event()

        async def fixture(route):
            path = urlsplit(route.request.url).path.removeprefix(ADMIN)
            if path == 'sessions':
                response = {'web': [web], 'terminal': [], 'auto': [], 'terminal_label': '终端',
                            'folders': [{'id': 'approval-fixture', 'name': '测试分组', 'permission': 'manage'}]}
            elif path == 'chat':
                response = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                             'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
            elif path == 'chat/codex/sessions/approval-web/messages':
                response = {'items': [{'kind': 'user', 'text': '验证会话审批', 'mid': 'question'}],
                            'start': 0, 'total': 1, 'active_run': run}
            elif path == 'chat/codex/runs':
                response = [run]
            elif path == 'chat/codex/runs/approval-run/permissions/file' and not retry.is_set():
                await retry.wait()
                await route.fulfill(status=403, json={'detail': '当前操作者无权审批'})
                return True
            elif path.startswith('chat/codex/runs/approval-run/permissions/'):
                request_id = path.rsplit('/', 1)[-1]
                run['pending_permissions'] = [item for item in run['pending_permissions'] if item['request_id'] != request_id]
                response = {'ok': True}
            elif path.endswith('/settings'):
                response = {'settings': {}}
            elif path.endswith('/channels'):
                response = {'channels': []}
            elif path.startswith('outbox/'):
                response = {'items': [], 'paused': False}
            else:
                return False
            await route.fulfill(json=response)
            return True

        try:
            await attach(page, collection=fixture)
            await page.goto(BASE + PATH + '#sessions/codex/approval-web', wait_until='commit')
            cards = page.locator('.composer .permission')
            file_card = cards.filter(has_text='写入样例文件')
            plan = cards.filter(has_text='批准样例计划')
            question = cards.filter(has_text='确定范围')
            await expect(file_card.get_by_text('目标文件需要确认', exact=True)).to_be_visible()
            await file_card.get_by_role('button', name='展开内容').click()
            await expect(file_card.get_by_role('button', name='收起内容')).to_have_attribute('aria-expanded', 'true')
            await expect(file_card.locator('pre')).to_contain_text('审批样例内容')
            await file_card.get_by_label('拒绝理由（可选）').fill('  保存到别处  ')
            if workspace_phase:
                workspace = page.locator('.lingnet-chat:visible')
                await expect(workspace.get_by_text('验证会话审批', exact=True)).to_be_visible()
                await expect(workspace.get_by_role('textbox', name='消息')).to_be_visible()
                await expect(plan.get_by_text('工作范围', exact=True)).to_be_visible()
                await expect(question.get_by_text('填写临时代号', exact=True)).to_be_visible()
                assert await cards.evaluate_all('cards => cards.map(card => card.querySelector("strong, .question-title").textContent.trim())') == [
                    '写入样例文件', '批准样例计划', '范围确定范围',
                ]
                await workspace.locator('.composer-extras').evaluate('element => { element.scrollTop = 0 }')
                await capture_conversation_control(workspace, workspace_phase, f'permission-{width}', directory='lingnet-chat-workspace')
                continue
            folder = Path(os.environ['TEMP']) / 'codeyun' / 'lingnet-permission-card'
            if capture:
                folder.mkdir(parents=True, exist_ok=True)
                await file_card.screenshot(path=folder / f'{capture}-file-{width}.png', animations='disabled')
            async with page.expect_response(lambda response: response.url.endswith('/permissions/file') and response.status == 403):
                deny = file_card.get_by_role('button', name='拒绝', exact=True)
                if capture == 'before':
                    await deny.click()
                else:
                    await expect(file_card).to_have_class(re.compile(r'\blingnet-permission-card\b'))
                    await deny.evaluate('(button) => { button.click(); button.click(); }')
                await expect(file_card.get_by_role('button', name='允许', exact=True)).to_be_disabled()
                await expect(plan.get_by_role('button', name='允许', exact=True)).to_be_disabled()
                retry.set()
            await expect(page.get_by_text('当前操作者无权审批', exact=True)).to_be_visible()
            await expect(file_card.get_by_label('拒绝理由（可选）')).to_have_value('  保存到别处  ')
            await file_card.get_by_role('button', name='拒绝', exact=True).click()
            await expect(file_card).to_have_count(0)
            await plan.get_by_role('button', name='展开内容').click()
            await expect(plan.locator('.lingnet-react-markdown strong')).to_have_text('工作范围')
            await plan.get_by_role('button', name='允许', exact=True).click()
            await expect(plan).to_have_count(0)
            submit = question.get_by_role('button', name='提交回答')
            await expect(submit).to_be_disabled()
            await question.get_by_role('button', name='正文 包含正文').click()
            await question.get_by_role('button', name='附录', exact=True).click()
            if capture:
                await question.screenshot(path=folder / f'{capture}-question-{width}.png', animations='disabled')
            answer = question.get_by_placeholder('其他（自行输入）').nth(1)
            await expect(answer).to_have_attribute('type', 'password')
            await answer.fill('  模拟代号  ')
            if capture != 'before':
                await question.get_by_role('button', name='显示密码', exact=True).click()
                await expect(answer).to_have_attribute('type', 'text')
                await question.get_by_role('button', name='隐藏密码', exact=True).click()
                await expect(answer).to_have_attribute('type', 'password')
            await submit.click()
            await expect(question).to_have_count(0)
            assert answers == [
                ('file', {'allow': False, 'message': '保存到别处'}),
                ('file', {'allow': False, 'message': '保存到别处'}),
                ('plan', {'allow': True}),
                ('questions', {'allow': True, 'updated_input': {**permissions[-1]['input'],
                    'answers': {'scope': '正文, 附录', 'alias': '模拟代号'}}}),
            ], answers
        finally:
            retry.set()
            await page.close()


async def check_terminal_approval(browser, phase=None, width=1440):
    page = await browser.new_page(viewport={'width': width, 'height': 860})
    terminal = {'id': 'approval-first', 'name': '终端确认', 'ai': 'claude-code', 'group': 'terminal',
                'folder': 'approval-fixture', 'cwd': 'C:/fixture', 'status': 'waiting', 'updated_at': 1, 'control': True}
    console = {**terminal, 'id': 'approval-console', 'name': '终端原始画面'}
    readonly = {**terminal, 'id': 'approval-readonly', 'name': '只读终端', 'control': False}
    keys = []
    delayed, sent = asyncio.Event(), asyncio.Event()
    sent.set()

    async def fixture(route):
        request = route.request
        parsed = urlsplit(request.url)
        path = parsed.path.removeprefix(ADMIN)
        if path == 'sessions':
            result = {'web': [], 'terminal': [terminal, console, readonly], 'auto': [], 'terminal_label': '终端',
                      'folders': [{'id': 'approval-fixture', 'name': '确认分组', 'permission': 'manage'}]}
        elif path.startswith('terminals/') and path.endswith('/items'):
            items = [] if parse_qs(parsed.query) else [{'kind': 'user', 'text': '终端确认测试'}]
            result = {'items': items, 'offset': 1, 'start': 0}
        elif path == 'terminals/approval-first/screen':
            if not sent.is_set():
                delayed.set()
                await sent.wait()
            result = {'text': '─────────\n│ 是否继续？ │\n│ ❯ 1. 继续 │\n│ 2. 取消 │'}
        elif path == 'terminals/approval-console/screen':
            result = {'text': '\n'.join([f'原始屏幕第 {number} 行' for number in range(40)] + ['屏幕末尾'])}
        elif path == 'terminals/approval-first/key':
            assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
            keys.append(request.post_data_json['key'])
            await route.fulfill(status=403, json={'detail': '当前账号无法发送终端按键'})
            return True
        elif path.startswith('outbox/'):
            result = {'items': [], 'paused': False}
        else:
            return False
        await route.fulfill(json=result)
        return True

    try:
        calls, _ = await attach(page, collection=fixture)
        await page.goto(BASE + PATH + '#sessions/claude-code/approval-first', wait_until='commit')
        choice = page.locator('.terminal .choice:visible')
        await expect(choice.get_by_text('是否继续？', exact=True)).to_be_visible()
        confirm = choice.get_by_role('button', name='继续', exact=True)
        await expect(confirm).to_have_class(re.compile(r'\bselected\b'))
        if phase:
            await capture_conversation_control(choice, phase, f'options-{width}', directory='lingnet-terminal-approval')
        async with page.expect_response('**/terminals/approval-first/key') as denied:
            await confirm.click()
        assert (await denied.value).status == 403 and keys == ['1']
        await expect(page.get_by_role('alert').get_by_text('当前账号无法发送终端按键', exact=True)).to_be_visible()
        if phase != 'before':
            sent.clear()
            await asyncio.wait_for(delayed.wait(), timeout=10)
        await page.evaluate("location.hash = 'sessions/claude-code/approval-console'")
        screen = page.locator('.terminal .screen:visible')
        await expect(screen.get_by_text('屏幕末尾', exact=False)).to_be_visible()
        if not sent.is_set():
            async with page.expect_response('**/terminals/approval-first/screen') as previous:
                sent.set()
            assert '是否继续？' in (await (await previous.value).json())['text']
            await page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
            await expect(choice).to_have_count(0)
        assert await screen.evaluate('el => el.scrollHeight - el.scrollTop - el.clientHeight < 2')
        if phase:
            await capture_conversation_control(screen, phase, f'screen-{width}', directory='lingnet-terminal-approval')
        await page.evaluate("location.hash = 'sessions/claude-code/approval-readonly'")
        await expect(page.get_by_text('终端确认测试', exact=True)).to_be_visible()
        await expect(choice).to_have_count(0)
        await expect(screen).to_have_count(0)
        assert not any(path in ('terminals/approval-readonly/key', 'terminals/approval-readonly/screen')
                       for path, _ in calls)
    finally:
        sent.set()
        await page.close()


async def check_terminal_composer(browser, phase=None):
    for width in (1440, 390) if phase else (1440,):
        page = await browser.new_page(viewport={'width': width, 'height': 860}, has_touch=width == 390)
        terminal = {'id': 'composer-terminal', 'name': '输入框终端', 'ai': 'claude-code', 'group': 'terminal',
                    'folder': 'composer-manage', 'cwd': 'C:/fixture', 'status': 'busy', 'updated_at': 1, 'control': True}
        other = {**terminal, 'id': 'composer-other', 'name': '另一个可写终端', 'status': 'idle'}
        readonly = {**terminal, 'id': 'composer-readonly', 'name': '只读终端', 'folder': 'composer-read', 'control': False}
        writes, keys = [], []
        release_upload = asyncio.Event()
        release_upload.set()

        async def fixture(route):
            request = route.request
            parsed = urlsplit(request.url)
            path = parsed.path.removeprefix(ADMIN)
            if path == 'sessions':
                result = {'web': [], 'terminal': [terminal, other, readonly], 'auto': [], 'terminal_label': '终端',
                          'folders': [{'id': 'composer-manage', 'name': '可操作', 'permission': 'manage'},
                                      {'id': 'composer-read', 'name': '只读', 'permission': 'read'}]}
            elif path == 'chat':
                result = [{'id': 'claude-code', 'label': 'Claude Code', 'cwd': '', 'available': True, 'executable': 'fixture',
                           'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
            elif path.startswith('terminals/') and path.endswith('/items'):
                items = [] if parse_qs(parsed.query) else [{'kind': 'user', 'text': '终端已有提问', 'mid': 't1'}]
                result = {'items': items, 'offset': 1, 'start': 0}
            elif path.startswith('terminals/') and path.endswith('/screen'):
                result = {'text': ''}
            elif path == 'terminals/composer-terminal/key' and request.method == 'POST':
                assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                keys.append(request.post_data_json['key'])
                result = {'ok': True}
            elif path.startswith('outbox/claude-code/'):
                if request.method == 'POST':
                    assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                    writes.append((path, request.post_data_json))
                    result = {'run': None}
                else:
                    result = {'items': [], 'paused': False}
            elif path == 'chat/uploads':
                assert request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                await release_upload.wait()
                result = [{'path': 'C:/fixture/clipboard.png', 'name': 'clipboard.png', 'kind': 'image',
                           'media_type': 'image/png', 'size': 68}]
            else:
                return False
            await route.fulfill(json=result)
            return True

        async def paste_picture(field):
            await field.evaluate("""node => {
              const input = new DataTransfer();
              const png = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aXioAAAAASUVORK5CYII='), c => c.charCodeAt(0));
              input.items.add(new File([png], 'clipboard.png', {type:'image/png'}));
              node.dispatchEvent(new ClipboardEvent('paste', {bubbles:true, cancelable:true, clipboardData:input}));
            }""")

        try:
            await attach(page, collection=fixture)
            await page.goto(BASE + PATH + '#sessions/claude-code/composer-terminal', wait_until='commit')
            composer = page.locator('.terminal .composer:visible')
            field = composer.get_by_role('textbox')
            await expect(field).to_have_attribute('placeholder', re.compile('回车发送，Shift\\+回车换行'))
            await expect(field).to_have_css('height', '31px' if width == 1440 else '52px')
            await field.fill('终端草稿')
            await field.press('End')
            await field.press('Shift+Enter')
            await field.press('End')
            await field.press('a')
            await expect(field).to_have_value('终端草稿\na')
            await expect(field).to_be_focused()
            await expect(field).to_have_css('height', '52px')
            await field.fill('\n'.join(f'第 {line} 行' for line in range(16)))
            await expect(field).to_have_css('height', '178px')
            await field.fill('终端草稿\n续行')
            await page.reload(wait_until='commit')
            await expect(field).to_have_value('终端草稿\n续行')
            await field.evaluate("node => { node.focus(); node.setSelectionRange(4, 4) }")
            await paste_picture(field)
            await expect(field).to_have_value('终端草稿[Image #1]\n续行')
            await expect(composer.get_by_role('button', name='查看原图')).to_be_visible()
            assert await field.evaluate('node => node.selectionStart === 14 && node.selectionEnd === 14')
            if phase:
                folder = Path(os.environ['TEMP']) / 'codeyun' / 'terminal-composer'
                folder.mkdir(parents=True, exist_ok=True)
                await composer.screenshot(path=folder / f'{phase}-{width}.png', animations='disabled')
                terminal_view = page.locator('.terminal:visible')
                await expect(terminal_view.get_by_text('终端已有提问', exact=True)).to_be_visible()
                await expect(terminal_view.get_by_role('button', name='停止', exact=True)).to_be_visible()
                await capture_conversation_control(terminal_view, phase, f'writable-{width}', directory='lingnet-terminal-workspace')
            await composer.get_by_role('button', name='查看原图').click()
            await expect(page.get_by_role('dialog', name='草稿原图')).to_be_visible()
            await page.keyboard.press('Escape')
            await expect(page.get_by_role('dialog', name='草稿原图')).to_have_count(0)
            await composer.get_by_title('去掉', exact=True).click()
            await expect(field).to_have_value('终端草稿\n续行')
            await field.dispatch_event('keydown', {'key': 'Enter', 'isComposing': True})
            await field.dispatch_event('keydown', {'key': 'Enter', 'repeat': True})
            await expect(field).to_have_value('终端草稿\n续行')
            assert not writes and not keys
            async with page.expect_response(lambda response: response.url.endswith('/outbox/claude-code/composer-terminal')
                                            and response.request.method == 'POST'):
                await field.press('Control+Enter')
            await expect(field).to_have_value('')
            async with page.expect_response('**/terminals/composer-terminal/key'):
                await field.press('Escape')
            assert len(writes) == 1 and keys == ['esc'], (writes, keys)
            path, payload = writes[0]
            assert path == 'outbox/claude-code/composer-terminal'
            assert payload['channel'] == 'terminal' and payload['text'] == '终端草稿\n续行' and payload['steer'] is True

            if phase != 'before' and width == 1440:
                await field.fill('原终端')
                release_upload.clear()
                async with page.expect_request('**/chat/uploads'):
                    await paste_picture(field)
                await page.evaluate("location.hash = 'sessions/claude-code/composer-other'")
                await expect(field).to_have_attribute('placeholder', re.compile('另一个可写终端'))
                await field.fill('新终端')
                async with page.expect_response('**/chat/uploads') as result:
                    release_upload.set()
                await (await result.value).json()
                await page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')
                await expect(field).to_have_value('新终端')
                await expect(composer.get_by_role('button', name='查看原图')).to_have_count(0)
                async with page.expect_response(lambda response: response.url.endswith('/outbox/claude-code/composer-other')
                                                and response.request.method == 'POST'):
                    await field.press('Enter')
                assert writes[-1][1]['text'] == '新终端' and writes[-1][1]['steer'] is False
            await page.evaluate("location.hash = 'sessions/claude-code/composer-readonly'")
            await expect(page.get_by_text('终端已有提问', exact=True)).to_be_visible()
            await expect(composer).to_have_count(0)
            await expect(page.locator('.terminal').get_by_role('button', name='停止', exact=True)).to_have_count(0)
            if phase:
                await capture_conversation_control(page.locator('.terminal:visible'), phase, f'readonly-{width}', directory='lingnet-terminal-workspace')
        finally:
            release_upload.set()
            await page.close()


async def check_conversation_history(browser, phase=None):
    for width in (1440, 390) if phase else (1440,):
        page = await browser.new_page(viewport={'width': width, 'height': 860}, has_touch=width == 390)
        initial, older, terminal_ready, terminal_older = (asyncio.Event() for _ in range(4))
        requests, terminal_pages = [], []
        folder = Path(os.environ['TEMP']) / 'codeyun' / 'conversation-history'
        web = {'id': 'history-web', 'name': '历史网页会话', 'ai': 'codex', 'group': 'web', 'folder': 'history-fixture',
               'cwd': 'C:/fixture', 'status': 'idle', 'updated_at': 1, 'control': False}
        terminal = {**web, 'id': 'history-terminal', 'ai': 'claude-code', 'group': 'terminal', 'name': '历史终端会话'}
        messages = [{'kind': 'user', 'text': '最近的提问', 'mid': 'recent-user'},
                    {'kind': 'text', 'text': '最近的回答', 'mid': 'recent-reply'}]
        old_messages = [{'kind': 'user', 'text': '更早的提问', 'mid': 'old-user'},
                        {'kind': 'text', 'text': '更早的回答', 'mid': 'old-reply'}]
        terminal_messages = messages if phase else [
            {'kind': 'user', 'text': f'终端提问 {index}', 'mid': f'terminal-user-{index}'} for index in range(22)
        ] + messages

        async def fixture(route):
            parsed = urlsplit(route.request.url)
            path = parsed.path.removeprefix(ADMIN)
            if path == 'sessions':
                result = {'web': [web], 'terminal': [terminal], 'auto': [], 'terminal_label': '终端',
                          'folders': [{'id': 'history-fixture', 'name': '历史分组', 'permission': 'read'}]}
            elif path == 'chat':
                result = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                           'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
            elif path == 'chat/codex/sessions/history-web/messages':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                before = parse_qs(parsed.query).get('before')
                requests.append(before)
                if before:
                    assert before == ['2']
                    await older.wait()
                    result = {'items': old_messages, 'start': 0, 'total': 4, 'remaining_turns': 0}
                else:
                    await initial.wait()
                    result = {'items': messages, 'start': 2, 'total': 4, 'remaining_turns': 1, 'active_run': None}
            elif path == 'terminals/history-terminal/items':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                await terminal_ready.wait()
                query = parse_qs(parsed.query)
                start = 0 if phase else 2
                if 'before' in query:
                    terminal_pages.append(query['before'])
                    await terminal_older.wait()
                    result = {'items': old_messages, 'start': 0, 'offset': start}
                else:
                    result = {'items': [] if 'after' in query else terminal_messages,
                              'start': start, 'offset': start + len(terminal_messages)}
            elif path.endswith('/settings'):
                result = {'settings': {}}
            elif path.endswith('/channels'):
                result = {'channels': [], 'auto': {}}
            elif path.startswith('outbox/'):
                result = {'items': [], 'paused': False}
            else:
                return False
            await route.fulfill(json=result)
            return True

        try:
            await attach(page, collection=fixture)
            await page.goto(BASE + PATH + '#sessions/codex/history-web', wait_until='commit')
            history = page.locator('.lingnet-chat .messages:visible')
            loader = history.locator('.el-loading-mask') if phase == 'before' else history.get_by_role('status', name='正在加载会话记录')
            await expect(loader).to_be_visible()
            if phase:
                folder.mkdir(parents=True, exist_ok=True)
                await history.screenshot(path=folder / f'{phase}-loading-{width}.png', animations='disabled')
            initial.set()
            await expect(loader).to_have_count(0)
            await expect(history.get_by_text('最近的回答', exact=True)).to_be_visible()
            previous = history.get_by_role('button', name=re.compile('加载更早的对话.*还有 1 轮提问'))
            await expect(previous).to_be_visible()
            if phase:
                await history.screenshot(path=folder / f'{phase}-earlier-{width}.png', animations='disabled')
            await previous.click()
            await expect(previous).to_be_disabled()
            older.set()
            await expect(history.get_by_text('更早的回答', exact=True)).to_be_visible()
            await expect(history.get_by_text('最近的回答', exact=True)).to_be_visible()
            await expect(previous).to_have_count(0)
            assert requests.count(['2']) == 1, requests
            await page.evaluate("location.hash = 'sessions/claude-code/history-terminal'")
            terminal_history = page.locator('.terminal .messages:visible')
            terminal_loader = terminal_history.locator('.el-loading-mask') if phase == 'before' else terminal_history.get_by_role('status', name='正在加载会话记录')
            await expect(terminal_loader).to_be_visible()
            terminal_ready.set()
            await expect(terminal_history.get_by_text('最近的回答', exact=True)).to_be_visible()
            await expect(terminal_loader).to_have_count(0)
            await expect(page.locator('.terminal .composer')).to_have_count(0)
            if not phase:
                assert await terminal_history.evaluate('el => el.scrollHeight - el.scrollTop - el.clientHeight <= 8')
                assert not terminal_pages
                await terminal_history.evaluate('el => { el.scrollTop = 0 }')
                marker = terminal_history.get_by_text('终端提问 0', exact=True)
                busy = terminal_history.get_by_text('加载更早的消息…', exact=True)
                await expect(busy).to_be_visible()
                marker_position = "node => node.getBoundingClientRect().top - node.closest('.messages').getBoundingClientRect().top"
                initial_top = await marker.evaluate(marker_position)
                terminal_older.set()
                await expect(terminal_history.get_by_text('更早的回答', exact=True)).to_be_visible()
                await expect(busy).to_have_count(0)
                final_top = await marker.evaluate(marker_position)
                assert abs(final_top - initial_top) <= 24, (initial_top, final_top)
                assert terminal_pages == [['2']], terminal_pages
        finally:
            initial.set()
            older.set()
            terminal_ready.set()
            terminal_older.set()
            await page.close()


async def check_message_markdown(browser, phase=None):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    await page.context.grant_permissions(['clipboard-write'])
    fallback, local_reads = [], []
    page.on('request', lambda request: fallback.append(request.url) if re.search(
        r'/(?:MarkdownContent|MermaidBlock)(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
    await page.add_init_script("""(() => {
      const fetch = window.fetch.bind(window);
      const frames = [], connections = new Set();
      window.fetch = (input, options) => {
        if (!String(input).includes('/runs/markdown-run/events')) return fetch(input, options);
        const stream = new ReadableStream({start(controller) {
          const after = Number(new URL(input, location.href).searchParams.get('after'));
          for (const [seq, frame] of frames) if (seq >= after) controller.enqueue(frame);
          connections.add(controller);
          options.signal.addEventListener('abort', () => {
            if (connections.delete(controller)) controller.close();
          }, {once: true});
          window.sendFixtureEvent = event => {
            const {seq} = event;
            const frame = new TextEncoder().encode('data: ' + JSON.stringify(
              {...event, ts: Date.now()}) + String.fromCharCode(10, 10));
            frames.push([seq, frame]);
            for (const active of connections) active.enqueue(frame);
          };
          window.sendFixtureDelta = (seq, text) => window.sendFixtureEvent({type: 'delta', kind: 'text', seq, text});
        }});
        return Promise.resolve(new Response(stream, {headers: {'Content-Type': 'text/event-stream'}}));
      };
    })()""")
    web = {'id': 'markdown-web', 'name': '正文流式会话', 'ai': 'codex', 'group': 'web', 'folder': 'markdown-fixture',
           'cwd': 'C:/fixture', 'status': 'running', 'updated_at': 1, 'run_id': 'markdown-run', 'pid': None, 'control': False}
    terminal = {**web, 'id': 'markdown-terminal', 'name': '正文终端', 'ai': 'claude-code', 'group': 'terminal',
                'status': 'idle', 'run_id': None}
    run = {'ai': 'codex', 'run_id': 'markdown-run', 'session_id': web['id'], 'done': False, 'prompt': '',
           'permission_mode': 'read-only', 'pending_permissions': [], 'event_count': 0}
    terminal_items = [{'kind': 'user', 'text': '终端 Markdown', 'mid': 'question'},
                      {'kind': 'text', 'text': '终端 **加粗**\n\n| 表头 |\n| --- |\n| 表项 |', 'mid': 'reply'}]
    from base64 import b64decode
    image = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aXioAAAAASUVORK5CYII=')

    async def fixture(route):
        parsed = urlsplit(route.request.url)
        path = parsed.path.removeprefix(ADMIN)
        query = parse_qs(parsed.query)
        if path == 'sessions':
            result = {'web': [web], 'terminal': [terminal], 'auto': [], 'terminal_label': '终端',
                      'folders': [{'id': 'markdown-fixture', 'name': '正文分组', 'permission': 'manage'}]}
        elif path == 'chat':
            result = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                       'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
        elif path == 'chat/codex/sessions/markdown-web/messages':
            result = {'items': [{'kind': 'user', 'text': '网页 Markdown', 'mid': 'question'}],
                      'start': 0, 'total': 1, 'active_run': run}
        elif path == 'chat/files':
            local_reads.append((query.get('path', [''])[0], bool(route.request.headers.get('authorization'))))
            await route.fulfill(content_type='image/png', body=image)
            return True
        elif path == 'terminals/markdown-terminal/items':
            items = [] if set(query) & {'after', 'before'} else terminal_items
            result = {'items': items, 'offset': len(terminal_items), 'start': 0}
        elif path == 'terminals/markdown-terminal/screen':
            result = {'text': ''}
        elif path.endswith('/settings'):
            result = {'settings': {}}
        elif path.endswith('/channels'):
            result = {'channels': []}
        elif path.startswith('outbox/'):
            result = {'items': [], 'paused': False}
        else:
            return False
        await route.fulfill(json=result)
        return True

    await attach(page, collection=fixture)
    await page.goto(BASE + PATH + '#sessions/codex/markdown-web', wait_until='commit')
    await page.wait_for_function("typeof window.sendFixtureDelta === 'function'", timeout=12000)
    text = '**已有段落**\n\n![本机图片](file:///C:/fixture/safe.png)\n\n公式 $x^2$'
    await page.evaluate('(text) => window.sendFixtureDelta(20, text)', text)
    body = page.locator('.assistant .lingnet-react-markdown:visible')
    await expect(body.locator('strong')).to_have_text('已有段落')
    await expect(body.locator('.katex')).to_have_count(1)
    local_image = body.get_by_role('img', name='本机图片')
    await expect(local_image).to_have_attribute('src', re.compile(r'^blob:'))
    await local_image.evaluate('element => { window.fixtureImage = element }')
    await body.locator('strong').evaluate('element => { window.fixtureParagraph = element }')
    next_text = ('\n\n```text\nCOPY ME\n```\n\n```mermaid\nflowchart LR\nA --> B\n```\n\n'
                 '<a data-lingnet-local-file="C:/fixture/forged.png" href="javascript:void(0)" onclick="void(0)">无害文字</a>')
    await page.evaluate('(text) => window.sendFixtureDelta(21, text)', next_text)
    await expect(body.get_by_role('img', name='Mermaid 图表')).to_be_visible()
    assert await local_image.evaluate('element => element === window.fixtureImage')
    assert await body.locator('strong').evaluate('element => element === window.fixtureParagraph')
    assert await body.locator('a').filter(has_text='无害文字').get_attribute('href') is None
    assert await body.locator('[onclick], [data-lingnet-local-file="C:/fixture/forged.png"]').count() == 0
    await body.get_by_role('button', name='折叠代码').click()
    await expect(body.get_by_text('COPY ME', exact=True)).to_have_count(0)
    await body.get_by_role('button', name='展开代码').click()
    await body.get_by_role('button', name='复制代码').click()
    await expect(body.get_by_role('status').filter(has_text='已复制')).to_have_count(1)
    await local_image.click()
    viewer = page.get_by_role('dialog', name='消息原图')
    await expect(viewer.locator('img')).to_have_attribute('src', re.compile(r'^blob:'))
    async with page.expect_download() as download:
        await viewer.get_by_role('button', name='下载图片', exact=True).click()
    assert (await download.value).suggested_filename == 'safe.png'
    await viewer.get_by_role('button', name='关闭原图', exact=True).click()
    assert local_reads == [('C:/fixture/safe.png', True)], local_reads
    await page.evaluate("window.sendFixtureEvent({type:'error', seq:22, message:'本轮执行遇到错误'})")
    alert = page.get_by_role('alert').filter(has_text='本轮执行遇到错误')
    await expect(alert).to_be_visible()
    if phase:
        folder = Path(os.environ['TEMP']) / 'codeyun' / 'conversation-history'
        await alert.screenshot(path=folder / f'{phase}-error.png', animations='disabled')

    await page.evaluate("location.hash = 'sessions/claude-code/markdown-terminal'")
    terminal_body = page.locator('.terminal .lingnet-react-markdown:visible')
    await expect(terminal_body.locator('strong')).to_have_text('加粗')
    await expect(terminal_body.get_by_role('cell', name='表项')).to_be_visible()
    assert not fallback, fallback
    await page.close()


async def check_message_surfaces(browser, capture=None, mode='metrics', card_capture=None):
    feedback = mode == 'feedback'
    menus = mode == 'menus'
    gallery = mode == 'gallery'
    for width in (1440, 390):
        page = await browser.new_page(viewport={'width': width, 'height': 860}, has_touch=width == 390)
        legacy = []
        old_components = {'feedback': 'FeedbackBar|FeedbackEditor|TagInput', 'metrics': 'PriceDetails|QuestionSize',
                          'menus': 'MessageMenu', 'gallery': 'MessageImageViewer|MessageImagePreview'}[mode]
        page.on('request', lambda request: legacy.append(request.url) if re.search(
            rf'/(?:{old_components})(?:-[^.]+)?\.(?:vue|js)(?:\?|$)', request.url) else None)
        web = {'id': 'metric-web', 'name': '用量会话', 'ai': 'codex', 'group': 'web', 'folder': 'metric',
               'cwd': '', 'status': 'idle', 'updated_at': 1, 'run_id': None, 'pid': None, 'control': False}
        terminal = {**web, 'id': 'metric-terminal', 'name': '用量终端', 'ai': 'claude-code', 'group': 'terminal'}
        image = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aXioAAAAASUVORK5CYII='
        items = [
            {'kind': 'user', 'text': '用量检查' if menus else '用量检查 [Image #1]', 'mid': 'question', 'ts': 1},
            {'kind': 'image', 'src': image},
            {'kind': 'text', 'text': '统计已记录', 'mid': 'reply', 'model': '样例模型', 'ts': 2,
             'tokens': {'input': 2500, 'output': 0}, 'cost': {'usd': 0.02, 'breakdown': [
                 {'kind': 'input', 'label': '输入', 'tokens': 2500, 'usd': 0.02},
                 {'kind': 'output', 'label': '输出', 'tokens': 0, 'usd': 0}]}},
        ]
        if card_capture:
            items[0]['text'] += '\n\n附件（已保存在本机）：\n- C:/fixture/report.pdf（报告.pdf，4096 字节）'
            items[2]['text'] = '**统计已记录**\n\n这是一条带附件的回复。'
        if gallery:
            from base64 import b64encode
            from io import BytesIO
            from PIL import Image, ImageDraw
            for i, color in enumerate(('#608ac2', '#d38042')):
                pic = Image.new('RGB', (480, 270), color)
                painter = ImageDraw.Draw(pic)
                painter.rectangle((30, 32, 449, 236), fill='#edf2f8')
                painter.line((70, 197, 169, 143, 215, 174, 330, 91, 400, 130 - i * 16), fill=color, width=7)
                buffer = BytesIO()
                pic.save(buffer, format='PNG')
                source = 'data:image/png;base64,' + b64encode(buffer.getvalue()).decode()
                if i == 0:
                    items[1]['src'] = source
                else:
                    items.insert(2, {'kind': 'image', 'src': source})
        writes = []
        records = []
        stars = []
        deny_comment = feedback and capture != 'before'
        deny_excerpt = menus and capture != 'before'
        excerpts = []

        async def fixture(route):
            nonlocal deny_comment, deny_excerpt
            parsed = urlsplit(route.request.url)
            path = parsed.path.removeprefix(ADMIN)
            method = route.request.method
            if path.startswith('outbox/') and route.request.method != 'GET':
                writes.append(path)
            if path == 'sessions':
                result = {'web': [web], 'terminal': [terminal], 'auto': [], 'terminal_label': '终端',
                          'folders': [{'id': 'metric', 'name': '用量分组', 'permission': 'read'}]}
            elif path == 'chat':
                result = [{'id': 'codex', 'label': 'Codex', 'cwd': '', 'available': True, 'executable': 'fixture',
                           'default_mode': 'read-only', 'permission_modes': {'read-only': '只读'}, 'models': [], 'default_model': ''}]
            elif path == 'chat/codex/sessions/metric-web/messages':
                result = {'items': items, 'start': 0, 'total': len(items), 'active_run': None}
            elif card_capture and path == 'chat/uploads/file':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                assert parse_qs(parsed.query) == {'path': ['C:/fixture/report.pdf']}
                await route.fulfill(status=403, json={'detail': '附件只供作者读取'})
                return True
            elif path == 'terminals/metric-terminal/items':
                result = {'items': [] if set(parse_qs(parsed.query)) & {'before', 'after'} else items, 'offset': len(items), 'start': 0}
            elif path == 'terminals/metric-terminal/screen':
                result = {'text': ''}
            elif path.endswith('/channels'):
                result = {'channels': [], 'auto': {}}
            elif path.endswith('/settings'):
                result = {'settings': {}}
            elif path.startswith('outbox/'):
                result = {'items': [], 'paused': False}
            elif path == 'feedback' and method == 'GET':
                result = {'items': records, 'total': len(records)}
            elif path == 'feedback/tags':
                result = ['评论', '待办']
            elif path == 'feedback' and method == 'POST':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                orig = route.request.post_data_json
                if orig.get('remark') and deny_comment:
                    deny_comment = False
                    await route.fulfill(status=403, json={'detail': '当前账号没有评论权限'})
                    return True
                record = {**orig, 'id': orig.get('id') or 'feedback-id', 'role': 'user', 'derived': [],
                          'created_at': 1, 'updated_at': 1, 'snapshot': {'role': 'user', 'text': '用量检查'}}
                records[:] = [record]
                result = {'item': record}
            elif path == 'feedback/feedback-id' and method == 'DELETE':
                records.clear()
                result = {'ok': True}
            elif path == 'favorites':
                if method == 'POST':
                    stars[:] = [route.request.post_data_json['message_id']]
                elif method == 'DELETE':
                    stars.clear()
                result = list(stars)
            elif menus and path == 'chat/codex/sessions/metric-web/excerpts':
                result = excerpts
            elif menus and path == 'chat/codex/sessions/metric-web/excerpts/question':
                assert route.request.headers.get('authorization') == 'Bearer lingnet-navigation-fixture'
                if method == 'PUT':
                    if deny_excerpt:
                        deny_excerpt = False
                        await route.fulfill(status=403, json={'detail': '当前账号不能加入摘录'})
                        return True
                    result = {'message_id': 'question', 'role': 'user', 'text': '用量检查', 'ts': 1}
                    excerpts[:] = [result]
                else:
                    assert method == 'DELETE'
                    excerpts.clear()
                    result = {'ok': True}
            else:
                return False
            await route.fulfill(json=result)
            return True

        calls, _ = await attach(page, collection=fixture)
        await page.route('**/api/exchange-rates', lambda route: route.fulfill(
            json={'base': 'USD', 'rates': {'CNY': 7.2}, 'rate_date': '2026-11-27', 'provider': 'fixture'}))
        await page.goto(BASE + PATH + '#sessions/codex/metric-web', wait_until='commit')
        await expect(page.get_by_text('用量检查', exact=False).first).to_be_visible(timeout=10000)
        assert any(path.endswith('/metric-web/messages') for path, _ in calls), calls
        if card_capture:
            for kind in ('web', 'terminal'):
                if kind == 'terminal':
                    await page.evaluate("location.hash = 'sessions/claude-code/metric-terminal'")
                thread = page.locator(('.terminal' if kind == 'terminal' else '.lingnet-chat') + ' .messages:visible')
                prompt = thread.locator('.user-msg').filter(has_text='用量检查')
                reply = thread.locator('.assistant').filter(has_text='统计已记录')
                file = prompt.get_by_role('button', name=re.compile('报告.pdf'))
                await expect(file).to_be_visible()
                await expect(reply.locator('strong')).to_have_text('统计已记录')
                await expect(reply.get_by_text('样例模型', exact=True)).to_be_attached()
                await reply.hover()
                await expect(reply.locator('.price-trigger')).to_have_css('opacity', '1')
                await capture_conversation_control(reply, card_capture, f'{kind}-reply-{width}', directory='lingnet-message-cards')
                await prompt.hover()
                await capture_conversation_control(prompt, card_capture, f'{kind}-prompt-{width}', directory='lingnet-message-cards')
            async with page.expect_response(lambda response: '/chat/uploads/file?' in response.url) as denied:
                await file.click()
            assert (await denied.value).status == 403
            await expect(page.get_by_role('alert').get_by_text('取回附件失败：HTTP 403')).to_be_visible()
            await page.close()
            continue
        if gallery:
            await check_message_gallery(page, width, capture)
            if capture != 'before':
                assert not legacy and not writes, (legacy, writes)
            await page.close()
            continue
        if menus:
            await check_message_menus(page, width, capture, image)
            if capture != 'before':
                assert not legacy and not writes, (legacy, writes)
            await page.close()
            continue
        if feedback:
            await check_message_feedback(page, width, capture, calls)
            if capture != 'before':
                if width == 1440:
                    await page.evaluate("location.hash = 'sessions/claude-code/metric-terminal'")
                    reply = page.locator('.terminal .msg.assistant').filter(has_text='统计已记录')
                    await reply.hover()
                    await reply.get_by_role('button', name='点踩', exact=True).click(button='right')
                    scope = page.get_by_role('menu', name='问题范围')
                    await expect(scope).to_be_visible()
                    await page.keyboard.press('Escape')
                    await expect(scope).to_have_count(0)
                assert not legacy, legacy
            await page.close()
            continue
        question = page.locator('.question-size:visible')
        price = page.locator('.price-trigger:visible')
        for anchor, text, name in ((question, '图片 1', 'estimate'), (price, '已估算合计', 'price')):
            await expect(anchor).to_be_visible()
            await anchor.locator('xpath=ancestor::*[contains(concat(" ", normalize-space(@class), " "), " msg ")][1]').hover()
            await anchor.hover()
            popup = page.get_by_role('tooltip').filter(has_text=text)
            await expect(popup).to_be_visible()
            if name == 'estimate':
                await expect(popup.get_by_text('1 × 1 px', exact=True)).to_be_visible()
            else:
                await expect(popup.get_by_role('table', name='本轮费用明细')).to_be_visible()
                await expect(popup.get_by_role('row').filter(has_text='输出').get_by_role('cell', name='0', exact=True)).to_be_visible()
            if capture:
                folder = Path(os.environ['TEMP']) / 'codeyun' / 'message-metrics'
                folder.mkdir(parents=True, exist_ok=True)
                await page.evaluate('document.fonts.ready')
                await popup.screenshot(path=folder / f'{capture}-{name}-{width}.png', animations='disabled')
            if capture != 'before':
                await page.keyboard.press('Escape')
                await expect(popup).to_have_count(0)
                if width == 390:
                    await anchor.tap()
                    await expect(popup).to_be_visible()
                    await anchor.tap()
                else:
                    await anchor.focus()
                    await expect(popup).to_be_visible()
                    await page.keyboard.press('Escape')
                await expect(popup).to_have_count(0)
        if capture != 'before':
            assert not legacy and not writes, (legacy, writes)
            if width == 1440:
                await page.evaluate("location.hash = 'sessions/claude-code/metric-terminal'")
                terminal_price = page.locator('.terminal .price-trigger:visible')
                await terminal_price.locator('xpath=ancestor::*[contains(concat(" ", normalize-space(@class), " "), " msg ")][1]').hover()
                await terminal_price.hover()
                await expect(page.get_by_role('table', name='本轮费用明细')).to_be_visible()
        await page.close()


async def check_message_menus(page, width, phase, image):
    message = page.locator('.msg.user-msg').filter(has_text='用量检查')
    text = message.locator('.user-bubble')
    picture = message.locator('.image-thumb img')
    if width == 390 and phase != 'before':
        # The touch target follows the thumbnail. Wait for its intrinsic size before sampling coordinates.
        await picture.evaluate('image => image.decode()')
    if phase:
        folder = Path(os.environ['TEMP']) / 'codeyun' / 'message-menus'
        folder.mkdir(parents=True, exist_ok=True)
    for target, label, name in ((text, '引用这条消息', 'text'), (picture, '复制图片地址', 'image')):
        entry = page.get_by_role('menuitem', name=label, exact=True)
        if width == 390 and phase != 'before' and name == 'text':
            await open_by_long_press(page, target, entry, text='用量检查')
        else:
            await target.click(button='right')
        await expect(entry).to_be_visible()
        menu = page.get_by_role('menu').filter(has=entry)
        if phase:
            await page.evaluate('document.fonts.ready')
            await menu.screenshot(path=folder / f'{phase}-{name}-{width}.png', animations='disabled')
        if phase == 'before':
            await page.mouse.click(2, 2)
            continue
        await page.keyboard.press('Escape')
        await expect(menu).to_have_count(0)
    if phase == 'before':
        return
    await page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    await picture.click(button='right')
    await page.get_by_role('menuitem', name='复制图片地址', exact=True).click()
    assert await page.evaluate('navigator.clipboard.readText()') == image
    if width == 1440:
        await picture.click()
        viewer = page.get_by_role('dialog', name='消息原图')
        await viewer.locator('img').click(button='right')
        viewer_menu = viewer.get_by_role('menu', name='图片操作')
        await expect(viewer_menu.get_by_role('menuitem', name='下载图片', exact=True)).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(viewer_menu).to_have_count(0)
        await expect(viewer).to_be_visible()
        await viewer.get_by_role('button', name='关闭原图', exact=True).click()
        await expect(viewer).to_have_count(0)
    assert await text.evaluate("""node => {
      const range = document.createRange();
      range.selectNodeContents(node);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      const allowed = node.dispatchEvent(new MouseEvent('contextmenu', {bubbles:true, cancelable:true, button:2}));
      const text = selection.toString();
      selection.removeAllRanges();
      return allowed && text === '用量检查';
    }""")
    await expect(page.get_by_role('menu', name='消息操作')).to_have_count(0)
    await text.click(button='right')
    await page.keyboard.press('Home')
    await expect(page.get_by_role('menuitem', name='引用这条消息', exact=True)).to_be_focused()
    await page.keyboard.press('Enter')
    await expect(page.locator('.quote-item').get_by_text('用量检查', exact=True)).to_be_visible()
    await text.click(button='right')
    await page.get_by_role('menuitem', name='加入会话摘录', exact=True).click()
    await expect(page.get_by_text('当前账号不能加入摘录', exact=True)).to_be_visible()
    await text.click(button='right')
    await page.get_by_role('menuitem', name='加入会话摘录', exact=True).click()
    await expect(page.get_by_text('已加入会话摘录', exact=True)).to_be_visible()
    await text.click(button='right')
    await page.get_by_role('menuitem', name='移除会话摘录', exact=True).click()
    await text.click(button='right')
    await expect(page.get_by_role('menuitem', name='加入会话摘录', exact=True)).to_be_visible()


async def check_message_gallery(page, width, phase):
    message = page.locator('.msg.user-msg').filter(has_text='用量检查')
    thumbnail = message.locator('.image-thumb')
    if phase:
        folder = Path(os.environ['TEMP']) / 'codeyun' / 'message-gallery'
        folder.mkdir(parents=True, exist_ok=True)
    if width == 1440:
        await thumbnail.hover()
        preview = page.locator('img.peek:visible')
        await expect(preview).to_have_count(1)
        if phase:
            await preview.screenshot(path=folder / f'{phase}-peek.png', animations='disabled')
    await thumbnail.click()
    viewer = page.locator('.el-image-viewer__wrapper') if phase == 'before' else page.get_by_role('dialog', name='消息原图')
    await expect(viewer.locator('img').first).to_be_visible()
    if phase:
        await page.evaluate('document.fonts.ready')
        await page.screenshot(path=folder / f'{phase}-gallery-{width}.png', animations='disabled')
    if phase == 'before':
        return
    await expect(viewer.locator('.gallery-count')).to_have_text('2 / 2')
    picture = viewer.locator('img')
    await page.keyboard.press('Space')
    await expect(viewer).to_have_attribute('data-original', 'true')
    await page.keyboard.press('Space')
    await expect(viewer).to_have_attribute('data-original', 'false')
    await viewer.get_by_role('button', name='放大', exact=True).click()
    await expect(picture).to_have_attribute('style', re.compile(r'scale\(1\.2\)'))
    await viewer.get_by_role('button', name='顺时针旋转', exact=True).click()
    await expect(picture).to_have_attribute('style', re.compile(r'rotate\(90deg\)'))
    await viewer.get_by_role('button', name='按原始大小查看', exact=True).click()
    await expect(picture).to_have_attribute('style', re.compile(r'scale\(1\)'))
    await page.keyboard.press('ArrowLeft')
    await expect(viewer.locator('.gallery-count')).to_have_text('1 / 2')
    if width == 1440:
        await page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
        await viewer.get_by_role('button', name='复制图片', exact=True).click()
        await expect(viewer.get_by_text('已复制图片，可直接粘贴', exact=True)).to_be_visible()
        assert await page.evaluate("(async () => (await navigator.clipboard.read()).some(item => item.types.includes('image/png')))()")
    async with page.expect_download() as download:
        await viewer.get_by_role('button', name='下载图片', exact=True).click()
    assert (await download.value).suggested_filename == 'image-1.png'
    await page.keyboard.press('Escape')
    await expect(viewer).to_have_count(0)
    await expect(thumbnail).to_be_focused()
    await message.get_by_role('button', name='[Image #1]', exact=True).click()
    await expect(viewer.locator('.gallery-count')).to_have_text('1 / 2')
    await viewer.get_by_role('button', name='关闭原图', exact=True).click()


async def open_by_long_press(page, target, expected, *, text=None):
    await target.scroll_into_view_if_needed()
    if text:
        bounds = await target.evaluate("""(element, text) => {
          const walker = element.ownerDocument.createTreeWalker(element, NodeFilter.SHOW_TEXT);
          let node;
          while ((node = walker.nextNode())) {
            const index = node.textContent.indexOf(text);
            if (index < 0) continue;
            const range = element.ownerDocument.createRange();
            range.setStart(node, index);
            range.setEnd(node, index + text.length);
            return range.getBoundingClientRect().toJSON();
          }
          return null;
        }""", text)
    else:
        bounds = await target.bounding_box()
    assert bounds is not None
    touch = await page.context.new_cdp_session(page)
    await touch.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [
        {'x': bounds['x'] + bounds['width'] / 2, 'y': bounds['y'] + bounds['height'] / 2},
    ]})
    try:
        await expect(expected).to_be_visible()
    finally:
        await touch.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
        await touch.detach()


async def check_message_feedback(page, width, phase, calls):
    message = page.locator('.msg.user-msg').filter(has_text='用量检查')
    await message.hover()
    bar = message.locator('.feedback')
    quick = bar.get_by_role('button', name='标记问题', exact=True)
    scope = page.get_by_role('menu', name='问题范围')
    if width == 390 and phase != 'before':
        await open_by_long_press(page, quick, scope)
        assert not [path for path, method in calls if method != 'GET' and path == 'feedback']
    else:
        await quick.press('ArrowDown')
    await expect(scope).to_be_visible()
    if phase:
        folder = Path(os.environ['TEMP']) / 'codeyun' / 'message-feedback'
        folder.mkdir(parents=True, exist_ok=True)
        await page.evaluate('document.fonts.ready')
        await scope.screenshot(path=folder / f'{phase}-scope-{width}.png', animations='disabled')
    await scope.get_by_role('menuitemradio', name=re.compile('^个人偏好未对齐')).click()
    await expect(bar.get_by_role('button', name='取消标记问题', exact=True)).to_be_visible()
    await message.hover()
    await bar.get_by_title('写一条评论', exact=True).click()
    comment = bar.get_by_placeholder(re.compile(r'^评论'))
    await expect(comment).to_be_visible()
    if phase:
        await bar.screenshot(path=folder / f'{phase}-editor-{width}.png', animations='disabled')
    if phase == 'before':
        return
    await comment.fill('补充一条问题线索')
    await comment.press('Control+Enter')
    await expect(bar.get_by_role('alert')).to_have_text('当前账号没有评论权限')
    await expect(comment).to_have_value('补充一条问题线索')
    await comment.press('Control+Enter')
    entry = bar.get_by_title('补充一条问题线索', exact=True)
    await expect(entry).to_be_visible()
    await bar.get_by_role('button', name='取消标记问题', exact=True).click()
    await expect(entry).to_be_visible()
    await expect(quick).to_have_attribute('aria-pressed', 'false')
    await bar.get_by_title('收藏', exact=True).click()
    await expect(bar.get_by_title('取消收藏', exact=True)).to_be_visible()
    await bar.get_by_title('取消收藏', exact=True).click()
    await expect(bar.get_by_title('收藏', exact=True)).to_be_visible()
    await entry.hover()
    await entry.locator('..').get_by_title('删除这条评论', exact=True).click()
    await expect(entry).to_have_count(0)
    assert [method for path, method in calls if method != 'GET' and path.startswith(('feedback', 'favorites'))] == [
        'POST', 'POST', 'POST', 'POST', 'POST', 'DELETE', 'DELETE',
    ]


async def check_denial_and_logout(browser):
    denied = await browser.new_page()
    calls, chunks = await attach(denied, allowed=False)
    await denied.goto(BASE + PATH + '#combos', wait_until='commit')
    await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
    assert not calls and not chunks
    await denied.close()

    page = await browser.new_page()
    skill_gate = asyncio.Event()
    await attach(page, skill_gate=skill_gate)
    await page.goto(BASE + PATH + '#feedback', wait_until='commit')
    nav = page.get_by_role('navigation', name='灵网主导航')
    await expect(nav.get_by_role('link', name='评论收藏')).to_have_attribute('aria-current', 'page')
    async with page.expect_request(lambda item: urlsplit(item.url).path == ADMIN + 'skills'):
        await nav.get_by_role('link', name='技能').click()
    await page.get_by_role('button', name='账号：lingnet-fixture').click()
    async with page.expect_event('requestfailed', lambda item: urlsplit(item.url).path == ADMIN + 'skills'):
        await page.get_by_role('menuitem', name='退出登录').click()
    skill_gate.set()
    await expect(nav).not_to_be_visible()
    await page.close()


async def main():
    expect.set_options(timeout=25000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            if os.environ.get('LINGNET_UNSENT_LEGACY_DRAFT'):
                for width in (1440, 390):
                    await check_unsent_legacy_draft(browser, width)
                    print(f'{width}px unsent legacy draft passed')
                return
            if capture := os.environ.get('LINGNET_PERMISSION_CAPTURE'):
                await check_permission_cards(browser, capture)
                return
            if capture := os.environ.get('LINGNET_CHAT_WORKSPACE_CAPTURE'):
                await check_permission_cards(browser, workspace_phase=capture)
                return
            if capture := os.environ.get('LINGNET_CONVERSATION_CONTROLS_CAPTURE'):
                for width in (1440, 390):
                    await check_queued_rows(browser, capture, width)
                await check_transcript_navigation(browser, capture)
                await check_execution_steps(browser, capture)
                await check_permission_cards(browser, capture)
                return
            if capture := os.environ.get('LINGNET_TRANSCRIPT_PROCESS_CAPTURE'):
                for width in (1440, 390):
                    await check_execution_steps(browser, process_capture=capture, width=width)
                    await check_terminal_approval(browser, capture, width)
                return
            if capture := os.environ.get('LINGNET_SESSION_PANELS_CAPTURE'):
                await check_session_documents(browser, capture)
                await check_session_info(browser, capture)
                await check_side_questions(browser, capture)
                await check_device_messages(browser, capture)
                await check_session_file_browser(browser, capture)
                return
            if capture := os.environ.get('LINGNET_HOST_FEEDBACK_CAPTURE'):
                await check_sidebar_menus(browser, feedback_capture=capture)
                return
            if capture := os.environ.get('LINGNET_METRICS_CAPTURE'):
                await check_message_surfaces(browser, capture)
                return
            if capture := os.environ.get('LINGNET_MESSAGE_CARD_CAPTURE'):
                await check_message_surfaces(browser, card_capture=capture)
                return
            if capture := os.environ.get('LINGNET_FEEDBACK_CAPTURE'):
                await check_message_surfaces(browser, capture, 'feedback')
                return
            if capture := os.environ.get('LINGNET_MENU_CAPTURE'):
                await check_message_surfaces(browser, capture, 'menus')
                return
            if capture := os.environ.get('LINGNET_GALLERY_CAPTURE'):
                await check_message_surfaces(browser, capture, 'gallery')
                return
            if capture := os.environ.get('LINGNET_HISTORY_CAPTURE'):
                await check_conversation_history(browser, capture)
                await check_message_markdown(browser, capture)
                return
            if capture := os.environ.get('LINGNET_TERMINAL_COMPOSER_CAPTURE'):
                await check_terminal_composer(browser, capture)
                return
            if capture := os.environ.get('LINGNET_SIDEBAR_MENU_CAPTURE'):
                await check_sidebar_menus(browser, capture)
                return
            if capture := os.environ.get('LINGNET_NEW_SESSION_CAPTURE'):
                await check_new_session_control(browser, capture)
                return
            if capture := os.environ.get('LINGNET_SIDEBAR_DIALOGS_CAPTURE'):
                for width in (1280, 390):
                    await check_folder_dialogs(browser, capture, width)
                    await check_sidebar_settings(browser, capture, width)
                return
            if capture := os.environ.get('LINGNET_SIDEBAR_STATE_CAPTURE'):
                for width in (1440, 390):
                    await check_sidebar_settings(browser, width=width, state_capture=capture)
                return
            if capture := os.environ.get('LINGNET_DOCK_CAPTURE'):
                await check_session_docking(browser, capture)
                return
            if capture := os.environ.get('LINGNET_COMBOS_CAPTURE'):
                await check_combos(browser, phase=capture)
                return
            for width in (1280, 390):
                await check_host_bridge_retry(browser, width)
                await check_primary_handoff(browser, width)
            for width in (1440, 390):
                for secondary in (True, False):
                    await check_native_device_settings(browser, width, secondary=secondary)
            for width in (1280, 390):
                await check_hosted_session_resources(browser, width)
            await check_navigation(browser)
            await check_collection(browser)
            await check_memory(browser)
            await check_skills(browser)
            await check_device_settings(browser)
            await check_session_documents(browser)
            await check_session_info(browser)
            await check_side_questions(browser)
            await check_device_messages(browser)
            await check_combos(browser)
            await check_sidebar_menus(browser)
            await check_new_session_control(browser)
            await check_folder_dialogs(browser)
            await check_session_file_browser(browser)
            await check_sidebar_settings(browser)
            await check_session_docking(browser)
            await check_retained_web_panes(browser)
            await check_queued_rows(browser)
            await check_transcript_navigation(browser)
            await check_execution_steps(browser)
            await check_permission_cards(browser)
            await check_terminal_composer(browser)
            await check_terminal_approval(browser)
            await check_conversation_history(browser)
            await check_message_markdown(browser)
            await check_message_surfaces(browser)
            await check_message_surfaces(browser, mode='feedback')
            await check_message_surfaces(browser, mode='menus')
            await check_message_surfaces(browser, mode='gallery')
            await check_denial_and_logout(browser)
        finally:
            await browser.close()
    print('Lingnet browser scenarios passed')


if __name__ == '__main__':
    asyncio.run(main())
