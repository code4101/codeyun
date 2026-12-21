"""Exercise the React directory panel with isolated API responses."""

import asyncio
from io import BytesIO
import re
import sys
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

from PIL import Image
from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
MEDIA_CHUNK = re.compile(r"/DeviceBrowserView(?:-[^.]+)?\.(?:tsx|js)(?:\?|$)")
COURSE_ROOT = "D:/data/m2311禅课合辑"


def row(path, name, is_dir=False):
    return dict(path=f"{path}/{name}", name=name, is_dir=is_dir, size=None if is_dir else 12, modified_at=1000)


async def mock_api(page, key, allowed=True, with_media=False, media_total=1):
    calls = []
    course = key == "cluster.view-chan-course"
    media_root = COURSE_ROOT if course else "C:/资料"
    thumbnail = BytesIO()
    if with_media:
        Image.new("RGB", (160, 120), "#96bacd").save(thumbnail, format="PNG")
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
                contents += [row(current, name) for name in ("readme.txt", "example.zip", "format.unknownformat")]
            else:
                contents = []
            return await route.fulfill(json={"absolute_path": current, "current_path": current, "items": contents})
        if path.endswith(("/files/media/list", "/files/media/list/tasks")):
            media = []
            if with_media and data["absolute_path"].replace("\\", "/") == media_root:
                file = {**row(media_root, "gallery-sample.png"), "id": 7, "absolute_path": f"{media_root}/gallery-sample.png",
                        "relative_path": "gallery-sample.png", "folder_path": "", "width": 160, "height": 120, "kind": "image"}
                media.append(file)
            listing = {"absolute_path": data["absolute_path"], "total_count": media_total if media else 0, "media": media}
            if media and any(rule["field"] == "duplicate_cluster" for rule in (data.get("sort_program") or {}).get("rules", [])):
                listing["visual_hash_status"] = {
                    "requested": True, "total_image_count": 1, "indexed_count": 0, "missing_count": 1,
                    "computed_count": 0, "reused_content_hash_count": 0, "prewarm_scheduled_count": 1, "complete": False,
                }
            return await route.fulfill(json={"status": "completed", "result": listing} if path.endswith("/tasks") else listing)
        if with_media and path.endswith(("/files/content", "/files/thumbnail")):
            absolute_path = data.get("absolute_path", [""])[0].replace("\\", "/")
            if absolute_path == f"{media_root}/gallery-sample.png":
                return await route.fulfill(body=thumbnail.getvalue(), content_type="image/png")
        if with_media and path.endswith("/files/weight"):
            assert route.request.method == "POST" and data["absolute_path"] == "C:/资料/gallery-sample.png"
            if data["weight"] == 2:
                return await route.fulfill(status=403, json={"detail": "fixture denied"})
            return await route.fulfill(json={"weight": data["weight"]})
        if path.endswith("/files/content"):
            assert route.request.method == "GET"
            if data["absolute_path"] == ["C:/资料/example.zip"]:
                archive = BytesIO()
                with ZipFile(archive, "w") as package:
                    package.writestr("notes-example.txt", "archive fixture")
                return await route.fulfill(body=archive.getvalue(), content_type="application/zip")
            assert data["absolute_path"] == ["C:/资料/readme.txt"]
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
    await panel.get_by_role("button", name="下一页").click()
    await expect(panel.get_by_role("button", name="目录-21")).to_be_visible()
    await expect(panel.get_by_role("button", name="目录-01")).to_have_count(0)

    report = panel.get_by_role("button", name="预览 readme.txt")
    async with page.expect_response(lambda response: "/files/content?" in response.url):
        await report.click()
    dialog = page.get_by_role("dialog", name="readme.txt")
    await expect(dialog.get_by_text("fixture text", exact=True)).to_be_visible()
    toolbar = dialog.get_by_role("group", name="文件预览工具")
    await expect(toolbar.get_by_role("button", name="打印")).to_be_visible()
    await expect(toolbar.get_by_role("button", name="HTML")).to_be_visible()
    zoom = toolbar.get_by_role("button", name="还原比例")
    await expect(zoom).to_have_text("100%")
    await toolbar.get_by_role("button", name="放大预览").click()
    await expect(zoom).to_have_text("110%")
    await zoom.click()
    await expect(zoom).to_have_text("100%")
    async with page.expect_download() as original:
        await dialog.get_by_role("button", name="下载", exact=True).last.click()
    original_file = await original.value
    assert original_file.suggested_filename == "readme.txt"
    assert (await original_file.path()).read_text() == "fixture text"
    async with page.expect_download() as exported:
        await toolbar.get_by_role("button", name="HTML").click()
    exported_file = await exported.value
    assert exported_file.suggested_filename.endswith(".html")
    assert "fixture text" in (await exported_file.path()).read_text(encoding="utf-8")
    await page.keyboard.press("Escape")
    await panel.get_by_role("button", name="预览 format.unknownformat").click()
    await expect(page.get_by_role("dialog", name="format.unknownformat")).to_contain_text("这个格式暂未接入预览")
    await page.keyboard.press("Escape")
    assert sum(endpoint.endswith("/files/content") for endpoint, _ in calls) == 2

    await panel.get_by_role("button", name="预览 example.zip").click()
    archive = page.get_by_role("dialog", name="example.zip")
    await archive.get_by_text("notes-example.txt", exact=True).first.click()
    await expect(archive.get_by_text("archive fixture", exact=True)).to_be_visible()
    async with page.expect_download() as exported_archive:
        await archive.get_by_role("group", name="文件预览工具").get_by_role("button", name="HTML").click()
    archive_file = await exported_archive.value
    assert "notes-example.txt" in (await archive_file.path()).read_text(encoding="utf-8")
    await page.keyboard.press("Escape")
    gallery_ready.set()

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
    await expect(panel.get_by_role("button", name="进入目录")).to_be_enabled()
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
    calls = await mock_api(page, "cluster.view-chan-course", with_media=True)
    await page.goto(BASE + "/cluster/view-chan-course?entry_id=beta&path=Z%3A%2Foutside", wait_until="commit")
    panel = page.get_by_role("region", name="设备目录")
    device = panel.get_by_role("combobox", name="设备（固定）")
    await expect(device).to_be_disabled(timeout=30000)
    await expect(device).to_have_value("alpha")
    await expect(panel.get_by_role("button", name="上一级")).to_be_disabled()
    await expect(panel.get_by_role("button", name="在根内")).to_be_visible()
    await expect(panel.get_by_role("button", name="越界目录")).to_have_count(0)
    card = page.locator('.gallery-panel [data-image-id="7"]')
    await expect(card.get_by_role("img", name="gallery-sample.png")).to_be_visible()
    await page.get_by_role("button", name="卡片", exact=True).click()
    await expect(card.get_by_text("gallery-sample.png", exact=True).first).to_be_visible()
    await page.get_by_role("button", name="随机新片段").click()
    await expect(page.get_by_text("当前结果里没有可随机的视频", exact=True)).to_be_visible()
    assert all("/beta/files/" not in endpoint for endpoint, _ in calls)
    await page.close()

    page = await browser.new_page(service_workers="block")
    calls = await mock_api(page, "cluster.files", allowed=False)
    await page.goto(BASE + "/cluster/files", wait_until="commit")
    await expect(page.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
    assert not any(endpoint.startswith(("/api/devices", "/api/device-entries")) for endpoint, _ in calls), calls
    await page.close()


async def verify_gallery_controls(browser):
    page = await browser.new_page(viewport={"width": 1280, "height": 1100}, service_workers="block")
    render_errors = []
    page.on("pageerror", lambda error: render_errors.append(str(error)))

    def record_unmount_error(message):
        if message.type == "error" and "unmount a root" in message.text:
            render_errors.append(message.text)

    page.on("console", record_unmount_error)
    calls = await mock_api(page, "cluster.files", with_media=True, media_total=120)
    await page.goto(BASE + "/cluster/files?entry_id=alpha&path=C%3A%2F%E8%B5%84%E6%96%99", wait_until="commit")

    sidebar = page.locator("[data-gallery-sidebar]")
    search = sidebar.get_by_role("textbox", name="搜索")
    card = page.locator('.gallery-panel [data-image-id="7"]')
    await expect(card).to_be_visible(timeout=30000)
    await expect(sidebar.get_by_text("12 B / 12 B", exact=True)).to_be_visible()
    media_queries = sum("/files/media/list" in endpoint for endpoint, _ in calls)
    await search.fill("无匹配的文件")
    await expect(page.get_by_text("搜索：无匹配的文件")).to_be_visible()
    await expect(card).to_have_count(0)
    await page.get_by_role("button", name="收起边栏和目录").click()
    await expect(sidebar).to_have_count(0)
    await page.get_by_role("button", name="展开边栏和目录").click()
    await expect(search).to_have_value("无匹配的文件")
    await expect(sidebar.locator(".sort-summary-card")).to_have_count(2)
    await search.focus()
    await sidebar.get_by_role("button", name="清空搜索").click()
    await expect(search).to_be_focused()
    await expect(search).to_have_value("")
    await expect(card).to_be_visible()
    assert sum("/files/media/list" in endpoint for endpoint, _ in calls) == media_queries

    toolbar = page.locator(".media-top-toolbar")
    slider = toolbar.get_by_role("slider", name="缩放比例")
    await slider.press("ArrowRight")
    await expect(slider).to_have_value("35")
    await slider.press("ArrowLeft")
    await expect(slider).to_have_value("30")

    top_pagination = toolbar.get_by_role("navigation", name="分页")
    bottom_pagination = page.get_by_role("navigation", name="分页").last

    def fetches_page(request, offset, limit):
        return (
            request.method == "POST" and "/files/media/list" in urlsplit(request.url).path
            and request.post_data_json.get("offset") == offset and request.post_data_json.get("limit") == limit
        )

    async with page.expect_request(lambda req: fetches_page(req, 50, 50)):
        await top_pagination.get_by_role("button", name="下一页").click()
    await expect(bottom_pagination.get_by_role("button", name="当前页 2，共 3 页")).to_be_enabled()
    await bottom_pagination.get_by_role("button", name="当前页 2，共 3 页").dblclick()
    page_number = bottom_pagination.get_by_role("textbox", name="当前页，共 3 页")
    await page_number.fill("3")
    async with page.expect_request(lambda req: fetches_page(req, 100, 50)):
        await page_number.press("Enter")
    await expect(top_pagination.get_by_role("button", name="当前页 3，共 3 页")).to_be_enabled()
    async with page.expect_request(lambda req: fetches_page(req, 0, 20)):
        await bottom_pagination.get_by_role("combobox", name="每页条数").select_option("20")
    await expect(top_pagination.get_by_role("button", name="当前页 1，共 6 页")).to_be_enabled()
    await expect(top_pagination.get_by_role("combobox", name="每页条数")).to_have_value("20")

    await expect(card.get_by_role("img", name="gallery-sample.png")).to_be_visible()
    await page.get_by_role("button", name="卡片", exact=True).click()
    await expect(card.get_by_text("gallery-sample.png", exact=True).first).to_be_visible()
    async with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/files/weight")) as weight_request:
        await card.get_by_role("button", name="增加权重").press("Enter")
    assert (await weight_request.value).post_data_json["weight"] == 1
    await expect(card.get_by_text("1", exact=True)).to_be_visible()
    preview = page.locator(".preview-dialog")
    await expect(preview).not_to_be_visible()
    await card.press("Enter")
    await expect(preview.get_by_role("img", name="gallery-sample.png")).to_be_visible()
    await expect(preview.locator("[data-react-gallery-preview-controls]").get_by_role("button", name="下一张")).to_be_disabled()
    await expect(preview.get_by_role("region", name="文件信息")).to_contain_text("gallery-sample.png")
    await page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    await preview.get_by_role("button", name="复制图片", exact=True).click()
    await expect(preview.get_by_text("已复制图片，可直接粘贴", exact=True)).to_be_visible()
    assert await page.evaluate("(async () => (await navigator.clipboard.read()).some(item => item.types.includes('image/png')))()")
    await preview.get_by_role("img", name="gallery-sample.png").click()
    zoom = page.get_by_role("dialog", name="原图 · gallery-sample.png")
    await expect(zoom).to_be_visible()
    original = zoom.get_by_role("img", name="gallery-sample.png")
    await page.keyboard.press("Space")
    await expect(zoom.get_by_role("button", name="适应窗口")).to_be_visible()
    await page.keyboard.press("Space")
    await expect(zoom.get_by_role("button", name="原始尺寸")).to_be_visible()
    await page.keyboard.press("ArrowUp")
    await expect(original).to_have_attribute("style", re.compile(r"scale\(1\.2\)"))
    await zoom.get_by_role("button", name="向右旋转").click()
    await expect(original).to_have_attribute("style", re.compile(r"rotate\(90deg\)"))
    await zoom.get_by_role("button", name="原始尺寸").click()
    await expect(original).to_have_attribute("style", re.compile(r"rotate\(0deg\) scale\(1\)"))
    await original.hover()
    await page.mouse.wheel(0, -120)
    await expect(original).to_have_attribute("style", re.compile(r"scale\(1\.2\)"))
    bounds = await original.bounding_box()
    assert bounds
    x, y = bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + 20, y + 10, steps=4)
    await page.mouse.up()
    await expect(original).to_have_attribute("style", re.compile(r"translate\(20px, 10px\)"))
    await zoom.get_by_role("button", name="复制图片", exact=True).click()
    await expect(zoom.get_by_text("已复制图片，可直接粘贴", exact=True)).to_be_visible()
    await page.keyboard.press("Escape")
    await expect(zoom).not_to_be_visible()
    await expect(preview).to_be_visible()
    await expect(preview.get_by_role("button", name="点击放大查看原图")).to_be_focused()
    await preview.get_by_role("button", name="权重加一", exact=True).click()
    await expect(preview.get_by_text("更新权重失败")).to_be_visible()
    await expect(preview.locator('[title="当前权重"]')).to_have_text("1")
    await page.keyboard.press("Escape")
    await expect(preview).not_to_be_visible()
    await expect(card).to_be_focused()
    await page.get_by_role("button", name="瀑布流", exact=True).click()
    await expect(card.get_by_text("gallery-sample.png", exact=True)).to_have_count(0)
    await expect(card.get_by_role("img", name="gallery-sample.png")).to_be_visible()

    def requested(request, endpoint, order):
        if request.method != "POST" or endpoint not in urlsplit(request.url).path:
            return False
        rules = request.post_data_json.get("sort_program", {}).get("rules", [])
        return [(rule["field"], rule["direction"]) for rule in rules] == order

    async def open_editor(title):
        await page.locator(".sort-summary-card").filter(has_text=title).get_by_role("button", name="编辑排序").click(timeout=30000)
        return page.get_by_role("region", name=f"{title}编辑器")

    directory = await open_editor("目录排序")
    summary = page.locator(".sort-summary-card").filter(has_text="目录排序")
    await directory.get_by_role("button", name="目录排序说明").focus()
    await expect(directory.get_by_role("tooltip")).to_contain_text("不重新递归扫描设备目录")
    first_field = directory.get_by_role("combobox", name="第 1 项排序字段")
    await expect(first_field).to_have_value("recursive_total_bytes")
    async with page.expect_request(lambda req: requested(req, "/files/list_dir", [("recursive_total_bytes", "desc"), ("name", "desc")])):
        await directory.get_by_role("button", name="添加").click()
    async with page.expect_request(lambda req: requested(req, "/files/list_dir", [("name", "desc"), ("recursive_total_bytes", "desc")])):
        await directory.get_by_role("button", name="拖拽调整顺序，当前第 2 项").press("ArrowUp")
    await expect(directory.get_by_role("button", name="拖拽调整顺序，当前第 1 项")).to_be_focused()
    async with page.expect_request(lambda req: requested(req, "/files/list_dir", [("name", "asc"), ("recursive_total_bytes", "desc")])):
        await directory.get_by_role("combobox", name="第 1 项排序方向").select_option("asc")
    await expect(summary).to_contain_text("目录名升序 -> 递归总大小降序")
    await slider.press("ArrowRight")
    await expect(slider).to_have_value("35")
    await page.reload(wait_until="commit")
    await expect(first_field).to_have_value("name", timeout=30000)
    await expect(slider).to_have_value("35")
    await slider.press("ArrowLeft")
    await expect(slider).to_have_value("30")
    async with page.expect_request(lambda req: requested(req, "/files/list_dir", [("name", "asc")])):
        await directory.get_by_role("button", name="删除第 2 项规则").click()
    async with page.expect_request(lambda req: requested(req, "/files/list_dir", [("recursive_total_bytes", "desc")])):
        await directory.get_by_role("button", name="恢复默认").click()

    media = await open_editor("媒体排序")
    await expect(media.get_by_role("combobox", name="第 1 项排序字段")).to_have_value("weight")
    source = media.get_by_role("button", name="拖拽调整顺序，当前第 1 项")
    target = media.get_by_role("button", name="拖拽调整顺序，当前第 2 项")
    await target.scroll_into_view_if_needed()
    async with page.expect_request(lambda req: requested(req, "/files/media/list", [("modified_at", "desc"), ("weight", "desc")])):
        await source.drag_to(target, target_position={"x": 12, "y": 25})
    async with page.expect_request(lambda req: requested(req, "/files/media/list", [("duplicate_cluster", "desc"), ("weight", "desc")])):
        await media.get_by_role("combobox", name="第 1 项排序字段").select_option("duplicate_cluster")
    await expect(toolbar.get_by_text("当前页索引补齐中 0/1")).to_be_visible()
    await toolbar.get_by_role("button", name="视觉索引说明").focus()
    await expect(toolbar.get_by_role("tooltip")).to_contain_text("后端只会对当前页条目复用或补齐视觉哈希")
    async with page.expect_request(lambda req: requested(req, "/files/media/list", [("size", "desc"), ("weight", "desc")])):
        await media.get_by_role("combobox", name="第 1 项排序字段").select_option("size")
    await page.get_by_role("button", name="收起边栏和目录").click()
    await expect(media).to_have_count(0)
    await page.get_by_role("button", name="展开边栏和目录").click()
    await expect(media.get_by_role("combobox", name="第 1 项排序字段")).to_have_value("size")

    panel = page.get_by_role("region", name="设备目录")
    await panel.get_by_role("button", name="目录-01").click()
    await expect(panel.get_by_role("searchbox", name="目录路径")).to_have_value("C:/资料/目录-01")
    await expect(card).to_have_count(0)
    await panel.get_by_role("button", name="上一级").click()
    await expect(card).to_be_visible()
    assert not render_errors, render_errors
    await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            await verify_browser(browser)
            await verify_gallery_controls(browser)
            await verify_course_and_denial(browser)
        finally:
            await browser.close()
    print("React directory, previews, gallery controls and cards, device switch, fixed roots and access passed")


if __name__ == "__main__":
    asyncio.run(main())
