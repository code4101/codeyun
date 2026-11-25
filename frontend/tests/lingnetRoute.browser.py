"""Verify host navigation and account teardown with simulated Lingnet APIs."""
import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/lingnet'
PERMISSION = 'cluster.lingnet'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountLingnetPanels(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')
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
    search_delayed = asyncio.Event()
    comment = {'kind': 'comment', 'id': 'comment-1', 'ai': 'codex', 'session_id': 'fixture#1',
               'message_id': 'message-1', 'role': 'assistant', 'updated_at': 1,
               'snapshot': {'text': '回答正文', 'prompt': '原始问题'}, 'rating': '',
               'categories': [], 'comment': '', 'expected': '', 'remark': '原始评论',
               'tag': '记录', 'comment_type': 'issue', 'feedback_scope': 'general'}
    saved = []

    async def collection(route):
        url = urlsplit(route.request.url)
        method = route.request.method
        if url.path == ADMIN + 'collection':
            query = parse_qs(url.query)
            if query.get('q') == ['失效请求']:
                await search_delayed.wait()
                await route.fulfill(json={'total': 0, 'items': []})
            elif query.get('q') == ['请求失败']:
                await route.fulfill(status=503, json={'detail': '模拟网络失败'})
            else:
                await route.fulfill(json={'total': 1, 'items': [comment]})
        elif url.path == ADMIN + 'collection/counts':
            await route.fulfill(json={'favorite': 0, 'comment': 1, 'tags': [{'tag': '记录', 'count': 1}]})
        elif url.path == ADMIN + 'feedback/tags':
            await route.fulfill(json=['记录', '待查'])
        elif url.path == ADMIN + 'feedback' and method == 'POST':
            saved.append(route.request.post_data_json)
            comment.update(remark=saved[-1]['remark'], feedback_scope=saved[-1]['feedback_scope'])
            await route.fulfill(json={'item': comment})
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
    async with page.expect_download() as download:
        await page.get_by_role('button', name='导出评论 JSONL').click()
    assert (await download.value).suggested_filename == 'fixture.jsonl'
    await page.set_viewport_size({'width': 430, 'height': 760})
    await expect(page.get_by_role('combobox', name='评论收藏分类')).to_be_visible()
    await expect(page.get_by_role('complementary', name='评论收藏分类')).not_to_be_visible()
    assert not chunks
    await page.close()


async def check_denial_and_logout(browser):
    denied = await browser.new_page()
    calls, chunks = await attach(denied, allowed=False)
    await denied.goto(BASE + PATH + '#feedback', wait_until='commit')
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
            await check_denial_and_logout(browser)
        finally:
            await browser.close()
    print('Lingnet React navigation, retained tabs, deep links, permissions and logout cancellation passed')


if __name__ == '__main__':
    asyncio.run(main())
