"""Run against Vite or the published site. Images and workspace preferences are synthetic."""

import asyncio
import base64
import os
import re
import sys

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://127.0.0.1:5173').rstrip('/')
PATH = '/tools/color-tools?ui=1'
LEGACY = re.compile(r'/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]')
ANALYSIS = re.compile(r'/colorDistribution(?:[-./]|\?)')


async def main():
    fixture = os.environ.get('CODEYUN_BROWSER_TEST_API_BASE', BASE).rstrip('/')
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 1280, 'height': 900})
            response = await page.request.get(fixture + '/api/access/context')
            assert response.ok
            context = await response.json()

            async def policy(target, allowed):
                items = dict(context['flat_items'])
                items['tools.color-tools'] = {**items['tools.color-tools'], 'effective_value': allowed, 'visible': allowed}
                await target.route_web_socket('**/api/access/context/events', lambda _: None)
                await target.route('**/api/access/context', lambda route: route.fulfill(json={**context, 'flat_items': items}))
                await target.route('**/api/access/context/revision', lambda route: route.fulfill(json={
                    'revision': context['navigation_revision'], 'user_id': None,
                }))

            await policy(page, True)
            await page.add_init_script('''
                localStorage.setItem('color_tools_state_v1', JSON.stringify({version:1,
                    currentHex:'#112233', mixFillHex:'#FFFFFF', mixEntries:[{hex:'#000000', weight:30}]}));
                window.colorAudit = { copied:'', revoked:[] };
                Object.defineProperty(navigator, 'clipboard', {value:{writeText:async text => { window.colorAudit.copied=text; }}});
                const revoke = URL.revokeObjectURL.bind(URL);
                URL.revokeObjectURL = url => { window.colorAudit.revoked.push(url); revoke(url); };
            ''')
            requests, errors = [], []
            page.on('request', lambda request: requests.append(request.url))
            page.on('pageerror', lambda reason: errors.append(str(reason)))
            await page.goto(BASE + PATH, wait_until='commit')
            await expect(page.get_by_role('heading', name='颜色色卡与算法实验台')).to_be_visible(timeout=25000)
            await verify_palette_and_mix(page)
            assert not any(ANALYSIS.search(url) for url in requests), requests[-10:]
            await verify_analysis(page)
            assert not errors and not any(LEGACY.search(url) for url in requests), errors

            blocked = await browser.new_page()
            await policy(blocked, False)
            blocked_assets = []
            blocked.on('request', lambda request: blocked_assets.append(request.url))
            await blocked.goto(BASE + PATH + '#palette', wait_until='commit')
            await expect(blocked.locator('[data-page-access=denied]')).to_be_visible(timeout=25000)
            assert blocked.url.endswith(PATH + '#palette')
            assert not any(LEGACY.search(url) or ANALYSIS.search(url) for url in blocked_assets)
        finally:
            await browser.close()
    print('color formats, weighted mixes, palettes, image projection, resource cleanup and permissions passed')


async def verify_palette_and_mix(page):
    value = page.get_by_role('textbox', name='HEX', exact=True)
    await expect(value).to_have_value('#112233')
    await value.fill('#FF0000')
    await value.press('Enter')
    await expect(page.get_by_role('textbox', name='VBA 正值')).to_have_value('255')
    await value.fill('xyz')
    await value.press('Enter')
    await expect(value).to_have_value('#FF0000')
    await expect(page.get_by_role('alert')).to_be_visible()

    trigger = page.get_by_role('button', name='打开标准选色器')
    await trigger.click()
    chooser = page.get_by_role('dialog', name='打开标准选色器')
    await expect(chooser.get_by_role('button', name='黑色 #000000', exact=True)).to_be_visible()
    await chooser.get_by_role('searchbox').fill('3, 22, 55')
    await chooser.get_by_role('button', name='匹配', exact=True).click()
    await expect(value).to_have_value('#031637')
    await chooser.get_by_role('button', name='确认', exact=True).click()
    await expect(chooser).to_have_count(0)
    await expect(trigger).to_be_focused()
    await page.get_by_role('button', name='复制 HEX').click()
    assert await page.evaluate('window.colorAudit.copied') == '#031637'

    mixer = page.get_by_role('region', name='调色板')
    weight = mixer.get_by_role('spinbutton', name='权重 1')
    await expect(weight).to_have_value('30')
    await weight.fill('100')
    await expect(mixer.get_by_text('自动补 0')).to_be_visible()
    await expect(mixer.locator('.mix-result-row')).to_contain_text('#000000')
    await mixer.get_by_role('button', name='新增颜色').click()
    await expect(mixer.get_by_role('button', name='选择搭配色 2')).to_be_visible()
    await mixer.get_by_role('button', name='移除搭配色 2').click()

    palette = page.get_by_role('region', name='标准色卡', exact=True)
    await palette.get_by_role('searchbox').fill('#000000')
    await expect(palette.get_by_text('当前展示 1 个颜色')).to_be_visible()
    await palette.locator('.palette-row-main').click()
    await expect(value).to_have_value('#000000')
    stored = await page.evaluate("JSON.parse(localStorage.getItem('color_tools_state_v1'))")
    assert stored == dict(version=1, currentHex='#000000', mixFillHex='#FFFFFF', mixEntries=[dict(hex='#000000', weight=100)])
    await page.set_viewport_size({'width':390, 'height':780})
    assert await page.locator('.color-tools-page').evaluate('el => el.scrollWidth <= el.clientWidth')
    await palette.get_by_role('searchbox').fill('')
    viewport = palette.get_by_role('region', name='当前色卡')
    await expect(viewport.locator('.palette-item-row').nth(12)).to_be_attached()
    await page.wait_for_function('''() => {
        const el = document.querySelector('.palette-scroll');
        return Math.abs(el.scrollHeight - el.firstElementChild.scrollHeight - el.clientHeight * .2) <= 2;
    }''')


async def verify_analysis(page):
    image = await page.evaluate('''() => {
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 2;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#FF0000'; ctx.fillRect(0, 0, 2, 1);
        ctx.fillStyle = '#00FF00'; ctx.fillRect(0, 1, 1, 1);
        return canvas.toDataURL('image/png').split(',')[1];
    }''')
    analysis = page.get_by_role('region', name='图片颜色分布')
    waiting, resumed = asyncio.Event(), asyncio.Event()

    async def wait_for_clear(route):
        waiting.set()
        await resumed.wait()
        await route.continue_()

    await page.route(ANALYSIS, wait_for_clear, times=1)
    try:
        await analysis.locator('input[type=file]').set_input_files({'name':'fixture.png', 'mimeType':'image/png', 'buffer':base64.b64decode(image)})
        await asyncio.wait_for(waiting.wait(), timeout=10)
        original = analysis.get_by_role('img', name='原图预览')
        original_url = await original.get_attribute('src')
        await analysis.get_by_role('button', name='清空').click()
        await expect(original).to_have_count(0)
        assert await page.evaluate('url => window.colorAudit.revoked.includes(url)', original_url)
        await page.evaluate('''image => {
            const clipboardData = new DataTransfer();
            clipboardData.items.add(new File([Uint8Array.from(atob(image), c => c.charCodeAt(0))], 'pasted.png', {type:'image/png'}));
            window.dispatchEvent(new ClipboardEvent('paste', {clipboardData}));
        }''', image)
    finally:
        resumed.set()
    projected = analysis.get_by_role('img', name='投影后图片')
    await expect(projected).to_be_visible(timeout=20000)
    await expect(analysis.locator('.summary-grid')).to_contain_text('2 × 2')
    await expect(analysis.locator('.summary-box').filter(has_text='有效像素').locator('dd')).to_have_text('3')
    await expect(analysis.locator('.summary-box').filter(has_text='透明像素').locator('dd')).to_have_text('1')
    await expect(analysis.get_by_role('table').get_by_role('row')).to_have_count(3)
    assert await analysis.get_by_role('link', name='下载').get_attribute('download') == 'projected-color-distribution.png'
    result_url = await projected.get_attribute('src')
    await analysis.get_by_role('combobox', name='距离算法').select_option('euclidean')
    await analysis.get_by_role('button', name='重新分析').click()
    await expect(projected).not_to_have_attribute('src', result_url)
    fresh = await projected.get_attribute('src')
    await analysis.get_by_role('button', name='清空').click()
    await expect(projected).to_have_count(0)
    assert await page.evaluate('url => window.colorAudit.revoked.includes(url)', fresh)


if __name__ == '__main__':
    asyncio.run(main())
