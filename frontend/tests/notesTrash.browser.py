"""Exercise trash via intercepted APIs. Run with uv run python frontend/tests/notesTrash.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/notes/trash?ui=1#scope'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
TOKEN = 'notes-trash-fixture'


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    context['flat_items']['notes.center'].update(effective_value=True, visible=True)
    member_context = {**context, 'subject': {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'user_id': 17}}
    denied = {**context, 'flat_items': {**context['flat_items'], 'notes.center': {'effective_value': False, 'visible': False}}}
    notes = [{'id': 101, 'title': '测试文档', 'note_form': 'document', 'deleted_at': 1700000100}]
    workbooks = [{'id': 201, 'title': '测试工作簿', 'sheet_count': 2, 'deleted_at': 1700000200000}]
    sheets = [{'id': 301, 'title': '测试工作表', 'workbook_items': [{'id': 201, 'title': '测试工作簿'}], 'deleted_at': 1700000000}]
    member_posts = []

    async def member_api(route):
        path = route.request.url.removeprefix(BASE)
        assert route.request.headers.get('authorization') == f'Bearer {TOKEN}', path
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 17, 'username': 'trash-test', 'nickname': '回收站测试', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context':
            return await route.fulfill(json=member_context)
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17})
        if path == '/api/notes/trash':
            return await route.fulfill(json=notes)
        if path == '/api/note-sheets/trash':
            return await route.fulfill(json={'workbooks': workbooks, 'sheets': sheets})
        if path.endswith('/restore'):
            assert route.request.method == 'POST'
            member_posts.append(path)
            if path == '/api/note-sheets/sheets/301/restore' and member_posts.count(path) == 1:
                return await route.fulfill(status=500, json={'detail': 'test failure'})
            items = {
                '/api/notes/101/restore': notes,
                '/api/note-sheets/workbooks/201/restore': workbooks,
                '/api/note-sheets/sheets/301/restore': sheets,
            }[path]
            restored = items.pop()
            return await route.fulfill(json={**restored, 'deleted_at': None})
        await route.fulfill(status=404, json={})

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            member = await browser.new_page(viewport={'width': 390, 'height': 780})
            await member.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
            await member.route(BASE + '/api/**', member_api)
            await member.route_web_socket('**/api/access/context/events', lambda _: None)
            assets = []
            member.on('request', lambda request: assets.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            await member.goto(BASE + PATH, wait_until='commit')
            await expect(member.get_by_role('heading', name='回收站')).to_be_visible(timeout=30000)
            await expect(member.get_by_text('3 个资源')).to_be_visible()
            assert await member.locator('.trash-title').all_text_contents() == ['测试工作簿', '测试文档', '测试工作表']
            assert await member.locator('.trash-table-scroll').evaluate('element => element.scrollWidth > element.clientWidth')

            await member.get_by_role('button', name='恢复测试工作表').click()
            await expect(member.get_by_role('alert')).to_have_text('恢复工作表失败，请重试。')
            await expect(member.get_by_text('3 个资源')).to_be_visible()
            for label in ('测试文档', '测试工作表', '测试工作簿'):
                await member.get_by_role('button', name=f'恢复{label}').click()
                await expect(member.get_by_role('button', name=f'恢复{label}', exact=True)).to_have_count(0)
            await expect(member.get_by_text('回收站为空')).to_be_visible()
            assert member_posts == [
                '/api/note-sheets/sheets/301/restore', '/api/notes/101/restore',
                '/api/note-sheets/sheets/301/restore', '/api/note-sheets/workbooks/201/restore',
            ]
            assert not assets, assets

            guest = await browser.new_page()
            guest_requests = []

            async def guest_api(route):
                path = route.request.url.removeprefix(BASE)
                guest_requests.append(path)
                if path == '/api/access/context':
                    return await route.fulfill(json=context)
                assert path == '/api/notes/trash', path
                await route.fulfill(json=[{'id': 601, 'title': '访客节点', 'note_form': 'node', 'deleted_at': 1700000000}])

            await guest.route(BASE + '/api/**', guest_api)
            await guest.goto(BASE + PATH, wait_until='commit')
            await expect(guest.get_by_text('访客节点')).to_be_visible(timeout=30000)
            assert '/api/note-sheets/trash' not in guest_requests

            rejected = await browser.new_page()
            rejected_requests = []

            async def rejected_api(route):
                path = route.request.url.removeprefix(BASE)
                rejected_requests.append(path)
                await route.fulfill(json=denied if path == '/api/access/context' else [])

            await rejected.route(BASE + '/api/**', rejected_api)
            await rejected.goto(BASE + PATH, wait_until='commit')
            await expect(rejected.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert rejected.url == BASE + PATH
            assert all(path.startswith('/api/access/') for path in rejected_requests), rejected_requests
            print(f'{BASE} 回收站排序、三类恢复、失败重试、访客隔离、权限拒绝和 Vue 隔离通过')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
