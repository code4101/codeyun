"""Exercise calculator persistence, quote history and permissions using fake data."""

import asyncio
import os
import re
import sys
from time import time
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/notes/eastmoney/calculator?ui=2'
API = '/api/eastmoney/'
WORKSPACE = '/calculator-workspace'
LEGACY_KEY = 'notes.eastmoney.priceCalculators.v1'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')

HK = {'market': 'HK', 'symbol': '01810', 'name': '小米样例'}
SZ = {'market': 'SZ', 'symbol': '159278', 'name': '机器人样例'}
SOURCE = {'id': 'imported', 'time': '2026-04-15 10:00:00', 'price': '26.200', 'quantity': '100', 'source_record_id': 'trade-1'}
LEGACY = [{'id': 'legacy', 'label': '小米旧数据', 'basePrice': '27.200', 'trades': [
    {**SOURCE, 'id': 'duplicate'},
    {'id': 'manual', 'time': '2026-04-14 10:00:00', 'price': '25.000', 'quantity': '50'},
]}]


class CalculatorFixture:
    def __init__(self, context, legacy=False):
        self.context = context
        self.items = [] if legacy else [{**HK, 'id': 'stock-a', 'base_price': '26.200', 'trades': [SOURCE]}]
        self.calls = []
        self.saved = []
        self.fail = legacy
        self.hold = False
        self.save_pending, self.save_release = asyncio.Event(), asyncio.Event()
        self.legacy = legacy

    async def attach(self, page, allowed=True):
        context = self.context
        items = dict(context['flat_items'])
        for key, enabled in [('note-tools', True), ('notes.eastmoney', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 11}
        user = {'id': 11, 'username': 'calculator-fixture', 'is_superuser': False}
        await page.add_init_script("localStorage.setItem('token','calculator-fixture');")
        if self.legacy:
            import json
            await page.add_init_script(f"localStorage.setItem('{LEGACY_KEY}',JSON.stringify({json.dumps(LEGACY)}));")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 11}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route(re.compile(re.escape(BASE + API) + r'.*'), self.respond)

    def workspace(self):
        return {'items': self.items, 'targets': [HK, SZ], 'history_by_target': {
            'HK.01810': [SOURCE], 'SZ.159278': [{**SOURCE, 'price': '1.200'}],
        }}

    async def respond(self, route):
        req = route.request
        split = urlsplit(req.url)
        path = '/' + split.path.removeprefix(API)
        self.calls.append((req.method, path))
        if path == WORKSPACE:
            if req.method == 'PUT':
                items = req.post_data_json['items']
                self.saved.append(items)
                if self.fail:
                    self.fail = False
                    return await route.fulfill(status=500, json={'detail': '模拟写入失败'})
                held = self.hold
                if held:
                    self.hold = False
                    self.save_pending.set()
                    await self.save_release.wait()
                self.items = items
                try:
                    return await route.fulfill(json=self.workspace())
                except Error:
                    if not held:
                        raise
                    return
            return await route.fulfill(json=self.workspace())
        if path == '/trade-records':
            assert req.method == 'GET'
            return await route.fulfill(json={'total': 2, 'items': [
                {'id': '1', 'market': 'HK', 'security_code': '01810', 'security_name': HK['name'], 'direction': '卖出',
                 'trade_date': '2026-04-15', 'trade_time': '11:00:00', 'price': '29.100', 'quantity': '100',
                 'amount_value': 30000, 'fee_value': 30, 'raw_json': {'结算汇率': '0.5'}},
                {'id': '2', 'market': 'HK', 'security_code': '01810', 'security_name': HK['name'], 'direction': '买入',
                 'trade_date': '2026-04-15', 'trade_time': '10:00:00', 'price': '26.200', 'quantity': '100',
                 'amount_value': 10000, 'fee_value': 16, 'raw_json': {'结算汇率': '0.8'}},
            ]})
        if path in ['/calculator-market-quotes/sync', '/market-quotes/latest']:
            return await route.fulfill(json={'items': [{**HK, 'price': 27, 'update_time': '2026-04-15 11:45', 'fetched_at': time()}],
                'ttl_seconds': 60, 'target_count': 1, 'error_count': 0})
        if path == '/market-history/akshare':
            assert parse_qs(split.query)['symbol'] == ['159278']
            return await route.fulfill(json={'items': [{'date': '2026-04-14', 'close': 1.25}]})
        raise AssertionError(f'Unexpected fixture call {req.method} {path}')


async def verify_calculator(page, mock):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    page.on('dialog', lambda dialog: dialog.accept())
    await page.clock.install()
    await page.goto(BASE + PAGE, wait_until='commit')
    base = page.get_by_label('小米样例的基数价格')
    await expect(base).to_have_value('26.200', timeout=25000)
    axis = page.get_by_role('region', name='小米样例价格轴')
    await expect(axis.get_by_text('20.960', exact=True)).to_be_visible()
    await expect(axis.get_by_text('现价27.00', exact=False)).to_be_visible()
    await expect(axis.get_by_text('手续费0.11')).to_be_visible()
    await expect(page.get_by_role('region', name='小米样例最近交易').get_by_text('-100', exact=True)).to_be_visible()
    assert mock.saved == []
    async with page.expect_request(lambda req: req.url.endswith('/calculator-market-quotes/sync')):
        await page.clock.fast_forward(61_000)

    mock.hold = True
    await base.fill('27.000')
    await asyncio.wait_for(mock.save_pending.wait(), timeout=8)
    await base.fill('28.000')
    await expect(page.get_by_text('正在保存', exact=True)).to_be_visible()
    assert [data[0]['base_price'] for data in mock.saved] == ['27.000']
    mock.save_release.set()
    await expect(page.get_by_text('正在保存', exact=True)).to_have_count(0)
    assert [data[0]['base_price'] for data in mock.saved] == ['27.000', '28.000']

    mock.fail = True
    await base.fill('29.000')
    await expect(page.get_by_text('自动保存失败', exact=False)).to_be_visible()
    await page.get_by_role('button', name='重试保存').click()
    await expect(page.get_by_text('正在保存', exact=True)).to_have_count(0)
    assert mock.items[0]['base_price'] == '29.000'
    assert mock.saved[-1][0]['base_price'] == '29.000'

    await page.get_by_role('button', name='+ 新建').click()
    picker = page.get_by_role('dialog', name='选择股票')
    await picker.get_by_label('搜索股票').fill('159278')
    await picker.get_by_role('button', name='新建').click()
    await expect(page.get_by_label('机器人样例的基数价格')).to_have_value('1.200')
    await expect(page.get_by_text('现价1.250')).to_be_visible()
    await expect(page.get_by_text('正在保存', exact=True)).to_have_count(0)
    assert len(mock.items) == 2
    await page.get_by_role('button', name='删除机器人样例').click()
    await expect(page.get_by_label('机器人样例的基数价格')).to_have_count(0)
    await expect(page.get_by_text('正在保存', exact=True)).to_have_count(0)
    assert len(mock.items) == 1

    await base.fill('30.000')
    await page.get_by_role('link', name='历史数据', exact=True).click()
    await expect(page.get_by_role('heading', name='历史数据')).to_be_visible()
    await page.locator('.main-menu a[href^="/notes/eastmoney/calculator"]').click()
    await expect(base).to_have_value('30.000')
    assert mock.items[0]['base_price'] == '30.000'

    await page.set_viewport_size({'width': 390, 'height': 850})
    host = page.locator('.stock-calculator-page')
    assert await host.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    await page.wait_for_function("""() => {
        const scroll = document.querySelector('.axis-scroll');
        return scroll && scroll.scrollWidth >= scroll.querySelector('.price-axis').scrollWidth + scroll.clientWidth * .19;
    }""")
    await page.set_viewport_size({'width': 1280, 'height': 850})
    mock.save_pending.clear()
    mock.save_release.clear()
    mock.hold = True
    await base.fill('31.000')
    await asyncio.wait_for(mock.save_pending.wait(), timeout=8)
    await base.fill('32.000')
    count = len(mock.saved)
    await page.get_by_role('button', name='账号：calculator-fixture').click()
    async with page.expect_event('requestfailed', predicate=lambda req: req.method == 'PUT' and req.url.endswith(WORKSPACE)):
        await page.get_by_role('menuitem', name='退出登录').click()
        await expect(host).to_have_count(0)
    mock.save_release.set()
    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
    assert len(mock.saved) == count
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY_ASSET.search(asset) for asset in assets)


async def verify_legacy(page, mock):
    await page.goto(BASE + PAGE, wait_until='commit')
    await expect(page.get_by_text('模拟写入失败', exact=False)).to_be_visible(timeout=25000)
    assert await page.evaluate(f'localStorage.getItem("{LEGACY_KEY}")') is not None
    await page.get_by_role('button', name='重试', exact=True).click()
    await expect(page.get_by_label('小米样例的基数价格')).to_have_value('27.200')
    assert await page.evaluate(f'localStorage.getItem("{LEGACY_KEY}")') is None
    assert [trade['id'] for trade in mock.items[0]['trades']] == ['imported', 'manual']


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chrome')
        mock = None
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await page.request.get(backend + '/api/access/context')
            assert response.ok
            context = await response.json()
            mock = CalculatorFixture(context)
            await mock.attach(page)
            await verify_calculator(page, mock)
            await page.close()

            legacy_page = await browser.new_page()
            migration = CalculatorFixture(context, legacy=True)
            await migration.attach(legacy_page)
            await verify_legacy(legacy_page, migration)
            await legacy_page.close()

            denied = await browser.new_page()
            restricted = CalculatorFixture(context)
            await restricted.attach(denied, allowed=False)
            await denied.goto(BASE + PAGE, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not restricted.calls
        finally:
            if mock:
                mock.save_release.set()
            await browser.close()
    print('Calculator ladder, quotes, fee gap, drafts, legacy migration and access passed')


if __name__ == '__main__':
    asyncio.run(main())
