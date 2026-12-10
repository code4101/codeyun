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
        self.order = self.order_default()
        self.hidden = []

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
                self.hidden = req.post_data_json.get('hidden', self.hidden)
                assert sorted(self.order) == sorted(self.order_default()), self.order
                assert set(self.hidden) <= set(self.order_default()), self.hidden
            return await route.fulfill(json={'order': self.order, 'hidden': self.hidden})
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
                                  'window_start': WEEK_START.isoformat(), 'window_end': WEEK_END.isoformat(), 'points': amounts,
                                  'error': 'OpenAI 账单跳转到登录页，需恢复 API Platform 登录；保留上次余额'},
            'origincoder-balance': {'text': '$15.00', 'observed_at': int(NOW.timestamp()),
                                      'weekly_allowance': 200, 'total_budget': 9800,
                                      'weekly_window': {'window_start': WEEK_START.isoformat(),
                                                         'window_end': WEEK_END.isoformat(),
                                                         'previous_points': [
                                                             {'at': (WEEK_START - timedelta(days=7)).isoformat(), 'value': 200},
                                                             {'at': WEEK_START.isoformat(), 'value': -50}],
                                                         'points': [{'at': WEEK_START.isoformat(),
                                                                     'value': 200},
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
            'hahamodel-usage': {'configured': True, 'available': True, 'balance': 5307.17, 'used_total': 14692.83,
                                'request_count': 172957, 'source': 'account', 'stale': True, 'observed_at': NOW.isoformat(),
                                'weekly_window': None, 'error': '',
                                'daily_usage': [{'date': '2026-11-05',
                                                 'values': {'claude': 3.5, 'gpt': 1.2, 'gemini': 0, 'qwen': 0}}],
                                'codehub_errors': [{'date': '2026-11-05',
                                                    'final_errors': 2, 'retries': 0, 'by_status': {}, 'by_kind': {},
                                                    'error_total': 2, 'error_categories': {'connection': 2}}]},
        }
        try:
            await route.fulfill(json=items[name])
        except Error:
            if not poll_hold:
                raise

    @staticmethod
    def order_default():
        return ['openai', 'origin', 'opencode', 'deepseek', 'hahamodel']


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
    await expect(page.locator('.main-aside a[aria-current="page"]').first).to_have_attribute('target', '_blank')
    await expect(page.locator('#quota-codex')).to_contain_text('68%')
    await expect(page.get_by_text('剩余')).to_have_count(0)
    await expect(page.get_by_role('button', name='调整布局', exact=True)).to_be_visible()
    await expect(page.locator('.codex-quota-grip')).to_have_count(0)
    await expect(page.locator('.codex-quota-visible')).to_have_count(0)
    tip = page.get_by_role('tooltip')
    await expect(page.locator('[data-quota-card=openai] > .codex-quota-heading .codex-quota-status-dot')).to_have_count(0)
    openai_dot = page.locator('#quota-openai-api .codex-quota-status-dot')
    await expect(openai_dot).to_be_visible()
    await expect(openai_dot).to_have_css('color', 'rgb(217, 154, 50)')
    api_title_box = await page.locator('#quota-openai-api .codex-quota-subheading h3').bounding_box()
    openai_dot_box = await openai_dot.bounding_box()
    assert api_title_box and openai_dot_box
    assert 0 <= openai_dot_box['x'] - (api_title_box['x'] + api_title_box['width']) <= 12
    await expect(page.locator('#quota-openai-api').get_by_text('OpenAI 账单跳转', exact=False)).to_have_count(0)
    await openai_dot.click()
    await expect(tip).to_contain_text('OpenAI 账单跳转')
    tooltip_box = await tip.bounding_box()
    assert tooltip_box
    assert await tip.evaluate('el => el.parentElement === document.body')
    tooltip_style = await tip.evaluate("""el => {
        const style = getComputedStyle(el);
        return { position: style.position, zIndex: style.zIndex, side: el.dataset.side };
    }""")
    assert tooltip_style['position'] == 'fixed', tooltip_style
    assert int(tooltip_style['zIndex']) >= 10000, tooltip_style
    assert tooltip_style['side'] in ['top', 'bottom'], tooltip_style
    assert tooltip_box['x'] >= 0 and tooltip_box['y'] >= 0, tooltip_box
    assert tooltip_box['x'] + tooltip_box['width'] <= 1280, tooltip_box
    assert tooltip_box['y'] + tooltip_box['height'] <= 850, tooltip_box
    dot_center = openai_dot_box['x'] + openai_dot_box['width'] / 2
    assert tooltip_box['x'] <= dot_center <= tooltip_box['x'] + tooltip_box['width'], tooltip_box
    await openai_dot.press('Escape')
    await expect(tip).to_have_count(0)
    codex_value = page.get_by_role('button', name='每周 68%')
    assert await codex_value.evaluate('el => getComputedStyle(el).cursor') == 'default'
    await codex_value.hover()
    await expect(tip).to_contain_text('重置')
    await expect(tip).not_to_contain_text('实际额度')
    await expect(tip).not_to_contain_text('每周匀速消耗基准')
    await expect(tip.locator('.codex-quota-tooltip-line')).to_have_count(1)
    await expect(page.locator('#quota-codex .codex-quota-window')).to_have_css('color', 'rgb(148, 163, 184)')
    tip_box = await tip.bounding_box()
    assert tip_box
    await page.mouse.move(tip_box['x'] + tip_box['width'] / 2, tip_box['y'] + tip_box['height'] / 2, steps=8)
    await page.wait_for_timeout(300)
    await expect(tip).to_be_visible()
    await page.mouse.move(1, 1)
    await expect(tip).to_have_count(0)
    balance = page.get_by_role('button', name='API $22')
    await expect(balance).to_be_visible()
    await balance.click()
    await expect(tip).to_contain_text('重置')
    await expect(tip).not_to_contain_text('实际额度')
    await expect(tip).not_to_contain_text('每月匀速消耗基准')
    await expect(tip.locator('.codex-quota-tooltip-line')).to_have_count(1)
    await balance.press('Escape')
    await expect(page.get_by_role('tooltip')).to_have_count(0)
    origin_panel = page.locator('.codex-quota-panel').filter(has=page.get_by_role('link', name='OriginCoder'))
    await expect(page.locator('.codex-quota-page').get_by_text('余额', exact=True)).to_have_count(0)
    await expect(origin_panel.get_by_text('$15 / 9800', exact=True)).to_be_visible()
    await expect(origin_panel.get_by_text('每周理论预算', exact=True)).to_have_count(0)
    await expect(origin_panel.get_by_text('$200', exact=True)).to_have_count(0)
    origin_value = page.get_by_role('button', name='OriginCoder $15 / 9800')
    await expect(origin_value).to_have_css('font-size', '12px')
    await origin_value.scroll_into_view_if_needed()
    await page.wait_for_timeout(400)
    await origin_value.hover()
    await expect(tip).to_contain_text('重置')
    await expect(tip).to_contain_text('每周理论预算 $200')
    await expect(tip.locator('.codex-quota-tooltip-line')).to_have_count(2)
    await expect(tip.locator('.codex-quota-tooltip-line').nth(1)).to_have_css('color', 'rgb(148, 163, 184)')
    await page.mouse.move(1, 1)
    await expect(tip).to_have_count(0)
    opencode_panel = page.locator('#quota-opencode')
    opencode_title_box = await opencode_panel.locator('.codex-quota-heading h2').bounding_box()
    opencode_dot_box = await opencode_panel.locator('.codex-quota-heading .codex-quota-status-dot').bounding_box()
    assert opencode_title_box and opencode_dot_box
    assert opencode_title_box['height'] < 22, opencode_title_box
    assert 0 <= opencode_dot_box['x'] - (opencode_title_box['x'] + opencode_title_box['width']) <= 12
    await expect(opencode_panel.locator('.codex-quota-heading-actions .codex-quota-status-dot')).to_have_count(0)
    window_labels = opencode_panel.locator('.codex-quota-window')
    assert await window_labels.all_inner_texts() == ['5 小时', '每周', '每月']
    window_colors = await window_labels.evaluate_all('els => els.map(el => getComputedStyle(el).color)')
    assert window_colors == ['rgb(245, 158, 11)', 'rgb(59, 130, 246)', 'rgb(148, 163, 184)'], window_colors
    rolling = page.get_by_role('button', name='5 小时 84%')
    await expect(rolling).to_have_attribute('aria-pressed', 'true')
    await rolling.click()
    await expect(rolling).to_have_attribute('aria-pressed', 'false')
    await expect(window_labels.nth(0)).to_have_css('color', 'rgb(51, 65, 85)')
    await rolling.click()
    await expect(rolling).to_have_attribute('aria-pressed', 'true')
    await expect(window_labels.nth(0)).to_have_css('color', 'rgb(245, 158, 11)')
    weekly = page.get_by_role('button', name='每周 94%')
    await expect(weekly).to_have_attribute('aria-pressed', 'true')
    await weekly.click()
    await expect(weekly).to_have_attribute('aria-pressed', 'false')
    await expect(window_labels.nth(1)).to_have_css('color', 'rgb(51, 65, 85)')
    await weekly.click()
    await expect(window_labels.nth(1)).to_have_css('color', 'rgb(59, 130, 246)')
    monthly = page.get_by_role('button', name='每月 97%')
    assert await monthly.get_attribute('aria-pressed') is None
    await rolling.scroll_into_view_if_needed()
    await page.wait_for_timeout(400)
    await rolling.hover()
    await expect(tip).to_contain_text('重置')
    await expect(tip).not_to_contain_text('匀速消耗基准')
    await page.mouse.move(1, 1)
    await expect(tip).to_have_count(0)
    await expect(page.get_by_text('每天 00:00（北京时间）自动检查', exact=False)).to_have_count(0)
    right_gap = await origin_panel.locator('.codex-quota-heading').evaluate("""header => {
        const value = header.querySelector('.codex-quota-heading-actions').getBoundingClientRect();
        return header.getBoundingClientRect().right - value.right;
    }""")
    assert 11 < right_gap < 13, right_gap
    await expect(page.get_by_text('美元钱包', exact=True)).to_have_count(0)
    await expect(page.get_by_text('数据停在', exact=False)).to_be_visible()
    for name in ['Codex 账号额度', 'OpenAI API', 'OpenCode Go', 'DeepSeek']:
        graph = page.get_by_role('img', name=f'{name}走势图')
        await expect(graph.locator('canvas')).to_be_visible()
    opencode_plot = page.locator('#quota-opencode .codex-quota-plot')
    await opencode_plot.scroll_into_view_if_needed()
    await page.wait_for_timeout(400)
    opencode_canvas = opencode_plot.locator('canvas')
    initial_chart = await opencode_canvas.evaluate('el => el.toDataURL()')
    plot_box = await opencode_plot.bounding_box()
    assert plot_box
    await page.mouse.move(plot_box['x'] + plot_box['width'] * .55,
                          plot_box['y'] + plot_box['height'] * .5)
    await page.mouse.wheel(0, -500)
    await page.mouse.move(1, 1)
    await page.wait_for_timeout(400)
    zoomed_chart = await opencode_canvas.evaluate('el => el.toDataURL()')
    assert zoomed_chart != initial_chart
    async with page.expect_request(lambda request: request.method == 'GET'
                                   and request.url.endswith('/codex-setup/quota')):
        await page.clock.fast_forward(60000)
    await page.wait_for_timeout(1200)
    assert await opencode_canvas.evaluate('el => el.toDataURL()') == zoomed_chart
    haha_panel = page.locator('[data-quota-card=hahamodel]')
    await expect(haha_panel.get_by_text('累计已用', exact=True)).to_be_visible()
    await expect(haha_panel.get_by_text('$5307', exact=True)).to_be_visible()
    await expect(haha_panel.get_by_text('$1.469万', exact=True)).to_be_visible()
    await expect(page.get_by_role('img', name='HahaModel消耗图').locator('canvas')).to_be_visible()
    openai_subject = page.locator('[data-quota-card=openai]')
    await expect(openai_subject.locator('#quota-codex')).to_be_visible()
    await expect(openai_subject.locator('#quota-openai-api')).to_be_visible()
    codex_box = await openai_subject.locator('#quota-codex').bounding_box()
    api_box = await openai_subject.locator('#quota-openai-api').bounding_box()
    assert codex_box and api_box and abs(codex_box['y'] - api_box['y']) < 2, (codex_box, api_box)
    assert api_box['x'] > codex_box['x'] + codex_box['width'] / 2, (codex_box, api_box)
    cards = page.locator('.codex-quota-grid > [data-quota-card]')
    dom_order = await cards.evaluate_all('els => els.map(el => el.dataset.quotaCard)')
    assert dom_order == mock.order, (dom_order, mock.order)
    desktop = await cards.evaluate_all("""panels => panels.map(panel => {
        const { x, y, width } = panel.getBoundingClientRect();
        const style = getComputedStyle(panel);
        return { x, y, width, radius: style.borderRadius, border: style.borderTopColor };
    })""")
    assert len(desktop) == 5, desktop
    assert desktop[0]['width'] > 700, desktop
    assert all(0 < panel['width'] <= 421 for panel in desktop[1:]), desktop
    assert all(abs(panel['x'] - desktop[0]['x']) < 1 for panel in desktop), desktop
    assert all(desktop[index]['y'] < desktop[index + 1]['y'] for index in range(len(desktop) - 1)), desktop
    assert all(panel['radius'] == '12px' for panel in desktop), desktop
    assert all(panel['border'] == 'rgba(0, 0, 0, 0)' for panel in desktop), desktop
    assert all(method == 'GET' for method, _ in mock.calls)
    cards_js = 'els => els.map(el => el.dataset.quotaCard)'
    await page.get_by_role('button', name='调整布局', exact=True).click()
    await expect(page.locator('.codex-quota-grip')).to_have_count(5)
    await expect(page.locator('.codex-quota-visible')).to_have_count(5)
    configured_borders = await cards.evaluate_all('els => els.map(el => getComputedStyle(el).borderTopColor)')
    assert all(color != 'rgba(0, 0, 0, 0)' for color in configured_borders), configured_borders
    async with page.expect_request(lambda request: request.method == 'PUT'
                                   and request.url.endswith('/quota-card-order')):
        await drag_card(page, 'openai', 'origin')
    await page.wait_for_timeout(300)
    assert mock.order != mock.order_default(), mock.order
    assert await cards.evaluate_all(cards_js) == mock.order, mock.order
    async with page.expect_request(lambda request: request.method == 'PUT'
                                   and request.url.endswith('/quota-card-order')):
        await page.get_by_role('checkbox', name='显示 DeepSeek').uncheck()
    assert mock.hidden == ['deepseek'], mock.hidden
    assert await cards.evaluate_all(cards_js) == mock.order, mock.order
    await page.get_by_role('button', name='完成', exact=True).click()
    await expect(page.locator('.codex-quota-grip')).to_have_count(0)
    await expect(page.locator('.codex-quota-visible')).to_have_count(0)
    await expect(page.locator('[data-quota-card=deepseek]')).to_have_count(0)
    await page.reload(wait_until='commit')
    await expect(page.locator('.codex-quota-grid')).to_be_visible(timeout=25000)
    await expect(page.locator('#quota-opencode canvas')).to_be_visible()
    assert await page.locator('#quota-opencode canvas').evaluate('el => el.toDataURL()') == initial_chart
    assert await cards.evaluate_all(cards_js) == [item for item in mock.order if item not in mock.hidden]
    await page.get_by_role('button', name='调整布局', exact=True).click()
    async with page.expect_request(lambda request: request.method == 'PUT'
                                   and request.url.endswith('/quota-card-order')):
        await page.get_by_role('checkbox', name='显示 DeepSeek').check()
    assert mock.hidden == [], mock.hidden
    await page.get_by_role('button', name='完成', exact=True).click()
    await expect(page.locator('[data-quota-card=deepseek]')).to_be_visible()
    assert await page.locator('.codex-quota-legend').count() == 0
    opencode_value = page.get_by_role('button', name='5 小时 84%')
    await opencode_value.scroll_into_view_if_needed()
    await page.wait_for_timeout(400)
    await opencode_value.hover()
    await expect(tip).to_contain_text('重置')
    await expect(tip).not_to_contain_text('实际额度')
    await expect(tip).not_to_contain_text('匀速消耗基准')
    line_texts = await tip.locator('.codex-quota-tooltip-line').all_inner_texts()
    assert len(line_texts) == 1 and line_texts[0].startswith('重置 '), line_texts
    tip_text = await tip.inner_text()
    assert '绿线' not in tip_text and '虚线' not in tip_text, tip_text
    await page.mouse.move(1, 1)
    await expect(tip).to_have_count(0)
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
            await expect(compare.locator('.codex-quota-page').get_by_text('$15 / 9800')).to_be_visible()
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
