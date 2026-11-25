"""Exercise the React gongfa atlas against intercepted API responses only."""

import asyncio
import re
import sys
from contextlib import suppress
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/inventory/gongfa-atlas'
KEY = 'fanxiu.inventory.gongfa-atlas'
SNAPSHOT = f'/api{PATH}'
COLLECT = f'{SNAPSHOT}/collect'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def book(book_id, name, quality, category):
    return dict(book_id=book_id, name=name, quality_grade_name=quality, quality_grade_color='#914975',
                quality_type_name=quality, filter_category=category, sub_type_names=['辅修'], upgrade_index=book_id,
                grade=1, max_grade=5, jie=0, max_jie=0, max_wujing=3, wujing=1, max_tongxuan=0,
                catalog_href=f'/fanxiu/wiki/gongfa/{book_id}')


class AtlasFixture:
    def __init__(self, *, allowed=True, username=None, admin=False, delay_first_detail=False):
        self.allowed = allowed
        self.username = username
        self.admin = admin
        self.collected = False
        self.calls = []
        self.errors = []
        self.legacy = []
        self.delay_first_detail = delay_first_detail
        self.detail_requested = asyncio.Event()
        self.release_detail = asyncio.Event()

    async def attach(self, page):
        if self.username:
            await page.add_init_script("localStorage.setItem('token', 'atlas-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.on('request', self.record)

    def record(self, request):
        path = urlsplit(request.url).path
        if LEGACY.search(path):
            self.legacy.append(path)

    def snapshot(self):
        books = [book(11, '离火诀', '神品', '法修'), book(22, '沉水经', '仙品', '体修')]
        if self.collected:
            books.reverse()
        return dict(books=books, summary=dict(learned_count=2, upgradeable_count=2, wujing_count=1),
                    runtime_updated_at=1_790_000_000 if self.collected else 0, runtime_item_count=len(books))

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        if path == '/api/auth/me':
            return await route.fulfill(json=dict(id=9, username=self.username, is_superuser=self.admin))
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        user_id = 9 if self.username else None
        if path == '/api/access/context/revision':
            return await route.fulfill(json=dict(revision='fixture', user_id=user_id))
        if path == '/api/access/context':
            subject = dict(kind='user' if self.username else 'anonymous', user_id=user_id, username=self.username,
                           is_authenticated=bool(self.username), is_superuser=self.admin)
            return await route.fulfill(json=dict(registry_version=2, navigation_revision='fixture', subject=subject,
                                                 items=[], overrides={}, effective_keys=[KEY] if self.allowed else [],
                                                 flat_items={KEY: dict(effective_value=self.allowed, visible=self.allowed)}))
        self.calls.append((request.method, path))
        if request.method == 'GET' and path == SNAPSHOT:
            return await route.fulfill(json=self.snapshot())
        if request.method == 'POST' and path == COLLECT and (self.admin or self.username == '凡修手游'):
            assert request.post_data is None
            if self.calls.count(('POST', COLLECT)) == 1:
                return await route.fulfill(status=502, json={'detail': '功法更新失败'})
            self.collected = True
            return await route.fulfill(json=self.snapshot())
        if request.method == 'GET' and path.startswith(f'{SNAPSHOT}/books/'):
            book_id = int(path.rsplit('/', 1)[1])
            location = '更新后的搭配' if self.collected else f'搭配 {book_id}'
            usage = dict(category='fire', category_name='法修', slot=1, location_name=location, role='main',
                         role_name='主功法', effect_rich_text='<color=#193970>【灵光】+15%</color><img src=x>')
            channel = dict(kind='融合', source='坊市', title='兑换功法', detail='每周更新', item_id=1, level=1)
            payload = dict(book_id=book_id, usages=[usage], acquisition_channels=[channel])
            if self.delay_first_detail and book_id == 11:
                self.detail_requested.set()
                await self.release_detail.wait()
                with suppress(Error):
                    await route.fulfill(json=payload)
                return
            return await route.fulfill(json=payload)
        return await route.abort()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            blocked = await browser.new_page(service_workers='block')
            denied = AtlasFixture(allowed=False)
            await denied.attach(blocked)
            await blocked.goto(BASE + PATH)
            await expect(blocked.locator('[data-page-access=denied]')).to_be_visible()
            assert not denied.calls and not denied.errors and not denied.legacy

            reader = await browser.new_page(viewport={'width': 390, 'height': 760}, service_workers='block')
            readonly = AtlasFixture(username='fixture-reader')
            await readonly.attach(reader)
            await reader.goto(BASE + PATH)
            await expect(reader.get_by_role('button', name='从游戏更新')).to_be_disabled()
            await expect(reader.get_by_role('heading', name='离火诀')).to_be_visible()
            await expect(reader.locator('.fanxiu-rich-color')).to_have_text('【灵光】+15%')
            await expect(reader.locator('.gongfa-usage-effect img')).to_have_count(0)
            await expect(reader.get_by_text('坊市 · 兑换功法')).to_be_visible()
            scroll = reader.get_by_role('region', name='功法清单')
            assert await scroll.evaluate('(element) => element.scrollWidth > element.clientWidth')
            search = reader.get_by_role('searchbox', name='搜索功法')
            await search.fill(' 体修 ')
            await expect(reader.get_by_text('搭配 22')).to_be_visible()
            await expect(reader.get_by_role('link', name='完整静态图鉴')).to_have_attribute('href', '/fanxiu/wiki/gongfa/22')
            await search.clear()
            await expect(reader.get_by_role('button', name='沉水经')).to_have_attribute('aria-pressed', 'true')
            await search.fill('没有匹配')
            await expect(reader.get_by_text('没有符合条件的功法')).to_be_visible()
            await expect(reader.get_by_text('搭配 22')).to_have_count(0)
            separator = reader.get_by_role('separator', name='功法清单高度')
            height = str(int(await separator.get_attribute('aria-valuenow')) + 16)
            await separator.press('ArrowDown')
            await expect(separator).to_have_attribute('aria-valuenow', height)
            handle = await separator.bounding_box()
            x, y = handle['x'] + handle['width'] / 2, handle['y'] + handle['height'] / 2
            await reader.mouse.move(x, y)
            await reader.mouse.down()
            await reader.mouse.move(x, y + 20)
            await reader.mouse.up()
            height = str(int(height) + 20)
            await expect(separator).to_have_attribute('aria-valuenow', height)
            assert await reader.evaluate("localStorage.getItem('fanxiu:wiki:gongfa-list-pane-height')") == height
            assert readonly.calls == [('GET', SNAPSHOT), ('GET', f'{SNAPSHOT}/books/11'), ('GET', f'{SNAPSHOT}/books/22')]
            assert not readonly.errors and not readonly.legacy, (readonly.errors, readonly.legacy)

            race = await browser.new_page(service_workers='block')
            delayed = AtlasFixture(delay_first_detail=True)
            await delayed.attach(race)
            await race.goto(BASE + PATH)
            await asyncio.wait_for(delayed.detail_requested.wait(), timeout=10)
            try:
                async with race.expect_event('requestfailed', predicate=lambda request: request.url.endswith('/books/11')):
                    await race.get_by_role('button', name='沉水经').click()
                await expect(race.get_by_text('搭配 22')).to_be_visible()
            finally:
                delayed.release_detail.set()
            await expect(race.get_by_text('搭配 11')).to_have_count(0)
            assert not delayed.errors and not delayed.legacy, (delayed.errors, delayed.legacy)

            editor = await browser.new_page(service_workers='block')
            editable = AtlasFixture(username='凡修手游')
            await editable.attach(editor)
            await editor.goto(BASE + PATH)
            await expect(editor.get_by_text('搭配 11')).to_be_visible()
            assert all(method == 'GET' for method, _ in editable.calls)
            refresh = editor.get_by_role('button', name='从游戏更新')
            await refresh.click()
            await expect(editor.get_by_role('alert')).to_have_text('功法更新失败')
            await refresh.click()
            await expect(editor.get_by_text('已按当前搭配更新 2 本功法顺序')).to_be_visible()
            await expect(editor.get_by_text('更新后的搭配')).to_be_visible()
            table = editor.get_by_role('table', name='个人功法清单')
            await expect(table.locator('tbody tr').first).to_contain_text('沉水经')
            await expect(editor.get_by_role('button', name='离火诀')).to_have_attribute('aria-pressed', 'true')
            assert editable.calls.count(('POST', COLLECT)) == 2
            assert editable.calls.count(('GET', f'{SNAPSHOT}/books/11')) == 2
            assert not editable.errors and not editable.legacy, (editable.errors, editable.legacy)
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
