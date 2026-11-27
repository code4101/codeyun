"""Verify annotation route permissions and device handoff without game operations."""
import asyncio
from base64 import b64decode
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect
from PIL import Image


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
    await folder.click(button='right')
    await page.locator('.asset-context-menu').get_by_role('button', name='删除', exact=True).click()
    confirm = page.get_by_role('dialog', name='删除节点')
    await expect(confirm.get_by_text('删除“模拟分组”？')).to_be_visible()
    await page.keyboard.press('Escape')
    await expect(confirm).to_be_hidden()
    await expect(folder).to_be_visible()
    assert not any(method == 'PUT' for _, method, _ in reads)
    await folder.dblclick()
    dialog = page.get_by_role('dialog', name='重命名分组')
    field = dialog.get_by_role('textbox')
    await expect(field).to_be_focused()
    assert await field.evaluate('(input) => [input.selectionStart, input.selectionEnd]') == [0, 4]
    await field.fill('  ')
    await field.press('Enter')
    await expect(dialog.get_by_role('alert')).to_have_text('请输入分组名称')
    await field.fill('保留的草稿')
    await field.press('Enter')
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


async def check_asset_tree(browser):
    page = await browser.new_page()
    allow_save = asyncio.Event()
    allow_save.set()
    assets = [
        {'id': 'group-a', 'type': 'folder', 'title': '分组甲', 'children': [
            {'id': 'asset-101', 'type': 'image', 'title': '测试入口', 'filename': '101.png'},
            {'id': 'asset-1011', 'type': 'image', 'title': '测试分支', 'filename': '1011.png'},
        ]},
        {'id': 'group-b', 'type': 'folder', 'title': '分组乙', 'children': []},
    ]
    try:
        reads, _ = await attach(page, asset_tree=assets, allow_save=allow_save)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        tree = page.get_by_role('tree', name='资产树', exact=True)
        group_a = tree.locator('[data-key="group-a"]')
        group_b = tree.locator('[data-key="group-b"]')
        entry = tree.locator('[data-key="asset-101"]')
        branch = tree.locator('[data-key="asset-1011"]')
        await expect(entry).to_be_visible(timeout=25000)
        await page.get_by_role('button', name='全部折叠资产树').click()
        await expect(entry).to_have_count(0)
        search = page.get_by_placeholder('编号/名称')
        await search.fill('#101')
        await expect(group_a).to_have_attribute('aria-expanded', 'true')
        await expect(entry).to_be_visible()
        await expect(branch).to_have_count(0)
        await expect(group_b).to_have_count(0)
        await page.get_by_role('button', name='清空搜索').click()
        await expect(search).to_have_value('')
        await expect(search).to_be_focused()
        await entry.focus()
        await entry.press('ArrowDown')
        await expect(branch).to_be_focused()
        await expect(branch).to_have_attribute('aria-selected', 'true')
        await branch.click(button='right')
        await expect(page.locator('.asset-context-menu').get_by_role('button', name='删除', exact=True)).to_be_visible()
        await search.click()

        bounds = await branch.bounding_box()
        await group_a.drag_to(branch, target_position={'x': 24, 'y': round(bounds['height'] / 2)})
        await expect(group_a).to_have_attribute('aria-level', '1')
        assert not any(method == 'PUT' for _, method, _ in reads)

        bounds = await group_b.bounding_box()
        async with page.expect_request(lambda req: '/asset-tree' in req.url and req.method == 'PUT') as saved:
            await branch.drag_to(group_b, target_position={'x': 24, 'y': round(bounds['height'] / 2)})
        payload = (await saved.value).post_data_json
        assert payload['entry_id'] == 'alpha' and payload['base_revision'] == 'fixture'
        by_group = {group['id']: [child['id'] for child in group['children']] for group in payload['tree']}
        assert by_group == {'group-a': ['asset-101'], 'group-b': ['asset-1011']}
        await group_b.click()
        await expect(branch).to_be_visible()
        await expect(branch).to_have_attribute('aria-level', '2')
        await search.fill('#101')
        await search.press('Enter')
        await expect(entry).to_have_attribute('aria-selected', 'true')
        await search.fill('')
        await page.get_by_role('combobox', name='资产树视图').select_option('scene')
        await expect(page.get_by_role('button', name='新建分组')).to_have_count(0)
        await expect(tree.locator('[data-key="__frame_layer_3__"]')).to_be_visible()
        await expect(branch).to_have_attribute('draggable', 'false')
    finally:
        await page.close()


async def check_detail_trees(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1000})
    allow_save = asyncio.Event()
    allow_save.set()
    assets = [{
        'id': 'sheet', 'type': 'image', 'title': '树视图样本', 'filename': '101.png', 'width': 320, 'height': 240,
        'shapes': [
            {'id': 'group', 'kind': 'group', 'title': '标注组', 'children': [
                {'id': 'first', 'kind': 'rect', 'title': '第一个框', 'x': .1, 'y': .1, 'w': .3, 'h': .3},
            ]},
            {'id': 'last', 'kind': 'rect', 'title': '另一个框', 'x': .5, 'y': .5, 'w': .2, 'h': .2},
        ],
    }]
    report = {
        'ok': True, 'entry_id': 'alpha', 'asset_tree_updated_at': 1,
        'summary': {'node_count': 2, 'edge_count': 0, 'issue_count': 2, 'category_counts': {'observed': 2}},
        'matrix': {'node_count': 2, 'expected_node_count': 2, 'edge_count': 0,
                   'ignored_self_loop_count': 0, 'cache_hit': True},
        'categories': [{'id': 'observed', 'label': '待检查', 'count': 2}],
        'issues': [
            {'id': 'example', 'category': 'observed', 'severity': 'warning', 'label': '样本异常甲',
             'node_ids': [], 'edges': []},
            {'id': 'extra', 'category': 'observed', 'severity': 'warning', 'label': '样本异常乙',
             'node_ids': [], 'edges': []},
        ],
    }

    recomputes = asyncio.Event()
    finish_recompute = asyncio.Event()

    async def recognition(route):
        params = parse_qs(urlsplit(route.request.url).query)
        assert params['entry_id'] == ['alpha'] and params['layer'] == ['2']
        if params['recompute'] == ['true']:
            recomputes.set()
            await finish_recompute.wait()
        return await route.fulfill(json=report)

    try:
        reads, _ = await attach(page, asset_tree=assets, allow_save=allow_save)
        await page.route('**/api/fanxiu/data-annotation/recognition-ops?*', recognition)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        shape = page.get_by_role('tree', name='形状树')
        group = shape.locator('[data-key="group"]')
        first = shape.locator('[data-key="first"]')
        last = shape.locator('[data-key="last"]')
        await expect(first).to_be_visible(timeout=25000)
        await group.get_by_text('标注组', exact=True).click()
        await expect(group).to_have_attribute('aria-expanded', 'false')
        await expect(first).to_have_count(0)
        await group.get_by_text('标注组', exact=True).click()
        await first.click()
        await last.click(modifiers=['Shift'])
        await expect(shape.locator('.shape-tree-node.is-selected')).to_have_count(2)
        await last.click(button='right')
        await expect(page.locator('.shape-context-menu').get_by_role('button', name='复制', exact=True)).to_be_enabled()
        await page.get_by_role('combobox', name='模式', exact=True).click()
        await page.keyboard.press('Escape')

        await group.drag_to(first, target_position={'x': 24, 'y': 13})
        await expect(group).to_have_attribute('aria-level', '1')
        assert not any(method == 'PUT' for _, method, _ in reads)
        async with page.expect_request(lambda req: '/asset-tree' in req.url and req.method == 'PUT') as saved:
            await last.drag_to(group, target_position={'x': 24, 'y': 13})
        payload = (await saved.value).post_data_json
        assert payload['entry_id'] == 'alpha' and payload['base_revision'] == 'fixture'
        [saved_group] = payload['tree'][0]['shapes']
        assert saved_group['id'] == 'group'
        assert [child['id'] for child in saved_group['children']] == ['first', 'last']
        await expect(last).to_have_attribute('aria-level', '2')

        await page.get_by_role('combobox', name='资产树视图').select_option('recognitionOps')
        ops = page.get_by_role('tree', name='识别运维树')
        category = ops.locator('[data-key="category:observed"]')
        issue = ops.get_by_role('treeitem', name='样本异常甲')
        await expect(issue).to_be_visible()
        await expect(page.get_by_placeholder('编号/名称')).to_have_count(0)
        recompute = page.get_by_role('button', name='重算脏节点')
        await expect(page.get_by_text('缓存 2节点', exact=True)).to_be_visible()
        await recompute.click()
        await asyncio.wait_for(recomputes.wait(), timeout=5)
        await expect(recompute).to_be_disabled()
        await expect(recompute).to_have_attribute('aria-busy', 'true')
        finish_recompute.set()
        await expect(recompute).to_be_enabled()
        await category.locator('.annotation-tree-caret').click()
        await expect(issue).to_have_count(0)
        await category.locator('.annotation-tree-caret').click()
        await issue.click()
        await expect(issue).to_have_attribute('aria-selected', 'true')
        await expect(page.locator('.annotation-workbench-head').get_by_text('样本异常甲', exact=True)).to_be_visible()
    finally:
        finish_recompute.set()
        await page.close()


async def check_workbench_details(browser, *, screenshots=None, width=1400, verify=True):
    page = await browser.new_page(viewport={'width': width, 'height': 1080})
    allow_save = asyncio.Event()
    allow_save.set()
    release_recompute = asyncio.Event()
    still = 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="90" height="160"%3E%3Crect width="90" height="160" fill="%23d9edf5"/%3E%3C/svg%3E'
    image = {'id': 'image', 'type': 'image', 'title': '工作台样本', 'filename': '101.jpg',
             'width': 320, 'height': 240, 'shapes': []}
    incident = {
        'id': 'stall', 'status': 'recovered_with_fallback', 'target_scene_id': 424, 'elapsed_seconds': 7,
        'trigger': {'label': '连续未到达目标'}, 'context': {'task': '返回主界面', 'cell_id': 'cell-a', 'kernel_generation': 0},
        'timeline': [{'index': 0, 'kind': 'fallback', 'recognized_scene_id': 12, 'recognized_score': 89.7,
                      'landing_scene_id': 424, 'before_frame': 'before.png', 'frame_similarity': 0},
                     {'index': 1, 'kind': 'tap', 'point': [10, 20], 'reason': '命中出口', 'after_frame': 'after.png'}],
        'frames': [{'path': 'crop.png', 'role': 'identity_crop', 'scene_id': 424, 'shape_title': '身份框'}],
        'frame_data_urls': {'before.png': still, 'after.png': still, 'crop.png': still},
        'diagnostic': {'candidates': [{'scene_id': 424, 'title': '返回', 'scene_score': 90}], 'ocr_texts': ['返回']},
    }
    ambiguity = {
        'id': 'tie', 'signature': '12-424', 'layer': 2, 'tied_scene_ids': [12, 424], 'occurrence_count': 2,
        'distinct_frame_count': 1, 'first_seen_at': '2026-11-27T09:00:00', 'last_seen_at': '2026-11-27T09:30:00',
        'selected_scene_counts': {'12': 2}, 'sample_frames': [
            {'sha256': 'fixture', 'path': 'tie.png', 'width': 90, 'height': 160, 'fallback_scene_id': 12},
        ], 'frame_data_urls': {'tie.png': still},
    }
    issues = [
        {'id': 'stall', 'label': '导航异常样本', 'incident': {'id': 'stall'}},
        {'id': 'tie', 'label': '识别并列样本', 'ambiguity': {'signature': '12-424'}},
    ]

    async def ops(route):
        return await route.fulfill(json={
            'ok': True, 'entry_id': 'alpha', 'asset_tree_updated_at': 1,
            'summary': {'node_count': 1, 'edge_count': 0, 'issue_count': 2, 'category_counts': {'observed': 2}},
            'matrix': {'node_count': 1, 'expected_node_count': 1, 'edge_count': 0,
                       'ignored_self_loop_count': 0, 'cache_hit': True},
            'categories': [{'id': 'observed', 'label': '待检查', 'count': 2}],
            'issues': [dict(issue, category='observed', severity='warning', node_ids=[], edges=[]) for issue in issues],
        })

    async def evidence(route):
        url = urlsplit(route.request.url)
        params = parse_qs(url.query)
        assert params['entry_id'] == ['alpha']
        if url.path.endswith('/incidents/stall'):
            return await route.fulfill(json={'ok': True, 'entry_id': 'alpha', 'incident': incident})
        if params['recompute'] == ['true']:
            await release_recompute.wait()
            result = dict(ambiguity, recompute={'status': 'fulfilled', 'score': 97, 'trace': []})
        else:
            result = ambiguity
        return await route.fulfill(json={'ok': True, 'entry_id': 'alpha', 'ambiguity': result})

    async def capture(locator, name):
        if screenshots:
            await locator.screenshot(path=screenshots / f'{name}-{width}.png', animations='disabled')

    try:
        await attach(page, asset_tree=[image], allow_save=allow_save)
        await page.route('**/api/fanxiu/data-annotation/recognition-ops?*', ops)
        await page.route('**/api/fanxiu/data-annotation/recognition-ops/*/*?*', evidence)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        header = page.locator('.annotation-workbench-head')
        parent = header.get_by_placeholder('424, 34')
        await expect(parent).to_be_visible(timeout=25000)
        await expect(header.get_by_text('JPG，建议重置 PNG')).to_be_visible()
        await capture(header, 'header')
        if verify:
            await header.get_by_role('checkbox', name='遮挡').check()
            await expect(header.get_by_role('checkbox', name='遮挡')).to_be_checked()
            assert await page.evaluate("localStorage.getItem('fanxiu.dataAnnotation.occlusionMaskEnabled.v1')") == 'true'
            async with page.expect_request(lambda r: r.method == 'PUT' and '/asset-tree' in r.url
                                           and r.post_data_json['tree'][0].get('parentSceneIds') == '424,34') as save:
                await parent.fill('424，101, 34, 424')
                await parent.press('Tab')
                await expect(parent).to_have_value('424,34')
            assert (await save.value).post_data_json['base_revision'] == 'fixture'

        await page.get_by_role('combobox', name='资产树视图').select_option('recognitionOps')
        await page.get_by_role('treeitem', name='导航异常样本').click()
        detail = page.locator('.navigation-incident-detail')
        await expect(detail.get_by_text('连续未到达目标')).to_be_visible()
        await expect(detail.get_by_text('#12 89%')).to_be_visible()
        await expect(detail.get_by_role('img', name='动作前真实帧')).to_be_visible()
        await capture(detail, 'incident')
        await detail.get_by_role('row').filter(has_text='0%').wait_for()
        await detail.get_by_role('row').last.click()
        await expect(detail.get_by_text('命中出口', exact=False)).to_be_visible()
        await expect(detail.get_by_role('img', name='动作后真实帧')).to_be_visible()
        await detail.get_by_text('识别候选与 OCR 证据').click()
        await expect(detail.get_by_role('img', name='身份框')).to_be_visible()
        await expect(detail.get_by_text('OCR：返回', exact=False)).to_be_visible()

        await page.get_by_role('treeitem', name='识别并列样本').click()
        recompute = detail.get_by_role('button', name='按当前资产重算')
        await expect(recompute).to_be_enabled()
        await expect(detail.get_by_role('img', name='识别并列现场原帧')).to_be_visible()
        await capture(detail, 'ambiguity')
        if verify:
            async with page.expect_request(lambda r: '/ambiguities/' in r.url and 'recompute=true' in r.url) as request:
                await recompute.click()
            assert '/ambiguities/12-424?' in (await request.value).url
            await expect(recompute).to_be_disabled()
            release_recompute.set()
            await detail.get_by_text('当前资产重算结果').click()
            await expect(detail.get_by_text('"score": 97', exact=False)).to_be_visible()
    finally:
        release_recompute.set()
        await page.close()


async def check_shape_inspector(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1080})
    allow_save = asyncio.Event()
    allow_save.set()
    assets = [{
        'id': 'inspector', 'type': 'image', 'title': '识别设置样本', 'filename': '101.png', 'width': 320, 'height': 240,
        'shapes': [
            {'id': 'box', 'kind': 'shape', 'title': '导向框', 'x': .1, 'y': .1, 'w': .3, 'h': .3},
            {'id': 'group', 'kind': 'group', 'title': '标注组'},
        ],
    }]

    def saves_title(request, title):
        return (request.method == 'PUT' and '/asset-tree' in request.url
                and request.post_data_json['tree'][0]['shapes'][0]['title'] == title)

    try:
        await attach(page, asset_tree=assets, allow_save=allow_save)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        panel = page.locator('.shape-fields')
        title = panel.get_by_placeholder('标题')
        await expect(title).to_have_value('导向框', timeout=25000)
        jump = panel.get_by_placeholder('17(3),18,-1')
        help_button = panel.get_by_role('button', name='查看场景跳转说明')
        await help_button.click()
        help_dialog = page.get_by_role('dialog', name='场景跳转说明')
        await expect(help_dialog.get_by_text('多个目标用英文逗号分隔。')).to_be_visible()
        await help_dialog.get_by_role('button', name='知道了').click()
        await expect(help_button).to_be_focused()
        load_settings = panel.get_by_role('button', name='窗口加载方向')
        popup = panel.locator('.shape-load-popover')
        async with page.expect_request(lambda request: saves_title(request, '导向框已验证')) as saved:
            await panel.get_by_role('button', name='图像：不要求').click()
            await panel.get_by_role('button', name='图像：必须命中').click()
            await expect(panel.get_by_role('button', name='图像：命中即定')).to_be_visible()
            await jump.fill('18，17(3)，18(2)')
            await jump.press('Tab')
            await expect(jump).to_have_value('17(3),18(2)')
            await load_settings.press('Enter')
            await expect(popup).to_be_visible()
            await popup.get_by_role('radio', name='整页（卡片）').check()
            await popup.get_by_role('radio', name='循环').check()
            await popup.get_by_role('radio', name='未知').check()
            await page.keyboard.press('Escape')
            await expect(popup).to_be_hidden()
            await panel.get_by_role('combobox', name='窗口加载方向').select_option('right')
            tolerance = panel.get_by_role('spinbutton', name='像素容差')
            await tolerance.fill('300')
            await tolerance.press('Tab')
            await expect(tolerance).to_have_value('255')
            await panel.get_by_role('checkbox', name='启用抖动校正').check()
            await panel.get_by_role('spinbutton', name='抖动半径').fill('8')
            await panel.get_by_placeholder('文本').fill('入口')
            await panel.get_by_role('combobox', name='OCR匹配方式').select_option('exact')
            await panel.get_by_role('combobox', name='OCR抠图策略').select_option('custom')
            await expect(panel.get_by_role('button', name='OCR抠图')).to_be_visible()
            await title.fill('导向框已验证')
        payload = (await saved.value).post_data_json
        assert payload['entry_id'] == 'alpha' and payload['base_revision'] in {'fixture', 'updated'}
        shape = payload['tree'][0]['shapes'][0]
        expected = {'sceneJumpTarget': '17(3),18(2)', 'loadDirection': 'right', 'loadMode': 'paged',
                    'loadBoundary': 'cyclic', 'loadInitialPosition': 'unknown', 'pixelTolerance': 255,
                    'jitterEnabled': True, 'jitterRadius': 8, 'imageMatchRole': 'optional',
                    'ocrText': '入口', 'ocrMatchMode': 'exact', 'ocrMaskMode': 'custom'}
        assert {key: shape[key] for key in expected} == expected

        async with page.expect_request(lambda request: saves_title(request, '使用加载默认值')) as defaults:
            await load_settings.click()
            await popup.get_by_role('radio', name='连续').check()
            await popup.get_by_role('radio', name='有限').check()
            await popup.get_by_role('radio', name='起始端').check()
            await page.keyboard.press('Escape')
            await title.fill('使用加载默认值')
        shape = (await defaults.value).post_data_json['tree'][0]['shapes'][0]
        assert all(key not in shape for key in ('loadMode', 'loadBoundary', 'loadInitialPosition'))
        await load_settings.click()
        await page.get_by_role('tree', name='形状树').get_by_text('标注组', exact=True).click()
        await expect(title).to_have_value('标注组')
        await expect(popup).to_have_count(0)
        await expect(panel.get_by_role('button', name='检测', exact=True)).to_have_count(0)
    finally:
        await page.close()


async def check_screenshot_preview(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1050})
    allow_save = asyncio.Event()
    allow_save.set()
    assets = [
        {'id': 'preview-one', 'type': 'image', 'title': '画布样本一', 'filename': '101.png', 'width': 320, 'height': 240,
         'shapes': [{'id': 'guide', 'kind': 'shape', 'title': '定位框', 'x': .15, 'y': .22, 'w': .42, 'h': .36}]},
        {'id': 'preview-two', 'type': 'image', 'title': '画布样本二', 'filename': '102.png', 'width': 320, 'height': 240,
         'shapes': []},
    ]
    previews = []

    async def image(route):
        query = parse_qs(urlsplit(route.request.url).query)
        assert query['entry_id'] == ['alpha']
        previews.append(query['filename'][0])
        if len(previews) == 1:
            return await route.fulfill(status=404, json={})
        return await route.fulfill(content_type='image/svg+xml', body=(
            '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="240">'
            '<rect width="320" height="240" fill="#0f172a"/></svg>'
        ))

    def asset_put(request):
        return request.method == 'PUT' and '/asset-tree' in request.url

    async def drag(bounds, dx, dy):
        x = bounds['x'] + bounds['width'] / 2
        y = bounds['y'] + bounds['height'] / 2
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x + dx, y + dy, steps=4)
        await page.mouse.up()

    try:
        reads, _ = await attach(page, asset_tree=assets, allow_save=allow_save)
        await page.route('**/api/fanxiu/data-annotation/image?*', image)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        preview = page.locator('.annotation-preview')
        wrap = preview.locator('.annotation-image-wrap')
        missing = preview.locator('.empty-image-surface.is-missing')
        await expect(missing).to_be_visible(timeout=25000)
        await missing.click(position={'x': 175, 'y': 15})
        await expect(preview.get_by_role('img', name='画布样本一')).to_be_visible()
        assert previews[:2] == ['101.png', '101.png']
        box = preview.locator('[data-shape-id="guide"]')
        await box.click(button='right')
        menu = page.locator('.shape-context-menu')
        await expect(menu.get_by_role('button', name='复制')).to_be_enabled()
        await menu.get_by_role('button', name='复制').click()
        await expect(menu).to_be_hidden()

        async with page.expect_request(asset_put) as moved:
            await drag(await box.bounding_box(), 14, 8)
        moved_box = (await moved.value).post_data_json['tree'][0]['shapes'][0]
        geometry = await wrap.bounding_box()
        assert abs(moved_box['x'] - (.15 + 14 / geometry['width'])) < .01
        assert abs(moved_box['y'] - (.22 + 8 / geometry['height'])) < .01

        async with page.expect_request(asset_put) as resized:
            await drag(await box.get_by_role('button', name='拖拽调整右下角').bounding_box(), 8, 5)
        resized_box = (await resized.value).post_data_json['tree'][0]['shapes'][0]
        assert abs(resized_box['w'] - (.42 + 8 / geometry['width'])) < .01
        assert abs(resized_box['h'] - (.36 + 5 / geometry['height'])) < .01

        await wrap.evaluate("node => node.addEventListener('pointerdown', event => { node.dataset.testPointer = event.pointerId }, {once:true})")
        x, y = geometry['x'] + 12, geometry['y'] + 12
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x + 12, y + 10)
        draft = preview.locator('.annotation-shape.is-draft')
        await expect(draft).to_be_visible()
        pointer = int(await wrap.get_attribute('data-test-pointer'))
        await page.evaluate("id => window.dispatchEvent(new PointerEvent('pointercancel', {pointerId: id}))", pointer)
        await page.mouse.up()
        await expect(draft).to_have_count(0)
        await expect(preview.locator('[data-shape-id]')).to_have_count(1)

        async with page.expect_request(asset_put) as created:
            await drag({'x': x, 'y': y, 'width': 0, 'height': 0}, 12, 10)
        saved_shapes = (await created.value).post_data_json['tree'][0]['shapes']
        assert len(saved_shapes) == 2 and saved_shapes[1]['title'] == 'shape 2'
        await preview.dispatch_event('wheel', {
            'clientX': geometry['x'] + geometry['width'] / 2, 'clientY': geometry['y'] + geometry['height'] / 2,
            'ctrlKey': True, 'deltaY': -120,
        })
        await expect(wrap).not_to_have_css('transform', 'matrix(1, 0, 0, 1, 0, 0)')
        before_pan = await wrap.evaluate("node => node.style.transform")
        await page.mouse.move(geometry['x'] + 70, geometry['y'] + 60)
        await page.mouse.down(button='middle')
        await page.mouse.move(geometry['x'] + 110, geometry['y'] + 85, steps=4)
        await page.mouse.up(button='middle')
        assert await wrap.evaluate("node => node.style.transform") != before_pan

        zoomed = await wrap.bounding_box()
        async with page.expect_request(asset_put) as zoom_move:
            await drag(await box.bounding_box(), 6, 5)
        zoom_box = (await zoom_move.value).post_data_json['tree'][0]['shapes'][0]
        assert abs(zoom_box['x'] - (resized_box['x'] + 6 / zoomed['width'])) < .01
        assert abs(zoom_box['y'] - (resized_box['y'] + 5 / zoomed['height'])) < .01

        point = await preview.evaluate("""node => {
            const bounds = node.getBoundingClientRect()
            for (const y of [.7, .45, .25]) for (const x of [.2, .8, .5]) {
                const clientX = bounds.left + bounds.width * x
                const clientY = bounds.top + bounds.height * y
                const hit = document.elementFromPoint(clientX, clientY)
                if (hit?.closest('.annotation-image-wrap') && !hit.closest('.annotation-shape')) return [clientX, clientY]
            }
        }""")
        assert point is not None
        x, y = point
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x + 10, y + 10)
        await expect(draft).to_be_visible()
        await page.get_by_role('tree', name='资产树', exact=True).get_by_text('画布样本二').evaluate("node => node.click()")
        await page.mouse.up()
        await expect(preview.get_by_role('img', name='画布样本二')).to_be_visible()
        await expect(preview.locator('.annotation-shape')).to_have_count(0)
        await expect(wrap).to_have_css('transform', 'matrix(1, 0, 0, 1, 0, 0)')
        assert sum(method == 'PUT' for _, method, _ in reads) == 4
    finally:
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
    current = page.get_by_role('tree', name='资产树', exact=True).locator('[aria-selected="true"] .asset-node-title')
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
        spinner = dialog.get_by_role('button', name='刷新').locator('svg')
        await expect(spinner).to_be_visible()
        assert await spinner.evaluate('(icon) => icon.getBoundingClientRect().width < 24')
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


async def check_image_compare(browser):
    page = await browser.new_page(viewport={'width': 1200, 'height': 1000})
    capture_pending = asyncio.Event()
    release_capture = asyncio.Event()
    capture_count = 0
    asset = {'id': 'compare', 'type': 'image', 'title': '对比样本', 'filename': '101.png',
             'width': 240, 'height': 420, 'shapes': []}

    def image(color):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="420">'
                f'<rect width="240" height="420" fill="{color}"/>'
                '<rect x="46" y="90" width="60" height="80" fill="#f8fafc"/></svg>')

    async def capture(route):
        nonlocal capture_count
        capture_count += 1
        assert route.request.post_data_json['entry_id'] == 'alpha'
        if capture_count == 1:
            capture_pending.set()
            await release_capture.wait()
        await route.fulfill(content_type='image/svg+xml', body=image('#1e1b4b'))

    try:
        await attach(page, asset_tree=[asset])
        await page.route('**/api/fanxiu/data-annotation/image?*',
                         lambda route: route.fulfill(content_type='image/svg+xml', body=image('#172554')))
        await page.route('**/api/fanxiu/game-window2/screencap', capture)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        await page.locator('.asset-node-title').get_by_text('对比样本', exact=True).click(timeout=25000)
        opener = page.get_by_role('button', name='图片对比', exact=True)
        await opener.click()
        dialog = page.get_by_role('dialog', name='图片对比')
        await expect(dialog).to_have_js_property('open', True)
        await asyncio.wait_for(capture_pending.wait(), timeout=10)
        async with page.expect_event('requestfailed', timeout=10000,
                                     predicate=lambda req: req.url.endswith('/screencap')) as canceled:
            await page.keyboard.press('Escape')
        assert 'ERR_ABORTED' in (await canceled.value).failure
        release_capture.set()
        await expect(dialog).to_be_hidden()
        await expect(opener).to_be_focused()

        await opener.click()
        canvas = dialog.locator('canvas')
        await expect(canvas.first).to_have_attribute('width', '240')
        await expect(canvas.last).to_have_attribute('height', '420')
        assert capture_count == 2

        async def pixels():
            return await canvas.evaluate_all('(nodes) => nodes.map(node => node.toDataURL())')

        initial = await pixels()
        await canvas.first.dispatch_event('wheel', {'deltaY': -120, 'clientX': 210, 'clientY': 410})
        zoomed = await pixels()
        assert all(a != b for a, b in zip(initial, zoomed, strict=True))
        reset = dialog.get_by_role('button', name='重置视图')
        await reset.click()
        assert await pixels() == initial

        pane = await canvas.first.bounding_box()
        x, y = pane['x'] + 80, pane['y'] + 100
        await page.mouse.move(x, y)
        await dialog.locator('h2').focus()
        await page.keyboard.down('Space')
        await page.mouse.down()
        await page.mouse.move(x + 65, y + 45, steps=4)
        await page.mouse.up()
        await page.keyboard.up('Space')
        shifted = await pixels()
        assert all(a != b for a, b in zip(initial, shifted, strict=True))
        await reset.click()
        assert await pixels() == initial

        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x + 65, y + 45, steps=4)
        await page.mouse.up()
        await reset.click()
        marked = await pixels()
        assert all(a != b for a, b in zip(initial, marked, strict=True))
        await dialog.get_by_role('button', name='清空矩形').click()
        assert await pixels() == initial
    finally:
        release_capture.set()
        await page.close()


async def check_shape_mask(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1050})
    ready = asyncio.Event()
    release = asyncio.Event()
    allow_save = asyncio.Event()
    allow_save.set()
    shape = {'id': 'mask-shape', 'title': '抠图区域', 'x': 0.15, 'y': 0.18, 'w': 0.55, 'h': 0.4}
    asset = {'id': 'mask-image', 'type': 'image', 'title': '抠图样本', 'filename': '101.png',
             'width': 240, 'height': 420, 'shapes': [shape]}
    reference = ('<svg xmlns="http://www.w3.org/2000/svg" width="240" height="420">'
                 '<rect width="240" height="420" fill="#2563eb"/></svg>')

    async def remove_background(route):
        data = route.request.post_data_json
        assert data['model'] == 'isnet-general-use'
        assert data['image_data_url'].startswith('data:image/png;base64,')
        ready.set()
        await release.wait()
        await route.fulfill(json={})

    try:
        reads, _ = await attach(page, asset_tree=[asset], allow_save=allow_save)
        await page.route('**/api/fanxiu/data-annotation/image?*',
                         lambda route: route.fulfill(content_type='image/svg+xml', body=reference))
        await page.route('**/api/fanxiu/data-annotation/remove-background', remove_background)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        await page.locator('.asset-node-title').get_by_text('抠图样本', exact=True).click(timeout=25000)
        opener = page.get_by_role('button', name='抠图', exact=True)
        await opener.press('Enter')
        dialog = page.get_by_role('dialog', name='方框抠图', exact=True)
        await expect(dialog.get_by_role('img', name='抠图结果')).to_be_visible()
        await dialog.get_by_role('button', name='查看抠图说明').first.click()
        help_dialog = page.get_by_role('dialog', name='方框抠图说明')
        await expect(help_dialog.get_by_text('3. 检测效果')).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(help_dialog).to_be_hidden()
        await expect(dialog).to_be_visible()
        algorithm = dialog.get_by_role('combobox', name='抠图算法')
        await algorithm.select_option('ai')
        await dialog.get_by_role('button', name='执行').click()
        await asyncio.wait_for(ready.wait(), timeout=10)
        async with page.expect_event('requestfailed', timeout=10000,
                                     predicate=lambda req: req.url.endswith('/remove-background')) as aborted:
            await page.keyboard.press('Escape')
        assert 'ERR_ABORTED' in (await aborted.value).failure
        release.set()
        await expect(dialog).to_be_hidden()
        assert all(method != 'PUT' for _, method, _ in reads)

        await opener.press('Enter')
        await expect(dialog.get_by_role('img', name='抠图结果')).to_be_visible()
        await algorithm.select_option('difference')
        await dialog.get_by_role('combobox', name='采集模式').select_option('burst')
        await expect(dialog.get_by_role('button', name='开始')).to_be_enabled()
        await dialog.get_by_role('button', name='手动编辑').click()
        canvas = dialog.locator('canvas[aria-label="抠图画布"]')
        await expect(canvas).to_have_attribute('width', '396')
        await expect(canvas).to_be_focused()
        surface = await canvas.bounding_box()
        await page.mouse.move(surface['x'] + 45, surface['y'] + 85)
        await page.keyboard.down('Space')
        await page.mouse.down()
        await page.mouse.move(surface['x'] + 45, surface['y'] + 45, steps=4)
        await page.mouse.up()
        await page.keyboard.up('Space')
        assert await canvas.evaluate('(node) => node.parentElement.scrollTop') >= 35
        await canvas.evaluate('(node) => { node.parentElement.scrollTop = 0 }')
        await expect(dialog.get_by_role('button', name='撤销')).to_be_disabled()

        async def alpha():
            return await canvas.evaluate('(node) => node.getContext("2d").getImageData(36, 36, 1, 1).data[3]')

        assert await alpha() == 255
        await canvas.click(position={'x': 36, 'y': 36})
        assert await alpha() == 0
        await dialog.get_by_role('button', name='撤销').click()
        assert await alpha() == 255
        await dialog.get_by_role('button', name='重做').click()
        assert await alpha() == 0
        async with page.expect_response(lambda response: '/asset-tree' in response.url
                                        and response.request.method == 'PUT') as saved:
            await dialog.get_by_role('button', name='保存').click()
        response = await saved.value
        assert response.ok
        await expect(dialog).to_be_hidden()
        saved_shape = response.request.post_data_json['tree'][0]['shapes'][0]
        assert saved_shape['maskEnabled'] is True
        mask = saved_shape['alphaMask']
        assert (mask['width'], mask['height']) == (132, 168)
        with Image.open(BytesIO(b64decode(mask['dataUrl'].split(',', 1)[1]))) as png:
            assert png.convert('L').getpixel((12, 12)) == 0
            assert png.convert('L').getpixel((100, 100)) == 255
    finally:
        release.set()
        await page.close()


async def check_shape_tolerance(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1000})
    allow_save = asyncio.Event()
    allow_save.set()
    shape = {'id': 'tolerance-shape', 'title': '样本框', 'x': 0.15, 'y': 0.18, 'w': 0.55, 'h': 0.4}
    asset = {'id': 'tolerance-image', 'type': 'image', 'title': '容差样本', 'filename': '101.png',
             'width': 240, 'height': 420, 'shapes': [shape]}

    def frame(color):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="420">'
                f'<rect width="240" height="420" fill="{color}"/></svg>')

    def pixel(data_url):
        with Image.open(BytesIO(b64decode(data_url.split(',', 1)[1]))) as image:
            return image.convert('RGB').getpixel((0, 0))

    try:
        reads, _ = await attach(page, asset_tree=[asset], allow_save=allow_save)
        await page.route('**/api/fanxiu/data-annotation/image?*',
                         lambda route: route.fulfill(content_type='image/svg+xml', body=frame('#406080')))
        await page.route('**/api/fanxiu/game-window2/stream-token',
                         lambda route: route.fulfill(json={'token': 'fixture', 'expires_in_seconds': 300}))
        await page.route('**/api/fanxiu/game-window2/stream?*',
                         lambda route: route.fulfill(content_type='image/svg+xml', body=frame('#a020c0')))
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        await page.locator('.asset-node-title').get_by_text('容差样本', exact=True).click(timeout=25000)
        await page.get_by_role('combobox', name='模式', exact=True).select_option('live')
        await page.wait_for_function("() => document.querySelector('.stream-image')?.naturalWidth === 240")
        opener = page.get_by_role('button', name='容差', exact=True)
        await opener.press('Enter')
        dialog = page.get_by_role('dialog', name='方框容差', exact=True)
        await expect(dialog.get_by_role('img', name='最小值')).to_be_visible()
        await dialog.get_by_role('button', name='查看容差说明').click()
        help_dialog = page.get_by_role('dialog', name='方框容差说明')
        await expect(help_dialog.get_by_text('4. 组合关系')).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(help_dialog).to_be_hidden()
        await expect(dialog).to_be_visible()

        start = dialog.get_by_role('button', name='开始')
        pause = dialog.get_by_role('button', name='暂停')
        zero = dialog.get_by_text('采样 0 帧', exact=True)
        await start.click()
        await expect(zero).to_be_hidden()
        await pause.click()
        await expect(pause).to_be_disabled()
        count = dialog.get_by_text(re.compile(r'^采样 \d+ 帧$'))
        paused = await count.inner_text()
        await page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
        await expect(count).to_have_text(paused)
        await dialog.get_by_role('button', name='重置').click()
        await expect(zero).to_be_visible()
        await expect(dialog.get_by_role('img', name='最小值')).to_be_visible()
        await start.click()
        await expect(zero).to_be_hidden()
        await page.keyboard.press('Escape')
        await expect(dialog).to_be_hidden()
        assert all(method != 'PUT' for _, method, _ in reads)

        await opener.press('Enter')
        await expect(zero).to_be_visible()
        await expect(dialog.get_by_role('img', name='最小值')).to_be_visible()
        await start.click()
        await expect(zero).to_be_hidden()
        async with page.expect_request(lambda req: '/asset-tree' in req.url and req.method == 'PUT') as saved:
            await dialog.get_by_role('button', name='保存').click()
        await expect(dialog).to_be_hidden()
        saved_shape = (await saved.value).post_data_json['tree'][0]['shapes'][0]
        assert saved_shape['toleranceEnabled'] is True
        result = saved_shape['toleranceRange']
        assert (result['width'], result['height']) == (132, 168)
        assert pixel(result['minDataUrl']) == (64, 32, 128)
        assert pixel(result['maxDataUrl']) == (160, 96, 192)
    finally:
        await page.close()


async def check_shape_recognition(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1050})
    allow_save = asyncio.Event()
    allow_save.set()
    key = 'fanxiu.dataAnnotation.discriminatorGroups.v1'
    members = [{'imageId': 101, 'shapeId': 'shape-a', 'label': '状态甲'},
               {'imageId': 102, 'shapeId': 'shape-b', 'label': '状态乙'}]
    groups = [{'id': 'fixture-group', 'title': '样本区分组', 'syncBox': True, 'members': members}]
    shape = {'id': 'shape-a', 'title': '样本框', 'x': 0.15, 'y': 0.18, 'w': 0.55, 'h': 0.4,
             'imageMatchRole': 'required', 'discriminatorGroupId': 'fixture-group'}
    assets = [{'id': f'asset-{number}', 'type': 'image', 'title': title, 'filename': f'{number}.png',
               'width': 240, 'height': 420, 'shapes': [{**shape, 'id': shape_id, 'title': title + '框'}]}
              for number, title, shape_id in [(101, '区分样本', 'shape-a'), (102, '成员', 'shape-b'), (103, '候选', 'shape-c')]]

    def frame(color):
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="420">'
                f'<rect width="240" height="420" fill="{color}"/></svg>')

    async def saved_image(route):
        filename = parse_qs(urlsplit(route.request.url).query)['filename'][0]
        return await route.fulfill(content_type='image/svg+xml',
                                   body=frame('#2563eb' if filename == '101.png' else '#f97316'))

    async def match(route):
        box = {'x': 36, 'y': 76, 'w': 132, 'h': 168}
        preview = 'data:image/svg+xml,%3Csvg xmlns="http://www.w3.org/2000/svg" width="2" height="2"/%3E'
        return await route.fulfill(json={
            'ok': True, 'similarity': 92, 'score': 92, 'fixed_score': 92, 'box': box, 'current_box': box,
            'width': 240, 'height': 420, 'source_width': 240, 'source_height': 420,
            'match_debug': {'similarity': 92, 'score': 92, 'pixel_tolerance': 20, 'mask_coverage': 0.54,
                            'effective_pixel_count': 100, 'matched_pixel_count': 92, 'unmatched_pixel_count': 8,
                            'width': 2, 'height': 2, 'reference_masked_data_url': preview,
                            'current_masked_data_url': preview, 'mismatch_heatmap_data_url': preview},
        })

    try:
        await page.add_init_script(f'localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(groups))})')
        await attach(page, asset_tree=assets, allow_save=allow_save)
        await page.route('**/api/fanxiu/data-annotation/image?*', saved_image)
        await page.route('**/api/fanxiu/game-window2/stream-token',
                         lambda route: route.fulfill(json={'token': 'fixture', 'expires_in_seconds': 300}))
        await page.route('**/api/fanxiu/game-window2/stream?*',
                         lambda route: route.fulfill(content_type='image/svg+xml', body=frame('#2563eb')))
        await page.route('**/api/fanxiu/game-window2/match', match)
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        await page.locator('.asset-node-title').get_by_text('区分样本', exact=True).click(timeout=25000)
        await page.get_by_role('combobox', name='模式', exact=True).select_option('live')
        await page.wait_for_function("() => document.querySelector('.stream-image')?.naturalWidth === 240")
        opener = page.get_by_role('button', name='区分', exact=True)
        await opener.press('Enter')
        dialog = page.get_by_role('dialog', name='方框区分', exact=True)
        await expect(dialog.get_by_role('img', name='差异权重')).to_be_visible()
        await dialog.get_by_role('button', name='查看区分说明').click()
        help_box = page.get_by_role('dialog', name='方框区分说明')
        await expect(help_box.get_by_text('5. 实时判断')).to_be_visible()
        await page.keyboard.press('Escape')
        await expect(help_box).to_be_hidden()
        await dialog.get_by_role('button', name='开始').click()
        await expect(dialog.get_by_text(re.compile(r'^更像 #101'))).to_be_visible()
        await dialog.get_by_role('button', name='暂停').click()
        await dialog.get_by_role('spinbutton', name='添加状态').fill('103')
        await expect(dialog.get_by_role('combobox', name='选择 shape')).to_have_value('shape-c')
        await dialog.get_by_role('button', name='添加').click()
        added = dialog.locator('.shape-discriminator-member').filter(has_text='#103')
        await expect(added).to_be_visible()
        await added.get_by_role('button', name='删除状态').click()
        await expect(added).to_have_count(0)
        await dialog.get_by_role('textbox', name='组名').fill('已验证区分组')
        await dialog.get_by_text('同步框选', exact=True).click()
        await expect(dialog.get_by_role('checkbox', name='同步框选')).not_to_be_checked()
        await dialog.get_by_role('textbox', name='#102 状态名').fill('已验证成员')
        await dialog.get_by_role('button', name='保存').click()
        await expect(dialog).to_be_hidden()
        await page.wait_for_function("(key) => JSON.parse(localStorage.getItem(key))[0].title === '已验证区分组'", arg=key)
        stored = await page.evaluate('(key) => JSON.parse(localStorage.getItem(key))[0]', key)
        assert stored['syncBox'] is False
        assert stored['members'] == [members[0], {**members[1], 'label': '已验证成员'}]

        await page.get_by_role('button', name='检测', exact=True).click()
        await page.get_by_role('button', name='调试', exact=True).click(timeout=10000)
        debug = page.get_by_role('dialog', name='匹配调试')
        await expect(debug.get_by_text('相似度 92%')).to_be_visible()
        await expect(debug.get_by_text('遮罩 54%')).to_be_visible()
        await expect(debug.get_by_role('img')).to_have_count(3)
        await debug.get_by_role('button', name='关闭', exact=True).click()
        await expect(debug).to_be_hidden()
    finally:
        await page.close()


async def check_live_viewport(browser):
    page = await browser.new_page(viewport={'width': 1400, 'height': 1050})
    controls = []

    async def click(route):
        controls.append(route.request.post_data_json)
        return await route.fulfill(json={'ok': True})

    try:
        await attach(page)
        await page.route('**/api/fanxiu/game-window2/stream-token',
                         lambda route: route.fulfill(json={'token': 'fixture', 'expires_in_seconds': 300}))
        await page.route('**/api/fanxiu/game-window2/stream?*',
                         lambda route: route.fulfill(content_type='image/svg+xml',
                             body='<svg xmlns="http://www.w3.org/2000/svg" width="240" height="420"><rect width="240" height="420" fill="#2563eb"/></svg>'))
        await page.route('**/api/fanxiu/game-window2/input/click', click)
        await page.route('**/api/fanxiu/game-window2/service-status',
                         lambda route: route.fulfill(json={'running': True, 'state': 'running', 'state_label': '运行中'}))
        await page.goto(BASE + PATH + '?entry_id=alpha&window=mumu', wait_until='domcontentloaded')
        viewport = page.locator('.live-viewport')
        placeholder = viewport.get_by_text('直播已关闭')
        await expect(placeholder).to_be_visible(timeout=25000)
        mode = page.get_by_role('combobox', name='模式', exact=True)
        await mode.select_option('live')
        await page.wait_for_function("() => document.querySelector('.stream-image')?.naturalWidth === 240")
        await expect(viewport.locator('.overlay-canvas')).to_have_css('width', '144px')
        await expect(viewport.locator('.overlay-canvas')).to_have_css('height', '252px')
        surface = viewport.locator('.image-wrap')
        box = await viewport.bounding_box()
        x, y = box['x'] + 50, box['y'] + 80
        await page.mouse.move(x, y)
        await page.keyboard.down('Control')
        await page.mouse.wheel(0, -100)
        await page.keyboard.up('Control')
        await expect(surface).to_have_attribute('style', re.compile(r'scale\(1\.05\)'))
        previous = await surface.get_attribute('style')
        await page.mouse.down(button='middle')
        await expect(viewport).to_have_class(re.compile(r'is-panning'))
        await page.mouse.move(x + 25, y + 35, steps=3)
        await page.mouse.up(button='middle')
        await expect(viewport).not_to_have_class(re.compile(r'is-panning'))
        assert await surface.get_attribute('style') != previous

        await mode.select_option('control')
        canvas = viewport.locator('.overlay-canvas')
        await expect(canvas).to_have_css('pointer-events', 'auto')
        bounds = await canvas.bounding_box()
        await page.mouse.move(bounds['x'] + 65, bounds['y'] + 70)
        await page.mouse.down()
        await canvas.dispatch_event('pointercancel', {'pointerId': 1, 'pointerType': 'mouse', 'bubbles': True})
        await page.mouse.up()
        await page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))')
        assert controls == []
        async with page.expect_response(lambda response: response.url.endswith('/input/click')) as submitted:
            await page.mouse.click(bounds['x'] + 65, bounds['y'] + 70)
        assert (await submitted.value).ok
        assert len(controls) == 1 and controls[0]['entry_id'] == 'alpha'

        image = await viewport.get_by_alt_text('凡修云手机窗口').element_handle()
        await mode.select_option('off')
        await expect(placeholder).to_be_visible()
        assert await image.evaluate('(node) => !node.isConnected && !node.hasAttribute("src")')
    finally:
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
            await expect(page.locator('.game-window-page')).to_have_count(0)
            release.set()
            await expect(page.locator('.game-window-page')).to_be_visible(timeout=25000)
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
            await check_asset_tree(browser)
            await check_detail_trees(browser)
            await check_workbench_details(browser)
            await check_shape_inspector(browser)
            await check_screenshot_preview(browser)
            await check_scene_graph(browser)
            await check_burst_pagination(browser)
            await check_image_compare(browser)
            await check_shape_tolerance(browser)
            await check_shape_mask(browser)
            await check_shape_recognition(browser)
            await check_live_viewport(browser)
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
            await expect(denied.locator('.game-window-page')).to_have_count(0)
        finally:
            await browser.close()
    print('Annotation permissions, device handoff, drafts, trees, inspector, scene graph, burst, image comparison, masks, tolerance, recognition, viewports and macro settings passed')


if __name__ == '__main__':
    asyncio.run(main())
