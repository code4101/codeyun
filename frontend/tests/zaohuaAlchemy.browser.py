"""Run with uv run python frontend/tests/zaohuaAlchemy.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/zaohua/alchemy'
API = '/api' + PATH
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def recipe(identity, name):
    return dict(recipe_id=identity, source_build_id='fixture-build', content_hash=f'hash-{identity}', cost_days=360,
                output=dict(item_id=100 + identity, name=name, count=3, grade_rank=1, grade_name='测试品阶', price=1000, drug_max=10),
                attr_limits=[dict(element='wood', label='木', value=4)],
                example_items=[dict(item_id=31, name='合成药材', count=1)], state_rules=[dict(state_id=1, name='合成规则')],
                source_evidence={'fixture': '合成证据'})


def furnace(identity, name):
    return dict(item_id=identity, name=name, icon_url='', yang_grid_size={'width': 3, 'height': 2},
                yin_grid_size={'width': 2, 'height': 2})


def solution(identity, channel, limit, excluded):
    herbs = [dict(item_id=31, name='合成药材', price=10, icon_url='', icon_path='')]
    grade = dict(grade_rank=1, count=1)
    placement = dict(item_id=31, name='合成占格', side='yang', cells=[[0, 0], [1, 0]], rotation=0,
                     shape_width=2, shape_height=1, shape_image_url='')
    items = [] if excluded else [dict(rank=1, grade_groups=[grade], base_yield=3, rule_bonus=1,
                                     rule_supported=True, placements=[placement])]
    return dict(recipe_id=identity, furnace=channel, available_herbs=herbs, solutions=items, search_nodes=123,
                exhaustive=bool(excluded), has_more=limit == 5 and bool(items), excluded_item_ids=excluded)


async def main():
    origin = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(origin + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    selected_later, release = asyncio.Event(), asyncio.Event()
    recipes = [recipe(7, '示例甲丹'), recipe(8, '示例乙丹')]
    furnaces = [furnace(21, '合成甲炉'), furnace(22, '合成乙炉')]
    solves = []

    async def mock(page, allowed=True):
        calls, legacy = [], []
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            url = urlsplit(route.request.url)
            if url.path == '/api/access/context':
                flat = dict(context['flat_items'])
                key = 'zaohua.alchemy'
                flat[key] = {**flat[key], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'flat_items': flat})
            if url.path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': None})
            if not url.path.startswith('/api/zaohua/'):
                return await route.fulfill(status=404, json={})
            args = {key: value[0] for key, value in parse_qs(url.query, keep_blank_values=True).items()}
            calls.append((url.path, args))
            if not allowed:
                return await route.fulfill(status=403, json={})
            if url.path == '/api/zaohua/furnaces':
                return await route.fulfill(json={'items': furnaces, 'total': len(furnaces)})
            if url.path == API + '/meta':
                return await route.fulfill(json={'grades': [{'name': '测试品阶', 'order': 1, 'color_hex': '#617665', 'count': 2}]})
            if url.path == API + '/recipes':
                size, number = int(args['page_size']), int(args['page'])
                entries = recipes[number - 1:number] if size == 200 else recipes
                if args.get('q') == '乙' or number == 2 and size != 200:
                    entries = recipes[1:]
                return await route.fulfill(json={'items': entries, 'total': 2 if size == 200 else 45, 'page': number, 'page_size': size})
            if not url.path.endswith('/solve'):
                identity = int(url.path.rsplit('/', 1)[1])
                return await route.fulfill(json=next((row for row in recipes if row['recipe_id'] == identity), recipe(identity, '直达丹方')))
            identity = int(url.path.split('/')[-2])
            body = route.request.post_data_json
            solves.append((identity, body))
            delayed = identity == 7 and body['limit'] == 10
            if delayed:
                selected_later.set()
                await release.wait()
            channel = next(item for item in furnaces if item['item_id'] == body['furnace_item_id'])
            try:
                return await route.fulfill(json=solution(identity, channel, body['limit'], body['excluded_item_ids']))
            except PlaywrightError:
                if not delayed or not release.is_set():
                    raise
                return None

        await page.route(BASE + '/api/**', serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1420, 'height': 870})
            await page.add_init_script("if (!localStorage.getItem('zaohua:alchemy:furnace-item-id')) localStorage.setItem('zaohua:alchemy:furnace-item-id','22')")
            calls, legacy = await mock(page)
            await page.goto(BASE + PATH + '?ui=1&recipe_id=9&keep=yes#alchemy', wait_until='commit')
            panel = page.get_by_role('complementary', name='丹药详情')
            await expect(panel.get_by_role('heading', name='直达丹方')).to_be_visible(timeout=30000)
            matrix = page.get_by_role('table', name='丹药归纳表')
            await expect(matrix.get_by_role('cell', name='1 年')).to_be_visible()
            assert [args['page'] for path, args in calls if path == API + '/recipes'] == ['1', '2'], calls
            await expect(panel.get_by_role('combobox', name='选择丹炉')).to_have_value('22')
            await panel.get_by_role('searchbox', name='搜索丹炉').fill('乙炉')
            await expect(panel.get_by_role('combobox', name='选择丹炉').locator('option')).to_have_count(1)

            await page.get_by_role('combobox', name='丹药视图').select_option('list')
            table = page.get_by_role('table', name='丹药明细')
            await page.get_by_role('button', name='丹药详情').click()
            await expect(panel).to_be_hidden()
            await table.get_by_role('button', name='示例甲丹').press('Enter')
            await expect(panel.get_by_role('heading', name='示例甲丹')).to_be_visible()
            await expect(page).to_have_url(re.compile(r'\?ui=1&recipe_id=7&keep=yes#alchemy$'))
            await panel.get_by_role('button', name='求解', exact=True).click()
            grid = panel.get_by_role('grid', name='阳炉')
            await expect(grid.get_by_role('gridcell')).to_have_count(6)
            await expect(grid.get_by_role('img', name='合成占格')).to_be_visible()
            assert solves == [(7, {'furnace_item_id': 22, 'limit': 5, 'excluded_item_ids': []})], solves

            await panel.get_by_role('button', name='加载更多 5 个').click()
            await asyncio.wait_for(selected_later.wait(), 10)
            await table.get_by_role('button', name='示例乙丹').click()
            await expect(panel.get_by_role('heading', name='示例乙丹')).to_be_visible()
            release.set()
            await expect(panel.get_by_role('list', name='求解结果')).to_have_count(0)
            assert not await page.evaluate("localStorage.getItem('zaohua:alchemy:solver-result::v5:fixture-build:7:f22:e-:l10')"), solves

            await table.get_by_role('button', name='示例甲丹').click()
            await expect(grid.get_by_role('img', name='合成占格')).to_be_visible()
            assert len(solves) == 2, solves
            await panel.get_by_role('button', name='停用合成药材').click()
            await expect(panel.get_by_text('当前炉形与品级降级范围内没有可行解。')).to_be_visible()
            assert solves[-1] == (7, {'furnace_item_id': 22, 'limit': 5, 'excluded_item_ids': [31]}), solves
            await page.reload(wait_until='commit')
            await expect(panel.get_by_role('button', name='恢复合成药材')).to_have_attribute('aria-pressed', 'true', timeout=30000)
            await expect(panel.get_by_text('当前炉形与品级降级范围内没有可行解。')).to_be_visible()
            assert len(solves) == 3, solves

            await page.get_by_role('searchbox', name='搜索丹药').fill('乙')
            await expect(table.get_by_role('button', name='示例甲丹')).to_have_count(0)
            await expect(table.get_by_role('button', name='示例乙丹')).to_be_visible()
            await page.get_by_role('combobox', name='品阶筛选').select_option('测试品阶')
            await table.get_by_role('button', name='编号').click()
            await page.get_by_role('combobox', name='每页条数').select_option('20')
            await page.get_by_role('button', name='下一页').click()
            await expect(table.get_by_role('button', name='示例乙丹')).to_be_visible()
            last = [args for path, args in calls if path == API + '/recipes'][-1]
            assert all(last[key] == value for key, value in {'q': '乙', 'grade': '测试品阶', 'sort_by': 'number', 'page': '2', 'page_size': '20'}.items()), last
            assert not legacy, legacy

            denied = await browser.new_page()
            denied_calls, denied_legacy = await mock(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_legacy, (denied_calls, denied_legacy)
        finally:
            release.set()
            await browser.close()
    print('alchemy matrix, details, filters, solver boards/cache, stale responses and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
