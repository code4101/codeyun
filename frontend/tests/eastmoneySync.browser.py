"""Exercise the sync route with fixture trades, quotes and workbook data."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/notes/eastmoney/sync'
API = '/api/eastmoney/'


class SyncFixture:
    def __init__(self, context):
        self.context = context
        self.calls = []
        self.sheet_reads = []
        self.sheet_writes = []
        self.updated_sheets = {}
        self.release_workbook = asyncio.Event()

    async def attach(self, page, allowed=True):
        context = self.context
        items = dict(context['flat_items'])
        for key, enabled in [('note-tools', True), ('notes.eastmoney', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        user = {'id': 14, 'username': 'sync-fixture', 'is_superuser': False}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 14}
        origin = json.dumps(f"{urlsplit(BASE).scheme}://{urlsplit(BASE).netloc}")
        await page.add_init_script(
            f"if (window === window.top && location.origin === {origin}) localStorage.setItem('token', 'sync-fixture')"
        )
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route_web_socket('**/api/note-sheets/ws/resources/sheet/*', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'flat_items': items, 'subject': subject}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 14}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route(re.compile(re.escape(BASE + API) + r'.*'), self.respond)
        await page.route(re.compile(re.escape(BASE + '/api/note-sheets/') + r'.*'), self.respond_sheet)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path.removeprefix(API)
        self.calls.append((request.method, path))
        if (request.method, path) == ('POST', 'sheet-workbook/refresh'):
            await self.release_workbook.wait()
            return await route.fulfill(json={
                'workbook': {'id': 201, 'title': '测试同步工作簿', 'updated_at': 1700000000},
                'sheets': [
                    {'key': 'local-history', 'title': '成交明细', 'sheet_id': 301, 'row_count': 1, 'updated_at': 1700000000},
                    {'key': 'operation-history', 'title': '操作明细', 'sheet_id': 302, 'row_count': 1, 'updated_at': 1700000000},
                    {'key': 'positions', 'title': '只读持仓', 'sheet_id': 303, 'row_count': 1, 'updated_at': 1700000000},
                ],
                'refreshed_at': 1700000000,
            })
        buy = {'id': 'buy', 'direction': '买入', 'trade_date': '2025-08-04', 'trade_time': '09:35',
               'market': 'SZ', 'security_code': '159278', 'security_name': '模拟 ETF',
               'quantity_value': 100, 'price_value': 10, 'fee_value': 1}
        sell = {**buy, 'id': 'sell', 'direction': '卖出', 'trade_date': '2025-08-05',
                'quantity_value': 40, 'price_value': 12, 'fee_value': 2}
        next_buy = {**buy, 'id': 'second', 'security_code': '000001', 'security_name': '另一个标的',
                    'quantity_value': 200}
        responses = {
            ('GET', 'asset-snapshot/latest'): {'item': None},
            ('GET', 'trade-records'): {'items': [buy, sell, next_buy], 'total': 3},
            ('GET', 'positions/latest'): {'items': []},
            ('GET', 'market-quotes/latest'): {'items': []},
            ('POST', 'market-quotes/refresh'): {'items': []},
            ('POST', 'sync'): {'status': 'success', 'inserted_count': 2, 'updated_count': 1},
            ('POST', 'trade-account/open'): {'login_required': True, 'login_duration_preset': True},
            ('POST', 'trade-detail/import/ocr'): {'created': True, 'record': {'security_code': '159278', 'trade_date': '2025-08-04'}},
        }
        payload = responses.get((request.method, path))
        if payload is None:
            return await route.fulfill(status=400, json={'detail': 'Unexpected fixture request'})
        return await route.fulfill(json=payload)

    async def respond_sheet(self, route):
        request = route.request
        path = urlsplit(request.url).path
        match = re.fullmatch(r'/api/note-sheets/sheets/(301|302|303)(/query)?', path)
        if not match or (request.method, match[2]) not in {('GET', None), ('PUT', None), ('POST', '/query')}:
            return await route.fulfill(status=400, json={'detail': 'Unexpected fixture request'})
        sheet_id = int(match[1])
        capabilities = {f'can_{key}': True for key in ('read', 'use_local_view', 'edit_data', 'edit_config', 'run_sheet_actions', 'manage_access')}
        if sheet_id == 303:
            capabilities.update(can_edit_data=False, can_edit_config=False, can_run_sheet_actions=False, can_manage_access=False)
        if request.method == 'PUT':
            self.sheet_writes.append((sheet_id, request.post_data_json))
            if not capabilities['can_edit_config']:
                return await route.fulfill(status=403, json={'detail': 'Read-only fixture sheet'})
            self.updated_sheets[sheet_id] = request.post_data_json['document_json']
        else:
            self.sheet_reads.append(sheet_id)
        return await route.fulfill(json={
            'id': sheet_id, 'title': '测试工作表', 'engine': 'handsontable', 'scope': 'test',
            'version': 2 if sheet_id in self.updated_sheets else 1,
            'created_at': 1700000000, 'updated_at': 1700000000, 'parent_workbook_id': 201,
            'workbook_items': [{'id': 201, 'title': '测试同步工作簿'}],
            'owner_type': 'user', 'owner_key': '14', 'sheet_key': str(sheet_id),
            'access': {'role': 'viewer' if sheet_id == 303 else 'manager', 'capabilities': capabilities},
            'document_json': self.updated_sheets.get(sheet_id, {
                'columns': ['标的', '金额'], 'rows': [['测试表格单元格', '=20+2']],
            }),
        })


async def verify(page, fixture):
    errors = []
    scripts = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('request', lambda request: scripts.append(request.url) if request.resource_type == 'script' else None)
    await page.goto(BASE + PAGE, wait_until='commit')
    chart = page.get_by_label('模拟 ETF 批次剖面').locator('canvas').first
    stats = page.locator('.batch-profile-stats')
    try:
        await expect(chart).to_be_visible(timeout=15000)
    except AssertionError as error:
        raise AssertionError(f'Batch chart canvas missing. Page errors: {errors}') from error
    await expect(stats.get_by_text('100', exact=True)).to_be_visible()
    await expect(stats.get_by_text('60', exact=True)).to_be_visible()
    await expect(stats.get_by_text('40', exact=True)).to_be_visible()
    await expect(stats.get_by_text('78.00', exact=True)).to_be_visible()

    async def select_lot():
        box = await chart.bounding_box()
        assert box is not None
        await chart.click(position={'x': 54 + (box['width'] - 66) * 0.25, 'y': box['height'] * 0.7})
        await expect(page.get_by_text('持仓批次', exact=True)).to_be_visible()

    await select_lot()
    await page.get_by_role('button', name='清空批次详情').click()
    await expect(page.get_by_text('点击图中柱段查看详情')).to_be_visible()

    await select_lot()
    await page.locator('.batch-security-select').click()
    await page.get_by_text('SZ.000001 另一个标的', exact=True).click()
    await expect(page.get_by_label('另一个标的 批次剖面').locator('canvas').first).to_be_visible()
    await expect(page.get_by_role('button', name='清空批次详情')).to_have_count(0)
    assert not any(re.search(r'/(?:startMainApp|mountLegacyApp|mountSyncSheet|NoteSheetWorkspace)[-./]', script) for script in scripts)
    assert not fixture.sheet_reads
    fixture.release_workbook.set()
    await expect(page.get_by_text('测试表格单元格', exact=True).first).to_be_visible(timeout=25000)
    assert set(fixture.sheet_reads) == {301}

    operation = page.get_by_role('tab', name='操作明细')
    settings = page.get_by_role('dialog', name='设置表格')

    async def open_operation_settings():
        await operation.click(button='right')
        await page.get_by_role('menuitem', name='设置表格').click()
        await expect(operation).to_have_attribute('aria-selected', 'true')
        await expect(settings).to_be_visible(timeout=25000)

    await open_operation_settings()
    await expect(page.locator('dialog.note-sheet-settings-dialog[open]')).to_be_visible()
    await settings.get_by_label('行标', exact=True).select_option('none')
    await expect(settings.get_by_label('行号起点')).to_have_count(0)
    await page.keyboard.press('Escape')
    await expect(settings).to_have_count(0)
    assert not fixture.sheet_writes

    await open_operation_settings()
    await expect(settings.get_by_label('行标', exact=True)).to_have_value('global')
    await settings.get_by_label('列标', exact=True).select_option('numbers')
    await settings.get_by_role('button', name='全部开启').click()
    await expect(settings.get_by_label('已开启字段筛选的数量')).to_have_text('2/2')
    await settings.get_by_label('启用分页').check()
    await settings.get_by_label('每页条目').fill('25')
    async with page.expect_response(lambda response: response.request.method == 'PUT' and
                                    urlsplit(response.url).path == '/api/note-sheets/sheets/302') as saved:
        await settings.get_by_role('button', name='保存').click()
    assert (await saved.value).ok
    await expect(settings).to_have_count(0)
    document = fixture.updated_sheets[302]
    assert document['view_settings']['column_marker_style'] == 'numbers'
    assert document['view_settings']['pagination'] == {'enabled': True, 'page_size': 25}
    assert all(document['column_configs'][column]['filter_enabled'] for column in ('标的', '金额'))
    assert document['rows'] == [['测试表格单元格', '=20+2']]
    await expect(page.get_by_role('tabpanel', name='操作明细').get_by_text('22', exact=True).first).to_be_visible()
    assert set(fixture.sheet_reads) == {301, 302}
    readonly = page.get_by_role('tab', name='持仓', exact=True)
    await readonly.click(button='right')
    await page.get_by_role('menuitem', name='设置表格').click()
    await expect(readonly).to_have_attribute('aria-selected', 'true')
    await expect(page.get_by_text('只读权限不能执行此操作')).to_be_visible(timeout=25000)
    await expect(page.get_by_role('dialog', name='设置表格')).to_have_count(0)
    assert [sheet_id for sheet_id, _ in fixture.sheet_writes] == [302]
    await page.get_by_role('button', name='登录页', exact=True).click()
    await expect(page.get_by_text('在线时间已选 3 小时', exact=False)).to_be_visible()
    await page.get_by_role('button', name='同步到本地库').click()
    await expect(page.get_by_text('同步完成：新增 2 条，更新 1 条')).to_be_visible()
    await page.get_by_role('button', name='粘贴截图导入').click()
    await page.evaluate("""() => {
        const data = new DataTransfer();
        data.items.add(new File(['fixture'], 'trade.png', {type: 'image/png'}));
        window.dispatchEvent(new ClipboardEvent('paste', {clipboardData: data, cancelable: true}));
    }""")
    await expect(page.get_by_text('已新增 159278 2025-08-04，可继续粘贴')).to_be_visible()
    await expect(page.get_by_role('tab', name='成交明细')).to_have_attribute('aria-selected', 'true')
    assert not errors, errors


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850}, reduced_motion='reduce')
            response = await page.request.get(backend + '/api/access/context')
            assert response.ok
            context = await response.json()
            fixture = SyncFixture(context)
            await fixture.attach(page)
            await verify(page, fixture)
            await page.close()

            denied = await browser.new_page()
            restricted = SyncFixture(context)
            await restricted.attach(denied, allowed=False)
            await denied.goto(BASE + PAGE, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not restricted.calls
            assert not restricted.sheet_reads
        finally:
            await browser.close()
    print('Sync chart, lazy sheet editor, React settings, formula, sync and access passed')


if __name__ == '__main__':
    asyncio.run(main())
