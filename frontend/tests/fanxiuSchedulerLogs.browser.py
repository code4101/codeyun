"""Verify scheduler views with synthetic HTTP responses and isolated settings writes."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/fanxiu/kernel-scheduler/logs?scope=job&item_id=sample&subtask_id=part&title=Sample'
API = '/api/fanxiu/kernel-scheduler/logs'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


class LogResponses:
    def __init__(self):
        self.calls = []
        self.status = 200

    async def attach(self, page, context, allowed):
        items = dict(context['flat_items'])
        for key, enabled in [('fanxiu', True), ('fanxiu.kernel-scheduler', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        user = {'id': 9, 'username': 'scheduler-fixture', 'is_superuser': False}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 9}
        await page.add_init_script("localStorage.setItem('token', 'scheduler-fixture')")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 9}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        await page.route(re.compile(re.escape(BASE + API) + r'(?:\?.*)?$'), self.respond)

    async def respond(self, route):
        request = route.request
        self.calls.append((request.method, parse_qs(urlsplit(request.url).query)))
        if self.status != 200:
            return await route.fulfill(status=self.status, json={'detail': '读取权限已撤销' if self.status == 403 else '日志服务暂不可用'})
        return await route.fulfill(json={'entries': [
            {'id': 'one', 'time': '09:00:00', 'kind': 'info', 'message': '结构化子任务', 'subtask_id': 'part'},
            {'id': 'skip', 'time': '09:00:01', 'kind': 'info', 'message': '其他子任务', 'subtask_id': 'different'},
            {'id': 'two', 'time': '09:00:02', 'kind': 'error', 'message': '[subtask:part] 历史日志',
             'source_file': 'fixture.py', 'source_line': 14, 'source_expr': 'example()'},
        ], 'path': 'fixture'})


class SchedulerResponses:
    def __init__(self, entry_id='mock-node'):
        self.entry_id = entry_id
        self.calls = []
        self.orders = []
        self.save_status = 403
        self.cell_status = 200
        self.cell_requests = []
        self.info_changes = []
        self.scheduler_writes = []
        self.engineering = True
        self.guard_enabled = True
        self.next_time = '2036-11-25T18:00:00'
        self.release_run = asyncio.Event()
        self.release_restart = asyncio.Event()
        self.release_status = asyncio.Event()
        self.hold_status = False
        self.info_settings = {
            'enabled': True, 'auto_refresh': False, 'show_adb_frame': False, 'adb_mouse_control': True,
            'auto_fit_window': True, 'show_scene_id': True, 'show_scene_score': True, 'show_scene_identity_shapes': True,
            'show_all_shapes': False, 'show_magic_crystal': True, 'show_xutian_currency': True,
        }

    async def attach(self, page):
        devices = [{'id': self.entry_id, 'device_id': 'machine', 'name': '样本设备'}] if self.entry_id else []
        await page.route('**/api/devices/', lambda route: route.fulfill(json=devices))
        await page.route(re.compile(re.escape(BASE + '/api/fanxiu/kernel-scheduler/') + r'.*'), self.respond)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        if path == API:
            return await route.fallback()
        key = path.removeprefix('/api/fanxiu/kernel-scheduler/')
        self.calls.append((request.method, key))
        stamp = '2026-11-25T18:00:00'
        aggregate = {'id': 'sample', 'label': '样本作业', 'aggregate': True, 'task_type': 'ordinary',
                     'dispatch_level': 3, 'next_time': self.next_time, 'supported': True, 'last_result': 'running'}
        daily = {**aggregate, 'id': 'daily', 'label': '样本日常', 'aggregate': False, 'last_result': 'success'}
        if key == 'cell-logs':
            controls = parse_qs(urlsplit(request.url).query)
            self.cell_requests.append(controls)
            if self.cell_status != 200:
                return await route.fulfill(status=self.cell_status, json={'detail': '样本 Cell 日志访问已撤销'})

            def cell(identity, title):
                return {'id': identity, 'title': title, 'source': f'# {title}', 'started_at': stamp,
                        'ended_at': stamp, 'entries': [{'id': identity, 'time': '18:00:00', 'kind': 'success', 'message': f'{title}条目'}]}

            cells = [cell('incoming', '新增 Cell')] if controls.get('limit') == ['1'] else [cell('recent', '近期 Cell'), cell('old', '历史 Cell')]
            return await route.fulfill(json={'cells': cells})
        if key in ('info-window', 'info-window/settings'):
            if request.method == 'POST' and key == 'info-window/settings':
                changes = request.post_data_json.copy()
                assert changes.pop('entry_id') == self.entry_id
                self.info_changes.append(changes)
                self.info_settings = changes
            else:
                assert request.method == 'GET' and key == 'info-window'
            return await route.fulfill(json={'settings': self.info_settings, 'renderer': {'visible': True}})
        if key == 'time-sequence':
            items = [{'task_id': task['id'], 'task_label': task['label'], 'bias_minutes': index} for index, task in enumerate((aggregate, daily))]
            payload = {'ok': True, 'groups': [{'key': 'slot', 'original_time': stamp, 'task_ids': ['sample', 'daily'], 'items': items}]}
            if request.method == 'PUT':
                self.orders.append(request.post_data_json)
                if self.save_status != 200:
                    return await route.fulfill(status=self.save_status, json={'detail': '样本拒绝保存'})
            return await route.fulfill(json=payload)
        node = {'id': 'part', 'task_id': 'sample', 'label': '样本子任务', 'kind': 'subtask', 'status': 'running',
                'message': '样本子任务说明', 'due_at': stamp, 'cycle_key': 'sample-day', 'children': []}
        status = {'running': False, 'kernel': {'execution_state': 'idle', 'alive': True}, 'guard_group_enabled': self.guard_enabled,
                  'guard_items': {'watch': {'id': 'watch', 'label': '样本守护', 'enabled': True, 'message': '样本状态'}}}
        if request.method == 'POST' and key == 'task/run-now':
            await self.release_run.wait()
            return await route.fulfill(json={**status, 'status': 'success'})
        if request.method == 'POST' and key == 'device/restart':
            await self.release_restart.wait()
            return await route.fulfill(json={'scheduler': status, 'message': '样本模拟器重启完成'})
        if key == 'status' and self.hold_status:
            await self.release_status.wait()
        if request.method != 'GET' and key in ('guard/group/set', 'settings', 'task/next-time'):
            payload = request.post_data_json
            self.scheduler_writes.append((request.method, key, payload))
            assert payload['entry_id'] == self.entry_id
            if key == 'guard/group/set':
                self.guard_enabled = payload['enabled']
                return await route.fulfill(json={**status, 'guard_group_enabled': self.guard_enabled})
            if key == 'settings':
                self.engineering = payload['job_group_enabled']
                return await route.fulfill(json={'tasks': [aggregate, daily], 'job_group_enabled': self.engineering})
            self.next_time = payload['next_time']
            return await route.fulfill(json={'ok': True, 'task_id': payload['task_id'], 'next_time': self.next_time})
        responses = {
            'status': status,
            'tasks': {'ok': True, 'tasks': [aggregate, daily], 'job_group_enabled': self.engineering},
            'tasks/sample/subtasks': {'ok': True, 'nodes': [{**node, 'id': 'group', 'kind': 'group', 'label': '样本子任务组', 'children': [node]}]},
            'plan': {'job_group_enabled': self.engineering},
            'state-inspection': {'name': '游戏状态巡检', 'status': 'paused', 'interval_seconds': 120,
                                 'probes': [{'id': 'scope', 'label': '样本巡检项'}], 'probe_count': 1},
            'doctor-watch/latest': {'exists': True, 'heartbeat': {'active': True}},
        }
        if request.method != 'GET' or key not in responses:
            return await route.fulfill(status=400, json={'detail': 'Unexpected fixture request'})
        return await route.fulfill(json=responses[key])


async def verify_log_page(page, fixture):
    assets = []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    await page.clock.install()
    await page.goto(BASE + PAGE, wait_until='commit')
    await expect(page.get_by_role('heading', name='Sample')).to_be_visible(timeout=20000)
    logs = page.get_by_role('region', name='调度日志')
    rows = logs.get_by_role('listitem')
    await expect(rows).to_have_count(2)
    await expect(rows.first).to_contain_text('[subtask:part] 历史日志')
    await expect(rows.first.locator('code')).to_have_text('fixture.py:14 example()')
    await expect(rows.last).to_contain_text('结构化子任务')
    assert fixture.calls == [('GET', {'limit': ['1000'], 'scope': ['job'], 'item_id': ['sample']})]

    fixture.status = 503
    await page.clock.fast_forward(30_001)
    await expect(page.get_by_role('alert')).to_contain_text('日志服务暂不可用')
    await expect(rows).to_have_count(2)
    fixture.status = 200
    await page.get_by_role('button', name='重试').click()
    await expect(page.get_by_role('alert')).to_have_count(0)
    await expect(rows).to_have_count(2)

    fixture.status = 403
    await page.clock.fast_forward(30_001)
    await expect(page.get_by_role('alert')).to_contain_text('读取权限已撤销')
    await expect(logs).to_have_count(0)
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(asset) for asset in assets)


async def verify_job_views(page, scheduler):
    scripts = []
    page.on('request', lambda request: scripts.append(request.url) if request.resource_type == 'script' else None)
    await page.clock.install()
    await page.goto(BASE + '/fanxiu/kernel-scheduler?entry_id=mock-node', wait_until='commit')
    job = page.get_by_role('button', name='样本作业', exact=True)
    await expect(job).to_be_visible(timeout=25000)
    await verify_runtime_panels(page, scheduler)
    await verify_scheduler_controls(page, scheduler, job)
    await job.click(button='right')
    await expect(page.locator('.scheduler-context-menu')).to_be_visible()
    await page.get_by_role('button', name='展开样本作业', exact=True).click()
    group = page.get_by_role('button', name='折叠样本子任务组', exact=True)
    await expect(group).to_be_visible()
    await group.click()
    leaf = page.get_by_role('button', name='样本子任务', exact=True)
    await expect(leaf).to_have_count(0)
    await page.get_by_role('button', name='展开样本子任务组', exact=True).click()
    await leaf.click()
    details = page.get_by_role('dialog', name='样本子任务')
    await expect(details.get_by_text('样本子任务说明')).to_be_visible()
    await details.get_by_role('button', name='刷新', exact=True).click()
    await expect(details.get_by_text('样本子任务说明')).to_be_visible()
    await details.get_by_role('button', name='关闭', exact=True).click()

    await page.get_by_role('button', name='时间编排', exact=True).click()
    dialog = page.get_by_role('dialog', name='触发时间编排')
    daily = dialog.get_by_role('button', name='调整样本日常顺序')
    await expect(daily).to_be_visible()
    await expect(dialog.locator('[data-drag-ready="true"]')).to_be_visible()
    await daily.drag_to(dialog.locator('.sequence-row').first, target_position={'x': 18, 'y': 4})
    await expect(dialog.locator('.sequence-row').first).to_contain_text('样本日常')
    await daily.press('ArrowDown')
    await expect(dialog.locator('.sequence-row').first).to_contain_text('样本作业')
    await daily.press('ArrowUp')
    await expect(dialog.locator('.sequence-row').first).to_contain_text('样本日常')
    save = dialog.get_by_role('button', name='保存编排')
    await save.click()
    await expect(dialog.get_by_role('alert')).to_contain_text('样本拒绝保存')
    expected = {'groups': [{'key': 'slot', 'task_ids': ['daily', 'sample']}]}
    assert scheduler.orders == [expected]
    await expect(dialog.locator('.sequence-row').first).to_contain_text('样本日常')
    scheduler.save_status = 200
    await save.click()
    await expect(dialog).to_have_count(0)
    assert scheduler.orders == [expected, expected]

    await verify_run_polling(page, scheduler, job, leaf, details)
    await page.wait_for_url('**/fanxiu/kernel-scheduler/logs?*')
    await expect(page.get_by_role('heading', name='样本子任务', exact=True)).to_be_visible(timeout=20000)
    assert {key: values[0] for key, values in parse_qs(urlsplit(page.url).query).items() if key != 'ui'} == {
        'entry_id': 'mock-node', 'scope': 'job', 'item_id': 'sample', 'title': '样本子任务', 'subtask_id': 'part',
    }
    approved = {'time-sequence', 'info-window/settings', 'guard/group/set', 'settings', 'task/next-time', 'task/run-now', 'device/restart'}
    assert not any(method != 'GET' and path not in approved for method, path in scheduler.calls)
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(script) for script in scripts)


async def verify_run_polling(page, scheduler, job, leaf, details):
    try:
        await job.click(button='right')
        async with page.expect_request('**/kernel-scheduler/task/run-now') as run:
            await page.get_by_role('button', name='立即运行（按当前时间）').click()
        assert (await run.value).post_data_json == {
            'entry_id': 'mock-node', 'task_id': 'sample', 'payload': {},
            'interrupt_same_group': True, 'business_time_mode': 'current',
        }

        scheduler.hold_status = True
        async with page.expect_request('**/kernel-scheduler/status?*', timeout=5000) as status:
            await page.clock.fast_forward(1_500)
        pending_status = await status.value
        await leaf.click()
        async with page.expect_event('requestfailed', predicate=lambda request: request == pending_status, timeout=5000) as cancelled:
            await details.get_by_role('button', name='查看子任务日志').click()
        assert (await cancelled.value).failure == 'net::ERR_ABORTED'
        status_count = scheduler.calls.count(('GET', 'status'))
        await page.clock.fast_forward(15_000)
        assert scheduler.calls.count(('GET', 'status')) == status_count
    finally:
        scheduler.release_status.set()
        scheduler.release_run.set()


async def verify_scheduler_controls(page, scheduler, job):
    await expect(page.get_by_role('button', name='内核开启')).to_be_visible()
    page.once('dialog', lambda dialog: dialog.dismiss())
    async with page.expect_event('dialog') as modal:
        await page.get_by_role('button', name='重启模拟器').click()
    assert '会中断当前作业' in (await modal.value).message
    assert ('POST', 'device/restart') not in scheduler.calls

    try:
        page.once('dialog', lambda dialog: dialog.accept())
        async with page.expect_request('**/kernel-scheduler/device/restart') as restart:
            await page.get_by_role('button', name='重启模拟器').click()
        assert (await restart.value).post_data_json == {'entry_id': 'mock-node'}
        await expect(page.get_by_role('button', name='正在重启…')).to_be_disabled()
        async with page.expect_response('**/kernel-scheduler/status?*', timeout=5000):
            await page.clock.fast_forward(1_500)
    finally:
        scheduler.release_restart.set()
    await expect(page.get_by_text('样本模拟器重启完成')).to_be_visible()

    guard = page.get_by_role('button', name='切换守护组启用状态')
    await expect(guard).to_have_attribute('aria-pressed', 'true')
    await guard.click()
    await expect(guard).to_have_attribute('aria-pressed', 'false')
    owner = page.get_by_label('调度器', exact=True)
    await owner.select_option('ai')
    await expect(owner).to_have_value('ai')

    await job.click(button='right')
    await page.get_by_role('button', name='执行时间…', exact=True).click()
    dialog = page.get_by_role('dialog', name='执行时间')
    await dialog.get_by_label('选择执行时间').fill('2036-11-25T19:04')
    await dialog.get_by_role('button', name='确定').click()
    await expect(dialog).to_have_count(0)
    await expect(page.get_by_text('样本作业已设置执行时间')).to_be_visible()
    await job.click(button='right')
    await page.get_by_role('button', name='取消执行', exact=True).click()
    await expect(page.get_by_text('样本作业已取消执行')).to_be_visible()
    assert scheduler.scheduler_writes == [
        ('POST', 'guard/group/set', {'entry_id': 'mock-node', 'enabled': False}),
        ('PUT', 'settings', {'entry_id': 'mock-node', 'job_group_enabled': False}),
        ('PUT', 'task/next-time', {'entry_id': 'mock-node', 'task_id': 'sample', 'next_time': '2036-11-25 19:04:00'}),
        ('PUT', 'task/next-time', {'entry_id': 'mock-node', 'task_id': 'sample', 'next_time': None}),
    ]


async def verify_runtime_panels(page, scheduler):
    inspection = page.get_by_test_id('game-state-inspection-panel')
    await expect(inspection.get_by_text('已暂停')).to_be_visible()
    await expect(inspection.get_by_text('样本巡检项', exact=True)).to_be_visible()
    await expect(inspection.get_by_text('每 2 分钟')).to_be_visible()
    settings = page.get_by_test_id('fanxiu-info-window-panel')
    await expect(settings.get_by_role('switch', name='画面鼠标传递')).to_be_disabled()
    await settings.get_by_role('switch', name='全部 Shape').check()
    await expect(settings.get_by_role('switch', name='场景标识框')).to_be_disabled()
    assert len(scheduler.info_changes) == 1 and scheduler.info_changes[0]['show_all_shapes'] is True

    history = page.get_by_role('region', name='Cell 日志', exact=True)
    await expect(history.get_by_text('近期 Cell条目', exact=True)).to_be_visible()
    assert scheduler.cell_requests[0] == {'limit': ['24'], 'log_limit': ['200']}
    await history.get_by_role('button', name='较早的 Cell').click()
    await expect(history.get_by_text('历史 Cell条目', exact=True)).to_be_visible()

    async def advance_to_cell_poll():
        async with page.expect_response(lambda response: '/cell-logs?limit=1&' in response.url):
            for _ in range(10):
                async with page.expect_response(lambda response: '/kernel-scheduler/status?' in response.url):
                    await page.clock.fast_forward(1_500)

    await advance_to_cell_poll()
    await expect(history.get_by_text('3/3', exact=True)).to_be_visible()
    await expect(history.get_by_text('历史 Cell条目', exact=True)).to_be_visible()
    await history.get_by_role('button', name='较新的 Cell').click()
    await history.get_by_role('button', name='较新的 Cell').click()
    await expect(history.get_by_text('新增 Cell条目', exact=True)).to_be_visible()

    scheduler.cell_status = 403
    await advance_to_cell_poll()
    await expect(history.get_by_role('alert')).to_contain_text('样本 Cell 日志访问已撤销')
    await expect(history.get_by_role('region', name='Cell 日志条目')).to_have_count(0)
    scheduler.cell_status = 200
    await history.get_by_role('button', name='重试').click()
    await expect(history.get_by_text('近期 Cell条目', exact=True)).to_be_visible()


async def verify_global_settings(page, scheduler):
    await page.goto(BASE + '/fanxiu/kernel-scheduler', wait_until='commit')
    owner = page.get_by_label('调度器', exact=True)
    await expect(owner).to_be_enabled(timeout=20000)
    await owner.select_option('ai')
    await expect(owner).to_have_value('ai')
    assert scheduler.scheduler_writes == [('PUT', 'settings', {'entry_id': '', 'job_group_enabled': False})]

    all_shapes = page.get_by_role('switch', name='全部 Shape')
    await all_shapes.check()
    await expect(all_shapes).to_be_enabled()
    assert len(scheduler.info_changes) == 1 and scheduler.info_changes[0]['show_all_shapes'] is True


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 850})
            access = await page.request.get(backend + '/api/access/context')
            assert access.ok
            context = await access.json()
            fixture = LogResponses()
            await fixture.attach(page, context, allowed=True)
            await verify_log_page(page, fixture)
            await page.close()

            denied = await browser.new_page()
            restricted = LogResponses()
            await restricted.attach(denied, context, allowed=False)
            await denied.goto(BASE + PAGE, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=20000)
            assert not restricted.calls
            restricted_scheduler = SchedulerResponses()
            await restricted_scheduler.attach(denied)
            await denied.goto(BASE + '/fanxiu/kernel-scheduler?entry_id=mock-node', wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=20000)
            assert not restricted_scheduler.calls
            await denied.close()

            jobs = await browser.new_page(viewport={'width': 1280, 'height': 900})
            logged = LogResponses()
            scheduler = SchedulerResponses()
            await logged.attach(jobs, context, allowed=True)
            await scheduler.attach(jobs)
            await verify_job_views(jobs, scheduler)
            await jobs.close()

            global_settings = await browser.new_page()
            await LogResponses().attach(global_settings, context, allowed=True)
            no_device = SchedulerResponses(entry_id='')
            await no_device.attach(global_settings)
            await verify_global_settings(global_settings, no_device)
        finally:
            await browser.close()
    print('Scheduler logs, job tree, schedule ordering and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
