"""Verify annotation route permissions and device handoff without game operations."""
import asyncio
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/fanxiu/data-annotation'
FEATURE = 'fanxiu.data-annotation'
API = re.compile(r'^(?:https?|wss?)://[^/]+/api(?:/|$)')
WORKSPACE = re.compile(r'/mountAnnotationWorkspace(?:-[^.]+)?\.(?:ts|js)(?:\?|$)')


async def attach(page, *, allowed=True, pause=None, asset_tree=None, allow_save=None, burst=False):
    reads, chunks = [], []
    await page.add_init_script("localStorage.setItem('token', 'annotation-routing-fixture')")
    page.on('request', lambda request: chunks.append(request.url) if WORKSPACE.search(request.url) else None)
    if pause is not None:
        async def hold(route):
            await pause.wait()
            await route.continue_()
        await page.route(WORKSPACE, hold)

    async def respond(route):
        url = urlsplit(route.request.url)
        if url.path == '/api/access/context':
            return await route.fulfill(json={
                'registry_version': 2, 'navigation_revision': 'annotation-fixture', 'items': [], 'overrides': {},
                'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 918, 'is_superuser': False},
                'effective_keys': [FEATURE] if allowed else [],
                'flat_items': {FEATURE: {'visible': allowed, 'effective_value': allowed}},
            })
        if url.path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'annotation-fixture', 'user_id': 918})
        if url.path == '/api/auth/me':
            return await route.fulfill(json={'id': 918, 'username': 'annotation-fixture', 'is_superuser': False})
        if url.path == '/api/auth/me/navigation-preferences':
            return await route.fulfill(json={})
        if url.path == '/api/devices/' or url.path.startswith('/api/fanxiu/'):
            reads.append((url.path, route.request.method, parse_qs(url.query)))
        if url.path == '/api/devices/':
            return await route.fulfill(json=[
                {'id': 'alpha', 'device_id': 'host-a', 'name': '设备甲', 'mode': 'local'},
                {'id': 'beta', 'device_id': 'host-b', 'name': '设备乙', 'mode': 'remote'},
            ])
        if url.path == '/api/fanxiu/data-annotation/asset-tree':
            if route.request.method == 'PUT':
                if not allow_save or not allow_save.is_set():
                    return await route.fulfill(status=409, json={'detail': '模拟修订冲突'})
                return await route.fulfill(json={'exists': True, 'revision': 'updated', 'updated_at': 1,
                                                'tree': route.request.post_data_json['tree']})
            return await route.fulfill(json={'exists': True, 'revision': 'fixture', 'tree': asset_tree or [], 'updated_at': 0})
        if burst and url.path == '/api/fanxiu/game-window2/burst/list':
            query = route.request.post_data_json
            assert query['entry_id'] == 'alpha' and query['page_size'] == 24
            return await route.fulfill(json={'ok': True, 'page': query['page'], 'page_size': 24, 'total': 49, 'items': []})
        return await route.fulfill(status=404, json={})

    await page.route(API, respond)
    await page.route_web_socket(API, lambda _: None)
    return reads, chunks


async def check_pending_draft(browser):
    page = await browser.new_page()
    allow_save = asyncio.Event()
    reads, _ = await attach(page, allow_save=allow_save,
                           asset_tree=[{'id': 'example-folder', 'type': 'folder', 'title': '模拟分组', 'children': []}])
    await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
    folder = page.locator('.asset-node-title').get_by_text('模拟分组', exact=True)
    await expect(folder).to_be_visible(timeout=25000)
    await folder.dblclick()
    dialog = page.get_by_role('dialog', name='重命名分组')
    await dialog.get_by_role('textbox').fill('保留的草稿')
    await dialog.get_by_role('button', name='保存', exact=True).click()
    await expect(page.locator('.asset-node-title').get_by_text('保留的草稿', exact=True)).to_be_visible()
    device = page.get_by_role('combobox', name='设备', exact=True)
    await device.select_option('beta')
    await expect(page.get_by_text('本页编辑已保留', exact=False)).to_be_visible()
    await expect(device).to_have_value('alpha')
    assert not any(query.get('entry_id') == ['beta'] for _, _, query in reads)
    allow_save.set()
    await device.select_option('beta')
    await expect(page).to_have_url(re.compile(r'entry_id=beta.*window=mumu'))
    await page.close()


async def check_scene_graph(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1120})
    await attach(page, asset_tree=[
        {'id': 'scene-a', 'type': 'image', 'title': '样本主场景', 'filename': '101.png', 'shapes': [
            {'id': 'button-a', 'title': '样本入口', 'x': 0.1, 'y': 0.1, 'w': 0.2, 'h': 0.2,
             'sceneJumpTarget': '102'},
        ]},
        {'id': 'scene-b', 'type': 'image', 'title': '样本目标场景', 'filename': '102.png', 'shapes': []},
    ])
    await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
    tree = page.locator('.asset-node-title')
    await tree.get_by_text('样本主场景', exact=True).click(timeout=25000)
    graph = page.locator('.scene-relation-graph')
    await graph.get_by_role('tab', name='跳转流转').click()
    target = graph.get_by_text(re.compile('样本目标场景'))
    await expect(target).to_be_visible()
    edge = graph.locator('path.react-flow__edge-path')
    await expect(edge).to_have_attribute('d', re.compile(r'^M\s+.*\s+L\s+'), timeout=25000)
    await page.wait_for_function("""() => {
        const graph = document.querySelector('.scene-relation-flow')
        if (!graph) return false
        const bounds = graph.getBoundingClientRect()
        const nodes = [...graph.querySelectorAll('.react-flow__node')].map(node => node.getBoundingClientRect())
        if (nodes.length !== 2) return false
        const left = Math.min(...nodes.map(rect => rect.left))
        const right = Math.max(...nodes.map(rect => rect.right))
        const top = Math.min(...nodes.map(rect => rect.top))
        const bottom = Math.max(...nodes.map(rect => rect.bottom))
        return left >= bounds.left && right <= bounds.right && top >= bounds.top && bottom <= bounds.bottom
            && Math.abs(left + right - bounds.left - bounds.right) < 6
            && Math.abs(top + bottom - bounds.top - bounds.bottom) < 6
    }""")
    if screenshot := os.environ.get('CODEYUN_ANNOTATION_GRAPH_SCREENSHOT'):
        await graph.screenshot(path=Path(screenshot), animations='disabled')
    viewport = graph.locator('.react-flow__viewport')
    fitted_transform = await viewport.evaluate('element => element.style.transform')
    await graph.locator('.react-flow__controls-zoomout').click()
    await expect(viewport).not_to_have_attribute('style', re.compile(re.escape(fitted_transform)))
    await graph.locator('.react-flow__controls-fitview').click()
    await expect(viewport).to_have_attribute('style', re.compile(re.escape(fitted_transform)))
    position = await edge.evaluate("""path => {
        const {x, y} = path.getPointAtLength(path.getTotalLength() / 2)
        const point = new DOMPoint(x, y).matrixTransform(path.getScreenCTM())
        return [point.x, point.y]
    }""")
    await page.mouse.click(*position)
    current = page.locator('.el-tree-node.is-current .asset-node-title')
    await expect(current.get_by_text('样本目标场景', exact=True)).to_be_visible()
    await expect(graph.get_by_role('tab', name='跳转流转')).to_have_attribute('aria-selected', 'true')
    await graph.get_by_text(re.compile('样本主场景')).click()
    await expect(current.get_by_text('样本主场景', exact=True)).to_be_visible()
    await page.close()


async def check_burst_pagination(browser):
    page = await browser.new_page()
    try:
        reads, _ = await attach(page, burst=True)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        await page.get_by_role('button', name='连拍管理').click(timeout=25000)
        dialog = page.get_by_role('dialog', name='连拍管理')
        pager = dialog.get_by_role('navigation', name='分页')
        await expect(pager.get_by_text('每页 24 条')).to_be_visible()
        await expect(pager.get_by_role('button', name='当前页 1，共 3 页')).to_be_visible()
        async with page.expect_response(lambda response: response.url.endswith('/burst/list')
                                        and response.request.post_data_json['page'] == 2) as listing:
            await pager.get_by_role('button', name='下一页').click()
        assert (await listing.value).ok
        await expect(pager.get_by_role('button', name='当前页 2，共 3 页')).to_be_visible()
        assert all(method == 'GET' or path.endswith('/burst/list') for path, method, _ in reads)
    finally:
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page()
            release = asyncio.Event()
            reads, chunks = await attach(page, pause=release)
            await page.goto(BASE + PATH + '?entry_id=alpha&keep=1#editor', wait_until='domcontentloaded')
            device = page.get_by_role('combobox', name='设备', exact=True)
            await expect(device).to_have_value('alpha', timeout=25000)
            assert not any('asset-tree' in path for path, _, _ in reads)
            release.set()
            mode = page.get_by_role('combobox', name='模式', exact=True)
            await expect(mode).to_have_value('off', timeout=25000)
            await expect(page.get_by_label('画面裁边')).to_have_value('0,0,0,0')
            assert chunks
            await device.select_option('beta')
            await expect(page).to_have_url(re.compile(r'entry_id=beta.*keep=1.*#editor$'))
            await expect(mode).to_have_value('off', timeout=25000)
            for _ in range(60):
                if any(path.endswith('asset-tree') and query.get('entry_id') == ['beta'] for path, _, query in reads):
                    break
                await asyncio.sleep(0.05)
            else:
                raise AssertionError('The selected device did not own the asset read')
            assert sum(path == '/api/devices/' for path, _, _ in reads) == 1
            assert not any('stream-token' in path or method != 'GET' for path, method, _ in reads)
            await page.get_by_role('button', name='Kernel 调度器').click()
            await expect(page).to_have_url(re.compile(r'/fanxiu/kernel-scheduler\?.*entry_id=beta.*keep=1'))
            await page.close()
            await check_pending_draft(browser)
            await check_scene_graph(browser)
            await check_burst_pagination(browser)

            outside = await browser.new_page()
            reads, chunks = await attach(outside)
            await outside.goto(BASE + PATH + '?entry_id=other', wait_until='domcontentloaded')
            await expect(outside.get_by_role('alert').filter(has_text='无法访问指定设备')).to_be_visible(timeout=25000)
            assert not chunks and all(path == '/api/devices/' for path, _, _ in reads)
            await outside.close()

            denied = await browser.new_page()
            reads, chunks = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until='domcontentloaded')
            await expect(denied.locator('[data-page-access="denied"]')).to_be_visible(timeout=25000)
            assert not reads and not chunks
        finally:
            await browser.close()
    print('Annotation route permissions, device handoff, draft protection and scene graph passed')


if __name__ == '__main__':
    asyncio.run(main())
