"""A real seed, stable full scans and exact parent identity still govern readiness."""
import json
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from backend.core.baidu_netdisk import listing


class Browser:
    def __init__(self, *, seed=True, normal_stops=False):
        self.tab_ids = ["existing-user-tab"]
        self.events = []
        self.seed, self.normal_stops = seed, normal_stops
        self.mode = "normal"

    def new_tab(self):
        b = self
        b.tab_ids.append("own")

        def mode_none():
            b.mode = "none"
            b.events.append("none")

        def navigate(url):
            b.events.append("navigate")
            b.aborted = b.mode == "normal" and b.normal_stops

        def wait(**kwargs):
            b.events.append("wait")
            return SimpleNamespace(url="https://pan.baidu.com/api/list?dir=/") if b.seed and not b.aborted else False

        def fetch(js, url):
            q = parse_qs(urlsplit(url).query)
            path, page = q["dir"][0], int(q["page"][0])
            rows = []
            if page == 1:
                rows = [{"fs_id": 7, "server_filename": "a", "path": "/a", "isdir": 1,
                         "size": 0, "server_mtime": 1}] if path == "/" else [
                    {"fs_id": 8, "server_filename": "f", "path": "/a/f", "isdir": 0,
                     "size": 1, "server_mtime": 1}]
            b.events.append((path, page))
            return {"status": 200, "text": json.dumps({"errno": 0, "list": rows})}

        return SimpleNamespace(
            tab_id="own", url="https://pan.baidu.com/disk/main",
            set=SimpleNamespace(load_mode=SimpleNamespace(none=mode_none)),
            get=navigate, run_js=fetch, close=lambda: b.tab_ids.remove("own"),
            listen=SimpleNamespace(start=lambda **kw: b.events.append("listen"), wait=wait,
                                   stop=lambda: b.events.append("stop")))

    @contextmanager
    def context(self):
        yield SimpleNamespace(browser=self)


def read(browser, **kwargs):
    return listing.list_directory("/a", expected_id="7", context=browser.context,
                                  pace=lambda: None, **kwargs)


def test_own_tab_mode_avoids_page_load_abort_without_skipping_scans():
    normal = Browser(normal_stops=True)
    assert read(normal)["reason"] == "seed_not_captured"
    b = Browser(normal_stops=True)
    result = read(b, seed_navigation_mode="none")
    assert result["status"] == "listed" and result["complete"] and result["id"] == "7"
    assert b.events[:4] == ["listen", "none", "navigate", "wait"]
    assert b.events.count(("/", 1)) == 2  # exact parent before and after
    assert b.events.count(("/a", 1)) == b.events.count(("/a", 2)) == 2
    assert b.tab_ids == normal.tab_ids == ["existing-user-tab"]
    assert result["cleanup"]["listener"] == "stopped"


def test_none_mode_still_requires_seed_and_exact_identity():
    b = Browser(seed=False)
    assert read(b, seed_navigation_mode="none")["reason"] == "seed_not_captured"
    b = Browser()
    result = listing.list_directory("/a", expected_id="wrong", context=b.context,
                                    pace=lambda: None, seed_navigation_mode="none")
    assert result["status"] != "listed" and result["reason"] == "identity_not_proven"
    assert ("/a", 1) not in b.events
    assert b.tab_ids == ["existing-user-tab"]


@pytest.mark.parametrize("fn", [listing.list_directory, listing.resolve_remote])
def test_invalid_mode_rejected_before_browser_access(fn):
    def forbidden():
        raise AssertionError("must validate mode before opening browser")
    assert fn("/a", context=forbidden, seed_navigation_mode="arbitrary")["status"] == "invalid"


def test_default_navigation_keeps_existing_behavior():
    b = Browser()
    assert read(b)["status"] == "listed"
    assert "none" not in b.events
