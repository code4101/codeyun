"""Run with uv run python frontend/tests/zaohuaPasture.browser.py [base URL]."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/zaohua/pasture'
API = '/api' + PATH
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
SETTINGS_KEY = 'zaohua:pasture:solver-v6'
PLANS_KEY = 'zaohua:pasture:saved-plans-v1'
CONFIG = dict(plotCount=9, productionType='herb', specialCellCount=0, enabledBonusIds=[4, 5])
STRATEGY = [dict(grade='下品', herbId=11, demand=1)]
LAYOUT = dict(total_value=6, cells=[dict(index=index, x=index, y=0, kind='plot', coefficient=index + 1) for index in range(3)])


async def main():
    origin = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(origin + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    delayed, release = asyncio.Event(), asyncio.Event()
    requests = []

    async def mock(page, allowed=True):
        calls, legacy = [], []
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            path = urlsplit(route.request.url).path
            if path == '/api/access/context':
                flat = dict(context['flat_items'])
                flat['zaohua.pasture'] = {**flat['zaohua.pasture'], 'effective_value': allowed, 'visible': allowed}
                return await route.fulfill(json={**context, 'flat_items': flat})
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': None})
            if not path.startswith('/api/zaohua/'):
                return await route.fulfill(status=404, json={})
            calls.append(path)
            if not allowed:
                return await route.fulfill(status=403, json={})
            if path == API + '/meta':
                return await route.fulfill(json={'buildings': [dict(build_id=4, name='灵泉'), dict(build_id=5, name='灵枢')]})
            if path == '/api/zaohua/herbs/meta':
                return await route.fulfill(json={'grades': [dict(grade_id=1, name='下品')]})
            if path == '/api/zaohua/herbs':
                return await route.fulfill(json={'items': [dict(item_id=11, name='合成药材', grade_name='下品')], 'total': 1})
            if path == API + '/solve':
                body = route.request.post_data_json
                requests.append(body)
                if body['herb_count']:
                    delayed.set()
                    await release.wait()
                    try:
                        return await route.fulfill(json=LAYOUT)
                    except PlaywrightError:
                        return None
                return await route.fulfill(json=dict(total_value=7, cells=[dict(index=0, x=0, y=0,
                    kind='building', building_id=5, productive=True, coefficient=7)]))
            return await route.fulfill(status=404, json={})

        await page.route(re.compile(re.escape(BASE) + r'/api/'), serve)
        return calls, legacy

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1200, 'height': 900})
            calls, legacy = await mock(page)
            workers = []
            page.on('worker', lambda worker: workers.append(worker.url))
            settings = dict(**CONFIG, realm='炼气', solution=LAYOUT, strategyRows=STRATEGY,
                            solutionKey=json.dumps(CONFIG, separators=(',', ':')))
            plan = dict(**CONFIG, realm='炼气', strategyRows=STRATEGY, solution=LAYOUT,
                        id='legacy', name='旧版方案', updatedAt=1)
            seed = {SETTINGS_KEY: json.dumps(settings), PLANS_KEY: json.dumps([plan])}
            await page.add_init_script(f'''(() => {{
                if (sessionStorage.getItem('pasture-fixture')) return;
                for (const [key, value] of Object.entries({json.dumps(seed)})) localStorage.setItem(key, value);
                sessionStorage.setItem('pasture-fixture', '1');
            }})()''')
            await page.goto(BASE + PATH, wait_until='commit')
            await expect(page.get_by_role('heading', name='洞天求解')).to_be_visible(timeout=30000)
            grid = page.get_by_role('grid', name='洞天格子')
            await expect(grid.get_by_text('合成药材')).to_have_count(3)
            await expect(page.get_by_text('每生产 1 份约需 1.67 天')).to_be_visible()
            await expect(page.get_by_role('textbox', name='第1行相对产出比例')).to_have_value('1.00')
            assert any('strategy' in url for url in workers), workers
            await expect(page.get_by_role('button', name=re.compile('^旧版方案'))).to_be_visible()
            await expect(page.get_by_role('checkbox', name='灵泉允许使用')).to_be_checked()

            solve = page.get_by_role('button', name='求解', exact=True)
            await solve.click()
            await asyncio.wait_for(delayed.wait(), timeout=10)
            await page.get_by_role('combobox', name='生产类型').select_option('pool')
            release.set()
            await expect(grid).to_have_count(0)
            await expect(page.get_by_role('button', name='保存方案')).to_be_disabled()
            await solve.click()
            await expect(grid.get_by_text('灵枢')).to_be_visible()
            assert [body['enabled_building_ids'] for body in requests] == [[4, 5], [5]], requests
            assert [(body['herb_count'], body['pool_count']) for body in requests] == [(1, 0), (0, 1)], requests

            await page.get_by_role('button', name='保存方案').click()
            save = page.get_by_role('dialog', name='保存方案')
            await save.get_by_role('textbox', name='方案名称').fill('新方案')
            await save.get_by_role('button', name='保存', exact=True).click()
            await expect(save).to_be_hidden()
            await page.reload(wait_until='commit')
            await expect(grid.get_by_text('灵枢')).to_be_visible(timeout=30000)
            await expect(page.get_by_role('button', name=re.compile('^新方案'))).to_be_visible()
            await page.get_by_role('button', name=re.compile('^旧版方案')).click()
            await expect(grid.get_by_text('合成药材')).to_have_count(3)
            await page.get_by_role('button', name='删除方案新方案').click()
            delete = page.get_by_role('dialog', name='删除方案')
            await delete.get_by_role('button', name='取消').click()
            await expect(page.get_by_role('button', name='删除方案新方案')).to_be_visible()
            await page.get_by_role('button', name='删除方案新方案').click()
            await delete.get_by_role('button', name='删除', exact=True).click()
            await expect(page.get_by_role('button', name='删除方案新方案')).to_have_count(0)
            assert not legacy, legacy
            assert '/api/zaohua/herbs/meta' in calls and API + '/meta' in calls, calls

            denied = await browser.new_page()
            denied_calls, denied_legacy = await mock(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_legacy, (denied_calls, denied_legacy)
        finally:
            release.set()
            await browser.close()
    print('pasture legacy storage, worker, stale solve cancellation, plan controls and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
