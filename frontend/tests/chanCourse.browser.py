"""Verify the React clip toolbar and the real legacy file browser with synthetic media."""

import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/cluster/view-chan-course"
KEY = "cluster.view-chan-course"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
ROOT = "D:/data/m2311禅课合辑"
ENTRY = "/api/device-entries/course-entry/files"


def video(identity, title):
    return dict(id=identity, name=title, path=title, absolute_path=f"{ROOT}/{title}",
                relative_path=title, folder_path=ROOT, size=1881, modified_at=1000,
                width=1920, height=1080, duration_ms=120000, kind="video", mime_type="video/mp4")


async def attach(page, allowed):
    requests, random_scans = [], []
    responses = [video(1, "第一段.mp4"), video(2, "第二段.mp4")]
    await page.add_init_script("localStorage.setItem('token', 'course-fixture')")
    # Replace only the detached metadata probe. The shared player still receives
    # the original file URL and clip fragment for verification.
    await page.add_init_script("""{
        const load = HTMLMediaElement.prototype.load
        HTMLMediaElement.prototype.load = function () {
            if (this.isConnected || !this.muted || this.preload !== 'auto') return load.call(this)
            if (!this.getAttribute('src')) return
            Object.defineProperty(this, 'duration', {configurable:true, value:120})
            queueMicrotask(() => {
                this.dispatchEvent(new Event('loadedmetadata'))
                this.dispatchEvent(new Event('canplay'))
            })
        }
    }""")

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": 24, "username": "course-fixture", "is_superuser": False, "is_active": True})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "course-fixture", "user_id": 24})
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "course-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 24, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"visible": allowed, "effective_value": allowed}},
            })
        requests.append(path)
        if path == "/api/devices/":
            return await route.fulfill(json=[
                {"id": "course-entry", "device_id": "codepc_mf", "name": "禅课测试机", "mode": "remote"},
                {"id": "other-entry", "device_id": "other", "name": "无关设备", "mode": "remote"},
            ])
        if path == ENTRY + "/list_dir":
            selector = route.request.post_data_json["absolute_path"].replace("\\", "/")
            assert selector == ROOT
            return await route.fulfill(json={"absolute_path": ROOT, "current_path": ROOT, "items": []})
        if path in {ENTRY + "/media/list", ENTRY + "/media/list/tasks"}:
            payload = route.request.post_data_json
            assert payload["absolute_path"].replace("\\", "/") == ROOT
            if any(rule["field"] == "random" for rule in payload.get("sort_program", {}).get("rules", [])):
                assert payload["limit"] == 200
                random_scans.append(payload)
            listing = {"absolute_path": ROOT, "total_count": len(responses), "media": responses}
            if path.endswith("/tasks"):
                return await route.fulfill(json={"status": "completed", "result": listing})
            return await route.fulfill(json=listing)
        if path == ENTRY + "/stream-url":
            name = route.request.post_data_json["absolute_path"].replace("\\", "/").split("/")[-1]
            return await route.fulfill(json={"url": f"/fixture-media/{1 if name == '第一段.mp4' else 2}.mp4"})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    await page.route("**/fixture-media/*.mp4", lambda route: route.fulfill(status=204))
    return requests, random_scans


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(service_workers="block")
            requests, random_scans = await attach(page, True)
            await page.goto(BASE + PATH + "?entry_id=other-entry&path=Z%3A%2Foutside", wait_until="commit")
            random_button = page.get_by_role("button", name="随机新片段")
            await expect(random_button).to_be_enabled(timeout=30000)
            await expect(page).to_have_url(re.compile(r"entry_id=course-entry"))
            query = parse_qs(urlsplit(page.url).query)
            assert query["path"][0].replace("\\", "/") == ROOT
            assert all("/other-entry/" not in request for request in requests)
            await expect(page.get_by_role("button", name="再看此段")).to_be_disabled()

            await random_button.click()
            current = page.locator(".course-clip-current")
            await expect(current).to_contain_text("0:00-2:00", timeout=30000)
            first = await current.inner_text()
            await page.keyboard.press("Escape")
            await page.get_by_role("button", name="再看此段").click()
            await expect(current).to_have_text(first)
            assert len(random_scans) == 1
            await page.keyboard.press("Escape")
            await random_button.click()
            await expect(current).not_to_have_text(first)
            assert len(random_scans) == 2

            refused = await browser.new_page(service_workers="block")
            calls, _ = await attach(refused, False)
            await refused.goto(BASE + PATH, wait_until="commit")
            await expect(refused.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not calls, calls
        finally:
            await browser.close()
    print("Chan course fixed directory, random clips, replay, and access passed")


if __name__ == "__main__":
    asyncio.run(main())
