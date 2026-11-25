"""Verify the React diary workbench with synthetic notes and permissions."""

import asyncio
from datetime import datetime
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/notes/center?tab=calendar&ui=1&fixture=first&fixture=second#diary"
KEY = "notes.center"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
CONTENT = re.compile(r"/calendarController(?:-[^.]+)?\.(?:js|ts)(?:\?|$)")


async def attach(page, allowed=True, release=None):
    requests, chunks = [], []
    await page.add_init_script("localStorage.setItem('token', 'diary-fixture')")
    page.on("request", lambda request: chunks.append(request.url) if CONTENT.search(request.url) else None)
    timestamp = int(datetime.now().replace(day=15, hour=12, minute=0, second=0).timestamp())

    async def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "diary-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 66, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "diary-fixture", "user_id": 66})
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": 66, "username": "diary-fixture", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path.startswith("/api/notes/"):
            requests.append((path, route.request.post_data_json))
        if path in {"/api/notes/query-program", "/api/notes/query"}:
            assert route.request.headers.get("authorization") == "Bearer diary-fixture"
            node = {
                "id": 991, "version": 1, "weight": 1, "title": "星图日记测试节点", "can_edit": False,
                "created_at": timestamp, "updated_at": timestamp, "start_at": timestamp, "custom_fields": [],
                "private_level": 0, "note_form": "book", "completion_progress_expr": "-0.6x",
            }
            rules = route.request.post_data_json.get("program", {}).get("select", {}).get("rules", [])
            diary_only = any(rule["matcher"].get("value") == "mf:v4_db_storage" for rule in rules)
            extra = [] if diary_only else [
                {**node, "id": 1000 + index, "title": f"列表节点 {index:02}", "updated_at": timestamp + index}
                for index in range(1, 23)
            ]
            if route.request.post_data_json.get("result", {}).get("limit") == 50000:
                extra = [{**node, "id": 992, "title": "时间轴项目", "start_at": timestamp + 3 * 86400,
                          "primary_category": "project", "note_form": "idea"}]
            return await route.fulfill(json={"nodes": [node, *extra], "edges": [], "total_nodes": 1 + len(extra)})
        if path == "/api/notes/991":
            return await route.fulfill(json={
                "id": 991, "version": 1, "weight": 1, "title": "星图日记测试节点", "can_edit": False,
                "created_at": timestamp, "updated_at": timestamp, "start_at": timestamp, "content": "时间轴正文",
                "history": [{"ts": timestamp - 60, "f": "c", "v": 6}, {"ts": timestamp, "f": "t", "v": "修改后的标题"}],
            })
        if path == "/api/notes/category-palette":
            return await route.fulfill(json={"items": []})
        if path == "/api/notes/batch-update":
            assert route.request.headers.get("authorization") == "Bearer diary-fixture"
            return await route.fulfill(json={"updated_count": 1, "notes": []})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    if release is not None:
        async def pause(route):
            await release.wait()
            await route.continue_()
        await page.route(CONTENT, pause)
    return requests, chunks


async def verify_diary_import_confirmation(page, date, day_menu):
    import_path = "/api/notes/diary/import-runs"
    posts = []
    completed = {"id": "fixture-import", "status": "completed", "created_note_ids": [],
                 "created_at": 1700000000, "updated_at": 1700000000}

    async def import_fixture(route):
        if route.request.method == "GET":
            return await route.fulfill(json=completed)
        payload = route.request.post_data_json
        posts.append(payload)
        if not payload["confirm_duplicate"]:
            return await route.fulfill(status=409, json={"detail": {"message": "当天已有导入记录"}})
        return await route.fulfill(json=completed)

    await page.route(re.compile(r"/api/notes/diary/import-runs(?:/fixture-import)?$"), import_fixture)
    dialog = page.get_by_role("dialog", name="重复导入确认")
    for decision in ("取消", "继续导入"):
        await date.click(button="right")
        await day_menu.get_by_role("button", name="整理灵网日记").click()
        await expect(dialog.get_by_text("当天已有导入记录")).to_be_visible()
        if decision == "取消":
            await dialog.get_by_role("button", name=decision).click()
            assert [post["confirm_duplicate"] for post in posts] == [False]
        else:
            async with page.expect_response(lambda response: response.url.endswith(import_path)
                                            and response.status == 200):
                await dialog.get_by_role("button", name=decision).click()
            assert [post["confirm_duplicate"] for post in posts] == [False, False, True]
            assert len({post["date"] for post in posts}) == 1
        await expect(dialog).to_have_count(0)


async def verify_timeline(page, menu, tabs):
    async def open_timeline():
        await menu.get_by_role("button", name="视图", exact=True).click()
        await menu.get_by_role("button", name="时间轴", exact=True).click()
        await expect(tabs.get_by_role("tab", name="时间轴", exact=True)).to_have_attribute("aria-selected", "true")

    await open_timeline()
    timeline = page.get_by_role("region", name="笔记时间轴", exact=True)
    surface = timeline.get_by_role("region", name="笔记时间轴，左右键平移，加减键缩放")
    await expect(timeline.get_by_text("已载入 2 / 2 条")).to_be_visible(timeout=30000)
    await expect(surface.get_by_text("30 天视野")).to_be_visible()
    await surface.press("-")
    await expect(surface.get_by_text("48 天视野")).to_be_visible()
    await timeline.get_by_role("button", name="放大时间轴").click()
    await expect(surface.get_by_text("30 天视野")).to_be_visible()
    summary = timeline.get_by_text("范围内", exact=False)
    before = await summary.inner_text()
    await surface.press("ArrowRight")
    await expect(summary).not_to_have_text(before)
    await timeline.get_by_role("button", name="内容密集区", exact=True).click()
    await expect(summary).to_have_text(before)
    await timeline.get_by_role("combobox", name="时间轴数量").select_option("3")
    await timeline.get_by_role("combobox", name="时间轴分组方式").select_option("form")
    await expect(timeline.get_by_text("各轴同步缩放", exact=False)).to_be_visible()
    note = surface.get_by_role("button", name="星图日记测试节点")
    await note.click()
    await expect(note).to_have_attribute("aria-pressed", "true")
    await verify_readonly_detail_actions(page)
    detail_title = page.get_by_role("region", name="节点正文", exact=True).get_by_role("heading", level=1)
    await detail_title.evaluate("element => { element.dataset.originalDetail = 'yes' }")
    right = page.get_by_role("navigation", name="右侧工具栏", exact=True)
    await right.get_by_role("button", name="节点正文", exact=True).click(button="right")
    await page.get_by_role("menuitem", name="移到底部", exact=True).click()
    await expect(detail_title).to_have_attribute("data-original-detail", "yes")
    bottom = page.get_by_role("navigation", name="底部工具栏", exact=True)
    await bottom.get_by_role("button", name="节点正文", exact=True).click(button="right")
    await page.get_by_role("menuitem", name="移到右侧", exact=True).click()
    await expect(detail_title).to_have_attribute("data-original-detail", "yes")
    await menu.get_by_role("button", name="窗口", exact=True).click()
    await menu.get_by_role("button", name="节点工具", exact=True).click()
    history = page.get_by_role("region", name="操作日志", exact=True)
    await expect(history.get_by_role("listitem").first).to_contain_text("修改后的标题")
    await expect(history.get_by_role("listitem").last).to_contain_text("6 字")

    refresh_started, refresh_release = asyncio.Event(), asyncio.Event()

    async def pause_refresh(route):
        refresh_started.set()
        await refresh_release.wait()
        await route.fallback()

    await page.route("**/api/notes/query-program", pause_refresh, times=1)
    try:
        async with page.expect_event("requestfailed", lambda request: (
            request.url.endswith("/api/notes/query-program") and request.post_data_json.get("result", {}).get("limit") == 50000
        )) as cancelled:
            await timeline.get_by_role("button", name="刷新", exact=True).click()
            await asyncio.wait_for(refresh_started.wait(), timeout=15)
            await tabs.get_by_role("button", name="关闭 时间轴").click()
            await expect(tabs.get_by_role("tab", name="时间轴", exact=True)).to_have_count(0)
        assert (await cancelled.value).failure == "net::ERR_ABORTED"
    finally:
        refresh_release.set()

    await open_timeline()
    await expect(timeline.get_by_text("已载入 2 / 2 条", exact=False)).to_be_visible(timeout=30000)
    await expect(timeline.get_by_role("combobox", name="时间轴数量")).to_have_value("3")
    await expect(timeline.get_by_role("combobox", name="时间轴分组方式")).to_have_value("form")
    await expect(surface.get_by_role("button", name="星图日记测试节点")).to_have_attribute("aria-pressed", "true")


async def verify_readonly_detail_actions(page):
    detail = page.get_by_role("region", name="节点正文")
    more = detail.get_by_role("button", name="更多操作")
    await more.press("ArrowDown")
    menu = page.get_by_role("menu", name="更多操作")
    link = menu.get_by_role("menuitem", name="打开文档")
    await expect(link).to_be_focused()
    await expect(link).to_have_attribute("href", "/doc/991")
    await expect(link).to_have_attribute("target", "_blank")
    await expect(menu.get_by_role("menuitem", name="设置权限")).to_be_disabled()
    await expect(menu.get_by_role("menuitem", name="复制节点")).to_be_disabled()
    delete = menu.get_by_role("menuitem", name="删除节点")
    await expect(delete).to_be_disabled()
    await link.press("End")
    await expect(delete).to_be_focused()
    await page.keyboard.press("Enter")
    await expect(menu).to_be_visible()
    await expect(page.get_by_role("dialog")).to_have_count(0)
    await page.keyboard.press("Escape")
    await expect(more).to_be_focused()
    await expect(menu).to_have_count(0)
    await more.press("ArrowUp")
    await expect(delete).to_be_focused()
    await delete.press("Home")
    await expect(link).to_be_focused()
    await page.keyboard.press("Escape")


async def verify_dock(page, field):
    dock = page.locator("[data-react-workbench-dock]")
    settings = "星图日记设置"
    rail = dock.get_by_role("navigation", name="右侧工具栏", exact=True)
    await field.evaluate("element => { element.dataset.originalDockField = 'yes' }")
    separator = dock.get_by_role("separator", name="调整右侧区域大小")
    previous_size = int(await separator.get_attribute("aria-valuenow"))
    await separator.press("ArrowLeft")
    await expect(separator).to_have_attribute("aria-valuenow", str(previous_size + 20))
    bounds = await separator.bounding_box()
    x, y = bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + 35, y, steps=4)
    await page.mouse.up()
    await expect(separator).to_have_attribute("aria-valuenow", str(previous_size - 15))

    filter_button = rail.get_by_role("button", name="筛选", exact=True)
    await filter_button.click(modifiers=["Control"])
    split = dock.get_by_role("separator", name="调整筛选与星图日记设置比例")
    await split.press("ArrowDown")
    await expect(split).to_have_attribute("aria-valuenow", "55")
    await filter_button.click(modifiers=["Control"])

    tool = rail.get_by_role("button", name=settings, exact=True)
    await tool.click(button="right")
    await page.get_by_role("menuitem", name="移到底部", exact=True).click()
    bottom = dock.get_by_role("navigation", name="底部工具栏", exact=True)
    await expect(bottom.get_by_role("button", name=settings)).to_have_attribute("aria-pressed", "true")
    await expect(field).to_have_attribute("data-original-dock-field", "yes")
    source = bottom.get_by_role("button", name=settings)
    transfer = await page.evaluate_handle("new DataTransfer()")
    await source.dispatch_event("dragstart", {"dataTransfer": transfer})
    await rail.dispatch_event("dragover", {"dataTransfer": transfer})
    await rail.dispatch_event("drop", {"dataTransfer": transfer})
    await transfer.dispose()
    await expect(tool).to_have_attribute("aria-pressed", "true")
    await expect(field).to_have_attribute("data-original-dock-field", "yes")

    await page.set_viewport_size({"width": 480, "height": 800})
    mobile = dock.get_by_role("navigation", name="工作台工具").get_by_role("button", name=settings)
    await mobile.click()
    await expect(field).to_be_visible()
    await expect(field).to_have_attribute("data-original-dock-field", "yes")
    await page.keyboard.press("Escape")
    await expect(mobile).to_be_focused()
    await expect(field).to_be_hidden()
    await page.set_viewport_size({"width": 1180, "height": 800})
    await expect(field).to_be_visible()
    await expect(field).to_have_value("9")


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        release = asyncio.Event()
        try:
            page = await browser.new_page(viewport={"width": 1180, "height": 800})
            reads, chunks = await attach(page, release=release)
            await page.goto(BASE + PATH, wait_until="commit")
            menu = page.get_by_role("navigation", name="工作区菜单")
            await expect(menu.get_by_role("button", name="日记")).to_be_visible(timeout=30000)
            await expect(page.get_by_role("status").filter(has_text="正在加载日历视图")).to_be_visible()
            assert not reads, reads
            release.set()
            tabs = page.get_by_role("tablist", name="日记视图")
            await expect(tabs.get_by_role("tab", name="日历")).to_have_attribute("aria-selected", "true", timeout=30000)
            calendar = page.locator(".calendar-month-grid")
            card = calendar.get_by_role("button", name="星图日记测试节点", exact=True)
            await expect(card).to_be_visible(timeout=30000)
            await expect(calendar.locator(".weekday-cell")).to_have_count(7)
            await expect(card.locator(".calendar-note-form")).to_be_visible()
            await expect(card.locator(".note-title-text.is-discarded")).to_be_visible()
            await expect(card.locator(".progress-outline.is-unconfirmed .bottom")).to_be_visible()
            day = calendar.locator(".day-cell").filter(
                has=page.get_by_role("button", name="星图日记测试节点", exact=True))
            date = day.locator(".solar-day")
            day_menu = page.get_by_role("menu", name="日历操作", exact=True)
            await date.click(button="right")
            await expect(day_menu.get_by_role("button", name="新建 HTML 节点")).to_be_visible()
            await day_menu.get_by_role("menuitemcheckbox", name="紧凑排布").click()
            await expect(card).to_have_css("position", "absolute")

            box = await date.bounding_box()
            pointer = {"pointerType": "touch", "pointerId": 58, "isPrimary": True, "bubbles": True,
                       "clientX": box["x"] + box["width"] / 2, "clientY": box["y"] + box["height"] / 2}
            await date.dispatch_event("pointerdown", pointer)
            await expect(day_menu.get_by_role("button", name="新建 HTML 节点")).to_be_visible()
            await date.dispatch_event("pointerup", pointer)
            await page.keyboard.press("Escape")
            await expect(day_menu).to_have_count(0)
            assert chunks and any(rule["action"] == "exclude" and rule["matcher"].get("value") == "mf:v4_db_storage"
                                  for path, payload in reads if path.endswith("query-program")
                                  for rule in payload["program"]["select"]["rules"])

            await menu.get_by_role("button", name="窗口", exact=True).click()
            await menu.get_by_role("button", name="星图日记设置", exact=True).click()
            field = page.get_by_role("spinbutton", name="月历每日行数上限")
            await field.fill("9")
            await field.press("Enter")
            await page.get_by_role("button", name="调整2号排序规则的优先级").press("ArrowUp")
            await expect(page.get_by_role("combobox", name="排序字段 1")).to_have_value("time")
            assert await page.evaluate("localStorage.getItem('codeyun.notes-center.compact-day-rows.v1:66')") == '9'
            await verify_dock(page, field)

            await menu.get_by_role("button", name="视图", exact=True).click()
            await menu.get_by_role("button", name="列表", exact=True).click()
            await expect(tabs.get_by_role("tab", name="列表")).to_have_attribute("aria-selected", "true")
            await page.wait_for_function("new URLSearchParams(location.search).get('tab') === 'list'")
            location = urlsplit(page.url)
            assert parse_qs(location.query)["ui"] == ["1"]
            assert parse_qs(location.query)["fixture"] == ["first", "second"]
            assert location.fragment == "diary"
            listing = page.get_by_role("region", name="笔记列表")
            table = listing.get_by_role("table", name="笔记")
            await expect(listing.get_by_text("共 23 条")).to_be_visible(timeout=30000)
            await listing.get_by_role("combobox", name="每页条数").select_option("20")
            await expect(table.locator("tbody tr")).to_have_count(20)
            await table.get_by_role("button", name="标题", exact=True).click()
            await expect(table.get_by_role("columnheader", name="标题")).to_have_attribute("aria-sort", "ascending")
            await expect(table.locator("tbody tr").first).to_contain_text("列表节点 03")
            await table.get_by_role("checkbox", name="选择 列表节点 03").check()
            await listing.get_by_role("button", name="下一页").click()
            await expect(table.locator("tbody tr")).to_have_count(3)
            await table.get_by_role("checkbox", name="选择 列表节点 01").check()
            await expect(listing.get_by_text("已选 2 项")).to_be_visible()
            await listing.get_by_role("button", name="上一页").click()
            await expect(table.get_by_role("checkbox", name="选择 列表节点 03")).to_be_checked()
            await listing.get_by_role("button", name="批量编辑").click()
            batch_dialog = page.get_by_role("dialog", name="批量编辑")
            await expect(batch_dialog.get_by_text("将修改 2 个节点")).to_be_visible()
            await batch_dialog.get_by_role("button", name="取消", exact=True).click()
            await listing.get_by_role("button", name="清空选择").click()
            await expect(listing.get_by_text("已选 2 项")).to_have_count(0)
            await table.get_by_role("checkbox", name="选择 列表节点 03").check()
            await listing.get_by_role("button", name="批量编辑").click()
            await batch_dialog.get_by_role("checkbox", name="进度").check()
            progress = batch_dialog.get_by_role("textbox", name="进度", exact=True)
            await progress.fill("1?2")
            await batch_dialog.get_by_role("button", name="应用修改").click()
            await expect(batch_dialog.get_by_role("alert")).to_contain_text("进度表达式无效")
            assert not any(path == "/api/notes/batch-update" for path, _ in reads)
            await progress.fill("1/2")
            await batch_dialog.get_by_role("button", name="应用修改").click()
            await expect(batch_dialog).to_have_count(0)
            assert [data for path, data in reads if path == "/api/notes/batch-update"] == [
                {"ids": ["1003"], "patch": {"completion_progress_expr": "1/2"}},
            ]
            await menu.get_by_role("button", name="窗口", exact=True).click()
            await menu.get_by_role("button", name="筛选", exact=True).click()
            filters = page.get_by_role("region", name="筛选")
            await expect(filters.get_by_text("后端筛选", exact=True)).to_be_visible()
            await filters.get_by_role("button", name="编辑规则", exact=True).first.click()
            await expect(filters.get_by_text("决定从后端加载哪些节点", exact=False)).to_be_visible(timeout=30000)
            program = filters.get_by_role("region", name="后端筛选", exact=True)
            before_draft = sum(path == "/api/notes/query-program" for path, _ in reads)
            await program.get_by_role("button", name="添加", exact=True).click()
            await program.get_by_role("combobox", name="匹配字段", exact=True).last.select_option("id")
            ids = program.get_by_role("searchbox", name="多个节点 ID 用逗号分隔")
            await ids.press_sequentially("991, 992")
            await expect(ids).to_have_value("991, 992")
            await program.get_by_role("button", name="调整第 2 条规则的顺序").press("ArrowUp")
            await expect(program.get_by_role("button", name="调整第 1 条规则的顺序")).to_be_focused()
            await expect(program.get_by_role("combobox", name="匹配字段", exact=True).first).to_have_value("id")
            await program.get_by_role("combobox", name="开始时间类型").select_option("absolute")
            date_input = program.get_by_label("开始时间", exact=True)
            await date_input.fill("2025-01-01T10:15")
            timestamp = await date_input.evaluate("(input) => new Date(input.value).getTime()")
            assert sum(path == "/api/notes/query-program" for path, _ in reads) == before_draft
            async with page.expect_request(lambda request: request.url.endswith("/api/notes/query-program")) as requested:
                await program.get_by_role("button", name="执行", exact=True).click()
            applied_rules = (await requested.value).post_data_json["program"]["select"]["rules"]
            assert applied_rules[0]["action"] == "filter" and applied_rules[0]["matcher"]["ids"] == ["991", "992"]
            assert applied_rules[1]["matcher"]["field"] == "start_at"
            absolute_start = applied_rules[1]["matcher"]["time_values"][0]
            assert absolute_start["kind"] == "absolute" and absolute_start["value"] == timestamp // 1000, absolute_start
            await expect(program).to_have_count(0)
            await filters.get_by_role("button", name="编辑规则", exact=True).first.click()
            await expect(program.get_by_role("combobox", name="匹配字段", exact=True).first).to_have_value("id")
            await filters.get_by_role("button", name="恢复默认", exact=True).click()
            await tabs.get_by_role("tab", name="列表").press("ArrowLeft")
            await expect(tabs.get_by_role("tab", name="日历")).to_have_attribute("aria-selected", "true")
            await tabs.get_by_role("button", name="关闭 列表").click()
            await expect(tabs.get_by_role("tab", name="列表")).to_have_count(0)
            await page.reload(wait_until="commit")
            await expect(tabs.get_by_role("tab", name="日历")).to_have_attribute("aria-selected", "true", timeout=30000)
            await expect(tabs.get_by_role("tab", name="列表")).to_have_count(0)

            await verify_timeline(page, menu, tabs)

            await page.goto(BASE + '/notes/center?ui=1&graphNote=991&graphMode=planetary', wait_until='commit')
            await expect(tabs.get_by_role('tab', name='行星图')).to_have_attribute('aria-selected', 'true', timeout=25000)
            assert 'tab=planet-991-planetary' in page.url and 'graphNote=' not in page.url

            for view, label, visible_text in [("list", "列表", "星图日记测试节点"), ("timeline", "时间轴", "已载入 2 / 2 条")]:
                direct = await browser.new_page()
                _, calendar_chunks = await attach(direct)
                await direct.goto(BASE + PATH.replace("tab=calendar", f"tab={view}"), wait_until="commit")
                tab = direct.get_by_role("tab", name=label, exact=True)
                await expect(tab).to_have_attribute("aria-selected", "true", timeout=30000)
                await expect(direct.get_by_role("tabpanel", name=label, exact=True).get_by_text(visible_text).first).to_be_visible(timeout=30000)
                assert not calendar_chunks, calendar_chunks
                await direct.close()

            denied = await browser.new_page()
            denied_calls, denied_chunks = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH.replace("tab=calendar", "tab=list"), wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert not denied_calls and not denied_chunks
        finally:
            release.set()
            await browser.close()
    print("Diary React chrome, filters, list and timeline interactions, cancellation, tab history and permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
