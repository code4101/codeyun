"""Exercise runtime controls with fake tasks and devices, including permission boundaries."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PAGE = '/cluster/logs/demo?ui=2&device_id=node&keep=1#logs'
OCR = '/cluster/logs/ocr?ui=2&entry_id=entry&source=builtin'
ENDPOINT = '/api/device-entries/entry/'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


class RuntimeFixture:
    def __init__(self):
        self.calls = []
        self.running = False
        self.ocr_running = False
        self.name = '模拟运行任务'
        self.deny_logs = False

    async def attach(self, page, context, role):
        allowed, admin = role != 'denied', role == 'admin'
        items = dict(context['flat_items'])
        for key, enabled in [('cluster-tools', True), ('cluster.tasks', allowed)]:
            items[key] = {**items[key], 'effective_value': enabled, 'visible': enabled}
        user = {'id': 7, 'username': 'runtime-fixture', 'is_superuser': admin}
        subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': admin, 'user_id': 7}
        await page.add_init_script("localStorage.setItem('token', 'runtime-fixture'); localStorage.setItem('layout.globalLogHeightPx', '260')")
        await page.route_web_socket('**/api/access/context/events', lambda _: None)
        await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
        await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 7}))
        await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
        await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))
        pattern = re.compile(re.escape(BASE) + r'/api/(?:devices/|device-entries/.*|cluster/services/.*)')
        await page.route(pattern, self.respond)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        self.calls.append((request.method, path))
        if path == '/api/devices/':
            return await route.fulfill(json=[{'id': 'entry', 'device_id': 'node', 'alias': '测试设备'}])
        if path == '/api/cluster/services/entry/tokens':
            return await route.fulfill(json={'tokens': [{'id': 'test', 'label': '模拟 Token', 'masked_value': 'fixture-•••',
                'plaintext_value': 'fixture-never-show', 'enabled': True, 'call_count': 0}]})
        key = path.removeprefix(ENDPOINT)
        if key == 'task/demo':
            return await route.fulfill(json={'id': 'demo', 'name': self.name, 'command': 'fixture-demo', 'device_id': 'node',
                'schedule': '0 * * * *', 'timeout': 120, 'status': {'running': self.running, 'pid': 81 if self.running else None}})
        if key == 'runtime/items/command/demo/logs':
            if self.deny_logs:
                return await route.fulfill(status=403, json={'detail': '模拟设备权限已撤销'})
            return await route.fulfill(status=404, json={'detail': '模拟旧版本设备'})
        if key == 'task/demo/logs':
            return await route.fulfill(json={'logs': [f'日志行 {index:02}' for index in range(60)]})
        if key == 'task/demo/related_processes':
            return await route.fulfill(json=[{'pid': 81, 'name': 'fixture', 'cmdline': 'fixture-demo', 'score': 3}])
        if key in ('task/demo/start', 'task/demo/stop'):
            self.running = key.endswith('/start')
            return await route.fulfill(json={})
        if key == 'task/demo/update':
            draft = request.post_data_json
            assert draft['schedule'] == '*/5 * * * *'
            self.name = draft['name']
            return await route.fulfill(json={})
        if key == 'runtime/items/builtin/ocr/logs':
            return await route.fulfill(json={'key': 'ocr', 'title': '模拟 OCR', 'kind': 'service', 'logs': ['OCR 日志'],
                'status': {'running': self.ocr_running}, 'action_labels': {'trigger': '载入 OCR', 'stop': '释放 OCR'}})
        if key in ('runtime/items/builtin/ocr/trigger', 'runtime/items/builtin/ocr/stop'):
            self.ocr_running = key.endswith('/trigger')
            return await route.fulfill(json={})
        return await route.fulfill(status=400, json={'detail': 'Unexpected fixture request'})


async def verify_command(page, fixture):
    scripts = []
    page.on('request', lambda request: scripts.append(request.url) if request.resource_type == 'script' else None)
    await page.goto(BASE + PAGE, wait_until='commit')
    await expect(page.get_by_text('模拟运行任务', exact=True)).to_be_visible(timeout=20000)
    target = urlsplit(page.url)
    assert target.fragment == 'logs' and parse_qs(target.query) == {'ui': ['2'], 'keep': ['1'], 'entry_id': ['entry']}
    logs = page.get_by_role('region', name='运行日志')
    await expect(logs.get_by_text('日志行 59')).to_be_visible()
    await page.wait_for_function("""() => {
        const region = document.querySelector('.runtime-log-scroll');
        return region.scrollTop > 0 && region.lastElementChild.offsetHeight >= region.clientHeight * .19;
    }""")
    resize = page.get_by_role('button', name='调整日志高度')
    await resize.press('ArrowDown')
    assert await page.evaluate("localStorage.getItem('layout.globalLogHeightPx')") == '280'
    await page.get_by_role('checkbox', name='自动滚动').uncheck()
    await logs.evaluate('node => { node.scrollTop = 0 }')
    async with page.expect_response(lambda response: response.url.endswith('/task/demo/logs?n=500')):
        await page.get_by_role('button', name='刷新', exact=True).click()
    assert await logs.evaluate('node => node.scrollTop') == 0

    await page.get_by_role('button', name='同名进程').click()
    dialog = page.get_by_role('dialog', name='同名进程检测')
    await expect(dialog.get_by_role('row', name=re.compile('81.*fixture-demo'))).to_be_visible()
    await dialog.get_by_role('button', name='关闭').click()
    await page.get_by_role('button', name='启动任务').click()
    assert not any(method == 'POST' for method, _ in fixture.calls)

    page.once('dialog', lambda message: message.accept())
    await page.get_by_role('button', name='启动任务').click()
    await expect(page.get_by_role('button', name='停止任务')).to_be_visible()
    await page.get_by_role('button', name='停止任务').click()
    await expect(page.get_by_role('button', name='启动任务')).to_be_visible()

    await page.get_by_role('button', name='编辑', exact=True).click()
    await page.get_by_label('名称', exact=True).fill('已修改任务')
    await page.get_by_text('自然语言解析', exact=True).click()
    await page.get_by_label('自然语言调度').fill('每5分钟')
    await page.get_by_role('button', name='解析', exact=True).click()
    await page.get_by_role('button', name='保存修改').click()
    await expect(page.get_by_text('已修改任务', exact=True)).to_be_visible()

    fixture.deny_logs = True
    fallbacks = fixture.calls.count(('GET', ENDPOINT + 'task/demo/logs'))
    await page.get_by_role('button', name='刷新', exact=True).click()
    await expect(page.get_by_text('模拟设备权限已撤销')).to_be_visible()
    await expect(logs).to_have_count(0)
    assert fixture.calls.count(('GET', ENDPOINT + 'task/demo/logs')) == fallbacks
    if not BASE.startswith('http://127.0.0.1:'):
        assert not any(LEGACY.search(script) for script in scripts)


async def main():
    backend = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            access = await page.request.get(backend + '/api/access/context')
            assert access.ok
            context = await access.json()
            fixture = RuntimeFixture()
            await fixture.attach(page, context, 'member')
            await verify_command(page, fixture)
            await page.goto(BASE + OCR, wait_until='commit')
            await expect(page.get_by_text('管理员可管理')).to_be_visible(timeout=20000)
            assert not any('/tokens' in path for _, path in fixture.calls)
            await page.get_by_role('button', name='载入 OCR').click()
            await expect(page.get_by_role('button', name='释放 OCR')).to_be_visible()
            await page.close()

            for role in ('admin', 'denied'):
                page = await browser.new_page()
                fixture = RuntimeFixture()
                await fixture.attach(page, context, role)
                await page.goto(BASE + OCR, wait_until='commit')
                if role == 'admin':
                    await expect(page.get_by_text('fixture-•••')).to_be_visible(timeout=20000)
                    await expect(page.get_by_text('fixture-never-show')).to_have_count(0)
                else:
                    await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=20000)
                    assert not fixture.calls
                await page.close()
        finally:
            await browser.close()
    print('Runtime logs, legacy fallback, task actions, OCR and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
