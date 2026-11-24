"""Run with uv run python frontend/tests/zaohuaHerbs.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/zaohua/herbs'
API = '/api' + PATH
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def herb(identity, name, rank, attributes):
    return dict(item_id=identity, display_order=identity, name=name, grade_rank=rank, grade_name='测试品阶',
                crafting_attributes=[dict(element=key, label=label, value=value) for key, label, value in attributes],
                price=12000, lingqi=3, element_key='wood', element_name='木', grade_color_hex='#617665', icon_url='',
                recipes=[dict(recipe_id=42, output_name='合成丹方', required_count=2)], recipe_count=1,
                shape=dict(name='合成占格', width=2, height=1, cells=[[0, 0], [1, 0]], image_url=''),
                source_evidence={'fixture': '合成证据'}, content_hash='fixture-hash', description='说明')


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    old_started, release = asyncio.Event(), asyncio.Event()
    samples = [herb(1, '示例甲草', 1, [('gold', '金', 2), ('water', '水', 4)]),
               herb(2, '示例乙草', 2, [('wood', '木', 2)]),
               herb(3, '示例丙草', 3, [('wind', '风', -2), ('wood', '木', 2)])]

    async def mock(page, allowed=True):
        calls, legacy = [], []
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            if url.path == '/api/access/context':
                flat = dict(context['flat_items'])
                key = 'zaohua.herbs'
                flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'flat_items': flat})
            if url.path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': None})
            if not url.path.startswith(API):
                return await route.fulfill(status=404, json={})
            args = {key: value[0] for key, value in parse_qs(url.query, keep_blank_values=True).items()}
            calls.append((url.path, args))
            if not allowed:
                return await route.fulfill(status=403, json={})
            if url.path == API + '/meta':
                return await route.fulfill(json={'grades': [{'name': '测试品阶', 'order': 1, 'color_hex': '#617665', 'count': 3}],
                                                 'elements': [{'key': 'wood', 'name': '木', 'count': 3}]})
            if url.path != API:
                return await route.fulfill(json=next(item for item in samples if item['item_id'] == int(url.path.rsplit('/', 1)[1])))
            size = int(args['page_size'])
            page_number = int(args['page'])
            keyword = args.get('q', '')
            if size == 200:
                items = samples[:2] if page_number == 1 else samples[2:]
                total = 3
            else:
                total, items = 95, samples[:2]
                if keyword == '旧查询':
                    old_started.set()
                    await release.wait()
                    items = samples[:1]
                elif keyword == '新查询':
                    items = samples[1:2]
                if page_number == 2:
                    items = samples[2:]
            try:
                return await route.fulfill(json={'items': items, 'total': total, 'page': page_number, 'page_size': size})
            except PlaywrightError:
                if keyword != '旧查询' or not release.is_set():
                    raise
                return None

        await page.route(BASE + '/api/**', serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 480, 'height': 880})
            calls, legacy = await mock(page)
            await page.goto(BASE + PATH + '?ui=1&keep=test#herbs', wait_until='commit')
            row = page.get_by_role('button', name=re.compile('^示例甲草'))
            await expect(row).to_be_visible(timeout=30000)
            assert [(path, item['page']) for path, item in calls] == [(API, '1'), (API, '2')], calls
            await expect(row.get_by_text('18', exact=True)).to_be_visible()
            await expect(row.locator('[title^="格效 3"]')).to_be_visible()
            details = page.get_by_role('complementary', name='药材详情')
            await expect(details).to_have_attribute('data-side', 'bottom')
            await page.get_by_role('button', name='药材详情').click()
            await expect(details).to_be_hidden()
            await row.press('Enter')
            await expect(details.get_by_role('heading', name='示例甲草')).to_be_visible()
            await expect(page).to_have_url(re.compile(r'\?ui=1&keep=test&item_id=1#herbs$'))
            await expect(details.get_by_role('link', name='合成丹方 ×2')).to_have_attribute('href', '/zaohua/alchemy?recipe_id=42')
            await expect(details.get_by_role('img', name='示例甲草占格形状').locator('.filled')).to_have_count(2)

            category = page.get_by_role('combobox', name='规律类别')
            await category.select_option('shop')
            await expect(page.get_by_text('灵材铺 · 每30日刷新', exact=True)).to_be_visible()
            await expect(page.get_by_text('一至二阶合池 · 共抽20株', exact=True).locator('..')).to_have_attribute('rowspan', '6')
            await category.select_option('variant')
            await expect(page.get_by_role('button', name=re.compile('^示例丙草'))).to_be_visible()
            table = page.get_by_role('table', name='药材归纳表')
            assert await table.evaluate('(n) => n.closest("[tabindex]").scrollWidth - n.offsetWidth >= n.closest("[tabindex]").clientWidth * .2 - 1')
            await page.reload(wait_until='commit')
            await expect(category).to_have_value('variant', timeout=30000)
            await expect(details.get_by_role('heading', name='示例甲草')).to_be_visible()

            await page.get_by_role('combobox', name='药材视图').select_option('list')
            search = page.get_by_role('searchbox', name='搜索药材')
            await search.fill('旧查询')
            await asyncio.wait_for(old_started.wait(), 10)
            await search.fill('新查询')
            list_table = page.get_by_role('table', name='药材明细')
            await expect(list_table.get_by_role('button', name='示例乙草')).to_be_visible()
            release.set()
            await expect(list_table.get_by_role('button', name='示例甲草')).to_have_count(0)
            await page.get_by_role('combobox', name='品阶筛选').select_option('测试品阶')
            await page.get_by_role('combobox', name='五行筛选').select_option('wood')
            await list_table.get_by_role('button', name='品级').click()
            await page.get_by_role('combobox', name='每页条数').select_option('20')
            await page.get_by_role('button', name='下一页').click()
            await expect(list_table.get_by_role('button', name='示例丙草')).to_be_visible()
            [_, latest] = calls[-1]
            assert all(latest[key] == value for key, value in {
                'q': '新查询', 'grade': '测试品阶', 'element': 'wood', 'sort_by': 'grade', 'page': '2', 'page_size': '20',
            }.items()), latest
            assert not legacy, legacy

            denied = await browser.new_page()
            denied_calls, denied_legacy = await mock(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_legacy, (denied_calls, denied_legacy)
        finally:
            release.set()
            await browser.close()
    print('herb matrix, shop, dock, detail links, search, pagination and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
