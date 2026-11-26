"""Synthetic permission, CAS, undo and navigation regressions for the React sheets routes."""

import asyncio
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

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
        self.fail_grants = False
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
            origin = json.dumps(f"{urlsplit(BASE).scheme}://{urlsplit(BASE).netloc}")
            await page.add_init_script(
                f"if (window === window.top && location.origin === {origin}) localStorage.setItem('token', 'sheet-fixture')"
            )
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
        if path in ("workbooks/201/access", "sheets/301/access"):
            if method == "PUT":
                self.writes.append((path, request.post_data_json))
                if self.fail_grants:
                    return await route.fulfill(status=403, json={"detail": "当前账号不能修改权限"})
            collection, resource_id, _ = path.split("/")
            return await route.fulfill(json={"resource_type": "workbook" if collection == "workbooks" else "sheet",
                                             "resource_id": int(resource_id), "access": access("manager"), "grants": []})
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
    assert any(re.search(r"/mountHandsontable[-./]", script) for script in script_urls)
    assert not any(re.search(r"vue-handsontable|@handsontable_vue3", script) for script in script_urls)
    formula = page.get_by_role("textbox", name="公式栏")
    original = page.locator(".ht_master td").get_by_text("格子内容", exact=True).first
    await original.click()
    await expect(formula).to_have_value("格子内容")
    await formula.fill("=10+11")
    await formula.press("Escape")
    await expect(formula).to_have_value("格子内容")
    await expect(original).to_be_visible()
    assert len(fixture.writes) == 1, fixture.writes
    calculated = page.locator(".ht_master td").get_by_text("22", exact=True).first
    await formula.fill("=")
    await calculated.click()
    await expect(formula).to_have_value("=B2")
    await formula.press("Escape")
    await formula.fill("=40+2")
    await formula.press("Enter")
    await expect(page.locator(".ht_master td").get_by_text("42", exact=True)).to_be_visible()
    await formula.fill("格子内容")
    await formula.press("Enter")
    await expect(original).to_be_visible()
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
    await page.add_init_script("""() => {
        if (location.pathname !== '/sheet/303') return
        localStorage.setItem('notes.sheet.303.page.1.size.50.draft.v3', JSON.stringify({
            version: 1, sheetVersion: 1, updatedAt: Date.now(), title: '未授权草稿',
            document: {columns: ['名称', '值'], rows: [['仅本地草稿', '=20+2']]},
            pageState: {paginationEnabled: false, page: 1, pageSize: 50, rowOffset: 0, loadedRowCount: 1},
        }))
    }""")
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
        sheet_path = "/sheet/303?ui=1&from=workbook#return"
        await page.goto(BASE + sheet_path, wait_until="commit")
        readonly = page.locator(".ht_master td").get_by_text("只读数据", exact=True).first
        await expect(readonly).to_be_visible(timeout=30000)
        await expect(page.get_by_text("仅本地草稿", exact=True)).to_have_count(0)
        await readonly.dblclick()
        await expect(page.locator(".handsontableInput:visible")).to_have_count(0)
        formula = page.get_by_role("textbox", name="公式栏")
        await expect(formula).to_have_value("只读数据")
        await expect(formula).to_have_attribute("readonly", "")
        trigger = page.get_by_role("button", name="打开工作表菜单")
        await trigger.press("Enter")
        await expect(page.get_by_role("button", name="导出.xlsx", exact=True)).to_be_focused()
        await page.keyboard.press("Escape")
        await expect(trigger).to_be_focused()
        await trigger.dispatch_event("pointerdown", {"pointerType": "touch", "pointerId": 1, "isPrimary": True, "bubbles": True})
        await expect(trigger).to_have_attribute("aria-expanded", "true")
        await trigger.dispatch_event("pointerup", {"pointerType": "touch", "pointerId": 1, "isPrimary": True, "bubbles": True})
        await readonly.click()
        await expect(trigger).to_have_attribute("aria-expanded", "false")
        await trigger.click(button="right")
        await expect(trigger).to_have_attribute("aria-expanded", "true")
        await expect(page.get_by_role("button", name="设置权限", exact=True)).to_have_count(0)
        await expect(page.get_by_role("button", name="设置表格", exact=True)).to_have_count(0)
        assert ("GET", "sheets/303/access") not in fixture.calls
        assert not fixture.writes
        assert not any(re.search(r"/(?:mountResourceContent|mountLegacyApp)[-./]", script) for script in scripts), scripts
        await page.locator(".sheet-workspace-view-link-menu").get_by_role("button", name="导出.xlsx", exact=True).click()
        sheet_export = page.get_by_role("dialog", name="登录后导出")
        await sheet_export.get_by_role("button", name="去登录").click()
        await expect(page).to_have_url(re.compile(r"/login\?"))
        assert parse_qs(urlsplit(page.url).query).get("redirect") == [sheet_path]
        await page.go_back(wait_until="commit")
        await expect(page).to_have_url(BASE + sheet_path)
        await expect(readonly).to_be_visible(timeout=30000)
        assert not fixture.writes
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

        sheet_menu = page.get_by_role("button", name="打开工作表菜单")
        await sheet_menu.click()
        await page.get_by_role("button", name="设置表格", exact=True).click()
        settings = page.get_by_role("dialog", name="设置表格")
        row_marker = settings.get_by_label("行标", exact=True)
        await expect(row_marker).to_be_visible()
        original_marker = await row_marker.input_value()
        await row_marker.select_option("global" if original_marker == "none" else "none")
        await page.keyboard.press("Escape")
        await expect(settings).to_have_count(0)
        await sheet_menu.click()
        await page.get_by_role("button", name="设置表格", exact=True).click()
        await expect(row_marker).to_have_value(original_marker)
        await page.keyboard.press("Escape")
        assert not fixture.writes

        await sheet_menu.click()
        await page.get_by_role("button", name="设置权限", exact=True).click()
        grants = page.get_by_role("dialog", name="设置权限：录入单")
        await grants.get_by_label("游客").select_option("viewer")
        await grants.get_by_role("button", name="添加").click()
        await grants.get_by_label("指定用户", exact=True).fill("sheet-reviewer")
        await grants.get_by_label("用户权限").select_option("editor")
        fixture.fail_grants = True
        await grants.get_by_role("button", name="保存").click()
        await expect(grants.get_by_role("alert")).to_contain_text("当前账号不能修改权限")
        await expect(grants.get_by_label("指定用户", exact=True)).to_have_value("sheet-reviewer")
        fixture.fail_grants = False
        await grants.get_by_role("button", name="保存").click()
        await expect(grants).to_have_count(0)
        assert fixture.writes[-1] == ("sheets/301/access", {"grants": [
            {"subject_type": "anonymous", "role": "viewer"},
            {"subject_type": "user", "username": "sheet-reviewer", "role": "editor"},
        ]})

        await page.goto(BASE + "/workbook/201?sheet=301&ui=0", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        previous_sheet = "/workbook/201?sheet=302&ui=0"
        # Prepare two same-document history entries for the chrome-free shared view.
        await page.evaluate("""previous => {
            const state = history.state
            history.replaceState({...state, current: previous, position: state.position - 1, forward: state.current}, '', previous)
            history.pushState({...state, back: previous}, '', state.current)
        }""", previous_sheet)
        access_requested = asyncio.Event()
        release_access = asyncio.Event()

        async def delay_access(route):
            access_requested.set()
            await release_access.wait()
            await fixture.respond(route)

        access_url = "**/api/note-sheets/sheets/301/access"
        await page.route(access_url, delay_access)
        try:
            await sheet_menu.click()
            await page.get_by_role("button", name="设置权限", exact=True).click()
            await asyncio.wait_for(access_requested.wait(), timeout=10)
            await expect(grants.get_by_role("status")).to_be_visible()
            await page.evaluate("history.back()")
            await expect(page).to_have_url(BASE + previous_sheet)
            await expect(readonly).to_be_visible()
            await expect(grants).to_have_count(0)
        finally:
            release_access.set()
            await page.unroute(access_url, delay_access)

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


async def verify_defined_names(browser, context):
    page = await browser.new_page(viewport={"width": 1340, "height": 870})
    fixture = Fixture(context)
    await fixture.attach(page)
    writes, reads = [], []
    active_names = []
    late_read_started, release_late_read = asyncio.Event(), asyncio.Event()

    async def defined_names(route):
        nonlocal active_names
        request = route.request
        if request.method == "GET":
            reads.append(request.url)
            if len(reads) == 1:
                return await route.fulfill(status=503, json={"detail": "名称暂时无法读取"})
            if len(reads) == 3:
                late_read_started.set()
                await release_late_read.wait()
        else:
            writes.append(request.post_data_json)
            for scope in writes[-1]["worksheets"]:
                if scope["sheet_id"] != 301:
                    return await route.fulfill(status=403, json={"detail": "只能修改有配置权限的工作表"})
                if scope["sheet_version"] != fixture.version:
                    return await route.fulfill(status=409, json={"detail": "表格版本已变化"})
                active_names = scope["names"]
                fixture.version += 1
        workbook = writes[-1]["names"] if writes else []
        return await route.fulfill(json={
            "workbook": workbook, "worksheet": active_names, "effective": workbook,
            "worksheets": [
                {"sheet_id": 301, "sheet_title": "录入单", "sheet_version": fixture.version, "names": active_names},
                {"sheet_id": 302, "sheet_title": "只读单", "sheet_version": 1, "names": []},
            ],
        })

    await page.route("**/api/note-sheets/workbooks/201/defined-names", defined_names)
    try:
        await page.goto(BASE + "/workbook/201?sheet=301&ui=1", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        await page.get_by_role("button", name=f"{TITLE} 工作簿操作").click()
        await page.get_by_role("menuitem", name="名称管理器").click()
        dialog = page.get_by_role("dialog", name="名称管理器")
        save = dialog.get_by_role("button", name="保存", exact=True)
        await expect(dialog.get_by_role("alert")).to_have_text("名称暂时无法读取")
        await expect(save).to_have_count(0)
        await dialog.get_by_role("button", name="重试").click()
        add = dialog.get_by_role("button", name="新增名称")
        await add.click()
        name, formula = dialog.get_by_role("textbox", name="名称", exact=True), dialog.get_by_role("textbox", name="公式")
        await name.nth(0).fill("A1")
        await formula.nth(0).fill("42")
        await save.click()
        await expect(dialog.get_by_role("alert")).to_contain_text("名称不合法")
        await name.nth(0).fill("ratio_current")
        await add.click()
        await name.nth(1).fill("RATIO_CURRENT")
        await formula.nth(1).fill("=12")
        await save.click()
        await expect(dialog.get_by_role("alert")).to_contain_text("同一作用域内名称重复")
        assert not writes
        await dialog.get_by_role("combobox", name="作用域").nth(1).select_option("worksheet:301")
        await save.click()
        await expect(dialog).to_have_count(0)
        assert len(writes) == 1 and writes[0]["names"][0]["formula"] == "=42", writes
        assert writes[0]["worksheets"][0]["names"][0]["formula"] == "=12"
        assert [scope["sheet_id"] for scope in writes[0]["worksheets"]] == [301]

        await page.evaluate("""() => {
            const state = history.state
            const previous = '/workbook/201?sheet=302&ui=1'
            history.replaceState({...state, current: previous, position: state.position - 1, forward: state.current}, '', previous)
            history.pushState({...state, back: previous}, '', state.current)
        }""")
        await page.get_by_role("button", name=f"{TITLE} 工作簿操作").click()
        await page.get_by_role("menuitem", name="名称管理器").click()
        await asyncio.wait_for(late_read_started.wait(), timeout=10)
        await page.evaluate("history.back()")
        await expect(page.locator(".ht_master td").get_by_text("只读数据", exact=True).first).to_be_visible()
        await expect(dialog).to_have_count(0)
        release_late_read.set()

        await page.goto(BASE + "/workbook/202?sheet=303&ui=1", wait_until="commit")
        await expect(page.get_by_role("button", name="共享工作簿 工作簿操作")).to_be_visible(timeout=30000)
        await page.get_by_role("button", name="共享工作簿 工作簿操作").click()
        await expect(page.get_by_role("menuitem", name="名称管理器")).to_have_count(0)
        assert len(reads) == 3 and len(writes) == 1
    finally:
        release_late_read.set()
        await page.close()


async def verify_pagination(browser, context):
    page = await browser.new_page(viewport={"width": 1340, "height": 870})
    fixture = Fixture(context)
    await fixture.attach(page)
    loaded_pages = []

    async def paged_sheet(route):
        if route.request.method != "GET":
            return await fixture.respond(route)
        query = parse_qs(urlsplit(route.request.url).query)
        number = int(query.get("page", [1])[0])
        loaded_pages.append(number)
        data = fixture.sheet(301)
        data["document_json"]["rows"] = [[fixture.cell if number == 1 else f"第{number}页数据", "=20+2"]]
        data["document_json"]["view_settings"] = {"pagination": {"enabled": True, "page_size": 1}}
        data["pagination"] = {
            "page": number, "page_size": 1, "page_count": 3, "total_rows": 3,
            "row_offset": number - 1, "loaded_row_count": 1,
        }
        return await route.fulfill(json=data)

    await page.route(re.compile(r"/api/note-sheets/sheets/301(?:\?|$)"), paged_sheet)
    try:
        await page.goto(BASE + "/sheet/301?ui=0", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        pager = page.get_by_role("navigation", name="分页")
        next_page = pager.get_by_role("button", name="下一页")
        await expect(pager.get_by_role("button", name="当前页 1，共 3 页")).to_be_visible()
        fixture.fail_saves = True
        await edit_cell(page, "当前页未保存")
        await next_page.click()
        await expect(page.get_by_text("表格尚未保存，请重试；本地草稿已保留", exact=True).first).to_be_visible()
        await expect(pager.get_by_role("button", name="当前页 1，共 3 页")).to_be_visible()
        assert 2 not in loaded_pages, loaded_pages

        fixture.fail_saves = False
        await next_page.click()
        await expect(page.locator(".ht_master td").get_by_text("第2页数据", exact=True).first).to_be_visible()
        await pager.get_by_role("button", name="当前页 2，共 3 页").press("Enter")
        jump = pager.get_by_role("textbox", name="当前页，共 3 页")
        await jump.fill("3")
        await jump.press("Enter")
        await expect(page.locator(".ht_master td").get_by_text("第3页数据", exact=True).first).to_be_visible()
        await expect(next_page).to_be_disabled()
        assert loaded_pages[-2:] == [2, 3], loaded_pages
    finally:
        await page.close()


async def verify_cell_links_and_formatting(browser, context):
    class RichTextFixture(Fixture):
        def sheet(self, id):
            result = super().sheet(id)
            result["document_json"]["cell_meta"] = {"0:0": {"cell_type": "rich_text"}}
            return result

    async def open_link_editor(page, cell):
        await cell.click(button="right")
        await page.get_by_text("打开超链接", exact=True).hover()
        await page.locator(".htContextMenu:visible").get_by_text("设置", exact=True).last.click()
        dialog = page.get_by_role("dialog", name="设置超链接")
        await expect(dialog).to_be_visible()
        return dialog

    def saved_patch(response):
        return response.ok and urlsplit(response.url).path.endswith("/sheets/301/patch")

    def latest_meta(fixture):
        patch = next(body for path, body in reversed(fixture.writes) if path == "sheets/301/patch")
        return next(op["meta"] for op in patch["ops"] if op["op"] == "set-cell-meta")

    page = await browser.new_page()
    fixture = RichTextFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/301", wait_until="commit")
        cell = page.locator(".ht_master td").get_by_text("格子内容", exact=True).first
        await expect(cell).to_be_visible(timeout=30000)
        dialog = await open_link_editor(page, cell)
        address = dialog.get_by_role("textbox", name="链接地址")
        await address.fill("javascript:void(0)")
        await address.press("Enter")
        await expect(dialog.get_by_role("alert")).to_have_text("请输入有效的链接地址")
        assert not fixture.writes
        await address.fill("https://example.test/")
        async with page.expect_response(saved_patch):
            await address.press("Enter")
        await expect(dialog).not_to_be_visible()
        assert latest_meta(fixture)["link"] == {"url": "https://example.test/"}

        dialog = await open_link_editor(page, cell)
        await expect(address).to_have_value("https://example.test/")
        await dialog.get_by_role("button", name="清空链接").click()
        async with page.expect_response(saved_patch):
            await dialog.get_by_role("button", name="保存").click()
        await expect(dialog).not_to_be_visible()
        assert "link" not in latest_meta(fixture)

        await cell.dblclick()
        editor = page.locator(".sheet-rich-text-cell-editor")
        await expect(editor).to_be_visible()
        await editor.evaluate("""editor => {
            const text = editor.querySelector('.sheet-rich-text-segment').firstChild
            const range = new Range()
            range.setStart(text, 1)
            range.setEnd(text, 3)
            const selection = getSelection()
            selection.removeAllRanges()
            selection.addRange(range)
        }""")
        toolbar = page.get_by_role("toolbar", name="富文本格式")
        await expect(toolbar).to_be_visible()
        async with page.expect_response(saved_patch):
            await toolbar.get_by_role("button", name="加粗").click()
        span = latest_meta(fixture)["rich_text"]["spans"][0]
        assert span["start"] == 1 and span["end"] == 3 and span["style"]["bold"], span

        await toolbar.get_by_role("button", name="选择文字颜色").click()
        palette = page.get_by_role("dialog", name="选择文字颜色")
        await expect(palette).to_be_visible()
        swatch = palette.get_by_role("group", name="预设色板").get_by_role("button").nth(7)
        async with page.expect_response(saved_patch):
            await swatch.click()
        span = latest_meta(fixture)["rich_text"]["spans"][0]
        assert span["start"] == 1 and span["end"] == 3 and span["style"].get("text_color"), span
        await page.keyboard.press("Escape")
        await expect(palette).not_to_be_visible()
        if await editor.is_visible():
            await editor.press("Escape")
        await expect(editor).not_to_be_visible()

        await cell.dblclick()
        await expect(editor).to_be_focused()
        await editor.press("End")
        cell_before_typing = fixture.cell
        await page.keyboard.type("AB")
        await expect(editor).to_have_text("格子内容AB")
        await editor.press("Shift+Enter")
        cdp = await page.context.new_cdp_session(page)
        try:
            await cdp.send("Input.imeSetComposition", {"text": "中", "selectionStart": 1, "selectionEnd": 1})
            await expect(editor).to_have_text("格子内容AB 中")
            assert fixture.cell == cell_before_typing, (fixture.cell, cell_before_typing, fixture.writes[-2:])
            await cdp.send("Input.insertText", {"text": "中文"})
        finally:
            await cdp.detach()
        await editor.evaluate("""editor => {
            const clipboardData = new DataTransfer()
            clipboardData.setData('text/html', '<b>HTML 版本</b>')
            clipboardData.setData('text/plain', '原文')
            editor.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles: true, cancelable: true }))
        }""")
        expected_text = "格子内容AB\n中文原文"
        actual_text = await editor.inner_text()
        assert actual_text == expected_text, repr(actual_text)
        assert fixture.cell == cell_before_typing
        async with page.expect_response(saved_patch):
            await editor.press("Enter")
        await expect(editor).not_to_be_visible()
        assert fixture.cell == expected_text
    finally:
        await page.close()

    page = await browser.new_page()
    fixture = RichTextFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/302", wait_until="commit")
        cell = page.locator(".ht_master td").get_by_text("只读数据", exact=True).first
        await expect(cell).to_be_visible(timeout=30000)
        await cell.click(button="right")
        await expect(page.get_by_text("打开超链接", exact=True)).not_to_be_visible()
        await page.keyboard.press("Escape")
        await cell.dblclick()
        await expect(page.locator(".sheet-rich-text-cell-editor")).not_to_be_visible()
        await expect(page.get_by_role("toolbar", name="富文本格式")).not_to_be_visible()
        assert not fixture.writes
    finally:
        await page.close()


async def verify_row_detail_and_excel_import(browser, context):
    class ImportFixture(Fixture):
        def __init__(self, context):
            super().__init__(context)
            self.title = "报名表"
            self.imports = []

        def sheet(self, id):
            result = super().sheet(id)
            result["document_json"]["rows"][0][1] = "导入excel"
            return result

        async def respond(self, route):
            request = route.request
            if urlsplit(request.url).path != PREFIX + "sheets/301/import-excel-reset":
                return await super().respond(route)
            self.imports.append(request.post_data_buffer)
            self.version += 1
            self.cell = "导入后的内容"
            return await route.fulfill(json={
                "sheet": self.sheet(301), "imported_count": 1, "skipped_duplicate_count": 0,
                "removed_existing_row_count": 0, "extra_columns": [], "warnings": [],
            })

    async def open_row(page, text):
        cell = page.locator(".ht_master td").get_by_text(text, exact=True).first
        await expect(cell).to_be_visible(timeout=30000)
        await page.locator('td[data-sheet-row-marker="1"]:visible').last.click(button="right")
        await page.get_by_text("单独显示此条", exact=True).click()
        dialog = page.get_by_role("dialog", name="第 2 行")
        await expect(dialog).to_be_visible()
        return dialog

    def cell_save(response):
        return response.request.method != "GET" and urlsplit(response.url).path.startswith(PREFIX + "sheets/301")

    page = await browser.new_page(viewport={"width": 1200, "height": 800})
    fixture = ImportFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/301", wait_until="commit")
        row = await open_row(page, "格子内容")
        name = row.get_by_role("textbox", name="名称")
        await expect(name).to_have_value("格子内容")
        await expect(row.get_by_role("textbox", name="值")).not_to_be_visible()
        async with page.expect_response(lambda response: cell_save(response) and response.ok):
            await name.fill("行详情已编辑")
        assert fixture.cell == "行详情已编辑"

        heading = row.get_by_role("heading")
        start = await heading.bounding_box()
        await page.mouse.move(start["x"] + 25, start["y"] + 8)
        await page.mouse.down()
        await page.mouse.move(start["x"] + 65, start["y"] + 28)
        await page.mouse.up()
        assert abs((await heading.bounding_box())["x"] - start["x"] - 40) <= 1

        bounds = await row.bounding_box()
        await page.mouse.move(bounds["x"] + bounds["width"] - 4, bounds["y"] + bounds["height"] - 4)
        await page.mouse.down()
        await page.mouse.move(bounds["x"] + bounds["width"] - 64, bounds["y"] + bounds["height"] - 44, steps=3)
        await page.mouse.up()
        resized = await row.bounding_box()
        assert resized["width"] <= bounds["width"] - 50 and resized["height"] <= bounds["height"] - 30

        fixture.fail_saves = True
        async with page.expect_response(lambda response: cell_save(response) and response.status == 503):
            await name.fill("未同步的草稿")
        await row.get_by_role("button", name="关闭").click()
        await expect(row).not_to_be_visible()
        reopened = await open_row(page, "未同步的草稿")
        assert abs((await reopened.bounding_box())["width"] - resized["width"]) <= 1
        await reopened.get_by_role("button", name="关闭").click()
        await page.locator(".ht_master td").get_by_text("未同步的草稿", exact=True).first.click()
        await page.get_by_role("button", name="导入excel", exact=True).last.click(position={"x": 12, "y": 8})
        importer = page.get_by_role("dialog", name="导入 Excel")
        append = importer.get_by_role("button", name="添加新表数据")
        await expect(append).to_be_disabled()
        await expect(importer.get_by_role("button", name="按名单同步并保留已有信息")).to_be_visible()
        await importer.get_by_label("Excel 文件").set_input_files({
            "name": "registration.xlsx", "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "buffer": b"fixture workbook",
        })
        await importer.get_by_role("textbox", name="补充说明").fill("保留已有记录")
        await append.click()
        await expect(importer.get_by_role("alert")).to_contain_text("草稿已保留")
        assert not fixture.imports

        fixture.fail_saves = False
        async with page.expect_response(lambda response: "/import-excel-reset" in response.url and response.ok):
            await append.click()
        await expect(importer).not_to_be_visible()
        assert len(fixture.imports) == 1
        payload = fixture.imports[0]
        assert b'name="mode"\r\n\r\nappend' in payload
        assert b'name="base_version"\r\n\r\n' + str(fixture.version - 1).encode() in payload
        assert b'filename="registration.xlsx"' in payload and "保留已有记录".encode() in payload
        await expect(page.locator(".ht_master td").get_by_text("导入后的内容", exact=True).first).to_be_visible()
    finally:
        await page.close()

    viewer = await browser.new_page()
    fixture = ImportFixture(context)
    await fixture.attach(viewer)
    try:
        await viewer.goto(BASE + PAGE + "/302", wait_until="commit")
        row = await open_row(viewer, "只读数据")
        await expect(row.get_by_text("只读数据", exact=True)).to_be_visible()
        await expect(row.get_by_role("textbox")).to_have_count(0)
        await viewer.keyboard.press("Escape")
        await expect(row).not_to_be_visible()
        await expect(viewer.get_by_role("button", name="导入excel", exact=True).last).to_be_disabled()
        assert not fixture.writes and not fixture.imports
    finally:
        await viewer.close()

    class RegistrationFixture(Fixture):
        def sheet(self, id):
            result = super().sheet(id)
            headers = ["姓名", "提交时间", "备注"]
            result["title"] = "报名表"
            result["document_json"] = {
                "columns": headers,
                "grid_rows": [["", "新增学员", "导入excel"], headers, [self.cell, "", ""]],
                "field_row_index": 1,
                "data_start_row": 2,
                "cell_meta": {
                    "0:1": {"action": {"type": "registration_add_student"}},
                    "0:2": {"action": {"type": "excel_import_reset"}},
                },
            }
            return result

    page = await browser.new_page()
    fixture = RegistrationFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/301", wait_until="commit")
        add_student = page.get_by_role("button", name="新增学员", exact=True).last
        await expect(add_student).to_be_visible(timeout=30000)
        await add_student.click()
        registration = page.get_by_role("dialog", name="新增学员")
        await expect(registration).to_be_visible()
        await registration.get_by_role("textbox", name="姓名").fill("新增测试学员")
        assert not fixture.writes
        async with page.expect_response(lambda response: cell_save(response) and response.ok):
            await registration.get_by_role("button", name="确认新增").click()
        await expect(registration).not_to_be_visible()
        await expect(page.locator(".ht_master td").get_by_text("新增测试学员", exact=True).first).to_be_visible()
    finally:
        await page.close()


async def verify_format_dialogs(browser, context):
    class FormatFixture(Fixture):
        def sheet(self, id):
            result = super().sheet(id)
            result["document_json"]["column_configs"] = {
                "名称": {"align": "left", "allow_empty": False},
                "值": {"align": "right"},
            }
            return result

    def saved_patch(response):
        return response.ok and urlsplit(response.url).path == PREFIX + "sheets/301/patch"

    page = await browser.new_page(viewport={"width": 1200, "height": 800})
    fixture = FormatFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/301", wait_until="commit")
        cell = page.locator(".ht_master td").get_by_text("格子内容", exact=True).first
        await expect(cell).to_be_visible(timeout=30000)
        first = page.locator('.ht_clone_top th[data-sheet-header-column="0"]').first
        second = page.locator('.ht_clone_top th[data-sheet-header-column="1"]').first
        await first.click()
        await second.click(modifiers=["Shift"])
        await second.click(button="right")
        await page.get_by_text("设置字段", exact=True).click()
        columns = page.get_by_role("dialog", name="设置字段：已选 2 个字段")
        await expect(columns.locator('select[aria-label="内容对齐"] option:checked')).to_have_text("多个值")
        await expect(columns.get_by_role("checkbox", name="允许空值")).to_have_js_property("indeterminate", True)
        await columns.get_by_role("combobox", name="内容字体").select_option("monospace")
        async with page.expect_response(saved_patch) as saved:
            await columns.get_by_role("button", name="保存").click()
        ops = (await saved.value).request.post_data_json["ops"]
        configs = {op["column_index"]: op["config"] for op in ops if op["op"] == "set-column-config"}
        assert {index: config["font_family"] for index, config in configs.items()} == {0: "monospace", 1: "monospace"}
        assert configs[0]["align"] == "left" and configs[0]["allow_empty"] is False and configs[1]["align"] == "right"

        await cell.click()
        await second.click()
        await second.click(button="right")
        await page.get_by_text("设置字段", exact=True).click()
        column = page.get_by_role("dialog", name="设置字段：值")
        await column.get_by_role("combobox", name="主类型").select_option("time")
        await column.get_by_label("显示格式").fill("yyyy/mm/dd hh:mm:ss")
        await column.get_by_role("combobox", name="列宽模式").select_option("fixed")
        await column.get_by_role("spinbutton", name="列宽").fill("168")
        async with page.expect_response(saved_patch) as saved:
            await column.get_by_role("button", name="保存").click()
        ops = (await saved.value).request.post_data_json["ops"]
        config = next(op["config"] for op in ops if op["op"] == "set-column-config")
        assert config["value_type"] == "date" and config["display_format"] == "yyyy/mm/dd hh:mm:ss", config
        assert any(op["op"] == "set-column-width" and op["width"] == 168 for op in ops)

        await page.reload(wait_until="commit")
        await expect(cell).to_be_visible(timeout=30000)
        await cell.click(button="right")
        await page.get_by_text("单元格格式", exact=True).hover()
        await page.locator(".htContextMenu:visible").get_by_text("设置", exact=True).last.click()
        style = page.get_by_role("dialog", name="设置单元格格式")
        await expect(style).to_be_visible()
        await style.get_by_role("button", name="选择文字颜色").click()
        palette = page.get_by_role("dialog", name="选择文字颜色")
        await expect(palette).to_be_visible()
        await page.keyboard.press("Escape")
        await expect(palette).not_to_be_visible()
        await expect(style).to_be_visible()
        await style.get_by_role("spinbutton", name="字号").fill("17")
        await style.get_by_role("textbox", name="背景颜色").fill("#123456")
        async with page.expect_response(saved_patch) as saved:
            await style.get_by_role("button", name="保存").click()
        ops = (await saved.value).request.post_data_json["ops"]
        saved_style = next(op["meta"]["style"] for op in ops if op["op"] == "set-cell-meta")
        assert saved_style["font_size"] == 17 and saved_style["background_color"].lower() == "#123456", saved_style
        await expect(style).not_to_be_visible()
    finally:
        await page.close()

    viewer = await browser.new_page()
    fixture = FormatFixture(context)
    await fixture.attach(viewer)
    try:
        await viewer.goto(BASE + PAGE + "/302", wait_until="commit")
        await expect(viewer.locator(".ht_master td").get_by_text("只读数据", exact=True).first).to_be_visible(timeout=30000)
        await viewer.locator('.ht_clone_top th[data-sheet-header-column="0"]').first.click(button="right")
        await expect(viewer.get_by_text("设置字段", exact=True)).not_to_be_visible()
        assert not fixture.writes
    finally:
        await viewer.close()


async def verify_user_match_dialog(browser, context):
    class MatchFixture(Fixture):
        def __init__(self, context):
            super().__init__(context)
            self.requests = []
            self.running = False

        def sheet(self, id):
            result = super().sheet(id)
            headers = ["姓名", "用户ID", "匹配得分"]
            result["title"] = "报名表"
            result["document_json"] = {
                "columns": headers, "grid_rows": [["", "更新用户匹配", ""], headers, [self.cell, "", ""]],
                "field_row_index": 1, "data_start_row": 2,
                "cell_meta": {"0:1": {"action": {"type": "registration_user_match"}}},
            }
            return result

        async def respond(self, route):
            request = route.request
            path = urlsplit(request.url).path
            if not path.startswith(PREFIX + "sheets/301/registration/match-runs"):
                return await super().respond(route)
            if request.method == "POST":
                self.requests.append(request.post_data_json)
                if len(self.requests) == 1:
                    return await route.fulfill(status=503, json={"detail": "匹配服务暂时不可用"})
                self.running = True
            return await route.fulfill(json={
                "run_id": "match-fixture" if self.running else "", "action": "registration_user_match",
                "sheet_id": 301, "status": "running" if self.running else "idle", "phase": "matching",
                "use_browser_fallback": False, "already_running": False, "cancel_requested": False,
                "total_count": 5, "processed_count": 1, "updated_count": 1, "skipped_count": 0,
                "error_count": 0, "warning_count": 0, "message": "",
            })

    page = await browser.new_page()
    fixture = MatchFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/301", wait_until="commit")
        action = page.get_by_role("button", name="更新用户匹配", exact=True).last
        await expect(action).to_be_visible(timeout=30000)
        await action.click()
        dialog = page.get_by_role("dialog", name="更新用户匹配")
        allow_fallback = dialog.get_by_role("checkbox", name="未命中时回查小鹅通")
        await expect(allow_fallback).to_be_checked()
        await allow_fallback.uncheck()
        await dialog.get_by_role("button", name="开始匹配").click()
        await expect(dialog.get_by_role("alert")).to_have_text("匹配服务暂时不可用")
        await expect(allow_fallback).not_to_be_checked()
        await dialog.get_by_role("button", name="开始匹配").click()
        await expect(dialog).not_to_be_visible()
        assert fixture.requests == [{
            "action": "registration_user_match", "use_browser_fallback": False, "force_restart": False,
        }] * 2

        async with page.expect_response(lambda response: urlsplit(response.url).path.endswith("/match-runs/match-fixture")):
            await expect(page.get_by_role("button", name="更新用户匹配中", exact=True).last).to_be_visible()
        await page.get_by_role("button", name="更新用户匹配中", exact=True).last.click()
        await expect(dialog.get_by_role("status")).to_contain_text("1/5")
        await expect(allow_fallback).to_be_disabled()
        await dialog.get_by_role("button", name="强制重启").click()
        await expect(dialog).not_to_be_visible()
        assert fixture.requests[-1]["force_restart"] is True
    finally:
        await page.close()


async def verify_column_popovers(browser, context):
    class FilterFixture(Fixture):
        def sheet(self, id):
            result = super().sheet(id)
            result["document_json"] = {
                "columns": ["名称", "金额", "日期", "组别"],
                "rows": [
                    ["甲项目", "100", "2025/1/1", "A"],
                    ["乙项目", "200", "2025/1/3", "B"],
                    ["丙项目", "300", "2025/2/1", "A"],
                ],
                "view_settings": {"column_note_display": "hover"},
                "column_configs": {
                    "名称": {"filter_enabled": True, "note": "原始项目名称"},
                    "金额": {"filter_enabled": True, "value_type": "number"},
                    "日期": {"filter_enabled": True, "value_type": "date"},
                    "组别": {"filter_enabled": True, "value_mode": "fixed_options"},
                },
            }
            return result

    async def open_filter(page, name):
        await page.get_by_role("button", name=f"{name} 筛选", exact=True).last.click()
        dialog = page.get_by_role("dialog", name=f"{name} 筛选条件")
        await expect(dialog).to_be_visible()
        return dialog

    page = await browser.new_page(viewport={"width": 1200, "height": 800})
    fixture = FilterFixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + PAGE + "/302", wait_until="commit")
        rows = [page.locator(".ht_master td").get_by_text(name, exact=True).first for name in ("甲项目", "乙项目", "丙项目")]
        await expect(rows[0]).to_be_visible(timeout=30000)
        await page.locator(".sheet-header-title").get_by_text("名称", exact=True).last.hover()
        note = page.get_by_role("tooltip", name="名称")
        await expect(note).to_contain_text("原始项目名称")
        await rows[0].hover()
        await expect(note).not_to_be_visible()

        text_filter = await open_filter(page, "名称")
        query = text_filter.get_by_role("textbox", name="包含关键字")
        await query.fill("乙")
        await query.press("Enter")
        await expect(rows[0]).not_to_be_visible()
        await expect(rows[1]).to_be_visible()
        await (await open_filter(page, "名称")).get_by_role("button", name="清除").click()
        await expect(rows[0]).to_be_visible()

        amount = await open_filter(page, "金额")
        await amount.get_by_role("combobox", name="比较运算").select_option("between")
        await amount.get_by_role("textbox", name="数值", exact=True).fill("150")
        await amount.get_by_role("textbox", name="结束数值").fill("250")
        await amount.get_by_role("button", name="筛选", exact=True).click()
        await expect(rows[0]).not_to_be_visible()
        await expect(rows[1]).to_be_visible()
        await expect(rows[2]).not_to_be_visible()
        await (await open_filter(page, "金额")).get_by_role("button", name="清除").click()

        dates = await open_filter(page, "日期")
        await dates.get_by_role("button", name="今天").click()
        assert await dates.get_by_label("开始日期").input_value() == await dates.get_by_label("结束日期").input_value()
        assert await dates.get_by_label("开始日期").input_value()
        await dates.get_by_label("开始日期").fill("2025-01-01")
        await dates.get_by_label("结束日期").fill("2025-01-31")
        await dates.get_by_role("button", name="筛选", exact=True).click()
        await expect(rows[0]).to_be_visible()
        await expect(rows[2]).not_to_be_visible()
        await (await open_filter(page, "日期")).get_by_role("button", name="清除").click()

        options = await open_filter(page, "组别")
        await options.get_by_role("button", name="重复项").click()
        await expect(options.get_by_role("checkbox", name=re.compile(r"^A\b"))).to_be_checked()
        await expect(options.get_by_role("checkbox", name=re.compile(r"^B\b"))).not_to_be_checked()
        await options.get_by_role("button", name="筛选", exact=True).click()
        await expect(rows[1]).not_to_be_visible()
        await expect(rows[0]).to_be_visible()
        await expect(rows[2]).to_be_visible()
        options = await open_filter(page, "组别")
        await page.keyboard.press("Escape")
        await expect(options).not_to_be_visible()
        await expect(rows[1]).not_to_be_visible()
        assert not fixture.writes
    finally:
        await page.close()

    page = await browser.new_page(viewport={"width": 1200, "height": 800})
    fixture = FilterFixture(context)
    await fixture.attach(page)
    release_first = asyncio.Event()
    requests = 0

    async def paged_sheet(route):
        data = fixture.sheet(302)
        data["document_json"]["rows"] = data["document_json"]["rows"][:1]
        data["document_json"]["view_settings"]["pagination"] = {"enabled": True, "page_size": 1}
        data["pagination"] = {
            "page": 1, "page_size": 1, "page_count": 20, "total_rows": 20,
            "row_offset": 0, "loaded_row_count": 1,
        }
        await route.fulfill(json=data)

    async def global_options(route):
        nonlocal requests
        requests += 1
        if requests == 1:
            await release_first.wait()
            values = ["过期选项"]
        else:
            values = ["当前选项", *(f"远端值{i}" for i in range(14))]
        await route.fulfill(json={
            "column_index": 3, "header": "组别", "total_rows": 20,
            "options": [{"value": value, "label": value, "count": 1} for value in values],
        })

    await page.route(re.compile(r"/api/note-sheets/sheets/302(?:\?|$)"), paged_sheet)
    await page.route("**/api/note-sheets/sheets/302/column-options?*", global_options)
    try:
        await page.goto(BASE + PAGE + "/302", wait_until="commit")
        await expect(page.get_by_role("button", name="组别 筛选", exact=True).last).to_be_visible(timeout=30000)
        async with page.expect_request(lambda request: "/column-options" in request.url):
            options = await open_filter(page, "组别")
        await page.keyboard.press("Escape")
        await expect(options).not_to_be_visible()
        options = await open_filter(page, "组别")
        await expect(options.get_by_text("当前选项", exact=True)).to_be_visible()
        async with page.expect_response(lambda response: "/column-options" in response.url):
            release_first.set()
        assert requests == 2
        await expect(options.get_by_text("当前选项", exact=True)).to_be_visible()
        await expect(options.get_by_text("过期选项", exact=True)).not_to_be_visible()
        option_list = options.locator(".sheet-column-filter-option-list")
        await option_list.evaluate("list => { list.scrollTop = 70 }")
        await expect(options).to_be_visible()
        await page.locator(".ht_master .wtHolder").dispatch_event("scroll")
        await expect(options).not_to_be_visible()
        assert not fixture.writes
    finally:
        release_first.set()
        await page.close()


async def verify_sheet_feedback(browser, context):
    class ConflictFixture(Fixture):
        async def respond(self, route):
            request = route.request
            path = urlsplit(request.url).path
            if request.method != "GET" and path == PREFIX + "sheets/301/patch" and self.cell == "格子内容":
                self.writes.append(("sheets/301/patch", request.post_data_json))
                self.cell = "服务器修改"
                self.version += 1
                return await route.fulfill(status=409, json={"detail": "Fixture concurrent edit"})
            return await super().respond(route)

    page = await browser.new_page()
    fixture = Fixture(context)
    await fixture.attach(page)
    try:
        await page.goto(BASE + "/sheet/301?ui=0", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        await page.get_by_role("button", name="打开工作表菜单").click()
        await page.locator(".sheet-workspace-view-link-menu").get_by_role("button", name="重命名", exact=True).click()
        dialog = page.get_by_role("dialog", name="重命名工作表")
        title = dialog.get_by_role("textbox", name="请输入工作表名称")
        await expect(title).to_have_value("录入单")
        await title.fill("  ")
        await dialog.get_by_role("button", name="保存").click()
        await expect(dialog.get_by_role("alert")).to_have_text("工作表名称不能为空")
        assert not fixture.writes
        await title.fill("  已改名工作表  ")
        await title.press("Enter")
        await expect(dialog).not_to_be_visible()
        await expect(page.get_by_text("已重命名", exact=True)).to_be_visible()
        assert fixture.title == "已改名工作表"
        await page.route("**/api/note-sheets/sheets/301/export*", lambda route:
                         route.fulfill(status=403, json={"detail": "Fixture export denied"}))
        await page.get_by_role("button", name="打开工作表菜单").click()
        await page.locator(".sheet-workspace-view-link-menu").get_by_role("button", name="导出.xlsx", exact=True).click()
        export = page.get_by_role("dialog", name="无法导出")
        await expect(export).to_contain_text("无导出权限")
        await export.get_by_role("button", name="知道了").click()
        await expect(export).not_to_be_visible()
    finally:
        await page.close()

    for choice in ("escape", "local", "remote"):
        page = await browser.new_page()
        fixture = ConflictFixture(context)
        await fixture.attach(page)
        try:
            await page.goto(BASE + "/sheet/301?ui=0", wait_until="commit")
            await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
            await edit_cell(page, "本地修改")
            dialog = page.get_by_role("dialog", name="合并同时发生的单元格编辑")
            await expect(dialog).to_be_visible()
            await expect(dialog.get_by_text("服务器和当前页面修改了相同单元格。", exact=False)).to_be_visible()
            await expect(dialog.get_by_text("服务器修改", exact=False)).to_be_visible()

            if choice == "escape":
                await page.keyboard.press("Escape")
                await expect(dialog).not_to_be_visible()
                await expect(page.get_by_text("当前修改位置已被其他页面或系统任务更新，已保留本地草稿，请刷新后合并", exact=True)).to_be_visible()
                assert fixture.cell == "服务器修改" and len(fixture.writes) == 1
                await page.reload(wait_until="commit")
                draft = page.get_by_role("dialog", name="发现未保存的草稿")
                await expect(draft).to_be_visible(timeout=30000)
                await page.keyboard.press("Escape")
                await expect(page.locator(".ht_master td").get_by_text("本地修改", exact=True).first).to_be_visible()
                assert fixture.cell == "服务器修改" and len(fixture.writes) == 1
            elif choice == "local":
                await dialog.get_by_role("button", name="保留我的修改").click()
                await expect(page.get_by_text("已保留并保存我的修改", exact=True)).to_be_visible()
                assert fixture.cell == "本地修改" and len(fixture.writes) == 2
                assert fixture.writes[-1][1]["ops"][0]["expected_value"] == "服务器修改"
            else:
                await dialog.get_by_role("button", name="使用服务器值").click()
                await expect(page.locator(".ht_master td").get_by_text("服务器修改", exact=True).first).to_be_visible()
                assert fixture.cell == "服务器修改" and len(fixture.writes) == 1
                await page.reload(wait_until="commit")
                await expect(page.locator(".ht_master td").get_by_text("服务器修改", exact=True).first).to_be_visible(timeout=30000)
                await expect(page.get_by_role("dialog", name="发现未保存的草稿")).not_to_be_visible()
        finally:
            await page.close()


async def verify_draft_storage(browser, context):
    page = await browser.new_page(viewport={"width": 1340, "height": 870})
    fixture = Fixture(context)
    await fixture.attach(page)

    def sheet_write(response):
        return response.request.method in ("PATCH", "POST", "PUT") and urlsplit(response.url).path.startswith(PREFIX + "sheets/301")

    try:
        await page.goto(BASE + "/sheet/301?ui=0", wait_until="commit")
        await expect(page.locator(".ht_master td").get_by_text("格子内容", exact=True).first).to_be_visible(timeout=30000)
        fixture.fail_saves = True
        async with page.expect_response(sheet_write) as failed:
            await edit_cell(page, "刷新后恢复的草稿")
        assert (await failed.value).status == 503

        fixture.fail_saves = False
        async with page.expect_response(lambda response: sheet_write(response) and response.ok):
            await page.reload(wait_until="commit")
            await expect(page.locator(".ht_master td").get_by_text("刷新后恢复的草稿", exact=True).first).to_be_visible(timeout=30000)
        assert fixture.cell == "刷新后恢复的草稿"

        await page.evaluate("""() => {
            const setItem = Storage.prototype.setItem
            Storage.prototype.setItem = function (key, value) {
                if (key.startsWith('notes.sheet.') && key.includes('.draft.v3')) {
                    throw new DOMException('Fixture storage quota exhausted', 'QuotaExceededError')
                }
                return setItem.call(this, key, value)
            }
        }""")
        async with page.expect_response(lambda response: sheet_write(response) and response.ok):
            await page.locator(".ht_master td").get_by_text("刷新后恢复的草稿", exact=True).first.dblclick()
            await page.locator(".handsontableInput:visible").fill("配额不足仍保存")
            await page.keyboard.press("Enter")
        assert fixture.cell == "配额不足仍保存"
    finally:
        await page.close()


async def verify_lookup(browser, context):
    class LookupFixture(Fixture):
        def sheet(self, id):
            result = super().sheet(id)
            if id == 303:
                result["document_json"] = {
                    "columns": ["姓名", "分组", "学号", "课程", "状态"],
                    "rows": [["学员甲", "第一组", "101", "测试课程", "通过"], ["学员乙", "第二组", "102", "测试课程", "待核对"]],
                }
            elif id == 302:
                result["document_json"] = {
                    "columns": ["序号", "修正需求"], "rows": [["201", "需求一"], ["202", "需求二"]],
                }
            return result

    page = await browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    fixture = LookupFixture(context)
    await fixture.attach(page, signed_in=False)
    posted = []
    lookup_queries = []

    async def feedback_request(route):
        request = route.request
        if request.method == "POST":
            posted.append(request.post_data_json)
            return await route.fulfill(json={"submitted_at_text": "2026-11-26 09:00"})
        query = parse_qs(urlsplit(request.url).query)
        name = query["student_name"][0]
        lookup_queries.append(name)
        items = [{
            "id": 1, "activity_id": 91, "seq": 1, "correction_request": "检查记录",
            "process_status": "已核对", "submitted_at_text": "2026-11-25 09:00",
        }] if name == "学员甲" else []
        return await route.fulfill(json={"items": items, "total": len(items)})

    await page.route(re.compile(r"/api/attendance/wjx-feedback/(?:history|submissions)(?:\?|$)"), feedback_request)
    try:
        await page.goto(BASE + "/sheet/303?ui=0&view=sheet", wait_until="commit")
        view = page.get_by_role("combobox", name="切换视图")
        await expect(view).to_be_visible(timeout=30000)
        await expect(page.get_by_role("textbox", name="公式栏")).to_be_visible()
        await view.select_option("lookup")
        await expect(page.get_by_role("textbox", name="公式栏")).to_have_count(0)
        group = page.get_by_role("combobox", name="分组", exact=True)
        student = page.get_by_role("combobox", name="学员", exact=True)
        await group.select_option("第一组")
        await expect(student.locator("option")).to_have_count(2)
        await student.select_option(await student.get_by_role("option", name=re.compile("学员甲")).get_attribute("value"))
        await expect(page.get_by_text("通过", exact=True)).to_be_visible()
        await expect(page.get_by_text("已核对", exact=True)).to_be_visible()
        assert lookup_queries[-1] == "学员甲"

        await page.get_by_role("button", name="我要反馈问题").click()
        dialog = page.get_by_role("dialog", name="反馈问题")
        await dialog.get_by_role("button", name="提交反馈").click()
        await expect(dialog.get_by_role("alert")).to_have_text("请填写修正需求")
        assert not posted
        await dialog.get_by_role("textbox", name="修正需求").fill("请核对第一周")
        await dialog.get_by_role("button", name="提交反馈").click()
        await expect(dialog.get_by_role("status").filter(has_text="已提交")).to_be_visible()
        await expect(dialog.get_by_role("button", name="提交反馈")).to_be_disabled()
        assert len(posted) == 1 and posted[0]["student_id_text"] == "101" and posted[0]["sheet_id"] == 303, posted
        await dialog.get_by_role("button", name="取消").click()
        await expect(dialog).to_have_count(0)

        await group.select_option("第二组")
        await expect(page.get_by_text("已核对", exact=True)).to_have_count(0)
        await student.select_option(await student.get_by_role("option", name=re.compile("学员乙")).get_attribute("value"))
        await expect(page.get_by_text("待核对", exact=True)).to_be_visible()
        await expect(page.get_by_text("暂未查到这个学员的历史反馈。")).to_be_visible()
        await view.select_option("sheet")
        await expect(page.get_by_role("textbox", name="公式栏")).to_be_visible()
        assert not fixture.writes, fixture.writes

        await page.goto(BASE + "/sheet/302?ui=0&view=lookup", wait_until="commit")
        sequence = page.get_by_role("combobox", name="序号")
        await expect(sequence).to_be_visible(timeout=30000)
        await sequence.fill("202")
        await sequence.press("Enter")
        await expect(page.get_by_text("需求二", exact=True)).to_be_visible()
        await expect(page.get_by_role("button", name="我要反馈问题")).to_have_count(0)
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
            await verify_defined_names(browser, context)
            await verify_pagination(browser, context)
            print("Defined-name scopes, read-only access, and React pagination passed", flush=True)
            await verify_cell_links_and_formatting(browser, context)
            print("React cell hyperlinks and rich-text range formatting passed", flush=True)
            await verify_row_detail_and_excel_import(browser, context)
            print("React row details, Excel import, draft preservation and permissions passed", flush=True)
            await verify_format_dialogs(browser, context)
            await verify_user_match_dialog(browser, context)
            print("React column and cell formatting, user match error and restart passed", flush=True)
            await verify_column_popovers(browser, context)
            print("React column notes and text, number, date and option filters passed", flush=True)
            await verify_sheet_feedback(browser, context)
            print("React rename validation and all cell conflict choices passed", flush=True)
            await verify_draft_storage(browser, context)
            print("Draft reload recovery and remote saving with unavailable draft storage passed", flush=True)
            await verify_lookup(browser, context)
            print("Mobile lookup, read-only feedback, history and questionnaire passed", flush=True)
            await verify_leave(browser, context, legacy=False)
            await verify_leave(browser, context, legacy=True)
        finally:
            await browser.close()
    print("Direct and shared-link entry retained unsaved workbook state on failed push and pop")


if __name__ == "__main__":
    asyncio.run(main())
