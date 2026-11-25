"""Verify the star canvas and its API with an isolated diary fixture."""

import asyncio
from datetime import datetime
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PATH = "/notes/center?tab=galaxy&ui=1"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
CANVAS_MODULE = re.compile(r"/(?:DiaryGraphView|StarGraphCanvas)(?:-[^/]+\.js|\.tsx)(?:\?|$)")
KEY = "notes.center"


async def attach(page, *, allowed=True, user_id=77, query_gate=None):
    calls = []
    deletes = []
    created = []
    timestamp = int(datetime.now().timestamp())
    base_note = {
        "version": 1, "weight": 1, "can_edit": False, "private_level": 0,
        "created_at": timestamp, "updated_at": timestamp, "start_at": timestamp,
        "note_form": "book", "completion_progress_expr": "-0.6x",
    }
    notes = [
        {**base_note, "id": 991, "title": "星系起点"},
        {**base_note, "id": 992, "title": "星系终点"},
    ]
    edge = {
        "id": "fixture-edge", "source_id": 991, "target_id": 992, "source_handle": "b-s",
        "target_handle": "t-t", "label": "原有连接", "created_at": timestamp,
    }
    await page.add_init_script("localStorage.setItem('token', 'star-graph-fixture')")

    async def serve(route):
        url = urlsplit(route.request.url)
        path = url.path
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "star-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": user_id, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "star-fixture", "user_id": user_id})
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": user_id, "username": "star-fixture", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if path.startswith("/api/notes/"):
            calls.append(path)
        if path in {"/api/notes/query-program", "/api/notes/query"}:
            assert route.request.headers["authorization"] == "Bearer star-graph-fixture"
            if query_gate is not None and path == "/api/notes/query-program":
                await query_gate.wait()
            edges = [] if len(deletes) > 1 else [edge]
            return await route.fulfill(json={"nodes": notes, "edges": edges + created, "total_nodes": 2})
        if path in {"/api/notes/991", "/api/notes/992"}:
            return await route.fulfill(json={**notes[int(path[-1]) - 1], "content": "星系节点正文"})
        if path == "/api/notes/category-palette":
            return await route.fulfill(json={"items": []})
        if path == "/api/notes/edges/" and route.request.method == "DELETE":
            deletes.append(parse_qs(url.query))
            assert deletes[-1] == {"source": ["991"], "target": ["992"]}
            if len(deletes) == 1:
                return await route.fulfill(status=403, json={"detail": "无权删除连线"})
            return await route.fulfill(json={"ok": True})
        if path == "/api/notes/edges/" and route.request.method == "POST":
            payload = route.request.post_data_json
            created.append({**edge, **payload, "id": "fixture-new-edge", "label": "新连接"})
            return await route.fulfill(json=created[-1])
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return calls, deletes, created


async def select_edge(page, edge):
    point = await edge.locator(".react-flow__edge-interaction").evaluate("""path => {
      const center = path.getPointAtLength(path.getTotalLength() * 0.45);
      const point = new DOMPoint(center.x, center.y).matrixTransform(path.getScreenCTM());
      return {x: point.x, y: point.y};
    }""")
    await page.mouse.click(point["x"], point["y"])
    await expect(page.get_by_role("button", name="删除选中边")).to_be_visible()


async def verify_graph(page):
    calls, deletes, created = await attach(page)
    calendar_modules = []
    page.on("request", lambda request: calendar_modules.append(request.url) if "/calendarController" in request.url else None)
    await page.goto(BASE + PATH, wait_until="commit")
    graph = page.locator("[data-star-graph-canvas]")
    start = graph.locator('.react-flow__node[data-id="991"]')
    finish = graph.locator('.react-flow__node[data-id="992"]')
    edge = graph.locator('.react-flow__edge[data-id="fixture-edge"]')
    await expect(start.get_by_text("星系起点")).to_be_visible(timeout=30000)
    await expect(finish.get_by_text("星系终点")).to_be_visible()
    assert not calendar_modules, calendar_modules
    await expect(graph.get_by_text("原有连接", exact=True)).to_be_visible()
    await expect(start.locator(".react-flow__handle")).to_have_count(8)
    create = graph.locator(".note-create-menu summary")
    await create.click()
    await expect(graph.get_by_role("button", name="HTML 富文本", exact=True)).to_be_visible()
    await expect(graph.get_by_role("button", name="Plate 富文本（PG）", exact=True)).to_be_visible()
    await create.press("Escape")
    await expect(graph.get_by_role("button", name="HTML 富文本", exact=True)).to_be_hidden()
    await expect(create).to_be_focused()

    old_route = await edge.locator(".react-flow__edge-path").get_attribute("d")
    bounds = await start.bounding_box()
    x, y = bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2
    await page.mouse.move(x, y)
    await page.mouse.down()
    await page.mouse.move(x + 130, y + 28, steps=9)
    await page.mouse.up()
    await expect(edge.locator(".react-flow__edge-path")).not_to_have_attribute("d", old_route)

    await start.click()
    await expect(page.get_by_text("星系节点正文", exact=True).first).to_be_visible(timeout=30000)
    await start.press("Delete")
    await expect(edge).to_have_count(1)
    assert not deletes

    await select_edge(page, edge)
    await page.get_by_role("button", name="删除选中边").click()
    await expect(page.get_by_text("删除边失败，已恢复", exact=True)).to_be_visible()
    await expect(edge).to_have_count(1)
    assert len(deletes) == 1
    await select_edge(page, edge)
    await page.keyboard.press("Delete")
    await expect(edge).to_have_count(0)
    assert len(deletes) == 2

    source_handle = start.locator('.react-flow__handle[data-handleid="b-s"]')
    target_handle = finish.locator('.react-flow__handle[data-handleid="t-t"]')
    source_bounds, target_bounds = await source_handle.bounding_box(), await target_handle.bounding_box()
    await page.mouse.move(source_bounds["x"] + source_bounds["width"] / 2, source_bounds["y"] + source_bounds["height"] / 2)
    await page.mouse.down()
    await page.mouse.move(target_bounds["x"] + target_bounds["width"] / 2, target_bounds["y"] + target_bounds["height"] / 2, steps=14)
    await page.mouse.up()
    await expect(graph.get_by_text("新连接", exact=True)).to_be_visible()
    assert [(item["source_handle"], item["target_handle"]) for item in created] == [("b-s", "t-t")]
    await graph.get_by_role("button", name="重新排版").click()
    await expect(graph.get_by_text("新连接", exact=True)).to_be_visible()

    menu = page.get_by_role("navigation", name="工作区菜单")
    await menu.get_by_role("button", name="窗口", exact=True).click()
    await menu.get_by_role("button", name="筛选", exact=True).click()
    filters = page.get_by_role("region", name="筛选", exact=True)
    backend = filters.get_by_role("region", name="后端筛选", exact=True)
    frontend = filters.get_by_role("region", name="前端筛选", exact=True)
    query_path = "/api/notes/query-program"
    before_draft = calls.count(query_path)
    for program in (frontend, backend):
        await program.get_by_role("button", name="添加", exact=True).click()
        await program.get_by_role("combobox", name="匹配字段", exact=True).last.select_option("id")
        await program.get_by_role("searchbox", name="多个节点 ID 用逗号分隔").fill("991")
    await expect(start).to_be_visible()
    await expect(finish).to_have_count(0)
    assert calls.count(query_path) == before_draft
    async with page.expect_request(lambda request: urlsplit(request.url).path == query_path) as requested:
        await backend.get_by_role("button", name="执行", exact=True).click()
    applied = (await requested.value).post_data_json["program"]["select"]["rules"]
    matcher = applied[-1]["matcher"]
    assert applied[-1]["action"] == "filter" and matcher["kind"] == "id" and matcher["ids"] == ["991"], applied[-1]
    await frontend.get_by_role("button", name="恢复默认", exact=True).click()
    await expect(finish).to_be_visible()
    await page.get_by_role("button", name="关闭 星系", exact=True).click()
    await expect(page.locator("[data-star-graph-filters]")).to_have_count(0)


async def verify_scoped_graphs(page):
    await attach(page)
    for mode, label in (("planetary", "行星图"), ("satellite", "卫星图")):
        async with page.expect_request(lambda request: request.url.endswith("/api/notes/query"), timeout=30000) as requested:
            await page.goto(BASE + f"/notes/center?ui=1&graphNote=991&graphMode={mode}", wait_until="commit")
        scope = (await requested.value).post_data_json["scope"]
        assert scope["mode"] == mode and str(scope["seed_note_id"]) == "991", scope
        graph = page.locator("[data-star-graph-canvas]")
        await expect(graph.get_by_text("星系起点", exact=True)).to_be_visible(timeout=30000)
        await expect(graph.locator(f'[data-mode="{mode}"]')).to_be_visible()
        await page.get_by_role("button", name=f"关闭 {label}").click()
        await expect(graph).to_have_count(0)


async def verify_account_cache(browser):
    original = await browser.new_page()
    await attach(original)
    await original.goto(BASE + PATH, wait_until="commit")
    await expect(original.get_by_text("星系起点", exact=True)).to_be_visible(timeout=30000)
    key, cached = await original.evaluate("""() => Object.entries(localStorage)
        .find(([key]) => key.startsWith('codeyun:notes:star-graph-query-cache:v2:77:'))""")
    await original.close()
    payload = json.loads(cached)
    payload["data"]["nodes"][0]["title"] = "上一账号的私有节点"
    page = await browser.new_page()
    gate = asyncio.Event()
    await attach(page, user_id=78, query_gate=gate)
    await page.add_init_script(f"""
        localStorage.setItem({json.dumps(key)}, {json.dumps(json.dumps(payload))});
        sessionStorage.setItem('codeyun:notes:star-graph-query-cache:v1:galaxy', {json.dumps(json.dumps(payload))});
    """)
    try:
        async with page.expect_request(lambda request: request.url.endswith("/api/notes/query-program"), timeout=30000):
            await page.goto(BASE + PATH, wait_until="commit")
        await expect(page.locator("[data-star-graph-canvas]")).to_be_visible()
        await expect(page.get_by_text("上一账号的私有节点", exact=True)).to_have_count(0)
        gate.set()
        await expect(page.get_by_text("星系起点", exact=True)).to_be_visible(timeout=30000)
    finally:
        gate.set()
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(viewport={"width": 1440, "height": 900})
            await verify_graph(page)
            scoped = await browser.new_page()
            await verify_scoped_graphs(scoped)
            await verify_account_cache(browser)
            denied = await browser.new_page()
            canvas_requests = []
            denied.on("request", lambda request: canvas_requests.append(request.url) if CANVAS_MODULE.search(request.url) else None)
            calls, _, _ = await attach(denied, allowed=False)
            await denied.goto(BASE + PATH, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            await expect(denied.locator("[data-star-graph-canvas]")).to_have_count(0)
            assert not calls and not canvas_requests
        finally:
            await browser.close()
    print("Diary graph modes, canvas interactions, delete rollback and route permissions passed")


if __name__ == "__main__":
    asyncio.run(main())
