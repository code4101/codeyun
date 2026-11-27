"""Exercise both Labelme browse entries with synthetic devices and annotation files."""

import asyncio
import json
import re
import sys
from contextlib import suppress
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.async_api import Error, async_playwright, expect

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
ROOT = r"C:\home\chenkunze\data\m2508凡修\mainwin"
OTHER = r"D:\other"
ANNOTATION = json.dumps({
    "imageWidth": 120, "imageHeight": 90,
    "shapes": [{"label": "测试标注", "shape_type": "rectangle", "points": [[10, 10], [70, 60]]}],
})
IMAGE = ('<svg xmlns="http://www.w3.org/2000/svg" width="120" height="90">'
         '<rect width="120" height="90" fill="#b5d1e8"/></svg>')


def media(path):
    return [{
        "id": i, "name": f"图像-{i:02}.jpg", "relative_path": f"图像-{i:02}.jpg",
        "absolute_path": f"{path}\\图像-{i:02}.jpg", "size": 256, "modified_at": 1,
    } for i in range(1, 16)]


async def attach(page, allowed=True, annotation=ANNOTATION):
    calls = []
    await page.add_init_script("localStorage.setItem('token', 'labelme-fixture')")

    async def handle(route):
        request = route.request
        url = urlsplit(request.url)
        if url.path == "/api/access/context":
            keys = ["cluster.labelme", "fanxiu.labelme"]
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 44, "is_superuser": False},
                "effective_keys": keys if allowed else [],
                "flat_items": {key: {"effective_value": allowed, "visible": allowed} for key in keys},
            })
        if url.path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "fixture", "user_id": 44})
        if url.path == "/api/auth/me":
            return await route.fulfill(json={"id": 44, "username": "labelme-fixture", "is_superuser": False})
        if url.path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if url.path == "/api/devices/":
            calls.append((url.path, {}))
            return await route.fulfill(json=[
                {"id": "local-entry", "mode": "local", "device_id": "codepc_mf", "name": "本机"},
                {"id": "other-entry", "mode": "remote", "device_id": "other", "name": "远端"},
            ])
        if url.path.startswith("/api/device-entries/"):
            payload = request.post_data_json if request.method == "POST" else {
                key: value[0] for key, value in parse_qs(url.query).items()
            }
            calls.append((url.path, payload))
            assert request.headers.get("authorization") == "Bearer labelme-fixture"
            path = payload.get("absolute_path", "")
            if url.path.endswith("/files/list_dir"):
                if path == "__device_root__":
                    return await route.fulfill(json={"absolute_path": path, "items": [
                        {"path": OTHER, "name": "远程目录", "is_dir": True},
                    ]})
                entries = [{"path": f"{path}\\目录-{i:02}", "name": f"目录-{i:02}", "is_dir": True} for i in range(1, 25)]
                entries.append({"path": OTHER, "name": "固定根之外", "is_dir": True})
                return await route.fulfill(json={"absolute_path": path, "items": entries})
            if url.path.endswith("/files/media/list"):
                return await route.fulfill(json={"media": media(path)})
            if url.path.endswith("/files/media/list/tasks"):
                return await route.fulfill(json={"task_id": "completed", "status": "completed", "result": {"media": media(path)}})
            if url.path.endswith("/files/content"):
                return await route.fulfill(body=IMAGE, content_type="image/svg+xml")
            if url.path.endswith("/files/text"):
                return await route.fulfill(json={"ok": True, "text": annotation})
            if url.path.endswith("/files/ocr"):
                return await route.fulfill(json={"ok": True, "absolute_path": path, "document": {
                    "imageWidth": 120, "imageHeight": 90, "shapes": [
                        {"label": "OCR 样例", "shape_type": "polygon", "points": [[20, 15], [40, 15], [35, 45]]},
                    ],
                }})
            if url.path.endswith("/files/labelme/rename"):
                if not payload["overwrite"]:
                    return await route.fulfill(status=409, json={"detail": {"target_relative_path": payload["target_relative_path"]}})
                return await route.fulfill(json={"ok": True, "overwritten": True,
                                                "target_image_absolute_path": OTHER + r"\图像-02.jpg"})
        return await route.fulfill(status=404, json={})

    await page.route(API, handle)
    await page.route_web_socket(API, lambda _: None)
    return calls


async def check_editor(browser):
    page = await browser.new_page(viewport={"width": 1440, "height": 900})
    source = json.loads(ANNOTATION)
    unsupported = {"label": "原样保留", "shape_type": "point", "points": [[15, 15]], "group_id": 12}
    source["shapes"].append(unsupported)
    calls = await attach(page, annotation=json.dumps(source))
    legacy = []
    page.on("request", lambda request: legacy.append(request.url)
            if urlsplit(request.url).path.endswith((".js", ".mjs"))
            and re.search(r"/(?:vue(?:-runtime|-router)?|pinia|element-plus)(?:[./_-])", request.url) else None)
    await page.goto(BASE + "/cluster/labelme?" + urlencode({"entry_id": "other-entry", "path": OTHER}))
    label = page.get_by_placeholder("输入标签")
    await expect(label).to_have_value("测试标注", timeout=25000)
    zoom = page.get_by_role("slider", name="缩放比例")
    await expect(zoom).to_have_value("400")
    await zoom.press("ArrowLeft")
    await expect(zoom).to_have_value("390")
    await page.get_by_role("button", name="适应", exact=True).click()
    await expect(zoom).to_have_value("400")
    stage = page.locator(".annotation-stage")
    await stage.click(position={"x": 340, "y": 180}, button="right")
    await page.get_by_role("button", name="新建矩形", exact=True).click()
    await expect(page.locator(".annotation-shape--rectangle")).to_have_count(2)
    await page.get_by_role("button", name="删除选中", exact=True).click()
    await expect(page.locator(".annotation-shape--rectangle")).to_have_count(1)
    point_x = page.get_by_role("spinbutton", name="点 1 X")
    await point_x.fill("18")
    await point_x.press("Enter")
    await expect(page.locator(".annotation-shape--rectangle")).to_have_attribute("x", "18")
    await label.fill("写入 Labelme")
    await page.get_by_role("button", name="添加自定义属性").click()
    await page.get_by_placeholder("属性名").fill("category")
    await page.get_by_placeholder("属性值").fill("fixture")
    async with page.expect_request(lambda request: request.method == "POST" and request.url.endswith("/files/text")) as request:
        await label.press("Control+s")
    data = (await request.value).post_data_json
    assert data["absolute_path"] == OTHER + r"\图像-01.json"
    saved = json.loads(data["text"])
    assert saved["shapes"][0]["points"][0] == [18, 10]
    assert json.loads(saved["shapes"][0]["label"]) == {"text": "写入 Labelme", "category": "fixture"}
    assert saved["shapes"][1] == unsupported
    await expect(page.get_by_text("已同步", exact=True)).to_be_visible()
    await page.get_by_role("button", name="OCR", exact=True).click()
    await expect(label).to_have_value("OCR 样例")
    await label.fill("OCR 临时标注")
    await expect(page.get_by_role("button", name="保存", exact=True)).to_have_count(0)
    await label.press("Control+s")
    await page.get_by_role("button", name="真实标注", exact=True).click()
    await expect(label).to_have_value("写入 Labelme")
    assert sum("text" in payload for path, payload in calls if path.endswith("/files/text")) == 1

    await page.get_by_role("button", name="重命名", exact=True).click()
    rename = page.get_by_role("dialog", name="重命名图片与标注")
    await rename.get_by_role("textbox", name="目标路径").fill("图像-02.jpg")
    await rename.get_by_role("button", name="重命名").click()
    overwrite = page.get_by_role("dialog", name="确认覆盖")
    await overwrite.get_by_role("button", name="取消").click()
    await expect(overwrite).to_have_count(0)
    assert [payload["overwrite"] for path, payload in calls if path.endswith("/files/labelme/rename")] == [False]
    await expect(page.locator(".stage-image")).to_have_attribute("alt", "图像-01.jpg")

    await page.get_by_role("button", name="重命名", exact=True).click()
    await rename.get_by_role("textbox", name="目标路径").fill("图像-02.jpg")
    await rename.get_by_role("button", name="重命名").click()
    await overwrite.get_by_role("button", name="覆盖", exact=True).click()
    await expect(page.locator(".stage-image")).to_have_attribute("alt", "图像-02.jpg")
    attempts = [payload for path, payload in calls if path.endswith("/files/labelme/rename")]
    assert [item["overwrite"] for item in attempts] == [False, False, True]
    assert all(item["base_absolute_path"] == OTHER and item["target_relative_path"] == "图像-02.jpg" for item in attempts)
    assert not legacy, legacy
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            calls = await attach(page)
            await page.goto(f"{BASE}/fanxiu/labelme?" + urlencode({"entry_id": "other-entry", "path": OTHER}))
            directory = page.get_by_role("region", name="设备目录")
            images = page.get_by_role("region", name="图片列表")
            entry = directory.get_by_role("combobox", name="设备（固定）")
            await expect(entry).to_be_disabled(timeout=30000)
            await expect(entry).to_have_value("local-entry")
            await expect(directory.get_by_label("目录路径")).to_have_value(ROOT)
            await expect(directory.get_by_role("button", name="固定根之外")).to_have_count(0)
            await expect(directory.get_by_role("button", name="上一级")).to_be_disabled()

            await directory.get_by_role("button", name="下一页").click()
            subdirectory = directory.get_by_role("button", name="目录-21")
            await expect(subdirectory).to_be_visible()
            await expect(directory.get_by_role("button", name="固定根之外")).to_have_count(0)
            await subdirectory.click()
            await expect(directory.get_by_label("目录路径")).to_have_value(ROOT + r"\目录-21")
            await directory.get_by_role("button", name="上一级").click()
            await expect(directory.get_by_label("目录路径")).to_have_value(ROOT)
            await images.get_by_role("button", name="下一页").click()
            await images.get_by_role("button", name="图像-14.jpg").click()
            await expect(page.locator(".stage-image")).to_have_attribute("alt", "图像-14.jpg")

            await page.locator(".annotation-shape--rectangle").dispatch_event("click")
            await page.get_by_placeholder("输入标签").fill("本地待保存内容")
            await expect(page.get_by_text("未保存", exact=True)).to_be_visible()
            page.once("dialog", lambda dialog: dialog.dismiss())
            await images.get_by_role("button", name="图像-15.jpg").click()
            await expect(page.locator(".stage-image")).to_have_attribute("alt", "图像-14.jpg")
            await expect(page.get_by_placeholder("输入标签")).to_have_value("本地待保存内容")

            search = page.get_by_role("searchbox", name="搜索")
            await search.fill("图像-15")
            await expect(images.get_by_role("button", name="图像-15.jpg")).to_be_visible()
            await expect(images.get_by_role("button", name="图像-14.jpg")).to_have_count(0)
            path_input = directory.get_by_label("目录路径")
            for outside in (OTHER, ROOT + r"\..\outside"):
                await path_input.fill(outside)
                await path_input.press("Enter")
                await expect(path_input).to_have_value(ROOT)
            assert all("/other-entry/" not in path for path, _ in calls), calls
            assert all(str(body.get("absolute_path", ROOT)).startswith(ROOT) for _, body in calls), calls
            image_url = page.url
            page.once("dialog", lambda dialog: dialog.dismiss())
            await page.go_back()
            await expect(page).to_have_url(image_url)
            await expect(page.get_by_placeholder("输入标签")).to_have_value("本地待保存内容")
            await expect(page.locator(".stage-image")).to_have_attribute("alt", "图像-14.jpg")
            await page.close()
            print("Fixed device/root, directory paging, image selection, search and unsaved edits on back passed", flush=True)

            generic = await browser.new_page()
            calls = await attach(generic)
            await generic.goto(f"{BASE}/tools/labelme-lite?" + urlencode({"entry_id": "other-entry", "path": OTHER}))
            directory = generic.get_by_role("region", name="设备目录")
            await expect(directory.get_by_role("combobox", name="设备", exact=True)).to_be_enabled()
            await expect(directory.get_by_label("目录路径")).to_have_value(OTHER)
            await expect(generic.locator(".stage-image")).to_have_attribute("alt", "图像-01.jpg")
            limit = directory.get_by_label("加载上限")
            await limit.fill("1300")
            await limit.press("Enter")
            await expect(limit).to_have_value("1300")
            async with generic.expect_request(
                lambda request: "/files/media/list" in request.url and request.method == "POST"
                and request.post_data_json.get("recursive"),
            ) as changed:
                await directory.get_by_role("switch").click()
            await expect(directory.get_by_role("switch")).to_have_attribute("aria-checked", "true")
            assert (await changed.value).post_data_json["scan_limit"] == 1300, calls
            await generic.close()

            lazy = await browser.new_page()
            calls = await attach(lazy)
            editor_requested = asyncio.Event()
            release_editor = asyncio.Event()

            async def block_editor(route):
                editor_requested.set()
                await release_editor.wait()
                await route.continue_()

            await lazy.route(re.compile(r"/mountLabelmeEditor(?:-[^./]+)?\.(?:tsx|js)(?:\?|$)"), block_editor)
            await lazy.goto(f"{BASE}/tools/labelme-lite?device=other&path=__device_root__&extra=history#anchor")
            directory = lazy.get_by_role("region", name="设备目录")
            await expect(directory.get_by_role("button", name="远程目录")).to_be_visible()
            assert not editor_requested.is_set()
            assert not any("/files/media/" in path or path.endswith("/files/content") for path, _ in calls), calls
            await directory.get_by_role("button", name="远程目录").click()
            await expect(lazy.get_by_role("button", name="图像-01.jpg")).to_be_visible()
            await asyncio.wait_for(editor_requested.wait(), timeout=20)
            await expect(lazy.get_by_text("正在加载标注编辑器…")).to_be_visible()
            assert not any(path.endswith("/files/content") for path, _ in calls), calls
            release_editor.set()
            await expect(lazy.locator(".stage-image")).to_have_attribute("alt", "图像-01.jpg")
            assert parse_qs(urlsplit(lazy.url).query)["extra"] == ["history"]
            assert urlsplit(lazy.url).fragment == "anchor"
            deep_link = urlencode({"device": "other", "image_path": OTHER + r"\图像-13.jpg", "extra": "历史"})
            await lazy.goto(f"{BASE}/tools/labelme-lite?{deep_link}#legacy")
            await expect(lazy.locator(".stage-image")).to_have_attribute("alt", "图像-13.jpg")
            assert urlsplit(lazy.url).fragment == "legacy"
            await lazy.close()

            cancelling = await browser.new_page()
            await attach(cancelling)
            reading, release_read, aborted = asyncio.Event(), asyncio.Event(), asyncio.Event()

            async def block_image(route):
                reading.set()
                await release_read.wait()
                with suppress(Error):
                    await route.fulfill(body=IMAGE, content_type="image/svg+xml")

            cancelling.on("requestfailed", lambda request: aborted.set() if "/files/content" in request.url else None)
            await cancelling.route(re.compile(r"/files/content(?:\?|$)"), block_image)
            try:
                await cancelling.goto(BASE + "/cluster/labelme?" + urlencode({"entry_id": "other-entry", "path": OTHER}))
                await asyncio.wait_for(reading.wait(), timeout=20)
                await cancelling.get_by_role("button", name="账号：labelme-fixture").click()
                await cancelling.get_by_role("menuitem", name="退出登录").click()
                await asyncio.wait_for(aborted.wait(), timeout=10)
                await expect(cancelling.locator(".stage-image")).to_have_count(0)
            finally:
                release_read.set()
                await cancelling.close()

            denied = await browser.new_page()
            calls = await attach(denied, allowed=False)
            for path in ("/fanxiu/labelme", "/cluster/labelme"):
                await denied.goto(BASE + path)
                await expect(denied.locator("[data-page-access=denied]")).to_be_visible()
            assert not calls, calls
            print("Legacy URL, lazy editor, logout cancellation and permission denial passed")
            await check_editor(browser)
            print("Coordinate and metadata edits, save payload, OCR isolation and rename confirmation passed")
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
