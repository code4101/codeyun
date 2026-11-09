"""uv run --with playwright python frontend/tests/plateImageResize.browser.py

Exercise the shared PG/Notes renderer using an in-memory frame bridge.
No persisted user document is touched.
"""
import asyncio
import json
import os
from playwright.async_api import async_playwright, expect


async def main():
    value = [{'type': 'img', 'url': 'data:image/svg+xml,'
              '%3Csvg xmlns="http://www.w3.org/2000/svg" width="400" height="200"%3E'
              '%3Crect width="400" height="200" fill="blue"/%3E%3C/svg%3E',
              'children': [{'text': ''}]}]
    html = """<style>body{margin:0}iframe{width:800px;height:600px;border:0}</style>
    <script>window.value=VALUE;window.readonly=false;window.changes=[];
    window.addEventListener('message',event=>{
      const m=event.data;
      if(m.type==='ready') event.source.postMessage({channel:'codeyun.plate',version:1,
        session:'resize-test',type:'load',payload:{value:window.value,readOnly:window.readonly,loadId:1}},location.origin);
      if(m.type==='change') {window.value=m.payload.value;window.changes.push(window.value)}
    });</script>
    <iframe src='/plugins/project-graph/plate.html?session=resize-test'></iframe>""".replace('VALUE', json.dumps(value))
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True, args=['--no-proxy-server'])
        try:
            page = await browser.new_page(viewport={'width': 900, 'height': 700})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.on('requestfailed', lambda r: errors.append(f'{r.url}: {r.failure}'))
            await page.route('**/__plate-resize-test', lambda r: r.fulfill(content_type='text/html', body=html))
            await page.goto(os.environ.get('CODEYUN_TEST_BASE', 'http://localhost:5173') + '/__plate-resize-test')
            frame = page.frame_locator('iframe')
            image = frame.locator('[data-slate-editor] img')
            handle = frame.locator('[data-image-resize]')
            await expect(image).to_be_visible(timeout=60000)
            await image.click()
            await expect(handle).to_be_visible()
            box = await handle.bounding_box()
            await page.mouse.move(box['x'] + 7, box['y'] + 7)
            await page.mouse.down()
            await page.mouse.move(box['x'] - 93, box['y'] - 43, steps=8)
            preview = await image.bounding_box()
            assert abs(preview['width'] - 300) <= 2, preview
            await page.mouse.up()
            await page.wait_for_function('window.value[0].width === 300')
            assert abs(preview['width'] / preview['height'] - 2) < .02
            # One undo restores the original size, one redo reapplies it.
            await page.keyboard.press('Control+z')
            await expect(image).to_have_css('width', '400px')
            await page.keyboard.press('Control+Shift+z')
            await expect(image).to_have_css('width', '300px')
            # The normal bridge snapshot retains width across remounts.
            async with page.expect_event('framenavigated', predicate=lambda f: 'reload=1' in f.url):
                await page.evaluate("document.querySelector('iframe').src += '&reload=1'")
            await expect(image).to_have_css('width', '300px', timeout=60000)
            await image.click()
            # Interrupted pointer gestures leave the persisted size unchanged.
            box = await handle.bounding_box()
            await page.mouse.move(box['x'] + 7, box['y'] + 7)
            await page.mouse.down()
            await page.mouse.move(box['x'] - 43, box['y'] - 18, steps=4)
            await handle.dispatch_event('pointercancel', {'pointerId': 1})
            await page.mouse.up()
            await expect(image).to_have_css('width', '300px')
            assert await page.evaluate('window.value[0].width') == 300
            box = await handle.bounding_box()
            await page.mouse.move(box['x'] + 7, box['y'] + 7)
            await page.mouse.down()
            await page.mouse.move(880, 650, steps=8)
            await page.mouse.up()
            assert (await image.bounding_box())['width'] <= 800
            # Readonly uses the saved size and exposes no mutation handle.
            await page.evaluate("window.readonly=true;document.querySelector('iframe').src += '&readonly=1'")
            await expect(frame.locator('[data-slate-editor][contenteditable=false]')).to_be_visible(timeout=60000)
            await expect(handle).to_have_count(0)
            assert not errors, errors
            print('PASS: proportional resize, single-step undo/redo, reload, bounds and readonly')
        except Exception:
            print('Browser diagnostics:', errors)
            raise
        finally:
            await browser.close()


asyncio.run(main())
