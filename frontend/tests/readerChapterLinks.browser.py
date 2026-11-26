"""Chapter deep links override saved progress and stay scoped to their book.

Run with Vite: uv run --with playwright python frontend/tests/readerChapterLinks.browser.py
All APIs are fixtures; the test never changes an owner's reading state.
"""
import asyncio
import os
from urllib.parse import parse_qs, urlparse

from playwright.async_api import async_playwright, expect


async def main():
    toc = [dict(title=f'Chapter {i}', number=str(i), level=1, anchor=f'c{i}',
                parent_anchor=None, source_post_number=None, inferred=False) for i in range(3)]
    book = dict(id='chapter-fixture', title='Chapter fixture', author='', revision='1',
                book_kind='html', format='html', content_markdown='', toc=toc,
                content_html=''.join(f'<article data-article-id="c{i}"><h1>Chapter {i}</h1>'
                                     + '<p>Long chapter body.</p>' * 100 + '</article>' for i in range(3)),
                capabilities=dict(can_annotate=False, can_edit_content=False, source_policy='owned'),
                bookshelf_placement={})
    scope = dict(resource_type='rich-text', resource_id=book['id'])
    conversation = {**scope, 'turns': [], 'revision': 0}
    questions = []
    notes = {'c2': {'content': '<p>章节笔记</p>', 'revision': 1}}
    note_writes = []

    async def fixture(route):
        path = urlparse(route.request.url).path.removeprefix('/api/')
        second = '999998' in path or 'chapter-second' in path
        data = []
        if path.startswith('reader-workspace/resources/'):
            data = dict(kind='ebook', id='chapter-second' if second else book['id'],
                        publicId=999998 if second else 999999, title=book['title'])
        elif path.endswith('reading-state'):
            data = dict(chapter_id='c2', character_offset=500)
        elif path.startswith('linux-do-books/') and '/annotations' not in path:
            data = {**book, 'id': 'chapter-second' if second else book['id']}
        elif path == 'auth/me':
            data = dict(id=71, username='reader-fixture', nickname='Reader Fixture', is_superuser=False)
        elif path == 'library-qa/conversation':
            if route.request.method == 'PUT':
                update = route.request.post_data_json
                assert update['revision'] == conversation['revision']
                conversation.update(turns=update['turns'], revision=update['revision'] + 1)
            data = conversation
        elif path == 'library-qa/ask':
            questions.append(route.request.post_data_json)
            data = dict(answer='**样例回答**', model='fixture', context=dict(location='Chapter 0', characters=100, warnings=[]),
                        sources=[dict(number=1, title='Chapter 2', chapter_id='c2', page=None)])
        elif path == 'library-reading-notes':
            if route.request.method == 'PUT':
                update = route.request.post_data_json
                chapter = update['chapter_id']
                assert update['revision'] == notes.get(chapter, {'revision': 0})['revision']
                notes[chapter] = {'content': update['content'], 'revision': update['revision'] + 1}
                note_writes.append(update)
            else:
                params = parse_qs(urlparse(route.request.url).query)
                chapter = params.get('chapter_id', [''])[0]
            data = {**scope, 'chapter_id': chapter, **notes.get(chapter, {'content': '', 'revision': 0})}
        await route.fulfill(json=data)

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport=dict(width=1440, height=900))
            await page.route(lambda url: urlparse(url).path.startswith('/api/'), fixture)
            base = os.environ.get('CODEYUN_BROWSER_TEST_URL', 'http://localhost:5173')

            async def heading(expected, at_top=False):
                await page.wait_for_function("expected => [...document.querySelectorAll('.book-document:not(.is-loading)')].find(e => e.offsetWidth)?.querySelector('h1')?.textContent === expected", arg=expected)
                if at_top:
                    await page.wait_for_function("[...document.querySelectorAll('.book-document:not(.is-loading)')].find(e => e.offsetWidth)?.scrollTop < 2")

            await page.goto(f'{base}/reader?id=999999&chapter=c0')
            await heading('Chapter 0', True)
            assert 'chapter=c0' in page.url
            await page.locator('.book-document:visible').evaluate('e => e.scrollTop = 800')
            # Browser history navigation exercises the mounted-reader route watcher.
            await page.evaluate("history.pushState({}, '', '/reader?id=999999&chapter=c1'); dispatchEvent(new PopStateEvent('popstate'))")
            await heading('Chapter 1', True)
            await page.goto(f'{base}/reader?id=999999')
            await heading('Chapter 2')
            await page.goto(f'{base}/reader?id=999999&chapter=missing')
            await heading('Chapter 2')
            await page.goto(f'{base}/reader?id=999998&chapter=c0')
            await heading('Chapter 0', True)
            print('PASS: explicit chapter, mounted navigation, saved-position fallback, invalid anchor, book scope')

            denied = await browser.new_page()
            denied_calls = []

            async def deny_book(route):
                path = urlparse(route.request.url).path
                if path.startswith('/api/linux-do-books/'):
                    denied_calls.append((route.request.method, path))
                    await route.fulfill(status=404, json={'detail': 'Book is not available to this account'})
                else:
                    await fixture(route)

            try:
                await denied.route(lambda url: urlparse(url).path.startswith('/api/'), deny_book)
                await denied.goto(f'{base}/reader?id=999999&chapter=c0')
                await expect(denied.get_by_role('alert').get_by_text('电子书读取失败')).to_be_visible()
                await expect(denied.locator('.rich-text-document-reader')).to_have_count(0)
                await expect(denied.get_by_role('region', name='阅读助手')).to_have_count(0)
                assert {method for method, _ in denied_calls} == {'GET'}, denied_calls
                print('PASS: denied ebook displays no chapter and writes no progress')
            finally:
                await denied.close()

            async def open_qa():
                panel = page.get_by_role('region', name='阅读助手')
                if not await panel.is_visible():
                    await page.get_by_role('button', name='AI 问答', exact=True).click()
                await expect(panel).to_be_visible()
                return panel

            await page.goto(f'{base}/reader?id=999999&chapter=c0')
            await heading('Chapter 0')
            panel = await open_qa()
            await expect(panel.get_by_role('textbox', name='阅读问题')).to_be_disabled()
            assert not questions
            await page.evaluate("localStorage.setItem('token', 'reader-fixture-session')")
            await page.reload()
            await heading('Chapter 0')
            panel = await open_qa()
            question = panel.get_by_role('textbox', name='阅读问题')
            await expect(question).to_be_enabled()
            await panel.get_by_role('button', name='概括这一章').click()
            await question.press('Enter')
            await expect(panel.locator('.qa-markdown strong')).to_have_text('样例回答')
            assert len(questions) == 1 and questions[0]['chapter_id'] == 'c0'
            await panel.get_by_text('参考来源 · 1', exact=True).click()
            await panel.get_by_role('button', name='[1] Chapter 2').click()
            await heading('Chapter 2')
            await expect(panel.get_by_text('样例回答', exact=True)).to_be_visible()
            print('PASS: React reading assistant, guest gate, Markdown, question scope and source navigation')

            async def open_notes():
                panel = page.get_by_role('region', name='阅读笔记')
                if not await panel.is_visible():
                    await page.get_by_role('button', name='笔记', exact=True).click()
                await expect(panel).to_be_visible()
                return panel

            note = await open_notes()
            editor = note.locator('[contenteditable=true]')
            await expect(editor).to_contain_text('章节笔记')
            await editor.click()
            await editor.press('End')
            await page.keyboard.insert_text('继续记录')
            async with page.expect_response(lambda response: '/api/library-reading-notes' in response.url and response.request.method == 'PUT'):
                await note.get_by_role('combobox', name='笔记绑定范围').select_option('')
            assert len(note_writes) == 1 and note_writes[0]['chapter_id'] == 'c2'
            assert '继续记录' in note_writes[0]['content']
            await expect(editor).to_be_editable()
            await expect(editor).not_to_contain_text('章节笔记')
            draft_key = 'codeyun.reading-note:71:["rich-text","chapter-fixture","c2"]'
            await page.evaluate("key => localStorage.setItem(key, JSON.stringify({content:'<p>旧版本草稿</p>', revision:1}))", draft_key)
            await note.get_by_role('combobox', name='笔记绑定范围').select_option('@current')
            await expect(editor).to_contain_text('旧版本草稿')
            await expect(note.get_by_role('alert')).to_contain_text('其他窗口已更新')
            await note.get_by_role('button', name='读取最新').click()
            await expect(editor).to_contain_text('继续记录')
            assert len(note_writes) == 1
            print('PASS: React reader notes, scope switch flush, restored draft and revision conflict')
        finally:
            await browser.close()


asyncio.run(main())
