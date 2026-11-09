"""In-memory acceptance: delayed/failed uploads never store local preview URLs.

uv run --with playwright python frontend/tests/plateImagePreview.browser.py
"""
import asyncio
import os
import base64
import struct
import zlib
from pathlib import Path
from playwright.async_api import async_playwright, expect

def chunk(kind, data):
    return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))


PNG = base64.b64encode(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', 220, 100, 8, 2, 0, 0, 0))
                       + chunk(b'IDAT', zlib.compress((b'\0' + b'\x40\x9e\xff' * 220) * 100)) + chunk(b'IEND', b'')).decode()


async def main():
    html = """<style>body{margin:0}iframe{width:800px;height:600px;border:0}</style>
    <script>window.value=[{type:'p',children:[{text:'Paste here'}]},{type:'p',children:[{text:'Continue here'}]}];
    window.uploads=[];window.readonly=false;
    window.addEventListener('message',event=>{
      const m=event.data;
      if(m.type==='ready') event.source.postMessage({channel:'codeyun.plate',version:1,
        session:'preview-test',type:'load',payload:{value:window.value,readOnly:window.readonly,loadId:1}},location.origin);
      if(m.type==='change') window.value=m.payload.value;
      if(m.type==='upload-image') window.uploads.push(m);
    });
    window.finish=(payload)=>{const m=window.uploads.shift();document.querySelector('iframe').contentWindow.postMessage(
      {channel:'codeyun.plate',version:1,session:'preview-test',type:'image-uploaded',id:m.id,payload},location.origin)};
    </script><iframe src='/plugins/project-graph/plate.html?session=preview-test'></iframe>"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True)
        try:
            page = await browser.new_page(viewport={'width': 900, 'height': 700})
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            await page.route('**/__plate-preview-test', lambda r: r.fulfill(content_type='text/html', body=html))
            await page.goto(os.environ.get('CODEYUN_TEST_BASE', 'http://localhost:5173') + '/__plate-preview-test')
            frame = page.frame_locator('iframe')
            body = frame.locator('[data-slate-editor]')
            await expect(body).to_be_visible(timeout=60000)
            async def paste():
                await body.evaluate('''(element,data)=>{
                  const clipboardData=new DataTransfer();
                  clipboardData.items.add(new File([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],'paste.png',{type:'image/png'}));
                  element.dispatchEvent(new ClipboardEvent('paste',{clipboardData,bubbles:true,cancelable:true}));
                }''', PNG)
            await frame.get_by_text('Paste here', exact=True).click()
            await paste()
            preview = frame.get_by_alt_text('待上传图片预览')
            await expect(preview).to_be_visible(timeout=1500)
            output = Path(os.environ['TEMP']) / 'codeyun' / 'plate-image-preview'
            output.mkdir(parents=True, exist_ok=True)
            await page.screenshot(path=str(output / 'uploading.png'))
            await page.wait_for_function('window.uploads.length===1')
            assert not await page.evaluate('/blob:|data:image/.test(JSON.stringify(window.value))')
            await frame.get_by_text('Continue here', exact=True).click()
            await page.wait_for_timeout(100)
            await page.keyboard.press('End')
            await page.keyboard.type(' while uploading')
            await page.evaluate("window.finish({url:'/static/attachments/preview-test.png'})")
            await expect(preview).to_have_count(0)
            image = body.locator('img')
            await expect(image).to_be_visible()
            assert (await image.get_attribute('src')).startswith('blob:'), 'Avoid downloading uploaded bytes again'
            await page.wait_for_function("JSON.stringify(window.value).includes('/static/attachments/preview-test.png')")
            assert not await page.evaluate('/blob:|data:image/.test(JSON.stringify(window.value))')
            assert await page.evaluate("window.value.findIndex(n=>n.type==='img') < window.value.findIndex(n=>JSON.stringify(n).includes('while uploading'))"), await page.evaluate('window.value')
            # Retry retains the local preview; cancellation suppresses late insertions.
            await paste()
            await page.wait_for_function('window.uploads.length===1')
            await page.evaluate("window.finish({error:'模拟网络失败'})")
            await expect(frame.get_by_role('button', name='重试上传')).to_be_visible()
            await expect(preview).to_be_visible()
            await frame.get_by_role('button', name='重试上传').click()
            await page.wait_for_function('window.uploads.length===1')
            await frame.get_by_role('button', name='取消上传').click()
            await page.evaluate("window.finish({url:'/static/attachments/cancelled.png'})")
            await expect(preview).to_have_count(0)
            await expect(image).to_have_count(1)
            assert not await page.evaluate("JSON.stringify(window.value).includes('cancelled.png')")
            await page.keyboard.press('Control+z')
            await expect(image).to_have_count(0)
            assert not errors, errors
            print('PASS: immediate preview, stable insertion, URL-only persistence, retry/cancel and undo')
        finally:
            await browser.close()


asyncio.run(main())
