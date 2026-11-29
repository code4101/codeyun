"""Test quota history, refresh and provider switches with synthetic responses."""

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
WEEK_START = NOW - timedelta(days=4)
WEEK_END = NOW + timedelta(days=3)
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


def period(minutes=10080):
    return {'name': '样例周期', 'window_start': WEEK_START.isoformat(), 'window_end': WEEK_END.isoformat(),
            'reset_at': WEEK_END.isoformat(), 'period_minutes': minutes,
            'periods': [{'start_at': WEEK_START.isoformat(), 'reset_at': WEEK_END.isoformat()}],
            'remaining_percent': 68, 'points': [
                {'at': WEEK_START.isoformat(), 'remaining_percent': 100},
                {'at': NOW.isoformat(), 'remaining_percent': 68},
            ]}


class QuotaMock:
    def __init__(self):
        self.calls = []
        self.provider = 'openai'
        self.slow_refresh = True
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()
        self.hold_poll = False
        self.poll_waiting = asyncio.Event()
        self.poll_release = asyncio.Event()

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
        if path == 'deepseek-balance/refresh':
            return await route.fulfill(status=500, json={'detail': '模拟余额采集失败'})
        refresh_hold = path == 'opencode-usage/refresh' and self.slow_refresh
        poll_hold = path == 'quota' and self.hold_poll
        if refresh_hold:
            self.waiting.set()
            await self.release.wait()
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
            'origincoder-balance': {'text': '$15.00', 'observed_at': int(NOW.timestamp())},
            'opencode-usage': {'available': True, 'observed_at': NOW.isoformat(),
                               'last_success_at': (NOW - timedelta(hours=3)).isoformat(),
                               'windows': [{'label': '每月', 'remaining_percent': 35, 'reset_at': WEEK_END.isoformat()}],
                               'window_histories': {'monthly': period(43200), 'weekly': period(), 'rolling': period(300)}},
            'deepseek-balance': {'available': True, 'observed_at': NOW.isoformat(),
                                 'balances': [{'currency': 'CNY', 'total_balance': '68.90'}],
                                 'total_window': {'window_start': WEEK_START.isoformat(), 'window_end': WEEK_END.isoformat(),
                                                  'points': amounts}},
        }
        try:
            await route.fulfill(json=items[name])
        except Error:
            if not (refresh_hold or poll_hold):
                raise


async def verify_admin(page, mock):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    confirm_switch = False

    async def confirm(dialog):
        await (dialog.accept() if confirm_switch else dialog.dismiss())

    page.on('dialog', confirm)
    await page.clock.install()
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_role('heading', name='本机 AI 模型与额度')).to_be_visible(timeout=25000)
    await expect(page.get_by_text('剩余 68%')).to_be_visible()
    balance = page.get_by_role('button', name='API 余额 $22.00')
    await expect(balance).to_be_visible()
    await balance.click()
    await expect(page.get_by_role('tooltip')).to_contain_text('本期发放 $46.00（按天折算）')
    await balance.press('Escape')
    await expect(page.get_by_role('tooltip')).to_have_count(0)
    origin_header = page.locator('.codex-quota-heading').filter(has=page.get_by_role('link', name='OriginCoder 余额'))
    await expect(origin_header.get_by_text('$15.00', exact=True)).to_be_visible()
    await expect(page.get_by_text('美元钱包', exact=True)).to_have_count(0)
    await expect(page.get_by_text('数据停在', exact=False)).to_be_visible()
    for name in ['Codex 账号额度', 'OpenAI API', 'OpenCode Go', 'DeepSeek 余额']:
        graph = page.get_by_role('img', name=f'{name}走势图')
        await expect(graph.locator('canvas')).to_be_visible()
    desktop = await page.locator('.codex-quota-panel').evaluate_all("""panels => panels.map(panel => {
        const { x, y, width } = panel.getBoundingClientRect();
        const style = getComputedStyle(panel);
        return { x, y, width, marginTop: style.marginTop, paddingTop: style.paddingTop };
    })""")
    assert len(desktop) == 5 and all(0 < panel['width'] <= 421 for panel in desktop), desktop
    assert abs(desktop[0]['y'] - desktop[1]['y']) < 1 and desktop[0]['x'] < desktop[1]['x'], desktop
    assert all(abs(panel['x'] - desktop[0]['x']) < 1 for panel in desktop[2:]), desktop
    assert all(panel['marginTop'] == '22px' and panel['paddingTop'] == '14px' for panel in desktop), desktop
    await expect(page.get_by_text('与当前剩余无关', exact=False)).to_be_visible()
    assert all(method == 'GET' for method, _ in mock.calls)

    async with page.expect_request(lambda request: request.method == 'GET' and request.url.endswith('/codex-setup/quota')):
        await page.clock.fast_forward(60000)
    assert all(method == 'GET' for method, _ in mock.calls)
    refresh = page.get_by_role('button', name='刷新', exact=True)
    await refresh.click()
    await asyncio.wait_for(mock.waiting.wait(), timeout=8)
    await expect(page.get_by_role('button', name='采集中…')).to_be_disabled()
    deepseek = page.locator('#quota-deepseek')
    await expect(deepseek.get_by_text('¥68.90')).to_be_visible()
    await deepseek.get_by_role('button', name='模拟余额采集失败').click()
    await expect(deepseek.get_by_role('tooltip')).to_have_text('模拟余额采集失败')
    mock.release.set()
    await expect(refresh).to_be_enabled()
    assert len([1 for method, path in mock.calls if method == 'POST' and path.endswith('/refresh')]) == 5

    provider = page.get_by_label('模型供应商')
    await provider.select_option('opencode')
    await expect(page.get_by_text('OpenCode 代理未运行', exact=False)).to_be_visible()
    await provider.select_option('deepseek')
    await expect(page.get_by_role('link', name='DeepSeek 配置文档')).to_be_visible()
    apply = page.get_by_role('button', name='切换 Codex 模型供应商')
    await apply.click()
    assert ('POST', 'switch') not in mock.calls
    confirm_switch = True
    await apply.click()
    await expect(page.get_by_text('已切换模拟配置')).to_be_visible()
    await expect(page.get_by_role('button', name='重新应用当前供应商')).to_be_enabled()
    assert mock.calls.count(('POST', 'switch')) == 1

    await page.set_viewport_size({'width': 390, 'height': 850})
    await page.wait_for_function("""() => {
        const el = document.querySelector('.codex-quota-page');
        return el && el.scrollWidth <= el.clientWidth + 1;
    }""", timeout=6000)
    compact = await page.locator('.codex-quota-pair > .codex-quota-panel').evaluate_all(
        'panels => panels.map(panel => panel.getBoundingClientRect().toJSON())')
    assert abs(compact[0]['x'] - compact[1]['x']) < 1 and compact[0]['bottom'] <= compact[1]['top'], compact
    refresh_row = page.locator('.codex-quota-observed')
    assert await refresh_row.evaluate("row => getComputedStyle(row).flexWrap") == 'nowrap'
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
            await compare.get_by_role('link', name='切换到旧版 Vue').click()
            await expect(compare).to_have_url(re.compile(r'quotaView=vue'))
            await expect(compare.get_by_text('美元钱包', exact=True)).to_be_visible()
            await expect(compare.get_by_text('$15.00', exact=True)).to_be_visible()
            await compare.reload(wait_until='commit')
            await expect(compare.get_by_text('美元钱包', exact=True)).to_be_visible()
            await compare.get_by_role('link', name='切换到新版 React').click()
            await expect(compare.locator('.codex-quota-page').get_by_text('$15.00')).to_be_visible()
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
            mock.release.set()
            mock.poll_release.set()
            await browser.close()
    print('Quota charts, periodic reads, refresh errors, provider confirmation, cancellation and access passed')


if __name__ == '__main__':
    asyncio.run(main())
