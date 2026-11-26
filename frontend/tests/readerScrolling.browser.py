"""Full reader route: fixed frame and independent long-content scroll regions.

Run with Vite: uv run --with playwright python frontend/tests/readerScrolling.browser.py
CODEYUN_BROWSER_TEST_URL can select a deployed frontend. All API requests are
fixtures, so this isolated browser never reads or changes an owner's books.
"""
import asyncio
import os
import re
from urllib.parse import parse_qs, urlparse

from playwright.async_api import async_playwright, expect


async def verify_reader_options(page):
    async def open_settings():
        await page.get_by_role('menuitem', name='设置', exact=True).click()
        await page.get_by_role('menuitem', name='打开设置', exact=True).click()
        return page.locator('.reader-settings:visible')

    settings = await open_settings()
    search = settings.get_by_role('searchbox', name='搜索配置')
    font = settings.get_by_role('spinbutton', name='字号（px）')
    theme = settings.get_by_role('combobox', name='主题')
    await search.fill('无匹配项')
    await expect(settings.get_by_text('没有匹配的配置')).to_be_visible()
    await search.fill('字号')
    await expect(font).to_be_visible()
    await expect(theme).to_have_count(0)
    await font.fill('99')
    await font.press('Enter')
    await expect(font).to_have_value('24')
    await search.clear()
    await theme.select_option('dark')
    await expect(page.locator('.react-reader-workspace')).to_have_class(re.compile('is-reader-theme-dark'))

    await page.get_by_role('tab', name='Scroll fixture', exact=False).filter(visible=True).click()
    book = page.locator('.book-document:visible')
    await book.click(button='right')
    menu = page.get_by_role('menu', name='阅读菜单')
    font_menu = menu.get_by_role('menuitem', name='字体大小')
    await expect(font_menu).to_be_focused()
    await page.keyboard.press('ArrowRight')
    await expect(menu.get_by_role('menuitem', name='放大')).to_be_disabled()
    await expect(menu.get_by_role('menuitem', name='缩小')).to_be_focused()
    await page.keyboard.press('Enter')
    await expect(menu).to_be_hidden()
    assert await page.evaluate("localStorage.getItem('codeyun.library.reader-font-size')") == '23'
    await book.click(button='right')
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('ArrowRight')
    await expect(menu.get_by_role('menuitemradio', name='深色')).to_have_attribute('aria-checked', 'true')
    await menu.get_by_role('menuitemradio', name='护眼').click()
    await expect(page.locator('.react-reader-workspace')).to_have_class(re.compile('is-reader-theme-eye-care'))
    await book.click(button='right')
    await page.keyboard.press('Escape')
    await expect(menu).to_be_hidden()

    await book.click(button='right')
    await menu.get_by_role('menuitem', name='编辑正文').click()
    await expect(book).to_have_class(re.compile('is-editing'))
    editor = book.get_by_role('textbox', name='编辑正文')
    await editor.press('Home')
    await editor.press('X')
    await editor.press('Y')
    await expect(editor).to_contain_text('xy', ignore_case=True)
    await page.get_by_role('button', name='完成', exact=True).click()
    await expect(page.get_by_role('alert').get_by_text('文章版本已变化')).to_be_visible()
    await expect(editor).to_contain_text('xy', ignore_case=True)
    await page.get_by_role('button', name='取消', exact=True).click()
    await book.click(button='right')
    async with page.expect_request(lambda request: request.url.endswith('/source-sync')) as preview:
        await menu.get_by_role('menuitem', name='同步原站').click()
    assert (await preview.value).post_data_json == {'mode': 'preview', 'revision': '1'}
    sync_dialog = page.get_by_role('dialog', name='同步原站')
    async with page.expect_request(lambda request: request.url.endswith('/source-sync')) as applied:
        await sync_dialog.get_by_role('button', name='保存同步基线').click()
    assert (await applied.value).post_data_json == {'mode': 'apply', 'revision': '1'}
    await expect(sync_dialog).to_have_count(0)

    settings = await open_settings()
    await expect(settings.get_by_role('combobox', name='主题')).to_have_value('eye-care')
    await expect(settings.get_by_role('spinbutton', name='字号（px）')).to_have_value('23')
    await settings.get_by_role('combobox', name='主题').select_option('standard')
    font = settings.get_by_role('spinbutton', name='字号（px）')
    await font.fill('15')
    await font.press('Enter')
    await page.get_by_role('tab', name='Scroll fixture', exact=False).filter(visible=True).click()
    print('PASS React settings and context menu: search, font limits, keyboard, theme, edit, sync preview')


async def verify_annotation(page):
    paragraph = page.locator('.book-document:visible .rich-text-document-reader p').first
    await paragraph.scroll_into_view_if_needed()
    await paragraph.evaluate('''element => {
        const range = document.createRange()
        range.setStart(element.firstChild, 0)
        range.setEnd(element.firstChild, 6)
        const selection = window.getSelection()
        selection.removeAllRanges()
        selection.addRange(range)
        document.dispatchEvent(new Event('selectionchange'))
    }''')
    toolbar = page.get_by_role('toolbar', name='文本批注')
    async with page.expect_request(lambda request: request.method == 'POST' and request.url.endswith('/library-annotations')) as saved:
        await toolbar.get_by_role('button', name='高亮').click()
    annotation = (await saved.value).post_data_json
    assert annotation['quote_text'] == 'scroll' and annotation['end_offset'] - annotation['start_offset'] == 6
    mark = paragraph.locator('mark[data-annotation-id="scroll-highlight"]')
    await expect(mark).to_have_text('scroll')
    await expect(toolbar).to_have_count(0)
    await mark.click()
    edit = page.get_by_role('dialog', name='编辑批注')
    await edit.get_by_role('textbox').fill('样例批注')
    async with page.expect_request(lambda request: request.method == 'PATCH' and request.url.endswith('/scroll-highlight')) as edited:
        await edit.get_by_role('button', name='保存').click()
    assert (await edited.value).post_data_json == {'comment_text': '样例批注'}
    await expect(mark).to_have_attribute('title', '样例批注')
    await mark.click(button='right')
    await page.get_by_role('dialog', name='删除批注').get_by_role('button', name='删除').click()
    await expect(mark).to_have_count(0)
    print('PASS React ebook annotations: highlight, edit and delete')


async def verify_reader_tree(page):
    toc = page.locator('.dock-region.left .reader-tree:visible')
    first = toc.locator('button[title="Chapter 0"]')
    child = toc.locator('button[title="Chapter 3"]')
    await expect(child).to_be_visible()
    await toc.get_by_role('button', name='收起Chapter 0', exact=True).click()
    await expect(child).to_have_count(0)
    assert await page.evaluate("localStorage.getItem('codeyun.reader.tree.scroll-fixture')") == '["c0"]'
    await toc.get_by_role('button', name='展开Chapter 0', exact=True).click()
    await expect(child).to_be_visible()
    await expect(toc).to_have_attribute('data-overflow', '')
    assert await toc.evaluate("""e => Math.abs((e.scrollHeight - e.firstElementChild.offsetHeight) / e.clientHeight - .2) < .01""")

    await first.click(button='right')
    menu = page.get_by_role('menu', name='目录操作')
    trigger = menu.get_by_role('menuitem', name='大纲起始层级')
    await trigger.press('ArrowRight')
    auto = menu.get_by_role('menuitemradio', name='自动')
    await expect(auto).to_be_focused()
    await auto.press('End')
    last = menu.get_by_role('menuitemradio', name='4 级')
    await expect(last).to_be_focused()
    await last.press('Escape')
    await expect(trigger).to_be_focused()
    await trigger.press('Escape')
    await expect(menu).to_have_count(0)
    await expect(first).to_be_focused()

    await first.press('Shift+F10')
    await trigger.press('ArrowRight')
    await menu.get_by_role('menuitemradio', name='2 级').click()
    await expect(menu).to_have_count(0)
    await expect(child).to_have_count(0)
    assert await page.evaluate("localStorage.getItem('codeyun.reader.outline-level.scroll-fixture')") == '2'
    await first.press('Shift+F10')
    await trigger.press('ArrowRight')
    await auto.click()
    await expect(child).to_be_visible()
    print('PASS React TOC: collapse persistence, keyboard outline levels, focus and overflow tail')


async def main():
    toc = [dict(title=f'Chapter {i}', number=str(i), level=2 if i == 3 else 1, anchor=f'c{i}',
                parent_anchor='c0' if i == 3 else None, source_post_number=None, inferred=False) for i in range(180)]
    content = '<a href="https://fde-wiki.github.io/">Source fixture</a>' + ''.join(
        f'<article data-article-id="c{i}"><h1>Chapter {i}</h1>'
        + ('<a class="imported-book-image-link" href="/dsp-calc/favicon.ico"><img src="/dsp-calc/favicon.ico" alt="正文图片" width="32" height="32"></a>' if i == 0 else '')
        + ''.join(f'<h2>Section {j}</h2><p>{"scroll fixture " * 6}</p>'
                  for j in range(60 if i < 3 else 1)) + '</article>' for i in range(180))
    book = dict(id='scroll-fixture', title='Scroll fixture', author='', revision='1',
                book_kind='html', format='html', content_html=content, content_markdown='', toc=toc,
                capabilities=dict(edit_mode='html', can_annotate=True, can_edit_content=True,
                                  source_policy='owned'), bookshelf_placement={})
    search_requests = []
    release_slow_search = asyncio.Event()
    slow_search_finished = asyncio.Event()
    ocr_requests = []
    release_ocr_pause = asyncio.Event()
    ocr_jobs = {
        '999995': dict(status='idle', total=0, completed=0, failed=0, current_page=None, error=None),
        '999996': dict(status='paused', total=2, completed=1, failed=0, current_page=None, error=None),
    }
    section_requests = []
    recognized_pages = set()
    section_titles = {1: '开篇', 13: '中段', 21: '后段'}
    release_section_outline = asyncio.Event()
    release_section_batch = asyncio.Event()
    saved_annotation = None

    async def fixture(route):
        nonlocal saved_annotation
        url = urlparse(route.request.url)
        path = url.path.removeprefix('/api/')
        data = []
        second = path.endswith('999998') or path.endswith('scroll-fixture-2')
        if path in ('reader-workspace/resources/999997', 'reader-workspace/resources/999996',
                    'reader-workspace/resources/999995', 'reader-workspace/resources/999994'):
            id = path.rsplit('/', 1)[1]
            data = dict(kind='pdf', id=id, publicId=int(id), title='PDF fixture')
        elif path in ('pdf-documents/999996', 'pdf-documents/999995'):
            manager = path.endswith('999995')
            data = dict(id=999995 if manager else 999996, title='OCR PDF fixture' if manager else 'Search PDF fixture',
                        metadata=dict(page_count=2), tags=[], access=dict(role='manager' if manager else 'viewer',
                        capabilities={'can_manage_access': manager}),
                        my_state=dict(current_page=1, sidebar_open=True, state_json={'sidebar_tab': 'search'}))
        elif path in ('pdf-documents/999996/ocr-job', 'pdf-documents/999995/ocr-job'):
            pdf_id = path.split('/')[1]
            data = ocr_jobs[pdf_id]
            if route.request.method == 'POST':
                action = route.request.post_data_json['action']
                ocr_requests.append((pdf_id, action))
                if pdf_id == '999996':
                    await route.fulfill(status=403, json={'detail': '没有该资源权限'})
                    return
                if action == 'pause':
                    await release_ocr_pause.wait()
                    data.update(status='paused')
                elif action in ('start', 'resume'):
                    data.update(status='running', total=2)
                await route.fulfill(status=202, json=data)
                return
            ocr_requests.append((pdf_id, 'read'))
        elif path == 'pdf-documents/999996/outline':
            data = dict(entries=[
                dict(id='chapter-1', title='第一章', page=1, level=1),
                dict(id='patterns', title='模式', page=1, level=2),
                dict(id='pattern-a', title='模式甲', page=1, level=3),
                dict(id='chapter-2', title='第二章', page=2, level=1),
            ], revision='fixture', custom=False, can_embed=False)
        elif path == 'pdf-documents/999996/reading-pages':
            params = parse_qs(url.query)
            data = [dict(page=number, available=True, blocks=[
                dict(kind='paragraph', text='甲匹配项。乙匹配项。', indent_em=0, bbox=[0, 0, 1, 1]),
            ]) for number in range(int(params['start'][0]), int(params['end'][0]) + 1)]
        elif path == 'pdf-documents/999995/outline':
            data = dict(entries=[], revision='fixture', custom=False, can_embed=False)
        elif path == 'pdf-documents/999994':
            data = dict(id=999994, title='Structured PDF fixture', metadata=dict(page_count=33), tags=[],
                        access=dict(role='viewer', capabilities={}), my_state=dict(current_page=4))
        elif path == 'pdf-documents/999994/outline':
            await release_section_outline.wait()
            data = dict(entries=[dict(id=f'section-{number}', title=title, page=number, level=0)
                                 for number, title in section_titles.items()],
                        revision='fixture', custom=False, can_embed=False)
        elif path == 'pdf-documents/999994/pages/22/ocr':
            assert route.request.method == 'POST'
            recognized_pages.add(22)
            data = {'page': 22}
        elif path == 'pdf-documents/999994/reading-pages':
            params = parse_qs(url.query)
            interval = int(params['start'][0]), int(params['end'][0])
            section_requests.append(interval)
            if interval == (5, 12) and section_requests.count(interval) == 1:
                await route.fulfill(status=503, json={})
                return
            if interval == (29, 33) and section_requests.count(interval) == 1:
                await release_section_batch.wait()
            data = []
            for number in range(interval[0], interval[1] + 1):
                blocks = [dict(id=f'text-{number}', kind='paragraph', text=f'正文第 {number} 页。' * 120,
                               indent_em=0, font_scale=1, align='justify')]
                if number in section_titles:
                    blocks.insert(0, dict(id=f'title-{number}', kind='heading', text=section_titles[number],
                                          indent_em=0, font_scale=1, align='center'))
                available = number != 22 or number in recognized_pages
                data.append(dict(page=number, available=available, blocks=blocks if available else []))
        elif path == 'pdf-documents/999996/search':
            params = parse_qs(url.query)
            query = params['q'][0]
            start = int(params['start'][0])
            end = int(params['end'][0]) if 'end' in params else None
            offset = int(params.get('offset', ['0'])[0])
            search_requests.append((query, start, end, offset))
            if query == '慢请求':
                await release_slow_search.wait()
                try:
                    await route.fulfill(json=dict(total=91, pages=[], hits=[]))
                finally:
                    slow_search_finished.set()
                return
            if query == '拒绝':
                await route.fulfill(status=403, json={'detail': '无权搜索该 PDF'})
                return
            if query == '分页':
                hits = [dict(page=1, occurrence=n, snippet=f'{n}分页', block=n, start=0, end=3) for n in range(22)]
                hits[1].update(block=0, start=2, end=4, snippet='页子')
                hits[3].update(end=10, snippet='<b>3分页</b>')
                if end == 1 and offset == 4 and search_requests.count((query, 1, 1, 4)) == 1:
                    await route.fulfill(status=503, json={})
                    return
                data = dict(total=23, pages=[dict(page=1, count=22, snippet='分页'), dict(page=2, count=1, snippet='分页')],
                            hits=hits[:4] if end is None else hits[offset:offset + 4])
            elif end == 1:
                data = dict(total=0, pages=[], hits=[])
            else:
                data = dict(total=2, pages=[dict(page=2, count=2, snippet='甲匹配项。乙匹配项。')], hits=[
                    dict(page=2, occurrence=0, snippet='甲匹配项。'), dict(page=2, occurrence=1, snippet='乙匹配项。'),
                ])
        elif path == 'pdf-documents/999997':
            await route.fulfill(status=404, json={})
            return
        elif path in ('reader-workspace/resources/999999', 'reader-workspace/resources/999998'):
            data = dict(kind='ebook', id='scroll-fixture-2' if second else book['id'],
                        publicId=999998 if second else 999999, title='Second fixture' if second else book['title'])
        elif path in ('linux-do-books/scroll-fixture', 'linux-do-books/scroll-fixture-2'):
            data = {**book, 'id': 'scroll-fixture-2' if second else book['id'],
                    'title': 'Second fixture' if second else book['title']}
        elif path == 'linux-do-books/scroll-fixture/source-sync':
            data = dict(checked=1, updated=[], added=[], conflicts=[], errors={}, revision='1')
        elif path.startswith('linux-do-books/scroll-fixture/articles/') and route.request.method == 'PUT':
            await route.fulfill(status=409, json={'detail': '文章版本已变化'})
            return
        elif path == 'library-annotations':
            if route.request.method == 'POST':
                saved_annotation = dict(**route.request.post_data_json, id='scroll-highlight', position_json={}, created_at=1, updated_at=1)
                data = saved_annotation
            elif saved_annotation:
                params = parse_qs(url.query)
                if params.get('resource_id') == [saved_annotation['resource_id']] and params.get('chapter_id') == [saved_annotation['chapter_id']]:
                    data = [saved_annotation]
        elif path == 'library-annotations/scroll-highlight':
            if route.request.method == 'PATCH' and saved_annotation:
                saved_annotation.update(route.request.post_data_json)
                data = saved_annotation
            elif route.request.method == 'DELETE':
                saved_annotation = None
        elif path.endswith('reading-state'):
            data = dict(chapter_id='c0', character_offset=0)
        await route.fulfill(json=data)

    selectors = ['.book-document', '.reader-tree', '.rich-text-outline-list', '.book-search-results']
    async def state(page):
        return await page.evaluate("""selectors => ({
            scroll: selectors.map(s => document.querySelector(s).scrollTop),
            frames: ['.workspace-menu', '.dock-workspace', '.reader-content', '.dock-region.left',
                '.dock-region.right', '.dock-region.bottom'].map(s => {
                const r = document.querySelector(s).getBoundingClientRect();
                return [r.x, r.y, r.width, r.height];
            }),
            outer: [document.scrollingElement.scrollTop, document.querySelector('.page-shell-main').scrollTop],
            overflow: getComputedStyle(document.querySelector('.page-shell-main')).overflowY
        })""", selectors)

    async with async_playwright() as p:
        engine = os.environ.get('CODEYUN_BROWSER_TEST_ENGINE', 'chromium')
        browser = await (p.webkit.launch(headless=True) if engine == 'webkit' else p.chromium.launch(channel='chrome', headless=True))
        try:
            page = await browser.new_page()
            await page.route(lambda url: urlparse(url).path.startswith('/api/'), fixture)
            await page.add_init_script("""localStorage.setItem('codeyun.reader-workspace:guest',JSON.stringify({
                version:1,tabs:[{kind:'ebook',id:'scroll-fixture',title:'Scroll fixture',publicId:999999},
                    {kind:'ebook',id:'scroll-fixture-2',title:'Second fixture',publicId:999998}],
                active:'ebook:scroll-fixture',shelfOpen:true,shelfActive:false,layout:{version:2,regions:{
                    left:{visible:true,size:250,tools:['toc'],active:['toc']},
                    right:{visible:true,size:250,tools:['outline'],active:['outline']},
                    bottom:{visible:true,size:200,tools:['search'],active:['search']}
                }}}))""")
            base = os.environ.get('CODEYUN_BROWSER_TEST_URL', 'http://localhost:5173')
            for ui in (1, 2):
                await page.set_viewport_size(dict(width=1440, height=900))
                await page.goto(f'{base}/reader?id=999999&ui={ui}')
                await page.locator('.book-document p').first.wait_for()
                if not await page.get_by_placeholder('搜索全文', exact=True).is_visible():
                    print(await page.evaluate("""() => ({url:location.href,regions:[...document.querySelectorAll('.dock-region,.dock-workspace,.reader-tab-host,.book-document')].map(e=>({class:e.className,rect:JSON.stringify(e.getBoundingClientRect()),display:getComputedStyle(e).display,visibility:getComputedStyle(e).visibility}))})"""), flush=True)
                    await page.screenshot(path=os.path.join(os.environ['TEMP'],'codeyun','webkit-reader-diagnostic.png'))

                await page.get_by_placeholder('搜索全文', exact=True).fill('fixture')
                await page.locator('.book-search-result').first.wait_for()
                results = page.locator('.book-search-results')
                await expect(results).to_have_attribute('data-overflow', '')
                assert await results.evaluate(
                    'e => Math.abs((e.scrollHeight - e.firstElementChild.offsetHeight) / e.clientHeight - .2) < .02')
                for width, height in ((1440, 900), (1024, 768), (700, 600), (900, 420)):
                    await page.set_viewport_size(dict(width=width, height=height))
                    await page.wait_for_timeout(300)
                    for selector in selectors:
                        await page.locator(selector).evaluate('e => e.scrollTop = 0')
                    initial = await state(page)
                    assert await page.locator('.page-shell-main > .pane-body').evaluate("e => getComputedStyle(e).overflowY") == 'hidden', initial
                    assert initial['outer'] == [0, 0], initial
                    assert all(y >= 0 and y + h <= height + 1 for _, y, _, h in initial['frames']), initial
                    for index, selector in enumerate(selectors):
                        before = await state(page)
                        area = page.locator(selector)
                        bounds = await area.bounding_box()
                        await page.mouse.move(bounds['x'] + bounds['width'] / 2,
                                              bounds['y'] + bounds['height'] / 2)
                        await page.mouse.wheel(0, 200)
                        await page.wait_for_timeout(300)
                        after = await state(page)
                        assert after['scroll'][index] > before['scroll'][index], (selector, before, after)
                        assert all(after['scroll'][i] == before['scroll'][i] for i in range(4) if i != index), (selector, before, after)
                        assert after['frames'] == before['frames'] and after['outer'] == [0, 0], (selector, after)
                        # Reaching the scroll boundary must not move the containing workbench.
                        await area.evaluate('e => e.scrollTop = e.scrollHeight')
                        await page.mouse.wheel(0, 800)
                        await page.wait_for_timeout(150)
                        assert (await state(page))['outer'] == [0, 0]
                    print(f'PASS ui={ui} {width}x{height}: body/TOC/outline/bottom scroll independently')
                await page.set_viewport_size(dict(width=1440, height=900))
                for name in ('Second fixture', 'Scroll fixture', '书架', 'Second fixture', 'Scroll fixture'):
                    await page.get_by_role('tab', name=re.compile('^' + name)).filter(visible=True).click()
                    if name == '书架':
                        continue
                    area = page.locator('.book-document:visible')
                    await area.wait_for()
                    await area.evaluate('e => e.scrollTop = 0')
                    bounds = await area.bounding_box()
                    tabs = await page.locator('.editor-tab-strip:visible').bounding_box()
                    await page.mouse.move(bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2)
                    await page.mouse.wheel(0, 200)
                    await page.wait_for_timeout(250)
                    assert await area.evaluate('e => e.scrollTop') > 0
                    assert await page.locator('.editor-tab-strip:visible').bounding_box() == tabs
                print(f'PASS ui={ui}: restored tabs and return from bookshelf retain body scrolling')
                # Every chapter switch begins at its own heading, even after the
                # previous long chapter reaches its bottom. No touch/resize follows.
                for chapter in (1, 2, 0, 2, 1, 0):
                    area = page.locator('.book-document:visible')
                    await area.evaluate('e => e.scrollTop = e.scrollHeight')
                    await page.locator('.reader-tree:visible').locator(f'button[title="Chapter {chapter}"]').click()
                    heading = area.locator('.rich-text-document-reader h1').first
                    await expect(heading).to_have_text(f'Chapter {chapter}')
                    await page.wait_for_function("""() => [...document.querySelectorAll('.book-document')]
                        .some(element => element.getClientRects().length && element.scrollTop < 2)""")
                    assert await area.evaluate('e => e.scrollTop') < 2
                    frame = await area.bounding_box()
                    heading_bounds = await heading.bounding_box()
                    assert frame['y'] <= heading_bounds['y'] < frame['y'] + frame['height']
                print(f'PASS ui={ui}: 6 long-chapter switches show first heading without extra input')

                if ui == 1:
                    book_search = page.get_by_role('searchbox', name='搜索全文')
                    await book_search.fill('Section 12')
                    await book_search.press('Enter')
                    match = page.locator('.book-document:visible mark.book-search-hit[data-search-ordinal="0"]')
                    await expect(match).to_have_text('Section 12')
                    await expect(match).to_be_focused()
                    await page.get_by_role('button', name='清除搜索').click()
                    await expect(match).to_have_count(0)
                    await page.locator('.book-document:visible').get_by_role('link', name='正文图片').click()
                    image = page.get_by_role('dialog', name='图片预览')
                    await expect(image.get_by_alt_text('正文图片预览')).to_have_attribute('src', '/dsp-calc/favicon.ico')
                    await page.keyboard.press('Escape')
                    await expect(image).to_have_count(0)
                    print('PASS React ebook tools: search focus, clear highlights, image preview and Escape')
                    await verify_reader_tree(page)
                    await verify_reader_options(page)
                    await verify_annotation(page)
                    await expect(page.locator('[data-react-workbench-dock]:visible')).to_have_count(1)
                    toc_button = page.locator('.dock-region.left:visible').get_by_role('button', name='目录', exact=True)
                    await toc_button.click(button='right')
                    tools = page.get_by_role('menu', name='目录工具菜单')
                    await tools.get_by_role('menuitem', name='移到底部').click()
                    await expect(page.locator('.dock-region.bottom:visible [data-dock-tool=toc]')).to_be_visible()
                    await page.locator('.dock-region.bottom:visible').get_by_role('button', name='目录', exact=True).click(button='right')
                    await tools.get_by_role('menuitem', name='移到左侧').click()
                    await expect(page.locator('.dock-region.left:visible [data-dock-tool=toc]')).to_be_visible()
                    await page.set_viewport_size(dict(width=390, height=844))
                    mobile = page.get_by_role('navigation', name='工作台工具')
                    await mobile.get_by_role('button', name='目录', exact=True).click()
                    panel = page.locator('.mobile-tool-panel:visible')
                    await expect(panel.locator('.reader-tree')).to_be_visible()
                    await page.keyboard.press('Escape')
                    await expect(panel).to_have_count(0)
                    await expect(mobile.get_by_role('button', name='目录', exact=True)).to_be_focused()
                    await page.set_viewport_size(dict(width=1440, height=900))
                    await expect(page.locator('.dock-region.left:visible .reader-tree')).to_be_visible()
                    print('PASS React reader dock: move tools, mobile overlay and focus restoration')

                await page.get_by_role('menuitem', name='窗口', exact=True).click()
                await page.get_by_role('menuitem', name='沉浸式全屏').click()
                await page.locator('.reader-immersion-root.is-immersive').wait_for()
                assert not await page.get_by_role('menubar', name='工作区菜单').is_visible()
                await page.get_by_role('button', name='展开阅读菜单').click()
                controls = page.get_by_role('toolbar', name='沉浸式阅读')
                await controls.get_by_role('button', name='双页').click()
                await controls.locator('button[aria-pressed="true"]', has_text='双页').wait_for()
                status = controls.locator('.immersion-page-status')
                await expect(status).to_have_text(re.compile(r'\d+–\d+ / \d+'))
                before = await status.inner_text()
                area = page.locator('.book-document:visible')
                bounds = await area.bounding_box()
                await page.mouse.move(bounds['x'] + bounds['width'] / 2, bounds['y'] + bounds['height'] / 2)
                await page.mouse.wheel(0, 240)
                await expect(controls).to_be_hidden()
                await page.get_by_role('button', name='展开阅读菜单').click()
                await expect(status).not_to_have_text(before)
                await controls.get_by_role('button', name=re.compile('退出全屏')).click()
                await page.locator('.reader-immersion-root.is-immersive').wait_for(state='hidden')
                await expect(page.get_by_role('menubar', name='工作区菜单')).to_be_visible()
                await expect(page.locator('.reader-tree:visible')).to_be_visible()
                print(f'PASS ui={ui}: fullscreen controls, facing pages, wheel turn and workbench restoration')

            paginated = await browser.new_page(viewport=dict(width=1200, height=820))
            try:
                await paginated.route(lambda url: urlparse(url).path.startswith('/api/'), fixture)
                await paginated.goto(f'{base}/reader?id=999999&mode=paginated')
                viewport = paginated.locator('.book-document:visible')
                footer = paginated.locator('footer[aria-label="翻页控制"]')
                previous = footer.get_by_role('button', name='上一页')
                next_page = footer.get_by_role('button', name='下一页')
                page_number = footer.locator('strong')
                await expect(next_page).to_be_enabled()
                await expect(previous).to_be_disabled()
                await next_page.click()
                await expect(page_number).to_have_text('2')
                await paginated.wait_for_function("document.querySelector('.book-document').scrollLeft > 0")
                await previous.click()
                await expect(page_number).to_have_text('1')
                await expect(previous).to_be_disabled()
                await expect(viewport).to_have_class(re.compile('is-paginated'))
                print('PASS React ebook viewport: normal pagination buttons, status and horizontal scrolling')
            finally:
                await paginated.close()

            await page.goto(f'{base}/reader?id=999997')
            pdf = page.locator('.pdf-stage:visible')
            await pdf.click(button='right')
            menu = page.get_by_role('menu', name='阅读菜单')
            await menu.get_by_role('menuitem', name='裁剪空白边缘').click()
            assert await page.evaluate("localStorage.getItem('codeyun.pdf.crop.999997')") == 'true'
            await pdf.click(button='right')
            await menu.get_by_role('menuitem', name='恢复完整页面').click()
            assert await page.evaluate("localStorage.getItem('codeyun.pdf.crop.999997')") == 'false'
            print('PASS PDF context menu: crop and restore update the book preference')

            await page.goto(f'{base}/reader?id=999996&reading=structured')
            await expect(page.locator('.section-reader:visible .ocr-text-block')).to_have_count(2)
            await page.keyboard.press('Control+f')
            find = page.get_by_role('search', name='查找已加载正文')
            field = find.get_by_role('textbox', name='查找已加载正文')
            await expect(field).to_be_focused()
            await field.fill('匹配项')
            await expect(find.locator('.find-count')).to_have_text('1 / 4')
            await expect(page.locator('.reading-flow .find-paint .find-hit.is-active rect')).to_have_count(1)
            await field.press('Shift+Enter')
            await expect(find.locator('.find-count')).to_have_text('4 / 4')
            await find.get_by_role('button', name='下一处').click()
            await expect(find.locator('.find-count')).to_have_text('1 / 4')
            await page.keyboard.press('Escape')
            await expect(find).to_have_count(0)
            await expect(page.locator('.find-paint')).to_have_count(0)

            await page.get_by_role('searchbox', name='搜索书中文字').fill('匹配项')
            await page.get_by_role('button', name='乙匹配项。', exact=True).click()
            await expect(find.locator('.find-count')).to_have_text('4 / 4')
            await page.get_by_role('tab', name='Scroll fixture', exact=False).filter(visible=True).click()
            await page.keyboard.press('Control+f')
            await expect(find).to_have_count(0)
            await page.get_by_role('tab', name='Search PDF fixture', exact=False).filter(visible=True).click()
            await expect(find.locator('.find-count')).to_have_text('4 / 4')
            print('PASS React PDF find: keyboard, highlights, whole-book result and active-tab scope')

            search = page.locator('.book-search:visible')
            query = search.get_by_role('searchbox', name='搜索书中文字')
            await query.fill('分页')
            await expect(search.get_by_text('23 处匹配', exact=True)).to_be_visible()
            await expect(search.locator('.search-match')).to_have_count(0)
            await search.get_by_role('button', name='展开第 1 页匹配', exact=True).click()
            await search.get_by_role('button', name='加载失败，点击重试').click()
            await expect(search.locator('.search-match')).to_have_count(5)
            await expect(search.get_by_role('button', name='0分页子')).to_be_visible()
            await expect(search.get_by_role('button', name='<b>3分页</b>')).to_be_visible()
            await expect(search.locator('.search-match b')).to_have_count(0)
            await search.get_by_role('button', name='展开第 1 页的更多匹配结果').click()
            await expect(search.locator('.search-match')).to_have_count(10)
            assert ('分页', 1, 1, 8) in search_requests and not any(q == '分页' and start == 2 for q, start, _, _ in search_requests)

            await page.get_by_role('treeitem', name=re.compile('第一章')).click(button='right')
            await page.get_by_role('menuitem', name='搜索该节').click()
            await expect(search.get_by_text('第 1–1 页')).to_be_visible()
            await query.fill('匹配项')
            await expect(search.get_by_text('已识别页面中没有匹配')).to_be_visible()
            assert ('匹配项', 1, 1, 0) in search_requests
            await search.get_by_role('button', name='切换全书').click()
            await expect(search.get_by_text('2 处匹配', exact=True)).to_be_visible()

            await search.get_by_role('button', name='模式索引').click()
            await search.get_by_role('combobox', name='按章节筛选模式').select_option('chapter-1')
            pattern = search.get_by_role('searchbox', name='筛选模式名称')
            await pattern.fill('不存在')
            await expect(search.get_by_text('没有符合条件的模式')).to_be_visible()
            await pattern.fill('甲')
            await expect(search.get_by_role('button', name=re.compile('模式甲'))).to_be_visible()
            await search.get_by_role('button', name='全书搜索', exact=True).click()
            await expect(query).to_have_value('匹配项')

            async with page.expect_request(lambda request: parse_qs(urlparse(request.url).query).get('q') == ['慢请求']):
                await query.fill('慢请求')
            try:
                await query.fill('拒绝')
                await expect(search.get_by_role('alert')).to_contain_text('无权搜索该 PDF')
                await expect(search.locator('.search-result')).to_have_count(0)
            finally:
                release_slow_search.set()
            await asyncio.wait_for(slow_search_finished.wait(), timeout=5)
            await search.get_by_role('button', name='重试', exact=True).click()
            await expect(search.get_by_role('alert')).to_contain_text('无权搜索该 PDF')
            assert search_requests.count(('拒绝', 1, None, 0)) == 2
            print('PASS React PDF book search: scoped queries, pagination, pattern index, denial and stale result suppression')

            tools = page.get_by_role('navigation', name='左侧工具栏')
            toggle_ocr = tools.get_by_role('button', name='全书 OCR', exact=True)
            await toggle_ocr.click()
            ocr = page.get_by_role('region', name='全书 OCR 任务')
            await expect(ocr.get_by_text('1 / 2 · 已暂停')).to_be_visible()
            await expect(ocr.get_by_role('button')).to_have_count(0)
            assert ('999996', 'read') in ocr_requests

            await page.goto(f'{base}/reader?id=999995&reading=structured')
            await page.clock.install()
            if await toggle_ocr.get_attribute('aria-pressed') != 'true':
                await toggle_ocr.click()
            await ocr.get_by_role('button', name='全书 OCR', exact=True).click()
            await expect(ocr.get_by_text('0 / 2', exact=True)).to_be_visible()
            ocr_jobs['999995'].update(completed=1)
            await page.clock.fast_forward(15_100)
            await expect(ocr.get_by_text('1 / 2', exact=True)).to_be_visible()

            reads = ocr_requests.count(('999995', 'read'))
            try:
                await ocr.get_by_role('button', name='暂停 OCR').click()
                await expect(ocr.get_by_role('button', name='暂停 OCR')).to_be_disabled()
                await toggle_ocr.click()
                await expect(ocr).to_have_count(0)
                await page.clock.fast_forward(15_100)
                assert ocr_requests.count(('999995', 'read')) == reads
                await toggle_ocr.click()
                await expect(ocr.get_by_role('button', name='暂停 OCR')).to_be_disabled()
                assert ocr_requests.count(('999995', 'pause')) == 1
                assert ocr_requests.count(('999995', 'read')) == reads
            finally:
                release_ocr_pause.set()
            await expect(ocr.get_by_text('1 / 2 · 已暂停')).to_be_visible()
            await ocr.get_by_role('button', name='继续 OCR').click()
            await expect(ocr.get_by_role('button', name='暂停 OCR')).to_be_enabled()

            reads = ocr_requests.count(('999995', 'read'))
            await page.get_by_role('tab', name='Scroll fixture', exact=False).filter(visible=True).click()
            await expect(ocr).to_have_count(0)
            await page.clock.fast_forward(15_100)
            assert ocr_requests.count(('999995', 'read')) == reads
            ocr_jobs['999995'].update(status='completed', completed=2)
            await page.get_by_role('tab', name='OCR PDF fixture', exact=False).filter(visible=True).click()
            await expect(ocr.get_by_text('2 / 2 · 完成')).to_be_visible()
            await expect(ocr.get_by_role('button')).to_have_count(0)
            print('PASS React PDF book OCR: viewer access, commands, progress polling and panel/tab lifecycle')

            await page.goto(f'{base}/reader?id=999994&reading=structured&entry=section-13')
            reader = page.locator('.section-reader:visible')
            scroll = reader.locator('.reading-scroll')
            anchor = reader.get_by_role('heading', name='中段', exact=True)
            try:
                await expect(page.get_by_text('正在定位章节…', exact=True)).to_be_visible()
                assert section_requests == [], section_requests
            finally:
                release_section_outline.set()
            await expect(anchor).to_be_in_viewport()
            assert section_requests == [(13, 20)], section_requests
            await scroll.evaluate('element => { element.scrollTop = 0 }')
            await reader.get_by_role('button', name='加载前文', exact=True).click()
            retry_earlier = reader.get_by_role('button', name='重试加载前文')
            await expect(retry_earlier).to_be_visible()
            # Initial deep-link alignment can finish during the failed request.
            anchor_top = (await anchor.bounding_box())['y']
            await retry_earlier.click()
            await expect(reader.locator('p[data-source-pages="5"]')).to_have_count(1)
            await expect(anchor).to_be_in_viewport()
            assert abs((await anchor.bounding_box())['y'] - anchor_top) <= 2

            toc = page.get_by_role('tree', name='PDF 目录')
            if not await toc.is_visible():
                await page.get_by_role('navigation', name='左侧工具栏').get_by_role('button', name='目录', exact=True).click()
            await toc.get_by_role('treeitem', name=re.compile('后段')).click()
            await expect(reader.get_by_role('heading', name='后段', exact=True)).to_be_in_viewport()
            assert section_requests[-1] == (21, 28), section_requests
            missing = reader.locator('.missing[data-source-pages="22"]')
            await missing.get_by_role('button', name='识别此页').click()
            await expect(reader.locator('p[data-source-pages="22"]')).to_contain_text('正文第 22 页')
            assert (22, 22) in section_requests and recognized_pages == {22}

            def final_batch(request):
                url = urlparse(request.url)
                return url.path.endswith('/999994/reading-pages') and parse_qs(url.query).get('start') == ['29']

            try:
                async with page.expect_request(final_batch):
                    await scroll.evaluate('element => { element.scrollTop = element.scrollHeight }')
                async with page.expect_event('requestfailed', predicate=final_batch):
                    await page.get_by_role('tab', name='Scroll fixture', exact=False).filter(visible=True).click()
            finally:
                release_section_batch.set()
            await page.get_by_role('tab', name='Structured PDF fixture', exact=False).filter(visible=True).click()
            await expect(reader.locator('p[data-source-pages="33"]')).to_have_count(1)
            assert section_requests.count((29, 33)) == 2
            await page.get_by_role('tab', name='OCR 文本', exact=True).click()
            await expect(reader.get_by_role('heading', name='后段', exact=True)).to_have_count(1)
            await expect(reader.locator('p[data-source-pages="21"]')).to_contain_text('正文第 21 页')
            print('PASS React PDF text reader: entry, earlier anchor/retry, page OCR, batch cancellation and OCR section mode')

        finally:
            await browser.close()


asyncio.run(main())

