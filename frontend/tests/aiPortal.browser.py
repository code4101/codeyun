"""Exercise saved portal preferences, route access and iframe lifecycle with mocked sites."""

import asyncio
import os
import re
import sys

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/tools/ai-portal?ui=1'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
SLOW = 'https://slow.portal-fixture.invalid/'
NEW = 'https://new.portal-fixture.invalid/'
BLOCKED = 'https://arena.ai/'


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    first_frame, release = asyncio.Event(), asyncio.Event()
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 850})
            response = await page.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()

            async def policy(target, allowed):
                items = dict(context['flat_items'])
                items['tools.ai-portal'] = {**items['tools.ai-portal'], 'effective_value': allowed, 'visible': allowed}
                await target.route_web_socket('**/api/access/context/events', lambda _: None)
                await target.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'flat_items': items}))
                await target.route('**/api/access/context/revision', lambda route: route.fulfill(json={
                    'revision': context['navigation_revision'], 'user_id': None,
                }))

            third_party = []

            async def site(route):
                url = route.request.url
                if url.startswith(BASE + '/'):
                    return await route.fallback()
                third_party.append(url)
                if url == SLOW:
                    first_frame.set()
                    await release.wait()
                try:
                    return await route.fulfill(content_type='text/html', body='<h1>Fixture origin</h1>',
                                               headers={'X-Frame-Options': 'DENY'} if url == BLOCKED else {})
                except Error:
                    if url != SLOW:
                        raise

            await page.route('**/*', site)
            await policy(page, True)
            await page.add_init_script('''(() => {
                if (window.top !== window) return;
                if (!localStorage.getItem('ai_portal_custom_sites_v1')) {
                    localStorage.setItem('ai_portal_custom_sites_v1', JSON.stringify([{id:'old', name:'旧站点', url:'https://slow.portal-fixture.invalid/', embed:'unknown'}]));
                    localStorage.setItem('ai_portal_active_site_v1','old');
                    localStorage.setItem('ai_portal_view_mode_v1','external');
                }
                window.portalClipboard = '';
                Object.defineProperty(navigator, 'clipboard', {value: {writeText: async value => { window.portalClipboard = value; }}});
            })()''')
            assets, errors = [], []
            page.on('request', lambda request: assets.append(request.url))
            page.on('pageerror', lambda error: errors.append(str(error)))
            await page.goto(BASE + PATH, wait_until='commit')
            await verify_portal(page, first_frame, release, third_party)
            assert not errors and not any(LEGACY.search(url) for url in assets), errors

            denied = await browser.new_page()
            probes = []
            denied.on('request', lambda request: probes.append(request.url) if not request.url.startswith(BASE + '/') else None)
            await denied.route('**/*', site)
            await policy(denied, False)
            await denied.goto(BASE + PATH, wait_until='commit')
            await expect(denied.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert not probes
        finally:
            release.set()
            await browser.close()
    print('portal preferences, iframe switching, custom sites and permissions passed')


async def verify_portal(page, first_frame, release, third_party):
    await expect(page.get_by_role('heading', name='AI 门户')).to_be_visible(timeout=25000)
    preview = page.get_by_role('region', name='站点预览')
    frame = preview.locator('iframe')
    await expect(preview.get_by_role('heading', name='旧站点')).to_be_visible()
    await expect(preview.get_by_role('button', name='新窗口', exact=True)).to_have_attribute('aria-pressed', 'true')
    await expect(preview.get_by_role('link', name='新窗口打开', exact=True)).to_have_attribute('href', SLOW)
    await expect(frame).to_have_count(0)
    assert not third_party

    embed = preview.get_by_role('button', name='嵌入', exact=True)
    await embed.click()
    await expect(embed).to_be_focused()
    await asyncio.wait_for(first_frame.wait(), timeout=8)
    await expect(preview.get_by_text('加载较慢。可刷新或在新窗口打开。')).to_be_visible(timeout=7000)
    directory = page.get_by_role('region', name='站点列表')
    await directory.get_by_role('button', name=re.compile(r'^Arena ')).click()
    release.set()
    await expect(preview.get_by_role('heading', name='Arena', exact=True)).to_be_visible()
    await expect(directory.get_by_role('button', name=re.compile(r'^Arena ')).locator('.site-dot')).to_have_css('background-color', 'rgb(239, 68, 68)')
    await expect(frame).to_have_count(0)
    await expect(preview.get_by_text(re.compile('加载较慢'))).to_have_count(0)
    assert BLOCKED not in third_party
    await preview.get_by_role('button', name='仍要尝试嵌入').click()
    await expect(frame).to_have_attribute('src', BLOCKED)
    await expect(preview.get_by_text(re.compile('浏览器会执行站点的嵌入限制'))).to_be_visible()

    add = page.get_by_role('button', name='添加站点')
    await add.click()
    dialog = page.get_by_role('dialog', name='添加站点')
    await expect(dialog.get_by_role('textbox', name='名称')).to_be_focused()
    await dialog.get_by_role('textbox', name='网址').fill('ftp://example.invalid')
    await dialog.get_by_role('button', name='添加', exact=True).click()
    await expect(dialog.get_by_role('alert')).to_have_text('请输入有效的网址')
    await dialog.get_by_role('textbox', name='网址').fill(SLOW)
    await dialog.get_by_role('button', name='添加', exact=True).click()
    await expect(dialog.get_by_role('alert')).to_have_text('该站点已在列表中')
    await dialog.get_by_role('textbox', name='名称').fill('自定义预览')
    await dialog.get_by_role('textbox', name='网址').fill('new.portal-fixture.invalid')
    await dialog.get_by_role('button', name='添加', exact=True).click()
    await expect(dialog).to_have_count(0)
    await expect(frame.content_frame.get_by_role('heading')).to_have_text('Fixture origin')
    await expect(frame).to_have_attribute('src', NEW)
    old_frame = await frame.element_handle()
    await preview.get_by_role('button', name='刷新', exact=True).click()
    assert old_frame and not await old_frame.evaluate('element => element.isConnected')
    await preview.get_by_role('button', name='复制链接').click()
    assert await page.evaluate('window.portalClipboard') == NEW
    external = preview.get_by_role('link', name='新窗口打开', exact=True)
    await expect(external).to_have_attribute('target', '_blank')
    await expect(external).to_have_attribute('rel', 'noopener noreferrer')

    await page.set_viewport_size({'width': 390, 'height': 780})
    assert await preview.evaluate('el => el.scrollWidth <= el.clientWidth')
    await page.wait_for_function('''() => {
        const el = document.querySelector('.site-scroll');
        return Math.abs(el.scrollHeight - el.firstElementChild.scrollHeight - el.clientHeight * .2) <= 2;
    }''')
    await preview.get_by_role('button', name='新窗口', exact=True).click()
    await page.reload(wait_until='commit')
    await expect(preview.get_by_role('heading', name='自定义预览')).to_be_visible()
    await expect(preview.get_by_role('button', name='新窗口', exact=True)).to_have_attribute('aria-pressed', 'true')
    await expect(frame).to_have_count(0)

    await page.get_by_role('searchbox', name='搜索站点').fill('new.portal-fixture.invalid')
    await expect(directory.get_by_role('button', name=re.compile(r'^自定义预览 '))).to_have_count(1)
    await directory.get_by_role('button', name='移除 自定义预览').click()
    removal = page.get_by_role('dialog', name='移除站点')
    await page.keyboard.press('Escape')
    await expect(removal).to_have_count(0)
    await directory.get_by_role('button', name='移除 自定义预览').click()
    await removal.get_by_role('button', name='移除', exact=True).click()
    await expect(directory.get_by_text('没有匹配的站点')).to_be_visible()
    assert await page.evaluate("JSON.parse(localStorage.getItem('ai_portal_custom_sites_v1')).map(site => site.id)") == ['old']


if __name__ == '__main__':
    asyncio.run(main())
