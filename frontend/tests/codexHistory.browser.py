"""Verify the Codex history React route with synthetic devices and sessions."""

import asyncio
import re
import sys
from urllib.parse import parse_qs, quote, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PAGE_PATH = "/cluster/codex"
KEY = "cluster.codex"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
DEVICE_API = re.compile(r"/api/device-entries/([^/]+)/codex/(.*)")
PANELS_ASSET = re.compile(r"/mountHistoryPanels(?:-[^.]+)?\.(?:ts|js)(?:\?|$)")
IMAGE = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
ROOT = {"alpha": "C:/alpha/.codex", "beta": "D:/beta/.codex"}
SHARED = "same-thread"


def thread(identity, title, rank):
    return dict(id=identity, title=title, preview=f"{title} 摘要", archived=False, project_label="项目",
                updated_at=1700000000 + rank)


class Fixture:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.calls = []
        self.desktop = []
        self.devices_read = 0
        self.workload_ready = asyncio.Event()
        self.slow_overview_started = asyncio.Event()
        self.slow_overview_ready = asyncio.Event()
        self.by_entry = {
            "alpha": [thread(SHARED, "甲设备同名会话", 300), *
                      [thread(f"alpha-{n}", f"甲设备会话 {n:03d}", 200 - n) for n in range(1, 102)]],
            "beta": [thread(SHARED, "乙设备同名会话", 250), thread("beta-older", "乙设备较早会话", 1)],
        }

    async def attach(self, page):
        await page.add_init_script("localStorage.setItem('token', 'codex-history-fixture')")
        await page.route(API, self.serve)
        await page.route_web_socket(API, lambda _: None)

    async def serve(self, route):
        url = urlsplit(route.request.url)
        path = url.path
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": 49, "username": "history-reader", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "history-fixture", "user_id": 49})
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "history-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 49, "is_superuser": False},
                "effective_keys": [KEY] if self.allowed else [],
                "flat_items": {KEY: {"visible": self.allowed, "effective_value": self.allowed}},
            })
        if path == "/api/devices/":
            self.devices_read += 1
            return await route.fulfill(json=[
                {"id": "alpha", "device_id": "machine-a", "name": "甲设备", "mode": "local"},
                {"id": "beta", "device_id": "machine-b", "name": "乙设备", "mode": "remote"},
                {"id": "offline", "device_id": "machine-offline", "name": "断线设备", "mode": "remote"},
            ])
        if path.startswith("/api/codex/desktop/"):
            self.desktop.append(path)
            return await route.fulfill(status=403, json={})
        if path in {"/api/notes/category-palette", "/api/notes/query"}:
            return await route.fulfill(json={"items": [], "nodes": []})
        match = DEVICE_API.fullmatch(path)
        if not match:
            return await route.fulfill(status=404, json={})
        entry, endpoint = match.groups()
        query = {key: values[0] for key, values in parse_qs(url.query).items()}
        self.calls.append((entry, endpoint, query))
        assert route.request.headers["authorization"] == "Bearer codex-history-fixture"
        if entry == "offline":
            return await route.fulfill(status=503, json={"detail": "离线测试"})
        root = query.get("root_dir", ROOT[entry])
        if endpoint == "overview":
            if root == "C:/slow/.codex":
                self.slow_overview_started.set()
                await self.slow_overview_ready.wait()
            offset = int(query.get("thread_offset", 0))
            limit = int(query.get("thread_limit", 100))
            threads = self.by_entry[entry]
            return await self.fulfill(route, {
                "root_dir": root, "total_threads": len(threads), "groups": [{"threads": threads[offset:offset + limit]}],
            })
        if endpoint == "workload":
            await self.workload_ready.wait()
            return await self.fulfill(route, {
                "root_dir": root, "total_threads": 1, "total_turns": 1, "skipped_threads": 0,
                "max_concurrency": 1, "time_range_start": 1700000000, "time_range_end": 1700000060,
                "turns": [{"id": "one", "start_at": 1700000000, "end_at": 1700000060, "duration_seconds": 60,
                           "completed": True, "project_label": "项目"}], "segments": [],
            })
        if endpoint.endswith("/images"):
            return await route.fulfill(json={"images": [{"index": 0, "type": "input_image", "image_url": IMAGE}]})
        if endpoint.startswith("threads/"):
            identity = endpoint.removeprefix("threads/")
            row = next(item for item in self.by_entry[entry] if item["id"] == identity)
            text = {"alpha": "甲会话正文", "beta": "乙会话正文"}[entry]
            if entry == "beta" and identity == SHARED:
                text += "\n<image></image>"
            return await route.fulfill(json={
                "root_dir": root, "thread": {**row, "group_key": "g1", "group_label": "项目"},
                "messages": [{"seq": 0, "role": "user", "text": text}],
            })
        return await route.fulfill(status=404, json={})

    async def fulfill(self, route, response):
        try:
            await route.fulfill(json=response)
        except Error as exc:
            # Switching device can cancel requests still held by this fixture.
            if "closed" not in str(exc).lower() and "Invalid InterceptionId" not in str(exc):
                raise


async def verify_history(browser):
    page = await browser.new_page()
    fixture = Fixture()
    await fixture.attach(page)
    panels_ready = asyncio.Event()

    async def pause_panels(route):
        await panels_ready.wait()
        await route.continue_()

    await page.route(PANELS_ASSET, pause_panels)
    await page.goto(BASE + PAGE_PATH, wait_until="commit")
    device = page.get_by_label("设备", exact=True)
    root = page.get_by_label("Codex 根目录", exact=True)
    listing = page.get_by_role("article", name="会话", exact=True)
    await expect(device).to_have_value("__all__", timeout=20000)
    await expect(root).to_be_disabled()
    await expect(listing.get_by_text("第 1/2 页 · 104 条")).to_be_visible()
    await expect(page.get_by_role("alert").filter(has_text="断线设备")).to_contain_text("已显示其余设备")
    await expect(listing.locator(".codex-thread-item")).to_have_count(100)
    await expect(page.locator(".codex-pane-detail")).to_have_count(0)
    assert not fixture.workload_ready.is_set()
    assert all("root_dir" not in query for _, endpoint, query in fixture.calls if endpoint == "overview")
    panels_ready.set()
    await expect(page.locator(".codex-message-text")).to_have_text("甲会话正文")
    await listing.get_by_role("button", name=re.compile("乙设备同名会话")).click()
    await expect(page.locator(".codex-message-text")).to_have_text("乙会话正文")
    await expect(page.get_by_alt_text("用户图片 1")).to_be_visible()
    assert any(entry == "beta" and endpoint == f"threads/{SHARED}/messages/0/images" and query["root_dir"] == ROOT["beta"]
               for entry, endpoint, query in fixture.calls)
    fixture.workload_ready.set()
    await expect(page.locator(".codex-workload-chart")).to_be_visible()

    await listing.get_by_role("button", name="下一页").click()
    await expect(listing.get_by_text("第 2/2 页 · 104 条")).to_be_visible()
    await expect(listing.locator(".codex-thread-item")).to_have_count(4)
    assert {entry for entry, endpoint, query in fixture.calls if endpoint == "overview" and query.get("thread_limit") == "200"} == {
        "alpha", "beta", "offline",
    }

    await device.select_option("alpha")
    await expect(listing.get_by_text("第 1/2 页 · 102 条")).to_be_visible()
    await expect(root).to_have_value(ROOT["alpha"])
    await listing.get_by_role("button", name="下一页").click()
    await expect(listing.locator(".codex-thread-item")).to_have_count(2)
    assert ("alpha", "overview", {"thread_offset": "100", "thread_limit": "100"}) in fixture.calls
    await root.fill("C:/slow/.codex")
    await root.press("Enter")
    await asyncio.wait_for(fixture.slow_overview_started.wait(), 8)
    await device.select_option("beta")
    await expect(listing.get_by_text("第 1/1 页 · 2 条")).to_be_visible()
    fixture.slow_overview_ready.set()
    await expect(listing.get_by_role("button", name=re.compile("乙设备同名会话"))).to_be_visible()
    await expect(listing.get_by_role("button", name=re.compile("甲设备同名会话"))).to_have_count(0)
    await expect(root).to_have_value(ROOT["beta"])
    await expect(page.get_by_role("button", name="打开 Codex 工作台")).to_have_count(0)
    assert not fixture.desktop
    await page.close()


async def verify_deep_link_and_denial(browser):
    custom = "D:/an old installation/.codex"
    address = BASE + PAGE_PATH + f"?entryId=beta&rootDir={quote(custom)}"
    page = await browser.new_page()
    fixture = Fixture()
    fixture.workload_ready.set()
    await fixture.attach(page)
    await page.goto(address, wait_until="commit")
    await expect(page.get_by_label("Codex 根目录", exact=True)).to_have_value(custom, timeout=20000)
    await expect(page.locator(".codex-message-text")).to_have_text("乙会话正文")
    assert {entry for entry, _, _ in fixture.calls} == {"beta"}
    assert all(query.get("root_dir") == custom for _, _, query in fixture.calls)
    await page.close()

    denied = await browser.new_page()
    fixture = Fixture(allowed=False)
    await fixture.attach(denied)
    await denied.goto(address, wait_until="commit")
    await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=20000)
    assert not fixture.calls and not fixture.desktop and not fixture.devices_read
    await denied.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_history(browser)
            await verify_deep_link_and_denial(browser)
        finally:
            await browser.close()
    print("Codex history device scope, pagination, stale requests, lazy panels and denied access passed")


if __name__ == "__main__":
    asyncio.run(main())
