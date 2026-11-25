"""Verify host navigation and account teardown with simulated Lingnet APIs."""
import asyncio
import re
import sys
from urllib.parse import parse_qs, unquote, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/lingnet'
PERMISSION = 'cluster.lingnet'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountLingnetPanels(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')
VUE_RUNTIME = re.compile(r'/assets/(?:vue-runtime|vue-router|pinia)-[^/]+\.js(?:\?|$)')
ADMIN = '/api/lingnet/admin/'


async def attach(page, *, allowed=True, pause=None, skill_gate=None, collection=None):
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
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 71, 'is_superuser': False},
                'effective_keys': [PERMISSION] if allowed else [],
                'flat_items': {PERMISSION: {'visible': allowed, 'effective_value': allowed}},
            })
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'lingnet-fixture', 'user_id': 71})
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 71, 'username': 'lingnet-fixture', 'is_superuser': False})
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


async def check_session_documents(browser):
    page = await browser.new_page(viewport={'width': 1440, 'height': 900})
    legacy_assets = []
    page.on('request', lambda request: legacy_assets.append(request.url) if re.search(
        r'/(?:MemoryPanel|SkillsPanel|SessionMemosPanel|SessionExcerptsPanel)(?:-[^.]+)?\.(?:vue|js)(?:\?|$)',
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
    await page.get_by_role('button', name='备忘', exact=True).click()
    memo_panel = page.locator('[data-dock-tool="session-memos"]')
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
    assert await diagram.evaluate('image => image.decode().then(() => image.naturalWidth > 0)')
    await excerpt_panel.get_by_role('button', name='编辑', exact=True).click()
    dialog = page.get_by_role('dialog', name='编辑摘录')
    excerpt_body = dialog.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor][contenteditable="true"]')
    await expect(excerpt_body).to_contain_text('摘录正文')
    await excerpt_body.get_by_text('摘录正文', exact=True).click()
    await excerpt_body.press('End')
    await page.keyboard.insert_text('补充')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(excerpt_panel.get_by_text('摘录正文补充')).to_be_visible()
    await excerpt_panel.get_by_role('button', name='移除摘录').click()
    await expect(excerpt_panel.get_by_text('右键消息可加入摘录。')).to_be_visible()
    assert ('skills', 'C:/alpha/src') in observed and ('skills', 'C:/beta/src') in observed
    assert ('memories', 'C:/beta/src') in observed and not legacy_assets, legacy_assets
    await page.close()


async def check_session_info(browser):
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
    await page.get_by_role('button', name='子代理', exact=True).click()
    agents = page.locator('[data-dock-tool="session-agents"]')
    await agents.get_by_text('审阅任务', exact=True).click()
    await expect(agents.get_by_text('已完成', exact=True)).to_be_visible()
    await expect(agents.get_by_text('fixture-model · agent-01', exact=True)).to_be_visible()
    await expect(agents.get_by_text('完成审阅', exact=True)).to_be_visible()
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


async def check_side_questions(browser):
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


async def check_device_messages(browser):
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


async def check_combos(browser):
    page = await browser.new_page(viewport={'width': 1280, 'height': 900})
    channel = {'id': 'fixture-api', 'provider': 'fixture-provider', 'provider_label': '测试供应',
               'label': '测试供应', 'kind': 'openai_compatible', 'protocols': ['openai'],
               'models': ['gpt-5', 'gpt-4'], 'default_model': 'gpt-5', 'key_hint': '•••',
               'base_url': 'https://example.invalid/v1', 'model_catalog': {'available': ['gpt-5', 'gpt-4'], 'updated_at': 9999999999}}
    app = {'id': 'fixture-app', 'label': '应用甲', 'harness': 'codex', 'family': 'GPT', 'model': 'gpt-5',
           'resource': 'fixture-api', 'error': '', 'chosen': {'model': 'gpt-5', 'resource': 'fixture-api'},
           'options': {'harness': ['codex'], 'family': ['GPT'], 'model': ['gpt-5', 'gpt-4'], 'resource': ['fixture-api']}}
    family = [{'id': 'gpt-5', 'enabled': True}, {'id': 'gpt-4', 'enabled': True}]
    view = {'apps': [app], 'editable': True, 'source': '测试宿主', 'cli': 'lingnet', 'errors': [],
            'harnesses': [{'id': 'codex', 'label': 'Codex', 'installed': True, 'path': 'fixture', 'version': '1',
                           'group': 'agent', 'protocols': ['openai'], 'account': None}],
            'resources': [channel], 'models': ['gpt-5', 'gpt-4'], 'families': ['GPT'], 'shown_families': ['GPT'],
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
    await app_model.select_option('gpt-4')
    await expect(app_model.locator('option:checked')).to_have_text('gpt-4')
    assert ('combos/apps/fixture-app', {'model': 'gpt-4'}) in writes
    await app_model.select_option('')
    await expect(app_model.locator('option:checked')).to_have_text('gpt-5')
    assert ('combos/apps/fixture-app', {}) in writes

    cell = panel.get_by_role('button', name='gpt-4 · Codex · B3')
    await expect(cell).to_have_attribute('data-inherited', 'true')
    await cell.click()
    editor = page.get_by_role('dialog', name='B3 · gpt-4 · Codex')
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
            await check_denial_and_logout(browser)
        finally:
            await browser.close()
    print('Lingnet navigation, native tabs, session documents, side questions, device messages and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
