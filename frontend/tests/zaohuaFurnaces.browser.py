"""Run with uv run python frontend/tests/zaohuaFurnaces.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/zaohua/furnaces'
API = '/api' + PATH
DOCK = 'zaohua:furnaces:workspace'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def furnace(identity, name):
    return dict(item_id=identity, display_order=identity, name=name, description='测试描述', effect_description='测试加成',
                icon_url='', grade_name='测试品阶', grade_rank=5, element_key='fire', element_name='火', price=15000,
                yang_grid_size={'width': 2, 'height': 3}, yin_grid_size={'width': 2, 'height': 4},
                source_evidence={'fixture': '测试证据'}, content_hash='test-hash')


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    slow, release = asyncio.Event(), asyncio.Event()
    rows = [furnace(1, '示例甲炉'), furnace(2, '示例乙炉')]
    queries = []

    async def mock(page, allowed=True):
        calls, legacy = [], []
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            if url.path == '/api/access/context':
                flat = dict(context['flat_items'])
                key = 'zaohua.furnaces'
                flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'flat_items': flat})
            if url.path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': None})
            if not url.path.startswith(API):
                return await route.fulfill(status=404, json={})
            calls.append(url.path)
            if not allowed:
                return await route.fulfill(status=403, json={})
            if url.path == API + '/meta':
                return await route.fulfill(json={'grades': [{'name': '测试品阶', 'count': 2}], 'elements': [{'key': 'fire', 'name': '火', 'count': 2}]})
            if url.path == API + '/9':
                return await route.fulfill(json=furnace(9, '直达丹炉'))
            if url.path != API:
                return await route.fulfill(status=404, json={})
            args = {key: value[0] for key, value in parse_qs(url.query, keep_blank_values=True).items()}
            queries.append(args)
            keyword = args.get('q', '')
            result = rows
            if keyword == '旧搜索':
                slow.set()
                await release.wait()
                result = [furnace(3, '过期结果')]
            if keyword == '新搜索':
                result = [rows[1]]
            if args['page'] == '2':
                result = [furnace(4, '第二页丹炉')]
            try:
                return await route.fulfill(json={'items': result, 'total': 95, 'page': int(args['page']), 'page_size': int(args['page_size'])})
            except PlaywrightError:
                if keyword != '旧搜索' or not release.is_set():
                    raise
                return None

        await page.route(BASE + '/api/**', serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 800})
            existing = {'version': 1, 'groups': {'right-top': {'tools': ['details'], 'active': 'details'}}, 'regions': {'right': {'size': 260}}}
            # Seed an older Vue workspace only for the document's first visit.
            await page.add_init_script(f"if (!localStorage.getItem('{DOCK}')) localStorage.setItem('{DOCK}', {json.dumps(json.dumps(existing))})")
            calls, legacy = await mock(page)
            await page.goto(BASE + PATH + '?ui=1&item_id=9&keep=yes#furnaces', wait_until='commit')
            panel = page.get_by_role('complementary', name='丹炉详情')
            await expect(panel.get_by_role('heading', name='直达丹炉')).to_be_visible(timeout=30000)
            assert API + '/9' in calls
            await expect(panel).to_have_attribute('data-side', 'right')
            divider = page.get_by_role('separator', name='调整右侧区域大小')
            await expect(divider).to_have_attribute('aria-valuenow', '260')
            await divider.press('ArrowLeft')
            await expect(divider).to_have_attribute('aria-valuenow', '280')

            row = page.get_by_role('button', name='示例甲炉')
            await row.press('Enter')
            await expect(panel.get_by_role('heading', name='示例甲炉')).to_be_visible()
            assert page.url.endswith('?ui=1&item_id=1&keep=yes#furnaces'), page.url
            evidence = panel.locator('details')
            await evidence.locator('summary').click()
            rail = page.get_by_role('button', name='丹炉详情')
            await rail.click()
            await expect(panel).to_be_hidden()
            await row.click()
            await expect(panel).to_be_visible()
            await expect(evidence).to_have_attribute('open', '')

            await rail.click(button='right')
            await page.get_by_role('menuitem', name='移到左侧').click()
            await expect(panel).to_have_attribute('data-side', 'left')
            await expect(evidence).to_have_attribute('open', '')
            divider = page.get_by_role('separator', name='调整左侧区域大小')
            before = int(await divider.get_attribute('aria-valuenow'))
            box = await divider.bounding_box()
            x, y = box['x'] + box['width'] / 2, box['y'] + 30
            await page.mouse.move(x, y)
            await page.mouse.down()
            await page.mouse.move(x + 32, y, steps=4)
            await page.mouse.up()
            assert int(await divider.get_attribute('aria-valuenow')) > before

            transfer = await page.evaluate_handle('new DataTransfer()')
            await rail.dispatch_event('dragstart', {'dataTransfer': transfer})
            bottom = page.get_by_role('navigation', name='底部工具栏')
            await bottom.dispatch_event('dragover', {'dataTransfer': transfer})
            await bottom.dispatch_event('drop', {'dataTransfer': transfer})
            await expect(panel).to_have_attribute('data-side', 'bottom')
            await expect(evidence).to_have_attribute('open', '')
            await page.reload(wait_until='commit')
            await expect(panel.get_by_role('heading', name='示例甲炉')).to_be_visible(timeout=30000)
            await expect(panel).to_have_attribute('data-side', 'bottom')

            search = page.get_by_role('searchbox', name='搜索丹炉')
            await search.fill('旧搜索')
            await asyncio.wait_for(slow.wait(), timeout=10)
            await search.fill('新搜索')
            await expect(page.get_by_role('button', name='示例乙炉')).to_be_visible()
            release.set()
            await expect(page.get_by_role('button', name='过期结果')).to_have_count(0)
            await page.get_by_role('combobox', name='品阶').select_option('测试品阶')
            await page.get_by_role('combobox', name='五行').select_option('fire')
            await page.get_by_role('button', name='品级').click()
            await expect(page.get_by_role('columnheader', name='品级')).to_have_attribute('aria-sort', 'ascending')
            await page.get_by_role('combobox', name='每页条数').select_option('20')
            await page.get_by_role('button', name='下一页').click()
            await expect(page.get_by_role('button', name='第二页丹炉')).to_be_visible()
            assert all(queries[-1][key] == value for key, value in {
                'q': '新搜索', 'grade': '测试品阶', 'element': 'fire', 'sort_by': 'grade', 'page': '2', 'page_size': '20',
            }.items()), queries[-1]
            assert not legacy, legacy

            phone = await browser.new_page(viewport={'width': 390, 'height': 780})
            await mock(phone)
            await phone.goto(BASE + PATH, wait_until='commit')
            await expect(phone.get_by_role('complementary', name='丹炉详情')).to_have_attribute('data-side', 'bottom', timeout=30000)
            table = phone.get_by_role('table', name='丹炉目录')
            await expect(table.get_by_role('button', name='示例甲炉')).to_be_visible()
            assert await table.evaluate('(n) => n.closest("[tabindex]").scrollWidth - n.offsetWidth >= n.closest("[tabindex]").clientWidth * .2 - 1')

            denied = await browser.new_page()
            calls, legacy = await mock(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not calls and not legacy, (calls, legacy)
        finally:
            release.set()
            await browser.close()
    print('furnace navigation, query isolation, dock persistence and movement, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
