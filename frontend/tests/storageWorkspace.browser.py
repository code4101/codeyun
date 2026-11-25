"""Run the storage React routes with isolated HTTP fixtures and no live file access."""

import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
ENTRY = '/api/device-entries/local-fixture/files'
ROOT = '__device_root__'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|vue-route-registry|vue(?:-router)?|pinia)[-./]')
DISK = 'W:/'
FOLDER = 'W:/projects'
WECHAT_ROOT = 'W:/WeChat'


def item(name, path, *, directory=False, size=100, **stats):
    return dict(name=name, path=path, is_dir=directory, size=size, modified_at=None, **stats)


def listing(path, items):
    return {'root': None, 'current_path': path, 'absolute_path': path, 'items': items}


class Responses:
    def __init__(self, allowed):
        self.allowed = allowed
        self.calls = []
        self.selectors = []
        self.unexpected = []

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'storage-fixture')")
        await page.route(API, self.respond)
        await page.route_web_socket(API, lambda _: None)

    async def respond(self, route):
        method = route.request.method
        url = urlsplit(route.request.url)
        path = url.path
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 71, 'username': 'storage-fixture', 'is_superuser': False, 'is_active': True})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': 71})
        if path == '/api/access/context':
            all_keys = ['cluster.storage', 'notes.wechat.storage']
            subject = {'kind': 'user', 'is_authenticated': True, 'is_superuser': False, 'user_id': 71,
                       'username': 'storage-fixture'}
            return await route.fulfill(json={'registry_version': 2, 'navigation_revision': 'fixture',
                'subject': subject, 'items': [], 'overrides': {}, 'effective_keys': self.allowed,
                'flat_items': {key: {'effective_value': key in self.allowed, 'visible': key in self.allowed}
                               for key in all_keys}})
        self.calls.append((method, path))
        if (method, path) == ('GET', '/api/devices/'):
            return await route.fulfill(json=[
                {'id': 'remote-fixture', 'device_id': 'remote', 'name': '远程测试机', 'mode': 'remote'},
                {'id': 'local-fixture', 'device_id': 'local', 'name': '本机测试机', 'mode': 'local'},
            ])
        if (method, path) == ('POST', ENTRY + '/list_dir'):
            selector = route.request.post_data_json['absolute_path']
            self.selectors.append(selector)
            disk = item('测试磁盘', DISK, directory=True, disk_used_bytes=8192, disk_free_bytes=2048, disk_total_bytes=10240)
            folder = item('projects', FOLDER, directory=True, recursive_total_bytes=4096, direct_file_bytes=1024)
            if selector == ROOT:
                payload = listing(ROOT, [disk])
            elif selector == DISK:
                payload = listing(DISK, [folder] + [item(f'file-{n:03}.txt', f'W:/file-{n:03}.txt') for n in range(101)])
            elif selector == FOLDER:
                payload = listing(FOLDER, [item('child.txt', 'W:/projects/child.txt')])
            else:
                return await route.fulfill(status=404, json={'detail': '测试路径不存在'})
            return await route.fulfill(json=payload)
        if (method, path) == ('GET', ENTRY + '/delete-tasks'):
            return await route.fulfill(json={'tasks': []})
        if (method, path) == ('POST', ENTRY + '/duplicates/tasks'):
            request = route.request.post_data_json
            assert request['absolute_path'] == DISK and request['rules'] == ['size', 'name']
            assert request['filter_rules'][-1]['value'] == 'archive'
            return await route.fulfill(json=self.duplicates(1, running=True))
        if (method, path) == ('GET', ENTRY + '/duplicates/tasks/fixture-scan'):
            return await route.fulfill(json=self.duplicates(int(parse_qs(url.query)['page'][0])))
        if (method, path) == ('GET', '/api/wechat-archive/storage-roots'):
            return await route.fulfill(json={'items': [{
                'device_id': 'wechat-fixture', 'label': '测试微信', 'device_root': WECHAT_ROOT, 'current': True,
            }]})
        if (method, path) == ('GET', '/api/wechat-archive/storage-directory'):
            query = parse_qs(url.query)
            assert query == {'device_id': ['wechat-fixture'], 'absolute_path': [WECHAT_ROOT]}
            return await route.fulfill(json=listing(WECHAT_ROOT, [
                item('Msg', WECHAT_ROOT + '/Msg', directory=True, recursive_total_bytes=512),
            ]))
        self.unexpected.append((method, path))
        await route.abort()

    @staticmethod
    def duplicates(page, *, running=False):
        return dict(
            ok=True, absolute_path=DISK, page=page, page_size=10, total_groups=12,
            source='filesystem', status='running' if running else 'completed', running=running,
            task_id='fixture-scan', total_reclaimable_bytes=4096, groups=[] if running else [{
                'id': f'group-{page}', 'key_label': f'重复组 {page}', 'file_size': 4096,
                'group_total_bytes': 8192, 'reclaimable_bytes': 4096, 'file_count': 2,
                'files': [{'name': f'copy-{page}.bin', 'absolute_path': f'W:/copy-{page}.bin', 'size': 4096}],
            }],
        )


async def verify_cluster(browser):
    page = await browser.new_page()
    legacy = []
    page.on('request', lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)
    api = Responses(['cluster.storage'])
    await api.attach(page)
    await page.goto(BASE + '/cluster/storage')
    await expect(page).to_have_url(BASE + '/cluster/treesize')
    await expect(page.get_by_role('combobox', name='设备', exact=True)).to_have_value('local-fixture')
    table = page.get_by_role('table', name='目录大小树')
    disk = table.get_by_role('row').filter(has_text='测试磁盘')
    await expect(disk).to_contain_text('剩余 2.00 KB')
    assert api.selectors == [ROOT]

    await disk.click(button='right')
    await expect(page.get_by_role('button', name='根目录不可删除')).to_be_disabled()
    await page.keyboard.press('Escape')
    await page.get_by_role('combobox', name='范围', exact=True).select_option(label='测试磁盘')
    await page.get_by_role('button', name='进入', exact=True).click()
    folder = table.get_by_role('row').filter(has=page.get_by_role('button', name='projects', exact=True))
    await expect(folder).to_contain_text('4.00 KB')
    await page.get_by_role('columnheader', name='大小', exact=True).click(button='right')
    await page.get_by_role('button', name='直接文件').click()
    await expect(folder).to_contain_text('1.00 KB')
    await page.get_by_role('button', name='projects').click()
    await expect(table.get_by_text('child.txt', exact=True)).to_be_visible()
    await page.get_by_role('button', name='再显示 2 项').click()
    await expect(table.get_by_text('file-100.txt', exact=True)).to_be_visible()

    await folder.click(button='right')
    await page.get_by_role('button', name='永久删除', exact=True).click()
    dialog = page.get_by_role('dialog', name='确认永久删除')
    await expect(dialog).to_contain_text(FOLDER)
    await dialog.get_by_role('button', name='取消').click()
    await expect(dialog).to_have_count(0)

    await page.reload()
    await expect(table.get_by_text('child.txt', exact=True)).to_be_visible()
    await expect(table.get_by_text('file-100.txt', exact=True)).to_be_visible()
    await expect(page.get_by_role('combobox', name='范围', exact=True)).to_have_value('disk:w:')
    assert api.selectors.count(ROOT) == 2
    assert api.selectors.count(DISK) == 2
    assert api.selectors.count(FOLDER) == 2

    await page.get_by_role('button', name='重复文件', exact=True).click()
    await expect(page.get_by_role('button', name='分析', exact=True)).to_be_visible()
    await expect(page.get_by_text('设置规则后开始分析。')).to_be_visible()
    await page.get_by_role('checkbox', name='名称', exact=True).check()
    await page.get_by_text('路径规则 2/2', exact=True).click()
    await page.get_by_role('button', name='添加规则').click()
    await page.get_by_role('textbox', name='规则 3 路径').fill('archive')
    await page.get_by_text('路径规则 3/3', exact=True).click()
    await page.get_by_role('button', name='分析', exact=True).click()
    duplicates = page.get_by_role('table', name='重复文件组')
    await expect(duplicates.get_by_text('copy-1.bin', exact=True)).to_be_visible()
    await page.get_by_role('button', name='下一页').click()
    await expect(duplicates.get_by_text('copy-2.bin', exact=True)).to_be_visible()
    assert not legacy, legacy
    assert not api.unexpected
    await page.close()


async def verify_wechat(browser):
    page = await browser.new_page()
    api = Responses(['notes.wechat.storage'])
    await api.attach(page)
    await page.goto(BASE + '/notes/wechat-data/storage')
    await expect(page.get_by_role('columnheader', name='说明')).to_be_visible()
    row = page.get_by_role('row').filter(has_text='聊天消息')
    await expect(row).to_be_visible()
    await row.click(button='right')
    await expect(page.get_by_role('button', name='永久删除')).to_have_count(0)
    await expect(page.get_by_role('button', name='重复文件')).to_have_count(0)
    assert [path for _, path in api.calls] == ['/api/wechat-archive/storage-roots', '/api/wechat-archive/storage-directory']
    await page.close()


async def verify_access(browser):
    for path, other_permission in [
        ('/cluster/storage', 'notes.wechat.storage'), ('/notes/wechat-data/storage', 'cluster.storage'),
    ]:
        page = await browser.new_page()
        api = Responses([other_permission])
        await api.attach(page)
        await page.goto(BASE + path)
        await expect(page.locator('[data-page-access=denied]')).to_be_visible()
        assert not api.calls
        await page.close()


async def main():
    expect.set_options(timeout=15000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            await verify_access(browser)
            await verify_cluster(browser)
            await verify_wechat(browser)
        finally:
            await browser.close()
    print('React storage routes passed access, browsing, restore, duplicate controls and safe deletion cancellation')


if __name__ == '__main__':
    asyncio.run(main())
