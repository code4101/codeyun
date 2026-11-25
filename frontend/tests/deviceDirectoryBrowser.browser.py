"""Exercise the React directory panel with isolated API responses."""

import asyncio
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
MEDIA_CHUNK = re.compile(r"/mountFileMedia(?:-[^.]+)?\.(?:ts|js)(?:\?|$)")
COURSE_ROOT = "D:/data/m2311禅课合辑"


def row(path, name, is_dir=False):
    return dict(path=f"{path}/{name}", name=name, is_dir=is_dir, size=None if is_dir else 12, modified_at=1000)


async def mock_api(page, key, allowed=True):
    calls = []
    course = key == "cluster.view-chan-course"
    await page.add_init_script("localStorage.setItem('token', 'device-directory-fixture')")

    async def serve(route):
        url = urlsplit(route.request.url)
        path = url.path
        user = {"id": 64, "username": "file-fixture", "is_superuser": False, "is_active": True}
        if path == "/api/auth/me":
            return await route.fulfill(json=user)
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "file-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 64, "is_superuser": False},
                "effective_keys": [key] if allowed else [],
                "flat_items": {key: {"visible": allowed, "effective_value": allowed}},
            })
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "file-fixture", "user_id": 64})

        data = (route.request.post_data_json or {}) if route.request.method == "POST" else parse_qs(url.query)
        calls.append((path, data))
        if path == "/api/devices/":
            return await route.fulfill(json=[
                {"id": "alpha", "device_id": "codepc_mf", "name": "测试本机", "mode": "local"},
                {"id": "beta", "device_id": "other-device", "name": "测试远程", "mode": "remote"},
            ])
        if path.endswith("/files/list_dir"):
            current = data["absolute_path"].replace("\\", "/")
            if course:
                assert path.startswith("/api/device-entries/alpha/") and current == COURSE_ROOT
                contents = [row(COURSE_ROOT, "在根内", True), row("D:/other", "越界目录", True)]
            elif current == "__device_root__":
                contents = [dict(row("C:", "资料", True), path="C:/资料")]
            elif current == "C:/资料":
                contents = [row(current, f"目录-{i:02}", True) for i in range(1, 23)]
                contents += [row(current, "readme.txt"), row(current, "format.unknownformat")]
            else:
                contents = []
            return await route.fulfill(json={"absolute_path": current, "current_path": current, "items": contents})
        if path.endswith(("/files/media/list", "/files/media/list/tasks")):
            listing = {"absolute_path": data["absolute_path"], "total_count": 0, "media": []}
            return await route.fulfill(json={"status": "completed", "result": listing} if path.endswith("/tasks") else listing)
        if path.endswith("/files/content"):
            assert route.request.method == "GET" and data["absolute_path"] == ["C:/资料/readme.txt"]
            return await route.fulfill(body="fixture text", content_type="text/plain;charset=utf-8")
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return calls


async def verify_browser(browser):
    page = await browser.new_page(service_workers="block")
    calls = await mock_api(page, "cluster.files")
    gallery_requested = asyncio.Event()
    gallery_ready = asyncio.Event()

    async def hold_gallery(route):
        gallery_requested.set()
        await gallery_ready.wait()
        await route.continue_()

    await page.route(MEDIA_CHUNK, hold_gallery)
    await page.goto(BASE + "/cluster/images?entry_id=alpha&keep=1#files", wait_until="commit")
    panel = page.get_by_role("region", name="设备目录")
    directory = panel.get_by_role("searchbox", name="目录路径")
    device = panel.get_by_role("combobox", name="设备", exact=True)
    await expect(device).to_have_value("alpha", timeout=30000)
    await expect(page).to_have_url(re.compile(r"/cluster/files\?entry_id=alpha"))
    await expect(directory).to_have_value("设备根目录")
    assert not gallery_requested.is_set()
    assert not any("/files/media/list" in endpoint for endpoint, _ in calls)
    await panel.get_by_role("button", name="资料", exact=True).click()
    await expect(directory).to_have_value("C:/资料")
    await expect(panel.get_by_role("button", name="目录-01")).to_be_visible()
    assert parse_qs(urlsplit(page.url).query)["keep"] == ["1"] and urlsplit(page.url).fragment == "files"
    await asyncio.wait_for(gallery_requested.wait(), timeout=10)
    gallery_ready.set()
    await panel.get_by_role("button", name="下一页").click()
    await expect(panel.get_by_role("button", name="目录-21")).to_be_visible()
    await expect(panel.get_by_role("button", name="目录-01")).to_have_count(0)

    report = panel.get_by_role("button", name="预览 readme.txt")
    async with page.expect_response(lambda response: "/files/content?" in response.url):
        await report.click()
    await expect(page.get_by_role("dialog", name="readme.txt")).to_be_visible()
    await page.keyboard.press("Escape")
    await panel.get_by_role("button", name="预览 format.unknownformat").click()
    await expect(page.get_by_role("dialog", name="format.unknownformat")).to_contain_text("这个格式暂未接入预览")
    await page.keyboard.press("Escape")
    assert sum(endpoint.endswith("/files/content") for endpoint, _ in calls) == 1

    scan_limit = panel.get_by_label("预加载上限")
    async with page.expect_response(lambda r: "/files/media/list" in r.url and r.request.method == "POST"
                                    and r.request.post_data_json.get("scan_limit") == 2500):
        await scan_limit.fill("2500")
        await scan_limit.press("Enter")
    await expect(scan_limit).to_have_value("2500")
    await panel.get_by_role("switch", name="是否递归检索").click()
    await expect(panel.get_by_role("switch")).to_be_checked()
    await expect(page).to_have_url(re.compile(r"recursive=1"))

    await panel.get_by_role("button", name="目录-21").click()
    await expect(directory).to_have_value("C:/资料/目录-21")
    await panel.get_by_role("button", name="上一级").click()
    await expect(directory).to_have_value("C:/资料")
    await directory.fill("C:/其他资料")
    await directory.press("Enter")
    await expect(panel.get_by_text("当前目录下没有子目录")).to_be_visible()
    await expect(page).to_have_url(re.compile(r"%E5%85%B6%E4%BB%96%E8%B5%84%E6%96%99"))
    async with page.expect_response(lambda r: "/beta/files/list_dir" in r.url):
        await device.select_option("beta")
    await expect(page).to_have_url(re.compile(r"entry_id=beta"))
    await expect(directory).to_have_value("设备根目录")
    assert any("/beta/files/list_dir" in endpoint for endpoint, _ in calls)
    await page.go_back()
    await expect(device).to_have_value("alpha")
    await expect(directory).to_have_value("C:/其他资料")
    await page.close()


async def verify_course_and_denial(browser):
    page = await browser.new_page(service_workers="block")
    calls = await mock_api(page, "cluster.view-chan-course")
    await page.goto(BASE + "/cluster/view-chan-course?entry_id=beta&path=Z%3A%2Foutside", wait_until="commit")
    panel = page.get_by_role("region", name="设备目录")
    device = panel.get_by_role("combobox", name="设备（固定）")
    await expect(device).to_be_disabled(timeout=30000)
    await expect(device).to_have_value("alpha")
    await expect(panel.get_by_role("button", name="上一级")).to_be_disabled()
    await expect(panel.get_by_role("button", name="在根内")).to_be_visible()
    await expect(panel.get_by_role("button", name="越界目录")).to_have_count(0)
    assert all("/beta/files/" not in endpoint for endpoint, _ in calls)
    await page.close()

    page = await browser.new_page(service_workers="block")
    calls = await mock_api(page, "cluster.files", allowed=False)
    await page.goto(BASE + "/cluster/files", wait_until="commit")
    await expect(page.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
    assert not any(endpoint.startswith(("/api/devices", "/api/device-entries")) for endpoint, _ in calls), calls
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_browser(browser)
            await verify_course_and_denial(browser)
        finally:
            await browser.close()
    print("React directory mode, paging, preview, device switch, fixed roots and access passed")


if __name__ == "__main__":
    asyncio.run(main())
