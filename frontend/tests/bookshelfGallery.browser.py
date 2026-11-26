"""Exercise the React shelf with private, shared and denied library fixtures."""
import asyncio
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
KEY = "notes.pdfs"
PATH = "/notes/library?view=bookshelf&ui=1"


def book(id, title, orientation, shelf=0):
    return {
        "id": id, "title": title, "display_title": title, "display_author": "测试作者", "start_date": "2024",
        "display_title_status": "ready", "appearance": {}, "tags": [], "owner_user_id": 67 if id == 551 else 66,
        "source_device_id": "fixture-device", "source_absolute_path": f"fixture/{id}.pdf",
        "metadata": {"status": "ready", "page_count": 320, "page_width_points": 420, "page_height_points": 600},
        "access": {"role": "editor" if id == 551 else "viewer", "capabilities": {"can_read": True}},
        "bookshelf_placement": {"pdf_id": id, "shelf_index": shelf, "position_index": id, "orientation": orientation},
        "my_state": {"current_page": 12, "state_json": {}},
    }


async def attach(page, allowed=True):
    reads = []
    site = {"id": "reference", "title": "参考链接", "url": "https://example.com/", "description": "测试网站"}
    await page.add_init_script(f"""
        localStorage.setItem('token', 'shelf-fixture');
        localStorage.setItem('codeyun.pdf-library.view-mode', 'bookshelf');
        localStorage.setItem('codeyun.notes.commonSites.defaultsVersion', '4');
        localStorage.setItem('codeyun.notes.commonSites.v1', JSON.stringify([{json.dumps(site)}]));
    """)

    saved_shelf = {}
    folder = {"id": "folder-a", "name": "测试文件夹", "member_count": 0, "shelf_index": 0, "position_index": 700}
    ebook = {"id": "fixture-ebook", "title": "电子测试书", "author": "", "start_date": "", "format": "html",
             "estimated_page_count": 150, "reading_state": None, "bookshelf_placement": {"shelf_index": 0,
                 "position_index": 640, "orientation": "spine_vertical", "article_reading_mode": None}}

    share_reads = 0
    skill = {"id": "fixture-skill", "asset_id": "fixture-skill", "title": "本地 Skill 手册", "author": "",
             "start_date": "", "is_owned": True, "access_role": "manager", "estimated_page_count": 240, "skills": [],
             "page_format": "A4", "page_width_mm": 210, "page_height_mm": 297,
             "page_format_options": [{"value": "A4", "label": "A4", "width_mm": 210, "height_mm": 297},
                                     {"value": "A5", "label": "A5", "width_mm": 148, "height_mm": 210}],
             "bookshelf_placement": {"shelf_index": 0, "position_index": 660, "orientation": "spine_vertical"}}
    metadata = {}

    async def fixture(route):
        nonlocal share_reads
        url = urlsplit(route.request.url)
        if url.path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "shelf-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 66, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if url.path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "shelf-fixture", "user_id": 66})
        if url.path == "/api/auth/me":
            return await route.fulfill(json={"id": 66, "username": "shelf-fixture", "is_superuser": False})
        if url.path.startswith("/api/pdf-documents"):
            reads.append(url.path)
            assert route.request.headers.get("authorization") == "Bearer shelf-fixture"
        if url.path == "/api/auth/user-options":
            return await route.fulfill(json={"users": [{"id": 308, "username": "new-reader", "nickname": "新读者"}]})
        if url.path == "/api/pdf-documents/bookshelves/own/access":
            if route.request.method == "PUT":
                return await route.fulfill(json={"grants": []})
            share_reads += 1
            if share_reads == 1:
                return await route.fulfill(status=503, json={"detail": "temporary fixture"})
            return await route.fulfill(json={"grants": [{"subject_type": "user", "subject_key": "user:307",
                "subject_user_id": 307, "username": "original-reader", "nickname": "已有读者", "role": "viewer"}]})
        if url.path == "/api/pdf-documents/551/metadata":
            metadata.update(route.request.post_data_json)
            return await route.fulfill(json={**book(551, "竖放样书", "spine_vertical"), **metadata})
        if url.path == "/api/linux-do-books/fixture-ebook/metadata":
            ebook.update(route.request.post_data_json)
            return await route.fulfill(json=ebook)
        if url.path == "/api/skill-books/local/catalog" and parse_qs(url.query).get("bookshelf_id") == ["own"]:
            return await route.fulfill(json=skill)
        if url.path == "/api/skill-books/local/metadata":
            skill.update(route.request.post_data_json)
            return await route.fulfill(json=skill)
        if url.path == "/api/skill-books/local/my-state":
            return await route.fulfill(json={})
        if url.path == "/api/pdf-documents/bookshelves/own" and route.request.method == "PUT":
            payload = route.request.post_data_json
            if payload["name"] == "重名书柜":
                return await route.fulfill(status=409, json={"detail": "duplicate fixture"})
            saved_shelf.update(payload)
            return await route.fulfill(json={"id": "own", "is_owned": True, "book_count": 2, "folder_count": 1, **saved_shelf})
        if url.path == "/api/pdf-documents/folders/folder-a" and route.request.method == "PUT":
            folder.update(route.request.post_data_json)
            return await route.fulfill(json=folder)
        if url.path == "/api/pdf-documents/553/copy-to-library":
            return await route.fulfill(json=book(554, "副本样书", "spine_vertical"))
        if url.path == "/api/linux-do-books/fixture-ebook/placement":
            ebook["bookshelf_placement"].update(route.request.post_data_json)
            return await route.fulfill(json=ebook["bookshelf_placement"])
        if url.path == "/api/pdf-documents/bookshelves":
            own = parse_qs(url.query)["scope"] == ["mine"]
            return await route.fulfill(json=[{
                "id": "own" if own else "shared", "name": "我的测试书柜" if own else "共享测试书柜", "is_owned": own,
                "owner_username": "测试共享者", "owner_user_id": 66 if own else 67, "book_count": 1, "folder_count": 1 if own else 0,
                "logical_page_target_characters": 1600, "article_reading_mode": "scroll",
                "access": {"role": "manager" if own else "viewer", "capabilities": {"can_read": True}},
                **(saved_shelf if own else {}),
            }])
        if url.path == "/api/pdf-documents":
            own = parse_qs(url.query)["bookshelf_id"] == ["own"]
            data = [{**book(551, "竖放样书", "spine_vertical"), **metadata}, book(552, "封面样书", "cover_front", 1)] if own else [
                book(553, "共享样书", "spine_vertical")]
            return await route.fulfill(json=data)
        if url.path == "/api/pdf-documents/library-layout":
            return await route.fulfill(json=route.request.post_data_json["items"])
        if url.path.endswith("/folders"):
            return await route.fulfill(json=[folder] if "/own/" in url.path else [])
        if url.path == "/api/linux-do-books":
            return await route.fulfill(json=[ebook] if parse_qs(url.query).get("bookshelf_id") == ["own"] else [])
        return await route.fulfill(status=404, json={})

    await page.route(lambda url: urlsplit(url).path.startswith("/api/"), fixture)
    return reads

async def verify_owned_dialogs(page, shelf, book):
    await book.click(button="right")
    await page.get_by_role("menuitem", name="删除图书").click()
    delete = page.get_by_role("dialog", name="删除图书")
    await expect(delete.get_by_role("button", name="删除引用")).to_be_enabled()
    await expect(delete.get_by_role("button", name="删除原文件")).to_be_disabled()
    await page.keyboard.press("Escape")
    await expect(delete).to_have_count(0)

    folder = shelf.locator('[data-folder-id="folder-a"]')
    await folder.click()
    contents = page.get_by_role("dialog", name="测试文件夹")
    await expect(contents.get_by_text("空资料夹", exact=True)).to_be_visible()
    await contents.get_by_role("button", name="删除空资料夹").click()
    confirm = page.get_by_role("dialog", name="删除资料夹")
    await expect(confirm.get_by_role("button", name="确认删除")).to_be_visible()
    await confirm.get_by_role("button", name="取消").click()
    await contents.get_by_role("button", name="关闭", exact=True).click()

    await folder.click(button="right")
    editor = page.get_by_role("dialog", name="资料夹设置")
    await editor.get_by_label("名称", exact=True).fill("已编辑资料夹")
    await editor.get_by_label("固定厚度（毫米）").fill("8.5")
    async with page.expect_request(lambda request: request.method == "PUT" and
                                   request.url.endswith("/api/pdf-documents/folders/folder-a")) as saving:
        await editor.get_by_role("button", name="保存", exact=True).click()
    payload = (await saving.value).post_data_json
    assert payload["name"] == "已编辑资料夹" and payload["fixed_thickness_mm"] == 8.5
    await expect(editor).to_have_count(0)
    await expect(folder).to_contain_text("已编辑资料夹")

    await page.get_by_role("button", name="我的测试书柜").click(button="right")
    await page.get_by_role("menuitem", name="书柜设置").click()
    settings = page.get_by_role("dialog", name="书柜设置")
    await settings.get_by_label("名称", exact=True).fill("重名书柜")
    await settings.get_by_role("button", name="保存", exact=True).click()
    await expect(settings.get_by_role("alert")).to_contain_text("保存失败")
    name = settings.get_by_label("名称", exact=True)
    await name.fill("我的测试书柜")
    await settings.get_by_role("radio", name="翻页").check()
    await settings.get_by_label("每页目标字数").fill("1800")
    async with page.expect_request(lambda request: request.method == "PUT" and
                                   request.url.endswith("/api/pdf-documents/bookshelves/own")) as saving:
        await name.press("Enter")
    payload = (await saving.value).post_data_json
    assert payload["article_reading_mode"] == "paginated" and payload["logical_page_target_characters"] == 1800
    await expect(settings).to_have_count(0)

    await shelf.locator(".linux-do-book-item").click(button="right")
    await page.get_by_role("menuitem", name="阅读方式").click()
    reading = page.get_by_role("dialog", name="阅读方式 · 电子测试书")
    await expect(reading.get_by_role("radio", name="跟随书柜")).to_be_checked()
    await reading.get_by_role("radio", name="连续滚动").check()
    async with page.expect_request(lambda request: request.method == "PUT" and
                                   request.url.endswith("/api/linux-do-books/fixture-ebook/placement")) as saving:
        await reading.get_by_role("button", name="保存", exact=True).click()
    assert (await saving.value).post_data_json["article_reading_mode"] == "scroll"
    await expect(reading).to_have_count(0)


async def verify_metadata_sharing_and_sites(page, shelf, book, row):
    await page.get_by_role("button", name="我的测试书柜").click(button="right")
    await page.get_by_role("menuitem", name="分享", exact=True).click()
    share = page.get_by_role("dialog", name=re.compile("分享书柜"))
    await expect(share.get_by_role("alert")).to_contain_text("读取书柜分享设置失败")
    await expect(share.get_by_role("button", name="保存", exact=True)).to_be_disabled()
    await share.get_by_role("button", name="重试").click()
    await share.get_by_role("button", name="移除只读权限：已有读者").click()
    await share.get_by_role("combobox", name=re.compile("搜索账号或昵称")).fill("new-reader")
    await share.get_by_role("option", name=re.compile("新读者")).click()
    async with page.expect_request(lambda request: request.method == "PUT" and request.url.endswith("/own/access")) as saving:
        await share.get_by_role("button", name="保存", exact=True).click()
    assert (await saving.value).post_data_json["grants"] == [
        {"subject_type": "user", "subject_user_id": 308, "username": "new-reader", "role": "viewer"}]
    await expect(share).to_have_count(0)

    await book.click(button="right")
    await page.get_by_role("menuitem", name="编辑元数据").click()
    editor = page.get_by_role("dialog", name="编辑图书元数据")
    await expect(editor.get_by_label("原始导入名")).to_be_disabled()
    await editor.get_by_label("作者", exact=True).fill("更新作者")
    await editor.get_by_label("起始时间").fill("2023-08")
    await editor.get_by_label("标签").fill("迁移， 测试")
    async with page.expect_request(lambda request: request.method == "PUT" and request.url.endswith("/551/metadata")) as saving:
        await editor.get_by_role("button", name="保存", exact=True).click()
    payload = (await saving.value).post_data_json
    assert payload["display_author"] == "更新作者" and payload["start_date"] == "2023-08" and payload["tags"] == ["迁移", "测试"]
    await expect(editor).to_have_count(0)

    await shelf.locator(".linux-do-book-item").click(button="right")
    await page.get_by_role("menuitem", name="编辑元数据").click()
    editor = page.get_by_role("dialog", name="编辑动态书本元数据")
    await editor.get_by_label("作者", exact=True).fill("电子书作者")
    async with page.expect_request(lambda request: request.method == "PUT" and
                                   request.url.endswith("/fixture-ebook/metadata")) as saving:
        await editor.get_by_role("button", name="保存", exact=True).click()
    assert (await saving.value).post_data_json["author"] == "电子书作者"
    await expect(editor).to_have_count(0)

    await shelf.locator(".skill-book-item:not(.linux-do-book-item)").click(button="right")
    await page.get_by_role("menuitem", name="编辑元数据").click()
    await editor.get_by_label("纸张规格").select_option("A5")
    async with page.expect_request(lambda request: request.method == "PUT" and
                                   request.url.endswith("/skill-books/local/metadata")) as saving:
        await editor.get_by_role("button", name="保存", exact=True).click()
    assert (await saving.value).post_data_json["page_format"] == "A5"
    await expect(editor).to_have_count(0)

    await row.click(button="right", position={"x": 480, "y": 118})
    await page.get_by_role("menuitem", name="新建网站链接").click()
    site = page.get_by_role("dialog", name="新建网站链接")
    await site.get_by_role("button", name="保存", exact=True).click()
    await expect(site.get_by_role("alert")).to_contain_text("网址格式不正确")
    await site.get_by_label("标题").fill("测试新网站")
    await site.get_by_label("链接", exact=True).fill("docs.example.com")
    await site.get_by_role("button", name="保存", exact=True).click()
    await expect(site).to_have_count(0)
    await expect(shelf.get_by_role("link", name="测试新网站")).to_have_attribute("href", "https://docs.example.com/")


async def verify_scoped_catalog_reads(browser):
    page = await browser.new_page(viewport={"width": 1200, "height": 850})
    release = asyncio.Event()
    settled = asyncio.Event()
    upload_release = asyncio.Event()
    progress_reads = []

    def scoped_ebooks(shelf):
        return lambda url: (urlsplit(url).path == "/api/linux-do-books" and
                            parse_qs(urlsplit(url).query).get("bookshelf_id") == [shelf])

    async def hold_owned_ebooks(route):
        await release.wait()
        try:
            await route.fallback()
        finally:
            settled.set()

    async def hold_upload(route):
        await upload_release.wait()
        await route.fulfill(status=400, json={"detail": "fixture import stopped"})

    try:
        await attach(page)
        page.on("request", lambda req: progress_reads.append(req.url)
                if urlsplit(req.url).path == "/api/skill-books/local/my-state" else None)
        await page.route(scoped_ebooks("own"), hold_owned_ebooks, times=1)
        await page.route(scoped_ebooks("shared"), lambda route: route.fulfill(status=503, json={}), times=1)
        async with page.expect_request(lambda req: urlsplit(req.url).path == "/api/skill-books/local/my-state"):
            await page.goto(BASE + PATH, wait_until="commit")
        library = page.get_by_role("region", name="图书馆藏书")
        await expect(library.locator('[data-pdf-id="551"]')).to_be_visible(timeout=30000)
        await expect(library.get_by_role("status")).to_have_text("正在读取藏书…")

        await page.get_by_role("button", name=re.compile("共享测试书柜")).click()
        await expect(library.locator('[data-pdf-id="553"]')).to_be_visible()
        await expect(library.locator('[data-pdf-id="551"]')).to_have_count(0)
        release.set()
        await asyncio.wait_for(settled.wait(), timeout=10)

        failure = library.get_by_role("alert")
        await expect(failure).to_contain_text("读取失败 · 电子书")
        await failure.get_by_role("button", name="重试").click()
        await expect(failure).to_have_count(0)
        await expect(library.get_by_role("status")).to_have_count(0)
        await expect(library.locator('[data-pdf-id="553"]')).to_be_visible()
        await expect(library.get_by_text("电子测试书", exact=True)).to_have_count(0)
        assert len(progress_reads) == 1, progress_reads

        await page.get_by_role("button", name="我的测试书柜").click()
        await expect(library.locator('[data-pdf-id="551"]')).to_be_visible()
        await page.route("**/api/pdf-documents/upload-sessions", hold_upload, times=1)
        async with page.expect_request(lambda req: req.url.endswith("/api/pdf-documents/upload-sessions")):
            await library.evaluate("""area => {
                const dataTransfer = new DataTransfer();
                dataTransfer.items.add(new File(['fixture'], 'fixture.pdf', {type: 'application/pdf'}));
                area.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer}));
            }""")
        await expect(page.get_by_role("status").get_by_text("正在导入图书…")).to_be_visible()
        await expect(page.locator(".bookshelf-catalog .library-header")).to_have_attribute("inert", "")
        upload_release.set()
        await expect(page.locator(".bookshelf-import-mask")).to_have_count(0)
        await expect(page.get_by_role("button", name="我的测试书柜")).to_be_visible()
    finally:
        release.set()
        upload_release.set()
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1200, "height": 850})
            await attach(page)
            await page.goto(BASE + PATH, wait_until="commit")
            shelf = page.locator(".bookshelf-scroll")
            row = shelf.locator('[data-shelf-index="0"]')
            vertical = row.locator('[data-pdf-id="551"]')
            await expect(vertical).to_be_visible(timeout=30000)
            await expect(row.locator('[data-folder-id="folder-a"]')).to_be_visible()
            await expect(row.get_by_role("link", name="参考链接")).to_have_attribute("href", "https://example.com/")
            await expect(vertical).to_have_class(re.compile(r"orientation-spine-vertical"))
            await expect(vertical.locator(".book-spine-title")).to_have_css("writing-mode", "vertical-lr")
            assert await vertical.locator(".book-spine").evaluate(
                'element => getComputedStyle(element).getPropertyValue("--book-fallback-color").trim()') == "#485f86"
            cover = shelf.locator('[data-shelf-index="1"] [data-pdf-id="552"]')
            await expect(cover).to_have_class(re.compile(r"orientation-cover-front"))
            assert (await cover.bounding_box())["y"] > (await vertical.bounding_box())["y"]
            await vertical.click(button="right")
            download = page.get_by_role("menuitem", name="下载供离线阅读")
            await download.click()
            dialog = page.get_by_role("dialog", name="下载供离线阅读")
            await expect(dialog).to_be_visible()
            await page.keyboard.press("Escape")
            await expect(dialog).to_be_hidden()
            await row.click(button="right", position={"x": 480, "y": 118})
            await expect(page.get_by_role("menuitem", name="新建文件夹")).to_be_visible()
            await page.keyboard.press("Escape")

            await verify_owned_dialogs(page, shelf, vertical)
            await verify_metadata_sharing_and_sites(page, shelf, vertical, row)

            source_box = await vertical.bounding_box()
            second_row = shelf.locator('[data-shelf-index="1"]')
            target_box = await second_row.bounding_box()
            async with page.expect_request(lambda request: request.method == "PUT" and
                                           request.url.endswith("/api/pdf-documents/library-layout")) as saving:
                await page.mouse.move(source_box["x"] + source_box["width"] / 2, source_box["y"] + source_box["height"] / 2)
                await page.mouse.down()
                await page.mouse.move(target_box["x"] + 480, target_box["y"] + 100, steps=8)
                await page.mouse.up()
            saved = (await saving.value).post_data_json
            assert saved["bookshelf_id"] == "own"
            assert any(item["resource_id"] == "551" and item["shelf_index"] == 1 for item in saved["items"]), saved
            vertical = second_row.locator('[data-pdf-id="551"]')
            await expect(vertical).to_be_visible()

            await expect(page.get_by_role("link", name="离线书架")).to_have_css("white-space", "nowrap")
            await page.get_by_role("button", name="清单视图").click()
            table = page.get_by_role("table")
            await expect(table.get_by_role("link", name="竖放样书")).to_be_visible()
            await expect(table.get_by_role("link", name="竖放样书")).to_have_attribute("target", "_blank")
            await table.get_by_role("row", name=re.compile("竖放样书")).click(button="right")
            await expect(page.get_by_role("menuitem", name="旋转")).to_be_visible()
            await page.keyboard.press("Escape")

            search = page.get_by_role("searchbox", name="搜索图书")
            await search.fill("封面")
            await expect(table.get_by_role("row").filter(has=page.get_by_role("link"))).to_have_count(1)
            await expect(table.get_by_role("link", name="封面样书")).to_be_visible()
            await search.fill("不存在")
            await expect(page.get_by_text("没有匹配的图书", exact=True)).to_be_visible()
            await search.fill("")
            await page.get_by_role("button", name="结构化阅读", exact=True).click()
            structured = page.get_by_role("link", name=re.compile("封面样书"))
            href = await structured.get_attribute("href")
            query = parse_qs(urlsplit(href).query)
            assert query["reading"] == ["structured"] and query["id"] == ["552"] and query["bookshelf"] == ["own"]
            await page.get_by_role("button", name="书柜视图").click()

            await page.set_viewport_size({"width": 520, "height": 800})
            await expect(vertical).to_be_visible()
            await expect(shelf.locator(".bookshelf-grid")).to_have_css("padding-left", "14px")
            await page.get_by_role("button", name="共享测试书柜").click()
            shared = shelf.locator('[data-pdf-id="553"]')
            await expect(shared).to_be_visible()
            await expect(shelf.get_by_role("link", name="参考链接")).to_have_count(0)
            await shared.click(button="right")
            download = page.get_by_role("menuitem", name="下载供离线阅读")
            await expect(download).to_be_visible()
            await expect(page.get_by_role("menuitem", name="旋转")).to_have_count(0)
            await expect(page.get_by_role("menuitem", name="编辑元数据")).to_have_count(0)
            await page.get_by_role("menuitem", name="复制到我的书柜").click()
            copy = page.get_by_role("dialog", name="复制到我的书柜")
            await copy.get_by_role("checkbox", name="同时复制原书主人的笔记快照").uncheck()
            async with page.expect_request(lambda request: request.method == "POST" and
                                           request.url.endswith("/api/pdf-documents/553/copy-to-library")) as saving:
                await copy.get_by_role("button", name="复制", exact=True).click()
            payload = (await saving.value).post_data_json
            assert payload["target_bookshelf_id"] == "own" and not payload["include_notes"]
            await expect(copy).to_have_count(0)
            await page.keyboard.press("Escape")
            box = await shared.bounding_box()
            pointer = {"pointerType": "touch", "pointerId": 55, "isPrimary": True, "bubbles": True,
                       "clientX": box["x"] + box["width"] / 2, "clientY": box["y"] + box["height"] / 2}
            await shared.dispatch_event("pointerdown", pointer)
            download = page.get_by_role("menuitem", name="下载供离线阅读")
            await expect(download).to_be_visible()
            await shared.dispatch_event("pointerup", pointer)

            await page.keyboard.press("Escape")
            await page.get_by_role("button", name="结构化阅读", exact=True).click()
            async with page.expect_request(lambda request: request.url.endswith("/api/reader-workspace/resources/553")):
                await page.get_by_role("link", name=re.compile("共享样书")).click()
            await expect(page).to_have_url(re.compile(r"reading=structured"))

            denied = await browser.new_page()
            denied_calls = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls
            await verify_scoped_catalog_reads(browser)
        finally:
            await browser.close()
    print("Bookshelf layouts, drag save, search, links, menus, partial loading, retry and permission checks passed")


if __name__ == "__main__":
    asyncio.run(main())
