"""Verify that an old workbook link crosses the React permission gate before redirecting."""

import asyncio
import json
import re
import sys
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect


BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5173").rstrip("/")
KEY = "notes.sheets"
OLD = "/notes/workbooks/042?sheet=008&mode=%E9%80%9F%E6%9F%A5&ignored=1"
API = re.compile(r"^https?://[^/]+/api(?:/|$)")


async def attach(page, allowed):
    await page.add_init_script(f"localStorage.setItem('token', {json.dumps('workbook-redirect-fixture')})")
    await page.add_init_script("window.entryHistoryLength = history.length")
    calls = []

    async def respond(route):
        path = urlsplit(route.request.url).path
        if path == "/api/access/context/revision":
            return await route.fulfill(json={"revision": "fixture", "user_id": 42})
        if path == "/api/access/context":
            return await route.fulfill(json={
                "registry_version": 2, "navigation_revision": "fixture", "items": [], "overrides": {},
                "subject": {"kind": "user", "user_id": 42, "is_authenticated": True, "is_superuser": False},
                "effective_keys": [KEY] if allowed else [],
                "flat_items": {KEY: {"effective_value": allowed, "visible": allowed}},
            })
        if path == "/api/auth/me":
            return await route.fulfill(json={"id": 42, "username": "fixture", "is_superuser": False})
        if path == "/api/auth/me/navigation-preferences":
            return await route.fulfill(json={})
        calls.append(path)
        return await route.fulfill(status=404, json={})

    await page.route(API, respond)
    await page.route_web_socket("**/api/access/context/events", lambda _: None)
    return calls


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(channel="chrome", headless=True)
        try:
            page = await browser.new_page(service_workers="block")
            await attach(page, True)
            await page.goto(BASE + OLD, wait_until="commit")
            await expect(page).to_have_url(re.compile(r"/workbook/42\?"), timeout=30000)
            assert parse_qs(urlsplit(page.url).query) == {"sheet": ["8"], "view": ["lookup"]}, page.url
            assert await page.evaluate("history.length === window.entryHistoryLength")

            denied = await browser.new_page(service_workers="block")
            calls = await attach(denied, False)
            await denied.goto(BASE + OLD, wait_until="commit")
            await expect(denied.locator("[data-page-access=denied]")).to_be_visible(timeout=30000)
            assert urlsplit(denied.url).path == "/notes/workbooks/042" and not calls, calls
        finally:
            await browser.close()
    print("workbook option normalization, replace history and permission gate passed")


if __name__ == "__main__":
    asyncio.run(main())
