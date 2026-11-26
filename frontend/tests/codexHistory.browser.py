"""Verify the Codex history React route with synthetic devices and sessions."""

import asyncio
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from playwright.async_api import Error, async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PAGE_PATH = "/cluster/codex"
KEY = "cluster.codex"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
DEVICE_API = re.compile(r"/api/device-entries/([^/]+)/codex/(.*)")
WORKLOAD_ASSET = re.compile(r"/HistoryWorkload(?:-[^.]+)?\.(?:tsx|js)(?:\?|$)")
VUE_RUNTIME = re.compile(r"/(?:vue-runtime|vue-router|pinia|mountHistoryWorkload|HistoryWorkload\.vue)[-./]")
IMAGE = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
ROOT = {"alpha": "C:/alpha/.codex", "beta": "D:/beta/.codex"}
SHARED = "same-thread"


def thread(identity, title, rank):
    return dict(id=identity, title=title, preview=f"{title} 摘要", archived=False, project_label="项目",
                updated_at=1700000000 + rank)


class Fixture:
    def __init__(self, allowed=True, with_process=False, multiday=False):
        self.allowed = allowed
        self.with_process = with_process
        self.multiday = multiday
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
            turns = [{"id": "one", "thread_id": "one", "start_at": 1700000000, "end_at": 1700000060, "duration_seconds": 60,
                      "completed": True, "project_label": "项目"}]
            if self.multiday:
                turns.append({"id": "two", "thread_id": "two", "start_at": 1700086400, "end_at": 1700090000, "duration_seconds": 3600,
                              "completed": True, "project_label": "项目二"})
            return await self.fulfill(route, {
                "root_dir": root, "total_threads": len(turns), "total_turns": len(turns), "skipped_threads": 0,
                "max_concurrency": 1, "time_range_start": turns[0]["start_at"], "time_range_end": turns[-1]["end_at"],
                "turns": turns, "segments": [{"start_at": turn["start_at"], "end_at": turn["end_at"],
                    "duration_seconds": turn["duration_seconds"], "concurrency": 1} for turn in turns] if self.multiday else [],
            })
        if endpoint.endswith("/images"):
            return await route.fulfill(json={"images": [{"index": 0, "type": "input_image", "image_url": IMAGE}]})
        if endpoint.startswith("threads/"):
            identity = endpoint.removeprefix("threads/")
            row = next(item for item in self.by_entry[entry] if item["id"] == identity)
            text = {"alpha": "甲会话正文", "beta": "乙会话正文"}[entry]
            if entry == "beta" and identity == SHARED:
                text += "\n<image></image>"
            messages = [{"seq": 0, "role": "user", "text": text}]
            if self.with_process and entry == "beta" and identity == SHARED:
                messages.extend([
                    {"seq": 1, "role": "assistant", "phase": "commentary", "text": "处理记录\n" * 70 + "<image></image>"},
                    {"seq": 2, "role": "assistant", "phase": "final_answer", "text": "最终结果"},
                ])
            return await route.fulfill(json={
                "root_dir": root, "thread": {**row, "group_key": "g1", "group_label": "项目"},
                "messages": messages,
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
    page = await browser.new_page(viewport={"width": 1280, "height": 1080})
    fixture = Fixture(with_process=True)
    await fixture.attach(page)
    panels_ready = asyncio.Event()

    async def pause_panels(route):
        await panels_ready.wait()
        await route.continue_()

    await page.route(WORKLOAD_ASSET, pause_panels)
    await page.goto(BASE + PAGE_PATH, wait_until="commit")
    device = page.get_by_label("设备", exact=True)
    root = page.get_by_label("Codex 根目录", exact=True)
    listing = page.get_by_role("article", name="会话", exact=True)
    await expect(device).to_have_value("__all__", timeout=20000)
    await expect(root).to_be_disabled()
    await expect(listing.get_by_text("第 1/2 页 · 104 条")).to_be_visible()
    await expect(page.get_by_role("alert").filter(has_text="断线设备")).to_contain_text("已显示其余设备")
    await expect(listing.locator(".codex-thread-item")).to_have_count(100)
    await expect(page.locator(".codex-workload-panel")).to_have_count(0)
    assert not fixture.workload_ready.is_set()
    assert all("root_dir" not in query for _, endpoint, query in fixture.calls if endpoint == "overview")
    await expect(page.locator(".codex-message-text")).to_have_text("甲会话正文")
    await listing.get_by_role("button", name=re.compile("乙设备同名会话")).click()
    await expect(page.locator(".codex-message-text")).to_have_text("乙会话正文")
    await expect(page.get_by_alt_text("用户图片 1")).to_be_visible()
    assert any(entry == "beta" and endpoint == f"threads/{SHARED}/messages/0/images" and query["root_dir"] == ROOT["beta"]
               for entry, endpoint, query in fixture.calls)
    await page.locator(".codex-message-node-card").filter(has_text="最终结果").click()
    process_image = f"threads/{SHARED}/messages/1/images"
    assert not any(endpoint == process_image for _, endpoint, _ in fixture.calls)
    message_scroll = page.locator(".codex-message-scroll")
    await expect(message_scroll).to_have_css("--scroll-tail", "0px")
    await page.locator(".codex-message-process-summary").click()
    await expect(page.get_by_alt_text("助手图片 1")).to_be_visible()
    assert any(entry == "beta" and endpoint == process_image and query["root_dir"] == ROOT["beta"]
               for entry, endpoint, query in fixture.calls)
    await page.wait_for_function("""() => {
        const pane = document.querySelector('.codex-message-scroll');
        const tail = parseFloat(getComputedStyle(pane).getPropertyValue('--scroll-tail'));
        return pane.clientHeight > 0 && Math.abs(tail - .2 * pane.clientHeight) < 1;
    }""")
    await page.locator(".codex-message-process-summary").click()
    await expect(message_scroll).to_have_css("--scroll-tail", "0px")

    outline = page.locator(".codex-message-outline")
    before = (await outline.bounding_box())["height"]
    resizer = await page.get_by_role("button", name="拖拽调整节点摘要和完整内容高度").bounding_box()
    x, y = resizer["x"] + resizer["width"] / 2, resizer["y"] + 6
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x, y - 30)
    await page.mouse.up()
    after = (await outline.bounding_box())["height"]
    assert abs(after - before + 30) <= 1
    assert await page.evaluate("localStorage.getItem('codeyun:cluster:codex:message-outline-height:v1')") == str(round(after))
    panels_ready.set()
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


async def capture_detail(browser, phase):
    folder = Path(os.environ["TEMP"]) / "codeyun" / "codex-history-detail"
    folder.mkdir(parents=True, exist_ok=True)
    for width in (1280, 390):
        page = await browser.new_page(viewport={"width": width, "height": 1080 if width > 390 else 900}, reduced_motion="reduce")
        await page.clock.set_fixed_time(datetime(2026, 11, 27, tzinfo=timezone.utc))
        fixture = Fixture()
        await fixture.attach(page)
        await page.goto(BASE + PAGE_PATH + "?entryId=beta", wait_until="commit")
        await expect(page.locator(".codex-message-text")).to_have_text("乙会话正文", timeout=30000)
        await expect(page.get_by_alt_text("用户图片 1")).to_be_visible()
        fixture.workload_ready.set()
        await expect(page.locator(".codex-workload-chart")).to_be_visible()
        detail = page.locator(".codex-pane-detail")
        await detail.screenshot(path=folder / f"{phase}-{width}.png", animations="disabled")
        await page.close()


async def capture_workload(browser, phase):
    folder = Path(os.environ["TEMP"]) / "codeyun" / "codex-history-workload"
    folder.mkdir(parents=True, exist_ok=True)
    for width in (1280, 390):
        page = await browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        await page.clock.set_fixed_time(datetime(2026, 11, 27, tzinfo=timezone.utc))
        fixture = Fixture()
        fixture.workload_ready.set()
        await fixture.attach(page)
        await page.goto(BASE + PAGE_PATH + "?entryId=beta", wait_until="commit")
        await expect(page.locator(".codex-workload-chart")).to_be_visible(timeout=30000)
        await page.locator(".codex-workload-panel").screenshot(path=folder / f"{phase}-{width}.png", animations="disabled")
        await page.get_by_placeholder("开始日期", exact=True).click()
        await expect(page.locator(".codex-workload-date-popup, .el-date-range-picker").last).to_be_visible()
        await page.screenshot(path=folder / f"{phase}-dates-{width}.png", animations="disabled")
        await page.close()


async def verify_workload_filters(browser):
    page = await browser.new_page(viewport={"width": 1280, "height": 900}, timezone_id="Asia/Shanghai")
    fixture = Fixture(multiday=True)
    fixture.workload_ready.set()
    await fixture.attach(page)
    legacy = []
    page.on("request", lambda request: legacy.append(request.url) if VUE_RUNTIME.search(request.url) else None)
    await page.goto(BASE + PAGE_PATH + "?entryId=beta", wait_until="commit")
    panel = page.get_by_role("region", name="工作统计", exact=True)
    await expect(panel.locator(".codex-workload-chart")).to_be_visible(timeout=30000)
    start = panel.get_by_label("开始日期", exact=True)
    end = panel.get_by_label("结束日期", exact=True)
    await expect(start).to_have_value("2023-11-15")
    await expect(end).to_have_value("2023-11-16")
    primary = panel.locator(".codex-workload-stat").nth(0)
    thread_count = panel.locator(".codex-workload-stat").nth(2)
    await expect(primary).to_contain_text("1.02 小时")
    await expect(thread_count.locator("strong")).to_have_text("2")

    granularity = panel.get_by_role("combobox", name="颗粒度")
    metric = panel.get_by_role("combobox", name="统计指标")
    await granularity.select_option("week")
    await metric.select_option("turn_count")
    await expect(primary).to_contain_text("累计轮次")
    await expect(primary.locator("strong")).to_have_text("2 轮次")
    await granularity.select_option("month")
    await metric.select_option("concurrency")
    await expect(primary).to_contain_text("峰值并发和")
    await expect(panel.locator(".codex-workload-bar-slice").first).to_be_visible()
    await granularity.select_option("detail")
    await expect(metric).to_have_value("concurrency")
    await expect(panel.locator(".codex-workload-chart")).to_be_visible()
    await granularity.select_option("day")
    await metric.select_option("duration")

    await start.click()
    calendar = page.get_by_role("dialog", name="统计日期范围")
    await expect(calendar).to_be_visible()
    await expect(calendar.locator(".codex-workload-calendar")).to_have_count(2)
    await expect(calendar.get_by_role("button", name="2023-11-14", exact=True).first).to_be_disabled()
    day = calendar.get_by_role("button", name="2023-11-16", exact=True).first
    await day.click()
    await day.click()
    await expect(calendar).to_be_hidden()
    await expect(start).to_have_value("2023-11-16")
    await expect(end).to_have_value("2023-11-16")
    await expect(primary).to_contain_text("1 小时")
    await expect(thread_count.locator("strong")).to_have_text("1")
    await start.fill("2023-11-15")
    await start.press("Enter")
    await expect(thread_count.locator("strong")).to_have_text("2")
    await panel.get_by_role("button", name="清空日期范围").click()
    await expect(start).to_have_value("")
    await expect(thread_count.locator("strong")).to_have_text("2")

    await page.set_viewport_size({"width": 390, "height": 900})
    await start.click()
    await expect(calendar).to_be_visible()
    box = await calendar.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    await page.keyboard.press("Escape")
    await expect(calendar).to_be_hidden()
    assert len([call for call in fixture.calls if call[1] == "workload"]) == 1
    assert not legacy, legacy
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            if phase := os.environ.get("CODEX_HISTORY_DETAIL_CAPTURE"):
                await capture_detail(browser, phase)
                if os.environ.get("CODEX_HISTORY_CAPTURE_ONLY"):
                    return
            if phase := os.environ.get("CODEX_HISTORY_WORKLOAD_CAPTURE"):
                await capture_workload(browser, phase)
                if os.environ.get("CODEX_HISTORY_CAPTURE_ONLY"):
                    return
            await verify_history(browser)
            await verify_deep_link_and_denial(browser)
            await verify_workload_filters(browser)
        finally:
            await browser.close()
    print("Codex history devices, permissions, message detail and workload filters passed")


if __name__ == "__main__":
    asyncio.run(main())
