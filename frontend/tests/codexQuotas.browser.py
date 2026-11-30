"""Test quota history and access with synthetic responses."""

import asyncio
from datetime import datetime, timedelta, timezone
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/tools/reset-codex?ui=2'
API = '/api/codex-setup/'
NOW = datetime.now(timezone.utc)
BEIJING = timezone(timedelta(hours=8))
NOW_BEIJING = NOW.astimezone(BEIJING)
WEEK_START = (NOW_BEIJING - timedelta(days=NOW_BEIJING.weekday())).replace(
    hour=0, minute=0, second=0, microsecond=0)
WEEK_END = WEEK_START + timedelta(days=7)
ROLL_END = NOW.replace(second=0, microsecond=0) + timedelta(hours=3)
ROLL_START = ROLL_END - timedelta(hours=5)
MONTH_START = (NOW_BEIJING - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
MONTH_END = MONTH_START + timedelta(days=30)
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def install_policy(page, context, admin, allowed=True):
    items = dict(context['flat_items'])
    for key, enabled in [('ai-tools', True), ('tools.reset-codex', allowed)]:
        items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
    user = {'id': 10, 'username': 'quota-fixture', 'is_superuser': admin}
    subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': admin, 'user_id': user['id']}
    await page.add_init_script("localStorage.setItem('token','quota-fixture');")
    await page.route_web_socket('**/api/access/context/events', lambda _: None)
    await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
    await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': user['id']}))
    await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
    await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))


def period(minutes=10080, *, start=WEEK_START, end=WEEK_END, remaining=68):
    """Fixture windows mirror provider shapes: Monday weeks, 5h rolling, 30d month."""
    return {'name': '样例周期', 'window_start': start.isoformat(), 'window_end': end.isoformat(),
            'reset_at': end.isoformat(), 'period_minutes': minutes,
            'periods': [{'start_at': start.isoformat(), 'reset_at': end.isoformat()}],
            'remaining_percent': remaining, 'points': [
                {'at': start.isoformat(), 'remaining_percent': 100},
                {'at': NOW.isoformat(), 'remaining_percent': remaining},
            ]}


class QuotaMock:
    def __init__(self):
        self.calls = []
        self.provider = 'openai'
        self.hold_poll = False
        self.poll_waiting = asyncio.Event()
        self.poll_release = asyncio.Event()
        self.order = ['codex', 'openai', 'origin', 'opencode', 'deepseek']

    def status(self):
        return {'provider': self.provider, 'opencode_proxy_running': False,
                'providers': [{'id': item.lower(), 'label': item, 'models': []} for item in ['OpenAI', 'DeepSeek', 'OpenCode']]}

    async def attach(self, page):
        await page.route(re.compile(re.escape(BASE + API) + r'.*'), self.respond)

    async def respond(self, route):
        req = route.request
        path = urlsplit(req.url).path.removeprefix(API)
        self.calls.append((req.method, path))
        if path == 'status':
            return await route.fulfill(json=self.status())
        if path == 'switch':
            assert req.post_data_json == {'provider': 'deepseek', 'model': None, 'api_key': None}
            self.provider = 'deepseek'
            return await route.fulfill(json={'ok': True, 'status': self.status(), 'message': '已切换模拟配置', 'notice': ''})
        if path == 'quota-card-order':
            if req.method == 'PUT':
                self.order = req.post_data_json['order']
                assert sorted(self.order) == sorted(self.order_default()), self.order
            return await route.fulfill(json={'order': self.order})
        poll_hold = path == 'quota' and self.hold_poll
        if poll_hold:
            self.poll_waiting.set()
            await self.poll_release.wait()
        name = path.removesuffix('/refresh')
        amounts = [{'at': WEEK_START.isoformat(), 'value': 60}, {'at': NOW.isoformat(), 'value': 22}]
        items = {
            'quota': {'observed_at': NOW.isoformat(), 'groups': [
                {'id': 'codex', 'name': '模拟通用额度', 'windows': [
                    {'label': '每周', 'remaining_percent': 68, 'reset_at': WEEK_END.isoformat()},
                ]},
            ], 'general_window': period(), 'error': ''},
            'openai-api-credits': {'available': True, 'balance': 22.0, 'monthly_allowance': 60,
                                  'grant_amount': 46, 'grant_start': WEEK_START.isoformat(), 'observed_at': NOW.isoformat(),
                                  'window_start': WEEK_START.isoformat(), 'window_end': WEEK_END.isoformat(), 'points': amounts},
            'origincoder-balance': {'text': '$15.00', 'observed_at': int(NOW.timestamp()),
                                      'weekly_allowance': 10000 / 52,
                                      'weekly_window': {'window_start': WEEK_START.isoformat(),
                                                         'window_end': WEEK_END.isoformat(),
                                                         'points': [{'at': WEEK_START.isoformat(),
                                                                     'value': 10000 / 52},
                                                                    {'at': NOW.isoformat(), 'value': 150},]}},
            'opencode-usage': {'available': True, 'observed_at': NOW.isoformat(),
                               'last_success_at': (NOW - timedelta(hours=3)).isoformat(),
                               'windows': [
                                   {'id': 'rolling', 'label': '5 小时', 'remaining_percent': 84, 'reset_at': ROLL_END.isoformat()},
                                   {'id': 'weekly', 'label': '每周', 'remaining_percent': 94, 'reset_at': WEEK_END.isoformat()},
                                   {'id': 'monthly', 'label': '每月', 'remaining_percent': 97, 'reset_at': MONTH_END.isoformat()},
                               ],
                               'window_histories': {
                                   'monthly': period(43200, start=MONTH_START, end=MONTH_END, remaining=97),
                                   'weekly': period(remaining=94),
                                   'rolling': period(300, start=ROLL_START, end=ROLL_END, remaining=84)}},
            'deepseek-balance': {'available': True, 'observed_at': NOW.isoformat(),
                                 'balances': [{'currency': 'CNY', 'total_balance': '68.90'}],
                                 'total_window': {'window_start': WEEK_START.isoformat(), 'window_end': WEEK_END.isoformat(),
                                                  'points': amounts}},
        }
        try:
            await route.fulfill(json=items[name])
        except Error:
            if not poll_hold:
                raise

    @staticmethod
    def order_default():
        return ['codex', 'openai', 'origin', 'opencode', 'deepseek']


async def drag_card(page, source, target):
    grip = page.locator(f'[data-quota-card={source}] .codex-quota-grip')
    drop = page.locator(f'[data-quota-card={target}]')
    start, end = await grip.bounding_box(), await drop.bounding_box()
    assert start and end, (start, end)
    await page.mouse.move(start['x'] + start['width'] / 2, start['y'] + start['height'] / 2)
    await page.mouse.down()
    await page.mouse.move(start['x'] + start['width'] / 2, start['y'] + start['height'] / 2 + 12, steps=3)
    await page.mouse.move(end['x'] + end['width'] / 2, end['y'] + end['height'] * 0.7, steps=12)
    await page.mouse.up()


async def verify_admin(page, mock):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    confirm_switch = False

    async def confirm(dialog):
        await (dialog.accept() if confirm_switch else dialog.dismiss())

    page.on('dialog', confirm)
    await page.clock.install()
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.locator('.codex-quota-page')).to_be_visible(timeout=25000)
    await expect(page.locator('#quota-codex .codex-quota-row').first).to_contain_text('68%')
    await expect(page.get_by_text('剩余')).to_have_count(0)
    balance = page.get_by_role('button', name='API 余额 $22.00')
    await expect(balance).to_be_visible()
    await balance.click()
    await expect(page.get_by_role('tooltip')).to_contain_text('本期发放 $46.00（按天折算）')
    await balance.press('Escape')
    await expect(page.get_by_role('tooltip')).to_have_count(0)
    origin_panel = page.locator('.codex-quota-panel').filter(has=page.get_by_role('link', name='OriginCoder 余额'))
    await expect(origin_panel.get_by_text('总余额（USD）', exact=True)).to_be_visible()
    await expect(origin_panel.get_by_text('$15.00', exact=True)).to_be_visible()
    await expect(origin_panel.get_by_text('每周理论预算', exact=True)).to_be_visible()
    await expect(page.get_by_text('每天 00:00（北京时间）自动检查', exact=False)).to_have_count(0)
    right_gap = await origin_panel.locator('.codex-quota-row').first.evaluate("""row => {
        const value = row.lastElementChild.getBoundingClientRect();
        return row.getBoundingClientRect().right - value.right;
    }""")
    assert right_gap < 1, right_gap
    await expect(page.get_by_text('美元钱包', exact=True)).to_have_count(0)
    await expect(page.get_by_text('数据停在', exact=False)).to_be_visible()
    for name in ['Codex 账号额度', 'OpenAI API', 'OpenCode Go', 'DeepSeek 余额']:
        graph = page.get_by_role('img', name=f'{name}走势图')
        await expect(graph.locator('canvas')).to_be_visible()
    cards = page.locator('.codex-quota-grid > [data-quota-card]')
    assert await cards.evaluate_all('els => els.map(el => el.dataset.quotaCard)') == mock.order
    desktop = await cards.evaluate_all("""panels => panels.map(panel => {
        const { x, y, width } = panel.getBoundingClientRect();
        const style = getComputedStyle(panel);
        return { x, y, width, radius: style.borderRadius };
    })""")
    assert len(desktop) == 5 and all(0 < panel['width'] <= 421 for panel in desktop), desktop
    assert abs(desktop[0]['y'] - desktop[1]['y']) < 1 and desktop[0]['x'] < desktop[1]['x'], desktop
    assert abs(desktop[2]['y'] - desktop[3]['y']) < 1 and desktop[2]['y'] > desktop[0]['y'], desktop
    assert abs(desktop[2]['x'] - desktop[0]['x']) < 1 and abs(desktop[3]['x'] - desktop[1]['x']) < 1, desktop
    assert desktop[4]['y'] > desktop[2]['y'] and abs(desktop[4]['x'] - desktop[0]['x']) < 1, desktop
    assert all(panel['radius'] == '12px' for panel in desktop), desktop
    assert all(method == 'GET' for method, _ in mock.calls)
    cards_js = 'els => els.map(el => el.dataset.quotaCard)'
    async with page.expect_request(lambda request: request.method == 'PUT'
                                   and request.url.endswith('/quota-card-order')):
        await drag_card(page, 'codex', 'origin')
    await page.wait_for_timeout(300)
    assert mock.order != mock.order_default(), mock.order
    assert await cards.evaluate_all(cards_js) == mock.order, mock.order
    await page.reload(wait_until='commit')
    await expect(page.locator('.codex-quota-grid')).to_be_visible(timeout=25000)
    assert await cards.evaluate_all(cards_js) == mock.order, mock.order
    await expect(page.get_by_text('绿线为每月额度', exact=False)).to_be_visible()
    await expect(page.get_by_text('5 小时 20%、每周 50%、每月 100%', exact=False)).to_be_visible()
    opencode_legend = page.locator('#quota-opencode .codex-quota-legend')
    await expect(opencode_legend).to_contain_text('每月实际')
    await expect(opencode_legend).to_contain_text('5 小时（占月 20%）')
    await expect(opencode_legend).to_contain_text('每周（占月 50%）')
    await expect(opencode_legend).to_contain_text('每月（占月 100%）')
    assert all(method == 'GET' for method, path in mock.calls if path != 'quota-card-order')

    async with page.expect_request(lambda request: request.method == 'GET' and request.url.endswith('/codex-setup/quota')):
        await page.clock.fast_forward(60000)
    assert all(method == 'GET' for method, path in mock.calls if path != 'quota-card-order')
    await page.set_viewport_size({'width': 390, 'height': 850})
    await page.wait_for_function("""() => {
        const el = document.querySelector('.codex-quota-page');
        return el && el.scrollWidth <= el.clientWidth + 1;
    }""", timeout=6000)
    compact = await cards.evaluate_all(
        'panels => panels.map(panel => panel.getBoundingClientRect().toJSON())')
    assert all(abs(panel['x'] - compact[0]['x']) < 1 for panel in compact), compact
    assert all(compact[index]['bottom'] <= compact[index + 1]['top']
               for index in range(len(compact) - 1)), compact
    await page.set_viewport_size({'width': 1280, 'height': 850})
    mock.hold_poll = True
    await page.clock.fast_forward(60000)
    await asyncio.wait_for(mock.poll_waiting.wait(), timeout=8)
    await page.get_by_role('button', name='账号：quota-fixture').click()
    async with page.expect_event('requestfailed', predicate=lambda request: request.url.endswith('/codex-setup/quota')):
        await page.get_by_role('menuitem', name='退出登录').click()
        await expect(page.locator('.codex-quota-page')).to_have_count(0)
    mock.poll_release.set()
    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(url) for url in assets)


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        mock = QuotaMock()
        try:
            admin = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await admin.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()
            await install_policy(admin, context, True)
            await mock.attach(admin)
            await verify_admin(admin, mock)
            await admin.close()
            compare = await browser.new_page()
            comparison = QuotaMock()
            await install_policy(compare, context, True)
            await comparison.attach(compare)
            await compare.goto(BASE + PATH, wait_until='commit')
            await expect(compare.locator('.codex-quota-page').get_by_text('$15.00')).to_be_visible()
            await expect(compare.get_by_role('link', name='切换到旧版 Vue')).to_have_count(0)
            await expect(compare.get_by_text('美元钱包', exact=True)).to_have_count(0)
            assert all(method == 'GET' for method, _ in comparison.calls)
            await compare.close()
            for is_admin, allowed in [(False, True), (True, False)]:
                page = await browser.new_page()
                denied = QuotaMock()
                await install_policy(page, context, is_admin, allowed)
                await denied.attach(page)
                await page.goto(BASE + PATH, wait_until='commit')
                await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
                assert not denied.calls
                await page.close()
        finally:
            mock.poll_release.set()
            await browser.close()
    print('Quota charts, periodic reads, cancellation and access passed')


if __name__ == '__main__':
    asyncio.run(main())
