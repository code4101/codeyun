"""Exercise Freebill's React dataset tabs, trend and rules against intercepted finance APIs."""

import asyncio
import json
import os
import re
import sys
from email import policy
from email.parser import BytesParser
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
                content_type = request.headers.get('content-type', '')
                if content_type.startswith('multipart/form-data'):
                    message = BytesParser(policy=policy.default).parsebytes(
                        f'Content-Type: {content_type}\r\n\r\n'.encode() + request.post_data_buffer
                    )
                    payload = [
                        (part.get_param('name', header='content-disposition'), part.get_filename(),
                         part.get_payload(decode=True))
                        for part in message.iter_parts()
                    ]
                else:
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
            return await route.fulfill(json={'sources': ['微信', '支付宝'], 'directions': [], 'directions_raw': [], 'types': []})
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
        read_only = sheet_id == 302
        capabilities = {f'can_{key}': not read_only or key in ('read', 'use_local_view')
                        for key in ('read', 'use_local_view', 'edit_data', 'edit_config', 'run_sheet_actions', 'manage_access')}
        return await route.fulfill(json={
            'id': sheet_id, 'title': f'测试表格 {sheet_id}', 'engine': 'handsontable', 'scope': 'test', 'version': 1,
            'created_at': 1, 'updated_at': 1, 'parent_workbook_id': workbook_id,
            'workbook_items': [{'id': workbook_id, 'title': '测试账单'}], 'owner_type': 'user',
            'owner_key': str(USER['id']), 'sheet_key': str(sheet_id),
            'access': {'role': 'viewer' if read_only else 'manager', 'capabilities': capabilities},
            'document_json': {'columns': ['交易商品'], 'rows': [[f'账单测试数据 {sheet_id}']]},
        })


class CategoryFixture(Fixture):
    trade_no = ''

    async def bill_response(self, route, dataset, operation, payload):
        if dataset == 'demo' and operation == ('POST', 'dashboard-program'):
            def category(name, dimension, value, children=()):
                return dict(name=name, dimension=dimension, value=value, count=13, children=list(children))

            tree = [category('常规', 'standard_nature', -1250, [
                category('支出', 'standard_direction', 1250, [
                    category('餐饮', 'type', 1000, [category('测试商户', 'counterparty', 1000)]),
                    category('交通', 'type', 250),
                ]),
            ])]
            return await route.fulfill(json={
                'summary': SUMMARY, 'sources': [], 'expense_categories': [], 'income_categories': [],
                'category_tree': tree, 'monthly_trend': [],
            })
        if operation == ('POST', 'category-branch-records'):
            return await route.fulfill(json={'total': 13, 'items': [{
                'id': payload['offset'] + 1, 'create_time': '2024-03-01 10:00:00', 'source': '微信',
                'amount': 28.5, 'type': '餐饮', 'counterparty': '测试商户', 'product_name': '午餐',
                'remark': '测试备注', 'has_record_override': True, 'trade_no': self.trade_no,
            } | ({'standard_nature': '常规', 'manual_overrides': {'standard_nature': '常规'}} if self.trade_no else {})]})
        if operation == ('PUT', 'record-manual-overrides'):
            return await route.fulfill(json={**payload, 'updated': 1})
        if operation == ('PUT', 'category-branch-manual-overrides'):
            return await route.fulfill(json={'matched': 13, 'updated': 13, 'overrides': payload['overrides']})
        if operation == ('POST', 'record-overrides/clear'):
            return await route.fulfill(json={'requested': 1, 'cleared': 1, 'missing_trade_nos': []})
        return await super().bill_response(route, dataset, operation, payload)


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

    await page.locator('.freebill-sheet-tab-label').filter(has_text=re.compile('^账单明细$')).click(button='right')
    await page.get_by_role('button', name='设置表格', exact=True).click()
    settings = page.get_by_role('dialog', name='设置表格')
    await expect(settings).to_be_visible()
    await settings.get_by_role('button', name='取消', exact=True).click()
    await expect(settings).to_have_count(0)

    sheet_tabs = page.get_by_role('tablist', name='工作表标签')
    records = sheet_tabs.get_by_role('tab', name='账单明细')
    monthly = sheet_tabs.get_by_role('tab', name='月度汇总')
    await page.evaluate("window.firstFreebillGrid = document.querySelector('.freebill-sheet-workspace')")
    await records.press('ArrowDown')
    await expect(monthly).to_be_focused()
    await expect(monthly).to_have_attribute('aria-selected', 'true')
    await expect(page.get_by_text('账单测试数据 302').first).to_be_visible()
    await monthly.click(button='right')
    await page.get_by_role('button', name='设置表格', exact=True).click()
    await expect(settings).to_have_count(0)
    await expect(page.get_by_role('button', name='设置表格', exact=True)).to_have_count(0)
    await page.get_by_role('tabpanel', name='月度汇总').locator('.ht_master td').filter(has_text='账单测试数据 302').first.dblclick()
    await expect(page.locator('.handsontableInput:visible')).to_have_count(0)
    await page.evaluate("window.open = (url, target, options) => { window.freebillOpenedWorkbook = [url, target, options] }")
    await monthly.click(button='right')
    await page.get_by_role('button', name='打开完整工作簿', exact=True).click()
    assert await page.evaluate('window.freebillOpenedWorkbook') == ['/workbook/201?sheet=302', '_blank', 'noopener']
    await monthly.press('ArrowUp')
    await expect(records).to_have_attribute('aria-selected', 'true')
    await expect(page.get_by_text('账单测试数据 301').first).to_be_visible()
    assert await page.evaluate("window.firstFreebillGrid === document.querySelector('.freebill-sheet-workspace')")

    await page.set_viewport_size({'width': 390, 'height': 900})
    forward = page.get_by_role('button', name='向右滚动工作表标签')
    backward = page.get_by_role('button', name='向左滚动工作表标签')
    await forward.click()
    await expect(forward).to_be_disabled()
    await backward.click()
    await expect(backward).to_be_disabled()
    await page.set_viewport_size({'width': 1280, 'height': 900})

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


async def verify_program_editing(page, fixture):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_role('region', name='收支趋势').locator('canvas').first).to_be_visible(timeout=30000)

    def is_dashboard(request):
        return request.method == 'POST' and request.url.endswith('/freebill/dashboard-program?dataset=demo')

    backend = page.locator('.backend-program')
    await backend.get_by_role('combobox', name='规则字段').press('Enter')
    await page.get_by_role('option', name='来源', exact=True).click()
    value = backend.get_by_role('combobox', name='规则值')
    await backend.locator('.value-select').click()
    await value.fill('微')
    await page.get_by_role('option', name='微信', exact=True).click()
    await backend.get_by_role('button', name='新增规则').click()
    rows = backend.locator('.rule-row')
    await expect(rows).to_have_count(2)
    assert len([call for call in fixture.bills if call[1] == ('POST', 'dashboard-program')]) == 1
    handle = await rows.first.locator('.sortable-order-handle').bounding_box()
    destination = await rows.last.bounding_box()
    x, y = handle['x'] + handle['width'] / 2, handle['y'] + handle['height'] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, destination['y'] + destination['height'] - 2, steps=15)
    await page.mouse.up()
    await expect(rows.last.get_by_role('combobox', name='规则字段')).to_have_value('来源')
    async with page.expect_request(is_dashboard) as applied:
        await backend.get_by_role('button', name='执行', exact=True).click()
    rules = (await applied.value).post_data_json['program']['rules']
    assert [rule['matcher']['field'] for rule in rules] == ['create_time', 'source'], rules
    assert rules[1]['matcher']['op'] == 'eq' and rules[1]['matcher']['value'] == '微信', rules

    frontend = page.locator('.frontend-program')
    await frontend.get_by_placeholder('开始日期').click()
    calendar = page.get_by_role('dialog', name='选择日期范围')
    await expect(calendar).to_be_visible()
    await page.keyboard.press('Escape')
    await expect(calendar).to_have_count(0)
    await frontend.get_by_placeholder('开始日期').click()
    await calendar.get_by_role('button', name='2024-01-02', exact=True).click()
    async with page.expect_request(is_dashboard) as changed_date:
        await calendar.get_by_role('button', name='2024-02-05', exact=True).click()
    dates = (await changed_date.value).post_data_json['programs'][1]['rules'][0]['matcher']['values']
    assert dates == ['2024-01-02', '2024-02-05'], dates
    start_date = frontend.get_by_placeholder('开始日期')
    end_date = frontend.get_by_placeholder('结束日期')
    await start_date.click()
    await start_date.fill('2024-03-01')
    await end_date.fill('2024-03-31')
    async with page.expect_request(is_dashboard) as typed_date:
        await end_date.press('Enter')
    assert (await typed_date.value).post_data_json['programs'][1]['rules'][0]['matcher']['values'] == [
        '2024-03-01', '2024-03-31',
    ]
    await frontend.get_by_role('combobox', name='比较方式').press('Enter')
    async with page.expect_request(is_dashboard) as changed:
        await page.get_by_role('option', name='按年查看', exact=True).click()
    rule = (await changed.value).post_data_json['programs'][1]['rules'][0]
    assert rule['matcher']['op'] == 'year' and rule['matcher']['value'] == 2024, rule
    await expect(frontend.get_by_role('spinbutton', name='年份')).to_have_value('2024')
    async with page.expect_request(is_dashboard) as stepped:
        await frontend.get_by_role('spinbutton', name='年份').press('ArrowDown')
    assert (await stepped.value).post_data_json['programs'][1]['rules'][0]['matcher']['value'] == 2023

    sheet = page.locator('.sheet-view-program')
    await sheet.get_by_role('button', name='新增规则').click()
    await sheet.get_by_role('combobox', name='规则字段').press('Enter')
    await page.get_by_role('option', name='全文搜索', exact=True).click()
    keyword = sheet.get_by_placeholder('搜索对方、商品、备注、单号')
    await keyword.fill('账单测试数据')
    await sheet.get_by_role('button', name='清空', exact=True).click()
    await expect(sheet.locator('.rule-row')).to_have_count(0)
    assert not errors, errors


async def verify_mobile_filter_calendar(page, fixture):
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    frontend = page.locator('.frontend-program')
    start = frontend.get_by_placeholder('开始日期')
    await start.click(timeout=30000)
    calendar = page.get_by_role('dialog', name='选择日期范围')
    await expect(calendar).to_be_visible()
    assert await calendar.evaluate('node => node.getBoundingClientRect().right <= window.innerWidth')
    await calendar.get_by_role('button', name='2024-01-31', exact=True).click()
    await calendar.get_by_role('button', name='下个月', exact=True).click()
    await calendar.get_by_role('button', name='2024-02-02', exact=True).click()
    await expect(frontend.get_by_placeholder('开始日期')).to_have_value('2024-01-31')
    await expect(frontend.get_by_placeholder('结束日期')).to_have_value('2024-02-02')


async def verify_categories(page, fixture):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    panel = page.locator('.category-panel')
    branch = panel.locator('.category-track').filter(has_text='餐饮')
    expansion = panel.locator('.category-tree-row').filter(has_text='餐饮').locator('.category-toggle')
    await expect(branch).to_be_visible(timeout=30000)
    await expansion.click()
    child = panel.locator('.category-track').filter(has_text='测试商户')
    await expect(child).to_be_visible()
    await expansion.click()
    await expect(child).to_have_count(0)
    await expansion.click()
    await expect(child).to_be_visible()

    def is_detail(request):
        return request.method == 'POST' and request.url.endswith('/freebill/category-branch-records?dataset=demo')

    async with page.expect_request(is_detail) as selected:
        await branch.click()
    payload = (await selected.value).post_data_json
    assert payload['path'] == [{'dimension': 'standard_nature', 'value': '常规'},
                               {'dimension': 'standard_direction', 'value': '支出'},
                               {'dimension': 'type', 'value': '餐饮'}], payload
    assert (payload['limit'], payload['offset'], payload['sort_by'], payload['sort_order']) == (10, 0, 'amount', 'desc')
    detail = panel.locator('.category-detail-panel')
    await expect(detail.get_by_text('午餐', exact=True)).to_be_visible()
    await expect(detail.get_by_role('columnheader', name='分类', exact=True)).to_have_count(0)
    await expect(detail.get_by_role('columnheader', name='交易对方', exact=True)).to_be_visible()
    async with page.expect_request(is_detail) as sorted_request:
        await detail.get_by_role('button', name='来源', exact=True).click()
    payload = (await sorted_request.value).post_data_json
    assert (payload['sort_by'], payload['sort_order'], payload['offset']) == ('source', 'asc', 0)
    await expect(detail.get_by_role('columnheader', name=re.compile('^来源'))).to_have_attribute('aria-sort', 'ascending')
    async with page.expect_request(is_detail) as paged:
        await detail.get_by_role('button', name='下一页').click()
    assert (await paged.value).post_data_json['offset'] == 10
    await expect(detail.get_by_role('button', name='当前页 2，共 2 页')).to_be_visible()

    batch = page.get_by_role('dialog', name='批量修改分支明细')
    async with page.expect_request(is_detail) as batch_lookup:
        await branch.click(button='right')
    assert (await batch_lookup.value).post_data_json['limit'] == 2
    await expect(batch).to_be_visible()
    await batch.get_by_role('button', name='取消', exact=True).click()
    await expect(batch).to_be_hidden()

    record = detail.locator('.category-detail-row')
    await record.scroll_into_view_if_needed()
    box = await record.bounding_box()
    session = await page.context.new_cdp_session(page)
    await session.send('Input.dispatchTouchEvent', {
        'type': 'touchStart', 'touchPoints': [{'x': box['x'] + 8, 'y': box['y'] + box['height'] / 2}],
    })
    edit = page.get_by_role('dialog', name='人工修改账单明细')
    try:
        await expect(edit).to_be_visible()
    finally:
        await session.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
        await session.detach()
    await edit.get_by_role('button', name='取消', exact=True).click()
    await detail.get_by_title('关闭明细').click()
    await expect(detail).to_have_count(0)
    assert not errors, errors


async def verify_record_editing(page, fixture):
    fixture.trade_no = 'fixture-trade-1'
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    branch = page.locator('.category-track').filter(has_text='餐饮')
    await expect(branch).to_be_visible(timeout=30000)
    await branch.click(button='right')
    batch = page.get_by_role('dialog', name='批量修改分支明细')
    batch_save = batch.get_by_role('button', name='批量保存')
    scroll = batch.locator('.freebill-dialog-body')
    await expect(scroll).to_be_visible()
    assert await scroll.evaluate("""node =>
        parseFloat(node.style.getPropertyValue('--scroll-tail')) === node.clientHeight * .2
    """)
    amount = batch.get_by_role('spinbutton', name='金额', exact=True)
    await expect(amount).to_be_disabled()
    await batch.get_by_role('checkbox', name='修改金额', exact=True).check()
    await batch_save.click()
    await expect(batch.get_by_text('请选择至少一个要批量修改的字段')).to_be_visible()
    assert not any(operation[0] == 'PUT' for _, operation, _ in fixture.bills)
    await batch.get_by_role('checkbox', name='修改备注', exact=True).check()
    await batch.get_by_role('textbox', name='备注', exact=True).fill('批量备注')
    await batch_save.click()
    await expect(batch).to_be_hidden()
    batch_calls = [(dataset, data) for dataset, operation, data in fixture.bills
                   if operation == ('PUT', 'category-branch-manual-overrides')]
    assert len(batch_calls) == 1 and batch_calls[0][0] == 'demo', batch_calls
    payload = batch_calls[0][1]
    assert payload['overrides'] == {'remark': '批量备注'}, payload
    assert payload['path'][-1] == {'dimension': 'type', 'value': '餐饮'}
    assert len(payload['programs']) == 2 and payload['programs'][0] == payload['program']

    await branch.click()
    record = page.locator('.category-detail-row')
    edit = page.get_by_role('dialog', name='人工修改账单明细')
    await record.click(button='right', position={'x': 8, 'y': 10})
    await expect(edit.get_by_text(fixture.trade_no)).to_be_visible()
    amount = edit.get_by_role('spinbutton', name='金额', exact=True)
    await expect(amount).to_have_value('28.50')
    await amount.fill('1.25')
    await amount.press('ArrowUp')
    await expect(amount).to_have_value('2.25')
    await amount.fill('29.995')
    await edit.get_by_role('textbox', name='备注', exact=True).click()
    await expect(amount).to_have_value('30.00')
    await edit.get_by_role('combobox', name='收支').select_option('支出')
    await edit.get_by_role('button', name='保存', exact=True).click()
    await expect(edit).to_be_hidden()
    assert [(dataset, data) for dataset, operation, data in fixture.bills
            if operation == ('PUT', 'record-manual-overrides')] == [('demo', {
                'trade_no': fixture.trade_no, 'overrides': {'standard_nature': '常规', 'standard_direction': '支出', 'amount': 30},
            })]
    await branch.click()
    await record.click(button='right', position={'x': 8, 'y': 10})
    await edit.get_by_role('button', name='清除人工修改').click()
    await expect(edit).to_be_hidden()
    assert [(dataset, data) for dataset, operation, data in fixture.bills
            if operation == ('POST', 'record-overrides/clear')] == [('demo', {'trade_nos': [fixture.trade_no]})]
    assert not errors and not fixture.unexpected, (errors, fixture.unexpected)


class ImportFixture(Fixture):
    async def bill_response(self, route, dataset, operation, payload):
        if operation[0] == 'POST' and operation[1].startswith('import/'):
            source = operation[1].removeprefix('import/')
            if source == 'ccb' and sum(op == operation for _, op, _ in self.bills) == 1:
                return await route.fulfill(status=422, json={'detail': '测试账单格式错误'})
            return await route.fulfill(json={
                'inserted': 2, 'updated': 1, 'skipped': 3, 'error_count': 0, 'results': [],
            })
        if operation == ('POST', 'sources/wechat-local/sync') and dataset == 'personal':
            return await route.fulfill(json={
                'inserted': 4, 'skipped': 2, 'payment': {'parsed': 3}, 'chat_transfer': {'parsed': 1},
            })
        return await super().bill_response(route, dataset, operation, payload)


async def verify_toolbar(page, fixture):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_role('button', name='打开星云表格')).to_be_enabled(timeout=30000)
    await expect(page.get_by_role('button', name='本机微信', exact=True)).to_have_count(0)
    for title, expected in [('核心概念', '导入与去重'), ('数据层级', '规范导入层')]:
        trigger = page.get_by_role('button', name=title, exact=True)
        await trigger.click()
        dialog = page.get_by_role('dialog', name='Freebill ' + title)
        await expect(dialog.get_by_text(expected, exact=True)).to_be_visible()
        assert await dialog.evaluate('node => node.getBoundingClientRect().right <= window.innerWidth')
        await page.keyboard.press('Escape')
        await expect(dialog).to_be_hidden()
        await expect(trigger).to_be_focused()
    await page.get_by_label('Freebill 简介').focus()
    await expect(page.get_by_role('tooltip')).to_contain_text('本地 SQLite')

    async def upload(label, names):
        files = [{'name': name, 'mimeType': 'application/octet-stream', 'buffer': name.encode()} for name in names]
        async with page.expect_file_chooser() as chooser:
            await page.get_by_role('button', name=label, exact=True).click()
        picked = await chooser.value
        assert picked.is_multiple()
        await picked.set_files(files)

    await upload('支付宝 CSV', ['alipay-a.csv', 'alipay-b.csv'])
    await expect(page.get_by_text('支付宝 CSV导入完成：新增 2 条，更新 1 条，跳过 3 条', exact=True)).to_be_visible()
    await upload('微信 Excel', ['wechat.xlsx'])
    await expect(page.get_by_text('微信 Excel导入完成：新增 2 条，更新 1 条，跳过 3 条', exact=True)).to_be_visible()
    await upload('建行 Excel', ['ccb.xlsx'])
    await expect(page.get_by_text('测试账单格式错误', exact=True)).to_be_visible()
    await upload('建行 Excel', ['ccb.xlsx'])
    await expect(page.get_by_text('建行 Excel导入完成：新增 2 条，更新 1 条，跳过 3 条', exact=True)).to_be_visible()
    assert [(dataset, op[1], payload) for dataset, op, payload in fixture.bills if op[1].startswith('import/')] == [
        ('demo', 'import/alipay', [('files', 'alipay-a.csv', b'alipay-a.csv'), ('files', 'alipay-b.csv', b'alipay-b.csv')]),
        ('demo', 'import/wechat', [('files', 'wechat.xlsx', b'wechat.xlsx')]),
        ('demo', 'import/ccb', [('files', 'ccb.xlsx', b'ccb.xlsx')]),
        ('demo', 'import/ccb', [('files', 'ccb.xlsx', b'ccb.xlsx')]),
    ]
    await page.get_by_role('tab', name='个人真实数据').click()
    await expect(page.get_by_role('button', name='重置官方示例')).to_have_count(0)
    await page.get_by_role('button', name='本机微信', exact=True).click()
    await expect(page.get_by_text('本机微信增量同步完成：新增 4 条，支付 3 条，聊天转账 1 条，已存在 2 条')).to_be_visible()
    assert [(dataset, payload) for dataset, op, payload in fixture.bills if op == ('POST', 'sources/wechat-local/sync')] == [
        ('personal', {}),
    ]
    assert not errors and not fixture.unexpected, (errors, fixture.unexpected)


class InterpretRulesFixture(Fixture):
    def __init__(self, context):
        super().__init__(context)
        self.settings = {'signed_category_values': True, 'built_in_rules': {'regular-expense': True}}
        self.rules = [
            {'id': 1, 'name': '出行', 'enabled': True,
             'matcher': {'kind': 'field', 'field': 'type', 'op': 'eq', 'value': '交通'},
             'set_direction': '支出', 'set_nature': '常规', 'match_count': 13},
            {'id': 2, 'name': '借款', 'enabled': False,
             'matcher': {'kind': 'full_text_contains', 'value': '借款'}, 'set_nature': '借贷', 'match_count': 5},
        ]

    async def bill_response(self, route, dataset, operation, payload):
        if operation == ('GET', 'interpret-rules') and sum(op == operation for _, op, _ in self.bills) == 1:
            return await route.fulfill(status=503, json={'detail': '测试规则暂时无法读取'})
        if operation == ('PUT', 'interpret-rules'):
            self.settings = payload['settings']
            self.rules = payload['rules']
        if operation[1] == 'interpret-rules':
            return await route.fulfill(json={
                'settings': self.settings, 'rules': self.rules, 'built_in_rules': [{
                    'key': 'regular-expense', 'name': '常规支出', 'matcher_text': '原始收支为支出',
                    'result_text': '类型=常规，收支=支出', 'enabled': self.settings['built_in_rules']['regular-expense'],
                }],
            })
        if operation == ('POST', 'interpret-rules/recompute'):
            return await route.fulfill(json={'updated': 13, 'rules': [{**rule, 'match_count': 13} for rule in self.rules]})
        return await super().bill_response(route, dataset, operation, payload)


async def verify_interpret_rules(page, fixture):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await fixture.attach(page)
    await page.goto(BASE + PATH, wait_until='commit')
    trigger = page.get_by_role('button', name='解释规则', exact=True)
    await trigger.click(timeout=30000)
    dialog = page.get_by_role('dialog', name='Freebill 解释规则')
    await expect(dialog.get_by_role('alert')).to_have_text('测试规则暂时无法读取')
    await expect(dialog.get_by_role('button', name='保存', exact=True)).to_be_disabled()
    await dialog.get_by_role('button', name='重试').click()
    rows = dialog.locator('.interpret-rule-row')
    await expect(rows).to_have_count(2)
    assert await dialog.evaluate('node => node.getBoundingClientRect().right <= window.innerWidth')
    await dialog.get_by_role('checkbox', name='支出按负值参与分类树净值汇总').uncheck()
    await dialog.get_by_role('checkbox', name='常规支出').uncheck()

    await rows.nth(1).get_by_role('button', name=re.compile('^拖拽调整顺序')).press('ArrowUp')
    await expect(rows.first.get_by_role('textbox', name='规则名')).to_have_value('借款')
    await rows.first.get_by_role('button', name='删除规则').click()
    await dialog.get_by_role('button', name='+ 添加').click()
    new_rule = rows.last
    await new_rule.get_by_role('textbox', name='规则名').fill(' 大额退款 ')
    await new_rule.get_by_role('combobox', name='匹配方式').select_option('all')
    await expect(new_rule.get_by_text('直接匹配')).to_be_visible()
    await new_rule.get_by_role('combobox', name='匹配方式').select_option('full_text_contains')
    await new_rule.get_by_role('textbox', name='全文包含').fill('退款')
    await new_rule.get_by_role('combobox', name='匹配方式').select_option('field')
    await new_rule.get_by_role('combobox', name='字段', exact=True).select_option('amount')
    await expect(new_rule.get_by_role('combobox', name='运算符')).to_have_value('gte')
    await new_rule.get_by_role('spinbutton', name='匹配值').fill('-12.5')
    await new_rule.get_by_role('combobox', name='收支').select_option('收入')
    await new_rule.get_by_role('combobox', name='类型').select_option('常规')
    await new_rule.get_by_role('combobox', name='类型').select_option('')
    await new_rule.get_by_role('button', name=re.compile('^拖拽调整顺序')).press('ArrowUp')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(dialog.get_by_role('status')).to_have_text('解释规则已保存')
    assert not any(op == ('POST', 'interpret-rules/recompute') for _, op, _ in fixture.bills)
    saved = [(dataset, payload) for dataset, op, payload in fixture.bills if op == ('PUT', 'interpret-rules')]
    assert len(saved) == 1 and saved[0][0] == 'demo', saved
    payload = saved[0][1]
    assert payload['settings'] == {'signed_category_values': False, 'built_in_rules': {'regular-expense': False}}
    assert [(row['name'], row['order_index']) for row in payload['rules']] == [('大额退款', 0), ('出行', 1)]
    assert payload['rules'][0]['matcher'] == {
        'kind': 'field', 'field': 'amount', 'op': 'gte', 'value': -12.5, 'values': [], 'ignore_case': True,
    }
    assert payload['rules'][0]['set_nature'] is None
    assert payload['rules'][0]['set_direction'] == '收入'

    before_apply = len(fixture.bills)
    await dialog.get_by_role('button', name='应用并重算').click()
    await expect(dialog.get_by_role('status')).to_have_text('解释规则已应用，更新 13 条')
    applied = fixture.bills[before_apply:]
    assert applied[:2] == [('demo', ('PUT', 'interpret-rules'), payload),
                           ('demo', ('POST', 'interpret-rules/recompute'), {})], applied
    assert ('POST', 'sheet-workbook/refresh') in [op for _, op, _ in applied], applied
    await expect(rows.first.get_by_text('13 条', exact=True)).to_be_visible()
    await page.keyboard.press('Escape')
    await expect(dialog).to_be_hidden()
    await expect(trigger).to_be_focused()

    await page.get_by_role('tab', name='个人真实数据').click()
    await trigger.click()
    await expect(rows).to_have_count(2)
    assert [dataset for dataset, op, _ in fixture.bills if op == ('GET', 'interpret-rules')] == ['demo', 'demo', 'personal']
    assert not errors and not fixture.unexpected, (errors, fixture.unexpected)


class PendingWorkspaceFixture(Fixture):
    def __init__(self, context):
        super().__init__(context)
        self.hold = ''
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def bill_response(self, route, dataset, operation, payload):
        if dataset == self.hold and operation == ('POST', 'dashboard-program'):
            self.started.set()
            await self.release.wait()
            return
        return await super().bill_response(route, dataset, operation, payload)


async def verify_workspace_lifetime(page, fixture):
    await fixture.attach(page)
    await page.goto(BASE + '/notes/freebill#trend', wait_until='commit')
    await expect(page.get_by_text('fixture-demo.sqlite', exact=True)).to_be_visible(timeout=30000)
    await expect(page.get_by_role('button', name='刷新', exact=True)).to_be_enabled()

    def is_old_dashboard(request):
        return request.method == 'POST' and request.url.endswith(f'/freebill/dashboard-program?dataset={fixture.hold}')

    try:
        fixture.hold = 'demo'
        await page.get_by_role('button', name='刷新', exact=True).click()
        await asyncio.wait_for(fixture.started.wait(), 10)
        async with page.expect_event('requestfailed', predicate=is_old_dashboard):
            await page.get_by_role('tab', name='个人真实数据').click()
        fixture.release.set()
        await expect(page.get_by_text('fixture-personal.sqlite', exact=True)).to_be_visible()
        await expect(page.get_by_text('fixture-demo.sqlite', exact=True)).to_have_count(0)
        await expect(page.get_by_role('button', name='刷新', exact=True)).to_be_enabled()

        fixture.hold = 'personal'
        fixture.started.clear()
        fixture.release.clear()
        await page.get_by_role('button', name='刷新', exact=True).click()
        await asyncio.wait_for(fixture.started.wait(), 10)
        await page.get_by_role('button', name=f'账号：{USER["username"]}').click()
        async with page.expect_event('requestfailed', predicate=is_old_dashboard):
            await page.get_by_role('menuitem', name='退出登录').click()
        await expect(page.locator('.freebill-page')).to_have_count(0)
        await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
    finally:
        fixture.release.set()


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        context = json.load(response)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            await verify(await browser.new_page(viewport={'width': 1280, 'height': 900}), Fixture(context))
            await verify_program_editing(await browser.new_page(viewport={'width': 1280, 'height': 900}), Fixture(context))
            await verify_mobile_filter_calendar(await browser.new_page(viewport={'width': 390, 'height': 700}), Fixture(context))
            await verify_categories(await browser.new_page(viewport={'width': 1280, 'height': 900}, has_touch=True),
                                    CategoryFixture(context))
            await verify_record_editing(await browser.new_page(viewport={'width': 390, 'height': 700}), CategoryFixture(context))
            await verify_toolbar(await browser.new_page(viewport={'width': 390, 'height': 900}), ImportFixture(context))
            await verify_interpret_rules(await browser.new_page(viewport={'width': 390, 'height': 700}), InterpretRulesFixture(context))
            await verify_workspace_lifetime(await browser.new_page(viewport={'width': 1280, 'height': 900}), PendingWorkspaceFixture(context))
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
    print(f'{BASE} Freebill datasets, imports, guides, trend, workbook, filters, interpretation rules, category details, overrides, reset, request cancellation and permission gate passed')


if __name__ == '__main__':
    asyncio.run(main())
