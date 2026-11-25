"""Exercise paper discovery using intercepted APIs and an isolated browser context."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PAPERS = "/paper-research/papers"
DISCOVERY = "/api/paper-research/discovery"
TOKEN = "paper-discovery-fixture-only"
VUE = re.compile(r"/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]")


def sample_pdf():
    stream = b"0 0 0 rg 0 0 40 40 re f"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 80 80] /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    pdf, offsets = b"%PDF-1.4\n", []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f"{index} 0 obj\n".encode() + obj + b"\nendobj\n"
    table = b"0000000000 65535 f \n" + b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return pdf + b"xref\n0 5\n" + table + f"trailer\n<< /Root 1 0 R /Size 5 >>\nstartxref\n{len(pdf)}\n%%EOF".encode()


async def main():
    api_base = os.environ.get("CODEYUN_BROWSER_TEST_API_BASE", BASE).rstrip("/")
    with urlopen(api_base + "/api/access/context", timeout=15) as response:
        access = json.load(response)

    async def intercept(page, *, allowed=True):
        calls, loaded_readers = [], []
        mine = True
        await page.add_init_script(f"localStorage.setItem('token', {json.dumps(TOKEN)})")
        await page.route_web_socket("**/api/access/context/events", lambda _: None)
        page.on("request", lambda request: loaded_readers.append(request.url)
                if re.search(r"/(?:mountPaperReading|PaperWorkbench|RefPaper)[-./]", request.url) else None)

        async def serve(route):
            nonlocal mine
            url = urlsplit(route.request.url)
            path = url.path
            if path == "/api/access/context":
                subject = {**access["subject"], "kind": "user", "user_id": 17, "is_authenticated": True}
                flat = dict(access["flat_items"])
                key = "paper-research.papers"
                flat[key] = {**flat[key], "effective_value": allowed, "visible": allowed}
                return await route.fulfill(json={**access, "subject": subject, "flat_items": flat})
            if path == "/api/access/context/revision":
                return await route.fulfill(json={"revision": access["navigation_revision"], "user_id": 17})
            if path == "/api/auth/me":
                return await route.fulfill(json={"id": 17, "username": "papers-fixture", "is_superuser": False})
            if path == "/api/auth/me/navigation-preferences":
                return await route.fulfill(json={})
            if not path.startswith((DISCOVERY, "/api" + PAPERS)):
                return await route.fulfill(status=404, json={})

            calls.append((route.request.method, path, url.query))
            if not allowed:
                return await route.fulfill(status=403, json={})
            assert route.request.headers.get("authorization") == "Bearer " + TOKEN
            if path == DISCOVERY:
                group = parse_qs(url.query)["group"][0]
                row = dict(id="sample", title="Sample English", title_zh="回归测试论文", topic="测试主题",
                           collection="fixture", collection_name="测试合集", mine=mine, href=PAPERS + "/sample",
                           cited_by=[{"id": "related", "title": "引用来源测试"}],
                           meta={"authors": ["Fixture Author"], "published": "2026-01", "venue": {"name": "ACL"}})
                return await route.fulfill(json={"items": [row] if mine == (group == "mine") else [],
                                                 "counts": {"mine": int(mine), "references": int(not mine)}})
            if path == DISCOVERY + "/sample/membership":
                assert route.request.method == "PUT"
                mine = route.request.post_data_json["mine"]
                return await route.fulfill(json={"mine": mine})
            if path == "/api" + PAPERS + "/sample":
                return await route.fulfill(json={"id": "sample", "has_pdf": True, "has_html": True, "meta": None,
                                                 "collection": {"id": "fixture", "name": "测试合集"}})
            if path == "/api" + PAPERS + "/sample/html":
                return await route.fulfill(json={"blocks": [{"t": "p", "en": "Fixture body", "zh": "论文合成正文"}]})
            if path == "/api" + PAPERS + "/sample/refs":
                return await route.fulfill(json={"fixture": {"n": 2, "title": "Fixture reference",
                    "title_zh": "参考文献测试（Fixture reference）", "pdf": "fixture.pdf"}})
            if path == "/api" + PAPERS + "/sample/refs/2.pdf":
                return await route.fulfill(body=sample_pdf(), content_type="application/pdf")
            return await route.fulfill(status=404, json={})

        await page.route(re.compile(r"^https?://[^/]+/api/"), serve)
        return calls, loaded_readers

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1000, "height": 720})
            calls, readers = await intercept(page)
            await page.goto(BASE + PAPERS + "?c=fixture", wait_until="commit")
            title = page.get_by_role("link", name="回归测试论文")
            await expect(title).to_be_visible(timeout=30000)
            assert not readers, readers
            assert calls == [("GET", DISCOVERY, "group=mine")], calls

            await page.get_by_text("被引 1", exact=True).click()
            await expect(page.get_by_role("link", name="引用来源测试")).to_have_attribute("href", PAPERS + "/related")
            search = page.get_by_role("searchbox", name="搜索论文")
            await search.fill("no match")
            await expect(page.get_by_text("没有匹配的论文。")).to_be_visible()
            await search.fill("Fixture Author")
            await page.get_by_label("显示方式").select_option("table")
            await expect(page.get_by_role("table").get_by_role("link", name="回归测试论文")).to_be_visible()
            await page.get_by_label("显示方式").select_option("list")
            await page.get_by_role("button", name="移至引用文献").click()
            await expect(page.get_by_role("tab", name="我的论文 0")).to_be_visible()
            await page.get_by_role("tab", name="引用文献 1").click()
            await expect(title).to_be_visible()
            assert ("PUT", DISCOVERY + "/sample/membership", "") in calls

            await title.click()
            await expect(page.get_by_text("论文合成正文")).to_be_visible(timeout=30000)
            assert readers, "opening an article should load the separate reader"
            await page.get_by_role("link", name="← 论文库 · 测试合集").click()
            await expect(page).to_have_url(BASE + PAPERS + "?c=fixture")

            reference = await browser.new_page()
            reference_calls, reference_readers = await intercept(reference)
            legacy = []
            reference.on("request", lambda request: legacy.append(request.url) if VUE.search(request.url) else None)
            await reference.goto(BASE + PAPERS + "/sample/ref/2", wait_until="commit")
            await expect(reference.get_by_role("heading", name="[2] 参考文献测试")).to_be_visible(timeout=30000)
            await expect(reference.get_by_role("link", name="原版 PDF")).to_have_attribute("href", re.compile("^blob:"))
            await reference.wait_for_function("""() => {
                const canvas = document.querySelector('.paper-pdf canvas');
                return canvas?.getContext('2d')?.getImageData(5, canvas.height - 5, 1, 1).data[3] === 255;
            }""")
            assert not reference_readers and not legacy, (reference_readers, legacy)
            assert not any(path.endswith("/zh") for _, path, _ in reference_calls), reference_calls
            await reference.get_by_role("link", name="← 返回论文").click()
            await expect(reference.get_by_text("论文合成正文")).to_be_visible(timeout=30000)

            denied = await browser.new_page()
            denied_calls, denied_readers = await intercept(denied, allowed=False)
            await denied.goto(BASE + PAPERS + "/sample/ref/2", wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_readers, (denied_calls, denied_readers)
        finally:
            await browser.close()
    print("paper filters, membership, lazy reading, deep links and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
