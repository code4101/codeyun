"""Run with uv run python frontend/tests/mobileSms.browser.py [base URL]. SMS data is intercepted."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
URL = BASE + '/notes/mobile-sms?ui=1#filters'
TOKEN = 'mobile-sms-fixture'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    old_started, release_old = asyncio.Event(), asyncio.Event()
    queries = []

    def register(page, enabled, requests):
        async def serve(route):
            url = urlsplit(route.request.url)
            path = url.path
            signed_in = route.request.headers.get('authorization') == f'Bearer {TOKEN}'
            if path == '/api/access/context':
                subject = {**context['subject'], 'kind': 'user', 'user_id': 17, 'is_authenticated': True}
                flat = dict(context['flat_items'])
                flat['notes.mobile-sms'] = {**flat['notes.mobile-sms'], 'effective_value': enabled, 'visible': enabled}
                return await route.fulfill(json={**context, 'subject': subject, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'sms-test', 'nickname': '短信测试', 'is_superuser': False})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if not path.startswith('/api/mobile-sms/'):
                return await route.fulfill(status=404, json={})
            requests.append(path)
            if not (enabled and signed_in):
                return await route.fulfill(status=403, json={})
            if path.endswith('/stats'):
                return await route.fulfill(json={'ok': True, 'total': 150, 'latest': {'date_ms': 1700000000000, 'address': '10086'},
                                                 'devices': [{'device_id': 'fixture-device', 'count': 150}]})
            assert path.endswith('/messages'), path
            params = {name: values[0] for name, values in parse_qs(url.query, keep_blank_values=True).items()}
            queries.append(params)
            keyword = params.get('keyword', '')
            if keyword == '失败查询':
                return await route.fulfill(status=500, json={'detail': '模拟读取失败'})
            if keyword == '旧查询':
                old_started.set()
                await release_old.wait()
            page_number, page_size = int(params['page']), int(params['page_size'])
            body = f'{keyword or "测试短信"} · 第 {page_number} 页 <img src=x>'
            row = {'id': 'synthetic-1', 'date_ms': 1700000000000, 'address': '10086',
                   'sim_slot_index': 1, 'sim_display_name': '测试卡', 'subscription_id': 7, 'body': body}
            try:
                await route.fulfill(json={'ok': True, 'items': [row], 'total': 150, 'page': page_number, 'page_size': page_size})
            except PlaywrightError:
                if keyword != '旧查询' or not release_old.is_set():
                    raise

        return page.route(BASE + '/api/**', serve)

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
            await page.route_web_socket('**/api/access/context/events', lambda _: None)
            legacy_assets = []
            page.on('request', lambda request: legacy_assets.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            await register(page, True, [])
            await page.goto(URL, wait_until='commit')
            await expect(page.get_by_role('heading', name='短信数据')).to_be_visible(timeout=30000)
            cells = page.locator('.sms-table .body-cell')
            await expect(cells).to_have_text('测试短信 · 第 1 页 <img src=x>')
            assert await cells.locator('img').count() == 0
            await expect(page.get_by_role('cell', name='卡2 · 测试卡 · sub 7')).to_be_visible()
            assert await page.locator('.mobile-sms-page').evaluate('element => element.scrollWidth === element.clientWidth')

            await page.get_by_role('button', name='下一页').click()
            await expect(cells).to_have_text('测试短信 · 第 2 页 <img src=x>')
            await page.get_by_role('button', name='当前页 2，共 3 页').dblclick()
            edit = page.get_by_role('textbox', name='当前页，共 3 页')
            await expect(edit).to_be_focused()
            await edit.fill('99')
            await edit.press('Enter')
            await expect(cells).to_have_text('测试短信 · 第 3 页 <img src=x>')
            await expect(page.get_by_role('button', name='下一页')).to_be_disabled()
            await page.get_by_role('combobox', name='每页条数').select_option('20')
            await expect(cells).to_have_text('测试短信 · 第 1 页 <img src=x>')
            assert queries[-1]['page'] == '1' and queries[-1]['page_size'] == '20'

            await page.get_by_role('combobox', name='设备').select_option('fixture-device')
            await expect(cells).to_have_text('测试短信 · 第 1 页 <img src=x>')
            await page.get_by_role('searchbox', name='号码').fill(' 10086 ')
            keyword = page.get_by_role('searchbox', name='搜索短信')
            await keyword.fill('旧查询')
            await keyword.press('Enter')
            await asyncio.wait_for(old_started.wait(), timeout=8)
            await keyword.fill(' 新查询 ')
            await page.get_by_role('button', name='查询').click()
            await expect(cells).to_have_text('新查询 · 第 1 页 <img src=x>')
            assert queries[-1]['address'] == '10086' and queries[-1]['device_id'] == 'fixture-device'
            release_old.set()
            await expect(page.locator('.message-list')).to_have_attribute('aria-busy', 'false')
            await expect(cells).to_have_text('新查询 · 第 1 页 <img src=x>')

            await keyword.fill('失败查询')
            await keyword.press('Enter')
            await expect(page.get_by_role('alert')).to_have_text('短信加载失败。模拟读取失败')
            await expect(cells).to_have_count(0)
            await keyword.fill('')
            await expect(cells).to_have_text('测试短信 · 第 1 页 <img src=x>')
            assert not legacy_assets, legacy_assets

            await page.goto(URL.replace('ui=1', 'ui=2'), wait_until='commit')
            await expect(cells).to_have_text('测试短信 · 第 1 页 <img src=x>')
            old_started.clear()
            release_old.clear()
            await keyword.fill('旧查询')
            await keyword.press('Enter')
            await asyncio.wait_for(old_started.wait(), timeout=8)
            await page.get_by_role('button', name=re.compile('^账号：')).click()
            await page.get_by_role('menuitem', name='退出登录').click()
            await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
            release_old.set()
            await expect(cells).to_have_count(0)
            assert await page.evaluate("localStorage.getItem('token')") is None

            for member in (True, False):
                blocked = await browser.new_page()
                denied_requests = []
                if member:
                    await blocked.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
                    await blocked.route_web_socket('**/api/access/context/events', lambda _: None)
                await register(blocked, False, denied_requests)
                await blocked.goto(URL, wait_until='commit')
                if member:
                    await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                    assert blocked.url == URL
                else:
                    await expect(blocked.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                assert not denied_requests, denied_requests

            print(f'{BASE} 短信筛选、分页、迟到响应、失败重试、权限拦截和 Vue 隔离通过')
        finally:
            release_old.set()
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
