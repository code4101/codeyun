"""Exercise real PDF.js pages and the preview fallback with an isolated reader.

Run with uv run --with playwright --with reportlab python frontend/tests/pdfViewports.browser.py.
CODEYUN_BROWSER_TEST_URL selects the frontend. The browser intercepts all book and account data.
"""
import asyncio
from io import BytesIO
import os
import re
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect
import pymupdf
from reportlab.pdfgen.canvas import Canvas


def create_book():
    output = BytesIO()
    canvas = Canvas(output, pagesize=(420, 600), invariant=True)
    for page in range(1, 6):
        canvas.setFillColorRGB(.12, .32, .62)
        canvas.rect(96, 225, 228, 95, fill=1, stroke=0)
        canvas.setFillColorRGB(0, 0, 0)
        canvas.drawString(105, 360, f'Fixture word {page}')
        canvas.showPage()
    canvas.save()
    pdf = output.getvalue()
    with pymupdf.open(stream=pdf) as document:
        previews = [page.get_pixmap().tobytes('png') for page in document]
    return pdf, previews


async def open_immersion(page):
    await page.get_by_role('menuitem', name='窗口', exact=True).click()
    await page.get_by_role('menuitem', name='沉浸式全屏').click()
    await page.locator('.reader-immersion-root.is-immersive').wait_for()
    await page.get_by_role('button', name='展开阅读菜单').click()
    return page.get_by_role('toolbar', name='沉浸式阅读')


async def main():
    pdf, previews = create_book()
    reads = []
    annotations = {}
    annotation_requests = []
    release_original = {pdf_id: asyncio.Event() for pdf_id in range(991506, 991509)}
    release_preview = asyncio.Event()
    release_metadata = asyncio.Event()
    release_stats = asyncio.Event()
    stats_started = asyncio.Event()
    outline = [dict(id='first', title='Introduction', page=1, level=0),
               dict(id='second', title='Second chapter', page=2, level=0)]
    outline_revision = 'initial'
    outline_saves = []
    private_grant = {'subject_type': 'user', 'subject_user_id': 67, 'username': 'reader-fixture', 'role': 'editor'}
    grants = [private_grant]
    access_requests = []
    base = os.environ.get('CODEYUN_BROWSER_TEST_URL', 'http://127.0.0.1:5173').rstrip('/')

    async def fixture(route):
        nonlocal outline, outline_revision, grants
        url = urlsplit(route.request.url)
        path = url.path
        authenticated = route.request.headers.get('authorization') == 'Bearer pdf-viewport-fixture'
        if path == '/api/auth/me':
            if not authenticated:
                return await route.fulfill(status=401, json={})
            return await route.fulfill(json={'id': 66, 'username': 'pdf-fixture', 'is_superuser': False})
        if path == '/api/access/context':
            return await route.fulfill(json={'registry_version': 2, 'navigation_revision': 'pdf-fixture', 'items': [],
                'overrides': {}, 'subject': {'kind': 'user' if authenticated else 'anonymous',
                    'is_authenticated': authenticated, 'user_id': 66 if authenticated else None},
                'effective_keys': ['notes.pdfs'], 'flat_items': {'notes.pdfs': {'effective_value': True, 'visible': True}}})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'pdf-fixture', 'user_id': 66 if authenticated else None})
        if path.startswith('/api/reader-workspace/resources/'):
            pdf_id = int(path.rsplit('/', 1)[1])
            return await route.fulfill(json={'kind': 'pdf', 'id': str(pdf_id), 'publicId': pdf_id, 'title': 'Viewport fixture'})
        if path == '/api/fixture-original.pdf':
            return await route.fulfill(body=pdf, content_type='application/pdf')
        if path.startswith('/api/fixture-delayed-'):
            pdf_id = int(path.rsplit('-', 1)[1].removesuffix('.pdf'))
            await release_original[pdf_id].wait()
            return await route.fulfill(body=pdf, content_type='application/pdf')
        if path == '/api/fixture-offline.pdf':
            return await route.fulfill(status=503, json={})
        if path.startswith('/api/library-annotations'):
            method = route.request.method
            annotation_requests.append((authenticated, method))
            if not authenticated:
                return await route.fulfill(status=401, json={})
            if method == 'GET':
                params = parse_qs(url.query)
                return await route.fulfill(json=[item for item in annotations.values()
                    if [item['resource_id']] == params.get('resource_id') and [item['chapter_id']] == params.get('chapter_id')])
            if method == 'POST':
                payload = route.request.post_data_json
                saved = dict(payload, id='fixture-annotation', created_at=1, updated_at=1, position_json={})
                annotations[saved['id']] = saved
                return await route.fulfill(status=201, json=saved)
            annotation_id = path.rsplit('/', 1)[1]
            if method == 'PATCH':
                if route.request.post_data_json['comment_text'] == 'denied comment':
                    return await route.fulfill(status=403, json={'detail': '没有该批注权限'})
                annotations[annotation_id].update(route.request.post_data_json)
                return await route.fulfill(json=annotations[annotation_id])
            if method == 'DELETE':
                del annotations[annotation_id]
                return await route.fulfill(status=204)
        if re.match(r'^/api/pdf-documents/\d+(?:/|$)', path):
            _, _, _, raw_id, *resource = path.split('/')
            pdf_id = int(raw_id)
            reads.append((pdf_id, tuple(resource)))
            assert authenticated or pdf_id == 991504
            if pdf_id == 991503:
                return await route.fulfill(status=403, json={'detail': '没有该资源权限'})
            if not resource:
                if pdf_id == 991501:
                    await release_metadata.wait()
                title = 'Viewport manager fixture' if pdf_id == 991505 else 'Viewport fixture'
                return await route.fulfill(json={'id': pdf_id, 'title': title, 'content_hash': f'viewport-{pdf_id}',
                    'metadata': {'status': 'ready', 'page_count': 5, 'page_width_points': 420, 'page_height_points': 600},
                    'access': {'role': 'manager' if pdf_id == 991505 else 'viewer',
                               'capabilities': {'can_read': True, 'can_manage_access': pdf_id == 991505}},
                    'tags': [], 'my_state': {'current_page': 1, 'zoom': 'page-fit' if pdf_id == 991509 else 'page-width', 'state_json': {}}})
            if resource == ['ocr-text-stats']:
                if reads.count((pdf_id, tuple(resource))) == 1:
                    stats_started.set()
                    await release_stats.wait()
                    return await route.fulfill(json={'characters': 99, 'recognized_pages': 1})
                return await route.fulfill(json={'characters': 12345, 'recognized_pages': 3})
            if resource == ['access']:
                assert pdf_id == 991505 and authenticated
                method = route.request.method
                access_requests.append(method)
                if method == 'GET' and access_requests.count('GET') == 1:
                    return await route.fulfill(status=503, json={'detail': '暂时不可用'})
                if method == 'PUT':
                    proposed = route.request.post_data_json['grants']
                    assert proposed[0] == private_grant
                    if access_requests.count('PUT') == 1:
                        return await route.fulfill(status=403, json={'detail': '没有管理权限'})
                    grants = proposed
                return await route.fulfill(json={'resource_type': 'pdf', 'resource_id': pdf_id, 'grants': grants})
            if resource == ['outline']:
                if pdf_id in (991501, 991505):
                    if route.request.method == 'PUT':
                        assert pdf_id == 991505 and authenticated
                        payload = route.request.post_data_json
                        assert payload['revision'] == outline_revision
                        if any(entry['title'] == 'Conflict name' for entry in payload['entries']):
                            return await route.fulfill(status=409, json={'detail': '目录版本已变化'})
                        outline = payload['entries']
                        outline_saves.append(outline)
                        outline_revision = f'version-{len(outline_saves)}'
                    return await route.fulfill(json={'entries': outline, 'revision': outline_revision, 'can_embed': False})
                return await route.fulfill(json={'entries': [], 'revision': 'fixture', 'can_embed': False})
            if resource == ['reading-manifest']:
                return await route.fulfill(json={'mode': 'original', 'page_count': 5, 'revision': 'fixture'})
            if resource == ['content-url']:
                name = f'delayed-{pdf_id}' if pdf_id in release_original else 'original' if pdf_id in (991501, 991504, 991505) else 'offline'
                return await route.fulfill(json={'url': f'{base}/api/fixture-{name}.pdf', 'expires_in': 3600})
            if len(resource) == 3 and resource[0] == 'pages':
                page = int(resource[1])
                if resource[2] == 'preview':
                    if pdf_id == 991502 and page == 1 and reads.count((pdf_id, tuple(resource))) == 1:
                        return await route.fulfill(status=503, json={})
                    if pdf_id == 991509 and page == 1:
                        await release_preview.wait()
                    return await route.fulfill(body=previews[page - 1], content_type='image/png')
                if resource[2] == 'ocr':
                    text = f'Fixture word {page}'
                    return await route.fulfill(json={'geometry': {'width': 420, 'height': 600, 'rotation': 0}, 'page': page,
                        'text': text, 'tokens': [], 'characters': [],
                        'lines': [{'line_id': 'line', 'text': text, 'x': 105, 'y': 228, 'w': 125, 'h': 16}]})
        return await route.fulfill(json=[])

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        try:
            page = await browser.new_page(viewport={'width': 1440, 'height': 900})
            script_paths = []
            page.on('request', lambda request: script_paths.append(urlsplit(request.url).path) if request.resource_type == 'script' else None)
            await page.add_init_script("localStorage.setItem('token', 'pdf-viewport-fixture')")
            await page.route(lambda url: urlsplit(url).path.startswith('/api/'), fixture)
            await page.route_web_socket('**/api/access/context/events', lambda socket: None)
            await page.goto(f'{base}/reader?id=991501')
            await expect(page.get_by_role('status').get_by_text('正在读取 PDF 信息…')).to_be_visible()
            assert (991501, ('content-url',)) not in reads
            release_metadata.set()
            first = page.locator('.continuous-page[data-page="1"]')
            canvas = first.locator('canvas.continuous-canvas')
            await expect(canvas).to_be_visible()
            shelf_scripts = [path for path in script_paths if 'BookshelfPage' in path or 'mountReaderContent' in path]
            assert not shelf_scripts, shelf_scripts
            rgb = await canvas.evaluate('node => [...node.getContext("2d").getImageData(node.width / 2, node.height / 2, 1, 1).data]')
            assert rgb[2] > rgb[1] > rgb[0] and rgb[3] == 255, rgb
            assert (991501, ('ocr-text-stats',)) not in reads
            info_tool = page.get_by_role('button', name='信息', exact=True)
            await info_tool.click()
            info = page.locator('.pdf-info-panel:visible')
            await expect(info.get_by_text('可查看', exact=True)).to_be_visible()
            await expect(info.get_by_text('统计中…', exact=True)).to_be_visible()
            await asyncio.wait_for(stats_started.wait(), 10)
            async with page.expect_event('requestfailed', predicate=lambda req: req.url.endswith('/ocr-text-stats')):
                await info_tool.click()
            release_stats.set()
            await expect(info).to_have_count(0)
            await info_tool.click()
            await expect(info.get_by_text(re.compile(r'1\.235万 字.*已识别部分'))).to_be_visible()
            await expect(info.get_by_text('99 字（已识别部分）', exact=True)).to_have_count(0)
            await info_tool.click()
            await page.get_by_role('button', name='目录', exact=True).click()
            assert reads.count((991501, ('ocr-text-stats',))) == 2
            print('PASS React PDF info: delayed authorization, visibility-scoped statistics and cancellation')
            full_width = (await first.bounding_box())['width']
            stage = page.locator('.pdf-stage:visible')
            await stage.click(button='right', position={'x': 4, 'y': 100})
            menu = page.get_by_role('menu', name='阅读菜单')
            await menu.get_by_role('menuitem', name='裁剪空白边缘').click()
            await expect(first.locator('.pdf-page-crop.is-cropped')).to_have_css('overflow', 'hidden')
            assert (await first.bounding_box())['width'] < full_width
            await stage.click(button='right', position={'x': 4, 'y': 100})
            await menu.get_by_role('menuitem', name='恢复完整页面').click()
            await expect(first.locator('.pdf-page-crop')).not_to_have_class(re.compile('is-cropped'))

            toolbar = page.get_by_role('toolbar', name='阅读工具')
            await expect(toolbar.get_by_role('button', name='分享')).to_have_count(0)
            zoom = toolbar.get_by_role('combobox', name='缩放比例')
            await zoom.select_option('50')
            await expect(first).to_have_css('width', '280px')
            await toolbar.get_by_role('button', name='放大', exact=True).click()
            await expect(zoom).to_have_value('75')
            await expect(first).to_have_css('width', '420px')
            await zoom.select_option('page-width')
            assert not access_requests

            await page.get_by_role('button', name='下一页', exact=True).click()
            second = page.locator('.continuous-page[data-page="2"]')
            await expect(second.locator('.pdf-text-annotation-layer')).to_contain_text('Fixture word 2')
            await expect(second.locator('canvas.continuous-canvas')).to_be_in_viewport()
            await page.keyboard.press('Control+f')
            find = page.get_by_role('search', name='查找当前 PDF 页')
            await find.get_by_role('textbox').fill('Fixture word 2')
            await expect(find.locator('.find-count')).to_have_text('1 / 1')
            await expect(second.locator('.find-paint rect')).to_have_count(1)
            await page.keyboard.press('Escape')

            text_layer = second.locator('.pdf-page-crop-layer > .pdf-text-annotation-layer')
            await text_layer.evaluate('''root => {
                const range = document.createRange();
                range.selectNodeContents(root.querySelector('span'));
                const selection = window.getSelection();
                selection.removeAllRanges(); selection.addRange(range);
            }''')
            tools = page.get_by_role('toolbar', name='PDF 文本批注')
            await tools.get_by_role('button', name='批注', exact=True).click()
            dialog = page.get_by_role('dialog', name='添加批注')
            await dialog.get_by_role('textbox').fill('viewport comment')
            await dialog.get_by_role('button', name='保存').click()
            mark = text_layer.locator('mark.pdf-library-annotation')
            await expect(mark).to_have_attribute('title', 'viewport comment')
            saved = annotations['fixture-annotation']
            assert saved['resource_id'] == '991501' and saved['chapter_id'] == 'page:2' and saved['quote_text'] == 'Fixture word 2'
            await page.reload()
            next_page = page.get_by_role('button', name='下一页', exact=True)
            await expect(next_page).to_be_enabled()
            await next_page.click()
            await expect(second.locator('canvas.continuous-canvas')).to_be_in_viewport()
            await expect(mark).to_have_attribute('title', 'viewport comment')
            await mark.click()
            dialog = page.get_by_role('dialog', name='编辑批注')
            await dialog.get_by_role('textbox').fill('denied comment')
            await dialog.get_by_role('button', name='保存').click()
            await expect(dialog.get_by_role('alert')).to_contain_text('没有该批注权限')
            await expect(mark).to_have_attribute('title', 'viewport comment')
            await dialog.get_by_role('textbox').fill('updated comment')
            await dialog.get_by_role('button', name='保存').click()
            await expect(mark).to_have_attribute('title', 'updated comment')
            await mark.click(button='right')
            await page.get_by_role('dialog', name='删除批注').get_by_role('button', name='删除', exact=True).click()
            await expect(mark).to_have_count(0)
            assert not annotations
            print('PASS React PDF annotations: native selection, create, edit and delete')

            controls = await open_immersion(page)
            await controls.get_by_role('button', name='单页', exact=True).click()
            single = page.locator('.pdf-page-scroll .pdf-page-shell')
            await expect(single.locator('canvas.continuous-canvas')).to_be_visible()
            await expect(single.locator('.pdf-text-annotation-layer')).to_contain_text('Fixture word 2')
            await page.keyboard.press('ArrowRight')
            await expect(single).to_have_attribute('aria-label', '第 3 页')
            await expect(single.locator('canvas.continuous-canvas')).to_be_visible()
            await expect(single.locator('.pdf-text-annotation-layer')).to_contain_text('Fixture word 3')
            await page.keyboard.press('Control+f')
            await find.get_by_role('textbox').fill('Fixture word 3')
            await expect(find.locator('.find-count')).to_have_text('1 / 1')
            await page.keyboard.press('Escape')
            await controls.get_by_role('button', name='双页', exact=True).click()
            facing = page.locator('.pdf-facing-pages')
            await expect(facing.locator('canvas.continuous-canvas:visible')).to_have_count(2)
            await controls.get_by_role('button', name=re.compile('退出全屏')).click()
            await page.wait_for_function('document.fullscreenElement === null')
            await expect(page.locator('.pdf-continuous-scroll')).to_be_visible()
            print('PASS React PDF viewport: canvas, crop, text search, and continuous / single / facing navigation')

            toc = page.get_by_role('tree', name='PDF 目录')
            await toc.get_by_role('treeitem', name=re.compile('Introduction')).press('Shift+F10')
            directory_menu = page.get_by_role('menu', name='目录操作')
            await expect(directory_menu.get_by_role('menuitem', name='搜索该节')).to_be_focused()
            await expect(directory_menu.get_by_role('menuitem', name='重命名')).to_have_count(0)
            await expect(directory_menu.get_by_role('menuitem', name='添加当前页')).to_have_count(0)
            await page.keyboard.press('Escape')
            await expect(toc.get_by_role('treeitem', name=re.compile('Introduction'))).to_be_focused()

            await page.goto(f'{base}/reader?id=991502')
            preview = page.locator('.continuous-page[data-page="1"] .pdf-raster-preview')
            await preview.get_by_role('button', name='重试').click()
            await expect(preview.get_by_role('img', name='第 1 页')).to_be_visible()
            await expect(page.get_by_text(re.compile('原文件加载失败，当前以页面预览阅读'))).to_be_visible()
            selectable = page.locator('.continuous-page[data-page="1"] .ocr-selectable-text').first
            await expect(selectable).to_contain_text('Fixture word 1')
            copied = await selectable.evaluate('''text => {
                const selection = window.getSelection();
                selection.selectAllChildren(text);
                const clipboard = new DataTransfer();
                text.dispatchEvent(new ClipboardEvent('copy', { bubbles: true, cancelable: true, clipboardData: clipboard }));
                selection.removeAllRanges();
                return clipboard.getData('text/plain');
            }''')
            assert copied == 'Fixture word 1', copied
            controls = await open_immersion(page)
            await controls.get_by_role('button', name='双页', exact=True).click()
            spread = page.locator('.pdf-facing-pages')
            await expect(spread.get_by_role('img')).to_have_count(2)
            await expect(spread.get_by_role('img', name='第 2 页')).to_be_visible()
            print('PASS React PDF viewport: image retry and two-page fallback after original failure')

            await page.goto(f'{base}/reader?id=991509')
            scroll_box = page.locator('.pdf-continuous-scroll')
            placeholder = scroll_box.locator('.continuous-page[data-page="1"] .pdf-raster-preview')
            await expect(placeholder.get_by_text('第 1 页加载中…')).to_be_visible()

            async def measure_placeholder():
                return await scroll_box.evaluate('''node => {
                    const page = node.querySelector('.continuous-page');
                    const preview = node.querySelector('.continuous-page .pdf-raster-preview');
                    return { scrollWidth: node.scrollWidth, clientWidth: node.clientWidth,
                        clientHeight: node.clientHeight, pageWidth: page.getBoundingClientRect().width,
                        previewWidth: preview.getBoundingClientRect().width };
                }''')

            first_measure = await measure_placeholder()
            assert first_measure['scrollWidth'] <= first_measure['clientWidth'], first_measure
            assert first_measure['previewWidth'] <= first_measure['pageWidth'] + 1, first_measure
            await page.wait_for_timeout(400)
            second_measure = await measure_placeholder()
            assert second_measure['clientHeight'] == first_measure['clientHeight'], (first_measure, second_measure)
            assert second_measure['scrollWidth'] <= second_measure['clientWidth'], second_measure
            release_preview.set()
            await expect(placeholder.get_by_role('img', name='第 1 页')).to_be_visible()
            print('PASS React PDF viewport: page-fit preview placeholder cannot toggle a scrollbar or relayout the page')

            await page.goto(f'{base}/reader?id=991501')
            scroll_box = page.locator('.pdf-continuous-scroll')
            await expect(scroll_box.locator('.continuous-page[data-page="1"] canvas.continuous-canvas')).to_be_visible()
            page_three = scroll_box.locator('.continuous-page[data-page="3"]')
            canvas_three = page_three.locator('canvas.continuous-canvas')
            jump = page.get_by_role('toolbar', name='阅读工具').get_by_role('spinbutton', name='跳转页码')
            await jump.fill('3')
            await jump.press('Enter')
            await expect(canvas_three).to_be_visible()
            await expect(jump).to_have_value('3')
            await scroll_box.evaluate('''node => {
                const page = node.querySelector('.continuous-page[data-page="3"]');
                node.scrollTop += page.getBoundingClientRect().top - node.getBoundingClientRect().top - 90;
            }''')
            await page.wait_for_timeout(100)
            await page_three.evaluate('''page => {
                const canvas = page.querySelector('canvas.continuous-canvas');
                const probe = window.__pdfResizeProbe = { hidden: 0, loading: 0 };
                new MutationObserver(() => { if (canvas.hidden) probe.hidden += 1 })
                    .observe(canvas, { attributes: true, attributeFilter: ['hidden'] });
                new MutationObserver(() => { if (page.textContent.includes('第 3 页加载中')) probe.loading += 1 })
                    .observe(page, { subtree: true, childList: true, characterData: true, attributes: true });
            }''')
            before = await page_three.evaluate('''node => ({ width: node.getBoundingClientRect().width,
                top: node.getBoundingClientRect().top })''')
            reader_dock = page.locator('[data-react-workbench-dock]', has=page.locator('.pdf-continuous-scroll'))
            divider = reader_dock.get_by_role('separator', name='调整左侧区域大小')
            await expect(divider).to_be_visible()
            box = await divider.bounding_box()
            assert box
            x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
            await page.mouse.move(x, y)
            await page.mouse.down()
            for step in range(1, 9):
                await page.mouse.move(x + step * 10, y, steps=1)
                await page.wait_for_timeout(16)
            await page.mouse.up()
            await page.wait_for_timeout(500)
            probe = await page.evaluate('window.__pdfResizeProbe')
            after = await page_three.evaluate('''node => ({ width: node.getBoundingClientRect().width,
                top: node.getBoundingClientRect().top })''')
            assert probe['hidden'] == 0, probe
            assert probe['loading'] == 0, probe
            assert after['width'] < before['width'] - 20, (before, after)
            assert abs(after['top'] - before['top']) < 6, (before, after)
            await expect(canvas_three).to_be_visible()
            print('PASS React PDF viewport: dragging the dock divider rescales without hiding the canvas or moving the reading anchor')

            for pdf_id, (layout, selector) in enumerate([
                ('', '.continuous-page[data-page="1"]'),
                ('单页', '.pdf-page-shell[aria-label="第 1 页"]'),
                ('双页', '.facing-page[aria-label="第 1 页"]'),
            ], start=991506):
                await page.goto(f'{base}/reader?id={pdf_id}')
                if layout:
                    controls = await open_immersion(page)
                    await controls.get_by_role('button', name=layout, exact=True).click()
                waiting_page = page.locator(f'{selector}:visible')
                raster_layer = waiting_page.locator('.pdf-text-annotation-layer')
                await expect(raster_layer.locator('.ocr-selectable-text').first).to_have_text('Fixture word 1')
                await raster_layer.evaluate('root => window.getSelection().selectAllChildren(root)')
                await tools.get_by_role('button', name='批注', exact=True).click()
                dialog = page.get_by_role('dialog', name='添加批注')
                await dialog.get_by_role('textbox').fill('Draft from image preview')
                release_original[pdf_id].set()
                await expect(waiting_page.locator('canvas.continuous-canvas')).to_be_visible()
                await expect(raster_layer.locator('.ocr-selectable-text')).to_have_count(0)
                await expect(dialog.get_by_role('textbox')).to_have_value('Draft from image preview')
                await dialog.get_by_role('button', name='保存').click()
                mark = raster_layer.locator('mark.pdf-library-annotation')
                await expect(mark).to_have_attribute('title', 'Draft from image preview')
                assert annotations['fixture-annotation']['resource_id'] == str(pdf_id)
                del annotations['fixture-annotation']
            print('PASS React PDF annotations: preview drafts survive original canvas arrival in all layouts')

            await page.goto(f'{base}/reader?id=991503&reading=structured')
            await expect(page.locator('.pdf-stage').get_by_role('alert')).to_have_text('没有权限访问该 PDF')
            assert [resource for pdf_id, resource in reads if pdf_id == 991503] == [()]
            print('PASS React PDF viewport: denied documents do not request original or preview data')

            guest = await browser.new_page(viewport={'width': 1440, 'height': 900})
            await guest.route(lambda url: urlsplit(url).path.startswith('/api/'), fixture)
            await guest.goto(f'{base}/reader?id=991504')
            layer = guest.locator('.continuous-page[data-page="1"] .pdf-text-annotation-layer')
            await expect(layer).to_contain_text('Fixture word 1')
            await layer.evaluate('root => window.getSelection().selectAllChildren(root)')
            await expect(guest.locator('.pdf-selection-paint')).to_be_visible()
            await expect(guest.get_by_role('toolbar', name='PDF 文本批注')).to_have_count(0)
            assert all(authenticated for authenticated, _ in annotation_requests)
            print('PASS React PDF annotations: guest text selection without private annotation requests')

            await page.goto(f'{base}/reader?id=991505')
            jump = toolbar.get_by_role('spinbutton', name='跳转页码')
            await expect(jump).to_be_enabled()
            await jump.fill('4')
            await jump.press('Enter')
            await expect(page.locator('.continuous-page[data-page="4"] canvas')).to_be_in_viewport()
            await jump.fill('100')
            await jump.press('Enter')
            await expect(jump).to_have_value('5')
            await jump.fill('3')
            await jump.press('Escape')
            await expect(jump).to_have_value('5')
            await jump.fill('1')
            await jump.press('Tab')
            await expect(page.locator('.continuous-page[data-page="1"] canvas')).to_be_in_viewport()

            await toolbar.get_by_role('button', name='分享').click()
            share = page.get_by_role('dialog', name='分享 PDF')
            share_switch = share.get_by_role('switch', name='公开查看')
            await expect(share.get_by_role('alert')).to_contain_text('读取分享设置失败')
            await expect(share_switch).to_be_disabled()
            await share.get_by_role('button', name='重新加载').click()
            await expect(share_switch).to_be_enabled()
            await share_switch.click()
            await expect(share.get_by_role('alert')).to_contain_text('更新分享设置失败')
            await expect(share_switch).not_to_be_checked()
            assert grants == [private_grant]
            await share_switch.click()
            await expect(share_switch).to_be_checked()
            await expect(share.get_by_role('textbox', name='公开链接')).to_have_value(f'{base}/reader?id=991505')
            assert grants == [private_grant, {'subject_type': 'anonymous', 'subject_user_id': None, 'role': 'viewer'}]
            await share_switch.click()
            await expect(share_switch).not_to_be_checked()
            await expect(share.get_by_role('textbox', name='公开链接')).to_have_count(0)
            assert grants == [private_grant]
            await share.get_by_role('button', name='关闭', exact=True).click()
            await expect(share).to_have_count(0)
            print('PASS React PDF toolbar and share dialog: page input, zoom, denied update and private grants')

            first_row = toc.get_by_role('treeitem', name=re.compile('Introduction'))
            rename = directory_menu.get_by_role('menuitem', name='重命名')
            await first_row.press('Shift+F10')
            await rename.click()
            title_field = toc.get_by_role('textbox', name='目录标题')
            await title_field.fill('Conflict name')
            await title_field.press('Enter')
            panel = page.locator('.pdf-outline-panel:visible')
            await expect(panel.get_by_role('alert')).to_contain_text('目录版本已变化')
            await expect(first_row).to_be_visible()
            assert not outline_saves
            await panel.get_by_role('button', name='重新加载').click()
            await first_row.press('Shift+F10')
            await rename.click()
            await title_field.fill('Revised introduction')
            await title_field.press('Enter')
            revised = toc.get_by_role('treeitem', name=re.compile('Revised introduction'))
            await expect(revised).to_be_visible()
            assert outline[0]['title'] == 'Revised introduction'

            await revised.press('Shift+F10')
            await directory_menu.get_by_role('menuitem', name='添加当前页').click()
            dialog = page.get_by_role('dialog', name='添加目录')
            await dialog.get_by_role('textbox', name='目录标题').fill('New bookmark')
            await dialog.get_by_role('button', name='添加').click()
            added = toc.get_by_role('treeitem', name=re.compile('New bookmark'))
            await expect(added).to_be_visible()
            await added.press('Alt+ArrowUp')
            await expect(toc.locator('.outline-title')).to_have_text(['Revised introduction', 'New bookmark', 'Second chapter'])
            async with page.expect_response(lambda response: response.request.method == 'PUT'
                                            and urlsplit(response.url).path.endswith('/991505/outline')):
                await added.drag_to(revised)
            assert next(entry['level'] for entry in outline if entry['title'] == 'New bookmark') == 1
            await revised.press('Shift+F10')
            await directory_menu.get_by_role('menuitem', name='删除', exact=True).click()
            dialog = page.get_by_role('dialog', name='删除目录')
            await expect(dialog).to_contain_text('1 个子项')
            await dialog.get_by_role('button', name='删除', exact=True).click()
            await expect(revised).to_have_count(0)
            assert [entry['title'] for entry in outline] == ['Second chapter']
            print('PASS React PDF outline: reader keyboard menu, revision conflict, rename, add, reorder, drag and subtree deletion')

            outline = [dict(id=f'bookmark-{index}', title=f'Bookmark {index}', page=1, level=0) for index in range(40)]
            await page.reload()
            await expect(toc).to_have_attribute('data-overflow', '')
            height, tail = await toc.evaluate('element => { '
                'element.scrollTop = element.scrollHeight; '
                'return [element.clientHeight, element.scrollHeight - element.firstElementChild.offsetHeight]; }')
            assert abs(tail - height * 0.2) <= 1, (height, tail)
            await toc.click(button='right', position={'x': 12, 'y': height - 8})
            await expect(directory_menu.get_by_role('menuitem', name='全部展开')).to_be_visible()
            await expect(directory_menu.get_by_role('menuitem', name='重命名')).to_have_count(0)
            print('PASS React PDF outline: overflow reserves 20 percent for the background menu')

            await page.keyboard.press('Escape')
            await page.set_viewport_size({'width': 390, 'height': 720})
            more = toolbar.get_by_role('button', name='更多工具')
            await expect(zoom).to_be_hidden()
            await more.click()
            await expect(zoom).to_be_visible()
            await zoom.scroll_into_view_if_needed()
            await expect(zoom).to_be_in_viewport()
            print('PASS React PDF toolbar: narrow view can reveal and scroll to the extra tools')

            await page.set_viewport_size({'width': 1440, 'height': 900})
            pdf_tab = page.locator('.editor-tab-strip [role="tab"][aria-selected="true"]').first
            label = (await pdf_tab.inner_text()).strip()
            before = reads.count((991505, ()))
            async with page.expect_request(lambda request: 'BookshelfPage' in request.url):
                await page.get_by_role('menuitem', name='文件', exact=True).click()
                await page.get_by_role('menuitem', name='打开书架', exact=True).click()
            await expect(page.locator('.workspace-shelf:visible .pdf-library-page')).to_be_visible()
            await expect(page.locator('.pdf-stage:visible')).to_have_count(0)
            search = page.get_by_role('searchbox', name='搜索图书')
            await search.fill('retained shelf query')
            await page.get_by_role('tab', name=label, exact=True).click()
            await expect(page.locator('.pdf-stage:visible')).to_be_visible()
            assert reads.count((991505, ())) == before
            await page.get_by_role('tab', name='书架', exact=True).click()
            await expect(search).to_have_value('retained shelf query')
            print('PASS native PDF workspace loads the React shelf on demand and retains the document')
        finally:
            await browser.close()


asyncio.run(main())
