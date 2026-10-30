"""市场监管总局缺陷产品召回技术中心召回公告（sd-3c18aaf514ff）续采适配器。

续采首轮已下载的 8442 条详情页/召回公告页与 3094 张正文图片；本适配器只取
state.json 中尚未落盘的详情页与图片，请求间隔沿用首轮 10-13s，403/412/429 或限流文案
触发 site_guard.trip 熔断并停机。单素材上限 20GB，超出部分写入 scope.note。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

MATERIAL_ID = "sd-3c18aaf514ff"
ROOT = Path("F:/data/m2610skilldep/市场营销/公关与舆情管理/市场监管总局缺陷产品召回技术中心召回公告_sd-3c18aaf514ff")
BASE = "https://www.samrdprc.org.cn"
UNIT = BASE + "/api-gateway/jpaas-publish-server/front/page/build/unit"
SOURCE_URL = "https://www.samrdprc.org.cn/"
STATE_REL = "evidence/download-state.json"
MANIFEST_PATH = Path("C:/home/chenkunze/data/m2603codeyun/codepc_mf/skilldep-resume/manifests/sd-3c18aaf514ff.json")
GAP = (10.0, 13.0)
MAX_BYTES = 20 * 1024 ** 3
IMG_RE = re.compile(r"/picture/\d{5,6}/[0-9a-f]{32}\.(?:png|jpe?g|gif|bmp|webp)$", re.I)
CAPTCHA_TEXTS = ("验证码", "人机验证", "滑动验证")
QUERY = {"parseType": "bulidstatic", "webId": "VCswhVy4jx8aJOSwL9vnk",
         "tplSetId": "EUiBCTIffX3miw82HR5TP", "pageType": "column",
         "tagId": "分页列表", "editType": "null", "pageId": "WECv6bGROQomXvG1juqWU"}


class Stop(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _rj(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def art_name(u: str) -> str:
    return urlsplit(u).path.rstrip("/").rsplit("/", 1)[-1]


def images_of(body: bytes, base: str) -> list[str]:
    soup = BeautifulSoup(body, "html.parser")
    box = soup.select_one(".content.zw") or soup
    out = []
    for img in box.find_all("img"):
        src = (img.get("src") or "").strip()
        u = urljoin(base, src)
        if urlsplit(u).netloc.endswith("samrdprc.org.cn") and IMG_RE.search(urlsplit(u).path):
            out.append(u)
    return list(dict.fromkeys(out))


class Crawler:
    def __init__(self, root: Path, max_bytes: int, trial: int | None, registry=None):
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.registry = registry
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.session.headers["Accept"] = "*/*"
        self.saved_pages = 0
        self.saved_images = 0
        self.skipped: list[dict[str, Any]] = []
        self.stopped: str | None = None
        self.state_path = self.root / STATE_REL
        self.state = _rj(self.state_path, None)
        if self.state is None:
            self.state = {"created": now(), "columns": {}, "pages": {}, "images": {}, "failed": {}}
        self.state.setdefault("columns", {})
        self.state.setdefault("pages", {})
        self.state.setdefault("images", {})
        self.state.setdefault("failed", {})
        self.used_bytes = self._bytes_on_disk()

    def _bytes_on_disk(self) -> int:
        total = 0
        if self.root.exists():
            for f in self.root.rglob("*"):
                if f.is_file():
                    total += f.stat().st_size
        return total

    def _save_state(self) -> None:
        _wj(self.state_path, self.state)

    def _request(self, method: str, url: str, **kw) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f"已达到试跑请求上限 {self.trial}", 0)
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        last_exc = None
        for attempt in range(3):
            try:
                resp = self.session.request(method, url, timeout=60, **kw)
                self.last = time.time()
                break
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                last_exc = exc
                self.last = time.time()
                time.sleep(30 * (attempt + 1))
        else:
            raise Stop(f"网络错误：{type(last_exc).__name__}: {last_exc}", 1)
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=True)
        if reason:
            if self.registry is not None:
                trip(self.registry, url, reason)
            raise Stop(f"触发熔断 {reason}：{url}", 2)
        if resp.status_code in (401, 402):
            raise Stop(f"HTTP {resp.status_code}，需要登录/付费：{url}", 3)
        low = body[:65536].decode("utf-8", errors="ignore").lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise Stop(f"页面出现验证码，停止且不绕过：{url}", 3)
        if resp.status_code in (500, 502, 503, 504):
            # transient: one retry
            time.sleep(random.uniform(60, 180))
            self.requests += 1
            if self.trial is not None and self.requests > self.trial:
                raise Stop(f"已达到试跑请求上限 {self.trial}", 0)
            resp2 = self.session.request(method, url, timeout=60, **kw)
            self.last = time.time()
            reason2 = throttle_reason(resp2.status_code, resp2.content, expect_body=True)
            if reason2:
                if self.registry is not None:
                    trip(self.registry, url, reason2)
                raise Stop(f"触发熔断 {reason2}：{url}", 2)
            return resp2
        return resp

    def _check_bytes(self, size: int) -> None:
        if self.used_bytes + size > self.max_bytes:
            raise Stop(f"超过单素材上限 {self.max_bytes} 字节", 0)

    def _write_atomic(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmpw")
        tmp.write_bytes(data)
        os.replace(tmp, path)

    def _fetch_page(self, url: str, sub: str) -> bytes | None:
        entry = self.state["pages"].get(url)
        if entry:
            p = self.root / entry["path"]
            if p.is_file():
                return p.read_bytes()
        self._check_bytes(0)
        try:
            resp = self._request("GET", url)
        except Stop:
            raise
        except Exception as exc:  # noqa: BLE001
            self.state["failed"][url] = f"network: {exc}"
            self._save_state()
            return None
        body = resp.content
        if resp.status_code >= 400:
            self.state["failed"][url] = f"HTTP {resp.status_code}"
            self._save_state()
            return None
        txt = body[:200000].decode("utf-8", "ignore")
        if len(txt) < 20000 and any(c in txt for c in CAPTCHA_TEXTS):
            raise Stop(f"验证码页，停止：{url}", 3)
        rel = f"originals/pages/{sub}/{art_name(url)}"
        self._check_bytes(len(body))
        self._write_atomic(self.root / rel, body)
        self.state["pages"][url] = {"path": rel, "sha256": hashlib.sha256(body).hexdigest(),
                                    "size": len(body), "at": now()}
        self.used_bytes += len(body)
        self.saved_pages += 1
        self._save_state()
        return body

    def _fetch_image(self, url: str, page: str) -> None:
        entry = self.state["images"].get(url)
        if entry:
            p = self.root / entry["path"]
            if p.is_file():
                return
        rel = "originals/images/" + urlsplit(url).path.rsplit("/", 1)[-1]
        if (self.root / rel).is_file():
            self.state["images"][url] = {"path": rel, "sha256": None, "size": (self.root / rel).stat().st_size,
                                        "page": page, "at": now()}
            self._save_state()
            return
        self._check_bytes(0)
        try:
            resp = self._request("GET", url)
        except Stop:
            raise
        except Exception as exc:  # noqa: BLE001
            self.state["failed"][url] = f"network: {exc}"
            self._save_state()
            return
        body = resp.content
        if resp.status_code >= 400:
            self.state["failed"][url] = f"HTTP {resp.status_code}"
            self._save_state()
            return
        self._check_bytes(len(body))
        self._write_atomic(self.root / rel, body)
        self.state["images"][url] = {"path": rel, "sha256": hashlib.sha256(body).hexdigest(),
                                    "size": len(body), "page": page, "at": now()}
        self.used_bytes += len(body)
        self.saved_images += 1
        self._save_state()

    def _build_items(self) -> list[dict[str, Any]]:
        items = []
        for col, c in self.state.get("columns", {}).items():
            for i in c.get("items", []):
                items.append({**i, "col": col})
        items.sort(key=lambda i: i.get("date", ""), reverse=True)
        return items

    def run_normal(self) -> int:
        if self.registry is not None:
            try:
                assert_open(self.registry, SOURCE_URL)
            except SiteBlocked as exc:
                print(json.dumps({"error": str(exc)}, ensure_ascii=False))
                return 2
        items = self._build_items()
        if not items:
            print(json.dumps({"error": "download-state.json 中没有可续采的列表项"}, ensure_ascii=False))
            return 1
        total = len(items)
        for idx, it in enumerate(items, 1):
            if self.used_bytes >= self.max_bytes:
                self.stopped = f"达到字节上限 {self.max_bytes}"
                break
            todo = [(it["url"], it["col"])]
            if it.get("announcement"):
                todo.append((it["announcement"], "召回公告"))
            for u, sub in todo:
                if self.used_bytes >= self.max_bytes:
                    self.stopped = f"达到字节上限 {self.max_bytes}"
                    break
                try:
                    body = self._fetch_page(u, sub)
                except Stop as exc:
                    if exc.code in (0, 2, 3):
                        self.stopped = str(exc)
                        self.state["stopped_reason"] = self.stopped
                        self._save_state()
                        raise
                    body = None
                if body is None:
                    entry = self.state["pages"].get(u)
                    body = (self.root / entry["path"]).read_bytes() if entry and (self.root / entry["path"]).is_file() else None
                if body is None:
                    continue
                try:
                    for iu in images_of(body, u):
                        if iu in self.state.get("failed", {}):
                            continue
                        e = self.state["images"].get(iu)
                        if e and (self.root / e["path"]).is_file():
                            continue
                        self._fetch_image(iu, u)
                except Stop as exc:
                    if exc.code in (0, 2, 3):
                        self.stopped = str(exc)
                        self.state["stopped_reason"] = self.stopped
                        self._save_state()
                        raise
            if idx % 25 == 0:
                self._save_state()
            if idx % 50 == 0 and self.registry is not None:
                try:
                    from ..progress import report_downloading
                    report_downloading(self.registry, MATERIAL_ID, self.root, self.used_bytes, source_url=SOURCE_URL)
                except Exception:  # noqa: BLE001
                    pass
            if idx % 200 == 0:
                logging.info("详情进度 %d/%d，图片 %d，失败 %d", idx, total, len(self.state["images"]), len(self.state["failed"]))
        self.state["status"] = "done" if not self.stopped else "stopped"
        if self.stopped:
            self.state["stopped_reason"] = self.stopped
        self._save_state()
        return 0

    def run_trial(self) -> int:
        # 1 list request + (trial-1) detail requests
        qp = dict(QUERY)
        qp["paramJson"] = json.dumps({"pageNo": 1, "pageSize": 15, "loadEnabled": True, "search": "{}"})
        resp = self._request("GET", UNIT, params=qp, headers={"Referer": BASE + "/xfpzh/index.html",
                                                             "X-Requested-With": "XMLHttpRequest"})
        js = resp.json()
        html = (js.get("data") or {}).get("html") or ""
        soup = BeautifulSoup(html, "html.parser")
        lis = soup.select(".page-content li")
        items = []
        seen = set()
        for li in lis:
            links = li.find_all("a", href=True)
            if not links:
                continue
            a = links[0]
            u = urljoin(BASE, a["href"])
            if u in seen:
                continue
            seen.add(u)
            sp = li.find("span")
            items.append({"url": u, "title": a.get("title") or a.get_text(strip=True),
                          "date": sp.get_text(strip=True) if sp else "", "col": "消费品召回",
                          "announcement": None})
            for x in links[1:]:
                if "zhgg" in x.get("href", ""):
                    items[-1]["announcement"] = urljoin(BASE, x["href"])
        list_rel = "originals/lists/消费品召回/page-0001.json"
        self._write_atomic(self.root / list_rel, resp.content)
        detail_budget = max(0, (self.trial or 1) - 1)
        for it in items[:detail_budget]:
            if self.used_bytes >= self.max_bytes:
                break
            try:
                self._fetch_page(it["url"], it["col"])
            except Stop:
                raise
        self._save_state()
        return 0

    def register(self) -> dict[str, Any]:
        items = self._build_items()
        all_urls = set()
        for it in items:
            all_urls.add(it["url"])
            if it.get("announcement"):
                all_urls.add(it["announcement"])
        present = sum(1 for u in all_urls if u in self.state["pages"] and (self.root / self.state["pages"][u]["path"]).is_file())
        # detail count: item urls only
        item_urls = [it["url"] for it in items]
        detail_count = sum(1 for u in item_urls if u in self.state["pages"] and (self.root / self.state["pages"][u]["path"]).is_file())
        missing = len(item_urls) - detail_count
        images_count = len(self.state.get("images", {}))
        columns_done = all(c.get("done") for c in self.state.get("columns", {}).values()) if self.state.get("columns") else True
        complete = missing == 0 and columns_done and len(items) > 0
        status = "downloaded" if complete else "partial"
        note = (f"市场监管总局缺陷产品召回技术中心召回公告：已取详情 {detail_count} 条（含召回公告）/ 共 {len(items)} 条；"
                f"图片 {images_count} 张；缺 {missing} 条详情")
        if self.stopped:
            note += f"；停止：{self.stopped}"
        if self.used_bytes >= self.max_bytes and missing > 0:
            note += "；达到 20GB 单素材上限，余量待续采"
        note = note[:2000]
        rec = {
            "device_id": self.registry.device_id,
            "device_name": self.registry.device_name,
            "availability": "windows_local",
            "status": status,
            "path": self.root.as_posix(),
            "size_bytes": self.used_bytes,
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "manifest_path": MANIFEST_PATH.as_posix() if MANIFEST_PATH.is_file() else None,
            "manifest_sha256": sha256_file(MANIFEST_PATH) if MANIFEST_PATH.is_file() else None,
            "scope": {"items": detail_count, "note": note},
        }
        return register_and_verify(self.registry, MATERIAL_ID, rec)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_3c18aaf514ff",
        description="samrdprc.org.cn 召回公告续采适配器",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="字节上限，默认 20GB")
    parser.add_argument("--root", type=Path, default=ROOT, help="输出目录")
    parser.add_argument("--system-ca", action="store_true", help="使用 Windows 证书库")
    args = parser.parse_args(argv)
    if args.system_ca:
        try:
            import truststore

            truststore.inject_into_ssl()
        except Exception:  # noqa: BLE001
            pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    is_trial = bool(trial_n and trial_dir)

    root = Path(trial_dir) if is_trial else Path(args.root)
    crawler = Crawler(root, max_bytes=args.max_bytes, trial=int(trial_n) if is_trial else None, registry=None)

    if is_trial:
        try:
            crawler.run_trial()
        except Stop as exc:
            logging.error("停止：%s", exc)
            crawler.state["stopped_reason"] = str(exc)
            crawler._save_state()
            if exc.code in (2, 3):
                print(json.dumps({"error": str(exc)}, ensure_ascii=False))
                return exc.code
        files = [f for f in crawler.root.rglob("*") if f.is_file()]
        print(json.dumps({"trial": True, "requests": crawler.requests, "files": len(files),
                          "bytes": crawler.used_bytes}, ensure_ascii=False))
        return 0 if files else 1

    try:
        from ..codehub import CodeHubSkillDep

        reg = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"CodeHub 连接失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    try:
        assert_open(reg, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    crawler.registry = reg
    try:
        crawler.run_normal()
    except Stop as exc:
        logging.error("停止：%s", exc)
        crawler.stopped = str(exc)
        crawler.state["stopped_reason"] = crawler.stopped
        crawler._save_state()
        if exc.code in (2, 3):
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return exc.code
    try:
        res = crawler.register()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"register_error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    print(json.dumps({"registered": res.get("registered"), "error": res.get("register_error"),
                      "requests": crawler.requests, "files_pages": crawler.saved_pages,
                      "files_images": crawler.saved_images}, ensure_ascii=False))
    return 0 if res.get("registered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
