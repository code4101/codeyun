"""Run the chat calendar route with an isolated browser and intercepted notes APIs."""

import asyncio
from datetime import datetime
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/notes/chat-data?ui=2'
TOKEN = 'chat-data-fixture-only'
CALENDAR_MODULE = re.compile(r'/mountChatCalendar(?:-[^.]+)?\.(?:js|ts)(?:\?|$)')
LOGIN_MODULE = re.compile(r'/authRoutes(?:-[^.]+)?\.(?:js|ts)(?:\?|$)')
API = re.compile(r'^https?://[^/]+/api/')
SOURCE = 'mf:v4_db_storage'
NOTE_TITLE = '归档日总结（测试）'
OTHER_TITLE = '其他来源（测试）'


def note(identity, title, source):
    day = datetime.now().replace(day=15, hour=12, minute=0, second=0, microsecond=0)
    stamp = int(day.timestamp())
    return {
        'id': identity, 'title': title, 'version': 1, 'weight': 1, 'private_level': 0,
        'created_at': stamp, 'updated_at': stamp, 'start_at': stamp, 'can_edit': False,
        'custom_fields': [['wechat_daily_source', 'text', source]],
    }


async def intercept(page, access, allowed, release_calendar=None, *, signed_in=True):
    reads, modules, note_calls = [], [], []
    sample = note(919001, NOTE_TITLE, SOURCE)
    other = note(919002, OTHER_TITLE, 'other')
    await page.add_init_script(f"""
        if ({json.dumps(signed_in)}) localStorage.setItem('token', {json.dumps(TOKEN)});
        window.noteChannels = new Set();
        window.BroadcastChannel = class extends BroadcastChannel {{
            constructor(name) {{
                super(name);
                if (name === 'codeyun.notes.sync.v1') noteChannels.add(this);
            }}
            close() {{
                noteChannels.delete(this);
                super.close();
            }}
        }};
    """)
    await page.route_web_socket('**/api/access/context/events', lambda _: None)
    page.on('request', lambda request: modules.append(request.url) if CALENDAR_MODULE.search(request.url) else None)

    async def serve(route):
        request = route.request
        path = urlsplit(request.url).path
        authorized = request.headers.get('authorization') == f'Bearer {TOKEN}'
        if path.startswith('/api/notes/'):
            note_calls.append(path)
        if path == '/api/access/context':
            subject = ({**access['subject'], 'kind': 'user', 'user_id': 86, 'is_authenticated': True}
                       if authorized else access['subject'])
            items = dict(access['flat_items'])
            key = 'notes.chat-data'
            items[key] = {**items[key], 'effective_value': allowed, 'visible': allowed}
            return await route.fulfill(json={**access, 'subject': subject, 'flat_items': items})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': access['navigation_revision'], 'user_id': 86 if authorized else None})
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 86, 'username': 'chat-fixture', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/notes/query-program':
            reads.append(request.post_data_json)
            assert authorized == signed_in
            # Exercise the local fixed view filter as well as the server request rule.
            return await route.fulfill(json={'nodes': [sample, other], 'edges': []})
        if path == '/api/notes/919001':
            assert request.headers.get('authorization') == f'Bearer {TOKEN}'
            return await route.fulfill(json={**sample, 'content': '测试节点正文', 'format_type': 'markdown'})
        if path == '/api/notes/category-palette':
            return await route.fulfill(json={'items': []})
        return await route.fulfill(status=404, json={})

    async def delay_calendar(route):
        await release_calendar.wait()
        await route.continue_()

    await page.route(API, serve)
    if release_calendar is not None:
        await page.route(CALENDAR_MODULE, delay_calendar)
    return reads, modules, note_calls


async def sign_out(page):
    await click_logout(page)
    await expect(page).to_have_url(re.compile(r'/login(?:\?|$)'))


async def click_logout(page):
    await page.get_by_role('button', name='账号：chat-fixture').click()
    await page.get_by_role('menuitem', name='退出登录').click()


async def main():
    api_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(api_base + '/api/access/context', timeout=12) as response:
        access = json.load(response)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        release_calendar = asyncio.Event()
        release_login = asyncio.Event()

        async def delay_login(route):
            await release_login.wait()
            await route.continue_()

        def guest_policy(response):
            return (urlsplit(response.url).path == '/api/access/context'
                    and not response.request.headers.get('authorization'))

        try:
            page = await browser.new_page(viewport={'width': 1120, 'height': 800})
            reads, modules, _ = await intercept(page, access, True, release_calendar)
            await page.goto(BASE + PATH, wait_until='commit')
            await expect(page.get_by_role('heading', name='聊天数据', exact=True)).to_be_visible(timeout=30000)
            await expect(page.get_by_role('status').filter(has_text='正在加载聊天日历')).to_be_visible()
            assert not reads, reads
            release_calendar.set()

            note_card = page.get_by_role('button', name=NOTE_TITLE)
            await expect(note_card).to_be_visible(timeout=30000)
            assert modules and reads
            assert any(rule['action'] == 'filter' and rule['matcher']['field'] == 'custom_fields.wechat_daily_source'
                       and rule['matcher']['op'] == 'eq' and rule['matcher']['value'] == SOURCE
                       for rule in reads[0]['program']['select']['rules'])
            await expect(page.get_by_text(OTHER_TITLE, exact=True)).to_have_count(0)
            await expect(page.get_by_role('button', name='添加笔记')).to_have_count(0)
            await note_card.click()
            await expect(page.get_by_text('测试节点正文', exact=True)).to_be_visible(timeout=30000)
            async with page.expect_response(re.compile(r'/api/notes/query-program(?:\?|$)')):
                await page.get_by_title('下个月', exact=True).click()
            await expect(note_card).to_have_count(0)
            assert len(reads) >= 2, reads
            assert await page.evaluate('window.noteChannels.size') == 1
            await page.route(LOGIN_MODULE, delay_login)
            before_logout = len(reads)
            async with page.expect_request(LOGIN_MODULE), page.expect_response(guest_policy) as policy:
                await click_logout(page)
            await (await policy.value).body()
            await page.wait_for_function('window.noteChannels.size === 0')
            await expect(page.get_by_role('heading', name='聊天数据', exact=True)).to_have_count(0)
            assert len(reads) == before_logout
            release_login.set()
            await expect(page).to_have_url(re.compile(r'/login(?:\?|$)'))
            assert len(reads) == before_logout

            denied = await browser.new_page()
            denied_reads, denied_modules, denied_notes = await intercept(denied, access, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_reads and not denied_modules and not denied_notes

            loading = await browser.new_page()
            release_calendar.clear()
            cancelled_reads, cancelled_modules, cancelled_notes = await intercept(loading, access, True, release_calendar)
            await loading.goto(BASE + PATH, wait_until='commit')
            await expect(loading.get_by_role('status').filter(has_text='正在加载聊天日历')).to_be_visible(timeout=30000)
            await sign_out(loading)
            async with loading.expect_response(CALENDAR_MODULE):
                release_calendar.set()
            assert cancelled_modules and not cancelled_reads and not cancelled_notes
            assert await loading.evaluate('window.noteChannels.size') == 0

            guest = await browser.new_page(viewport={'width': 1120, 'height': 800})
            guest_reads, _, _ = await intercept(guest, access, True, signed_in=False)
            await guest.goto(BASE + '/notes/chat-data', wait_until='commit')
            await expect(guest.get_by_role('button', name=NOTE_TITLE)).to_be_visible(timeout=30000)
            assert guest_reads
        finally:
            release_calendar.set()
            release_login.set()
            await browser.close()
    print('Chat data loading, fixed source, note detail, month navigation, permission and account cleanup passed')


if __name__ == '__main__':
    asyncio.run(main())
