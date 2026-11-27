"""Authoritative diary save flow for React's WangEditor using isolated note fixtures."""

import asyncio
import re
import runpy
import sys
from datetime import datetime
from pathlib import Path

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
FIXTURE = runpy.run_path(str(Path(__file__).with_name('notesCenter.browser.py')))


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1180, 'height': 800})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            await FIXTURE['attach'](page)
            timestamp = int(datetime.now().replace(day=15, hour=12, minute=0, second=0).timestamp())
            data = dict(id=991, version=1, can_edit=True, title='星图 HTML 编辑', format_type='html', note_form='note',
                        content='<p>已有正文</p>', updated_at=timestamp, created_at=timestamp, start_at=timestamp,
                        weight=1, private_level=0, custom_fields=[['来源', 'string', '手动']], inherited_fields={
                            'direct': [['状态', 'string', '父级状态']],
                            'ancestors': [['状态', 'string', '被父级覆盖'], ['备注', 'richtext', '<p><strong>祖先备注</strong></p>']],
                        })
            saves = []
            uploads = []
            conflicting_title = None
            palette_writes = []
            removed = []
            classifications = []

            async def note(route):
                nonlocal conflicting_title
                if route.request.method == 'PUT':
                    patch = route.request.post_data_json
                    saves.append(patch)
                    assert route.request.headers['authorization'] == 'Bearer diary-fixture'
                    if conflicting_title is not None and 'title' in patch:
                        data['title'] = conflicting_title
                        data['version'] += 1
                        conflicting_title = None
                        return await route.fulfill(status=409, json={'detail': {'conflicting_fields': ['title']}})
                    for field in ('title', 'content', 'start_at', 'weight', 'private_level', 'note_form', 'custom_fields',
                                  'note_categories', 'primary_category', 'color'):
                        if field in patch:
                            data[field] = patch[field]
                    data['version'] += 1
                await route.fulfill(json=data)

            async def upload(route):
                uploads.append(route.request.method)
                await route.fulfill(json={'errno': 0, 'data': {'id': 73, 'url': '/fixtures/example.txt', 'name': '附件.txt'}})

            await page.route('**/api/notes/991', note)
            async def classify(route):
                classifications.append(route.request.post_data_json)
                assert route.request.headers['authorization'] == 'Bearer diary-fixture'
                await route.fulfill(json={
                    'summary': '星图日记分类完成',
                    'note': {**data, 'title': '旧标题', 'content': '<p>旧正文</p>'},
                })

            await page.route('**/api/notes/991/ai-categorize', classify)
            await page.route('**/api/notes/query-program', lambda route: route.fulfill(json={'nodes': [data], 'edges': [], 'total_nodes': 1}))
            await page.route('**/api/upload/file', upload)
            palette_response = {'items': [
                dict(key=key, label=label, color=color, order=order, builtin=True, source='builtin',
                     usage_count=int(key == 'module'), anchor_start_at=start_at)
                for order, (key, label, color, start_at) in enumerate([
                    ('uncategorized', '未分类', None, None), ('anchor:project', '项目', '#7B1FA2', timestamp - 10 * 86400),
                    ('anchor:design', '设计', '#BA68C8', timestamp - 2 * 86400), ('module', '模块', '#BA68C8', None),
                ])
            ]}
            async def category_palette(route):
                if route.request.method == 'PUT':
                    palette_writes.append(route.request.post_data_json)
                    palette_response['items'] = palette_writes[-1]['items']
                await route.fulfill(json=palette_response)
            async def retire_palette(route):
                assert route.request.method == 'DELETE'
                removed.append(route.request.url.rsplit('/', 1)[1])
                palette_response['items'] = [item for item in palette_response['items'] if item['key'] != removed[-1]]
                await route.fulfill(json=palette_response)
            await page.route('**/api/notes/category-palette', category_palette)
            await page.route('**/api/notes/category-palette/module', retire_palette)
            await page.goto(BASE + FIXTURE['PATH'], wait_until='commit')
            await page.get_by_role('button', name=data['title'], exact=True).click(timeout=30_000)
            panel = page.get_by_role('region', name='节点正文', exact=True)
            body = panel.locator('.html-note-editor [data-slate-editor]')
            await expect(body).to_have_text('已有正文')
            await expect(body).to_have_attribute('contenteditable', 'true')
            assert not saves

            await body.press('End')
            async with page.expect_response(lambda response: response.url.endswith('/api/notes/991')
                                            and response.request.method == 'PUT'):
                await page.keyboard.insert_text('追加正文')
            assert saves[0]['expected_fields']['content'] == '<p>已有正文</p>'
            assert '已有正文追加正文' in saves[0]['content']

            wrap = panel.get_by_role('checkbox', name='自动换行')
            toolbar = panel.get_by_role('toolbar', name='编辑工具', exact=True)
            await expect(toolbar).to_be_visible()
            await page.wait_for_function('''() => {
                const bar = document.querySelector('.html-note-editor .horizontal-toolbar');
                return bar && bar.scrollWidth > bar.clientWidth &&
                    Math.abs(parseFloat(bar.style.getPropertyValue('--toolbar-scroll-tail')) - bar.clientWidth * .2) < 1;
            }''')
            await wrap.uncheck()
            await expect(panel.locator('.editor-content-area')).to_have_class(re.compile(r'\bis-no-wrap\b'))
            async with page.expect_response(lambda response: response.url.endswith('/api/notes/991')
                                            and response.request.method == 'PUT'):
                await panel.locator('input[type=file]').set_input_files({'name': '附件.txt', 'mimeType': 'text/plain', 'buffer': b'fixture'})
                await expect(body.get_by_role('link', name='附件.txt')).to_have_attribute('href', '/fixtures/example.txt')
            assert uploads == ['POST'] and '附件.txt' in saves[-1]['content']

            def saved(response):
                return response.url.endswith('/api/notes/991') and response.request.method == 'PUT'

            await panel.get_by_role('button', name=re.compile('^起始日期：')).press('Enter')
            date = panel.get_by_role('textbox', name='起始日期', exact=True)
            await date.fill('2026/02/30')
            await date.press('Enter')
            await expect(date).to_have_attribute('aria-invalid', 'true')
            await date.press('Escape')
            await expect(date).to_have_count(0)

            await panel.get_by_role('button', name=re.compile('^起始时间：')).dblclick()
            time = panel.get_by_role('textbox', name='起始时间', exact=True)
            await time.fill('1610')
            async with page.expect_response(saved):
                await time.press('Enter')
            assert saves[-1]['expected_fields']['start_at'] == timestamp
            assert saves[-1]['start_at'] == timestamp + 4 * 3600 + 10 * 60

            await panel.get_by_role('button', name='权重：1', exact=True).press('Enter')
            weight = panel.get_by_role('textbox', name='权重', exact=True)
            await weight.fill('12')
            async with page.expect_response(saved):
                await weight.press('Enter')
            assert saves[-1]['weight'] == 12 and saves[-1]['expected_fields']['weight'] == 1

            await panel.get_by_role('button', name='私密：0', exact=True).press('Enter')
            privacy = panel.get_by_role('textbox', name='私密', exact=True)
            await privacy.fill('2')
            async with page.expect_response(saved):
                await privacy.press('Enter')
            assert saves[-1]['private_level'] == 2

            async with page.expect_response(saved):
                await panel.get_by_role('combobox', name='进度常用值').select_option('待办')
            await expect(panel.get_by_role('button', name='进度：待办')).to_be_visible()
            assert '待办' in str(saves[-1]['custom_fields'])

            form = panel.get_by_role('button', name=re.compile('^形态：'))
            await form.press('Enter')
            choices = panel.get_by_role('menu', name='形态', exact=True)
            await expect(choices.get_by_role('menuitemradio', checked=True)).to_be_focused()
            await page.keyboard.press('Escape')
            await expect(form).to_be_focused()
            await form.press('Enter')
            async with page.expect_response(saved):
                await choices.get_by_role('menuitemradio', name='书籍').press('Enter')
            assert saves[-1]['note_form'] == 'book'

            category = panel.get_by_role('button', name=re.compile('^分类：'))
            palette = panel.get_by_role('dialog', name='分类', exact=True)
            await category.press('Enter')
            await expect(palette.get_by_role('button', name='模块', exact=True)).to_have_count(0)
            await expect(palette.get_by_role('group', name='选择类别').get_by_role('button')).to_have_text(['设计', '项目'])
            async with page.expect_response(saved):
                await palette.get_by_role('button', name='项目', exact=True).click()
            assert saves[-1]['note_categories'] == [{'key': 'anchor:project', 'weight': 100}]
            await category.press('Enter')
            project_options = palette.get_by_role('combobox', name='项目的分类').locator('option')
            await expect(project_options).to_have_text(['设计', '项目'])
            await palette.get_by_role('button', name='添加分类').click()
            async with page.expect_response(saved):
                await palette.get_by_role('button', name='设计', exact=True).click()
            project_weight = palette.get_by_role('spinbutton', name='项目的权重')
            await project_weight.fill('40')
            async with page.expect_response(saved):
                await project_weight.press('Enter')
            assert {'key': 'anchor:project', 'weight': 40} in saves[-1]['note_categories']
            async with page.expect_response(saved):
                await palette.get_by_role('button', name='移除设计').click()
            assert saves[-1]['note_categories'] == [{'key': 'anchor:project', 'weight': 40}]
            await palette.get_by_role('button', name='管理分类').click()
            manager = page.get_by_role('dialog', name='管理分类', exact=True)
            await expect(manager.get_by_role('button', name='新增分类')).to_have_count(0)
            await expect(manager.get_by_role('button', name='删除 项目')).to_have_count(0)
            await expect(manager.get_by_role('combobox', name=re.compile('合并到其他分类'))).to_have_count(0)
            assert await manager.locator('input[value="项目"]').get_attribute('readonly') is not None
            for width in (1180, 500):
                await page.set_viewport_size({'width': width, 'height': 800})
                columns = await manager.locator('.note-category-manager-row').evaluate_all(
                    '(rows) => rows.map(row => [...row.children].map(el => el.getBoundingClientRect().left))')
                assert all(column == columns[0] for column in columns), columns
            await page.set_viewport_size({'width': 1180, 'height': 800})
            await manager.get_by_role('button', name='选择 模块 的颜色并查看映射').click()
            picker = manager.get_by_role('dialog', name='选择 模块 的颜色并查看映射')
            await expect(picker.get_by_role('searchbox')).to_be_focused()
            await picker.get_by_role('searchbox').press('Escape')
            await expect(picker).to_be_hidden()
            await manager.get_by_role('button', name='保存', exact=True).click()
            await expect(manager).to_be_hidden()
            assert any(item['key'] == 'module' for item in palette_writes[-1]['items'])

            await category.click()
            await palette.get_by_role('button', name='管理分类').click()
            await manager.get_by_role('button', name='移除旧分类 模块').click()
            confirmation = page.get_by_role('dialog', name='移除旧分类', exact=True)
            await confirmation.get_by_role('button', name='取消').click()
            assert not removed
            await manager.get_by_role('button', name='移除旧分类 模块').click()
            await confirmation.get_by_role('button', name='确认移除').click()
            await expect(manager).to_be_hidden()
            assert removed == ['module']

            await panel.get_by_role('button', name='分类:', exact=True).click()
            help_dialog = page.get_by_role('dialog', name='节点维度说明')
            await help_dialog.get_by_role('tab', name='分类').press('ArrowRight')
            await expect(help_dialog.get_by_role('tabpanel', name='形态')).to_be_visible()
            await help_dialog.get_by_role('tab', name='进度').click()
            await expect(help_dialog.get_by_role('tabpanel', name='进度')).to_be_visible()
            await help_dialog.get_by_role('button', name='关闭').click()

            prior_saves = len(saves)
            await panel.get_by_role('button', name='更多操作').click()
            await page.get_by_role('menuitem', name='复制节点').click()
            copy = page.get_by_role('dialog', name='复制节点', exact=True)
            copy_form = copy.get_by_role('button', name='形态：书籍')
            await copy_form.press('Enter')
            await copy.get_by_role('menuitemradio', name='文档').click()
            await expect(copy.get_by_role('button', name='形态：文档')).to_be_visible()
            await copy.get_by_role('button', name='取消', exact=True).click()
            await expect(copy).to_be_hidden()
            assert len(saves) == prior_saves

            fields = panel.get_by_role('region', name='自定义属性', exact=True)
            await expect(fields.get_by_text('父级状态', exact=True)).to_be_visible()
            await expect(fields.get_by_text('祖先备注', exact=True)).to_be_visible()
            await expect(fields.get_by_text('被父级覆盖', exact=True)).to_have_count(0)
            resize = fields.get_by_role('separator', name='调整名称列宽度').first
            width = int(await resize.get_attribute('aria-valuenow'))
            await resize.press('ArrowRight')
            await expect(resize).to_have_attribute('aria-valuenow', str(width + 8))
            await resize.press('Home')
            await expect(resize).to_have_attribute('aria-valuenow', str(width))

            async with page.expect_response(saved):
                await fields.get_by_role('button', name='复制继承属性「状态」').click()
            assert ['状态', 'string', '父级状态'] in saves[-1]['custom_fields']
            await expect(fields.get_by_role('button', name='复制继承属性「状态」')).to_have_count(0)

            async with page.expect_response(saved):
                await fields.get_by_role('button', name='调整属性「状态」的顺序').press('ArrowUp')
            regular_keys = [field[0] for field in saves[-1]['custom_fields'] if not field[0].startswith('__')]
            assert regular_keys == ['状态', '来源'], regular_keys

            name = fields.get_by_role('textbox', name='属性名称 1', exact=True)
            async with page.expect_response(saved):
                await name.fill('启用')
            assert ['启用', 'string', '父级状态'] in saves[-1]['custom_fields']
            async with page.expect_response(saved):
                await fields.get_by_role('combobox', name='属性类型 1').select_option('boolean')
            assert ['启用', 'boolean', True] in saves[-1]['custom_fields']
            async with page.expect_response(saved):
                await fields.get_by_role('switch', name='属性值 1', exact=True).uncheck()
            assert ['启用', 'boolean', False] in saves[-1]['custom_fields']
            async with page.expect_response(saved):
                await resize.press('Control+z')
            await expect(fields.get_by_role('switch', name='属性值 1', exact=True)).to_be_checked()

            fold = fields.get_by_role('button', name=re.compile('^自定义属性'))
            await fold.click()
            await expect(fields.get_by_role('textbox', name='属性名称 1', exact=True)).to_be_hidden()
            await fold.click()
            await expect(fields.get_by_role('textbox', name='属性名称 1', exact=True)).to_have_value('启用')

            previous_title = data['title']
            await panel.get_by_role('heading', name=previous_title, exact=True).press('Enter')
            title_input = panel.get_by_role('textbox', name='节点标题', exact=True)
            async with page.expect_response(saved):
                await title_input.fill('更新后的星图标题')
                await title_input.press('Enter')
            assert saves[-1]['expected_fields']['title'] == previous_title
            await expect(panel.get_by_role('heading', name=data['title'], exact=True)).to_be_visible()

            # Imported tables and pictures retain their source layout during editing.
            data['custom_fields'].append(['source', 'string', 'onenote'])
            data['content'] = ('<table><tbody><tr><td><strong>导入表格</strong></td></tr></tbody></table>'
                               '<p><img src="/fixtures/imported-note.svg" alt="导入图片"></p><p>导入文字</p>')
            await page.route('**/fixtures/imported-note.svg', lambda route: route.fulfill(
                content_type='image/svg+xml',
                body='<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40"><rect width="120" height="40" fill="blue"/></svg>',
            ))
            await page.reload(wait_until='commit')
            await page.get_by_role('button', name=data['title'], exact=True).click(timeout=30_000)
            imported = panel.get_by_role('textbox', name='导入正文')
            await expect(imported.get_by_role('cell', name='导入表格')).to_be_visible()
            await expect(imported).to_have_attribute('contenteditable', 'true')
            image = imported.get_by_role('img', name='导入图片')
            await image.click()
            image_menu = page.get_by_role('group', name='导入图片操作')
            async with page.expect_response(saved):
                await image_menu.get_by_role('button', name='50%', exact=True).click()
            assert 'width: 50%' in saves[-1]['content'] and '<table>' in saves[-1]['content']
            await expect(image_menu.get_by_role('link', name='原图')).to_have_attribute('href', re.compile(r'/fixtures/imported-note\.svg$'))
            async with page.expect_response(saved):
                await image_menu.get_by_role('button', name='删除').click()
            await expect(image).to_have_count(0)
            assert '导入图片' not in saves[-1]['content']
            await imported.press('Control+End')
            async with page.expect_response(saved):
                await page.keyboard.insert_text('追加')
            assert '导入文字追加' in saves[-1]['content'] and '<strong>导入表格</strong>' in saves[-1]['content']

            conflicting_title = '服务器更新的标题'
            await panel.get_by_role('heading', name=data['title'], exact=True).dblclick()
            await title_input.fill('发生冲突的本地标题')
            await title_input.press('Enter')
            conflict = page.get_by_role('dialog', name='合并同时发生的编辑')
            await expect(conflict.get_by_text('服务器更新的标题')).to_be_visible()
            await expect(conflict.get_by_text('发生冲突的本地标题')).to_be_visible()
            await conflict.get_by_role('button', name='使用服务器版本').press('Escape')
            await expect(conflict).to_be_visible()
            await conflict.get_by_role('button', name='使用服务器版本').click()
            await expect(conflict).to_be_hidden()
            await expect(panel.get_by_role('heading', name='服务器更新的标题')).to_be_visible()

            menu = page.get_by_role('navigation', name='工作区菜单')
            await menu.get_by_role('button', name='窗口', exact=True).click()
            await menu.get_by_role('button', name='节点工具', exact=True).click()
            await page.get_by_role('button', name='AI分类', exact=True).click()
            await expect(page.get_by_text('星图日记分类完成', exact=True)).to_be_visible()
            await expect(panel.get_by_role('heading', name=data['title'], exact=True)).to_be_visible()
            await expect(panel.get_by_text('旧正文', exact=True)).to_have_count(0)
            assert classifications == [{}]

            await page.get_by_role('button', name='更多操作').click()
            await page.get_by_role('menuitem', name='删除节点').click()
            confirm_delete = page.get_by_role('dialog', name='删除节点')
            await expect(confirm_delete.get_by_role('button', name='移入回收站')).to_be_visible()
            await confirm_delete.get_by_role('button', name='取消').click()
            await expect(confirm_delete).to_have_count(0)
            await expect(panel.get_by_role('heading', name=data['title'], exact=True)).to_be_visible()

            # A read-only note uses the document reader and cannot open editing tools.
            data['can_edit'] = False
            data['content'] = '<p>只读正文</p>'
            await page.reload(wait_until='commit')
            if not await panel.is_visible():
                await page.get_by_role('button', name=data['title'], exact=True).click(timeout=30_000)
            await expect(panel.get_by_text('只读正文', exact=True)).to_be_visible(timeout=30_000)
            await expect(panel.locator('.html-note-editor')).to_have_count(0)
            await expect(panel.get_by_role('textbox', name='导入正文')).to_have_count(0)
            await panel.get_by_role('heading', name=data['title'], exact=True).dblclick()
            await expect(title_input).to_have_count(0)
            await expect(panel.get_by_role('button', name='附件', exact=True)).to_have_count(0)
            await expect(panel.get_by_role('button', name='形态：书籍')).to_be_disabled()
            await expect(panel.get_by_role('button', name='权重：12')).to_be_disabled()
            await expect(panel.get_by_role('button', name='分类：项目40')).to_be_disabled()
            await expect(panel.get_by_role('combobox', name='进度常用值')).to_have_count(0)
            await expect(fields.get_by_role('combobox', name='属性类型 1')).to_be_disabled()
            await expect(fields.get_by_role('switch', name='属性值 1', exact=True)).to_be_disabled()
            await expect(fields.get_by_role('button', name='复制继承属性「状态」')).to_be_disabled()
            assert not errors, errors
        finally:
            await browser.close()
    print('React diary editor, metadata, inherited fields, saves and read-only rendering passed')


if __name__ == '__main__':
    asyncio.run(main())
