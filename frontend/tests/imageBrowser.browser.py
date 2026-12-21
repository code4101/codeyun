"""Exercise the React local image browser with synthetic, in-memory directory handles."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/tools/image-browser?keep=1#local"
LEGACY = re.compile(r"/(?:startMainApp|mountLegacyApp|app-shared|vue-route-registry|vue(?:-router)?|pinia)[-./]")
DIRECTORY_FIXTURE = """
  const test = window.localMediaTest = { mode: 'allow', picks: [], removals: [], created: [], revoked: [] };
  const create = URL.createObjectURL.bind(URL);
  const revoke = URL.revokeObjectURL.bind(URL);
  URL.createObjectURL = file => {
    const blob = create(file);
    if (file instanceof File) test.created.push(blob);
    return blob;
  };
  URL.revokeObjectURL = blob => { test.revoked.push(blob); revoke(blob); };
  const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="90" height="60"><rect width="90" height="60" fill="navy"/></svg>';
  const sample = (name, body, type) => ({
    kind: 'file', name, getFile: async () => new File([body], name, { type, lastModified: 1000 }),
  });
  const folder = (name, children) => ({
    kind: 'directory', name,
    async *entries() { for (const child of children) yield [child.name, child]; },
    async queryPermission() { return test.mode === 'denied' ? 'denied' : 'granted'; },
    async requestPermission() { return test.mode === 'denied' ? 'denied' : 'granted'; },
    async removeEntry(file) { test.removals.push(name + '/' + file); },
  });
  window.showDirectoryPicker = async options => {
    test.picks.push(options);
    if (test.mode === 'cancel') throw new DOMException('Dismissed', 'AbortError');
    if (test.mode === 'failed') {
      return folder('Broken', [sample('staged.svg', svg, 'image/svg+xml'), {
        kind: 'file', name: 'locked.svg', async getFile() { throw Error('unreadable'); },
      }]);
    }
    const nested = folder('Trips', [sample('beach.svg', svg, 'image/svg+xml'), sample('clip.webm', '', 'video/webm')]);
    return folder('Gallery', [sample('banner.svg', svg, 'image/svg+xml'), nested, sample('unknown.pdf', '', 'application/pdf')]);
  };
  localStorage.setItem('image_browser_local_sort_mode', 'path');
  localStorage.setItem('image_browser_local_view_mode', 'grid');
  localStorage.setItem('image_browser_local_thumbnail_scale', '45');
"""


async def main():
    api_base = os.environ.get("CODEYUN_BROWSER_TEST_API_BASE", BASE).rstrip("/")
    with urlopen(api_base + "/api/access/context", timeout=15) as response:
        access = json.load(response)

    async def intercept(page, *, allowed):
        legacy, domain_requests = [], []
        await page.add_init_script(DIRECTORY_FIXTURE)
        await page.route_web_socket("**/api/access/context/events", lambda _: None)
        page.on("request", lambda request: legacy.append(request.url) if LEGACY.search(request.url) else None)

        async def serve(route):
            path = urlsplit(route.request.url).path
            if path == "/api/access/context":
                flat = dict(access["flat_items"])
                key = "tools.image-browser"
                flat[key] = {**flat[key], "effective_value": allowed, "visible": allowed}
                return await route.fulfill(json={**access, "flat_items": flat})
            if path == "/api/access/context/revision":
                return await route.fulfill(json={"revision": access["navigation_revision"], "user_id": None})
            domain_requests.append(path)
            return await route.fulfill(status=404, json={})

        await page.route(re.compile(r"^https?://[^/]+/api/"), serve)
        return legacy, domain_requests

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 900})
            legacy, domain = await intercept(page, allowed=True)
            await page.goto(BASE + PATH, wait_until="commit")
            choose = page.get_by_role("button", name="选择文件目录", exact=True)
            await expect(choose).to_be_visible(timeout=30000)
            await expect(page).to_have_url(BASE + PATH)
            assert not await page.evaluate("localMediaTest.picks")
            await choose.click()
            await expect(page.get_by_role("heading", name="3 个文件")).to_be_visible()
            assert await page.evaluate("localMediaTest.picks[0]") == {
                "id": "codeyun-image-browser", "mode": "readwrite", "startIn": "pictures",
            }
            await expect(page.get_by_label("缩放比例", exact=True)).to_have_value("45")
            await expect(page.get_by_role("button", name="卡片", exact=True)).to_have_attribute("aria-pressed", "true")
            await expect(page.get_by_label("规则 1 字段")).to_have_value("relative_path")
            await expect(page.get_by_role("button", name="预览 unknown.pdf")).to_have_count(0)

            await page.get_by_role("button", name=re.compile(r"^Trips")).click()
            await expect(page.get_by_role("heading", name="2 个文件")).to_be_visible()
            search = page.get_by_role("searchbox", name="搜索")
            await search.fill("Trips/beach")
            await expect(page.get_by_role("heading", name="1 个文件")).to_be_visible()
            await search.fill("")
            await page.get_by_role("button", name="瀑布流", exact=True).click()
            await page.get_by_role("button", name="预览 beach.svg", exact=True).click()
            preview = page.get_by_role("dialog", name="beach.svg", exact=True)
            await expect(preview).to_be_visible()
            await expect(preview.get_by_text("60 x 90", exact=True)).to_be_visible()
            await page.context.grant_permissions(["clipboard-read", "clipboard-write"])
            await preview.get_by_role("button", name="复制图片", exact=True).click()
            await expect(preview.get_by_text("已复制图片，可直接粘贴", exact=True)).to_be_visible()
            assert await page.evaluate("(async () => (await navigator.clipboard.read()).some(item => item.types.includes('image/png')))()")
            await preview.get_by_role("button", name="点击放大查看原图").click()
            zoom = page.get_by_role("dialog", name="原图 · beach.svg")
            await expect(zoom).to_be_visible()
            await zoom.get_by_role("button", name="复制图片", exact=True).click()
            await expect(zoom.get_by_text("已复制图片，可直接粘贴", exact=True)).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(preview).to_be_visible()
            await page.keyboard.press("ArrowRight")
            video = page.get_by_role("dialog", name="clip.webm", exact=True)
            await expect(video.locator("video[controls]")).to_be_visible()
            await video.get_by_role("button", name="上一张").click()
            await expect(preview).to_be_visible()

            await preview.get_by_role("button", name="删除本地文件").click()
            removal = page.get_by_role("dialog", name="删除本地文件")
            await expect(removal.get_by_text("将永久删除本地文件：Trips/beach.svg")).to_be_visible()
            await removal.get_by_role("button", name="取消").click()
            assert not await page.evaluate("localMediaTest.removals")
            await page.evaluate("localMediaTest.mode = 'denied'")
            await preview.get_by_role("button", name="删除本地文件").click()
            await removal.get_by_role("button", name="删除", exact=True).click()
            await expect(preview.get_by_role("alert")).to_contain_text("没有目录写权限")
            assert not await page.evaluate("localMediaTest.removals")
            await page.evaluate("localMediaTest.mode = 'allow'")
            await preview.get_by_role("button", name="删除本地文件").click()
            await removal.get_by_role("button", name="删除", exact=True).click()
            await expect(video).to_be_visible()
            assert await page.evaluate("localMediaTest.removals") == ["Trips/beach.svg"]
            assert await page.evaluate("localMediaTest.revoked.includes(localMediaTest.created[1])")
            await page.keyboard.press("Escape")

            change = page.get_by_role("button", name="更换文件目录")
            await page.evaluate("localMediaTest.mode = 'failed'")
            await change.click()
            await expect(page.get_by_role("alert")).to_contain_text("读取目录失败")
            assert await page.evaluate("localMediaTest.revoked.includes(localMediaTest.created[3])")
            await expect(page.get_by_role("button", name="预览 clip.webm")).to_be_visible()
            await page.evaluate("localMediaTest.mode = 'denied'")
            await change.click()
            await expect(page.get_by_role("alert")).to_contain_text("未授予目录读写权限")
            await page.evaluate("localMediaTest.mode = 'allow'")
            await change.click()
            await page.get_by_role("button", name=re.compile(r"^全部文件")).click()
            await expect(page.get_by_role("heading", name="3 个文件")).to_be_visible()
            assert await page.evaluate("localMediaTest.created.slice(0, 4).every(url => localMediaTest.revoked.includes(url))")

            sidebar = page.get_by_role("complementary", name="文件筛选")
            await page.locator("main").first.get_by_role("button", name="收起侧栏").click()
            await expect(sidebar).to_have_count(0)
            await page.locator("main").first.get_by_role("button", name="展开侧栏").click()
            await expect(sidebar).to_be_visible()
            assert not legacy and not domain, (legacy, domain)

            denied = await browser.new_page(viewport={"width": 390, "height": 780})
            denied_legacy, denied_api = await intercept(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_legacy and not denied_api and not await denied.evaluate("localMediaTest.picks")
        finally:
            await browser.close()
    print("React image browser passed permission, URL, directory, gallery, preview, deletion and cleanup checks")


if __name__ == "__main__":
    asyncio.run(main())
