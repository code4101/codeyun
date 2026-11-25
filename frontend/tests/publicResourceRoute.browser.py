"""Exercise shared links through the production router with isolated API responses."""
import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
API = re.compile(r'^https?://[^/]+/api(?:/|$)')
LEGACY = re.compile(r'/(?:mountResourceContent|documentLegacyActions|vue(?:-router)?|pinia|element-plus)[-./]')


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        release_link_targets = asyncio.Event()
        try:
            page = await browser.new_page()
            calls, scripts = [], []
            access_writes = []
            document_writes = []
            classifications = []
            classification_view = False
            copy_writes, edge_writes = [], []
            copies = {}
            manager = {'role': 'manager', 'capabilities': {'can_read': True, 'can_edit_content': True, 'can_manage_access': True}}
            inherited = {'subject_type': 'user', 'subject_key': 'user:42', 'subject_user_id': 42,
                         'username': 'linked', 'nickname': '继承成员', 'role': 'editor', 'graphs': [{'id': '1', 'title': '来源图谱'}]}
            owner = {'subject_type': 'user', 'subject_key': 'user:7', 'subject_user_id': 7,
                     'username': 'owner', 'nickname': '文档所有者', 'role': 'manager'}
            document = {'id': 200, 'numeric_id': 200, 'title': '授权回归文档',
                        'format_type': 'html', 'content': '<h2>目录标题</h2><p>内容</p>',
                        'can_edit': True, 'access': manager, 'user_id': 7, 'start_at': 1784347219}
            page.on('request', lambda request: scripts.append(request.url) if request.resource_type == 'script' else None)

            async def respond(route):
                url = urlsplit(route.request.url)
                path = url.path
                calls.append(path)
                if path == '/api/note-docs/sample':
                    return await route.fulfill(status=403, json={'detail': 'fixture denied'})
                if path in ('/api/note-docs/200', '/api/note-docs/example-alias'):
                    if route.request.method == 'PUT':
                        update = route.request.post_data_json
                        document_writes.append(update)
                        document.update(title=update['title'], version=document.get('version', 1) + 1)
                    if classification_view:
                        access = {'role': 'editor', 'capabilities': {**manager['capabilities'], 'can_manage_access': False}}
                        return await route.fulfill(json={**document, 'access': access})
                    return await route.fulfill(json=document)
                if path == '/api/note-docs/201':
                    return await route.fulfill(json={'id': 201, 'numeric_id': 201, 'title': '只读文档',
                                                     'format_type': 'html', 'content': '<p>只读正文</p>',
                                                     'can_edit': False, 'user_id': 7})
                if path == '/api/note-docs/204':
                    return await route.fulfill(json={**document, 'id': 204, 'numeric_id': 204,
                                                     'title': 'Markdown 源文档', 'format_type': 'markdown',
                                                     'content': 'Markdown 原文'})
                if path == '/api/notes/' and route.request.method == 'POST':
                    copy_writes.append(route.request.post_data_json)
                    if len(copy_writes) == 1:
                        return await route.fulfill(status=403, json={'detail': '没有创建权限'})
                    note_id = 200 + len(copy_writes)
                    copy = {**document, **copy_writes[-1], 'id': note_id, 'numeric_id': note_id}
                    copies[str(note_id)] = copy
                    return await route.fulfill(json=copy)
                if path.startswith('/api/note-docs/') and path.rsplit('/', 1)[-1] in copies:
                    return await route.fulfill(json=copies[path.rsplit('/', 1)[-1]])
                if path == '/api/notes/edges/' and route.request.method == 'POST':
                    edge = route.request.post_data_json
                    edge_writes.append(edge)
                    if edge['source_id'] == 202:
                        return await route.fulfill(status=403, json={'detail': '没有关联权限'})
                    return await route.fulfill(json={'id': 'fixture-edge', **edge})
                if path == '/api/notes/200' and route.request.method == 'DELETE':
                    return await route.fulfill(status=403, json={'detail': '没有删除权限'})
                if path.rstrip('/') == '/api/agent-tasks':
                    return await route.fulfill(json={'canExecute': False, 'tasks': []})
                if path == '/api/notes/200/ai-categorize':
                    classifications.append(route.request.post_data_json)
                    if len(classifications) == 1:
                        return await route.fulfill(status=403, json={'detail': '没有分类权限'})
                    classification = {key: value for key, value in document.items() if key != 'access'}
                    classification.update(version=2, note_form='document', title='服务端旧标题')
                    return await route.fulfill(json={'summary': '已完成回归分类', 'note': classification})
                if path == '/api/note-docs/200/access':
                    if route.request.method == 'PUT':
                        access_writes.append(route.request.post_data_json['grants'])
                        if len(access_writes) == 1:
                            return await route.fulfill(status=403, json={'detail': '禁止修改文档权限'})
                    elif len(access_writes) == 2:
                        return await route.fulfill(status=403, json={'detail': '没有管理权限'})
                    return await route.fulfill(json={'resource_type': 'note', 'resource_id': 200, 'public_id': 200,
                                                     'access': manager, 'grants': [owner], 'inherited_grants': [inherited]})
                if path == '/api/fanxiu/resources/items/card':
                    item_id = parse_qs(url.query).get('item_id', [''])[0]
                    if item_id == '13':
                        return await route.fulfill(status=403, json={'detail': '此资源不可访问'})
                    return await route.fulfill(json={
                        'card': {'id': '12', 'name': '共享资源测试', 'description': '可查看下一项资源'}
                    })
                if path == '/api/fanxiu/resources/wiki/link-targets':
                    await release_link_targets.wait()
                    return await route.fulfill(json={'items': [{
                        'alias': '下一项资源', 'tab': 'item', 'id': '13',
                        'title': '下一项资源', 'preview': '资源说明',
                    }]})
                return await route.fulfill(status=404, json={})

            await page.route(API, respond)
            await page.route_web_socket('**/api/**', lambda _: None)
            await page.goto(BASE + '/doc/sample', wait_until='commit')
            await expect(page.get_by_text('文档不存在或不可访问', exact=True)).to_be_visible(timeout=25000)
            assert '/api/note-docs/sample' in calls
            await expect(page.locator('.common-layout')).to_have_attribute('data-ui', '1')

            await page.goto(BASE + '/doc/201', wait_until='commit')
            await expect(page.get_by_text('只读正文', exact=True)).to_be_visible(timeout=25000)
            assert await page.get_by_role('button', name='设置权限').count() == 0
            await expect(page.get_by_role('button', name='复制节点')).to_have_count(0)
            await expect(page.get_by_role('button', name='AI分类')).to_have_count(0)

            await page.goto(BASE + '/doc/example-alias?ui=1#anchor', wait_until='commit')
            await expect(page).to_have_url(re.compile(r'/doc/200\?ui=1#anchor$'), timeout=25000)
            outline = page.get_by_role('navigation', name='文档目录')
            await expect(outline.get_by_role('button', name='目录标题')).to_be_visible(timeout=20000)
            await page.get_by_role('checkbox', name='自动编号').check()
            await expect(outline.get_by_role('button', name='1 目录标题')).to_be_visible()
            await page.get_by_role('button', name='转为 MD').click()
            preview_dialog = page.get_by_role('dialog', name='Markdown 转换预览')
            await expect(preview_dialog.get_by_role('textbox', name='Markdown 预览')).to_have_value('## 目录标题\n\n内容')
            await preview_dialog.get_by_role('button', name='关闭').click()
            legacy = [path for url in scripts if not (path := urlsplit(url).path).endswith('.css') and LEGACY.search(path)]
            assert not legacy, legacy
            access_trigger = page.locator('button[title="设置权限"]')
            await access_trigger.click(timeout=25000)
            access_dialog = page.get_by_role('dialog', name='设置权限：授权回归文档')
            view = access_dialog.get_by_role('region', name='查看', exact=True)
            edit = access_dialog.get_by_role('region', name='编辑', exact=True)
            await expect(edit.get_by_text('继承自图：来源图谱')).to_be_visible(timeout=20000)
            await edit.get_by_role('button', name='移除编辑权限：继承成员（linked）').click()
            await expect(edit.get_by_text('继承成员（linked）', exact=True)).to_have_count(0)
            await view.get_by_role('button', name='移除查看权限：继承成员（linked）').click()
            await expect(access_dialog.get_by_role('region', name='禁止访问')).to_be_visible()
            assert not access_writes
            save = access_dialog.get_by_role('button', name='保存', exact=True)
            await save.click()
            await expect(access_dialog.get_by_role('alert')).to_contain_text('禁止修改文档权限')
            expected = [
                {'subject_type': 'user', 'username': 'linked', 'subject_user_id': 42, 'role': 'deny'},
                {'subject_type': 'user', 'username': 'owner', 'subject_user_id': 7, 'role': 'manager'},
            ]
            assert access_writes == [expected]
            await save.click()
            await expect(access_dialog).to_have_count(0)
            assert access_writes == [expected, expected]
            await access_trigger.click()
            await expect(access_dialog.get_by_role('alert')).to_contain_text('没有管理权限')
            await expect(save).to_be_disabled()
            await access_dialog.get_by_role('button', name='取消').click()

            await page.get_by_role('button', name='更多操作').click()
            await page.get_by_role('menuitem', name='删除节点').click()
            await page.get_by_role('dialog', name='删除文档').get_by_role('button', name='移入回收站').click()
            await expect(page.get_by_role('alert')).to_contain_text('没有删除权限')
            await expect(page.get_by_role('textbox', name='节点标题')).to_have_value('授权回归文档')
            await page.get_by_role('button', name='关闭错误提示').click()
            legacy = [path for url in scripts if not (path := urlsplit(url).path).endswith('.css') and LEGACY.search(path)]
            assert not legacy, legacy

            await page.get_by_role('button', name='任务队列').click()
            queue = page.get_by_role('dialog', name='AI 任务队列')
            await expect(queue.get_by_role('tab', name='任务队列')).to_be_visible(timeout=25000)
            await expect(queue.get_by_text('当前账号只能查看', exact=False)).to_be_visible()
            await queue.get_by_role('tab', name='规划设置').click()
            await expect(queue.get_by_role('button', name='保存')).to_be_disabled()
            await queue.get_by_role('button', name='关闭', exact=True).click()
            legacy = [path for url in scripts if not (path := urlsplit(url).path).endswith('.css') and LEGACY.search(path)]
            assert not legacy, legacy

            await page.get_by_role('button', name='复制节点').click()
            copy = page.get_by_role('dialog', name='复制节点')
            await expect(copy.get_by_role('button', name='取消', exact=True)).to_be_visible(timeout=25000)
            await copy.get_by_role('button', name='取消', exact=True).click()
            await expect(copy).to_be_hidden()
            assert not copy_writes
            await page.get_by_role('button', name='复制节点').click()
            await copy.get_by_role('textbox', name='标题').fill('独立文档副本')
            await copy.get_by_role('textbox', name='进度').fill('1?2')
            await copy.get_by_role('button', name='确定复制').click()
            await expect(copy.get_by_role('alert')).to_contain_text('进度表达式无效')
            assert not copy_writes
            await copy.get_by_role('textbox', name='进度').fill('1/2')
            await copy.get_by_role('textbox', name='时间', exact=True).fill('930')
            await copy.get_by_role('button', name='+1个月', exact=True).click()
            body = copy.locator('[data-slate-editor]')
            await expect(body).to_contain_text('内容')
            await body.press('Control+End')
            await page.keyboard.insert_text('副本正文')
            await copy.get_by_role('checkbox', name='被新节点指向', exact=False).check()
            await copy.get_by_role('button', name='确定复制').click()
            await expect(copy.get_by_role('alert')).to_contain_text('没有创建权限')
            assert not edge_writes
            await copy.get_by_role('button', name='确定复制').click()
            await expect(copy.get_by_role('alert')).to_contain_text('副本已创建，部分关联未能建立')
            await expect(copy.get_by_role('button', name='打开副本')).to_be_visible()
            await expect(copy.get_by_role('button', name='确定复制')).to_have_count(0)
            assert len(copy_writes) == 2 and copy_writes[0] == copy_writes[1]
            assert copy_writes[-1]['title'] == '独立文档副本'
            assert copy_writes[-1]['completion_progress_expr'] == '1/2'
            assert copy_writes[-1]['format_type'] == 'html' and '副本正文' in copy_writes[-1]['content']
            expected_start = await page.evaluate('''() => {
                const date = new Date(1784347219 * 1000)
                date.setMonth(date.getMonth() + 1)
                date.setHours(9, 30, 0, 0)
                return date.getTime() / 1000
            }''')
            assert copy_writes[-1]['start_at'] == expected_start
            assert {(edge['source_id'], edge['target_id']) for edge in edge_writes} == {(200, 202), (202, 200)}
            await copy.get_by_role('button', name='打开副本').click()
            await expect(page.get_by_role('textbox', name='节点标题')).to_have_value('独立文档副本')
            await expect(page).to_have_url(re.compile(r'/doc/202$'))
            legacy = [path for url in scripts if not (path := urlsplit(url).path).endswith('.css') and LEGACY.search(path)]
            assert not legacy, legacy
            classification_view = True
            await page.goto(BASE + '/doc/200', wait_until='commit')
            await page.get_by_role('button', name='AI分类').click()
            await expect(page.get_by_role('alert')).to_contain_text('没有分类权限')
            await page.get_by_role('button', name='AI分类').click()
            await expect(page.get_by_text('已完成回归分类', exact=True)).to_be_visible(timeout=20000)
            title = page.get_by_role('textbox', name='节点标题')
            await expect(title).to_have_value('授权回归文档')
            await expect(page.get_by_role('button', name='形态：文档')).to_be_visible()
            await expect(access_trigger).to_have_count(0)
            assert classifications == [{}, {}]
            assert not any(path.startswith('/api/ai-chat/') for path in calls)
            legacy = [path for url in scripts if not (path := urlsplit(url).path).endswith('.css') and LEGACY.search(path)]
            assert not legacy, legacy
            assert not document_writes
            async with page.expect_response(lambda response: response.request.method == 'PUT'
                                            and urlsplit(response.url).path == '/api/note-docs/200'):
                await title.fill('已保存的文档标题')
                await title.press('Enter')
            assert document_writes[-1]['expected_fields']['title'] == '授权回归文档'
            assert document_writes[-1]['title'] == '已保存的文档标题'
            await expect(page).to_have_title('已保存的文档标题 - CodeYun')

            await page.goto(BASE + '/doc/204', wait_until='commit')
            await page.get_by_role('button', name='复制节点').click()
            await copy.get_by_role('textbox', name='标题').fill('Markdown 副本')
            await copy.get_by_role('checkbox', name='指向新节点', exact=False).uncheck()
            plate = copy.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor]')
            await expect(plate).to_have_text('Markdown 原文', timeout=45000)
            await plate.press('End')
            await page.keyboard.insert_text('即时追加')
            await copy.get_by_role('button', name='确定复制').click()
            await expect(page).to_have_url(re.compile(r'/doc/203$'))
            assert copy_writes[-1]['format_type'] == 'markdown'
            assert copy_writes[-1]['content'].rstrip() == 'Markdown 原文即时追加', repr(copy_writes[-1]['content'])
            assert len(edge_writes) == 2

            await page.goto(BASE + '/fanxiu-resource/item/12?ui=1', wait_until='commit')
            await expect(page.get_by_role('heading', name='共享资源测试')).to_be_visible(timeout=25000)
            await expect(page.get_by_role('link', name='返回凡修图鉴')).to_have_attribute('href', '/fanxiu/wiki?ui=1&tab=item&id=12')
            await expect(page.get_by_text('可查看下一项资源', exact=True)).to_be_visible()
            release_link_targets.set()
            link = page.get_by_role('link', name='下一项资源')
            await expect(link).to_have_attribute('href', '/fanxiu-resource/item/13')
            await link.hover()
            preview = page.locator('.fanxiu-resource-preview')
            await expect(preview.get_by_text('资源说明')).to_be_visible()
            await preview.get_by_role('button', name='固定悬浮窗').click()
            await expect(preview.get_by_role('button', name='关闭')).to_be_visible()
            await page.keyboard.press('Escape')
            await expect(preview).to_have_count(0)
            await page.evaluate('window.resourceNavigationMarker = true')
            await link.click()
            await expect(page.get_by_role('heading', name='此资源不可访问')).to_be_visible()
            await expect(page.get_by_role('heading', name='共享资源测试')).to_have_count(0)
            assert await page.evaluate('window.resourceNavigationMarker') is True
            await page.go_back()
            await expect(page.get_by_role('heading', name='共享资源测试')).to_be_visible()

            await page.goto(BASE + '/kq5034/workbook/33', wait_until='commit')
            await expect(page.locator('.common-layout')).to_have_attribute('data-ui', '0', timeout=25000)
            await page.goto(BASE + '/not-a-codeyun-page?keep=1#anchor', wait_until='commit')
            await expect(page.get_by_role('heading', name='页面不存在')).to_be_visible(timeout=25000)
            assert page.url.endswith('?keep=1#anchor') and not any('startMainApp' in url or 'mountLegacyApp' in url for url in scripts)
        finally:
            release_link_targets.set()
            await browser.close()
    print('Public document, resource detail, attendance workbook and missing route use one React router')


if __name__ == '__main__':
    asyncio.run(main())
