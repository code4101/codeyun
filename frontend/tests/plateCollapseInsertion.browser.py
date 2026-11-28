"""Insertion must be visible without a pre-existing caret, even in a long body.
uv run --with playwright python frontend/tests/plateCollapseInsertion.browser.py
"""
import asyncio
from playwright.async_api import async_playwright, expect


async def main():
    html = '''<div id="app" style="height:550px;width:400px"></div><script type="module">
    import { h, createRoot } from '/tests/fixtures/reactBrowser.ts';
    import { PlateEditor } from '/src/components/rich-text/PlateEditor.tsx';
    const root = createRoot(document.getElementById('app'));
    let generation = 0;
    window.load = value => root.render(h(PlateEditor, {key: ++generation,
      modelValue: JSON.stringify({schema:'codeyun.plate',version:1,value}),
      onChange: value => {window.saved = value}}));
    window.load(Array.from({length:40},(_,i)=>({type:'p',children:[{text:'Paragraph '+i+' text '.repeat(20)}]})));
    </script>'''
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            await page.route('**/__collapse-insertion-test', lambda r: r.fulfill(content_type='text/html', body=html))
            await page.goto('http://localhost:5173/__collapse-insertion-test')
            frame = page.frame_locator('iframe')
            button = frame.get_by_role('button', name='插入折叠块', exact=True)
            await button.click()
            block = frame.locator('.codeyun-collapse')
            await expect(block).to_have_count(1)
            await expect(block).to_be_in_viewport()
            await page.keyboard.type('inside new block')
            await expect(block).to_contain_text('inside new block')
            print('PASS long document: visible insertion and correct typing destination', flush=True)
            await page.evaluate("window.load([{type:'p',children:[{text:''}]}])")
            await button.click()
            await expect(block).to_be_in_viewport()
            await page.keyboard.type('empty document block')
            await expect(block).to_contain_text('empty document block')
            assert not errors, errors
            print('PASS empty document insertion', flush=True)
        finally:
            await browser.close()


asyncio.run(main())
