"""Check the React calculator, access gate, and browser preferences without game calls."""

import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/cuijian-trial'
KEY = 'fanxiu.cuijian-trial'
STORAGE_KEY = 'codeyun_fanxiu_cuijian_trial_v1'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def attach(page, allowed):
    unexpected = []

    async def respond(route):
        path = urlsplit(route.request.url).path
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'cuijian-fixture', 'user_id': None})
        if path == '/api/access/context':
            return await route.fulfill(json=dict(
                registry_version=2, navigation_revision='cuijian-fixture', items=[], overrides={},
                subject=dict(kind='anonymous', is_authenticated=False, is_superuser=False),
                effective_keys=[KEY] if allowed else [],
                flat_items={KEY: dict(effective_value=allowed, visible=allowed)},
            ))
        unexpected.append(path)
        await route.abort()

    await page.route(API, respond)
    await page.route_web_socket(API, lambda _: None)
    page.on('pageerror', lambda error: unexpected.append(str(error)))
    page.on('request', lambda request: unexpected.append(request.url) if LEGACY.search(request.url) else None)
    return unexpected


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            denied = await browser.new_page(service_workers='block')
            unexpected = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH)
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            await expect(denied.get_by_role('heading', name='关卡配置')).to_have_count(0)
            assert not unexpected, unexpected
            await denied.close()

            page = await browser.new_page(viewport={'width': 390, 'height': 760}, service_workers='block')
            unexpected = await attach(page, allowed=True)
            await page.goto(BASE + PATH)
            hard = page.get_by_role('spinbutton', name='第1关难度')
            tolerance = page.get_by_role('spinbutton', name='容差')
            gate_one = page.get_by_role('status', name='第1关当前分与还需升级数')
            gate_two = page.get_by_role('status', name='第2关当前分与还需升级数')
            table = page.get_by_role('table', name='仙侣等级')
            await expect(hard).to_have_value('1112')
            await expect(page.get_by_role('spinbutton', name='第2关难度')).to_have_value('1055')
            await expect(tolerance).to_have_value('10')
            await expect(gate_one).to_have_text('1107+0')
            await expect(gate_two).to_have_text('1045+0')
            await expect(table.locator('tbody tr')).to_have_count(10)
            await expect(table.locator('tbody tr').nth(1).get_by_text('第2关')).to_be_visible()

            help_button = page.get_by_role('button', name='查看淬剑试炼说明')
            await help_button.click()
            help_doc = page.get_by_role('region', name='淬剑试炼说明')
            await expect(help_doc).to_be_visible()
            help_box = await help_doc.bounding_box()
            assert 0 <= help_box['x'] and help_box['x'] + help_box['width'] <= 390, help_box
            await page.keyboard.press('Escape')
            await expect(help_doc).to_have_count(0)

            await tolerance.fill('0')
            await expect(gate_one).to_have_text('1107+5')
            await expect(gate_two).to_have_text('1045+10')
            await page.get_by_role('combobox', name='仙侣 10 境界').select_option('金仙')
            await page.get_by_role('combobox', name='仙侣 10 小境界').select_option('中期')
            layer = page.get_by_role('spinbutton', name='仙侣 10 层数')
            await layer.fill('6')
            await layer.press('ArrowUp')
            await expect(layer).to_have_value('7')
            await page.get_by_role('button', name='更新').click()
            await expect(page.get_by_role('combobox', name='仙侣 1 境界')).to_have_value('金仙')
            await expect(table.locator('tbody tr').first.get_by_text('277')).to_be_visible()
            await page.wait_for_function('(key) => JSON.parse(localStorage.getItem(key))?.companions[0].realm === "金仙"',
                                         arg=STORAGE_KEY)

            await page.reload()
            await expect(tolerance).to_have_value('0')
            await expect(page.get_by_role('combobox', name='仙侣 1 小境界')).to_have_value('中期')
            await expect(page.get_by_role('spinbutton', name='仙侣 1 层数')).to_have_value('7')
            assert not unexpected, unexpected
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
