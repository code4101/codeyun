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
        "access": {"role": "editor" if id == 551 else "viewer",
                   "capabilities": {"can_read": True, "can_copy_to_library": id == 553}},
        "bookshelf_placement": {"pdf_id": id, "shelf_index": shelf, "position_index": id, "orientation": orientation},
        "my_state": {"current_page": 12, "state_json": {}},
    }


async def attach(page, allowed=True, collection=False):
    reads = []
    site = {"id": "reference", "title": "参考链接", "url": "https://example.com/", "description": "测试网站"}
    await page.add_init_script(f"""
        localStorage.setItem('token', 'shelf-fixture');
        localStorage.setItem('codeyun.pdf-library.view-mode', 'bookshelf');
        localStorage.setItem('codeyun.notes.commonSites.defaultsVersion', '4');
        localStorage.setItem('codeyun.notes.commonSites.v1', JSON.stringify([{json.dumps(site)}]));
    """)

    saved_shelf = {}
    created_shelves = []
    removed = set()
    folder = {"id": "folder-a", "name": "测试文件夹", "member_count": int(collection), "shelf_index": 0, "position_index": 700}
    folders = {folder["id"]: folder}
    pdf_folder = folder["id"] if collection else None
    deny_reference = collection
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
        nonlocal share_reads, pdf_folder, deny_reference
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
        if route.request.method == "DELETE":
            if url.path == "/api/pdf-documents/551/my-placement":
                if deny_reference:
                    deny_reference = False
                    return await route.fulfill(status=403, json={"detail": "fixture permission revoked"})
                removed.add("551")
            elif url.path == "/api/pdf-documents/bookshelves/shared/my-access":
                removed.add("shared")
            elif url.path == "/api/pdf-documents/bookshelves/created":
                created_shelves.clear()
            elif url.path.startswith("/api/pdf-documents/folders/"):
                folders.pop(url.path.rsplit("/", 1)[-1], None)
            elif url.path == "/api/linux-do-books/fixture-ebook":
                removed.add("ebook")
            elif url.path == "/api/skill-books/local":
                removed.add("skill")
            else:
                return await route.fulfill(status=404, json={})
            return await route.fulfill(status=204)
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
            if route.request.post_data_json["display_title"] == "权限拒绝样本":
                return await route.fulfill(status=403, json={"detail": "permission revoked"})
            metadata.update(route.request.post_data_json)
            return await route.fulfill(json={**book(551, "竖放样书", "spine_vertical"), **metadata})
        if url.path == "/api/linux-do-books/fixture-ebook/metadata":
            ebook.update(route.request.post_data_json)
            return await route.fulfill(json=ebook)
        if url.path == "/api/skill-books/local/catalog" and parse_qs(url.query).get("bookshelf_id") == ["own"]:
            if "skill" in removed:
                return await route.fulfill(status=404, json={})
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
        if url.path == "/api/pdf-documents/551/folder" and route.request.method == "PUT":
            payload = route.request.post_data_json
            pdf_folder = payload["folder_id"]
            folder["member_count"] = int(pdf_folder == folder["id"])
            return await route.fulfill(json={**book(551, "", "spine_vertical")["bookshelf_placement"], **payload})
        if url.path == "/api/pdf-documents/553/copy-to-library":
            return await route.fulfill(json=book(554, "副本样书", "spine_vertical"))
        if url.path == "/api/linux-do-books/fixture-ebook/placement":
            ebook["bookshelf_placement"].update(route.request.post_data_json)
            return await route.fulfill(json=ebook["bookshelf_placement"])
        if url.path == "/api/pdf-documents/bookshelves":
            if route.request.method == "POST":
                name = route.request.post_data_json["name"]
                if name == "我的测试书柜":
                    return await route.fulfill(status=409, json={"detail": "duplicate fixture"})
                created_shelf = {"id": "created", "name": name, "is_owned": True, "book_count": 0, "folder_count": 0,
                                 "owner_user_id": 66, "owner_username": "shelf-fixture",
                                 "access": {"role": "manager", "capabilities": {"can_read": True}}}
                created_shelves.append(created_shelf)
                return await route.fulfill(json=created_shelf)
            own = parse_qs(url.query)["scope"] == ["mine"]
            if not own and "shared" in removed:
                return await route.fulfill(json=[])
            return await route.fulfill(json=[{
                "id": "own" if own else "shared", "name": "我的测试书柜" if own else "共享测试书柜", "is_owned": own,
                "owner_username": "测试共享者", "owner_user_id": 66 if own else 67, "book_count": 1, "folder_count": 1 if own else 0,
                "logical_page_target_characters": 1600, "article_reading_mode": "scroll",
                "access": {"role": "manager" if own else "viewer", "capabilities": {"can_read": True}},
                **(saved_shelf if own else {}),
            }, *(created_shelves if own else [])])
        if url.path == "/api/pdf-documents":
            shelf_id = parse_qs(url.query)["bookshelf_id"][0]
            data = []
            if shelf_id == "own":
                pdf = {**book(551, "竖放样书", "spine_vertical"), **metadata}
                pdf["bookshelf_placement"]["folder_id"] = pdf_folder
                data = ([pdf] if "551" not in removed else []) + [book(552, "封面样书", "cover_front", 1)]
            elif shelf_id == "shared" and "shared" not in removed:
                data = [book(553, "共享样书", "spine_vertical")]
                if collection:
                    data.append(book(555, "不可复制样书", "spine_vertical"))
            return await route.fulfill(json=data)
        if url.path == "/api/pdf-documents/library-layout":
            return await route.fulfill(json=route.request.post_data_json["items"])
        if url.path == "/api/pdf-documents/bookshelf-layout":
            return await route.fulfill(json=route.request.post_data_json["placements"])
        if url.path.endswith("/folders"):
            if route.request.method == "POST":
                payload = route.request.post_data_json
                created = {"id": "created-folder", "member_count": 0, "position_index": 750, **payload}
                folders[created["id"]] = created
                return await route.fulfill(json=created)
            return await route.fulfill(json=list(folders.values()) if "/own/" in url.path else [])
        if url.path == "/api/linux-do-books":
            own = parse_qs(url.query).get("bookshelf_id") == ["own"]
            return await route.fulfill(json=[ebook] if own and "ebook" not in removed else [])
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

    await page.get_by_role("button", name="新建书柜", exact=True).click()
    create = page.get_by_role("dialog", name="新建书柜")
    new_name = create.get_by_label("名称", exact=True)
    await new_name.fill("我的测试书柜")
    await create.get_by_role("button", name="新建", exact=True).click()
    await expect(create.get_by_role("alert")).to_contain_text("新建失败")
    await expect(new_name).to_have_value("我的测试书柜")
    await new_name.fill("新建样本书柜")
    await create.get_by_role("button", name="新建", exact=True).click()
    await expect(create).to_have_count(0)
    await expect(page.get_by_role("button", name="新建样本书柜", exact=True)).to_be_visible()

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
    title = editor.get_by_label("书名", exact=True)
    await title.fill("权限拒绝样本")
    await editor.get_by_label("作者", exact=True).fill("更新作者")
    await editor.get_by_role("button", name="保存", exact=True).click()
    await expect(editor.get_by_role("alert")).to_contain_text("没有权限保存此项")
    await expect(title).to_have_value("权限拒绝样本")
    await expect(editor.get_by_label("作者", exact=True)).to_have_value("更新作者")
    await title.fill("竖放样书")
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

    await row.click(button="right", position={"x": 400, "y": 118})
    await page.get_by_role("menuitem", name="新建网站链接").click()
    site = page.get_by_role("dialog", name="新建网站链接")
    await site.get_by_role("button", name="保存", exact=True).click()
    await expect(site.get_by_role("alert")).to_contain_text("网址格式不正确")
    await site.get_by_label("标题").fill("测试新网站")
    await site.get_by_label("链接", exact=True).fill("docs.example.com")
    await site.get_by_role("button", name="保存", exact=True).click()
    await expect(site).to_have_count(0)
    await expect(shelf.get_by_role("link", name="测试新网站")).to_have_attribute("href", "https://docs.example.com/")

    added = row.get_by_role("link", name="测试新网站")
    await added.click(button="right")
    editing_site = page.get_by_role("dialog", name="编辑网站链接")
    await expect(editing_site.get_by_label("链接", exact=True)).to_have_value("https://docs.example.com/")
    await editing_site.get_by_label("备注").fill("已保存备注")
    await editing_site.get_by_role("button", name="保存", exact=True).click()
    await expect(editing_site).to_have_count(0)
    await expect(added).to_have_attribute("title", "已保存备注")
    await added.click(button="right")
    await editing_site.get_by_label("标题").fill("跨书柜的未保存标题")
    await page.get_by_role("button", name="共享测试书柜").evaluate("tab => tab.click()")
    await expect(editing_site).to_have_count(0)
    await expect(shelf.locator('[data-pdf-id="553"]')).to_be_visible()
    await expect(shelf.get_by_role("link", name="测试新网站")).to_have_count(0)
    await page.get_by_role("button", name="我的测试书柜").click()
    await expect(added).to_have_attribute("title", "已保存备注")
    await added.click(button="right")
    await expect(editing_site.get_by_label("标题")).to_have_value("测试新网站")
    await editing_site.get_by_role("button", name="取消", exact=True).click()

    # Frame both links, then align their center lines before moving one to another row.
    reference = row.get_by_role("link", name="参考链接")
    await shelf.evaluate("element => { element.scrollLeft = 0 }")
    first, second = await reference.bounding_box(), await added.bounding_box()
    left = min(first["x"], second["x"]) - 10
    top = min(first["y"], second["y"]) - 6
    right = max(first["x"] + first["width"], second["x"] + second["width"]) + 6
    bottom = max(first["y"] + first["height"], second["y"] + second["height"]) + 3
    await page.mouse.move(left, top)
    await page.mouse.down()
    await page.mouse.move(right, bottom, steps=7)
    await expect(row.locator(".wall-site-selection-marquee")).to_be_visible()
    await page.mouse.up()
    await expect(row.locator(".wall-site-selection-marquee")).to_have_count(0)
    await expect(row.locator(".bookshelf-wall-site.selected")).to_have_count(2)
    await row.get_by_role("button", name="整理", exact=True).click()
    storage_key = "codeyun.pdf-library.wall-sites.66.own"
    saved = await page.evaluate("key => JSON.parse(localStorage.getItem(key))", storage_key)
    assert saved["reference"]["shelfIndex"] == 0
    assert len(saved) >= 2
    added_position = saved[await added.get_attribute("data-wall-site-id")]
    assert min(abs(saved["reference"][axis] - added_position[axis]) for axis in ("xRatio", "yRatio")) < 0.01

    next_row = shelf.locator('[data-shelf-index="1"]')
    row_box = await next_row.bounding_box()
    dest_x, dest_y = row_box["x"] + 326, row_box["y"] + 84
    await start_book_drag(page, reference, dest_x, dest_y)
    moved = next_row.get_by_role("link", name="参考链接")
    await expect(moved).to_have_class(re.compile(r"\bdragging\b"))
    await page.evaluate("window.dispatchEvent(new PointerEvent('pointercancel', { pointerId: 1 }))")
    await page.mouse.up()
    await expect(reference).to_be_visible()
    assert await page.evaluate("key => JSON.parse(localStorage.getItem(key))", storage_key) == saved

    await start_book_drag(page, reference, dest_x, dest_y)
    await expect(moved).to_have_class(re.compile(r"\bdragging\b"))
    await page.mouse.up()
    await expect(moved).to_have_class("bookshelf-wall-site")
    saved = await page.evaluate("key => JSON.parse(localStorage.getItem(key))", storage_key)
    assert saved["reference"]["shelfIndex"] == 1

    await start_book_drag(page, moved, dest_x + 48, dest_y + 30)
    await expect(moved).to_have_class(re.compile(r"\bdragging\b"))
    await page.get_by_role("button", name="共享测试书柜").evaluate("tab => tab.click()")
    await expect(shelf.locator('[data-pdf-id="553"]')).to_be_visible()
    await expect(shelf.get_by_role("link", name="参考链接")).to_have_count(0)
    await page.mouse.up()
    assert await page.evaluate("key => JSON.parse(localStorage.getItem(key))", storage_key) == saved
    await page.get_by_role("button", name="我的测试书柜").click()
    await expect(moved).to_be_visible()


async def verify_scoped_catalog_reads(browser):
    page = await browser.new_page(viewport={"width": 1200, "height": 850})
    release = asyncio.Event()
    settled = asyncio.Event()
    upload_release = asyncio.Event()
    save_release = asyncio.Event()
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

    async def hold_metadata_save(route):
        await save_release.wait()
        await route.fulfill(json={**book(551, "竖放样书", "spine_vertical"), **route.request.post_data_json})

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
        await page.route("**/api/pdf-documents/551/metadata", hold_metadata_save, times=1)
        await library.locator('[data-pdf-id="551"]').click(button="right")
        await page.get_by_role("menuitem", name="编辑元数据").click()
        edit = page.get_by_role("dialog", name="编辑图书元数据")
        await edit.get_by_label("书名", exact=True).fill("上一个书柜的编辑")
        async with page.expect_request(lambda req: req.url.endswith("/551/metadata")):
            await edit.get_by_role("button", name="保存", exact=True).click()
        await expect(edit).to_have_attribute("aria-busy", "true")
        # A workspace-driven selection change can arrive while a modal blocks pointer input.
        await page.locator(".library-bookshelf-select").filter(has_text="共享测试书柜").evaluate("button => button.click()")
        await expect(edit).to_have_count(0)
        await expect(library.locator('[data-pdf-id="553"]')).to_be_visible()
        async with page.expect_response(lambda response: response.url.endswith("/551/metadata")):
            save_release.set()
        await expect(page.get_by_text("图书元数据已保存", exact=True)).to_have_count(0)
        await expect(library.get_by_text("上一个书柜的编辑", exact=True)).to_have_count(0)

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
        save_release.set()
        await page.close()


async def drop_files(area, files, anchor=None):
    await area.evaluate("""(area, {files, anchor}) => {
        const transfer = new DataTransfer();
        for (const [name, type] of files) transfer.items.add(new File(['fixture'], name, {type}));
        const target = anchor && area.querySelector(anchor);
        const box = target?.getBoundingClientRect();
        const position = {clientX: box ? box.left + 2 : 0, clientY: box ? box.top + box.height / 2 : 0};
        area.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: transfer, ...position}));
    }""", {"files": files, "anchor": anchor})


async def verify_import_scopes(browser):
    page = await browser.new_page(viewport={"width": 1200, "height": 850})
    release = asyncio.Event()
    calls = []
    imported_pdf = None
    imported_ebook = None
    committed_layout = None
    first_chunk = None

    async def import_fixture(route):
        nonlocal imported_pdf, imported_ebook, committed_layout, first_chunk
        request = route.request
        url = urlsplit(request.url)
        path = url.path
        scope = parse_qs(url.query).get("bookshelf_id")
        if path.endswith("/upload-sessions"):
            return await route.fulfill(json={"upload_id": "import-1", "received_bytes": 0, "chunk_size": 100})
        if path.endswith("/import-1/chunk"):
            first_chunk = request
            await release.wait()
            return await route.fulfill(json={"received_bytes": 7})
        if path.endswith("/import-1/complete"):
            return await route.fulfill(json=book(560, "新 PDF", "spine_vertical"))
        if path.endswith("/560/bookshelf"):
            calls.append(("place", request.post_data_json))
            imported_pdf = book(560, "新 PDF", "spine_vertical", 1)
            return await route.fulfill(json=imported_pdf["bookshelf_placement"])
        if path == "/api/linux-do-books/upload":
            calls.append(("epub", request.post_data_buffer))
            imported_ebook = {"id": "uploaded-ebook", "title": "新 EPUB", "author": "", "start_date": "",
                             "format": "epub", "estimated_page_count": 30,
                             "bookshelf_placement": {"shelf_index": 0, "position_index": 1000, "orientation": "spine_vertical"}}
            return await route.fulfill(json=imported_ebook)
        if path == "/api/pdf-documents/library-layout":
            committed_layout = request.post_data_json
            return await route.fulfill(json=committed_layout["items"])
        if path == "/api/pdf-documents" and scope == ["own"] and imported_pdf:
            return await route.fulfill(json=[book(551, "竖放样书", "spine_vertical"), imported_pdf])
        if path == "/api/linux-do-books" and scope == ["own"] and imported_ebook:
            return await route.fulfill(json=[imported_ebook])
        return await route.fallback()

    try:
        await attach(page)
        await page.route(lambda url: urlsplit(url).path.startswith("/api/"), import_fixture)
        await page.goto(BASE + PATH, wait_until="commit")
        area = page.get_by_role("region", name="图书馆藏书")
        await expect(area.locator('[data-pdf-id="551"]')).to_be_visible(timeout=30000)
        await page.get_by_role("searchbox", name="搜索图书").fill("只显示资料夹")
        await expect(area.locator('[data-pdf-id="551"]')).to_have_count(0)
        async with page.expect_request(lambda req: req.url.endswith("/import-1/chunk?offset=0")):
            await drop_files(area, [("fixture.pdf", "application/pdf"), ("fixture.epub", "application/epub+zip")],
                             '[data-layout-key="folder:folder-a"]')
        await expect(page.locator(".bookshelf-import-mask")).to_be_visible()
        await page.locator(".library-bookshelf-select").filter(has_text="共享测试书柜").evaluate("button => button.click()")
        await expect(page.locator(".bookshelf-import-mask")).to_have_count(0)
        await page.get_by_role("searchbox", name="搜索图书").clear()
        await expect(area.locator('[data-pdf-id="553"]')).to_be_visible()
        async with page.expect_response(lambda response: response.url.endswith("/pdf-documents/library-layout")):
            release.set()
        assert first_chunk and first_chunk.post_data_buffer == b"fixture"
        assert calls[0] == ("place", {"bookshelf_id": "own"}), calls
        assert calls[1][0] == "epub" and b'name="bookshelf_id"\r\n\r\nown' in calls[1][1], calls
        assert committed_layout["bookshelf_id"] == "own", committed_layout
        keys = [(item["resource_type"], item["resource_id"]) for item in committed_layout["items"]]
        assert keys.index(("pdf", "560")) + 1 == keys.index(("book_asset", "uploaded-ebook")), keys
        assert keys.index(("book_asset", "uploaded-ebook")) + 1 == keys.index(("folder", "folder-a")), keys
        assert ("pdf", "551") in keys, keys
        await expect(page.get_by_text("已导入 2 本图书", exact=True)).to_have_count(0)
        await expect(area.locator('[data-pdf-id="560"]')).to_have_count(0)
    finally:
        release.set()
        await page.close()


async def verify_collection_commands(browser):
    page = await browser.new_page(viewport={"width": 1200, "height": 850})
    try:
        await attach(page, collection=True)
        await page.goto(BASE + PATH, wait_until="commit")
        shelf = page.locator(".bookshelf-scroll")
        folder = shelf.locator('[data-folder-id="folder-a"]')
        await expect(folder).to_be_visible(timeout=30000)
        await folder.click()
        contents = page.get_by_role("dialog", name="测试文件夹")
        await expect(contents.get_by_role("button", name="删除空资料夹")).to_have_count(0)
        async with page.expect_request(lambda req: req.method == "PUT" and req.url.endswith("/551/folder")) as moving:
            await contents.get_by_role("button", name="取出到当前书层").click()
        assert (await moving.value).post_data_json == {"folder_id": None, "shelf_index": 0}
        await expect(contents.get_by_text("空资料夹", exact=True)).to_be_visible()
        await contents.get_by_role("button", name="删除空资料夹").click()
        confirm = page.get_by_role("dialog", name="删除资料夹")
        await confirm.get_by_role("button", name="确认删除").click()
        await expect(confirm).to_have_count(0)
        await expect(folder).to_have_count(0)

        pdf = shelf.locator('[data-pdf-id="551"]')
        await pdf.click(button="right")
        async with page.expect_request(lambda req: req.method == "PUT" and req.url.endswith("/pdf-documents/bookshelf-layout")) as rotating:
            await page.get_by_role("menuitem", name="旋转").click()
        placements = (await rotating.value).post_data_json["placements"]
        assert len(placements) == 1 and placements[0]["pdf_id"] == 551
        await expect(pdf).to_have_class(re.compile(r"orientation-spine-horizontal"))
        await pdf.click(button="right")
        await page.get_by_role("menuitem", name="删除图书").click()
        remove = page.get_by_role("dialog", name="删除图书")
        await expect(remove.get_by_role("button", name="删除原文件")).to_be_disabled()
        remove_reference = remove.get_by_role("button", name="删除引用")
        await remove_reference.click()
        await expect(remove.get_by_role("alert")).to_have_text("没有权限执行此操作")
        await expect(remove_reference).to_be_enabled()
        async with page.expect_request(lambda req: req.method == "DELETE" and req.url.endswith("/551/my-placement")):
            await remove_reference.click()
        await expect(remove).to_have_count(0)
        await expect(pdf).to_have_count(0)

        row = shelf.locator('[data-shelf-index="0"]')
        await row.click(button="right", position={"x": 480, "y": 118})
        await page.get_by_role("menuitem", name="新建文件夹").click()
        create = page.get_by_role("dialog", name="新建资料夹")
        await create.get_by_label("名称", exact=True).fill("新建的资料夹")
        await create.get_by_role("button", name="新建", exact=True).click()
        await expect(create).to_have_count(0)
        await expect(shelf.locator('[data-folder-id="created-folder"]')).to_contain_text("新建的资料夹")

        for selector, resource, detail in [
            (".linux-do-book-item", "/linux-do-books/fixture-ebook", "阅读进度"),
            (".skill-book-item", "/skill-books/local", "本地 Skill 文件会保留"),
        ]:
            book_item = shelf.locator(selector)
            await book_item.click(button="right")
            await page.get_by_role("menuitem", name="删除图书").click()
            confirm_book = page.get_by_role("dialog", name="删除图书")
            await expect(confirm_book).to_contain_text(detail)
            async with page.expect_request(lambda req: req.method == "DELETE" and req.url.endswith(resource)):
                await confirm_book.get_by_role("button", name="删除", exact=True).click()
            await expect(confirm_book).to_have_count(0)
            await expect(book_item).to_have_count(0)

        await page.get_by_role("button", name="新建书柜", exact=True).click()
        create_shelf = page.get_by_role("dialog", name="新建书柜")
        await create_shelf.get_by_label("名称", exact=True).fill("待删除空书柜")
        await create_shelf.get_by_role("button", name="新建", exact=True).click()
        empty = page.get_by_role("button", name="待删除空书柜")
        await empty.click(button="right")
        await page.get_by_role("menuitem", name="删除书柜").click()
        delete_shelf = page.get_by_role("dialog", name="删除书柜")
        async with page.expect_request(lambda req: req.method == "GET" and
                                       req.url.endswith("/pdf-documents/bookshelves?scope=mine")):
            await delete_shelf.get_by_role("button", name="删除", exact=True).click()
        await expect(empty).to_have_count(0)

        shared = page.get_by_role("button", name="共享测试书柜")
        await shared.click()
        await shelf.locator('[data-pdf-id="555"]').click(button="right")
        await expect(page.get_by_role("menuitem", name="下载供离线阅读")).to_be_visible()
        await expect(page.get_by_role("menuitem", name="复制到我的书柜")).to_have_count(0)
        await page.keyboard.press("Escape")
        await shared.click(button="right")
        await page.get_by_role("menuitem", name="退出共享").click()
        leave = page.get_by_role("dialog", name="退出共享")
        await leave.get_by_role("button", name="取消").click()
        await expect(shared).to_be_visible()
        await shared.click(button="right")
        await page.get_by_role("menuitem", name="退出共享").click()
        async with page.expect_request(lambda req: req.method == "DELETE" and req.url.endswith("/shared/my-access")):
            await leave.get_by_role("button", name="退出", exact=True).click()
        await expect(shared).to_have_count(0)
        await expect(page.get_by_role("button", name="我的测试书柜")).to_have_attribute("aria-current", "page")
    finally:
        await page.close()


async def start_book_drag(page, book, x, y):
    box = await book.bounding_box()
    await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    await page.mouse.down()
    await page.mouse.move(x, y, steps=8)


async def verify_legacy_wall_position(browser):
    page = await browser.new_page(viewport={"width": 1200, "height": 850})
    key = "codeyun.pdf-library.wall-sites.66.own"
    try:
        await attach(page)
        await page.add_init_script(
            "localStorage.setItem(" + json.dumps(key) + ", JSON.stringify({reference: {x: 220, y: 60}}));"
        )
        await page.goto(BASE + PATH, wait_until="commit")
        reference = page.locator('[data-wall-site-id="reference"]')
        await expect(reference).to_have_css("position", "absolute", timeout=30000)
        position = await page.evaluate("key => JSON.parse(localStorage.getItem(key)).reference", key)
        assert position["shelfIndex"] == 0 and 0 < position["xRatio"] < 1 and 0 < position["yRatio"] < 1
        shelf = page.locator(".bookshelf-scroll")
        layer = shelf.locator('[data-wall-shelf-index="0"]')
        width = await layer.evaluate("layer => layer.offsetWidth")
        bounds = await shelf.bounding_box()
        card = await reference.bounding_box()
        await start_book_drag(page, reference, bounds["x"] + bounds["width"] - 6, card["y"] + card["height"] / 2)
        await page.wait_for_function("""([key, originalRatio]) => {
            const ratio = JSON.parse(localStorage.getItem(key)).reference.xRatio;
            return ratio < originalRatio;
        }""", arg=[key, position["xRatio"]])
        await page.evaluate("window.dispatchEvent(new PointerEvent('pointercancel', { pointerId: 1 }))")
        await page.mouse.up()
        resized = await page.evaluate("key => JSON.parse(localStorage.getItem(key)).reference", key)
        new_width = await layer.evaluate("layer => layer.offsetWidth")
        assert new_width > width
        assert abs(resized["xRatio"] * new_width - position["xRatio"] * width) < 1
    finally:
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

            second_row = shelf.locator('[data-shelf-index="1"]')
            target_box = await second_row.bounding_box()
            target_x = target_box["x"] + 480
            target_y = target_box["y"] + 100
            layout_writes = []

            def record_layout_write(request):
                if request.method == "PUT" and request.url.endswith("/api/pdf-documents/library-layout"):
                    layout_writes.append(request.post_data_json)

            page.on("request", record_layout_write)
            await start_book_drag(page, vertical, target_x, target_y)
            await expect(vertical).to_have_class(re.compile(r"\bdragging\b"))
            await expect(second_row.locator(".book-drop-end-marker")).to_be_visible()
            # Chromium assigns pointer ID 1 to its mouse. Cancel before releasing the held button.
            await page.evaluate("window.dispatchEvent(new PointerEvent('pointercancel', { pointerId: 1 }))")
            await expect(shelf.locator(".book-item.dragging")).to_have_count(0)
            await page.mouse.up()
            await expect(vertical).to_be_visible()
            assert not layout_writes, layout_writes

            async with page.expect_request(lambda request: request.method == "PUT" and
                                           request.url.endswith("/api/pdf-documents/library-layout")) as saving:
                await start_book_drag(page, vertical, target_x, target_y)
                await page.mouse.up()
            saved = (await saving.value).post_data_json
            assert saved["bookshelf_id"] == "own"
            assert any(item["resource_id"] == "551" and item["shelf_index"] == 1 for item in saved["items"]), saved
            vertical = second_row.locator('[data-pdf-id="551"]')
            await expect(vertical).to_be_visible()

            folder = row.locator('[data-folder-id="folder-a"]')
            await shelf.evaluate("element => { element.scrollLeft = 0 }")
            folder_box = await folder.bounding_box()
            async with page.expect_request(lambda request: request.method == "PUT" and
                                           request.url.endswith("/api/linux-do-books/fixture-ebook/placement")) as moving:
                await start_book_drag(page, shelf.locator(".linux-do-book-item"),
                                      folder_box["x"] + folder_box["width"] / 2, folder_box["y"] + folder_box["height"] / 2)
                await page.mouse.up()
            assert (await moving.value).post_data_json["folder_id"] == "folder-a"
            await expect(shelf.locator(".linux-do-book-item")).to_have_count(0)

            # Changing shelves while the mouse is held clears the gesture before its eventual release.
            await start_book_drag(page, vertical, target_x, target_y)
            await expect(vertical).to_have_class(re.compile(r"\bdragging\b"))
            shared_tab = page.get_by_role("button", name="共享测试书柜")
            await shared_tab.evaluate("tab => tab.click()")
            await expect(shelf.locator('[data-pdf-id="553"]')).to_be_visible()
            await expect(shelf.locator(".book-item.dragging")).to_have_count(0)
            await page.mouse.up()
            await page.get_by_role("button", name="我的测试书柜").click()
            vertical = shelf.locator('[data-pdf-id="551"]')
            await expect(vertical).to_be_visible()
            assert len(layout_writes) == 1, layout_writes
            page.remove_listener("request", record_layout_write)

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
            shared_box = await shared.bounding_box()
            await start_book_drag(page, shared, shared_box["x"] + 180, shared_box["y"] + 50)
            await expect(shelf.locator(".book-item.dragging")).to_have_count(0)
            await expect(shelf.locator(".book-drop-end-marker")).to_have_count(0)
            await page.mouse.up()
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
            await verify_import_scopes(browser)
            await verify_collection_commands(browser)
            await verify_legacy_wall_position(browser)
        finally:
            await browser.close()
    print("Bookshelf rendering, drag and permission checks passed, including cancellation, shelf changes, scoped import, folder actions and sharing")


if __name__ == "__main__":
    asyncio.run(main())
