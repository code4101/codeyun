"""Exercise the React Rime route with intercepted permissions and device APIs."""
import asyncio
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/cluster/rime-context'
KEY = 'cluster.rime-context'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
CORPUS = re.compile(r'/mountCorpus(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')


class Fixture:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.calls = []
        self.chunks = []
        self.device_reads = 0
        self.config = {'max_candidates': 8, 'enable_perf_debug': False, 'commit_capture_mode': 'memory_only'}

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'rime-runtime-fixture')")
        await page.route(API, self.serve)
        await page.route_web_socket(API, lambda _: None)
        page.on('request', lambda request: self.chunks.append(request.url) if CORPUS.search(request.url) else None)

    async def serve(self, route):
        path = urlsplit(route.request.url).path
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 49, 'username': 'rime-fixture', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context':
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 49, 'is_superuser': False},
                'effective_keys': [KEY] if self.allowed else [],
                'flat_items': {KEY: {'visible': self.allowed, 'effective_value': self.allowed}},
            })
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': 49})
        if path == '/api/devices/':
            self.device_reads += 1
            return await route.fulfill(json=[
                {'id': 'local-fixture', 'device_id': 'local-host', 'name': '本机', 'mode': 'local'},
                {'id': 'remote-fixture', 'device_id': 'remote-host', 'name': '远程', 'mode': 'remote'},
            ])
        match = re.fullmatch(r'/api/device-entries/([^/]+)/rime/context-prediction/(.*)', path)
        if not match:
            return await route.fulfill(status=404, json={})
        entry, endpoint = match.groups()
        method = route.request.method
        payload = route.request.post_data_json if route.request.post_data else None
        self.calls.append((entry, endpoint, method, payload))
        data = dict(available=True, status='ready', message='', rime_dir=f'C:/{entry}', config=self.config,
                    sections={}, recent_queries=[], runtime={}, files=[])
        if endpoint == 'runtime-config':
            if method == 'PATCH':
                self.config.update(payload['config'])
            return await route.fulfill(json={**data, 'config': self.config, 'missing_keys': [], 'fields': {
                'max_candidates': {'type': 'int', 'label': '候选数量', 'min': 1, 'max': 30},
                'enable_perf_debug': {'type': 'bool', 'label': '开启性能调试'},
                'commit_capture_mode': {'type': 'enum', 'label': '捕捉模式', 'values': ['hook_only', 'memory_only']},
            }})
        if endpoint == 'performance/reset':
            return await route.fulfill(json={**data, 'message': '模拟清零完成', 'status': 'empty'})
        if endpoint == 'performance':
            return await route.fulfill(json={**data, 'sections': {
                'translator_total': {'count': 6, 'total_ms': 18, 'avg_ms': 3, 'max_ms': 6, 'last_ms': 2},
            }})
        if endpoint == 'tree':
            return await route.fulfill(json={**data, 'available': False, 'message': '模拟预测索引', 'rows': []})
        return await route.fulfill(status=404, json={})


async def verify_runtime(browser):
    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    await page.goto(BASE + PATH + '?entry_id=remote-fixture&view=config&preserve=1')
    form = page.get_by_role('table', name='小狼毫运行配置')
    await expect(form).to_be_visible(timeout=25000)
    count = page.get_by_role('spinbutton', name='候选数量')
    await expect(count).to_have_value('8')
    await count.fill('11')
    await page.get_by_role('button', name='恢复', exact=True).click()
    await expect(count).to_have_value('8')
    await count.fill('12')
    await form.get_by_role('combobox', name='捕捉模式').select_option('hook_only')
    await page.get_by_role('button', name='保存配置').click()
    await expect(page.get_by_text('运行配置已保存并已重新部署')).to_be_visible()
    assert fixture.config['max_candidates'] == 12 and fixture.config['commit_capture_mode'] == 'hook_only'
    await page.get_by_role('button', name='性能调试', exact=True).click()
    await expect(page.get_by_role('table', name='小狼毫输入阶段性能统计')).to_be_visible(timeout=15000)
    await expect(page).to_have_url(re.compile(r'entry_id=remote-fixture.*view=perf.*preserve=1'))
    await page.get_by_role('switch', name='调试', exact=True).click()
    await expect(page.get_by_text('性能调试已开启并重新部署')).to_be_visible()
    count_before = sum(call[1] == 'performance' for call in fixture.calls)
    for _ in range(40):
        if sum(call[1] == 'performance' for call in fixture.calls) > count_before:
            break
        await asyncio.sleep(0.1)
    else:
        raise AssertionError('Enabled performance polling did not refresh')
    await page.get_by_role('button', name='清零', exact=True).click()
    await expect(page.get_by_role('status').filter(has_text='模拟清零完成')).to_be_visible()
    assert not fixture.chunks
    assert {call[0] for call in fixture.calls} == {'remote-fixture'}

    await page.get_by_role('button', name='预测索引', exact=True).click()
    await expect(page.get_by_text('模拟预测索引')).to_be_visible(timeout=15000)
    assert fixture.chunks
    awaiting = sum(call[1] == 'performance' for call in fixture.calls)
    await page.wait_for_timeout(2800)
    assert sum(call[1] == 'performance' for call in fixture.calls) == awaiting
    await page.close()


async def verify_permissions(browser):
    page = await browser.new_page()
    fixture = Fixture(allowed=False)
    await fixture.attach(page)
    await page.goto(BASE + PATH + '?view=perf')
    await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=20000)
    assert not fixture.device_reads and not fixture.calls and not fixture.chunks
    await page.close()

    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    await page.goto(BASE + PATH + '?view=config&entry_id=outside')
    await expect(page.get_by_role('alert').filter(has_text='无法访问指定设备')).to_be_visible(timeout=20000)
    assert fixture.device_reads and not fixture.calls
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        await verify_runtime(browser)
        await verify_permissions(browser)
        await browser.close()
    print('Rime runtime/config, polling, corpus loading and device authorization passed')


if __name__ == '__main__':
    asyncio.run(main())
