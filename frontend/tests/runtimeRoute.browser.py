"""Exercise runtime navigation and the operation boundary with a mock fleet."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect

BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
OPERATIONS = re.compile(r'/mountRuntimeOperations(?:-[^.]+)?\.(?:tsx|js)(?:\?|$)')


def device(entry):
    return {'id': entry, 'device_id': f'host-{entry}', 'name': f'测试设备 {entry}', 'mode': 'remote'}


def snapshot(entry):
    item = {
        'id': f'command:{entry}', 'key': entry, 'kind': 'service', 'source': 'command',
        'title': f'测试服务 {entry}', 'command': 'fixture-command', 'active': True,
        'status': {'running': True}, 'raw': {}, 'actions': ['stop', 'logs'],
    }
    return {
        'device_id': f'host-{entry}', 'device': {}, 'items': [item, {
            'id': 'builtin:manual', 'key': 'manual', 'kind': 'job', 'source': 'builtin',
            'title': '手动作业', 'enabled': True, 'status': {}, 'raw': {}, 'actions': ['trigger'],
        }], 'groups': [], 'runner_running': True,
        'next_wake_at': None, 'queue': {'running': None, 'pending': [{'id': 'queued', 'name': f'测试队列 {entry}'}], 'recent': []},
    }


class Fleet:
    def __init__(self, context, *, allowed=True):
        self.context = context
        self.allowed = allowed
        self.requests = []
        self.operations = []
        self.legacy = []
        self.mutations = []
        self.payloads = {}
        self.service_order = []
        self.delayed_entry = ''
        self.status_started = asyncio.Event()
        self.resume_status = asyncio.Event()

    async def install(self, page):
        await page.add_init_script("localStorage.setItem('token', 'runtime-route-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket('**/api/**', lambda _: None)
        page.on('request', lambda request: self.operations.append(request.url) if OPERATIONS.search(request.url) else None)
        page.on('request', lambda request: self.legacy.append(request.url)
                if urlsplit(request.url).path.endswith(('.js', '.mjs'))
                and re.search(r'/(?:vue(?:-runtime|-router)?|pinia|element-plus)(?:[./_-])', request.url) else None)

    async def respond(self, route):
        path = urlsplit(route.request.url).path
        if path == '/api/access/context':
            flat = dict(self.context['flat_items'])
            for key in ('cluster-tools', 'cluster.tasks'):
                flat[key] = {**flat[key], 'effective_value': self.allowed, 'visible': self.allowed}
            subject = {**self.context['subject'], 'kind': 'user', 'is_authenticated': True, 'user_id': 7}
            return await route.fulfill(json={**self.context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': self.context['navigation_revision'], 'user_id': 7})
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 7, 'username': 'runtime-fixture', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        self.requests.append(path)
        if path == '/api/devices/':
            return await route.fulfill(json=[device('alpha'), device('beta')])
        if path.endswith('/runtime/status'):
            entry = path.split('/')[3]
            if entry == 'alpha' and self.service_order:
                status = snapshot(entry)
                template = status['items'][0]
                status['items'] = [{**template, 'id': f'command:{key}', 'key': key, 'title': f'排序服务 {key}'}
                                   for key in self.service_order]
                return await route.fulfill(json=status)
            if entry != self.delayed_entry:
                return await route.fulfill(json=snapshot(entry))
            self.status_started.set()
            await self.resume_status.wait()
            try:
                return await route.fulfill(json=snapshot(entry))
            except Error:
                if not route.request.failure:
                    raise
                return
        if path.endswith('/runtime/system-metrics'):
            return await route.fulfill(json={'samples': [], 'latest': None})
        if path == '/api/device-entries/alpha/task/alpha/stop':
            assert route.request.method == 'POST'
            assert route.request.headers['authorization'] == 'Bearer runtime-route-fixture'
            self.mutations.append(path)
            return await route.fulfill(status=403, json={'detail': '模拟操作权限不足'})
        if path == '/api/device-entries/beta/runtime/jobs/manual/trigger':
            assert route.request.method == 'POST'
            assert route.request.headers['authorization'] == 'Bearer runtime-route-fixture'
            self.mutations.append(path)
            return await route.fulfill(json={'ok': True})
        if path == '/api/devices/alpha/token':
            assert route.request.method == 'GET'
            assert route.request.headers['authorization'] == 'Bearer runtime-route-fixture'
            return await route.fulfill(json={'token': 'runtime-test-token'})
        if path == '/api/device-entries/alpha/task/reorder':
            assert route.request.method == 'POST'
            assert route.request.headers['authorization'] == 'Bearer runtime-route-fixture'
            self.service_order = route.request.post_data_json
            self.payloads[path] = self.service_order
            return await route.fulfill(json={'ok': True})
        if path == '/api/device-entries/alpha/runtime/jobs/catalog':
            return await route.fulfill(json={'items': [{
                'key': 'fixture-job', 'title': '样例作业', 'category': '测试', 'description': '作业说明',
                'schedule_label': '手动触发', 'added': any(p.endswith('/fixture-job/add') for p in self.mutations),
            }]})
        if path in (
            '/api/devices/alpha',
            '/api/device-entries/alpha/task/create',
            '/api/device-entries/alpha/runtime/jobs/fixture-job/add',
        ):
            assert route.request.headers['authorization'] == 'Bearer runtime-route-fixture'
            self.mutations.append(path)
            self.payloads[path] = route.request.post_data_json
            if path == '/api/devices/alpha':
                assert route.request.method == 'DELETE'
                return await route.fulfill(status=403, json={'detail': '模拟拒绝移除设备'})
            assert route.request.method == 'POST'
            return await route.fulfill(json={'ok': True})
        return await route.fulfill(status=404, json={'detail': '未模拟的接口'})


async def check_management(page, fleet):
    operations = page.get_by_role('region', name='设备与任务操作')
    for button, size in (
        (page.get_by_role('button', name='添加设备', exact=True), 14),
        (operations.get_by_role('button', name='移除设备', exact=True), 12),
        (operations.get_by_role('button', name='配置', exact=True), 12),
        (operations.get_by_role('button', name='新建服务', exact=True), 12),
    ):
        await expect(button).to_be_visible()
        icon = button.locator('svg')
        assert await icon.evaluate('e => e.getBoundingClientRect().width') == size
    status_icon = page.get_by_title('点击停止').locator('svg')
    assert await status_icon.evaluate('e => e.getBoundingClientRect().width') == 14
    await page.get_by_role('button', name='添加设备', exact=True).click()
    device_dialog = page.get_by_role('dialog', name='设备管理', exact=True)
    await expect(device_dialog).to_be_visible()
    await device_dialog.get_by_role('button', name='关闭', exact=True).click()
    await expect(device_dialog).to_have_count(0)
    await operations.get_by_role('button', name='配置', exact=True).click()
    token_field = operations.get_by_role('textbox', name='Token', exact=True)
    await expect(token_field).to_have_value('••••••••••••••••')
    assert '/api/devices/alpha/token' not in fleet.requests
    await operations.get_by_role('button', name='读取并显示 Token').click()
    await expect(token_field).to_have_value('runtime-test-token')
    await operations.get_by_role('button', name='隐藏 Token').click()
    await expect(token_field).to_have_value('••••••••••••••••')
    assert 'runtime-test-token' not in await page.evaluate('JSON.stringify(localStorage)')
    await operations.get_by_role('button', name='取消', exact=True).click()
    await expect(token_field).to_have_count(0)

    await operations.get_by_role('button', name='新建服务', exact=True).click()
    task = page.get_by_role('dialog', name='新建服务', exact=True)
    await task.get_by_role('button', name='创建', exact=True).click()
    await expect(task.get_by_text('名称和命令必填', exact=True)).to_be_visible()
    await task.get_by_role('textbox', name='名称', exact=True).fill('模拟新服务')
    await task.get_by_role('textbox', name='命令', exact=True).fill('fixture-command')
    await task.get_by_role('combobox', name='定时模式').select_option('weekly')
    await task.locator('summary').filter(has_text='周一').click()
    await task.get_by_role('checkbox', name='周三', exact=True).check()
    await task.get_by_label('触发时间').fill('18:30')
    await task.get_by_role('combobox', name='触发动作').select_option('ensure_running')
    await task.get_by_role('checkbox', name='失败重试').check()
    await task.get_by_role('spinbutton', name='重试间隔').fill('7')
    await task.get_by_role('button', name='创建', exact=True).click()
    await expect(task).to_have_count(0)
    payload = fleet.payloads['/api/device-entries/alpha/task/create']
    assert payload['device_id'] == 'host-alpha' and payload['runtime_kind'] == 'service'
    assert payload['name'] == '模拟新服务' and payload['command'] == 'fixture-command'
    assert payload['schedule_policy']['trigger'] == {'type': 'weekly', 'weekdays': [1, 3], 'time': '18:30'}
    assert payload['schedule_policy']['action'] == {'type': 'ensure_running'}
    assert payload['schedule_policy']['outcome']['on_failure']['minutes'] == 7
    assert 'next_run_at' not in payload

    await operations.get_by_role('button', name='新建作业', exact=True).click()
    catalog = page.get_by_role('dialog', name='添加作业', exact=True)
    await expect(catalog.get_by_text('样例作业', exact=True)).to_be_visible()
    await catalog.get_by_role('button', name='添加', exact=True).click()
    await expect(catalog.get_by_role('button', name='已添加', exact=True)).to_be_disabled()
    await catalog.get_by_role('button', name='关闭', exact=True).last.click()

    await operations.get_by_role('button', name='移除设备', exact=True).click()
    confirm = page.get_by_role('dialog', name='警告', exact=True)
    await confirm.get_by_role('button', name='取消', exact=True).click()
    assert '/api/devices/alpha' not in fleet.mutations
    await operations.get_by_role('button', name='移除设备', exact=True).click()
    await confirm.get_by_role('button', name='移除', exact=True).click()
    await expect(operations.get_by_text('删除失败', exact=True)).to_be_visible()
    assert fleet.mutations.count('/api/devices/alpha') == 1
    assert not fleet.legacy, fleet.legacy


async def check_service_order(browser, context):
    page = await browser.new_page()
    fleet = Fleet(context)
    fleet.service_order = ['first', 'second']
    await fleet.install(page)
    await page.goto(BASE + '/cluster/runtime?entry_id=alpha', wait_until='domcontentloaded')
    table = page.get_by_role('table', name='服务', exact=True)
    first = table.get_by_role('row', name=re.compile('排序服务 first'))
    second = table.get_by_role('row', name=re.compile('排序服务 second'))
    await expect(first).to_be_visible()
    await first.get_by_role('button', name=re.compile('拖拽调整顺序')).drag_to(
        second.get_by_role('button', name=re.compile('拖拽调整顺序')),
        target_position={'x': 10, 'y': 20},
    )
    await expect(table.locator('tbody tr').first).to_contain_text('排序服务 second')
    assert fleet.payloads['/api/device-entries/alpha/task/reorder'] == ['second', 'first']
    await page.close()


async def main():
    fixtures = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page()
            response = await page.request.get(fixtures + '/api/access/context')
            assert response.ok
            context = await response.json()
            fleet = Fleet(context)
            await fleet.install(page)
            await page.goto(BASE + '/cluster/runtime?device_id=host-beta&keep=1', wait_until='domcontentloaded')
            await expect(page.get_by_role('tab', name=re.compile('测试设备 beta'))).to_have_attribute('aria-selected', 'true')
            await page.set_viewport_size({'width': 390, 'height': 844})
            execute = page.get_by_role('row', name=re.compile('手动作业')).get_by_role('button', name='点击执行')
            await expect(execute).to_be_in_viewport()
            async with page.expect_response('**/runtime/jobs/manual/trigger') as triggered:
                await execute.click()
            assert (await triggered.value).ok
            assert fleet.mutations == ['/api/device-entries/beta/runtime/jobs/manual/trigger']
            fleet.mutations.clear()
            await page.set_viewport_size({'width': 1280, 'height': 900})
            await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 beta')).to_be_visible()
            assert fleet.operations
            assert not fleet.mutations

            alpha = page.get_by_role('tab', name=re.compile('测试设备 alpha'))
            beta = page.get_by_role('tab', name=re.compile('测试设备 beta'))
            fleet.delayed_entry = 'alpha'
            try:
                await alpha.click()
                await asyncio.wait_for(fleet.status_started.wait(), 10)
                async with page.expect_event('requestfailed', predicate=lambda request: '/alpha/runtime/status' in request.url):
                    await beta.click()
                await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 beta')).to_be_visible()
            finally:
                fleet.delayed_entry = ''
                fleet.resume_status.set()

            await alpha.click()
            await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 alpha')).to_be_visible()
            await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 beta')).to_have_count(0)
            await expect(page).to_have_url(re.compile('keep=1&entry_id=alpha$'))
            await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 alpha')).to_be_visible()
            assert fleet.operations
            assert not fleet.mutations
            await page.get_by_title('点击停止').click()
            await expect(page.get_by_text('模拟操作权限不足')).to_be_visible()
            assert len(fleet.mutations) == 1
            await check_management(page, fleet)
            await page.go_back()
            await expect(page.get_by_role('region', name='设备与任务操作').get_by_text('测试服务 beta')).to_be_visible()
            await check_service_order(browser, context)

            denied = await browser.new_page()
            restricted = Fleet(context, allowed=False)
            await restricted.install(denied)
            await denied.goto(BASE + '/cluster/runtime?entry_id=alpha', wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert not restricted.requests
            assert not restricted.operations
        finally:
            await browser.close()
    print('React runtime: lazy operations, navigation, token isolation, schedules, confirmation and authorization passed')


if __name__ == '__main__':
    asyncio.run(main())
