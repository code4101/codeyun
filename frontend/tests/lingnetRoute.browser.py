"""Verify host navigation and account teardown with simulated Lingnet APIs."""
import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/lingnet'
PERMISSION = 'cluster.lingnet'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
BRIDGE = re.compile(r'/mountLingnetPanels(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')
ADMIN = '/api/lingnet/admin/'


async def attach(page, *, allowed=True, pause=None, skill_gate=None):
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
    assert not calls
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
            await check_denial_and_logout(browser)
        finally:
            await browser.close()
    print('Lingnet React navigation, retained tabs, deep links, permissions and logout cancellation passed')


if __name__ == '__main__':
    asyncio.run(main())
