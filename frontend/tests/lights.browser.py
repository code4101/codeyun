"""Run with uv run python frontend/tests/lights.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
URL = BASE + '/magic-craft/xor-matrix?ui=1#board'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)

    def register(page, enabled, apis):
        async def api(route):
            path = urlsplit(route.request.url).path
            apis.append(path)
            if path == '/api/access/context':
                flat = dict(context['flat_items'])
                flat['magic-craft.xor-matrix'] = {**flat['magic-craft.xor-matrix'], 'effective_value': enabled, 'visible': enabled}
                return await route.fulfill(json={**context, 'flat_items': flat})
            await route.fulfill(status=404, json={})

        return page.route(BASE + '/api/**', api)

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            assets, apis = [], []
            page.on('request', lambda request: assets.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            await register(page, True, apis)
            await page.goto(URL, wait_until='commit')
            await expect(page.get_by_role('heading', name=re.compile('点灯解谜计算器'))).to_be_visible(timeout=30000)
            grid = page.get_by_role('group', name='点灯矩阵')
            await expect(grid.get_by_role('button')).to_have_count(9)
            rows = page.get_by_role('spinbutton', name='行数')
            columns = page.get_by_role('spinbutton', name='列数')
            await rows.fill('1')
            await columns.fill('1')
            await expect(grid.get_by_role('button')).to_have_count(1)

            solve = page.get_by_role('button', name='计算最优解法')
            first = grid.get_by_role('button', name=re.compile('^第 1 行第 1 列'))
            result = page.locator('.lights-result')
            await solve.click()
            await expect(result).to_have_text('需要点击 1 次')
            await expect(first).to_have_accessible_name('第 1 行第 1 列，解法需要点击')
            await first.press('Enter')
            await expect(first).to_have_attribute('aria-pressed', 'true')
            await expect(result).to_have_count(0)
            await solve.click()
            await expect(result).to_have_text('需要点击 0 次')

            await columns.fill('2')
            await first.click()
            await solve.click()
            await expect(result).to_contain_text('当前状态无解')
            await page.get_by_role('button', name='重置矩阵').click()
            await expect(first).to_have_attribute('aria-pressed', 'false')
            await expect(result).to_have_count(0)

            await rows.fill('99')
            await rows.press('Enter')
            await expect(rows).to_have_value('10')
            await columns.fill('10')
            await expect(grid.get_by_role('button')).to_have_count(100)
            assert await page.locator('.lights-page').evaluate('node => node.scrollWidth === node.clientWidth')
            assert not assets and apis == ['/api/access/context'], (assets, apis)

            blocked = await browser.new_page()
            blocked_calls = []
            await register(blocked, False, blocked_calls)
            await blocked.goto(URL, wait_until='commit')
            await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert blocked.url == URL and blocked_calls == ['/api/access/context']
            await expect(blocked.locator('.lights-grid')).to_have_count(0)
            print(f'{BASE} 点灯最优解、无解、键盘操作、尺寸限制、窄屏和权限隔离通过')
        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
