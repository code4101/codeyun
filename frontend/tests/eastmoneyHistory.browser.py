"""Exercise paged history, settlement-rate summaries and permissions with fake trades."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/notes/eastmoney/history?ui=2'
API = '/api/eastmoney/trade-records'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


def trade(identity, market, code, name, amount, fee, direction='买入', rate=None):
    return {
        'id': str(identity), 'deal_id': f'deal-fixture-{identity}', 'market': market, 'security_code': code, 'security_name': name,
        'trade_date': '2026-04-15', 'trade_time': '11:30:00', 'direction': direction,
        'quantity_value': 100, 'price_value': amount / 100, 'amount_value': amount, 'fee_value': fee,
        'commission_value': fee, 'stamp_tax_value': 0, 'transfer_fee_value': 0,
        'raw_json': {'交易规费': '0.5', **({'结算汇率': str(rate)} if rate is not None else {})},
    }


class HistoryFixture:
    def __init__(self, context):
        self.context = context
        self.calls = []
        self.rows = [
            trade(1, 'HK', '01810', '港股样例', 30000, 30, rate=0.5),
            trade(2, 'HK', '01810', '港股样例', 10000, 16, direction='卖出', rate=0.8),
            trade(3, 'SZ', '159278', '深市样例', 20000, 70),
            trade(4, 'HK', '00998', '缺失汇率', 15000, 16),
            *[trade(num, 'SZ', '', '测试占位记录', 0, 0) for num in range(5, 54)],
        ]
        self.hold_full = False
        self.full_pending, self.full_release = asyncio.Event(), asyncio.Event()

    async def attach(self, page, allowed):
        context = self.context
        items = dict(context['flat_items'])
        for key, enabled in [('note-tools', True), ('notes.eastmoney', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 8}
        user = {'id': 8, 'username': 'history-fixture', 'is_superuser': False}
        await page.add_init_script("localStorage.setItem('token','history-fixture');")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 8}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route(re.compile(re.escape(BASE + API) + r'(?:\?.*)?$'), self.respond)

    async def respond(self, route):
        assert route.request.method == 'GET'
        params = parse_qs(urlsplit(route.request.url).query)
        limit, offset = int(params['limit'][0]), int(params['offset'][0])
        code = params.get('security_code', [''])[0]
        self.calls.append((limit, offset, code))
        delay = self.hold_full and limit == 1000 and offset > 0
        if delay:
            self.full_pending.set()
            await self.full_release.wait()
        rows = [row for row in self.rows if not code or row['security_code'] == code]
        batch = min(limit, 30) if limit == 1000 else limit
        try:
            await route.fulfill(json={'total': len(rows), 'items': rows[offset:offset+batch]})
        except Error:
            if not delay:
                raise


async def verify_history(page, fixture):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    await page.goto(BASE + PAGE, wait_until='commit')
    await expect(page.get_by_role('heading', name='历史数据')).to_be_visible(timeout=25000)
    detail = page.get_by_role('table', name='成交明细')
    await expect(detail.locator('tbody tr')).to_have_count(50)
    assert fixture.calls == [(50, 0, '')]
    await expect(detail.locator('tbody tr').first.locator('td').nth(8)).to_have_text('0.2%')
    await expect(detail.locator('tbody tr').nth(3).locator('td').nth(8)).to_have_text('—')
    await page.get_by_role('button', name='下一页').click()
    await expect(detail.get_by_text('deal-fixture-51')).to_be_visible()
    await page.get_by_label('每页条数').select_option('20')
    await expect(detail.locator('tbody tr')).to_have_count(20)
    assert fixture.calls == [(50, 0, ''), (50, 50, ''), (20, 0, '')]

    await page.get_by_role('button', name='筛选证券').click()
    picker = page.get_by_role('dialog', name='筛选证券')
    await picker.get_by_label('搜索名称或代码').fill('01810')
    await picker.get_by_role('button', name=re.compile('港股样例')).click()
    await expect(detail.locator('tbody tr')).to_have_count(2)
    await expect(detail.get_by_text('港股样例')).to_have_count(2)
    assert [call for call in fixture.calls if call[0] == 1000] == [(1000, 0, ''), (1000, 30, '')]
    assert fixture.calls[-1] == (20, 0, '01810')

    await page.get_by_role('button', name='证券汇总', exact=True).click()
    summary = page.get_by_role('table', name='证券汇总')
    rows = summary.locator('tbody tr')
    await expect(rows).to_have_count(3)
    await expect(rows.first).to_contain_text('深市样例')
    hk = rows.filter(has_text='港股样例')
    await expect(hk.locator('td').nth(2)).to_have_text('3万 港币')
    await expect(hk.locator('td').nth(4)).to_have_text('46')
    await expect(hk.locator('td').nth(5)).to_have_text('0.4%')
    await expect(rows.filter(has_text='缺失汇率').locator('td').nth(5)).to_have_text('—')
    await summary.get_by_role('button', name='买入总额（原币）').click()
    await expect(rows.first).to_contain_text('缺失汇率')
    assert len([call for call in fixture.calls if call[0] == 1000]) == 2

    await page.get_by_role('button', name='成交明细', exact=True).click()
    await page.set_viewport_size({'width': 390, 'height': 850})
    host = page.locator('.trade-history-page')
    assert await host.evaluate('node => node.scrollWidth <= node.clientWidth + 1')
    await page.wait_for_function("""() => {
        const scroll = document.querySelector('.trade-history-viewport');
        return scroll && scroll.scrollWidth >= scroll.querySelector('table').scrollWidth + scroll.clientWidth * .19;
    }""")
    await page.get_by_role('button', name='筛选证券 · 01810').click()
    await expect(picker.get_by_label('搜索名称或代码')).to_be_focused()
    await page.keyboard.press('Escape')
    await expect(picker).to_have_count(0)
    await page.set_viewport_size({'width': 1280, 'height': 850})

    fixture.hold_full = True
    await page.goto(BASE + PAGE, wait_until='commit')
    await page.get_by_role('button', name='证券汇总', exact=True).click()
    await asyncio.wait_for(fixture.full_pending.wait(), timeout=10)
    await page.get_by_role('button', name='账号：history-fixture').click()
    async with page.expect_event('requestfailed', predicate=lambda req: API in req.url and 'offset=30' in req.url):
        await page.get_by_role('menuitem', name='退出登录').click()
        await expect(host).to_have_count(0)
    fixture.full_release.set()
    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(asset) for asset in assets)


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, channel='chrome')
        fixture = None
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await page.request.get(backend.rstrip('/') + '/api/access/context')
            assert response.ok
            context = await response.json()
            fixture = HistoryFixture(context)
            await fixture.attach(page, allowed=True)
            await verify_history(page, fixture)
            await page.close()

            denied = await browser.new_page()
            restricted = HistoryFixture(context)
            await restricted.attach(denied, allowed=False)
            await denied.goto(BASE + PAGE, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not restricted.calls
        finally:
            if fixture:
                fixture.full_release.set()
            await browser.close()
    print('Trade history pagination, lazy filters, multi-currency fees, cancellation and access passed')


if __name__ == '__main__':
    asyncio.run(main())
