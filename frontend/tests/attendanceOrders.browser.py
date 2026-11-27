"""Exercise attendance order navigation with fully intercepted business endpoints."""

import asyncio
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/kq5034/orders'
KEY = 'attendance.orders'
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
EXECUTOR = re.compile(r'/OrderExecution(?:-[^.]+)?\.(?:tsx|js)(?:\?|$)')
ORDER_ID = '456700000000000000021'
QUERY_ROW = {'学员名称': '测试学员', '微信支付订单号': ORDER_ID, '商户订单号': 'fixture-shop',
             '订单金额': 10, '已返款': 0, '退款额度': 2, '退款原因': '模拟数据'}


class Fixture:
    def __init__(self, *, allowed=True):
        self.allowed = allowed
        self.calls = []
        self.history_status = 200
        self.execution_chunks = []

    async def attach(self, page):
        await page.add_init_script('''
            localStorage.setItem('token', 'orders-fixture')
            if (!sessionStorage.getItem('orders-fixture-seeded')) {
              localStorage.setItem('attendance.order-detail.v1:detail:user:78', '`seed-detail')
              localStorage.setItem('attendance.orders.v2:query:user:78', ''' + json.dumps(json.dumps([QUERY_ROW])) + ''')
              sessionStorage.setItem('orders-fixture-seeded', '1')
            }
        ''')
        page.on('request', lambda request: self.execution_chunks.append(request.url) if EXECUTOR.search(request.url) else None)
        await page.route(API, self.respond)
        await page.route_web_socket('**/api/**', lambda _: None)

    async def respond(self, route):
        request = route.request
        url = urlsplit(request.url)
        user = {'id': 78, 'username': 'orders-fixture', 'is_superuser': False}
        if url.path == '/api/auth/me':
            return await route.fulfill(json=user)
        if url.path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if url.path == '/api/access/context':
            flat = {KEY: {'effective_value': self.allowed, 'visible': self.allowed}}
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'orders-fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 78, 'is_superuser': False},
                'effective_keys': [KEY] if self.allowed else [], 'flat_items': flat,
            })
        if url.path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'orders-fixture', 'user_id': 78})
        if url.path.startswith('/api/attendance/'):
            self.calls.append((url.path.removeprefix('/api/attendance/'), request.post_data_json, parse_qs(url.query)))
            assert request.headers['authorization'] == 'Bearer orders-fixture'
        if url.path == '/api/attendance/config':
            return await route.fulfill(json={'current_execution_device': {'entry_id': 'fixture-device'},
                                            'service': {'order_lookup_mode': 'browser_only'}})
        if url.path == '/api/attendance/order-refund-details':
            assert request.method == 'POST'
            assert request.post_data_json == {'order_id': ORDER_ID, 'execution_device_entry_id': 'fixture-device'}
            return await route.fulfill(json={
                'summary': {'order_id': ORDER_ID, 'row_count': 1, 'refund_amount_total': 2},
                'rows': [{'refund_id': 'fixture-refund', 'refund_amount': 2, 'refund_status': '已完成',
                          'completed_at': '2026-11-25', 'applicant': '质检人员'}],
            })
        if url.path == '/api/attendance/order-refund-history':
            assert request.method == 'GET'
            if self.history_status != 200:
                return await route.fulfill(status=self.history_status, json={'detail': '模拟读取失败'})
            parameters = parse_qs(url.query)
            page, size = int(parameters['page'][0]), int(parameters['page_size'][0])
            return await route.fulfill(json={'page': page, 'page_size': size, 'total': 180, 'items': [{
                'id': f'record-{page}-{size}', 'created_at': 1795586000, 'operator_name': '测试操作人',
                'student_name': f'第 {page} 页学员', 'wechat_order_id': ORDER_ID, 'merchant_order_id': 'fixture-shop',
                'refund_amount': '2.00', 'foreground_colors': {'operator': '#445566'},
            }]})
        if url.path == '/api/attendance/order-execute':
            assert request.method == 'POST'
            payload = request.post_data_json
            assert payload['rows'][0]['微信支付订单号'] == ORDER_ID
            if payload['action'] == 'inspect':
                return await route.fulfill(json={'rows': [QUERY_ROW]})
            assert payload['action'] == 'refund'
            return await route.fulfill(json={'rows': [{**QUERY_ROW, '执行退款': '模拟退款完成'}]})
        return await route.fulfill(status=404, json={})


async def verify(page, fixture):
    await page.goto(BASE + PATH + '?tab=detail&keep=1#lookup', wait_until='domcontentloaded')
    order = page.get_by_label('订单号', exact=True)
    await expect(order).to_have_value('seed-detail', timeout=30000)
    assert not fixture.execution_chunks
    assert all(path == 'config' for path, _, _ in fixture.calls)
    await order.fill('`' + ORDER_ID)
    await page.get_by_role('button', name='查询详情').click()
    await expect(page.get_by_text('fixture-refund', exact=True).and_(page.locator(':visible'))).to_be_visible()
    await page.reload(wait_until='domcontentloaded')
    await expect(order).to_have_value(ORDER_ID, timeout=30000)
    await expect(page.get_by_role('heading', name='退款明细')).to_be_visible()
    await page.get_by_role('button', name='清空数据').click()
    await page.get_by_role('dialog').get_by_role('button', name='取消').click()
    await expect(order).to_have_value(ORDER_ID)
    await page.get_by_role('button', name='清空数据').click()
    await page.get_by_role('dialog').get_by_role('button', name='清空', exact=True).click()
    await expect(order).to_have_value('')

    await page.get_by_role('tab', name='退款').click()
    await expect(page).to_have_url(BASE + PATH + '?keep=1#lookup')
    history = page.get_by_role('region', name='退款历史')
    await expect(history.get_by_text('第 1 页学员', exact=True).and_(page.locator(':visible'))).to_be_visible()
    await history.get_by_role('button', name='下一页').click()
    await expect(history.get_by_text('第 2 页学员', exact=True).and_(page.locator(':visible'))).to_be_visible()
    fixture.history_status = 503
    await history.get_by_label('每页条数').select_option('50')
    await expect(history.get_by_role('alert')).to_contain_text('模拟读取失败')
    fixture.history_status = 200
    await history.get_by_role('button', name='重试').click()
    await expect(history.get_by_label('每页条数')).to_have_value('50')
    assert any(path == 'order-refund-history' and query['page_size'] == ['50'] for path, _, query in fixture.calls)

    execute = page.get_by_role('button', name='执行退款')
    await expect(execute).to_be_visible(timeout=30000)
    input_grid = page.locator('.sheet-frame').nth(0)
    await input_grid.locator('.ht_master tbody td').first.dblclick()
    await input_grid.locator('textarea.handsontableInput:visible').fill(ORDER_ID)
    await page.keyboard.press('Enter')
    await page.get_by_role('button', name='查询已返款').click()
    await expect(page.get_by_role('status').filter(has_text='订单状态已刷新')).to_be_visible()
    assert sum(path == 'order-execute' and payload['action'] == 'inspect' for path, payload, _ in fixture.calls) == 1
    def payments():
        return [payload for path, payload, _ in fixture.calls if path == 'order-execute' and payload['action'] == 'refund']
    first = page.get_by_role('dialog', name='第一次确认')
    second = page.get_by_role('dialog', name='第二次确认')
    await execute.click()
    await page.keyboard.press('Escape')
    await expect(first).to_be_visible()
    await first.get_by_role('button', name='继续确认').click()
    await second.get_by_role('button', name='取消').click()
    assert not payments()
    await execute.click()
    await first.get_by_role('button', name='继续确认').click()
    await second.get_by_role('button', name='确定执行').click()
    await expect(page.get_by_role('heading', name='退款结果')).to_be_visible()
    assert len(payments()) == 1
    assert fixture.execution_chunks


async def verify_mobile(browser):
    page = await browser.new_page(viewport={'width': 390, 'height': 844})
    try:
        await Fixture().attach(page)
        await page.goto(BASE + PATH, wait_until='domcontentloaded')
        await expect(page.get_by_role('heading', name='查询结果')).to_be_visible(timeout=30000)
        button = page.get_by_role('button', name='查询已返款')
        await expect(button).to_be_visible()
        assert await button.evaluate('(el) => el.getBoundingClientRect().right <= window.innerWidth')
        holder = page.locator('.sheet-frame').nth(1).locator('.ht_master .wtHolder')
        await expect(holder).to_be_visible()
        assert await holder.evaluate('(el) => el.scrollWidth > el.clientWidth')
    finally:
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1560, 'height': 1000})
            fixture = Fixture()
            await fixture.attach(page)
            await verify(page, fixture)
            denied = await browser.new_page()
            denied_fixture = Fixture(allowed=False)
            await denied_fixture.attach(denied)
            await denied.goto(BASE + PATH + '?tab=detail', wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert not denied_fixture.calls and not denied_fixture.execution_chunks
            await verify_mobile(browser)
        finally:
            await browser.close()
    print('Attendance orders: lazy execution, scoped drafts, refund details/history, two confirmations, and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
