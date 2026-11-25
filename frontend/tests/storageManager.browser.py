"""Exercise the storage console with fake files and intercepted mutations."""

import asyncio
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/system/storage?ui=2'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
PIXEL = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'


async def mock_access(page, context, admin, allowed=True):
    items = dict(context['flat_items'])
    for key, visible in [('admin-tools', True), ('admin.images', allowed)]:
        items[key] = {**items[key], 'effective_value': visible, 'visible': visible}
    user = {'id': 19, 'username': 'storage-fixture', 'is_superuser': admin}
    subject = {**context['subject'], 'kind': 'user', 'is_authenticated': True, 'is_superuser': admin, 'user_id': 19}
    await page.add_init_script("localStorage.setItem('token','storage-fixture');")
    await page.route_web_socket('**/api/access/context/events', lambda _: None)
    await page.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'subject': subject, 'flat_items': items}))
    await page.route('**/api/access/context/revision', lambda route: route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 19}))
    await page.route('**/api/auth/me', lambda route: route.fulfill(json=user))
    await page.route('**/api/auth/me/navigation-preferences', lambda route: route.fulfill(json={}))


def file(name, size):
    return {'filename': name, 'size': size, 'device_file_id': None, 'mtime': 1700000000, 'url': PIXEL}


def usage(scope):
    is_data = scope == 'data_workspace'
    path = f'C:/fixture/{scope}'
    return {
        'scope': scope, 'label': '数据工作区' if is_data else '源码目录',
        'expected_role': '仅测试用途',
        'health_score': 92 if is_data else 76, 'health_status': 'healthy' if is_data else 'attention',
        'health_issues': [{'id': 'fixture', 'severity': 'warning', 'title': '样例问题', 'detail': '仅模拟', 'size_bytes': 1}],
        'slimming_candidates': [{'id': 'fixture', 'category': 'attachments', 'title': '样例附件',
                                'allocated_size_bytes': 100, 'risk': 'low', 'detail': '仅模拟',
                                'action_label': '查看候选'}] if is_data else [],
        'root_path': path, 'allocated_size_bytes': 2048, 'logical_size_bytes': 1024,
        'file_count': 2, 'directory_count': 1, 'elapsed_ms': 500, 'source': 'filesystem_scan',
        'top_entries': [{'name': f'{scope}-fixture', 'path': path + '/files', 'allocated_size_bytes': 2048,
                         'logical_size_bytes': 1024, 'file_count': 2, 'directory_count': 1}],
    }


class MockStorage:
    def __init__(self):
        self.calls = []
        self.orphans = [file('orphan-fixture.png', 256)]
        self.links = [{'note_id': 9, 'note_title': '样例笔记', 'link': '/missing.png'}]
        self.config = {'enabled': False, 'cron_expression': '0 1 * * *', 'cleanup_enabled': True,
                       'max_storage_bytes': 2**30 + 7, 'trash_grace_days': 1, 'vacuum_sqlite': True}
        self.jpeg_started, self.jpeg_release = asyncio.Event(), asyncio.Event()
        self.scan_started, self.scan_release = asyncio.Event(), asyncio.Event()
        self.hold_scan = False

    async def attach(self, page):
        await page.route(re.compile(re.escape(BASE) + r'/api/admin/(?:images|storage)/'), self.respond)

    async def respond(self, route):
        req = route.request
        url = urlsplit(req.url)
        path = url.path.removeprefix('/api/admin/')
        self.calls.append((req.method, path, url.query))
        if path == 'storage/dashboard':
            return await route.fulfill(json={'total_file_count': 12, 'total_size_bytes': 4096, 'total_note_count': 23,
                                             'health_score': 90, 'attachments_path': 'C:/fixture/attachments'})
        if path == 'storage/workspace-usage':
            scope = parse_qs(url.query)['scope'][0]
            if self.hold_scan:
                self.scan_started.set()
                await self.scan_release.wait()
            try:
                return await route.fulfill(json=usage(scope))
            except Error:
                if not self.hold_scan:
                    raise
                return
        if path == 'storage/analysis':
            return await route.fulfill(json={'top_files': [file('a-fixture.png', 1024), file('z-fixture.png', 4096)],
                                             'top_nodes': [{'id': 9, 'title': '样例笔记', 'size': 384, 'updated_at': 0}]})
        if path == 'storage/maintenance':
            return await route.fulfill(json={'orphan_count': len(self.orphans), 'orphan_size': 256 * len(self.orphans),
                                             'dead_links': self.links, 'fixable_links': self.links})
        if path == 'images/orphans':
            return await route.fulfill(json={'orphans': self.orphans})
        if path == 'storage/schedule':
            if req.method == 'POST':
                self.config = req.post_data_json
            return await route.fulfill(json=self.config)
        if path == 'storage/cleanup/run':
            assert req.post_data_json == {'dry_run': False, 'force': False}
            return await route.fulfill(json={'purged_count': 0, 'skipped_reason': 'under_limit'})
        if path == 'storage/fix-links':
            self.links = []
            return await route.fulfill(json={'message': '已修复模拟死链'})
        if path == 'images/delete':
            assert req.post_data_json == {'filenames': ['orphan-fixture.png']}
            self.orphans = []
            return await route.fulfill(json={'deleted_count': 1, 'errors': []})
        if path == 'images/optimize-preview':
            payload = req.post_data_json
            assert payload['filename'] == 'z-fixture.png' and payload['quality'] == 80
            is_jpeg = payload['target_format'] == 'jpeg'
            if is_jpeg:
                self.jpeg_started.set()
                await self.jpeg_release.wait()
            try:
                return await route.fulfill(json={'preview_url': PIXEL, 'original_size': 4096,
                                                 'optimized_size': 2048 if is_jpeg else 1024,
                                                 'saved_bytes': 2048 if is_jpeg else 3072})
            except Error:
                if not is_jpeg:
                    raise
                return
        if path == 'images/optimize-confirm-with-db':
            assert req.post_data_json == {'filename': 'z-fixture.png', 'target_format': 'webp', 'quality': 80}
            return await route.fulfill(json={'success': True, 'new_filename': 'z-fixture.webp'})
        await route.fulfill(status=501, json={'detail': f'Unexpected fixture request {path}'})


async def verify_admin(page, service, production):
    assets, aborted = [], []
    page.on('request', lambda request: assets.append(request.url) if request.resource_type == 'script' else None)
    page.on('requestfailed', lambda request: aborted.append(request.url))
    should_confirm = True

    async def dismiss_or_confirm(dialog):
        await (dialog.accept() if should_confirm else dialog.dismiss())

    page.on('dialog', dismiss_or_confirm)
    await page.goto(BASE + PATH, wait_until='commit')
    await expect(page.get_by_text('data_workspace-fixture', exact=True)).to_be_visible(timeout=25000)
    await expect(page.get_by_role('progressbar', name='目录健康度')).to_have_attribute('value', '76')
    assert {path for _, path, _ in service.calls} == {'storage/dashboard', 'storage/workspace-usage'}
    await page.get_by_role('button', name='源码目录').click()
    await expect(page.get_by_text('source_dir-fixture', exact=True)).to_be_visible()
    await page.get_by_role('button', name='重新统计').click()
    await expect(page.get_by_text('source_dir-fixture', exact=True)).to_be_visible()
    assert any(parse_qs(query).get('refresh') == ['true'] and 'source_dir' in query
               for _, path, query in service.calls if path == 'storage/workspace-usage')

    await page.get_by_role('button', name='查看大文件').click()
    table = page.get_by_role('table', name='附件大文件')
    await expect(table.locator('tbody tr').first).to_contain_text('z-fixture.png')
    await table.get_by_role('button', name='文件名').click()
    await expect(table.locator('tbody tr').first).to_contain_text('a-fixture.png')
    await table.get_by_role('button', name='预览 a-fixture.png').click()
    await expect(page.get_by_role('dialog', name='a-fixture.png').get_by_role('img')).to_be_visible()
    await page.keyboard.press('Escape')
    await table.get_by_role('button', name='优化 z-fixture.png').click()
    await asyncio.wait_for(service.jpeg_started.wait(), timeout=8)
    dialog = page.get_by_role('dialog', name='图片优化预览')
    await expect(dialog.get_by_role('button', name='确认替换')).to_be_disabled()
    await dialog.get_by_role('button', name='WebP (80%)').click()
    await expect(dialog.get_by_text('优化后 · 1 KB · 省 3 KB')).to_be_visible()
    service.jpeg_release.set()
    await dialog.get_by_role('button', name='确认替换').click()
    await expect(page.get_by_text('图片优化成功')).to_be_visible()
    assert any(url.endswith('/images/optimize-preview') for url in aborted)

    await page.get_by_role('button', name='维护治理').click()
    cron = page.get_by_label('执行计划 (Cron)')
    await expect(cron).to_have_value('0 1 * * *')
    await cron.fill('15 2 * * *')
    await page.get_by_role('button', name='资源分析', exact=True).click()
    await page.get_by_role('button', name='维护治理').click()
    await expect(cron).to_have_value('15 2 * * *')
    await page.get_by_role('button', name='保存配置').click()
    await expect(page.get_by_text('配置已保存')).to_be_visible()
    assert service.config['max_storage_bytes'] == 2**30 + 7
    should_confirm = False
    await page.get_by_role('button', name='立即检查').click()
    await page.get_by_role('button', name='清理', exact=True).click()
    assert not any(path in ['storage/cleanup/run', 'images/delete'] for _, path, _ in service.calls)
    should_confirm = True
    await page.get_by_role('button', name='立即检查').click()
    await expect(page.get_by_text('当前未超过空间上限')).to_be_visible()
    await page.get_by_role('button', name='立即修复全部 (1)').click()
    await expect(page.get_by_text('已修复模拟死链')).to_be_visible()
    await page.get_by_role('button', name='清理', exact=True).click()
    await expect(page.get_by_text('成功删除 1 个文件')).to_be_visible()
    await expect(page.get_by_text('orphan-fixture.png', exact=True)).to_have_count(0)

    await page.get_by_role('button', name='仪表盘', exact=True).click()
    await page.set_viewport_size({'width': 390, 'height': 840})
    host = page.locator('.storage-maintenance')
    assert await host.evaluate('(node) => node.scrollWidth <= node.clientWidth + 1')
    scroll = page.get_by_role('region', name='目录占用排行')
    assert await scroll.evaluate("""node => node.scrollWidth >= node.querySelector('table').scrollWidth + node.clientWidth * .19""")
    await page.set_viewport_size({'width': 1280, 'height': 900})
    service.hold_scan = True
    await page.get_by_role('button', name='重新统计').click()
    await asyncio.wait_for(service.scan_started.wait(), timeout=8)
    await page.get_by_role('button', name='账号：storage-fixture').click()
    await page.get_by_role('menuitem', name='退出登录').click()
    await expect(host).to_have_count(0)
    service.scan_release.set()
    await expect(page.get_by_role('heading', name='登录 CodeYun')).to_be_visible()
    assert any('/workspace-usage?' in url for url in aborted)
    if production:
        assert not any(LEGACY.search(url) for url in assets)


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        service = MockStorage()
        try:
            admin = await browser.new_page(viewport={'width': 1280, 'height': 900})
            response = await admin.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()
            await mock_access(admin, context, True)
            await service.attach(admin)
            await verify_admin(admin, service, not BASE.startswith('http://127.0.0.1:'))
            await admin.close()

            for admin, allowed in [(False, True), (True, False)]:
                page = await browser.new_page()
                denied = MockStorage()
                await mock_access(page, context, admin, allowed)
                await denied.attach(page)
                await page.goto(BASE + PATH, wait_until='commit')
                await expect(page.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
                assert not denied.calls
                await page.close()
        finally:
            service.jpeg_release.set()
            service.scan_release.set()
            await browser.close()
    print('Storage console lazy reads, tabs, sorting, preview cancellation, confirmed changes and access passed')


if __name__ == '__main__':
    asyncio.run(main())
