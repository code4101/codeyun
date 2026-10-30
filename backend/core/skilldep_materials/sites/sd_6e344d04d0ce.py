"""国家中小学智慧教育平台·高质量基础性作业（sd-6e344d04d0ce）续采爬虫。

入口新闻页给出 48 册作业已上线；作业本体在国家中小学智慧教育平台
``/syncClassroom/basicWork`` 的静态内容库中。先读内容库索引与列表 JSON，
再逐册读取资源详情里的 PDF 直链与精确大小，跳过已下文件后继续下载。
请求间隔沿用首轮 10-20 秒；403/412/429 或限流文案会触发 site_guard 熔断。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-6e344d04d0ce"
SOURCE_URL = "http://www.moe.gov.cn/jyb_xwfb/gzdt_gzdt/s5987/202304/t20230421_1056607.html"
OUT_DIR = Path("F:/CodeYun/materials/m2610skilldependency/sd-6e344d04d0ce")
APP_ID = "e5649925-441d-4a53-b525-51a2f1c4e0a8"
LIBRARY_ID = "19f70da6-6f43-47be-bde4-48340f4ecae3"
SERVICE = "elearning_library"
CDN_BASE = "https://s-file-1.ykt.cbern.com.cn"
INDEX_REL = f"/v1/libraries/{LIBRARY_ID}/contents/actions/full/adapter"
INDEX_HASH = hashlib.sha256((INDEX_REL + "?sort_type=3").encode()).hexdigest()
INDEX_PATH = f"/zxx/api/zh-CN/{APP_ID}/{SERVICE}{INDEX_REL}"
INDEX_URL = f"{CDN_BASE}{INDEX_PATH}/{INDEX_HASH}.json"
DATA0_URL = f"{CDN_BASE}{INDEX_PATH}/{INDEX_HASH}/files/0.json"
DETAIL_URL = CDN_BASE + "/zxx/ndrs/special_edu/resources/details/{resource_id}.json"
ENTRY_BYTES = 15927
GAP = (10.0, 20.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
LOGIN_TEXTS = ("请登录", "登录后", "账号登录", "扫码登录", "购买后", "付费")
TRANSIENT_STATUSES = {500, 502, 503, 504}
log = logging.getLogger("sd_6e344d04d0ce")


class StopRun(RuntimeError):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class BudgetExceeded(StopRun):
    def __init__(self) -> None:
        super().__init__("已达到试跑请求数上限", 0)


class RetryAnotherHost(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rj(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _safe(name: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name)).strip(" .")
    return value[:80] or "item"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_manifest(root: Path) -> dict[str, Any]:
    manifest = _rj(root / "manifest.json", None)
    if not isinstance(manifest, dict):
        manifest = {}
    manifest.setdefault("material_id", MATERIAL_ID)
    manifest.setdefault("source_url", SOURCE_URL)
    manifest.setdefault("files", {})
    return manifest


def _save_manifest(root: Path, manifest: dict[str, Any]) -> str:
    files = manifest.get("files", {})
    manifest["file_count"] = len(files)
    manifest["pdf_count"] = sum(1 for e in files.values() if e.get("kind") == "pdf")
    manifest["payload_bytes"] = sum(int(e.get("size_bytes") or 0) for e in files.values())
    manifest["pdf_bytes"] = sum(int(e.get("size_bytes") or 0) for e in files.values()
                                if e.get("kind") == "pdf" and _verified_file(root, e))
    manifest["updated_at"] = _now()
    path = root / "manifest.json"
    _wj(path, manifest)
    return sha256_file(path)


def _verified_file(root: Path, entry: dict[str, Any] | None) -> bool:
    if not isinstance(entry, dict) or not entry.get("path"):
        return False
    path = root / entry["path"]
    return path.is_file() and path.stat().st_size == int(entry.get("size_bytes") or -1)


class Crawler:
    def __init__(self, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None, registry=None):
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.registry = registry
        self.requests = 0
        self._last_request = 0.0
        self.new_bytes = 0
        self.manifest = _load_manifest(self.root)
        for key, entry in list(self.manifest["files"].items()):
            if entry.get("kind") == "pdf" and not _verified_file(self.root, entry):
                del self.manifest["files"][key]
        self.state: dict[str, Any] = _rj(self.root / "state.json", {}) or {}
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": "https://basic.smartedu.cn/",
        })
        self.items: list[dict[str, Any]] = []
        self.details: dict[str, dict[str, Any]] = {}
        self.downloaded: set[str] = set()
        self.skipped: list[dict[str, Any]] = []
        self.stop_reason = ""
        self.stop_code = 0
        self.reporter = None
        if registry is not None:
            from ..progress import ProgressReporter

            self.reporter = ProgressReporter(registry, MATERIAL_ID, self.root, source_url=SOURCE_URL, announce=True)

    def _pace(self) -> None:
        if self._last_request:
            wait = random.uniform(*GAP) - (time.time() - self._last_request)
            if wait > 0:
                time.sleep(wait)
        self._last_request = time.time()

    def _before_request(self) -> None:
        if self.trial is not None and self.requests >= self.trial:
            raise BudgetExceeded()
        self._pace()
        self.requests += 1

    def _check_response(self, resp: requests.Response, body: bytes, *, expect_body: bool = True) -> None:
        reason = throttle_reason(resp.status_code, body, expect_body=expect_body)
        if reason:
            if self.registry is not None:
                trip(self.registry, resp.url, reason)
            raise StopRun(f"站点限流：{reason}（{resp.url}）", 2)
        if resp.status_code in (401, 402):
            raise StopRun(f"需要登录或付费：HTTP {resp.status_code}（{resp.url}）", 3)
        if resp.status_code in TRANSIENT_STATUSES:
            raise StopRun(f"站点暂时不可用：HTTP {resp.status_code}（{resp.url}）", 1)
        if resp.status_code >= 400:
            raise RetryAnotherHost(f"HTTP {resp.status_code}（{resp.url}）")
        content_type = (resp.headers.get("Content-Type") or "").lower()
        if "html" in content_type and len(body) < 65536:
            low = body.decode("utf-8", errors="ignore").lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise StopRun(f"页面出现验证码，停止且不绕过（{resp.url}）", 3)
            if any(t.lower() in low for t in LOGIN_TEXTS):
                raise StopRun(f"页面要求登录/付费，停止（{resp.url}）", 3)

    def _get(self, url: str, *, headers: dict[str, str] | None = None) -> requests.Response:
        last: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            self._before_request()
            try:
                resp = self.session.get(url, timeout=60, headers=headers or {})
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                last = exc
                if attempt >= MAX_RETRIES:
                    raise StopRun(f"网络错误：{type(exc).__name__}: {exc}（{url}）", 1) from exc
                wait = random.uniform(*RETRY_WAITS)
                log.warning("RETRY %s/%s in %.0fs after %s: %s", attempt + 1, MAX_RETRIES, wait, exc, url)
                time.sleep(wait)
                continue
            if resp.status_code in TRANSIENT_STATUSES and attempt < MAX_RETRIES:
                wait = random.uniform(*RETRY_WAITS)
                log.warning("RETRY %s/%s in %.0fs after HTTP %s: %s", attempt + 1, MAX_RETRIES, wait,
                            resp.status_code, url)
                time.sleep(wait)
                continue
            body = resp.content
            self._check_response(resp, body, expect_body=True)
            return resp
        raise StopRun(f"网络错误：{last}（{url}）", 1)

    def _get_json(self, url: str) -> tuple[Any, bytes]:
        resp = self._get(url, headers={"Accept": "application/json, text/plain, */*"})
        body = resp.content
        try:
            return json.loads(body.decode(resp.encoding or "utf-8")), body
        except ValueError as exc:
            raise StopRun(f"响应不是 JSON：{body[:120]!r}（{url}）", 1) from exc

    def _save_bytes(self, rel: str, url: str, body: bytes, kind: str, **extra: Any) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        self.manifest["files"][url] = {
            "path": rel,
            "source_url": url,
            "size_bytes": len(body),
            "sha256": _sha256_bytes(body),
            "kind": kind,
            "fetched_at": _now(),
            **extra,
        }
        _save_manifest(self.root, self.manifest)

    def _cached_json(self, url: str, rel: str) -> Any | None:
        entry = self.manifest["files"].get(url)
        if _verified_file(self.root, entry):
            return _rj(self.root / entry["path"], None)
        return None

    def _fetch_json(self, url: str, rel: str, kind: str, **extra: Any) -> Any:
        cached = self._cached_json(url, rel)
        if cached is not None:
            return cached
        data, body = self._get_json(url)
        self._save_bytes(rel, url, body, kind, **extra)
        return data

    def _read_index(self) -> list[str]:
        if self.trial is not None:
            return [DATA0_URL]
        data = self._fetch_json(INDEX_URL, "metadata/library-index.json", "metadata")
        files = data.get("files") if isinstance(data, dict) else None
        urls = [urljoin(CDN_BASE + "/", str(x)) for x in files or [] if str(x).strip()]
        return urls or [DATA0_URL]

    def _load_items(self) -> list[dict[str, Any]]:
        urls = self._read_index()
        by_id: dict[str, dict[str, Any]] = {}
        for pos, url in enumerate(urls):
            try:
                data = self._fetch_json(url, f"metadata/library-contents-{pos}.json", "metadata")
            except RetryAnotherHost:
                if pos == 0 and self.trial is not None:
                    data = self._fetch_json(INDEX_URL, "metadata/library-index.json", "metadata")
                    files = data.get("files") if isinstance(data, dict) else None
                    for n, path in enumerate(files or []):
                        extra_url = urljoin(CDN_BASE + "/", str(path))
                        items = self._fetch_json(extra_url, f"metadata/library-contents-{n}.json", "metadata")
                        if isinstance(items, list):
                            for item in items:
                                rid = str(item.get("resource_id") or item.get("unit_id") or "")
                                if rid:
                                    by_id[rid] = item
                    break
                raise
            if not isinstance(data, list):
                raise StopRun(f"内容库不是列表：{url}", 1)
            for item in data:
                rid = str(item.get("resource_id") or item.get("unit_id") or "")
                if rid:
                    by_id[rid] = item
        return list(by_id.values())

    def _detail(self, item: dict[str, Any]) -> dict[str, Any] | None:
        rid = str(item.get("resource_id") or item.get("unit_id") or "")
        if not rid:
            return None
        if rid in self.details:
            return self.details[rid]
        url = DETAIL_URL.format(resource_id=rid)
        data = self._fetch_json(url, f"metadata/details/{_safe(rid)}.json", "metadata", resource_id=rid)
        if not isinstance(data, dict):
            raise StopRun(f"资源详情不是对象：{url}", 1)
        self.details[rid] = data
        return data

    @staticmethod
    def _pdf_source(detail: dict[str, Any]) -> tuple[str | None, int | None]:
        items = detail.get("ti_items") or []
        source = next((x for x in items if x.get("ti_file_flag") == "source"), None)
        if source is None:
            source = next((x for x in items if x.get("ti_format") == "pdf"), None)
        if not source:
            return None, None
        urls = [str(u) for u in source.get("ti_storages") or [] if str(u).startswith("http")]
        size = source.get("ti_size")
        try:
            size_int = int(size) if size is not None else None
        except (TypeError, ValueError):
            size_int = None
        return (urls[0] if urls else None), size_int

    def _download_pdf(self, urls: list[str], target: Path, expected: int | None) -> tuple[int, str]:
        part = target.with_name(target.name + ".part")
        last: Exception | None = None
        for url in urls:
            try:
                return self._download_one(url, target, part, expected)
            except RetryAnotherHost as exc:
                last = exc
                log.warning("mirror failed: %s", exc)
                continue
        raise RetryAnotherHost(str(last) if last else "没有可用的下载镜像")

    def _download_one(self, url: str, target: Path, part: Path, expected: int | None) -> tuple[int, str]:
        offset = part.stat().st_size if part.is_file() else 0
        if expected is not None and offset == expected and offset > 0:
            digest = hashlib.sha256()
            with part.open("rb") as fh:
                first = fh.read(8)
                if first.startswith(b"%PDF"):
                    fh.seek(0)
                    for chunk in iter(lambda: fh.read(CHUNK), b""):
                        digest.update(chunk)
                    os.replace(part, target)
                    return offset, digest.hexdigest()
            part.unlink(missing_ok=True)
            offset = 0
        if expected is not None and offset > expected:
            part.unlink(missing_ok=True)
            offset = 0
        headers: dict[str, str] = {}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        self._before_request()
        try:
            resp = self.session.get(url, timeout=120, headers=headers, stream=True)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            raise StopRun(f"下载网络错误：{type(exc).__name__}: {exc}（{url}）", 1) from exc
        try:
            if resp.status_code in (401, 402):
                body = resp.content
                self._check_response(resp, body)
            if resp.status_code in (403, 412, 429):
                body = resp.content
                self._check_response(resp, body, expect_body=False)
            if resp.status_code in (404, 410):
                raise RetryAnotherHost(f"HTTP {resp.status_code}（{url}）")
            if resp.status_code in TRANSIENT_STATUSES:
                raise RetryAnotherHost(f"HTTP {resp.status_code}（{url}）")
            if resp.status_code >= 400:
                raise RetryAnotherHost(f"HTTP {resp.status_code}（{url}）")
            if offset and resp.status_code == 200:
                offset = 0
            first = b""
            mode = "ab" if offset and resp.status_code == 206 else "wb"
            digest = hashlib.sha256()
            size = offset
            if mode == "ab" and part.is_file():
                with part.open("rb") as old:
                    for chunk in iter(lambda: old.read(CHUNK), b""):
                        digest.update(chunk)
            else:
                offset = 0
                size = 0
            part.parent.mkdir(parents=True, exist_ok=True)
            with part.open(mode) as fh:
                for chunk in resp.iter_content(CHUNK):
                    if not chunk:
                        continue
                    if not first:
                        first = chunk[:16]
                    if size == 0 and not chunk.lstrip().startswith(b"%PDF"):
                        low = chunk[:65536].decode("utf-8", errors="ignore").lower()
                        if any(t.lower() in low for t in CAPTCHA_TEXTS):
                            part.unlink(missing_ok=True)
                            raise StopRun(f"下载内容出现验证码（{url}）", 3)
                        if any(t.lower() in low for t in LOGIN_TEXTS):
                            part.unlink(missing_ok=True)
                            raise StopRun(f"下载内容要求登录/付费（{url}）", 3)
                        part.unlink(missing_ok=True)
                        raise RetryAnotherHost(f"不是 PDF 内容（{url}）")
                    size += len(chunk)
                    if expected is not None and size > expected:
                        part.unlink(missing_ok=True)
                        raise RetryAnotherHost(f"内容超过详情页大小 {expected}（{url}）")
                    digest.update(chunk)
                    fh.write(chunk)
                    self.new_bytes += len(chunk)
                    if self.reporter is not None:
                        self.reporter.update(self.new_bytes)
            if size <= 0:
                raise RetryAnotherHost(f"下载为空（{url}）")
            if expected is not None and size != expected:
                raise StopRun(f"下载不完整：{size}/{expected} 字节（{url}）", 1)
            os.replace(part, target)
            return size, digest.hexdigest()
        finally:
            resp.close()

    def _register_pdf(self, item: dict[str, Any], idx: int, url: str, size: int, sha: str) -> None:
        rid = str(item.get("resource_id") or item.get("unit_id") or "")
        title = str(item.get("title") or rid)
        rel = f"files/{idx:02d}-{_safe(title)}.pdf"
        self.manifest["files"][url] = {
            "path": rel,
            "source_url": url,
            "size_bytes": size,
            "sha256": sha,
            "kind": "pdf",
            "resource_id": rid,
            "title": title,
            "fetched_at": _now(),
        }
        self.downloaded.add(rid)
        _save_manifest(self.root, self.manifest)

    def _adopt_existing(self, item: dict[str, Any], idx: int, expected: int | None) -> bool:
        rid = str(item.get("resource_id") or item.get("unit_id") or "")
        entry = next((e for e in self.manifest["files"].values()
                      if e.get("kind") == "pdf" and e.get("resource_id") == rid), None)
        if _verified_file(self.root, entry):
            self.downloaded.add(rid)
            return True
        title = str(item.get("title") or rid)
        rel = f"files/{idx:02d}-{_safe(title)}.pdf"
        target = self.root / rel
        if target.is_file() and expected is not None and target.stat().st_size == expected:
            sha = sha256_file(target)
            self.manifest["files"][f"local:{rel}"] = {
                "path": rel,
                "source_url": str(item.get("snapshot") or SOURCE_URL),
                "size_bytes": expected,
                "sha256": sha,
                "kind": "pdf",
                "resource_id": rid,
                "title": title,
                "fetched_at": _now(),
            }
            self.downloaded.add(rid)
            _save_manifest(self.root, self.manifest)
            return True
        return False

    def run(self) -> dict[str, Any]:
        self.state.update({
            "material_id": MATERIAL_ID,
            "source_url": SOURCE_URL,
            "started_at": _now(),
            "status": "running",
            "requests": 0,
            "trial_limit": self.trial,
            "max_bytes": self.max_bytes,
            "downloaded": 0,
            "total": 0,
            "stopped_reason": "",
            "skipped": [],
        })
        _wj(self.root / "state.json", self.state)
        try:
            self.items = self._load_items()
            self.state["total"] = len(self.items)
            if not self.items:
                raise StopRun("内容库列表为空", 1)
            for idx, item in enumerate(self.items, 1):
                rid = str(item.get("resource_id") or item.get("unit_id") or "")
                if not rid:
                    continue
                if rid in self.downloaded:
                    continue
                if self._adopt_existing(item, idx, None):
                    continue
                detail = self._detail(item)
                url, expected = self._pdf_source(detail or {})
                if not url:
                    self.skipped.append({"resource_id": rid, "title": item.get("title"), "reason": "详情页没有 PDF 直链", "at": _now()})
                    continue
                if self._adopt_existing(item, idx, expected):
                    continue
                used = self._pdf_bytes()
                if used + (expected or 0) > self.max_bytes:
                    self.stop_reason = "max_bytes"
                    self.stop_code = 0
                    break
                title = str(item.get("title") or rid)
                rel = f"files/{idx:02d}-{_safe(title)}.pdf"
                target = self.root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                source = next((x for x in (detail or {}).get("ti_items") or [] if x.get("ti_file_flag") == "source"), None)
                if source is None:
                    source = next((x for x in (detail or {}).get("ti_items") or [] if x.get("ti_format") == "pdf"), None)
                urls = [str(u) for u in (source or {}).get("ti_storages") or [] if str(u).startswith("http")]
                if not urls:
                    self.skipped.append({"resource_id": rid, "title": title, "reason": "详情页没有可用镜像", "at": _now()})
                    continue
                try:
                    size, sha = self._download_pdf(urls, target, expected)
                except RetryAnotherHost as exc:
                    self.skipped.append({"resource_id": rid, "title": title, "reason": str(exc)[:300], "at": _now()})
                    continue
                self._register_pdf(item, idx, url, size, sha)
                log.info("[%s/%s] %s %s B %s", len(self.downloaded), len(self.items), title, size, url)
                self.state.update(downloaded=len(self.downloaded), requests=self.requests)
                _wj(self.root / "state.json", self.state)
            complete = len(self.downloaded) >= len(self.items) and not self.skipped and not self.stop_reason
            self.state["status"] = "done" if complete else "partial"
        except BudgetExceeded as exc:
            self.stop_reason = str(exc)
            self.stop_code = 0
            self.state["status"] = "partial"
            log.info("trial request budget reached after %s requests", self.requests)
        except StopRun as exc:
            self.stop_reason = str(exc)
            self.stop_code = exc.code
            self.state["status"] = "blocked" if exc.code == 2 else "failed"
            log.error("STOP %s", exc)
        except SiteBlocked as exc:
            self.stop_reason = str(exc)
            self.stop_code = 2
            self.state["status"] = "refused"
            log.error("REFUSED %s", exc)
        except Exception as exc:  # noqa: BLE001
            self.stop_reason = f"{type(exc).__name__}: {exc}"[:500]
            self.stop_code = 1
            self.state["status"] = "failed"
            log.exception("FAILED %s", exc)
        finally:
            if self.reporter is not None:
                self.reporter.close()
            self.state.update({
                "finished_at": _now(),
                "requests": self.requests,
                "downloaded": len(self.downloaded),
                "total": len(self.items),
                "bytes": self._pdf_bytes(),
                "stopped_reason": self.stop_reason,
                "skipped": self.skipped,
            })
            _wj(self.root / "state.json", self.state)
            self._write_csv()
            self._write_entry_source()
            manifest_sha = _save_manifest(self.root, self.manifest)
            self.state["manifest_sha256"] = manifest_sha
            _wj(self.root / "state.json", self.state)
        return self.state

    def _pdf_bytes(self) -> int:
        return sum(int(e.get("size_bytes") or 0) for e in self.manifest["files"].values()
                   if e.get("kind") == "pdf" and _verified_file(self.root, e))

    def _write_entry_source(self) -> None:
        path = self.root / "metadata/entry-source.json"
        if path.is_file():
            return
        _wj(path, {
            "material_id": MATERIAL_ID,
            "source_url": SOURCE_URL,
            "title": "国家中小学智慧教育平台上线高质量基础性作业",
            "first_round_bytes": ENTRY_BYTES,
            "note": "首轮已取入口页；本轮只续内容库 48 册作业 PDF。",
        })

    def _write_csv(self) -> None:
        rows = []
        for idx, item in enumerate(self.items, 1):
            rid = str(item.get("resource_id") or item.get("unit_id") or "")
            title = str(item.get("title") or rid)
            entry = next((e for e in self.manifest["files"].values()
                          if e.get("kind") == "pdf" and e.get("resource_id") == rid), None)
            rows.append({
                "index": idx,
                "title": title,
                "resource_id": rid,
                "subject": "/".join(str(t.get("title")) for t in item.get("tags") or []),
                "size_bytes": entry.get("size_bytes", "") if entry else "",
                "file": entry.get("path", "") if entry else "",
                "source_url": entry.get("source_url", "") if entry else "",
                "status": "downloaded" if entry and _verified_file(self.root, entry) else "missing",
            })
        path = self.root / "listing.csv"
        tmp = path.with_name("listing.csv.tmp")
        tmp.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["index", "title", "resource_id"])
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)

    def record(self, manifest_sha: str) -> dict[str, Any]:
        total = len(self.items)
        got = len(self.downloaded)
        used = self._pdf_bytes()
        complete = total > 0 and got >= total and not self.skipped and not self.stop_reason
        note = f"高质量基础性作业 {total} 册：已取 {got}/{total} 册，{used} 字节"
        if self.stop_reason == "max_bytes":
            note += f"；达到单素材 20GB 上限，剩余 {max(0, self.max_bytes - used)} 字节额度、{max(0, total - got)} 册未取"
        elif self.stop_reason:
            note += f"；停止：{self.stop_reason}"
        if self.skipped:
            note += f"；跳过 {len(self.skipped)} 册：" + "；".join(
                f"{s.get('title') or s.get('resource_id')}（{s.get('reason')}）" for s in self.skipped[:5])
        note = note[:2000]
        return {
            "device_id": self.registry.device_id,
            "device_name": self.registry.device_name,
            "status": "downloaded" if complete else "partial",
            "availability": "windows_local",
            "path": self.root.as_posix(),
            "size_bytes": used,
            "source_url": SOURCE_URL,
            "finished_at": _now(),
            "manifest_path": (self.root / "manifest.json").as_posix(),
            "manifest_sha256": manifest_sha,
            "scope": {"items": got, "note": note},
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_6e344d04d0ce",
        description="国家中小学智慧教育平台·高质量基础性作业续采",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--out", type=Path, help="输出目录（默认沿用首轮目录）")
    parser.add_argument("--no-register", action="store_true")
    parser.add_argument("--system-ca", action="store_true")
    args = parser.parse_args(argv)
    if args.system_ca:
        try:
            import truststore

            truststore.inject_into_ssl()
        except Exception:  # noqa: BLE001
            pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = int(trial_n) if trial_n and str(trial_n).isdigit() and int(trial_n) > 0 else None
    is_trial = bool(trial and trial_dir)
    root = Path(trial_dir) if is_trial else Path(args.out or OUT_DIR)
    max_bytes = min(int(args.max_bytes or MAX_BYTES), MAX_BYTES)

    registry = None
    if not is_trial and not args.no_register:
        try:
            from ..codehub import CodeHubSkillDep

            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"error": f"CodeHub 初始化失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            return 1
        try:
            assert_open(registry, CDN_BASE + "/")
            assert_open(registry, SOURCE_URL)
        except SiteBlocked as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 2
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"error": f"读取站点熔断状态失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            return 1

    crawler = Crawler(root, max_bytes=max_bytes, trial=trial if is_trial else None, registry=registry)
    state = crawler.run()
    result: dict[str, Any] = {
        "status": state.get("status"),
        "requests": state.get("requests"),
        "downloaded": state.get("downloaded"),
        "total": state.get("total"),
        "bytes": state.get("bytes"),
        "stopped_reason": state.get("stopped_reason"),
        "trial": bool(is_trial),
        "out": root.as_posix(),
    }
    if registry is not None and state.get("status") != "refused":
        rec = crawler.record(state.get("manifest_sha256") or "")
        res = register_and_verify(registry, MATERIAL_ID, rec)
        result["register"] = {k: v for k, v in res.items() if k != "remote_record"}
        result["record_status"] = rec["status"]
        result["scope"] = rec["scope"]
    print(json.dumps(result, ensure_ascii=False, indent=1), flush=True)
    if is_trial:
        ok = bool(crawler.manifest.get("files")) and state.get("status") in ("done", "partial")
        return 0 if ok else 1
    if state.get("status") == "refused":
        return 2
    return int(crawler.stop_code or 0)


if __name__ == "__main__":
    raise SystemExit(main())
