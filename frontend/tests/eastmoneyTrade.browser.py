"""Exercise the stock workbench with fake market data, report and scoring responses."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
TRADE = '/notes/eastmoney/trade?ui=2'
API = '/api/eastmoney/'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


class TradeFixture:
    def __init__(self, context):
        self.context = context
        self.calls = []
        self.hold = False
        self.pending, self.release = asyncio.Event(), asyncio.Event()

    async def attach(self, page, allowed=True):
        context = self.context
        items = dict(context['flat_items'])
        for key, enabled in [('note-tools', True), ('notes.eastmoney', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 14}
        user = {'id': 14, 'username': 'trade-fixture', 'is_superuser': False}
        await page.add_init_script("""localStorage.setItem('token','trade-fixture');
            if (!localStorage.getItem('codeyun.eastmoney.tradeWorkbench.preferences')) localStorage.setItem(
              'codeyun.eastmoney.tradeWorkbench.preferences',
              JSON.stringify({targetKey:'robot_ph', period:'five_day', holdingQuantity:100})
            );""")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 14}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route(re.compile(re.escape(BASE + API) + r'.*'), self.respond)

    async def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        path = url.path.removeprefix(API)
        params = {key: value[0] for key, value in parse_qs(url.query, keep_blank_values=True).items()}
        self.calls.append((request.method, path, params))
        if path == 'trade-report':
            return await route.fulfill(json={'markdown': '# 股票操作报告\n\n**模拟报告内容**\n\n<iframe srcdoc="fixture"></iframe>', 'updated_at': 1700000000})
        if path == 'trade-workbench':
            assert params.get('focus_quantity') == '100'
            return await route.fulfill(json={
                'account': {'total_asset': 20000, 'cash_available': 10000, 'max_single_position_percent': 20,
                            'first_lot_cash_percent': 30, 'first_lot_asset_percent': 10},
                'holdings': [{'market': 'SZ', 'symbol': '159278', 'name': '持仓样例', 'action': 'hold', 'action_text': '观察',
                              'position': {'quantity_text': '100 份'}, 'operation': {'price_text': '1.20'}}],
            })
        if path == 'qlib/export':
            assert request.method == 'POST' and params['refresh'] == 'true'
            return await route.fulfill(json={'exported_count': 1, 'items': [{}]})
        if path == 'qlib/analysis':
            assert params['refresh'] == 'true'
            return await route.fulfill(json={})
        if path in ['market-intraday/akshare', 'market-history/akshare']:
            hold = self.hold and params.get('symbol') == '00700'
            if hold:
                self.pending.set()
                await self.release.wait()
            row = {'open': 1.2, 'close': 1.4, 'high': 1.45, 'low': 1.18, 'volume': 1000, 'amount': 135000, 'average_price': 1.35}
            if path.startswith('market-intraday'):
                payload = {'provider': 'market-data', 'trade_date': '2026-04-15', 'items': [
                    {**row, 'time': '2026-04-15 09:30:00'}, {**row, 'time': '2026-04-15 09:31:00'},
                ]}
            else:
                payload = {'items': [{**row, 'date': '2026-04-14'}, {**row, 'date': '2026-04-15'}]}
            try:
                return await route.fulfill(json=payload)
            except Error:
                if not hold:
                    raise
                return
        raise AssertionError(f'Unexpected fixture request {request.method} {path}')


async def verify(page, mock):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    await page.clock.install()
    await page.goto(BASE + '/notes/eastmoney?ui=2&keep=1&keep=2#fixture', wait_until='commit')
    await expect(page.get_by_role('heading', name='股票操作建议')).to_be_visible(timeout=25000)
    target = urlsplit(page.url)
    assert target.path == '/notes/eastmoney/trade' and target.fragment == 'fixture'
    assert parse_qs(target.query) == {'ui': ['2'], 'keep': ['1', '2']}
    await expect(page.get_by_role('img', name='机器人PH · 五日').locator('canvas')).to_be_visible()
    assert any(path == 'market-intraday/akshare' and params['day_count'] == '5' for _, path, params in mock.calls)
    await expect(page.get_by_text('模拟报告内容')).to_be_visible()
    await expect(page.get_by_role('heading', name='股票操作报告', exact=True)).to_have_count(1)
    await expect(page.locator('.trade-report-markdown iframe')).to_have_count(0)
    await expect(page.get_by_role('table', name='持仓建议').get_by_text('100 份 · 1.20')).to_be_visible()
    assert not any(path == 'trade-advice' for _, path, _ in mock.calls)

    async with page.expect_request(lambda req: 'market-intraday/akshare' in req.url):
        await page.clock.fast_forward(61_000)
    await page.get_by_role('button', name='日K').click()
    await expect(page.get_by_role('img', name='机器人PH · 日K').locator('canvas')).to_be_visible()
    await page.get_by_label('复权类型').select_option('qfq')
    await expect(page.get_by_role('img', name='机器人PH · 日K').locator('canvas')).to_be_visible()
    count = len(mock.calls)
    await page.get_by_label('开始日期').fill('2026-04-01')
    await page.get_by_label('结束日期').fill('2026-04-15')
    assert len(mock.calls) == count
    await page.get_by_role('button', name='加载行情').click()
    await expect(page.get_by_role('img', name='机器人PH · 日K').locator('canvas')).to_be_visible()
    assert any(path == 'market-history/akshare' and params['adjust'] == 'qfq'
        and params['start_date'] == '2026-04-01' and params['end_date'] == '2026-04-15'
        for _, path, params in mock.calls)
    await page.get_by_role('button', name='完整历史').click()
    await expect(page.get_by_label('开始日期')).to_have_value('1990-01-01')
    await page.get_by_label('更多周期').select_option('minute_15')
    await expect(page.get_by_role('img', name='机器人PH · 15分钟').locator('canvas')).to_be_visible()
    await page.get_by_role('button', name='补分时').click()
    await expect(page.get_by_role('img', name='机器人PH · 15分钟').locator('canvas')).to_be_visible()
    assert any(path == 'market-intraday/akshare' and params['period'] == '15' and params['refresh'] == 'true'
        for _, path, params in mock.calls)

    mock.hold = True
    await page.get_by_label('代码', exact=True).fill('HK.700')
    await page.get_by_label('名称可选').fill('预览样例')
    await page.get_by_role('button', name='查看', exact=True).click()
    await asyncio.wait_for(mock.pending.wait(), timeout=8)
    await expect(page.get_by_text('HK.00700 · 临时标的', exact=True)).to_be_visible()
    async with page.expect_event('requestfailed', predicate=lambda req: 'market-intraday/akshare' in req.url and 'symbol=00700' in req.url):
        await page.get_by_role('button', name='返回自选').click()
    mock.release.set()
    await expect(page.get_by_role('img', name='机器人PH · 15分钟').locator('canvas')).to_be_visible()
    await page.get_by_role('button', name='更新评分').click()
    await expect(page.get_by_text('Qlib CSV 已导出 1 个标的')).to_be_visible()
    assert any(path == 'qlib/analysis' and params['symbol'] == '159278' for _, path, params in mock.calls)
    assert any(path == 'trade-workbench' and params['refresh'] == 'true' for _, path, params in mock.calls)

    await page.set_viewport_size({'width': 390, 'height': 850})
    await page.wait_for_function("""() => {
        const host = document.querySelector('.trade-workbench-page');
        return host && host.scrollWidth <= host.clientWidth + 1;
    }""", timeout=6000)
    await page.goto(BASE + '/notes/eastmoney/robot-history?ui=2#legacy', wait_until='commit')
    await expect(page.get_by_role('heading', name='股票操作建议')).to_be_visible()
    assert urlsplit(page.url).path == '/notes/eastmoney/trade' and urlsplit(page.url).fragment == 'legacy'
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(asset) for asset in assets)


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        mock = None
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await page.request.get(backend + '/api/access/context')
            assert response.ok
            context = await response.json()
            mock = TradeFixture(context)
            await mock.attach(page)
            await verify(page, mock)
            await page.close()

            denied = await browser.new_page()
            restricted = TradeFixture(context)
            await restricted.attach(denied, allowed=False)
            for path in [TRADE, '/notes/eastmoney/robot-history?ui=2']:
                await denied.goto(BASE + path, wait_until='commit')
                await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not restricted.calls
        finally:
            if mock:
                mock.release.set()
            await browser.close()
    print('Trade aliases, charts, score refresh, sanitized report, canceled loads and access passed')


if __name__ == '__main__':
    asyncio.run(main())
