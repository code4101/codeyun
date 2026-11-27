"""Exercise the production React route with isolated graph documents."""
import asyncio
import base64
import io
import json
import re
import sys
import zipfile
from urllib.parse import urlsplit

import msgpack
from playwright.async_api import async_playwright, expect

BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/notes/project-graph'
KEY = 'plugins.project-graph'
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
WORKSPACE_CHUNK = re.compile(r'/GraphWorkspace(?:-[^.]+)?\.(?:tsx|js)(?:\?|$)')
VUE_RUNTIME = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia|element-plus)(?:[-./_])')
TOKEN = 'test.' + base64.urlsafe_b64encode(b'{"sub":"918","scope":"user-session"}').decode().rstrip('=') + '.test'


def blank_prg():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('stage.msgpack', msgpack.packb([]))
        archive.writestr('metadata.msgpack', msgpack.packb({'version': '2.7.0'}))
    return base64.b64encode(buffer.getvalue()).decode()


async def attach(page, *, allowed=True, ready=None, sharing=False):
    reads = []
    chunks = []
    content = blank_prg()
    rows = [dict(id=id, kind='document', title=title, role='viewer', revision=1, content=content,
                 updatedAt=1, parentId=0) for id, title in [(1, '图甲'), (2, '图乙')]]
    if sharing:
        rows[0]['role'] = 'manager'
    grants = []
    await page.add_init_script(f"localStorage.setItem('token', '{TOKEN}')")
    page.on('request', lambda request: chunks.append(request.url) if WORKSPACE_CHUNK.search(request.url) else None)
    if ready:
        async def hold(route):
            await ready.wait()
            await route.continue_()
        await page.route(WORKSPACE_CHUNK, hold)

    async def api(route):
        path = urlsplit(route.request.url).path
        if path == '/api/access/context':
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 918, 'is_superuser': False},
                'effective_keys': [KEY] if allowed else [],
                'flat_items': {KEY: {'visible': allowed, 'effective_value': allowed}},
            })
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'fixture', 'user_id': 918})
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 918, 'username': 'graph-fixture', 'is_superuser': False})
        if path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if path.rstrip('/') == '/api/agent-tasks':
            return await route.fulfill(json={'canExecute': False, 'tasks': []})
        if path == '/api/auth/user-options' and sharing:
            return await route.fulfill(json={'users': [{'id': 42, 'username': 'member', 'nickname': '成员甲'}]})
        if path.startswith('/api/project-graph/files'):
            reads.append((path, route.request.method))
            suffix = path.removeprefix('/api/project-graph/files')
            if suffix == '/1/access' and sharing:
                if route.request.method == 'PUT':
                    update = route.request.post_data_json
                    if update['subject'] == 'user':
                        return await route.fulfill(status=403, json={'detail': '没有管理权限'})
                    assert update['subject'] == 'authenticated'
                    grants[:] = [] if update['role'] == 'none' else [{
                        'subject': 'authenticated', 'userId': None, 'username': '', 'nickname': None,
                        'role': update['role'],
                    }]
                return await route.fulfill(json={'owner': {'id': 918, 'username': 'graph-fixture', 'nickname': '所有者甲'}, 'grants': grants})
            if route.request.method != 'GET':
                return await route.fulfill(status=405, json={})
            if not suffix:
                return await route.fulfill(json={'entries': rows, 'legacyBrowserImport': False})
            if suffix in {'/1', '/2'}:
                return await route.fulfill(json=rows[int(suffix[1]) - 1])
            if suffix in {'/1/head', '/2/head'}:
                return await route.fulfill(json=rows[int(suffix[1]) - 1])
        return await route.fulfill(status=404, json={})

    await page.context.route(API, api)
    await page.context.route_web_socket('**/api/**', lambda _: None)
    return reads, chunks


async def verify_sharing(browser):
    page = await browser.new_page(viewport={'width': 1280, 'height': 860})
    try:
        reads, _ = await attach(page, sharing=True)
        await page.goto(BASE + PATH + '?doc=1&ui=1', wait_until='domcontentloaded')
        await page.get_by_role('treeitem', name='图乙.prg').click(button='right', timeout=45000)
        context = page.get_by_role('menu', name='文件区菜单')
        await expect(context).to_be_visible()
        await expect(context.get_by_role('menuitem', name='分享权限…', exact=True)).to_have_count(0)
        await page.keyboard.press('Escape')
        await page.get_by_role('treeitem', name='图甲.prg').click(button='right')
        await context.get_by_role('menuitem', name='分享权限…', exact=True).click()
        dialog = page.get_by_role('dialog', name='分享：图甲')
        await expect(dialog.get_by_text('所有者：所有者甲', exact=False)).to_be_visible(timeout=15000)
        view = dialog.get_by_role('region', name='查看', exact=True)
        edit = dialog.get_by_role('region', name='编辑', exact=True)
        picker = edit.get_by_role('combobox')
        await picker.focus()
        await picker.press('ArrowDown')
        await picker.press('Enter')
        await expect(view.get_by_role('button', name='移除查看权限：注册用户')).to_be_visible()
        await edit.get_by_role('button', name='移除编辑权限：注册用户').click()
        await expect(edit.get_by_text('注册用户', exact=True)).to_have_count(0)
        await view.get_by_role('button', name='移除查看权限：注册用户').click()
        await expect(view.get_by_text('注册用户', exact=True)).to_have_count(0)
        await picker.fill('成员甲')
        await edit.get_by_role('option', name='成员甲（member）').click()
        await expect(dialog.get_by_role('alert')).to_contain_text('没有管理权限')
        await expect(edit.get_by_text('成员甲（member）', exact=True)).to_have_count(0)
        assert len([method for path, method in reads if path == '/api/project-graph/files/1/access' and method == 'PUT']) == 4
        await page.keyboard.press('Escape')
        await expect(dialog).to_have_count(0)
    finally:
        await page.close()


async def verify_dock(browser):
    page = await browser.new_page(viewport={'width': 1280, 'height': 860})
    try:
        await attach(page)
        key = 'codeyun.project-graph.dock:918'
        saved = {'version': 1, 'groups': {'left-top': {'tools': ['files'], 'active': 'files'}},
                 'regions': {'left': {'size': 310}}}
        await page.add_init_script(f"""
            if (!sessionStorage.getItem('dock-fixture-layout')) {{
                localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(saved))});
                sessionStorage.setItem('dock-fixture-layout', '1');
            }}
        """)
        await page.goto(BASE + PATH + '?doc=1&ui=1', wait_until='domcontentloaded')
        dock = page.locator('[data-react-workbench-dock]')
        files = dock.locator('[data-dock-tool="files"]')
        row = files.get_by_role('treeitem', name='图乙.prg')
        await expect(row).to_be_visible(timeout=35000)
        assert await dock.evaluate("el => el.getBoundingClientRect().height > innerHeight * 0.7")
        original_row = await row.element_handle()
        resize = dock.get_by_role('separator', name='调整左侧区域大小')
        await expect(resize).to_have_attribute('aria-valuenow', '310')
        await resize.press('ArrowRight')
        await expect(resize).to_have_attribute('aria-valuenow', '330')
        bounds = await resize.bounding_box()
        assert bounds is not None
        x, y = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x + 24, y, steps=4)
        await page.mouse.up()
        await expect(resize).to_have_attribute('aria-valuenow', '354')
        state = await page.evaluate('(key) => JSON.parse(localStorage.getItem(key))', key)
        assert state['version'] == 2 and state['regions']['left']['size'] == 354

        right = dock.locator('[data-side="right"]')
        left_rail = dock.locator('[data-side="left"] [data-dock-rail]')
        await right.get_by_role('button', name='待办', exact=True).drag_to(left_rail)
        await expect(left_rail.get_by_role('button', name='待办', exact=True)).to_be_visible()
        await expect(dock.locator('[data-dock-tool="todos"] .todo-panel')).to_be_visible()

        await dock.get_by_role('button', name='资源管理器', exact=True).click(button='right')
        menu = page.get_by_role('menu', name='资源管理器工具菜单')
        await menu.get_by_role('menuitem', name='移动', exact=False).press('ArrowRight')
        await menu.get_by_role('menuitem', name='右侧', exact=True).click()
        await expect(dock.locator('[data-side="right"] [data-dock-tool="files"]')).to_be_visible()
        assert await original_row.evaluate('(el) => el.isConnected && el.closest(\'[data-side="right"]\') !== null')

        await page.set_viewport_size({'width': 390, 'height': 790})
        tabs = dock.get_by_role('navigation', name='工作台工具')
        await tabs.get_by_role('button', name='资源管理器', exact=True).click()
        await expect(row).to_be_visible()
        assert await dock.evaluate("el => el.getBoundingClientRect().height > innerHeight * 0.7")
        assert await original_row.evaluate('(el) => el.isConnected && el.closest(".mobile-tool-panel") !== null')
        await dock.get_by_role('button', name='关闭工具').click()
        await expect(row).to_be_hidden()
        await expect(tabs.get_by_role('button', name='资源管理器', exact=True)).to_be_focused()

        await page.set_viewport_size({'width': 1280, 'height': 860})
        await page.reload(wait_until='domcontentloaded')
        await expect(dock.locator('[data-side="right"] [data-dock-tool="files"]')).to_be_visible(timeout=35000)
        await expect(row).to_be_visible()
    finally:
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 860})
            legacy_requests = []
            page_errors = []
            page.on('request', lambda request: legacy_requests.append(request.url)
                    if VUE_RUNTIME.search(request.url) and not urlsplit(request.url).path.endswith('.css') else None)
            page.on('pageerror', lambda error: page_errors.append(str(error)))
            ready = asyncio.Event()
            reads, chunks = await attach(page, ready=ready)
            await page.goto(BASE + PATH + '?doc=1&ui=1&keep=1#canvas', wait_until='domcontentloaded')
            await expect(page.locator('[data-graph-react-route]')).to_be_visible(timeout=25000)
            await expect(page.get_by_text('正在加载图文件工作区…')).to_be_visible()
            assert not reads
            ready.set()
            frame = page.locator('iframe.project-graph-frame:not(.pending)')
            await frame.wait_for(timeout=60000)
            assert chunks
            await expect(page.get_by_role('tab', name='图甲.prg', exact=True)).to_have_attribute('aria-selected', 'true')
            menu = page.get_by_role('menubar', name='工作区菜单')
            await menu.get_by_role('menuitem', name='窗口', exact=True).press('ArrowDown')
            async with page.expect_popup() as popup:
                await menu.get_by_role('menuitem', name='单独打开本页', exact=True).click()
            second_window = await popup.value
            await second_window.wait_for_load_state('domcontentloaded')
            assert await second_window.evaluate('location.hash') == '#canvas'
            await second_window.close()
            await page.get_by_role('treeitem', name='图乙.prg', exact=False).click()
            await expect(page).to_have_url(re.compile(r'doc=2.*ui=1.*keep=1.*#canvas$'))
            await expect(page.get_by_role('tab', name='图乙.prg', exact=True)).to_have_attribute('aria-selected', 'true')
            tools = page.locator('[data-side="right"] [data-dock-rail]')
            await tools.get_by_role('button', name='图库', exact=True).click()
            gallery = page.locator('[data-dock-tool="gallery"]')
            await expect(gallery.get_by_text('只读', exact=True)).to_be_visible()
            await expect(gallery.get_by_role('button', name='添加分组')).to_be_disabled()
            await tools.get_by_role('button', name='正文', exact=True).click()
            await expect(page.locator('[data-dock-tool="details"] .node-details')).to_be_visible()
            await menu.get_by_role('menuitem', name='AI', exact=True).click()
            await menu.get_by_role('menuitem', name='AI 任务队列', exact=True).click()
            queue = page.locator('.agent-queue')
            await expect(queue.get_by_text('当前账号只能查看', exact=False)).to_be_visible(timeout=20000)
            async with page.expect_response(lambda response: urlsplit(response.url).path.rstrip('/') == '/api/agent-tasks'):
                await page.get_by_role('button', name='刷新任务队列').click()
            assert all(method == 'GET' for _, method in reads), reads
            assert not legacy_requests, legacy_requests
            assert not page_errors, page_errors
            await page.close()
            await verify_sharing(browser)
            await verify_dock(browser)

            bare = await browser.new_page()
            await attach(bare)
            await bare.goto(BASE + PATH + '?doc=1&ui=0', wait_until='domcontentloaded')
            await bare.locator('iframe.project-graph-frame:not(.pending)').wait_for(timeout=60000)
            await expect(bare.get_by_role('menubar', name='工作区菜单')).to_have_count(0)
            await expect(bare.locator('[data-react-workbench-dock] [data-side="left"]')).to_be_hidden()
            await bare.close()

            denied = await browser.new_page()
            reads, chunks = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH + '?doc=1', wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access="denied"]')).to_be_visible(timeout=25000)
            assert not reads and not chunks
        finally:
            await browser.close()
    print('React graph route, dock persistence and mobile layout, deep links, sharing roles and permission denial passed')


if __name__ == '__main__':
    asyncio.run(main())
