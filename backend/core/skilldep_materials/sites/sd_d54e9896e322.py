"""Tencent Ads help-center review-rules resume crawler (sd-d54e9896e322).

The first round only saved the SPA shells. The article bodies live behind
``/portal/helper/contents?post_id=...``; the whole "内容/素材审核" section is
``/portal/helper/posts?catalog_id=3679`` (281 unique articles). This crawler
resumes that scope, skips files already verified in the manifest, keeps the
first round's ~45-60 s request gap, trips the CodeHub site breaker on a
throttle, and registers the final ``downloaded``/``partial`` record.
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-d54e9896e322"
ROOT = Path("F:/CodeYun/materials/m2610skilldependency/sd-d54e9896e322")
BASE = "https://support.e.qq.com"
SOURCE_URL = "https://e.qq.com/ads/helpcenter/detail?cid=3007&pid=6275"
ROOT_CATALOG = 3679  # 内容/素材审核
POSTS_URL = BASE + "/portal/helper/posts"
CONTENTS_URL = BASE + "/portal/helper/contents"
GAP = (45.0, 60.0)  # first round: ~44-50 s between requests; never faster
MAX_BYTES = 20 * 1024 ** 3
TRIAL_CONTENT_LIMIT = 2
GB = 1024 ** 3
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
LOGIN_TEXTS = ("请登录", "登录后", "账号登录", "扫码登录", "注册登录")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rj(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip(" .")[:80] or "item"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_catalog_names(*roots: Path) -> dict[int, str]:
    """catalog_id -> name from the first round's catalogs.json (no extra request)."""
    names: dict[int, str] = {}

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            cid, name = node.get("catalog_id"), node.get("name")
            if cid and name:
                names[int(cid)] = str(name)
            if node.get("children"):
                walk(node["children"])

    for root in roots:
        path = Path(root) / "files" / "catalogs.json"
        data = _rj(path, None)
        if data:
            walk(data.get("data") or [])
            break
    return names


class Stop(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.code = code


class Transient(Stop):
    def __init__(self, message: str):
        super().__init__(message, 5)


class NotFound(Stop):
    def __init__(self, message: str):
        super().__init__(message, 4)


class Throttle(Stop):
    def __init__(self, message: str):
        super().__init__(message, 2)


class LoginRequired(Stop):
    def __init__(self, message: str):
        super().__init__(message, 3)


def _texts(value: Any, out: list[str]) -> None:
    if isinstance(value, dict):
        kind = value.get("type")
        if kind == "heading":
            out.append("\n" + "## ")
        elif kind in ("paragraph", "listItem"):
            out.append("\n")
        elif kind == "image":
            attrs = value.get("attrs") or {}
            caption = attrs.get("caption") or attrs.get("alt") or ""
            src = attrs.get("src") or ""
            out.append(f"\n[图片] {caption} {src}\n")
        elif kind == "text":
            out.append(str(value.get("text") or ""))
        elif kind == "hardBreak":
            out.append("\n")
        for key, child in value.items():
            if key in ("attrs", "marks"):
                continue
            if isinstance(child, (dict, list)):
                _texts(child, out)
        if kind == "heading":
            out.append("\n")
    elif isinstance(value, list):
        for item in value:
            _texts(item, out)


def render_text(data: dict[str, Any], post: dict[str, Any],
                catalog_names: dict[int, str] | None = None) -> str:
    title = str(data.get("title") or post.get("title") or "")
    content = data.get("content") or ""
    if isinstance(content, str) and content.lstrip().startswith(("{", "[")):
        try:
            out: list[str] = []
            _texts(json.loads(content), out)
            body = "".join(out)
        except Exception:  # noqa: BLE001
            body = content
    elif isinstance(content, (dict, list)):
        out = []
        _texts(content, out)
        body = "".join(out)
    else:
        body = str(content)
    body = html_lib.unescape(body)
    body = re.sub(r"(?i)<br\s*/?>", "\n", body)
    body = re.sub(r"(?i)</(?:p|div|li|tr|h[1-6])>", "\n", body)
    body = re.sub(r"<[^>]+>", "", body)
    body = re.sub(r"\n{3,}", "\n\n", body).strip()
    catalogs = post.get("catalogs") or data.get("catalogs") or []
    names = catalog_names or {}
    cat = " / ".join(
        str(c.get("catalog_name") or names.get(int(c.get("catalog_id") or 0))
            or c.get("catalog_id") or "")
        for c in catalogs)
    pid = post.get("post_id") or data.get("post_id")
    cid = catalogs[0].get("catalog_id") if catalogs else ""
    return (
        f"标题：{title}\n目录：{cat}\n原文：{BASE}/detail?cid={cid}&pid={pid}\n\n{body}\n"
    )


class Crawler:
    def __init__(self, out: Path, max_bytes: int, max_requests: int | None,
                 trial: bool, registry: Any):
        self.out = Path(out)
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.trial = trial
        self.registry = registry
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": BASE + "/",
        })
        self.gap = (20.0, 30.0) if trial else GAP
        self.attempts = 2 if trial else 3
        self.requests = 0
        self.last_at = 0.0
        self.skipped: list[dict[str, Any]] = []
        self.posts: list[dict[str, Any]] = []
        self.stop_reason = ""
        self.manifest_path = self.out / "manifest.json"
        self.state_path = self.out / "state.json"
        self.manifest = _rj(self.manifest_path, None) or {"material_id": MATERIAL_ID, "files": {}}
        self.manifest.setdefault("files", {})
        self.catalog_names = load_catalog_names(self.out, ROOT)

    # -- http --------------------------------------------------------------
    def _budget_ok(self) -> bool:
        return self.max_requests is None or self.requests < self.max_requests

    def _get_json(self, url: str, params: dict[str, Any]) -> tuple[dict[str, Any], requests.Response]:
        last: Transient | None = None
        for attempt in range(self.attempts):
            try:
                return self._request_json(url, params)
            except Transient as exc:
                last = exc
                if attempt >= self.attempts - 1 or not self._budget_ok():
                    break
        raise last or Transient(f"请求失败：{url}")

    def _request_json(self, url: str, params: dict[str, Any]) -> tuple[dict[str, Any], requests.Response]:
        if not self._budget_ok():
            raise Stop("request budget reached", 0)
        if self.last_at:
            wait = random.uniform(*self.gap) - (time.time() - self.last_at)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, params=params, timeout=(30, 90))
        except (requests.Timeout, requests.ConnectionError,
                requests.exceptions.ChunkedEncodingError) as exc:
            self.last_at = time.time()
            raise Transient(f"{type(exc).__name__}: {exc}") from exc
        self.last_at = time.time()
        body = resp.content
        reason = throttle_reason(resp.status_code, body)
        if reason:
            if self.registry is not None:
                trip(self.registry, resp.url, reason)
            raise Throttle(f"{reason}: {resp.url}")
        if resp.status_code in (401, 402):
            raise LoginRequired(f"HTTP {resp.status_code}: {resp.url}")
        if resp.status_code >= 500:
            raise Transient(f"HTTP {resp.status_code}: {resp.url}")
        if resp.status_code >= 400:
            raise NotFound(f"HTTP {resp.status_code}: {resp.url}")
        head = body[:65536].decode("utf-8", errors="ignore")
        low = head.lower()
        try:
            data = json.loads(body.decode(resp.encoding or "utf-8"))
        except Exception as exc:  # noqa: BLE001
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise LoginRequired(f"页面出现验证码：{resp.url}") from exc
            if any(t in head for t in LOGIN_TEXTS):
                raise LoginRequired(f"页面要求登录：{resp.url}") from exc
            raise Transient(f"非 JSON 响应：{body[:80]!r}") from exc
        code = data.get("code")
        if code != 0:
            msg = str(data.get("msg") or "")
            if code == 110018 or "不存在" in msg:
                raise NotFound(f"资源不存在：{msg}")
            if any(t in msg for t in ("频繁", "限制", "验证")):
                if self.registry is not None:
                    trip(self.registry, resp.url, msg)
                raise Throttle(f"{msg}: {resp.url}")
            raise Transient(f"接口错误 {code}：{msg}")
        return data, resp

    # -- paths -------------------------------------------------------------
    def _rel(self, post: dict[str, Any], suffix: str) -> str:
        fname = f"{post['post_id']}-{_safe(str(post.get('title') or ''))}{suffix}"
        return f"files/posts/{fname}"

    def _verified(self, key: str) -> bool:
        entry = self.manifest["files"].get(key)
        if not entry:
            return False
        path = self.out / entry["path"]
        if not path.is_file() or path.stat().st_size != entry.get("size_bytes"):
            return False
        text_path = entry.get("text_path")
        return not text_path or (self.out / text_path).is_file()

    def _used_bytes(self) -> int:
        return sum(int(e.get("size_bytes") or 0) + int(e.get("text_bytes") or 0)
                   for e in self.manifest["files"].values())

    def _save(self) -> None:
        files = self.manifest["files"]
        self.manifest.update(file_count=len(files), payload_bytes=self._used_bytes(), updated_at=now())
        _wj(self.manifest_path, self.manifest)

    # -- crawl -------------------------------------------------------------
    def list_posts(self) -> list[dict[str, Any]]:
        data, _ = self._get_json(POSTS_URL, {"catalog_id": ROOT_CATALOG})
        rows = data.get("data") or []
        if not rows:
            if self.registry is not None:
                trip(self.registry, POSTS_URL, "列表返回空数据")
            raise Throttle("列表返回空数据")
        seen: set[int] = set()
        posts: list[dict[str, Any]] = []
        for row in rows:
            pid = row.get("post_id")
            if not pid or pid in seen:
                continue
            seen.add(pid)
            posts.append(row)
        return posts

    def save_post(self, post: dict[str, Any]) -> bool:
        key = f"post:{post['post_id']}"
        if self._verified(key):
            return False
        data, resp = self._get_json(CONTENTS_URL, {"post_id": post["post_id"]})
        body = data.get("data") or {}
        if not body or not (body.get("content") or body.get("title")):
            self.skipped.append({"post_id": post["post_id"], "title": post.get("title"),
                                 "reason": "接口返回空正文"})
            return False
        raw = resp.content
        text = render_text(body, post, self.catalog_names).encode("utf-8")
        used = self._used_bytes()
        if used + len(raw) + len(text) > self.max_bytes:
            raise Stop(f"已达单素材 {self.max_bytes} 字节上限", 6)
        rel = self._rel(post, ".json")
        target = self.out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_bytes(raw)
        os.replace(part, target)
        txt_path = self.out / self._rel(post, ".txt")
        txt_path.write_bytes(text)
        catalogs = post.get("catalogs") or []
        cid = catalogs[0].get("catalog_id") if catalogs else ""
        self.manifest["files"][key] = {
            "path": rel.replace("\\", "/"),
            "source_url": f"{BASE}/detail?cid={cid}&pid={post['post_id']}",
            "size_bytes": len(raw),
            "sha256": _sha256(raw),
            "text_bytes": len(text),
            "text_path": self._rel(post, ".txt").replace("\\", "/"),
            "title": body.get("title") or post.get("title") or "",
            "post_id": post["post_id"],
            "catalogs": catalogs,
            "fetched_at": now(),
        }
        self._save()
        _wj(self.state_path, {"material_id": MATERIAL_ID, "status": "running",
                              "requests": self.requests, "items": self._post_items(),
                              "total": len(self.posts), "skipped": self.skipped, "updated_at": now()})
        return True

    def _post_items(self) -> int:
        return sum(1 for k in self.manifest["files"] if str(k).startswith("post:"))

    def _write_csv(self) -> None:
        import csv

        path = self.out / "listing.csv"
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["post_id", "title", "catalog_id", "catalog_name",
                                                    "source_url", "file", "status"])
            writer.writeheader()
            for post in self.posts:
                key = f"post:{post['post_id']}"
                entry = self.manifest["files"].get(key) or {}
                catalogs = post.get("catalogs") or []
                cat = catalogs[0] if catalogs else {}
                writer.writerow({
                    "post_id": post["post_id"],
                    "title": post.get("title") or "",
                    "catalog_id": cat.get("catalog_id") or "",
                    "catalog_name": cat.get("catalog_name")
                    or self.catalog_names.get(int(cat.get("catalog_id") or 0)) or "",
                    "source_url": entry.get("source_url") or f"{BASE}/detail?cid={cat.get('catalog_id', '')}&pid={post['post_id']}",
                    "file": entry.get("path") or "",
                    "status": "downloaded" if entry else "missing",
                })
        os.replace(tmp, path)

    def run(self) -> dict[str, Any]:
        if self.registry is not None:
            assert_open(self.registry, SOURCE_URL)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        _wj(self.state_path, {"material_id": MATERIAL_ID, "status": "running",
                              "started_at": now(), "requests": self.requests})
        try:
            self.posts = self.list_posts()
            limit = len(self.posts)
            if self.trial:
                limit = min(limit, TRIAL_CONTENT_LIMIT)
                if self.max_requests is not None:
                    limit = min(limit, max(0, self.max_requests - self.requests))
            for post in self.posts[:limit]:
                if not self._budget_ok():
                    self.stop_reason = "请求预算用尽"
                    break
                try:
                    self.save_post(post)
                except (Throttle, LoginRequired):
                    raise
                except (Transient, NotFound) as exc:
                    self.skipped.append({"post_id": post.get("post_id"), "title": post.get("title"),
                                         "reason": str(exc)[:300]})
                except Stop as exc:
                    self.stop_reason = str(exc)
                    break
            self.stop_reason = self.stop_reason or ""
        except (Throttle, LoginRequired) as exc:
            self.stop_reason = str(exc)
            self._save()
            _wj(self.state_path, {"material_id": MATERIAL_ID, "status": "blocked",
                                  "error": str(exc), "requests": self.requests,
                                  "items": self._post_items(), "total": len(self.posts),
                                  "skipped": self.skipped, "updated_at": now()})
            raise
        finally:
            self._save()
            self._write_csv()
        _wj(self.state_path, {"material_id": MATERIAL_ID, "status": "done",
                              "requests": self.requests, "items": self._post_items(),
                              "total": len(self.posts), "skipped": self.skipped,
                              "stopped_reason": self.stop_reason or None, "updated_at": now()})
        return self.record()

    def record(self) -> dict[str, Any]:
        items = self._post_items()
        total = len(self.posts)
        missing = max(total - items, 0)
        note = (f"内容/素材审核（catalog {ROOT_CATALOG}）{items}/{total} 篇，"
                f"已下载接口 JSON + 可读 txt；剩余 {missing} 篇未取")
        if self.stop_reason:
            note += f"；停止原因：{self.stop_reason}"
        if self.skipped:
            note += f"；{len(self.skipped)} 篇异常（详见 state.json）"
        note += f"；已用 {self._used_bytes()} 字节，单素材上限 {self.max_bytes} 字节，未超限"
        complete = total > 0 and items >= total and not self.skipped and not self.stop_reason
        return {
            "device_id": self.registry.device_id if self.registry else "",
            "device_name": self.registry.device_name if self.registry else "",
            "status": "downloaded" if complete else "partial",
            "availability": "windows_local",
            "path": self.out.as_posix(),
            "size_bytes": self._used_bytes(),
            "manifest_path": self.manifest_path.as_posix(),
            "manifest_sha256": sha256_file(self.manifest_path),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": items, "total": total, "note": note[:2000]},
        }

    def register(self) -> dict[str, Any]:
        if self.registry is None:
            from ..codehub import CodeHubSkillDep

            self.registry = CodeHubSkillDep()
        rec = self.record()
        res = register_and_verify(self.registry, MATERIAL_ID, rec)
        _wj(self.state_path, {**_rj(self.state_path, {}),
                              "registration": {"registered": bool(res.get("registered")),
                                               "error": res.get("register_error"), "at": now()}})
        return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sd_d54e9896e322")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--max-requests", type=int, default=None)
    parser.add_argument("--out", type=Path, default=ROOT)
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args(argv)

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = bool(trial_n and trial_dir)
    out = Path(trial_dir) if trial else Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    max_requests = int(trial_n) if trial else args.max_requests

    registry = None
    if not trial and not args.no_register:
        try:
            from ..codehub import CodeHubSkillDep

            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"error": f"CodeHub 初始化失败：{type(exc).__name__}: {exc}"},
                             ensure_ascii=False))
            return 1

    crawler = Crawler(out, args.max_bytes, max_requests, trial, registry)
    try:
        crawler.run()
    except SiteBlocked as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    except (Throttle, LoginRequired) as exc:
        print(json.dumps({"error": str(exc), "requests": crawler.requests}, ensure_ascii=False))
        return exc.code
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}", "requests": crawler.requests},
                         ensure_ascii=False))
        return 1

    summary = {"status": crawler.record()["status"], "requests": crawler.requests,
               "items": crawler._post_items(), "total": len(crawler.posts),
               "skipped": len(crawler.skipped), "stopped": crawler.stop_reason}
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    if trial:
        return 0 if crawler._post_items() else 1
    if args.no_register:
        return 0
    res = crawler.register()
    print(json.dumps({"registered": res.get("registered"), "error": res.get("register_error")},
                     ensure_ascii=False), flush=True)
    return 0 if res.get("registered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
