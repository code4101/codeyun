"""Run with uv run python frontend/tests/latexArchive.browser.py [base URL]. All archive data is synthetic."""

import asyncio
import base64
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import Error as PlaywrightError, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/about-author/latex'
RESUME_API = '/api/admin/author-resume'
API = RESUME_API + '/latex'
IMAGE = f'{RESUME_API}/images/{"a" * 64}.png'
PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1sAAAAASUVORK5CYII='
TOKEN = 'latex-archive-fixture'
TEX = r'\textbf{<img src=x>} \% % comment'
LEGACY_ASSET = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')


async def main():
    fixture_base = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    with urlopen(fixture_base + '/api/access/context', timeout=15) as response:
        anonymous = json.load(response)
    anonymous['flat_items']['author-contact.latex'].update(effective_value=True, visible=True)
    anonymous['flat_items']['author-contact'].update(effective_value=True, visible=True)
    versions = [
        {'id': '2015', 'title': '2015 版', 'pages': [1, 2], 'sourceName': 'fixture.tex'},
        {'id': '2017', 'title': '2017 版', 'pages': [1], 'sourceName': None},
    ]
    previous_started = asyncio.Event()
    release_previous = asyncio.Event()
    edit_started = asyncio.Event()
    release_edit = asyncio.Event()
    edits = []

    def register_api(page, role, archive_calls):
        async def api(route):
            url = urlsplit(route.request.url)
            path = url.path
            admin = role == 'admin'
            subject = {**anonymous['subject'], 'kind': 'user', 'is_authenticated': True,
                       'is_superuser': admin, 'user_id': 17}
            context = anonymous if role == 'guest' else {**anonymous, 'subject': subject}
            if path == '/api/access/context':
                return await route.fulfill(json=context)
            if path == '/api/access/context/revision':
                return await route.fulfill(json={'revision': context['navigation_revision'], 'user_id': 17})
            if path == '/api/auth/me':
                return await route.fulfill(json={'id': 17, 'username': 'archive-test', 'nickname': '档案测试', 'is_superuser': admin})
            if path == '/api/auth/me/navigation-preferences':
                return await route.fulfill(json={})
            if path == RESUME_API:
                archive_calls.append(path)
                assert admin
                return await route.fulfill(json={'thoughts': [{
                    'id': 'thought-fixture', 'title': '编辑测试', 'startDate': '2022/9', 'endDate': '2023/3',
                    'paragraphs': ['测试用的私有履历正文'],
                }], 'experiences': [{
                    'id': 'archive-fixture', 'title': '历史记录', 'startDate': '2017',
                    'paragraphs': [f'![历史页]({API}/2017/pages/1)'],
                }, *[{'id': f'fixture-{year}', 'title': '归纳测试', 'startDate': str(year),
                      'endDate': str(year), 'paragraphs': ['历史条目阅读测试' * 4]}
                     for year in range(2001, 2014)]]})
            if path.startswith(RESUME_API + '/entries/'):
                assert admin and route.request.method == 'PATCH'
                assert route.request.headers.get('authorization') == f'Bearer {TOKEN}'
                payload = route.request.post_data_json
                edits.append(payload)
                if len(edits) == 4:
                    edit_started.set()
                    await release_edit.wait()
                try:
                    return await route.fulfill(json={'id': 'thought-fixture', 'title': '编辑测试',
                        'startDate': payload['startDate'], 'endDate': payload['endDate'], 'paragraphs': [payload['body']]})
                except PlaywrightError:
                    if not release_edit.is_set():
                        raise
                    return
            if path in (IMAGE, RESUME_API + '/images'):
                archive_calls.append(path)
                assert admin and route.request.headers.get('authorization') == f'Bearer {TOKEN}'
                if path == IMAGE:
                    return await route.fulfill(content_type='image/png', body=base64.b64decode(PNG))
                assert route.request.method == 'POST' and 'multipart/form-data' in route.request.headers['content-type']
                return await route.fulfill(json={'url': IMAGE})
            if path.startswith(API):
                archive_calls.append(path + ('?' + url.query if url.query else ''))
                if not admin:
                    return await route.fulfill(status=403, json={})
                assert route.request.headers.get('authorization') == f'Bearer {TOKEN}'
                if path == API:
                    return await route.fulfill(json=versions)
                if path.endswith('/source'):
                    return await route.fulfill(content_type='text/plain; charset=utf-8', body=TEX)
                if path.endswith('/2015/pages/2'):
                    previous_started.set()
                    await release_previous.wait()
                width = 2 if url.query == 'size=preview' else 4
                image = f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="4"><rect width="100%" height="100%" fill="navy"/></svg>'
                try:
                    return await route.fulfill(content_type='image/svg+xml', body=image)
                except PlaywrightError:
                    if path.endswith('/2015/pages/2') and release_previous.is_set():
                        return
                    raise
            await route.fulfill(status=404, json={})

        return page.route(BASE + '/api/**', api)

    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 390, 'height': 780})
            await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
            await page.add_init_script('''window.revokedImages = [];
                const revoke = URL.revokeObjectURL.bind(URL);
                URL.revokeObjectURL = url => { window.revokedImages.push(url); revoke(url); };''')
            await page.route_web_socket('**/api/access/context/events', lambda _: None)
            calls, legacy_assets = [], []
            page.on('request', lambda request: legacy_assets.append(request.url) if LEGACY_ASSET.search(request.url) else None)
            await register_api(page, 'admin', calls)
            await page.goto(BASE + PATH, wait_until='commit')
            await expect(page.get_by_role('heading', name='LaTeX 简历')).to_be_visible(timeout=30000)
            preview = page.get_by_role('button', name='查看第 1 页高清原图')
            await expect(preview).to_be_visible()
            await asyncio.wait_for(previous_started.wait(), timeout=8)
            assert not any(call.endswith('/source') or call.endswith('/pages/1') for call in calls)

            await page.get_by_role('button', name='查看源码').click()
            source = page.locator('pre[aria-label="LaTeX 源码"]')
            await expect(source).to_have_text(TEX)
            assert await source.locator('img').count() == 0
            assert r'\%' in await source.locator('.command').all_text_contents()

            preview_url = await preview.get_by_role('img').get_attribute('src')
            await preview.click()
            modal = page.get_by_role('dialog', name='高清原图')
            await expect(modal).to_be_visible()
            image = modal.get_by_role('img')
            await expect(image).not_to_have_attribute('src', preview_url)
            original_url = await image.get_attribute('src')
            assert await image.evaluate('image => image.naturalWidth') == 4
            await page.keyboard.press('Escape')
            await expect(modal).to_have_count(0)
            await expect(preview).to_be_focused()
            assert await page.evaluate('url => window.revokedImages.includes(url)', original_url)

            await page.get_by_role('button', name='2017 版').click()
            await expect(page.get_by_role('img', name='2017 版 · 第 1 页')).to_be_visible()
            release_previous.set()
            await expect(page.get_by_text('这版仅找到 PDF，暂无对应源码。')).to_be_visible()
            await expect(page.get_by_role('img', name=re.compile('2015 版'))).to_have_count(0)
            await expect(source).to_have_count(0)
            assert await page.evaluate('url => window.revokedImages.includes(url)', preview_url)
            assert not legacy_assets, legacy_assets

            for role in ('member', 'guest'):
                blocked = await browser.new_page()
                denied_calls = []
                if role == 'member':
                    await blocked.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
                    await blocked.route_web_socket('**/api/access/context/events', lambda _: None)
                await register_api(blocked, role, denied_calls)
                await blocked.goto(BASE + PATH, wait_until='commit')
                if role == 'member':
                    await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                    assert blocked.url == BASE + PATH
                else:
                    await expect(blocked.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                await blocked.goto(BASE + '/about-author', wait_until='commit')
                if role == 'member':
                    await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=30000)
                else:
                    await expect(blocked.get_by_role('heading', name='登录 CodeYun')).to_be_visible(timeout=30000)
                assert not denied_calls, denied_calls

            resume = await browser.new_page(viewport={'width': 1280, 'height': 850})
            await resume.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
            await resume.route_web_socket('**/api/access/context/events', lambda _: None)
            resume_assets = []
            resume.on('request', lambda request: resume_assets.append(request.url))
            await register_api(resume, 'admin', [])
            await resume.goto(BASE + '/about-author?ui=2', wait_until='commit')
            await resume.get_by_role('button', name='放大历史页').click(timeout=30000)
            shared_modal = resume.get_by_role('dialog', name='高清原图')
            await expect(shared_modal).to_be_visible()
            await resume.wait_for_function("document.querySelector('.original-dialog img').naturalWidth === 4")
            assert await shared_modal.evaluate('element => getComputedStyle(element).display') == 'grid'
            await shared_modal.get_by_role('button', name='关闭').click()
            assert not any('/plate.html?' in url for url in resume_assets)
            rail = resume.get_by_role('scrollbar', name='简历阅读位置')
            await rail.press('End')
            await expect(rail).to_have_attribute('aria-valuenow', '100')
            assert await resume.locator('.author-page').evaluate('page => Math.abs(parseFloat(getComputedStyle(page).getPropertyValue("--resume-scroll-tail")) - page.closest(".pane-body").clientHeight * .2) <= 1')

            experience = resume.get_by_role('button', name='历练', exact=True)
            await experience.click()
            await expect(resume.get_by_role('button', name='放大历史页')).to_have_count(0)
            await expect(rail).to_have_count(0)
            await experience.click()
            await resume.get_by_role('button', name=re.compile('从早到晚')).click()
            await expect(resume.locator('.timeline-item .axis-date').first).to_have_text('2023/3')
            date = resume.locator('time[aria-label="开始时间 2022/9"]')
            await date.dblclick()
            date_input = resume.get_by_role('textbox', name='开始时间')
            await date_input.fill('2022/10')
            await date_input.press('Enter')
            await expect(resume.locator('time[aria-label="开始时间 2022/10"]')).to_be_visible()
            assert edits[0]['body'] == '测试用的私有履历正文'

            entry = resume.locator('#resume-thought-thought-fixture')
            await entry.locator('.entry-text').dblclick()
            slate = resume.frame_locator('iframe[title="Plate 正文编辑器"]').locator('[data-slate-editor=true]')
            await expect(slate).to_be_focused(timeout=30000)
            await slate.press('End')
            await resume.keyboard.insert_text('新字')
            await slate.press('Control+Enter')
            await expect(entry.locator('.entry-text')).to_have_text('测试用的私有履历正文新字')
            assert edits[1]['body'].rstrip() == '测试用的私有履历正文新字'
            assert not any(LEGACY_ASSET.search(url) for url in resume_assets), resume_assets
            await resume.set_viewport_size({'width': 390, 'height': 780})
            assert await resume.locator('.author-page').evaluate('page => page.scrollWidth <= page.clientWidth')
            await resume.set_viewport_size({'width': 1280, 'height': 850})

            await entry.locator('.entry-text').dblclick()
            await expect(slate).to_be_focused()
            await slate.press('End')
            await slate.evaluate('''(node, png) => {
                const clipboardData = new DataTransfer();
                clipboardData.items.add(new File([Uint8Array.from(atob(png), c => c.charCodeAt(0))], 'resume.png', {type: 'image/png'}));
                node.dispatchEvent(new ClipboardEvent('paste', {clipboardData, bubbles: true, cancelable: true}));
            }''', PNG)
            await resume.wait_for_function('''path => {
                const frame = document.querySelector('iframe[title="Plate 正文编辑器"]');
                const session = new URL(frame.src).searchParams.get('session');
                return frame.contentWindow.codeyunPlateSnapshot?.(session)?.markdown.includes(path);
            }''', arg=IMAGE)
            await resume.get_by_role('button', name='保存', exact=True).click()
            await expect(entry.locator('.entry-text img')).to_have_attribute('src', re.compile('^blob:'))
            assert IMAGE in edits[2]['body']

            await resume.locator('time[aria-label="开始时间 2022/10"]').dblclick()
            await date_input.fill('2022/11')
            await date_input.press('Enter')
            await asyncio.wait_for(edit_started.wait(), timeout=8)
            await resume.get_by_role('button', name='账号：archive-test').click()
            await resume.get_by_role('menuitem', name='退出登录').click()
            await expect(entry).to_have_count(0)
            release_edit.set()
            await expect(entry).to_have_count(0)

            print(f'{BASE} 简历、LaTeX、Plate 编辑、权限与 Vue 隔离通过')
        finally:
            release_previous.set()
            release_edit.set()
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
