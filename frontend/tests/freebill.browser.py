"""Exercise Freebill's React dataset tabs and trend against intercepted finance APIs."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/notes/freebill?ui=1#trend'
TOKEN = 'freebill-browser-fixture'
USER = {'id': 14, 'username': 'freebill-fixture', 'is_superuser': False}
STATUS = {'exists': True, 'work_dir': 'fixture', 'total_records': 2, 'min_date': '2024-01-01',
          'max_date': '2024-12-31', 'last_imported_at': None, 'raw_file_count': 0}
SUMMARY = {'total_income': 200, 'total_expense': 500, 'total_ignore': 0, 'total_other': 0,
           'total_count': 2, 'balance': -300}


class Fixture:
    def __init__(self, context):
        self.context = context
        self.bills = []
        self.sheets = []
        self.unexpected = []

    async def attach(self, page, allowed=True):
        items = dict(self.context['flat_items'])
        for key, enabled in [('note-tools', True), ('notes.freebill', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        subject = {**self.context['subject'], 'kind': 'user', 'is_authenticated': True, 'user_id': USER['id']}
        context = {**self.context, 'flat_items': items, 'subject': subject}
        await page.add_init_script(f'localStorage.setItem("token", {json.dumps(TOKEN)})')
        await page.route_web_socket('**/api/access/context/events', lambda _: None)

        async def respond(route):
            request = route.request
            url = urlsplit(request.url)
            path = url.path
            if path == '/api/auth/me':
                return await route.fulfill(json=USER)
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if path == '/api/access/context':
                return await route.fulfill(json=context)
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': USER['id']})
            if path.startswith('/api/freebill/'):
                dataset = parse_qs(url.query)['dataset'][0]
                assert dataset in ('demo', 'personal')
                assert request.headers.get('authorization') == f'Bearer {TOKEN}'
                operation = (request.method, path.removeprefix('/api/freebill/'))
                payload = request.post_data_json if request.post_data else None
                self.bills.append((dataset, operation, payload))
                return await self.bill_response(route, dataset, operation, payload)
            sheet = re.fullmatch(r'/api/note-sheets/sheets/(\d+)(/defined-names|/query)?', path)
            if sheet:
                if request.method == 'GET' and sheet[2] == '/defined-names':
                    return await route.fulfill(json={'workbook': [], 'worksheet': [], 'effective': []})
                if request.method == 'GET' and sheet[2] is None:
                    return await self.sheet_response(route, int(sheet[1]))
                if request.method == 'POST' and sheet[2] == '/query':
                    assert request.post_data_json['row_filter_programs']
                    return await self.sheet_response(route, int(sheet[1]))
            self.unexpected.append((request.method, path))
            return await route.fulfill(status=404, json={})

        await page.route(BASE + '/api/**', respond)

    async def bill_response(self, route, dataset, operation, payload):
        if operation == ('GET', 'status'):
            return await route.fulfill(json={**STATUS, 'db_path': f'fixture-{dataset}.sqlite'})
        if operation == ('GET', 'filter-options'):
            return await route.fulfill(json={'sources': [], 'directions': [], 'directions_raw': [], 'types': []})
        if operation == ('POST', 'dashboard-program'):
            period = {'day': '2024-03-01', 'week': '2024-02-26', 'month': '2024-03', 'year': '2024'}[payload['trend_granularity']]
            item = {'month': period, 'income': 200, 'expense': 500, 'other': 500, 'income_count': 1,
                    'expense_count': 1, 'count': 2}
            return await route.fulfill(json={'summary': SUMMARY, 'sources': [], 'expense_categories': [],
                                            'income_categories': [], 'monthly_trend': [item] if dataset == 'demo' else []})
        if operation == ('POST', 'category-branch-records'):
            return await route.fulfill(json={'total': 0, 'items': []})
        if operation in (('GET', 'sheet-workbook'), ('POST', 'sheet-workbook/refresh')):
            workbook_id = 201 if dataset == 'demo' else 202
            first_sheet_id = 301 if dataset == 'demo' else 401
            sheets = [{'key': key, 'title': key, 'sheet_id': first_sheet_id + index, 'row_count': 1, 'updated_at': 1}
                      for index, key in enumerate(('records', 'monthly', 'categories', 'raw-files'))]
            return await route.fulfill(json={'workbook': {'id': workbook_id, 'title': dataset, 'updated_at': 1},
                                            'sheets': sheets, 'refreshed_at': 1})
        if operation == ('POST', 'demo/reset') and dataset == 'demo':
            return await route.fulfill(json={})
        self.unexpected.append((dataset, operation))
        return await route.fulfill(status=400, json={'detail': 'Unexpected Freebill request'})

    async def sheet_response(self, route, sheet_id):
        self.sheets.append(sheet_id)
        workbook_id = 201 if sheet_id < 400 else 202
        capabilities = {f'can_{key}': True for key in ('read', 'use_local_view', 'edit_data', 'edit_config', 'run_sheet_actions', 'manage_access')}
        return await route.fulfill(json={
            'id': sheet_id, 'title': f'测试表格 {sheet_id}', 'engine': 'handsontable', 'scope': 'test', 'version': 1,
            'created_at': 1, 'updated_at': 1, 'parent_workbook_id': workbook_id,
            'workbook_items': [{'id': workbook_id, 'title': '测试账单'}], 'owner_type': 'user',
            'owner_key': str(USER['id']), 'sheet_key': str(sheet_id), 'access': {'role': 'manager', 'capabilities': capabilities},
            'document_json': {'columns': ['交易商品'], 'rows': [[f'账单测试数据 {sheet_id}']]},
        })


async def verify(page, fixture):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    demo = page.get_by_role('tab', name='官方示例数据')
    personal = page.get_by_role('tab', name='个人真实数据')
    trend = page.get_by_role('region', name='收支趋势')
    chart = trend.locator('canvas').first
    await expect(demo).to_have_attribute('aria-selected', 'true', timeout=30000)
    await expect(chart).to_be_visible(timeout=30000)
    await expect(page.get_by_text('账单测试数据 301').first).to_be_visible(timeout=30000)
    assert {dataset for dataset, _, _ in fixture.bills} == {'demo'}
    assert all(id < 400 for id in fixture.sheets)
    await expect(page.get_by_role('button', name='本机微信')).to_have_count(0)

    await chart.click(position={'x': 201, 'y': 70})
    await expect(page.get_by_text('2024-03 / 常规 / 支出')).to_be_visible()
    detail = next(payload for dataset, operation, payload in fixture.bills
                  if dataset == 'demo' and operation == ('POST', 'category-branch-records'))
    assert detail['path'] == [{'dimension': 'standard_nature', 'value': '常规'},
                              {'dimension': 'standard_direction', 'value': '支出'}]
    assert any(rule['matcher'].get('values') == ['2024-03-01', '2024-03-31']
               for program in [detail['program'], *detail['programs']] for rule in program['rules']), detail

    async with page.expect_request(lambda request: request.url.endswith('/freebill/dashboard-program?dataset=demo')) as zoomed:
        cancelled = await trend.locator('.freebill-trend-chart').evaluate('element => !element.dispatchEvent(new WheelEvent("wheel", { '
            'ctrlKey: true, deltaY: -120, cancelable: true, clientX: element.getBoundingClientRect().left + element.clientWidth / 2 }))')
    assert cancelled
    zoom_range = next(rule['matcher']['values'] for rule in (await zoomed.value).post_data_json['programs'][1]['rules']
                      if rule['matcher'].get('field') == 'create_time')
    assert '2024-01-01' < zoom_range[0] < zoom_range[1] < '2024-12-31', zoom_range

    async with page.expect_request(lambda request: request.url.endswith('/freebill/dashboard-program?dataset=demo')) as changed:
        await trend.get_by_label('账单性质').select_option('理财')
    assert (await changed.value).post_data_json['trend_standard_nature'] == '理财'
    async with page.expect_request(lambda request: request.url.endswith('/freebill/dashboard-program?dataset=demo')) as changed:
        await trend.get_by_role('button', name='年', exact=True).click()
    assert (await changed.value).post_data_json['trend_granularity'] == 'year'
    await expect(trend.get_by_role('button', name='年', exact=True)).to_have_attribute('aria-pressed', 'true')

    await demo.press('ArrowRight')
    await expect(personal).to_be_focused()
    await expect(personal).to_have_attribute('aria-selected', 'true')
    await expect(trend.get_by_text('暂无趋势数据')).to_be_visible()
    await expect(page.get_by_role('button', name='本机微信')).to_be_visible()
    await expect(page.get_by_role('button', name='重置官方示例')).to_have_count(0)
    await expect(page.get_by_text('账单测试数据 401').first).to_be_visible(timeout=30000)
    assert 'personal' in {dataset for dataset, _, _ in fixture.bills}

    await personal.press('Home')
    await expect(demo).to_be_focused()
    await expect(chart).to_be_visible(timeout=30000)
    await page.get_by_role('button', name='重置官方示例').click()
    await expect(page.get_by_text('官方示例已恢复默认数据和解释规则')).to_be_visible(timeout=30000)
    assert [dataset for dataset, operation, _ in fixture.bills if operation == ('POST', 'demo/reset')] == ['demo']
    assert not errors, errors
    assert not [request for request in fixture.unexpected if request[0] in ('demo', 'personal')], fixture.unexpected


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            await verify(await browser.new_page(viewport={'width': 1280, 'height': 900}), Fixture(context))
            denied_page = await browser.new_page()
            denied = Fixture(context)
            await denied.attach(denied_page, allowed=False)
            await denied_page.goto(BASE + PATH, wait_until='commit')
            await expect(denied_page.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
            assert denied_page.url == BASE + PATH
            assert not denied.bills
            assert not denied.sheets
        finally:
            await browser.close()
    print(f'{BASE} Freebill dataset isolation, trend drill-down and zoom, workbook loading, demo reset and permission gate passed')


if __name__ == '__main__':
    asyncio.run(main())
