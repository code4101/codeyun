"""Full reader route: fixed frame and independent long-content scroll regions.

Run with Vite: uv run --with playwright python frontend/tests/readerScrolling.browser.py
CODEYUN_BROWSER_TEST_URL can select a deployed frontend. All API requests are
fixtures, so this isolated browser never reads or changes an owner's books.
"""
import asyncio
import os
import re
from urllib.parse import urlparse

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
    await page.get_by_role('button', name='取消', exact=True).click()
    await book.click(button='right')
    async with page.expect_request(lambda request: request.url.endswith('/source-sync')) as preview:
        await menu.get_by_role('menuitem', name='同步原站').click()
    assert (await preview.value).post_data_json == {'mode': 'preview', 'revision': '1'}
    await page.get_by_role('button', name='取消', exact=True).click()

    settings = await open_settings()
    await expect(settings.get_by_role('combobox', name='主题')).to_have_value('eye-care')
    await expect(settings.get_by_role('spinbutton', name='字号（px）')).to_have_value('23')
    await settings.get_by_role('combobox', name='主题').select_option('standard')
    font = settings.get_by_role('spinbutton', name='字号（px）')
    await font.fill('15')
    await font.press('Enter')
    await page.get_by_role('tab', name='Scroll fixture', exact=False).filter(visible=True).click()
    print('PASS React settings and context menu: search, font limits, keyboard, theme, edit, sync preview')


async def main():
    toc = [dict(title=f'Chapter {i}', number=str(i), level=1, anchor=f'c{i}',
                parent_anchor=None, source_post_number=None, inferred=False) for i in range(180)]
    content = '<a href="https://fde-wiki.github.io/">Source fixture</a>' + ''.join(
        f'<article data-article-id="c{i}"><h1>Chapter {i}</h1>'
        + ''.join(f'<h2>Section {j}</h2><p>{"scroll fixture " * 6}</p>'
                  for j in range(60 if i < 3 else 1)) + '</article>' for i in range(180))
    book = dict(id='scroll-fixture', title='Scroll fixture', author='', revision='1',
                book_kind='html', format='html', content_html=content, content_markdown='', toc=toc,
                capabilities=dict(edit_mode='html', can_annotate=False, can_edit_content=True,
                                  source_policy='owned'), bookshelf_placement={})

    async def fixture(route):
        path = urlparse(route.request.url).path.removeprefix('/api/')
        data = []
        second = path.endswith('999998') or path.endswith('scroll-fixture-2')
        if path == 'reader-workspace/resources/999997':
            data = dict(kind='pdf', id='999997', publicId=999997, title='PDF fixture')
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
                    await page.wait_for_timeout(150)
                    heading = area.locator('.rich-text-document-reader h1').first
                    assert await heading.inner_text() == f'Chapter {chapter}'
                    assert await area.evaluate('e => e.scrollTop') < 2
                    frame = await area.bounding_box()
                    heading_bounds = await heading.bounding_box()
                    assert frame['y'] <= heading_bounds['y'] < frame['y'] + frame['height']
                print(f'PASS ui={ui}: 6 long-chapter switches show first heading without extra input')

                if ui == 1:
                    await verify_reader_options(page)

                await page.get_by_role('menuitem', name='窗口', exact=True).click()
                await page.get_by_role('menuitem', name='沉浸式全屏').click()
                await page.locator('.reader-immersion-root.is-immersive').wait_for()
                assert not await page.get_by_role('menubar', name='工作区菜单').is_visible()
                await page.get_by_role('button', name='展开阅读菜单').click()
                controls = page.get_by_role('toolbar', name='沉浸式阅读')
                await controls.get_by_role('button', name='双页').click()
                await controls.locator('button[aria-pressed="true"]', has_text='双页').wait_for()
                await controls.get_by_role('button', name=re.compile('退出全屏')).click()
                await page.locator('.reader-immersion-root.is-immersive').wait_for(state='hidden')
                assert await page.get_by_role('menubar', name='工作区菜单').is_visible()
                assert await page.locator('.reader-tree:visible').is_visible()
                print(f'PASS ui={ui}: fullscreen controls, page layout, restoration of workbench')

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

        finally:
            await browser.close()


asyncio.run(main())

