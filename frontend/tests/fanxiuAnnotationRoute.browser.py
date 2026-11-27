"""Verify annotation route permissions and device handoff without game operations."""
import asyncio
import json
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
            return await route.fulfill(json={'ok': True, 'page': query['page'], 'page_size': 24, 'total': 49,
                                            'items': [{'filename': f"frame-{query['page']}.png"}]})
        if burst and url.path == '/api/fanxiu/game-window2/burst/image':
            assert parse_qs(url.query)['entry_id'] == ['alpha']
            return await route.fulfill(content_type='image/svg+xml',
                                       body='<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>')
        if burst and url.path == '/api/fanxiu/game-window2/burst/clear':
            assert route.request.method == 'POST'
            assert route.request.post_data_json == {'entry_id': 'alpha'}
            return await route.fulfill(json={'ok': True, 'cleared': 49})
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
    separator = page.get_by_role('separator', name='图结构高度')
    await separator.scroll_into_view_if_needed()
    bounds = await separator.bounding_box()
    assert bounds
    x, y = bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y + 36, steps=6)
    await page.mouse.up()
    await expect(graph).to_have_css('height', '260px')
    await page.reload(wait_until='domcontentloaded')
    await tree.get_by_text('样本主场景', exact=True).click(timeout=25000)
    await expect(graph).to_have_css('height', '260px')
    await expect(graph.get_by_role('tab', name='跳转流转')).to_have_attribute('aria-selected', 'true')
    await page.close()


async def check_burst_pagination(browser):
    page = await browser.new_page()
    second_requested = asyncio.Event()
    release_second = asyncio.Event()

    def is_second(request):
        return request.url.endswith('/burst/list') and request.post_data_json['page'] == 2

    async def defer_second(route):
        if is_second(route.request):
            second_requested.set()
            await release_second.wait()
        await route.fallback()

    try:
        reads, _ = await attach(page, burst=True)
        await page.route('**/burst/list', defer_second)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        await page.get_by_role('button', name='连拍管理').click(timeout=25000)
        dialog = page.get_by_role('dialog', name='连拍管理')
        await expect(dialog).to_have_js_property('open', True)
        pager = dialog.get_by_role('navigation', name='分页')
        await expect(pager.get_by_text('每页 24 条')).to_be_visible()
        first = pager.get_by_role('button', name='当前页 1，共 3 页')
        await expect(first).to_be_visible()
        await expect(dialog.get_by_role('img', name='frame-1.png')).to_be_visible()
        selected = dialog.get_by_role('checkbox', name='frame-1.png')
        save = dialog.get_by_role('button', name='保存选中')
        await expect(save).to_be_disabled()
        await dialog.get_by_role('img', name='frame-1.png').click()
        await expect(selected).to_be_checked()
        await expect(save).to_be_enabled()
        await selected.focus()
        await selected.press('Space')
        await expect(save).to_be_disabled()
        clear = dialog.get_by_role('button', name='清空')
        await clear.click()
        confirmation = page.get_by_role('dialog', name='清空连拍')
        await expect(confirmation.get_by_text('清空全部连拍缓存？')).to_be_visible()
        await confirmation.get_by_role('button', name='Cancel', exact=True).click()
        await expect(clear).to_be_focused()
        await clear.click()
        await expect(confirmation).to_be_visible()
        await page.mouse.click(40, 40)
        await expect(confirmation).to_be_hidden()
        await expect(dialog).to_be_visible()
        await pager.get_by_role('button', name='下一页').click()
        await asyncio.wait_for(second_requested.wait(), timeout=5)
        second = pager.get_by_role('button', name='当前页 2，共 3 页')
        await second.dblclick()
        page_field = pager.get_by_role('textbox', name='当前页，共 3 页')
        await page_field.fill('3')
        await page_field.press('Enter')
        await expect(dialog.get_by_role('img', name='frame-3.png')).to_be_visible()
        async with page.expect_response(lambda response: is_second(response.request)) as listing:
            release_second.set()
        response = await listing.value
        assert response.ok
        await response.body()
        await page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
        await expect(dialog.get_by_role('img', name='frame-3.png')).to_be_visible()
        assert sum(path.endswith('/burst/list') for path, _, _ in reads) == 3

        await clear.click()
        await expect(confirmation).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(confirmation).to_be_hidden()
        await expect(dialog).to_be_visible()
        assert all(method == 'GET' or path.endswith('/burst/list') for path, method, _ in reads)

        await clear.click()
        await expect(confirmation.get_by_role('button', name='OK', exact=True)).to_be_focused()
        async with page.expect_response(lambda response: response.url.endswith('/burst/clear')) as cleared:
            await page.keyboard.press('Enter')
        assert (await cleared.value).ok
        await expect(confirmation).to_be_hidden()
        await expect(dialog.get_by_text('暂无连拍缓存')).to_be_visible()
        await expect(dialog.get_by_text('已清空 49 张')).to_be_visible()
        await expect(clear).to_be_disabled()
        await page.keyboard.press('Escape')
        await expect(dialog).to_be_hidden()
        assert sum(path.endswith('/burst/clear') for path, _, _ in reads) == 1
    finally:
        release_second.set()
        await page.close()


async def check_macro_settings(browser):
    page = await browser.new_page()
    key = 'fanxiu.dataAnnotation.gameMacro.config.v1'
    legacy = {'version': 1, 'defaultShapeSize': 62, 'recordRealDragDuration': False,
              'defaultDragDurationMs': 300, 'annotationMode': 'ai'}
    await page.add_init_script(f"""
        if (!sessionStorage.getItem('macro-fixture-seeded')) {{
            localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(legacy))});
            sessionStorage.setItem('macro-fixture-seeded', '1');
        }}
    """)
    try:
        reads, _ = await attach(page)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        opener = page.get_by_role('button', name='录制宏配置', exact=True)
        await opener.click(timeout=25000)
        dialog = page.get_by_role('dialog', name='录制宏配置')
        await expect(dialog).to_have_js_property('open', True)
        size = dialog.get_by_role('spinbutton', name='默认尺寸')
        mode = dialog.get_by_role('combobox', name='拖拽耗时模式')
        duration = dialog.get_by_role('spinbutton', name='固定耗时 ms')
        annotation = dialog.get_by_role('combobox', name='标注模式')
        await expect(size).to_have_value('62')
        await expect(mode).to_have_value('fixed')
        await expect(duration).to_have_value('1500')
        await expect(annotation).to_have_value('ai')

        await size.fill('241')
        await size.press('Tab')
        await expect(size).to_have_value('240')
        await size.fill('63')
        await size.press('ArrowUp')
        await expect(size).to_have_value('65')
        await duration.fill('700')
        await duration.press('Tab')
        await mode.select_option('real')
        await expect(duration).to_have_count(0)
        await mode.select_option('fixed')
        await expect(duration).to_have_value('700')
        await annotation.select_option('simple')
        await page.keyboard.press('Escape')
        await expect(dialog).to_be_hidden()
        await expect(opener).to_be_focused()
        assert await page.evaluate('(key) => JSON.parse(localStorage.getItem(key))', key) == {
            'version': 2, 'defaultShapeSize': 65, 'dragDurationMode': 'fixed',
            'defaultDragDurationMs': 700, 'annotationMode': 'simple',
        }
        await page.reload(wait_until='domcontentloaded')
        await opener.click(timeout=25000)
        await expect(size).to_have_value('65')
        await expect(duration).to_have_value('700')
        await expect(annotation).to_have_value('simple')
        assert all(method == 'GET' for _, method, _ in reads)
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
            await check_macro_settings(browser)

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
    print('Annotation permissions, device handoff, drafts, scene graph, burst management and macro settings passed')


if __name__ == '__main__':
    asyncio.run(main())
