"""Exercise the public Plate editor from Vue and React against the built Plate frame.

uv run python frontend/tests/plateEditorHost.browser.py [Vite base URL]
The documents and upload results are in memory.
"""
import asyncio
import base64
import re
import sys
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:5173').rstrip('/')
PLATE = '/src/components/rich-text/PlateEditor.tsx'
VUE_PLATE = '/tests/fixtures/VuePlateEditorHarness.ts'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1sAAAAASUVORK5CYII=')


def dependency(source_path, filename):
    with urlopen(BASE + source_path, timeout=15) as response:
        source = response.read().decode()
    return re.search(rf'"([^" ]*/deps/{re.escape(filename)}\.js[^" ]*)"', source).group(1)


def host_html(framework):
    if framework == 'Vue':
        vue = dependency(VUE_PLATE, 'vue')
        renderer = f"""
        import {{ createApp, h, shallowRef }} from '{vue}';
        import Editor from '{VUE_PLATE}';
        const editor = shallowRef(), props = shallowRef(initial);
        createApp({{ setup: () => () => h(Editor, {{ ...props.value, ref: editor }}) }}).mount('#app');
        window.renderEditor = next => {{ props.value = {{ ...props.value, ...next }} }};
        window.editor = () => editor.value;
        """
    else:
        react = dependency(PLATE, 'react')
        react_dom = react.replace('/react.js', '/react-dom_client.js')
        renderer = f"""
        import React from '{react}';
        import ReactDOM from '{react_dom}';
        import {{ PlateEditor as Editor }} from '{PLATE}';
        const root = ReactDOM.createRoot(document.getElementById('app'));
        const editor = React.createRef();
        let props = initial;
        window.renderEditor = next => {{
          props = {{ ...props, ...next }};
          root.render(React.createElement(Editor, {{ ...props, ref: editor }}));
        }};
        window.renderEditor({{}});
        window.editor = () => editor.current;
        """
    return """<div id="app" class="is-reader-theme-dark" style="height:600px;--reader-content:#1c2127"></div><script type="module">
    window.scoped = []; window.changed = []; window.saves = 0; window.readyCount = 0;
    window.plateValue = text => JSON.stringify({schema:'codeyun.plate',version:1,value:[{type:'p',children:[{text}]}]});
    const initial = {contentKey: 'plate', modelValue: plateValue('Plate draft'),
      onChange: value => changed.push(value), onScopedChange: (key, value) => scoped.push([key, value]),
      onReady: () => readyCount++,
      onSave: () => saves++, imageUploader: () => new Promise(resolve => window.finishUpload = resolve)};
    window.addEventListener('message', event => {
      if (event.data.type !== 'change') return;
      window.lastChange = event.data;
      if (window.blockChanges) event.stopImmediatePropagation();
    }, true);
    window.addEventListener('pagehide', () => {
      window.editor()?.captureSnapshot();
      window.keepalive = changed.at(-1);
    });
    """ + renderer + '</script>'


async def exercise(browser, framework):
    page = await browser.new_page()
    try:
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        html = host_html(framework)
        await page.route('**/__plate-editor-host', lambda route: route.fulfill(content_type='text/html', body=html))
        await page.route('**/static/attachments/plate-editor-host.png', lambda route: route.fulfill(body=PNG, content_type='image/png'))
        await page.goto(BASE + '/__plate-editor-host')
        iframe = page.locator('iframe[title="Plate 正文编辑器"]')
        frame = iframe.content_frame
        body = frame.locator('[data-slate-editor="true"]')
        await expect(body).to_have_text('Plate draft', timeout=45000)
        await expect(iframe).to_be_visible()
        assert await frame.locator('html').evaluate("root => getComputedStyle(root).getPropertyValue('--background').trim()") == '#1c2127'
        src = await iframe.get_attribute('src')
        image_button = frame.get_by_role('button', name='插入图片', exact=True)
        await expect(image_button).to_be_visible()
        await body.press('End')
        async with page.expect_file_chooser() as chooser:
            await image_button.click()
        await (await chooser.value).set_files({'name': 'test.png', 'mimeType': 'image/png', 'buffer': PNG})
        await page.wait_for_function('window.editor().pendingImages === 1')
        await page.evaluate("window.finishUpload('/static/attachments/plate-editor-host.png')")
        await page.evaluate('window.editor().waitForImages()')
        await page.wait_for_function("changed.at(-1)?.includes('/static/attachments/plate-editor-host.png')")
        await page.wait_for_function('window.editor().pendingImages === 0 && window.lastChange?.payload.contentKey === "plate"')
        late = await page.evaluate('window.lastChange')

        ready_count = await page.evaluate('readyCount')
        await page.evaluate("renderEditor({ contentKey: 'md', modelValue: '# Markdown', markdown: true, saveOnEnter: true })")
        await expect(body.get_by_text('Markdown', exact=True)).to_be_visible()
        # A warm frame can paint its next body before the host receives `presented`
        # and wires that body's keyboard events. Wait for the public onReady hook.
        await page.wait_for_function('count => readyCount > count', arg=ready_count, timeout=10000)
        await expect(image_button).to_be_visible()
        scoped_count, change_count = await page.evaluate('[scoped.length, changed.length]')
        await frame.locator('html').evaluate('(element, message) => parent.postMessage(message, location.origin)', late)
        await page.wait_for_function('count => scoped.length > count && scoped.at(-1)[0] === "plate"', arg=scoped_count)
        assert await page.evaluate('changed.length') == change_count
        assert await page.evaluate('window.editor().getMarkdown()') == '# Markdown'
        await body.get_by_text('Markdown', exact=True).click()
        await body.press('End')
        await page.keyboard.insert_text(' edit')
        await page.wait_for_function('window.editor().snapshotMarkdown()?.trim() === "# Markdown edit"', timeout=10000)
        await body.press('Enter')
        await page.wait_for_function('saves > 0', timeout=5000)
        result = await page.evaluate('[saves, changed.at(-1)?.trim()]')
        assert result == [1, '# Markdown edit'], result

        # Simulate a final edit whose asynchronous edit message was not delivered.
        await page.evaluate('window.blockChanges = true')
        await body.press('End')
        await page.keyboard.insert_text(' tail')
        await expect(body.get_by_text('Markdown edit tail', exact=True)).to_be_visible(timeout=5000)
        await page.wait_for_function('window.editor().snapshotMarkdown()?.trim() === "# Markdown edit tail"', timeout=5000)
        assert await page.evaluate('changed.at(-1).trim()') == '# Markdown edit'
        keepalive = await page.evaluate("window.dispatchEvent(new Event('pagehide')); window.keepalive.trim()")
        assert keepalive == '# Markdown edit tail', keepalive
        await page.evaluate('window.blockChanges = false')
        await page.evaluate('window.editor().flush()')
        await page.evaluate('renderEditor({ readOnly: true, hideToolbar: true })')
        await expect(body.get_by_text('Markdown edit tail', exact=True)).to_be_visible()
        await expect(image_button).to_have_count(0)
        await expect(body).not_to_have_attribute('contenteditable', 'true')
        assert await iframe.get_attribute('src') == src
        assert not errors, errors
        print(f'{framework} Plate editor passed formats, scoped edits, images, shortcuts, keepalive capture and read-only mode')
    finally:
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel='chrome', headless=True)
        try:
            for framework in ('Vue', 'React'):
                await exercise(browser, framework)
        finally:
            await browser.close()


asyncio.run(main())
