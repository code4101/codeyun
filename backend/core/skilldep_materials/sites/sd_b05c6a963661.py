"""国家新闻出版署 网络游戏审批信息续采（sd-b05c6a963661）。

首轮已取 15 个列表页、222 条公告、221 篇正文（2022-08 仅表头），本适配器只续取尚未落盘的公告页：
复用首轮列表页缓存发现全部公告 URL，跳过 raw/ 下已存在的页面；遇 403/412/429/限流文案熔断并停；
需要登录/付费/验证码时以非零退出并说明。试跑环境变量 SKILLDEP_RESUME_TRIAL / SKILLDEP_RESUME_TRIAL_DIR 生效时
只发有限请求、写入试跑目录且不登记 CodeHub。
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..progress import ProgressReporter, bytes_on_disk
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-b05c6a963661"
SOURCE_URL = "https://www.nppa.gov.cn/bsfw/jggs/yxspjg/"
FIRST_ROUND_DIR = Path(r"F:/CodeYun/materials/m2610skilldependency/staging/next-small-20261021/sd-b05c6a963661")
GAP = (3.3, 6.6)
BLOCK_TEXTS = ("访问过于频繁", "请求过于频繁", "操作过于频繁", "限制访问")
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
LOGIN_TEXTS = ("登录", "注册", "付费", "购买", "会员", "授权申请")
TRANSIENT_STATUSES = {500, 502, 503, 504}
GB = 1024 ** 3
MAX_BYTES = 20 * GB


class StopRequest(Exception):
    pass


class BlockedError(Exception):
    pass


class LoginError(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


class Crawler:
    def __init__(self) -> None:
        self.trial = bool(os.environ.get("SKILLDEP_RESUME_TRIAL"))
        if self.trial:
            self.max_requests = int(os.environ["SKILLDEP_RESUME_TRIAL"])
            self.out_root = Path(os.environ["SKILLDEP_RESUME_TRIAL_DIR"])
        else:
            self.max_requests = None
            self.out_root = FIRST_ROUND_DIR
        self.out_root.mkdir(parents=True, exist_ok=True)
        for sub in ("raw", "meta", "text", "lists"):
            (self.out_root / sub).mkdir(parents=True, exist_ok=True)

        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "zh-CN,zh;q=0.9"})
        self.session.trust_env = False
        self._last = 0.0
        self.requests = 0
        self.item_urls: list[str] = []
        self.seen_items: set[str] = set()
        self.fetched: set[str] = set()
        self.header_only: int = 0
        self.failed: list[dict[str, Any]] = []
        self.stopped_reason: str | None = None
        self.consecutive_fail = 0
        self.list_pages = 0
        self.registry = None
        self.reporter = None
        if not self.trial:
            from ..codehub import CodeHubSkillDep

            self.registry = CodeHubSkillDep()
            assert_open(self.registry, SOURCE_URL)
            existing = bytes_on_disk(self.out_root) if self.out_root.exists() else 0
            self.reporter = ProgressReporter(
                self.registry,
                MATERIAL_ID,
                self.out_root,
                source_url=SOURCE_URL,
                baseline_bytes=existing,
                announce=True,
                scope=lambda: {"items": len(self.fetched)},
            )

    def _pace(self) -> None:
        wait = self._last + GAP[0] - time.time()
        if wait > 0:
            time.sleep(wait)
        self._last = time.time() + random.uniform(0, GAP[1] - GAP[0])

    def _budget_ok(self) -> bool:
        return self.max_requests is None or self.requests < self.max_requests

    def _fetch(self, url: str) -> requests.Response:
        if not self._budget_ok():
            raise StopRequest("达到请求上限")
        self._pace()
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=(20, 90), allow_redirects=True)
        except requests.RequestException as exc:
            raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=True)
        if reason is not None:
            if self.registry is not None:
                trip(self.registry, url, reason)
            self.stopped_reason = "blocked"
            raise BlockedError(f"{reason}: {url}")
        if resp.status_code in TRANSIENT_STATUSES:
            raise RuntimeError(f"HTTP {resp.status_code}")
        resp.raise_for_status()
        low = resp.text.lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise LoginError(f"页面出现验证码：{url}")
        soup = BeautifulSoup(resp.text, "html.parser")
        if soup.select_one("div.m3pageEdit") is None and any(t in resp.text for t in LOGIN_TEXTS):
            raise LoginError(f"页面疑似需要登录/付费：{url}")
        return resp

    def _load_list_page(self, k: int) -> tuple[bytes, str]:
        url = SOURCE_URL if k == 0 else SOURCE_URL.rstrip("/") + f"/index_{k}.html"
        cached = None
        if not self.trial:
            cached_path = FIRST_ROUND_DIR / "lists" / f"page_{k:03d}.html"
            if cached_path.is_file() and cached_path.stat().st_size > 0:
                cached = cached_path.read_bytes()
        if cached is not None:
            return cached, url
        resp = self._fetch(url)
        return resp.content, resp.url

    def discover(self) -> None:
        k = 0
        while self._budget_ok():
            if not self.trial:
                cached_path = FIRST_ROUND_DIR / "lists" / ("page_%03d.html" % k)
                if not cached_path.is_file():
                    break
            try:
                body, base_url = self._load_list_page(k)
            except StopRequest:
                break
            except BlockedError:
                raise
            except LoginError:
                raise
            except Exception as exc:
                if "404" in str(exc) or "Not Found" in str(exc):
                    break
                self.failed.append({"key": f"list_{k}", "url": base_url, "reason": str(exc)[:300], "at": now()})
                break
            soup = BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")
            found = []
            seen_this = set()
            for a in soup.select("a[href]"):
                href = (a.get("href") or "").strip()
                if not re.search(r"t\d+_\d+\.html", href):
                    continue
                full = urljoin(base_url, href)
                if full in self.seen_items:
                    continue
                if full in seen_this:
                    continue
                seen_this.add(full)
                found.append(full)
            if not found:
                break
            for u in found:
                self.seen_items.add(u)
                self.item_urls.append(u)
            self.list_pages += 1
            k += 1
            if k > 60:
                break

    def _key_for(self, url: str) -> str:
        return Path(urlparse(url).path).stem

    def _existing(self, key: str) -> bool:
        meta = self.out_root / "meta" / f"{key}.json"
        if not meta.is_file():
            return False
        raw = self.out_root / "raw" / f"{key}.html"
        gz = self.out_root / "raw" / f"{key}.html.gz"
        return (raw.is_file() and raw.stat().st_size > 0) or (gz.is_file() and gz.stat().st_size > 0)

    def run_items(self) -> None:
        for url in list(self.item_urls):
            if not self._budget_ok():
                self.stopped_reason = self.stopped_reason or "max_requests"
                break
            key = self._key_for(url)
            if self._existing(key):
                self.fetched.add(key)
                try:
                    m = json.loads((self.out_root / "meta" / f"{key}.json").read_text(encoding="utf-8"))
                    if int(m.get("table_rows") or 0) <= 1:
                        self.header_only += 1
                except Exception:
                    pass
                continue
            try:
                resp = self._fetch(url)
            except StopRequest:
                self.stopped_reason = self.stopped_reason or "max_requests"
                break
            except BlockedError:
                raise
            except LoginError:
                raise
            except Exception as exc:
                self.failed.append({"key": key, "url": url, "status_code": None, "reason": str(exc)[:300], "at": now()})
                self.consecutive_fail += 1
                if self.consecutive_fail >= 5:
                    self.stopped_reason = "consecutive_failures"
                    break
                continue
            body = resp.content
            raw_path = self.out_root / "raw" / f"{key}.html"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_bytes(body)
            sha = hashlib.sha256(body).hexdigest()
            soup = BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")
            el = soup.select_one("div.m3pageEdit")
            title = ""
            if soup.title is not None:
                title = soup.title.get_text(strip=True)
            text = el.get_text("\n", strip=True) if el else ""
            text_path = self.out_root / "text" / f"{key}.txt"
            text_path.parent.mkdir(parents=True, exist_ok=True)
            text_path.write_text(f"标题：{title}\n原文：{url}\n\n{text}\n", encoding="utf-8")
            table_rows = 0
            if el is not None:
                table = el.find("table")
                if table is not None:
                    table_rows = len(table.find_all("tr"))
            if table_rows <= 1:
                self.header_only += 1
            meta = {
                "material_id": MATERIAL_ID,
                "key": key,
                "list_title": title or key,
                "list_date": "",
                "url": url,
                "final_url": resp.url,
                "content_type": resp.headers.get("Content-Type", ""),
                "charset": "UTF-8",
                "fetched_at": now(),
                "title": title,
                "body_selector": "div.m3pageEdit",
                "text_chars": len(re.sub(r"\s", "", text)),
                "table_rows": table_rows,
                "tables": 1 if el is not None and el.find("table") is not None else 0,
                "raw": {"path": raw_path.as_posix(), "size": len(body), "sha256": sha},
                "text": {"path": text_path.as_posix(), "size": text_path.stat().st_size},
                "attachments": [],
                "body_images": [],
            }
            _wj(self.out_root / "meta" / f"{key}.json", meta)
            self.fetched.add(key)
            self.consecutive_fail = 0
            if self.reporter is not None:
                self.reporter.update(bytes_on_disk(self.out_root))

    def _write_manifest(self) -> tuple[str, str]:
        files = []
        for sub in ("raw", "meta", "text"):
            base = self.out_root / sub
            if not base.exists():
                continue
            for f in sorted(base.iterdir()):
                if f.is_file():
                    files.append({"path": f"{sub}/{f.name}", "size_bytes": f.stat().st_size})
        manifest = {"material_id": MATERIAL_ID, "generated_at": now(), "file_count": len(files),
                    "files": files}
        mpath = self.out_root / "manifest.json"
        _wj(mpath, manifest)
        return mpath.as_posix(), __import__("hashlib").sha256(mpath.read_bytes()).hexdigest()

    def run(self) -> int:
        try:
            self.discover()
        except BlockedError as exc:
            print(f"BLOCKED {exc}", flush=True)
            return self._finish_blocked(str(exc))
        except LoginError as exc:
            print(f"LOGIN {exc}", flush=True)
            return 1
        except Exception as exc:
            print(f"FAILED discover: {exc}", flush=True)
            return 1

        try:
            self.run_items()
        except BlockedError as exc:
            print(f"BLOCKED {exc}", flush=True)
            return self._finish_blocked(str(exc))
        except LoginError as exc:
            print(f"LOGIN {exc}", flush=True)
            return 1
        except Exception as exc:
            print(f"FAILED items: {exc}", flush=True)
            return 1

        if self.reporter is not None:
            self.reporter.close()

        total = len(self.item_urls)
        fetched = len(self.fetched)
        if self.stopped_reason == "blocked":
            pass
        if self.stopped_reason == "max_requests":
            status = "partial"
        elif (fetched >= total and total > 0 and not self.failed and self.stopped_reason is None
              and self.header_only == 0):
            status = "downloaded"
        else:
            status = "partial"

        print(json.dumps({"status": status, "items": fetched, "total": total, "requests": self.requests,
                          "stopped_reason": self.stopped_reason, "failed": len(self.failed)}, ensure_ascii=False), flush=True)

        if self.trial:
            return 0

        note = f"列表 {self.list_pages} 页，公告 {fetched}/{total} 篇；表头空页 {self.header_only} 个"
        if self.stopped_reason == "max_bytes":
            note += "（达到单素材 20GB 上限，余量待续采）"
        if self.failed:
            note += f"；{len(self.failed)} 篇因服务端错误/超时重试后跳过"
        if self.stopped_reason == "blocked":
            note += f"（被限制访问后停止：{self.stopped_reason}）"
        if len(note) > 1900:
            note = note[:1900]

        mpath, msha = self._write_manifest()
        record = {
            "device_id": self.registry.device_id,
            "device_name": self.registry.device_name,
            "status": status,
            "availability": "windows_local",
            "source_url": SOURCE_URL,
            "path": self.out_root.as_posix(),
            "size_bytes": bytes_on_disk(self.out_root),
            "manifest_path": mpath,
            "manifest_sha256": msha,
            "finished_at": now(),
            "scope": {"items": fetched, "note": note},
        }
        try:
            res = register_and_verify(self.registry, MATERIAL_ID, record)
        except Exception as exc:
            print(json.dumps({"registered": False, "register_error": str(exc)[:500]}, ensure_ascii=False), flush=True)
            return 1
        print(json.dumps({"registered": res.get("registered"), "error": res.get("register_error")}, ensure_ascii=False), flush=True)
        return 0 if res.get("registered") else 1

    def _finish_blocked(self, reason: str) -> int:
        self.stopped_reason = "blocked"
        if self.reporter is not None:
            self.reporter.close()
        if self.trial:
            return 0
        # register partial
        fetched = len(self.fetched)
        total = len(self.item_urls) or None
        note = f"列表 {self.list_pages} 页，公告 {fetched}/{total if total else '?'} 篇（被限制访问后停止：{reason}）"
        mpath, msha = self._write_manifest()
        record = {
            "device_id": self.registry.device_id,
            "device_name": self.registry.device_name,
            "status": "partial",
            "availability": "windows_local",
            "source_url": SOURCE_URL,
            "path": self.out_root.as_posix(),
            "size_bytes": bytes_on_disk(self.out_root),
            "manifest_path": mpath,
            "manifest_sha256": msha,
            "finished_at": now(),
            "scope": {"items": fetched, "note": note[:1900]},
        }
        try:
            res = register_and_verify(self.registry, MATERIAL_ID, record)
            print(json.dumps({"registered": res.get("registered"), "error": res.get("register_error")}, ensure_ascii=False), flush=True)
            return 0 if res.get("registered") else 1
        except Exception as exc:
            print(json.dumps({"registered": False, "register_error": str(exc)[:500]}, ensure_ascii=False), flush=True)
            return 1


def main(argv=None) -> int:
    crawler = Crawler()
    return crawler.run()


if __name__ == "__main__":
    raise SystemExit(main())
