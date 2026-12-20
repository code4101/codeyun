"""Exercise the React temperatures panel using only synthetic host data."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
ENDPOINT = '/api/hardware-temperatures'
API = re.compile(r'^https?://[^/]+/api(?:/|$)')


class Fixture:
    def __init__(self, context, *, allowed=True):
        self.context = context
        self.allowed = allowed
        self.reads = 0
        self.elevations = 0
        self.read_status = 200
        self.elevated = False
        self.read_started = asyncio.Event()
        self.read_gate = asyncio.Event()
        self.read_gate.set()

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'hardware-temperature-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket('**/api/**', lambda _: None)

    async def respond(self, route):
        request = route.request
        path = urlsplit(request.url).path
        user = {'id': 7, 'username': 'temperature-fixture', 'is_superuser': False}
        if path == '/api/access/context':
            flat = dict(self.context['flat_items'])
            for key in ('cluster-tools', 'cluster.tasks'):
                flat[key] = {**flat[key], 'effective_value': self.allowed, 'visible': self.allowed}
            subject = {**self.context['subject'], 'kind': 'user', 'is_authenticated': True, 'user_id': 7}
            return await route.fulfill(json={**self.context, 'subject': subject, 'flat_items': flat})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': self.context['navigation_revision'], 'user_id': 7})
        if path == '/api/auth/me':
            return await route.fulfill(json=user)
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/devices/':
            return await route.fulfill(json=[
                {'id': 'remote', 'device_id': 'remote', 'alias': '模拟远程设备', 'mode': 'remote'},
                {'id': 'local', 'device_id': 'local', 'alias': '模拟本机设备', 'mode': 'local'},
            ])
        if path == ENDPOINT:
            assert request.method == 'GET' and request.headers['authorization'] == 'Bearer hardware-temperature-fixture'
            self.reads += 1
            if not self.read_gate.is_set():
                self.read_started.set()
            await self.read_gate.wait()
            if self.read_status != 200:
                return await route.fulfill(status=self.read_status, json={'detail': '模拟温度接口错误'})
            try:
                await route.fulfill(json={
                    'status': 'ok' if self.elevated else 'partial', 'source': 'CodeYun', 'elevated': self.elevated,
                    'observed_at': '2026-11-25T06:00:00Z', 'message': '模拟部分读数',
                    'devices': [
                        {'id': 'cpu', 'name': '模拟处理器', 'kind': 'cpu', 'temperature': 44.5,
                         'drive_letters': [], 'sensors': []},
                        {'id': 'gpu', 'name': '模拟显卡', 'kind': 'gpu', 'temperature': 56,
                         'drive_letters': [], 'sensors': [
                             {'id': 'gpu-core', 'name': 'GPU Core', 'value': 44, 'source': 'fixture'},
                             {'id': 'gpu-long', 'name': 'GPU Auxiliary Very Long Sensor Name That Must Truncate To Fit Alongside Composite Tag', 'value': 52, 'source': 'fixture'},
                             {'id': 'gpu-memory', 'name': 'GPU Memory Junction', 'value': 56, 'source': 'fixture'},
                             {'id': 'gpu-right', 'name': 'GPU Right Sensor', 'value': 60, 'source': 'fixture'},
                         ]},
                        {'id': 'storage:3', 'name': '模拟盘 E', 'kind': 'storage', 'temperature': 35,
                         'drive_letters': ['E:'], 'sensors': []},
                        {'id': 'storage:1', 'name': '模拟盘 D', 'kind': 'storage', 'temperature': 36,
                         'drive_letters': ['D:'], 'sensors': []},
                        {'id': 'memory:dimm-0', 'name': 'DIMM #0', 'kind': 'memory', 'temperature': 42,
                         'drive_letters': [], 'sensors': []},
                    ],
                })
            except Error:
                if not request.failure:
                    raise
            return
        if path == ENDPOINT + '/elevate':
            assert request.method == 'POST' and request.headers['authorization'] == 'Bearer hardware-temperature-fixture'
            self.elevations += 1
            return await route.fulfill(json={'status': 'started', 'message': '请在 Windows 提示中允许运行'})
        return await route.fulfill(json={'items': [], 'samples': [], 'latest': None})


async def verify_panel(browser, context):
    page = await browser.new_page()
    fixture = Fixture(context)
    await fixture.attach(page)
    await page.goto(BASE + '/cluster/runtime?entry_id=remote', wait_until='domcontentloaded')
    remote = page.get_by_role('tab', name=re.compile('模拟远程设备'))
    local = page.get_by_role('tab', name=re.compile('模拟本机设备'))
    panel = page.locator('#hardware-temperature')
    await expect(remote).to_have_attribute('aria-selected', 'true')
    assert fixture.reads == fixture.elevations == 0
    await expect(panel).to_have_count(0)

    await local.click()
    cpu_row, gpu_row = panel.locator('article').nth(0), panel.locator('article').nth(1)
    tag = cpu_row.locator('[data-axis-tag]')
    await expect(tag).to_be_visible()
    await expect(tag.get_by_text('综合', exact=True)).to_be_visible()
    await expect(tag.get_by_text('44.5°C', exact=True)).to_be_visible()
    ticks = await panel.locator('[class*="scale-tick"]').all_text_contents()
    assert ticks == ['30°', '40°', '50°', '60°', '70°'], ticks
    await tag.hover()
    await expect(tag.get_by_text('综合 44.5°C')).to_be_visible()
    gpu_composite = gpu_row.locator('[data-axis-tag][data-composite="true"]')
    await expect(gpu_composite).to_have_count(1)
    await expect(gpu_composite.get_by_text('GPU Memory Junction', exact=True)).to_be_visible()
    await expect(gpu_composite.get_by_text('56°C', exact=True)).to_be_visible()
    await expect(gpu_row.get_by_text('综合', exact=True)).to_have_count(0)
    composite_offset = await gpu_row.evaluate('''row => {
        const tag = row.querySelector('[data-axis-tag][data-composite="true"]').getBoundingClientRect();
        const line = row.querySelector('[class*="composite-line"]').getBoundingClientRect();
        return Math.abs(tag.left + tag.width / 2 - (line.left + line.width / 2));
    }''')
    assert composite_offset < 1.5, f'composite tag must stay centered over its line: {composite_offset}'
    label_sides = await gpu_row.evaluate('''row => {
        const composite = row.querySelector('[data-axis-tag][data-composite="true"]');
        const box = composite.getBoundingClientRect();
        return [...row.querySelectorAll('[data-axis-tag]')].filter(tag => tag !== composite).map(tag => {
            const rect = tag.getBoundingClientRect();
            return {
                name: tag.querySelector('[class*="axis-tag-label"]').textContent,
                left: rect.left,
                right: rect.right,
                compositeLeft: box.left,
                compositeRight: box.right,
            };
        });
    }''')
    assert len(label_sides) == 3
    for label in label_sides:
        if label['name'] == 'GPU Right Sensor':
            assert label['left'] >= label['compositeRight'] - 1, f'right-side sensor crossed composite: {label}'
        else:
            assert label['right'] <= label['compositeLeft'] + 1, f'left-side sensor crossed composite: {label}'
    truncated_tag = gpu_row.locator('[data-axis-tag][data-truncated="true"]').filter(has_text='GPU Auxiliary Very Long Sensor Name That Must Truncate To Fit Alongside Composite Tag')
    await expect(gpu_row.locator('[data-axis-tag] [class*="axis-tag-value"]')).to_have_count(4)
    await expect(truncated_tag).to_have_count(1)
    await truncated_tag.hover()
    await expect(truncated_tag.locator('[class*="axis-tag-tip"]')).to_contain_text('GPU Auxiliary Very Long Sensor Name That Must Truncate To Fit Alongside Composite Tag 52°C')
    storage_d, storage_e = panel.locator('article').nth(2), panel.locator('article').nth(3)
    await expect(storage_d).to_contain_text('模拟盘 D')
    await expect(storage_e).to_contain_text('模拟盘 E')
    await expect(storage_d.locator('[data-kind="storage"]')).to_contain_text('硬盘')
    await expect(storage_d.locator('[data-kind="storage"]')).to_contain_text('D:')
    await expect(storage_d.locator('[class*="drive-letters"]')).to_have_text('D:')
    memory_row = panel.locator('article').nth(4)
    await expect(memory_row.locator('[data-kind="memory"]')).to_contain_text('内存')
    await expect(memory_row.get_by_text('DIMM #0', exact=True)).to_be_visible()
    title_box = await cpu_row.locator('[class*="device-title"]').bounding_box()
    axis_tag_box = await cpu_row.locator('[data-axis-tag]').bounding_box()
    assert title_box and axis_tag_box
    assert axis_tag_box['x'] >= title_box['x'] + title_box['width'] - 1, 'axis must sit beside the title column'
    storage_kind_box = await storage_d.locator('[data-kind="storage"]').bounding_box()
    storage_name_box = await storage_d.locator('[class*="device-name"]').bounding_box()
    storage_drive_box = await storage_d.locator('[class*="drive-letters"]').bounding_box()
    assert storage_kind_box and storage_name_box and storage_drive_box
    assert storage_drive_box['x'] + storage_drive_box['width'] <= storage_kind_box['x'] + storage_kind_box['width'] + 1
    assert storage_name_box['x'] >= storage_kind_box['x'] + storage_kind_box['width'] - 1
    assert abs((storage_drive_box['y'] + storage_drive_box['height'] / 2) - (storage_name_box['y'] + storage_name_box['height'] / 2)) < 4
    await expect(panel.locator('time')).to_have_attribute('datetime', '2026-11-25T06:00:00.000Z')
    resizer = panel.get_by_role('separator', name='调整标题列宽度')
    await expect(resizer).to_have_count(1)
    column_before = await cpu_row.evaluate('row => parseFloat(getComputedStyle(row).gridTemplateColumns.split(" ")[0])')
    resizer_box = await resizer.bounding_box()
    assert resizer_box
    await page.mouse.move(resizer_box['x'] + resizer_box['width'] / 2, resizer_box['y'] + resizer_box['height'] / 2)
    await page.mouse.down()
    await page.mouse.move(resizer_box['x'] + resizer_box['width'] / 2 + 60, resizer_box['y'] + resizer_box['height'] / 2, steps=5)
    await page.mouse.up()
    column_after = await cpu_row.evaluate('row => parseFloat(getComputedStyle(row).gridTemplateColumns.split(" ")[0])')
    assert column_after > column_before + 30
    await resizer.dblclick()
    await page.wait_for_timeout(100)
    column_reset = await cpu_row.evaluate('row => parseFloat(getComputedStyle(row).gridTemplateColumns.split(" ")[0])')
    assert abs(column_reset - column_before) < 1
    fixture.read_status = 503
    await panel.get_by_role('button', name='查看状态说明').hover()
    await expect(panel.get_by_role('tooltip')).to_contain_text('温度接口暂时无法连接，保留最后一次读数')
    await expect(tag).to_be_visible()
    assert fixture.elevations == 0

    fixture.read_status = 200
    elevate = panel.get_by_role('button', name='读取完整温度')
    await elevate.click()
    await expect(panel.get_by_role('status', name='')).to_contain_text('请在 Windows 提示中允许运行')
    await expect(panel.get_by_role('button', name='正在请求完整温度…')).to_be_disabled()
    fixture.elevated = True
    await expect(panel.get_by_text('实时', exact=True)).to_be_visible()
    await expect(elevate).to_have_count(0)
    assert fixture.elevations == 1

    fixture.read_status = 403
    await expect(panel.get_by_text('没有读取本机温度的权限')).to_be_visible()
    await expect(tag).to_have_count(0)
    fixture.read_status = 200
    fixture.read_gate.clear()
    try:
        await asyncio.wait_for(fixture.read_started.wait(), 10)
        reads = fixture.reads
        await page.wait_for_timeout(5300)
        assert fixture.reads == reads, 'polls must not overlap while a read is pending'
        async with page.expect_event('requestfailed', predicate=lambda request: urlsplit(request.url).path == ENDPOINT):
            await remote.click()
        await expect(panel).to_have_count(0)
        assert fixture.reads == reads
    finally:
        fixture.read_gate.set()
        await page.close()


async def main():
    fixtures = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            fixture_page = await browser.new_page()
            response = await fixture_page.request.get(fixtures + '/api/access/context')
            assert response.ok
            context = await response.json()
            await fixture_page.close()
            await verify_panel(browser, context)
            alias = await browser.new_page()
            fixture = Fixture(context)
            await fixture.attach(alias)
            await alias.goto(BASE + '/tools/hardware-temperature', wait_until='domcontentloaded')
            await expect(alias).to_have_url(re.compile(r'/cluster/runtime#hardware-temperature$'))
            await expect(alias.locator('#hardware-temperature').locator('[data-axis-tag]').first).to_be_visible()
            assert fixture.elevations == 0
            await alias.close()
            denied = await browser.new_page()
            fixture = Fixture(context, allowed=False)
            await fixture.attach(denied)
            await denied.goto(BASE + '/cluster/runtime?entry_id=local', wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible()
            assert fixture.reads == fixture.elevations == 0
        finally:
            await browser.close()
    print('Hardware temperatures: local-only polling, stale reads, elevation prompt, cancellation and permissions passed')


if __name__ == '__main__':
    asyncio.run(main())
