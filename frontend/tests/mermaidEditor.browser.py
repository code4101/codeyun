"""Verify the Mermaid fence plugin renders through Visimer and edits visually.

Run against a running Vite dev server:
    uv run --with playwright python frontend/tests/mermaidEditor.browser.py
Uses an isolated in-memory page, never real user documents.
"""
import asyncio
import json
import os
from playwright.async_api import async_playwright


def fence(language, body):
    return f"```{language}\n{body.rstrip()}\n```"


FLOW = "flowchart TD\n  A[开始] --> B{是否通过?}\n  B -->|是| C[发布]\n  B -->|否| D[回退]"
SEQUENCE = "sequenceDiagram\n  participant A as 用户\n  participant B as 服务\n  A->>B: 请求数据\n  B-->>A: 返回结果"
BAD = "flowchart TD\n  A[未闭合 --> B{"
XSS = 'flowchart TD\n  A["<img src=x onerror=window.__xss=1>"] --> B[结束]'

DOC = "\n\n".join([
    "## Flow", fence("mermaid", FLOW),
    "## Sequence", fence("mermaid", SEQUENCE),
    "## Bad", fence("mermaid", BAD),
    "## XSS", fence("mermaid", XSS),
    fence("python", "print(1)"),
])

PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;padding:24px;background:#fff;font-family:system-ui}</style></head><body><div id="root"></div><script type="module">
import { mountMermaidEditor } from '/tests/fixtures/mountMermaidEditor.tsx';
mountMermaidEditor(document.getElementById('root'), __DOC__, false);
</script></body></html>""".replace("__DOC__", json.dumps(DOC))

LIVE = r"""<!doctype html><html><head><meta charset="utf-8"></head><body><div id="root"></div><script type="module">
import { mountMermaidEditor } from '/tests/fixtures/mountMermaidEditor.tsx';
const text = ['```mermaid','flowchart TD','  A[开始] --> B[结束]','```'].join('\n');
mountMermaidEditor(document.getElementById('root'), text, true);
</script></body></html>"""


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        try:
            context = await browser.new_context(
                viewport={"width": 1100, "height": 1200},
                accept_downloads=True,
            )
            await context.grant_permissions(["clipboard-read", "clipboard-write"], origin="http://localhost:5173")
            page = await context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.route("**/__mermaid-editor-test", lambda route: route.fulfill(content_type="text/html", body=PAGE))
            await page.goto("http://localhost:5173/__mermaid-editor-test")
            await page.locator(".mw-svg-host > svg").first.wait_for(timeout=30000)
            await page.wait_for_timeout(1500)

            blocks = page.locator(".lingnet-mermaid")
            assert await blocks.count() == 4, await blocks.count()
            assert await blocks.nth(0).locator("g.node").count() >= 4
            assert await blocks.nth(1).locator(".actor").count() >= 2
            assert await page.locator(".lingnet-code-block").count() == 1

            # Visimer edits the rendered label in place; Mermaid source rewrites only that node.
            label = blocks.nth(0).locator("g.node .nodeLabel").first
            await label.dblclick()
            editable = blocks.nth(0).locator('.nodeLabel [contenteditable="true"]')
            await editable.wait_for(timeout=5000)
            await page.keyboard.press("Control+A")
            await page.keyboard.type("起点")
            await page.wait_for_timeout(800)
            await blocks.nth(0).get_by_role("button", name="代码", exact=True).click()
            first_code = await blocks.nth(0).locator(".lingnet-mermaid-source code").inner_text()
            assert "A[起点]" in first_code, first_code
            assert "B{是否通过?}" in first_code, first_code

            # Another diagram on the same page keeps its own source.
            await blocks.nth(1).get_by_role("button", name="代码", exact=True).click()
            second_code = await blocks.nth(1).locator(".lingnet-mermaid-source code").inner_text()
            assert "请求数据" in second_code and "起点" not in second_code

            # Copy exports the edited source.
            await blocks.nth(0).get_by_role("button", name="预览", exact=True).click()
            await blocks.nth(0).get_by_role("button", name="复制源码").click()
            await page.wait_for_timeout(200)
            assert "A[起点]" in await page.evaluate("navigator.clipboard.readText()")

            # SVG download strips Visimer's pan/zoom and interaction overlays.
            async with page.expect_download() as download_info:
                await blocks.nth(0).get_by_role("button", name="下载 SVG").click()
            download = await download_info.value
            path = await download.path()
            with open(path, encoding="utf-8") as handle:
                svg = handle.read()
            root_tag = svg[:svg.find(">") + 1]
            assert root_tag.startswith("<svg") and "translate(" not in root_tag, root_tag
            assert "data-mw-hit-overlay" not in svg and "data-mw-entity" not in svg

            # Broken syntax keeps the diagram container and reports Mermaid's error without crashing.
            error_box = blocks.nth(2).locator(".lingnet-mermaid-error")
            assert await error_box.is_visible()
            assert "Parse error" in await error_box.inner_text()
            assert not await blocks.nth(2).locator(".mw-error-badge").is_visible()

            # Strict Mermaid rendering keeps raw HTML labels inert.
            assert await page.evaluate("window.__xss ?? null") is None
            assert await page.locator("[onerror]").count() == 0

            # Streaming blocks stay as plain source until the block is complete.
            live = await context.new_page()
            await live.route("**/__mermaid-editor-live", lambda route: route.fulfill(content_type="text/html", body=LIVE))
            await live.goto("http://localhost:5173/__mermaid-editor-live")
            await live.wait_for_timeout(1500)
            assert await live.locator(".mw-canvas").count() == 0
            assert await live.locator("pre code").count() == 1

            assert not errors, errors
            print("PASS: Mermaid fence plugin renders through Visimer, edits labels in place, syncs source, exports SVG, and fails safely")
        finally:
            await browser.close()


asyncio.run(main())
