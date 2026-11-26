"""Synthetic permission, CAS, undo and navigation regressions for the React sheets routes."""

import asyncio
import os
import re
import sys
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PAGE = "/notes/sheets"
PREFIX = "/api/note-sheets/"
USER = {"id": 14, "username": "sheet-fixture", "nickname": "测试账号", "is_superuser": False}
TITLE = "测试工作簿"


def access(role):
    writable = role == "manager"
    return {"role": role, "capabilities": {
        "can_read": role != "deny", "can_use_local_view": role != "deny", "can_edit_data": writable,
        "can_edit_config": writable, "can_run_sheet_actions": writable, "can_manage_access": writable,
    }}


class Fixture:
    def __init__(self, context):
        self.context = context
        self.calls = []
        self.writes = []
        self.fail_saves = False
        self.version = 7
        self.title = "录入单"
        self.cell = "格子内容"

    def workbook(self, id, detail=False):
        sheets = [self.sheet(301), self.sheet(302)] if id == 201 else [self.sheet(303)]
        result = {"id": id, "title": TITLE if id == 201 else "共享工作簿", "created_at": 1700000000,
                  "updated_at": 1700000000, "owner_user_id": 14 if id == 201 else 72,
                  "sheet_count": len(sheets), "access": access("manager" if id == 201 else "viewer")}
        return {**result, "sheets": sheets} if detail else result

    def sheet(self, id):
        return {"id": id, "title": self.title if id == 301 else "只读单",
                "engine": "handsontable", "scope": "test", "version": self.version if id == 301 else 1,
                "created_at": 1700000000, "updated_at": 1700000000, "parent_workbook_id": 201 if id != 303 else 202,
                "workbook_items": [{"id": 201, "title": TITLE}] if id != 303 else [{"id": 202, "title": "共享工作簿"}],
                "owner_type": "user", "owner_key": "14", "sheet_key": str(id),
                "access": access("manager" if id == 301 else "viewer"),
                "document_json": {"columns": ["名称", "值"], "rows": [[self.cell if id == 301 else "只读数据", "=20+2"]]}}

    async def attach(self, page, allowed=True, signed_in=True):
        items = dict(self.context["flat_items"])
        for key, enabled in [("note-tools", True), ("notes.sheets", allowed)]:
            items[key] = {**items[key], "effective_value": enabled, "visible": enabled}
        subject = {**self.context["subject"], "kind": "user", "is_authenticated": True, "is_superuser": False, "user_id": 14}
        if signed_in:
            await page.add_init_script("localStorage.setItem('token', 'sheet-fixture')")
        await page.route_web_socket("**/api/access/context/events", lambda _: None)
        await page.route_web_socket("**/api/note-sheets/ws/resources/sheet/*", lambda _: None)
        await page.route(re.compile(re.escape(BASE + "/api/") + ".*"), lambda route: route.fulfill(status=404, json={"detail": "Unexpected fixture request"}))
        await page.route("**/api/access/context", lambda route: route.fulfill(json={
            **self.context, "flat_items": items, "subject": subject if route.request.headers.get("authorization") else self.context["subject"],
        }))
        await page.route("**/api/access/context/revision", lambda route: route.fulfill(json={"revision": self.context["navigation_revision"], "user_id": 14}))
        await page.route("**/api/auth/me", lambda route: route.fulfill(json=USER))
        await page.route("**/api/auth/me/navigation-preferences", lambda route: route.fulfill(json={}))
        await page.route(re.compile(re.escape(BASE + PREFIX) + ".*"), self.respond)

    async def respond(self, route):
        request = route.request
        method = request.method
        path = urlsplit(request.url).path.removeprefix(PREFIX)
        self.calls.append((method, path))
        if path == "workbooks":
            return await route.fulfill(json=[self.workbook(201), self.workbook(202)])
        if re.fullmatch(r"workbooks/(201|202)", path):
            return await route.fulfill(json=self.workbook(int(path.rsplit("/", 1)[-1]), True))
        if path == "workbooks/201/access":
            if method == "PUT":
                self.writes.append((path, request.post_data_json))
            return await route.fulfill(json={"resource_type": "workbook", "resource_id": 201, "access": access("manager"), "grants": []})
        match = re.fullmatch(r"sheets/(301|302|303)(/(?:query|cells|patch))?", path)
        if not match:
            return await route.fulfill(status=404, json={"detail": "Unexpected sheet request"})
        id = int(match[1])
        if method == "GET" or match[2] == "/query":
            return await route.fulfill(json=self.sheet(id))
        body = request.post_data_json
        self.writes.append((path, body))
        if id != 301:
            return await route.fulfill(status=403, json={"detail": "Read-only worksheet"})
        if self.fail_saves:
            return await route.fulfill(status=503, json={"detail": "Fixture save failed"})
        if body.get("base_version") != self.version:
            return await route.fulfill(status=409, json={"detail": "Fixture revision mismatch"})
        self.version += 1
        if "title" in body:
            self.title = body["title"]
        if "document_json" in body:
            self.cell = body["document_json"]["rows"][0][0]
        for patch in body.get("ops", body.get("operations", [])):
            if "value" in patch:
                self.cell = patch["value"]
        if match[2] in ("/cells", "/patch"):
            return await route.fulfill(json={"sheet_id": id, "version": self.version, "updated_at": 1700000000})
        return await route.fulfill(json=self.sheet(id))


async def open_book(page, title=TITLE):
    await page.get_by_role("treeitem", name=title).click()
    await expect(page.get_by_role("tab", name=title)).to_have_attribute("aria-selected", "true")


async def edit_cell(page, value):
    await page.locator(".ht_master td").get_by_text("格子内容", exact=True).first.dblclick()
    await page.locator(".handsontableInput:visible").fill(value)
    await page.keyboard.press("Enter")


async def verify_workspace(browser, context):
    page = await browser.new_page(viewport={"width": 1340, "height": 870}, reduced_motion="reduce")
    fixture = Fixture(context)
    await fixture.attach(page)
    script_urls = []
    errors = []
    page.on("request", lambda request: script_urls.append(request.url) if request.resource_type == "script" else None)
    page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
    await page.goto(BASE + PAGE, wait_until="commit")
    await expect(page.get_by_role("heading", name="星云表格")).to_be_visible(timeout=25000)
    assert not any(re.search(r"/(?:startMainApp|mountLegacyApp|mountNoteSheetGrid)[-./]", script) for script in script_urls)
    await page.get_by_role("button", name="共享工作簿 更多操作").click()
    await expect(page.get_by_role("menuitem", name="另存为副本")).to_be_visible()
    await expect(page.get_by_role("menuitem", name="重命名")).to_have_count(0)
    await page.keyboard.press("Escape")

    await page.get_by_role("button", name="测试工作簿 更多操作").click()
    await page.get_by_role("menuitem", name="设置权限").click()
    await page.get_by_label("游客").select_option("viewer")
    await page.get_by_role("dialog").get_by_role("button", name="保存").click()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    assert fixture.writes == [("workbooks/201/access", {"grants": [{"subject_type": "anonymous", "role": "viewer"}]})]

    await open_book(page)
    await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
    await expect(page.locator(".ht_master td").get_by_text("22", exact=True).first).to_be_visible()
    await edit_cell(page, "编辑后内容")
    await expect(page.get_by_text("编辑后内容", exact=True).first).to_be_visible()
    await page.keyboard.press("Control+z")
    await expect(page.get_by_text("格子内容", exact=True).first).to_be_visible()
    await page.get_by_role("tab", name="录入单").click(button="right")
    await page.get_by_role("menuitem", name="重命名", exact=True).click()
    await page.get_by_label("名称", exact=True).fill("改名录入单")
    await page.get_by_role("dialog").get_by_role("button", name="保存").click()
    await expect(page.get_by_role("tab", name="改名录入单")).to_be_visible()
    rename = next(body for path, body in fixture.writes if path == "sheets/301" and body.get("title") == "改名录入单")
    assert rename["title"] == "改名录入单" and 7 < rename["base_version"] < fixture.version, fixture.writes

    await page.get_by_role("tab", name="只读单").click()
    await expect(page.locator(".ht_master td").get_by_text("只读数据", exact=True).first).to_be_visible()
    await page.get_by_role("tab", name="只读单").click(button="right")
    await expect(page.get_by_role("menuitem", name="设置表格")).to_have_count(0)
    await page.keyboard.press("Escape")
    await open_book(page, "共享工作簿")
    await page.get_by_role("tab", name=TITLE).click()
    await expect(page.get_by_role("tab", name="只读单")).to_have_attribute("aria-selected", "true")
    await expect(page).to_have_url(re.compile(r"workbook=201&sheet=302$"))
    await page.reload(wait_until="commit")
    await expect(page.get_by_role("tab", name="只读单")).to_have_attribute("aria-selected", "true", timeout=30000)
    await page.get_by_label("搜索工作簿").fill("共享")
    await expect(page.get_by_role("treeitem")).to_have_count(1)
    await page.get_by_role("button", name="我创建的").click()
    await expect(page.get_by_role("treeitem")).to_have_count(0)
    await page.goto(BASE + PAGE + "/303", wait_until="commit")
    await expect(page.get_by_role("button", name="返回星云表格")).to_be_visible(timeout=25000)
    await expect(page.locator(".ht_master td").get_by_text("只读数据", exact=True).first).to_be_visible(timeout=30000)
    await page.get_by_role("button", name="返回星云表格").click()
    await expect(page).to_have_url(re.compile(r"/notes/sheets(?:\?|$)"))
    assert not errors, errors
    await page.close()


async def verify_leave(browser, context, legacy):
    page = await browser.new_page(viewport={"width": 1340, "height": 870}, reduced_motion="reduce")
    fixture = Fixture(context)
    await fixture.attach(page)
    start = "/workbook/201?ui=2" if legacy else "/"
    await page.goto(BASE + start, wait_until="commit")
    sheets_link = page.get_by_role("link", name="星云表格", exact=True)
    if not await sheets_link.is_visible():
        await page.get_by_role("button", name="笔记工具", exact=True).click()
    await sheets_link.click()
    await expect(page).to_have_url(BASE + PAGE, timeout=30000)
    await open_book(page)
    await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
    fixture.fail_saves = True
    await edit_cell(page, "暂存修改")

    await page.get_by_role("button", name="关闭 测试工作簿").click()
    await expect(page.get_by_role("alert").filter(has_text="本地草稿已保留")).to_be_visible()
    await expect(page.get_by_role("tab", name=TITLE)).to_have_attribute("aria-selected", "true")
    await page.get_by_role("treeitem", name="共享工作簿").click()
    await expect(page.get_by_role("alert").filter(has_text="本地草稿已保留")).to_be_visible()
    await expect(page.get_by_role("tab", name="共享工作簿")).to_have_count(0)
    await page.get_by_role("button", name="文件", exact=True).first.click()
    await page.get_by_role("menuitem", name="回收站", exact=True).click()
    await expect(page.get_by_role("alert").filter(has_text="本地草稿已保留")).to_be_visible()
    await expect(page).to_have_url(re.compile(r"/notes/sheets\?workbook=201"))
    await page.evaluate("history.back()")
    await expect(page.get_by_role("alert").filter(has_text="本地草稿已保留")).to_be_visible()
    await expect(page).to_have_url(re.compile(r"/notes/sheets\?workbook=201"))

    fixture.fail_saves = False
    await page.get_by_role("button", name="关闭 测试工作簿").click()
    await expect(page.get_by_role("tab", name=TITLE)).to_have_count(0)
    await expect(page).to_have_url(BASE + PAGE)
    await page.close()


async def verify_public_sheet(browser, context):
    page = await browser.new_page(viewport={"width": 1340, "height": 870}, reduced_motion="reduce")
    fixture = Fixture(context)
    await fixture.attach(page, allowed=False, signed_in=False)
    scripts = []
    page.on("request", lambda request: scripts.append(request.url) if request.resource_type == "script" else None)

    async def require_login(route):
        if route.request.headers.get("authorization") != "Bearer sheet-fixture":
            return await route.fulfill(status=403, json={"detail": "Login required"})
        return await fixture.respond(route)

    await page.route(re.compile(r"/api/note-sheets/sheets/301(?:\?|$)"), require_login)
    await page.route("**/api/auth/login/json", lambda route: route.fulfill(json={"access_token": "sheet-fixture"}))
    await page.route("**/api/attendance/independent/sheets/309", lambda route: route.fulfill(json={
        "id": 309, "title": "考勤分享表", "engine": "handsontable", "version": 1, "updated_at": 1700000000,
        "workbook_id": 219, "workbook_title": "考勤工作簿",
        "document_json": {"columns": ["名称"], "rows": [["考勤只读数据"]]},
    }))
    async def independent_book(route):
        if route.request.url.endswith("/sheets/309"):
            return await route.fulfill(json={
                "id": 309, "title": "考勤分享表", "engine": "handsontable", "version": 1, "updated_at": 1700000000,
                "workbook_id": 219, "workbook_title": "考勤工作簿",
                "document_json": {"columns": ["名称"], "rows": [["考勤只读数据"]]},
            })
        return await route.fulfill(json={
            "id": 219, "title": "考勤工作簿", "created_at": 1700000000, "updated_at": 1700000000,
            "sheet_count": 1, "sheets": [{"id": 309, "title": "考勤分享表", "created_at": 1700000000,
                "updated_at": 1700000000, "scope": "attendance", "engine": "handsontable", "version": 1}],
        })
    await page.route(re.compile(r"/api/attendance/independent/workbooks/219(?:$|/sheets/309$)"), independent_book)
    await page.route("**/api/note-sheets/workbooks/211", lambda route: route.fulfill(status=403, json={"detail": "Denied workbook"}))
    try:
        await page.goto(BASE + "/sheet/303?ui=1", wait_until="commit")
        readonly = page.locator(".ht_master td").get_by_text("只读数据", exact=True).first
        await expect(readonly).to_be_visible(timeout=30000)
        await readonly.dblclick()
        await expect(page.locator(".handsontableInput:visible")).to_have_count(0)
        assert not fixture.writes
        assert not any(re.search(r"/(?:mountResourceContent|mountLegacyApp)[-./]", script) for script in scripts), scripts
        await page.get_by_role("button", name="回到工作簿", exact=True).click()
        await expect(page).to_have_url(re.compile(r"/workbook/202\?sheet=303&ui=1$"))
        await expect(page.get_by_role("tab", name="只读单")).to_be_visible()
        await page.get_by_role("button", name="共享工作簿 工作簿操作").click()
        await expect(page.get_by_role("menuitem", name="重命名")).to_have_count(0)
        await page.get_by_role("menuitem", name="导出.xlsx").click()
        export = page.get_by_role("dialog", name="登录后导出")
        await expect(export).to_be_visible()
        await export.get_by_role("button", name="取消").click()

        await page.goto(BASE + "/kq5034/sheet/309?ui=1", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("考勤只读数据", exact=True).first).to_be_visible(timeout=30000)
        await page.get_by_role("button", name="回到工作簿", exact=True).click()
        await expect(page).to_have_url(re.compile(r"/kq5034/workbook/219\?sheet=309&ui=1$"))
        await expect(page.get_by_role("tab", name="考勤分享表")).to_be_visible()
        await expect(page.locator(".ht_master td").get_by_text("考勤只读数据", exact=True).first).to_be_visible()

        await page.goto(BASE + "/workbook/999?sheet=303&ui=1", wait_until="commit")
        await expect(page).to_have_url(re.compile(r"/workbook/202\?sheet=303&ui=1$"))
        await expect(readonly).to_be_visible()

        await page.goto(BASE + "/workbook/211?sheet=303&ui=1", wait_until="commit")
        await expect(page).to_have_url(BASE + "/sheet/303?ui=1")
        await expect(readonly).to_be_visible()

        await page.goto(BASE + "/sheet/301?ui=0", wait_until="commit")
        access_panel = page.get_by_role("region", name="没有权限访问该工作表")
        await expect(access_panel).to_be_visible(timeout=30000)
        await expect(page.locator(".ht_master td")).to_have_count(0)
        await access_panel.get_by_label("用户名", exact=True).fill(USER["username"])
        await access_panel.get_by_label("密码", exact=True).fill("fixture-password")
        await access_panel.get_by_role("button", name="登录后重试").click()
        await expect(access_panel).to_have_count(0)
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        await expect(page).to_have_url(BASE + "/sheet/301?ui=0")

        await page.goto(BASE + "/workbook/201?sheet=301", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        fixture.fail_saves = True
        await edit_cell(page, "分享页未保存")
        await page.get_by_role("tab", name="只读单").click()
        await expect(page.get_by_role("alert").filter(has_text="本地草稿已保留")).to_be_visible()
        await expect(page).to_have_url(BASE + "/workbook/201?sheet=301")
        fixture.fail_saves = False
        await page.get_by_role("tab", name="只读单").click()
        await expect(page).to_have_url(BASE + "/workbook/201?sheet=302")
        await expect(readonly).to_be_visible()
    finally:
        await page.close()


async def main():
    backend = os.environ.get("CODEYUN_BROWSER_TEST_API_BASE", BASE).rstrip("/")
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            context_page = await browser.new_page()
            response = await context_page.request.get(backend + "/api/access/context")
            assert response.ok
            context = await response.json()
            await context_page.close()
            await verify_workspace(browser, context)
            print("Workbook layout, permissions, worksheet undo and CAS passed", flush=True)

            denied = await browser.new_page()
            fixture = Fixture(context)
            await fixture.attach(denied, allowed=False)
            for path in (PAGE, PAGE + "/301"):
                await denied.goto(BASE + path, wait_until="commit")
                await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=25000)
            assert not fixture.calls, fixture.calls
            await denied.close()
            await verify_public_sheet(browser, context)
            await verify_leave(browser, context, legacy=False)
            await verify_leave(browser, context, legacy=True)
        finally:
            await browser.close()
    print("Direct and shared-link entry retained unsaved workbook state on failed push and pop")


if __name__ == "__main__":
    asyncio.run(main())
