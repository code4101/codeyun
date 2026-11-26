"""Exercise the real Skill Book reader with isolated account and document APIs."""

import asyncio
import os
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


async def main():
    base = os.environ.get('CODEYUN_BROWSER_TEST_URL', 'http://127.0.0.1:5173').rstrip('/')
    catalog_requested = asyncio.Event()
    release_catalog = asyncio.Event()
    calls = []
    scripts = []
    annotations = []
    main_chapter = dict(id='main', title='Skill main', kind='main', relative_path='demo/SKILL.md',
                        source_language='en', revision='source-v1', page_start=1, character_count=3600,
                        book_character_start=0, created_at=1700000000, modified_at=1700000000)
    reference = dict(main_chapter, id='reference', title='Reference', kind='reference',
                     relative_path='demo/guide.md', source_language='zh', revision='ref-v1', book_character_start=3600)
    catalog = dict(id='local-skills', asset_id='fixture-skill', title='技能书测试', revision='catalog-v1',
                   access_role='viewer', skills=[dict(id='demo', name='Demo skills', description='', chapters=[main_chapter, reference])],
                   estimated_page_count=8, page_capacity_units=1000, page_width_mm=210, page_height_mm=297)
    chapter_reads = 0

    async def fixture(route):
        nonlocal chapter_reads
        url = urlsplit(route.request.url)
        path, method = url.path, route.request.method
        if path.startswith('/api/skill-books/') or path == '/api/library-annotations':
            calls.append((method, path, route.request.post_data_json if method in ('PUT', 'POST') else None))
        if path == '/api/auth/me':
            return await route.fulfill(json={'id': 66, 'username': 'skill-fixture'})
        if path == '/api/access/context':
            return await route.fulfill(json={'registry_version': 2, 'navigation_revision': 'skill-fixture', 'items': [],
                'overrides': {}, 'subject': {'kind': 'user', 'is_authenticated': True, 'user_id': 66},
                'effective_keys': ['notes.pdfs'], 'flat_items': {'notes.pdfs': {'effective_value': True, 'visible': True}}})
        if path == '/api/access/context/revision':
            return await route.fulfill(json={'revision': 'skill-fixture', 'user_id': 66})
        if path.startswith('/api/reader-workspace/resources/'):
            return await route.fulfill(json={'kind': 'skill', 'id': 'local-skill', 'publicId': int(path.split('/')[-1]), 'title': '技能书'})
        if path == '/api/skill-books/local/catalog':
            if parse_qs(url.query).get('bookshelf_id') == ['denied']:
                return await route.fulfill(status=403, json={'detail': '没有访问权限'})
            catalog_requested.set()
            await release_catalog.wait()
            return await route.fulfill(json=catalog)
        if path == '/api/skill-books/local/my-state':
            return await route.fulfill(json={'chapter_id': 'main', 'character_offset': 0})
        if path == '/api/skill-books/local/translations/sync':
            return await route.fulfill(json={'status': 'queued'})
        if path == '/api/skill-books/local/chapters/main':
            chapter_reads += 1
            return await route.fulfill(json={'chapter': main_chapter,
                'markdown': '# Skill main\n\nOriginal wording.\n\n[Reference](guide.md)',
                'translation': {'status': 'done' if chapter_reads >= 2 else 'pending',
                                'revision': 'translated-v1', 'markdown': '# Skill main\n\n中文译文。\n\n[引用](guide.md)', 'error_message': ''}})
        if path == '/api/skill-books/local/chapters/reference':
            return await route.fulfill(json={'chapter': reference, 'markdown': '# Reference\n\n参考正文。\n\n## 详情\n\n细节',
                                             'translation': {'status': 'not_needed', 'markdown': ''}})
        if path == '/api/library-annotations':
            chapter_id = parse_qs(url.query).get('chapter_id', [''])[0]
            if method == 'GET':
                return await route.fulfill(json=[item for item in annotations if item['chapter_id'] == chapter_id])
            annotation = dict(route.request.post_data_json, id='highlight', position_json={}, created_at=1, updated_at=1)
            annotations.append(annotation)
            return await route.fulfill(json=annotation)
        return await route.fulfill(json=[])

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        page = await browser.new_page(viewport={'width': 1440, 'height': 900})
        try:
            await page.add_init_script("localStorage.setItem('token', 'skill-reader-fixture')")
            await page.route(lambda url: urlsplit(url).path.startswith('/api/'), fixture)
            await page.route_web_socket('**/api/access/context/events', lambda socket: None)
            page.on('request', lambda request: scripts.append(request.url) if request.resource_type == 'script' else None)
            await page.goto(f'{base}/reader?id=976001&bookshelf=own')
            await expect(page.get_by_role('status').get_by_text('正在读取目录…').first).to_be_visible(timeout=12000)
            await asyncio.wait_for(catalog_requested.wait(), 15)
            assert calls == [('GET', '/api/skill-books/local/catalog', None)], calls
            release_catalog.set()
            reader = page.locator('.skill-book-document:visible')
            await expect(reader.get_by_text('Original wording.')).to_be_visible()
            await expect(reader.get_by_text('中文译文。')).to_be_visible(timeout=12000)
            assert not any('mountReaderContent' in script for script in scripts)
            await reader.get_by_text('中文译文。', exact=True).evaluate("""element => {
                const range = document.createRange()
                range.selectNodeContents(element)
                const selection = window.getSelection()
                selection.removeAllRanges()
                selection.addRange(range)
                document.dispatchEvent(new Event('selectionchange'))
            }""")
            toolbar = page.get_by_role('toolbar', name='文本批注')
            await toolbar.get_by_role('button', name='高亮').click()
            await expect(reader.locator('mark')).to_have_text('中文译文。')
            assert annotations[0]['chapter_id'] == 'main:zh-CN'
            assert annotations[0]['source_revision'] == 'translated-v1'
            await page.get_by_role('button', name='原文', exact=True).click()
            await expect(reader.get_by_text('Original wording.')).to_be_visible()
            await expect(reader.locator('mark')).to_have_count(0)
            await reader.get_by_role('link', name='Reference').click()
            await expect(reader.get_by_text('参考正文。')).to_be_visible()
            await expect(page.get_by_role('navigation', name='大纲', exact=True).get_by_role('button', name='详情')).to_be_visible()
            await page.keyboard.press('ArrowLeft')
            await expect(reader.get_by_text('Original wording.')).to_be_visible()
            print('PASS native Skill Book: authorized catalog, translation, language-scoped highlights, links and chapter navigation')

            calls.clear()
            await page.goto(f'{base}/reader?id=976002&bookshelf=denied')
            await expect(page.get_by_role('alert').get_by_text('没有权限访问该技能书').first).to_be_visible()
            await expect(reader.get_by_text('Original wording.')).to_have_count(0)
            assert calls == [('GET', '/api/skill-books/local/catalog', None)], calls
            print('PASS denied Skill Book: no chapter, translation, annotation or progress calls')
        finally:
            await browser.close()


asyncio.run(main())
