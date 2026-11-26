"""Check Codex Workbench controls and owner gating without a live desktop connection."""

import asyncio
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
PAGE_PATH = "/cluster/codex/workbench"
KEY = "cluster.codex"
API = re.compile(r"^(?:https?|wss?)://[^/]+/api(?:/|$)")
DESKTOP = "/api/codex/desktop"
THREADS = DESKTOP + "/threads"
WORKSPACE = "C:/slns/fixture-project"
CONFLICT = "发送结果不明，请先刷新聊天核对，避免重复发送"


def chat(identity, title, *, host="local", kind="codex"):
    return dict(id=identity, title=title, cwd=WORKSPACE, hostId=host, kind=kind, status="idle")


def turn(identity, message, *, activity=False):
    items = [dict(id=f"answer-{identity}", type="agentMessage", text=message)]
    if activity:
        items.insert(0, dict(id="prompt", type="userMessage", text="原文信封", displayText="原来的问题"))
        items.append(dict(id="tool", type="commandExecution", command="fixture command", status="completed"))
    return dict(id=identity, status="completed", items=items, durationMs=62000)


async def attach(page, *, admin):
    calls, posts = [], []
    chats = {
        "alpha": chat("alpha", "甲聊天"),
        "beta": chat("beta", "乙聊天"),
    }
    await page.add_init_script("localStorage.setItem('token', 'workbench-fixture')")

    async def serve(route):
        url = urlsplit(route.request.url)
        if url.path == "/api/auth/me":
            return await route.fulfill(json={"id": 7, "username": "workbench-fixture", "is_superuser": admin, "is_active": True})
        if url.path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        if url.path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "workbench-fixture", "user_id": 7})
        if url.path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "workbench-fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "is_authenticated": True, "user_id": 7, "is_superuser": admin},
                "effective_keys": [KEY], "flat_items": {KEY: {"visible": True, "effective_value": True}},
            })
        if not url.path.startswith(DESKTOP):
            return await route.fulfill(status=404, json={})
        calls.append((route.request.method, url.path, url.query))
        if not admin:
            return await route.fulfill(status=403, json={})
        if url.path == DESKTOP + "/projects":
            return await route.fulfill(json={"projects": [
                {"projectId": "fixture-project", "label": "测试项目", "path": WORKSPACE, "hostId": "local"},
                {"projectId": "remote-project", "label": "远端项目", "path": "C:/remote-project", "hostId": "remote"},
            ]})
        if route.request.method == "POST":
            posts.append((url.path, route.request.post_data_json))
            if url.path == THREADS + "/alpha/messages":
                return await route.fulfill(status=409, json={"detail": CONFLICT})
            if url.path == THREADS:
                chats["created"] = chat("created", "新建会话")
                return await route.fulfill(json={"threadId": "created"})
            return await route.fulfill(status=422, json={})
        if url.path == THREADS:
            return await route.fulfill(json={"pinnedThreads": [chats["alpha"]], "threads": [
                *chats.values(), chat("remote", "远程聊天", host="remote"), chat("other", "其他应用", kind="other"),
            ]})
        identity = url.path.removeprefix(THREADS + "/")
        if identity in chats:
            if identity == "alpha" and parse_qs(url.query).get("cursor") == ["previous"]:
                turns = [turn("older", "最早的聊天内容")]
                paging = {"hasMore": False}
            elif identity == "alpha":
                turns = [turn("latest", "**最新回复** <svg onload='window.fixtureUnsafe = true'></svg>", activity=True)]
                paging = {"hasMore": True, "nextCursor": "previous"}
            else:
                turns = [turn(identity, f"{chats[identity]['title']}的回复")]
                paging = {"hasMore": False}
            return await route.fulfill(json={"thread": chats[identity], "turns": turns, "page": paging})
        return await route.fulfill(status=404, json={})

    await page.route(API, serve)
    await page.route_web_socket(API, lambda _: None)
    return calls, posts


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            if phase := os.environ.get("CODEX_WORKBENCH_CAPTURE"):
                folder = Path(os.environ["TEMP"]) / "codeyun" / "codex-workbench"
                folder.mkdir(parents=True, exist_ok=True)
                for width in (1280, 390):
                    capture = await browser.new_page(viewport={"width": width, "height": 840}, service_workers="block", reduced_motion="reduce")
                    await capture.clock.set_fixed_time(datetime(2026, 11, 27, 4, 0, tzinfo=timezone.utc))
                    await attach(capture, admin=True)
                    await capture.goto(BASE + PAGE_PATH + "?ui=1&thread=alpha", wait_until="commit")
                    await expect(capture.locator(".feed strong")).to_have_text("最新回复", timeout=30000)
                    await capture.get_by_role("checkbox", name="自动同步").uncheck()
                    await capture.screenshot(path=folder / f"{phase}-{width}.png", animations="disabled")
                    if width == 390:
                        await capture.locator('[data-mobile-tool="chats"]').click()
                        await expect(capture.get_by_role("treeitem", name="甲聊天")).to_be_visible()
                        await capture.screenshot(path=folder / f"{phase}-navigation-{width}.png", animations="disabled")
                        await capture.get_by_role("button", name="关闭工具").click()
                        await capture.locator('[data-mobile-tool="execution"]').click()
                    else:
                        await capture.get_by_role("button", name="查看执行详情").click()
                    await expect(capture.get_by_role("checkbox", name="在对话中展示过程消息")).to_be_visible()
                    await capture.screenshot(path=folder / f"{phase}-execution-{width}.png", animations="disabled")
                    await capture.close()
                if os.environ.get("CODEX_WORKBENCH_CAPTURE_ONLY"):
                    return
            page = await browser.new_page(service_workers="block")
            calls, posts = await attach(page, admin=True)
            legacy_requests = []
            page.on("request", lambda request: legacy_requests.append(request.url)
                    if not urlsplit(request.url).path.endswith(".css")
                    and re.search(r"/(?:mountWorkbenchFrame|vue-runtime|vue-router|pinia|element-plus)[-./]", request.url) else None)
            await page.goto(BASE + PAGE_PATH + "?ui=1&thread=alpha", wait_until="commit")
            feed = page.locator(".codex-workbench .feed")
            await expect(feed.locator("strong")).to_have_text("最新回复", timeout=30000)
            user_message = feed.locator(".codex-workbench-message.user")
            assert await user_message.evaluate("""message => {
                const bubble = message.querySelector('.message-body');
                return Math.abs(message.getBoundingClientRect().right - bubble.getBoundingClientRect().right) < 1;
            }""")
            await expect(feed.get_by_text("原来的问题")).to_be_visible()
            assert not await page.evaluate("Boolean(window.fixtureUnsafe)")
            assert not await feed.locator("[onload]").count()
            assert not posts
            await expect(page.get_by_role("treeitem", name="远程聊天")).to_have_count(0)
            await expect(page.get_by_role("treeitem", name="其他应用")).to_have_count(0)
            await expect(page.get_by_role("treeitem", name="甲聊天")).to_have_count(1)
            await page.get_by_role("checkbox", name="自动同步").uncheck()

            await page.get_by_role("button", name="加载更早消息").click()
            await expect(feed.get_by_text("最早的聊天内容")).to_be_visible()
            assert ("GET", THREADS + "/alpha", "cursor=previous") in calls
            await page.get_by_role("button", name="刷新", exact=True).click()
            await expect(page.get_by_role("button", name="刷新", exact=True)).to_be_enabled()
            await expect(feed.get_by_text("最早的聊天内容")).to_be_visible()
            await expect(page.get_by_role("button", name="加载更早消息")).to_have_count(0)

            await page.get_by_role("button", name="查看执行详情").click()
            await expect(page.get_by_role("checkbox", name="在对话中展示过程消息")).to_be_visible()
            await page.get_by_text("命令执行 · 已完成").click()
            await expect(page.get_by_text('"command": "fixture command"', exact=False)).to_be_visible()
            await page.get_by_role("button", name="查看执行详情").click()

            # A layout saved through the window menu must survive a fresh route mount.
            await page.get_by_role("menuitem", name="窗口", exact=True).click()
            await page.get_by_role("menuitem", name="区域", exact=True).hover()
            await page.get_by_role("menuitem", name="✓ 左侧").click()
            await expect(page.get_by_role("treeitem", name="甲聊天")).to_be_hidden()
            await page.reload(wait_until="commit")
            await expect(feed.get_by_text("原来的问题")).to_be_visible()
            await expect(page.get_by_role("treeitem", name="甲聊天")).to_be_hidden()
            await page.get_by_role("menuitem", name="窗口", exact=True).click()
            await page.get_by_role("menuitem", name="恢复默认布局", exact=True).click()
            await expect(page.get_by_role("treeitem", name="甲聊天")).to_be_visible()

            composer = page.get_by_role("textbox", name="继续聊天")
            await composer.fill("给甲的草稿")
            await page.get_by_role("treeitem", name="乙聊天").click()
            await expect(feed.get_by_text("乙聊天的回复")).to_be_visible()
            await expect(composer).to_have_value("")
            await composer.fill("给乙的草稿")
            await page.get_by_role("tab", name="甲聊天").click()
            await expect(composer).to_have_value("给甲的草稿")
            await expect(page).to_have_url(re.compile(r"[?&]thread=alpha(?:&|$)"))

            await composer.press("Enter")
            await expect(page.get_by_role("alert")).to_contain_text(CONFLICT)
            await expect(composer).to_have_value("给甲的草稿")
            assert posts == [(THREADS + "/alpha/messages", {"prompt": "给甲的草稿"})]
            await page.get_by_role("button", name="在 fixture-project 中新建会话").click()
            new_composer = page.get_by_role("textbox", name="新聊天消息")
            await expect(new_composer).to_be_focused()
            await new_composer.fill("创建项目会话")
            await page.get_by_role("button", name="发送 ↑").click()
            await expect(page.get_by_role("tab", name="新建会话")).to_have_attribute("aria-selected", "true")
            await expect(feed.get_by_text("新建会话的回复")).to_be_visible()
            assert posts[-1] == (THREADS, {"prompt": "创建项目会话", "project_id": "fixture-project"})
            assert len(posts) == 2
            assert parse_qs(urlsplit(page.url).query) == {"ui": ["1"], "thread": ["created"]}

            await page.goto(BASE + PAGE_PATH + "?ui=1&thread=remote", wait_until="commit")
            await expect(page.get_by_role("alert")).to_contain_text("404", timeout=30000)
            await page.get_by_role("textbox", name="继续聊天").fill("不能发往未确认的会话")
            await expect(page.get_by_role("button", name="发送 ↑")).to_be_disabled()
            assert len(posts) == 2
            assert not legacy_requests, legacy_requests

            denied = await browser.new_page(service_workers="block")
            denied_calls, _ = await attach(denied, admin=False)
            await denied.goto(BASE + PAGE_PATH + "?ui=1&thread=alpha", wait_until="commit")
            await expect(denied.get_by_role("heading", name="当前账号无权访问该功能")).to_be_visible(timeout=30000)
            assert not denied_calls
        finally:
            await browser.close()
    print("Codex Workbench React fixture passed")


if __name__ == "__main__":
    asyncio.run(main())
