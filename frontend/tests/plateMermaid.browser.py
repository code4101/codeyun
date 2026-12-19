"""Verify Mermaid visual editing inside the unified Plate Markdown editor.

Run against a running Vite dev server:
    uv run --with playwright python frontend/tests/plateMermaid.browser.py
The document is mounted in memory through the real Plate frame.
"""
import asyncio
import json

from playwright.async_api import async_playwright, expect


DOC = """# Diagram

```mermaid
flowchart TD
  A[Start] --> B[End]
```

Tail
"""

HOST = r"""<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;padding:24px;background:#fff;font-family:system-ui}</style></head><body><div id="app" style="height:720px"></div><script type="module">
import { h, createRef, createRoot } from '/tests/fixtures/reactBrowser.ts';
import { PlateEditor } from '/src/components/rich-text/PlateEditor.tsx';
window.changes = [];
const editor = createRef();
createRoot(document.getElementById('app')).render(h(PlateEditor, {
  ref: editor,
  contentKey: 'md',
  markdown: true,
  modelValue: __DOC__,
  onChange: value => window.changes.push(value),
}));
window.editor = () => editor.current;
</script></body></html>""".replace("__DOC__", json.dumps(DOC))


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1100, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.route("**/__plate-mermaid-test", lambda route: route.fulfill(content_type="text/html", body=HOST))
            await page.goto("http://localhost:5173/__plate-mermaid-test")

            iframe = page.locator('iframe[title="Plate 正文编辑器"]')
            frame = iframe.content_frame
            body = frame.locator('[data-slate-editor="true"]')
            await expect(body).to_contain_text("Diagram", timeout=45000)
            block = frame.locator(".codeyun-mermaid-block")
            await expect(block).to_be_visible(timeout=30000)
            await block.locator(".mw-svg-host > svg").wait_for(timeout=30000)
            await page.wait_for_function("window.editor().snapshotMarkdown()?.includes('A[Start] --> B[End]')", timeout=10000)

            # Double-clicking a node label edits the drawn diagram in place.
            await block.locator("g.node .nodeLabel").first.dblclick()
            editable = block.locator('.nodeLabel [contenteditable="true"]')
            await editable.wait_for(timeout=5000)
            await page.keyboard.press("End")
            await page.keyboard.type("X")

            # The Slate code block rewrites only the edited node; native input
            # events must not leak into the surrounding Markdown document.
            await page.wait_for_function("window.editor().snapshotMarkdown()?.includes('A[StartX] --> B[End]')", timeout=10000)
            markdown = await page.evaluate("window.editor().getMarkdown()")
            assert "flowchart TD\n" in markdown, markdown
            assert "TDX" not in markdown, markdown
            assert markdown.count("flowchart TD") == 1, markdown

            # The inline edit survives the live re-render with focus and caret
            # still inside the label, so typing can continue without a restart.
            active = await frame.locator(":focus").evaluate(
                "el => ({ editable: el.getAttribute('contenteditable'), label: !!el.closest('.nodeLabel') })"
            )
            assert active == {"editable": "true", "label": True}, active
            await page.keyboard.press("End")
            await page.keyboard.type("Y")
            await page.wait_for_function("window.editor().snapshotMarkdown()?.includes('A[StartXY] --> B[End]')", timeout=10000)

            # Source mode shows the edits and switching back keeps the diagram.
            await block.locator(".codeyun-mermaid-tabs button").nth(1).click()
            source = frame.locator(".codeyun-mermaid-block-source .codeyun-mermaid-source-pre")
            await expect(source).to_contain_text("A[StartXY] --> B[End]")
            assert "TDX" not in await source.inner_text()

            # The source fallback is a live Slate code block: editing it updates
            # the serialized Markdown and the diagram when switching back.
            await source.get_by_text("A[StartXY] --> B[End]", exact=True).click()
            await page.wait_for_timeout(300)
            await page.keyboard.press("End")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("Z]")
            await page.wait_for_function("window.editor().snapshotMarkdown()?.includes('A[StartXY] --> B[EndZ]')", timeout=10000)
            await frame.locator(".codeyun-mermaid-block-source .codeyun-mermaid-tabs button").nth(0).click()
            await frame.locator(".codeyun-mermaid-block .mw-svg-host > svg").wait_for(timeout=30000)
            await expect(frame.locator(".codeyun-mermaid-block .mw-svg-host")).to_contain_text("EndZ")

            # Edits are reported through the Markdown editor's public change callback.
            assert await page.evaluate("window.changes.some(value => value.includes('A[StartXY] --> B[EndZ]'))")
            assert not errors, errors
            print("PASS: Plate Mermaid block edits labels in place, syncs Markdown, keeps focus and switches source/diagram")
        finally:
            await browser.close()


asyncio.run(main())
