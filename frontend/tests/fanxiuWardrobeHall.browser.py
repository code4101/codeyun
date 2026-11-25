"""Exercise the React wardrobe against intercepted API responses only."""

import asyncio
import re
import sys
import time
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/inventory/wardrobe-hall'
KEY = 'fanxiu.inventory.wardrobe-hall'
SNAPSHOT = f'/api{PATH}'
COLLECT = f'{SNAPSHOT}/collect'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def snapshot(updated_at):
    return dict(
        shizhuang=[dict(id='robe', name='云霞衣', category='时装', owned=True, rank=2, max_level=5,
                       quality=2, fashion_id=11, item_id=12, dress=True, catalog_quality_name='仙品',
                       catalog_quality_color='#a65f18',
                       catalog_description='<color=#a65f18>【灵光】+15%</color><img src=x>',
                       main_use='身法说明', acquisition='任务奖励')],
        wuqi=[dict(id='sword', name='流火剑', category='武器', owned=False, rank=0, max_level=6,
                   quality=4, fashion_id=21, item_id=22, catalog_effect_description='火焰加成')],
        beishi=[], huanshen=[], yuqi=[], runtime_updated_at=updated_at, runtime_owned_count=1,
        runtime_item_count=2, runtime_error='',
    )


class WardrobeFixture:
    def __init__(self, *, allowed=True, admin=False, fail_read=False):
        self.allowed = allowed
        self.admin = admin
        self.fail_read = fail_read
        self.data = snapshot(0)
        self.calls = []
        self.errors = []
        self.legacy = []

    async def attach(self, page):
        if self.admin:
            await page.add_init_script("localStorage.setItem('token', 'wardrobe-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)
        page.on('pageerror', lambda error: self.errors.append(str(error)))
        page.on('request', self.record)

    def record(self, request):
        path = urlsplit(request.url).path
        if LEGACY.search(path):
            self.legacy.append(path)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        user = dict(id=9, username='fixture-admin', nickname='测试管理员', is_superuser=self.admin)
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json=dict(revision='fixture', user_id=user['id'] if self.admin else None))
        if path == '/api/access/context':
            subject = dict(kind='user' if self.admin else 'anonymous', is_authenticated=self.admin, is_superuser=self.admin,
                           user_id=user['id'] if self.admin else None, username=user['username'] if self.admin else None)
            return await route.fulfill(json=dict(registry_version=2, navigation_revision='fixture', subject=subject,
                                                 items=[], overrides={}, effective_keys=[KEY] if self.allowed else [],
                                                 flat_items={KEY: dict(effective_value=self.allowed, visible=self.allowed)}))
        self.calls.append((request.method, path))
        if request.method == 'GET' and path == SNAPSHOT:
            if self.fail_read:
                self.fail_read = False
                return await route.fulfill(status=503, json={'detail': '快照服务暂时不可用'})
            return await route.fulfill(json=self.data)
        if request.method == 'POST' and path == COLLECT and self.admin:
            assert request.post_data is None
            count = self.calls.count(('POST', COLLECT))
            if count < 3:
                return await route.fulfill(status=502, json={'detail': '衣装更新失败'})
            self.data = snapshot(int(time.time()))
            self.data['runtime_owned_count'] = 2
            self.data['wuqi'][0].update(owned=True, rank=3)
            return await route.fulfill(json=self.data)
        return await route.abort()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            blocked = await browser.new_page(service_workers='block')
            denied = WardrobeFixture(allowed=False)
            await denied.attach(blocked)
            await blocked.goto(BASE + PATH)
            await expect(blocked.locator('[data-page-access=denied]')).to_be_visible()
            assert not denied.calls and not denied.errors and not denied.legacy

            reader = await browser.new_page(viewport={'width': 390, 'height': 760}, service_workers='block')
            readonly = WardrobeFixture()
            await readonly.attach(reader)
            await reader.goto(BASE + PATH)
            rows = reader.get_by_role('table', name='衣装').locator('tbody tr')
            await expect(rows.first).to_contain_text('云霞衣')
            await expect(reader.get_by_role('heading', name='云霞衣')).to_be_visible()
            await expect(reader.get_by_text('当前穿戴')).to_be_visible()
            await expect(reader.locator('.fanxiu-rich-color')).to_have_text('【灵光】+15%')
            await expect(reader.locator('.wardrobe-effect img')).to_have_count(0)
            await expect(reader.get_by_role('button', name='从游戏更新')).to_be_disabled()
            scroll = reader.get_by_role('region', name='衣装列表')
            assert await scroll.evaluate('element => element.scrollWidth > element.clientWidth')
            search = reader.get_by_role('searchbox', name='搜索名称或效果')
            await search.fill('火焰加成')
            await expect(rows).to_have_count(1)
            await expect(reader.get_by_role('heading', name='流火剑')).to_be_visible()
            await search.clear()
            await expect(reader.get_by_role('button', name='流火剑')).to_have_attribute('aria-pressed', 'true')
            await reader.get_by_role('button', name='云霞衣').press('Enter')
            await expect(reader.get_by_role('heading', name='云霞衣')).to_be_visible()
            category = reader.get_by_role('combobox', name='分类')
            await category.select_option('武器')
            await expect(reader.get_by_role('heading', name='流火剑')).to_be_visible()
            await search.fill('未匹配的检索词')
            await expect(reader.get_by_text('没有匹配的衣装')).to_be_visible()
            separator = reader.get_by_role('separator', name='衣装列表高度')
            height = int(await separator.get_attribute('aria-valuenow')) + 16
            await separator.press('ArrowDown')
            await expect(separator).to_have_attribute('aria-valuenow', str(height))
            bounds = await separator.bounding_box()
            x = bounds['x'] + bounds['width'] / 2
            y = bounds['y'] + bounds['height'] / 2
            await reader.mouse.move(x, y)
            await reader.mouse.down()
            await reader.mouse.move(x, y + 20)
            await reader.mouse.up()
            height += 20
            await expect(separator).to_have_attribute('aria-valuenow', str(height))
            assert await reader.evaluate("localStorage.getItem('fanxiu:wardrobe-hall:list-pane-height:v2')") == str(height)
            assert readonly.calls == [('GET', SNAPSHOT)], readonly.calls
            assert not readonly.errors and not readonly.legacy, (readonly.errors, readonly.legacy)

            editor = await browser.new_page(service_workers='block')
            editable = WardrobeFixture(admin=True, fail_read=True)
            await editable.attach(editor)
            await editor.goto(BASE + PATH)
            await expect(editor.get_by_text('快照服务暂时不可用')).to_be_visible()
            refresh = editor.get_by_role('button', name='从游戏更新')
            async with editor.expect_response(lambda response: response.url.endswith(COLLECT) and response.status == 502):
                await editor.get_by_role('button', name='重试').click()
            await expect(refresh).to_be_enabled()
            await expect(editor.get_by_text('衣装更新失败')).to_have_count(0)
            await refresh.click()
            await expect(editor.get_by_role('alert')).to_have_text('衣装更新失败')
            await refresh.click()
            await expect(editor.get_by_text('已从游戏更新 2 件衣装，其中已拥有 2 件')).to_be_visible()
            await expect(editor.get_by_role('table', name='衣装').locator('tbody tr').first).to_contain_text('流火剑')
            await editor.reload()
            await expect(editor.get_by_role('table', name='衣装')).to_be_visible()
            assert editable.calls == [('GET', SNAPSHOT)] * 2 + [('POST', COLLECT)] * 3 + [('GET', SNAPSHOT)], editable.calls
            assert not editable.errors and not editable.legacy, (editable.errors, editable.legacy)
        finally:
            await browser.close()
    print('Wardrobe display, permission, filtering, resizing and refresh passed with API fixtures.')


if __name__ == '__main__':
    asyncio.run(main())
