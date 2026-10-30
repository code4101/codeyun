"""ChineseBQB 中文表情包合集（sd-2dea79d6dd87）续采适配器。

首轮已把 README 列出的 GitHub Release 分类 ZIP 直接落到
``originals/sd-2dea79d6dd87/files/``，本适配器只续采首轮失败、且尚未落盘的
9 个 ZIP；已有文件一律跳过，``.part`` 用 Range 续传。请求间隔沿用首轮的 12 秒，
不重跑已取部分。遇到 403/412/429 或限流文案即用 site_guard.trip 熔断并停止；
需要登录/付费/验证码时不继续，以非零状态说明。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-2dea79d6dd87"
SOURCE_URL = "https://github.com/zhaoolee/ChineseBQB"
ROOT = Path(r"F:\data\m2610skilldep\设计\其他设计领域\ChineseBQB 中文表情包合集_sd-2dea79d6dd87")
LAND = ROOT / "originals" / MATERIAL_ID
FILES = LAND / "files"
MANIFEST = LAND / "manifest.json"
TOTAL_FILES = 114
GAP = 12.0
RETRY_WAITS = (30.0, 60.0)
CHUNK = 256 * 1024
MAX_BYTES = 20 * 1024 ** 3
LOGIN_TEXTS = ("登录", "注册", "付费", "购买", "验证码", "captcha", "会员", "Access Denied", "Forbidden")
RATE_TEXTS = ("rate limit", "too many requests", "请求过于频繁", "访问过于频繁", "限制访问")

MISSING = (
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-111-63f207ae27c17569.zip", 1498871),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-107-ded861ea4cbcd970.zip", 1940182),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/collection-337645c4f643-4296dca363b9ee88.zip", 3456572),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/collection-0230fa1082ee-601cfb0175f6384c.zip", 4762408),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-001-ec22fc6ed4dcdae6.zip", 4889418),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-109-b5418ebb5d545c14.zip", 4987378),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-074-fa52a4b88d331f7b.zip", 5008519),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-110-7a447361ed2dd273.zip", 5028870),
    ("https://github.com/zhaoolee/ChineseBQB/releases/download/bqb-downloads/bqb-108-ee478ab554b72f66.zip", 6094991),
)

log = logging.getLogger("sd_2dea79d6dd87")


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def name_of(url: str) -> str:
    return url.rsplit("/", 1)[-1]


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _rj(path: Path, default: Any) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


class Crawler:
    def __init__(self, files_dir: Path, manifest_path: Path, *, max_bytes: int = MAX_BYTES,
                 trial: int | None = None, registry=None):
        self.files = Path(files_dir)
        self.manifest_path = Path(manifest_path)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.registry = registry
        self.requests = 0
        self.last = 0.0
        self.saved = 0
        self.stopped: str | None = None
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.session.headers["Accept"] = "*/*"
        self.manifest = _rj(self.manifest_path, None) or {
            "material_id": MATERIAL_ID, "files": [], "failed": [],
            "source_page": SOURCE_URL, "extracted": []}
        if not isinstance(self.manifest.get("files"), list):
            self.manifest["files"] = []
        if not isinstance(self.manifest.get("failed"), list):
            self.manifest["failed"] = []
        self._save_manifest()

    def _save_manifest(self) -> None:
        files = self.manifest.get("files") or []
        self.manifest.update(file_count=len(files), payload_bytes=sum(int(e.get("size_bytes") or 0) for e in files),
                             updated_at=now())
        ext = self.manifest.get("extracted")
        if isinstance(ext, list) and ext and isinstance(ext[0], dict):
            ext[0]["files"] = len(files)
            ext[0]["bytes"] = self.manifest["payload_bytes"]
            got = ext[0].get("got") if isinstance(ext[0].get("got"), dict) else {}
            got.update(size_bytes=self.manifest["payload_bytes"],
                       items=[{"url": e.get("url"), "sha256": e.get("sha256")} for e in files])
            ext[0]["got"] = got
        _wj(self.manifest_path, self.manifest)

    def complete_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.files.glob("*.zip"))

    def disk_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.files.iterdir() if p.is_file()) if self.files.is_dir() else 0

    def _request(self, url: str) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f"已达到试运行请求数上限 {self.trial}", 0)
        if self.requests:
            wait = GAP - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        self.last = time.time()
        return self.session.get(url, stream=True, timeout=90, allow_redirects=True)

    def _block(self, url: str, reason: str) -> None:
        if self.registry is not None:
            trip(self.registry, url, reason)
        raise Stop(f"站点限流熔断 {reason}：{url}", 2)

    def _check_body(self, url: str, status: int, body: bytes) -> None:
        reason = throttle_reason(status, body, expect_body=False)
        low = body[:65536].decode("utf-8", errors="ignore").lower()
        if reason or any(t in low for t in RATE_TEXTS):
            self._block(url, reason or f"限流文案：{low[:120]}")
        if status in (401, 402) or any(t.lower() in low for t in LOGIN_TEXTS):
            raise Stop(f"需要登录/付费/验证码，停止：HTTP {status} {url}", 3)

    def fetch(self, url: str, expected: int) -> dict[str, Any]:
        dest = self.files / name_of(url)
        part = dest.with_name(dest.name + ".part")
        have = part.stat().st_size if part.exists() else 0
        if self.disk_bytes() - have + expected > self.max_bytes:
            raise Stop(f"超过单素材 {self.max_bytes} 字节上限，剩余 {max(0, self.max_bytes - self.disk_bytes())} 字节", 4)
        self.files.mkdir(parents=True, exist_ok=True)
        last_reason = "未下载"
        for wait in (*RETRY_WAITS, None):
            if self.registry is not None:
                assert_open(self.registry, source_url(url))
            try:
                resp = self._request(url)
            except (requests.RequestException, OSError) as exc:
                self.last = time.time()
                last_reason = f"{type(exc).__name__}: {exc}"
                if wait is not None:
                    time.sleep(wait)
                continue
            try:
                status = resp.status_code
                if status in (403, 412, 429):
                    self._check_body(url, status, resp.content[:65536])
                    self._block(url, f"HTTP {status}")
                if status in (401, 402):
                    self._check_body(url, status, resp.content[:65536])
                    raise Stop(f"需要登录/付费，停止：HTTP {status} {url}", 3)
                head = b""
                if status not in (200, 206):
                    head = resp.content[:65536]
                    self._check_body(url, status, head)
                    last_reason = f"HTTP {status}"
                else:
                    have_file = part.stat().st_size if part.exists() else 0
                    have = 0 if have_file and status == 200 else have_file
                    mode = "ab" if have and status == 206 else "wb"
                    base = self.disk_bytes() - have_file
                    written = have
                    with part.open(mode) as fh:
                        for chunk in resp.iter_content(CHUNK):
                            if not chunk:
                                continue
                            if not head:
                                head = chunk[:65536]
                            written += len(chunk)
                            if base + written > self.max_bytes:
                                raise Stop(f"超过单素材 {self.max_bytes} 字节上限", 4)
                            fh.write(chunk)
                    if written != expected:
                        if "text/html" in (resp.headers.get("Content-Type") or "").lower():
                            self._check_body(url, status, head)
                        last_reason = f"大小不符（期望 {expected}，实际 {written}）"
                        if written < expected and wait is not None:
                            time.sleep(wait)
                        continue
                    if not zipfile.is_zipfile(part):
                        part.unlink(missing_ok=True)
                        last_reason = "返回内容不是 ZIP"
                        if wait is not None:
                            time.sleep(wait)
                        continue
                    os.replace(part, dest)
                    entry = {"url": url, "final_url": resp.url, "path": str(dest),
                             "size_bytes": dest.stat().st_size, "sha256": sha256_file(dest),
                             "content_type": resp.headers.get("Content-Type", ""), "fetched_at": now()}
                    self.manifest["files"] = [e for e in self.manifest["files"] if e.get("url") != url]
                    self.manifest["files"].append(entry)
                    self.manifest["failed"] = [f for f in self.manifest["failed"]
                                               if not (isinstance(f, (list, tuple)) and f and f[0] == url)]
                    self.saved += 1
                    self._save_manifest()
                    log.info("续采完成 %s（%d 字节）", name_of(url), entry["size_bytes"])
                    return entry
            except Stop:
                raise
            except (requests.RequestException, OSError) as exc:
                self.last = time.time()
                last_reason = f"{type(exc).__name__}: {exc}"
            finally:
                resp.close()
            if wait is not None:
                log.warning("重试 %s：%s", name_of(url), last_reason)
                time.sleep(wait)
        if not any(isinstance(f, (list, tuple)) and f and f[0] == url for f in self.manifest["failed"]):
            self.manifest["failed"].append([url, last_reason[:300]])
            self._save_manifest()
        raise Stop(f"{url} 失败：{last_reason}", 1)

    def todo(self) -> list[tuple[str, int]]:
        out = []
        for url, expected in MISSING:
            dest = self.files / name_of(url)
            if dest.is_file() and dest.stat().st_size == expected:
                continue
            out.append((url, expected))
        return out

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for url, expected in self.todo():
            if self.trial is not None and self.requests >= self.trial:
                self.stopped = f"已达到试运行请求数上限 {self.trial}"
                break
            try:
                self.fetch(url, expected)
            except Stop as exc:
                out.setdefault("errors", []).append({"url": url, "error": str(exc), "code": exc.code})
                if exc.code in (0, 2, 3, 4):
                    self.stopped = str(exc)
                    break
        out.update(requests=self.requests, completed=sum(1 for u, e in MISSING if (self.files / name_of(u)).is_file()),
                   total=TOTAL_FILES, new_files=self.saved, bytes_on_disk=self.disk_bytes(),
                   stopped=self.stopped, pending=[name_of(u) for u, _ in self.todo()])
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        self._save_manifest()
        present = len(list(self.files.glob("*.zip")))
        pending = out.get("pending") or []
        complete = present >= TOTAL_FILES and not pending and not out.get("errors")
        note = (f"ChineseBQB 中文表情包合集：已取 {present}/{TOTAL_FILES} 个分类 ZIP，"
                f"共 {self.complete_bytes()} 字节；本轮续采 {self.saved} 个。")
        if pending:
            note += "仍缺：" + "、".join(pending[:20]) + ("等" if len(pending) > 20 else "") + "。"
        if out.get("stopped"):
            note += f"停止原因：{out['stopped']}。"
        remaining = max(0, self.max_bytes - self.disk_bytes())
        note += f"20GB 上限内余量约 {remaining} 字节。"
        scope = {"items": present, "note": note[:2000]}
        if out.get("errors"):
            scope["note"] = (scope["note"] + "错误：" + "；".join(e["error"] for e in out["errors"][:5]))[:2000]
        rec = {"device_id": self.registry.device_id, "device_name": self.registry.device_name,
               "availability": "windows_local", "status": "downloaded" if complete else "partial",
               "path": LAND.as_posix(), "size_bytes": self.complete_bytes(), "source_url": SOURCE_URL,
               "finished_at": now(), "manifest_path": self.manifest_path.as_posix(),
               "manifest_sha256": sha256_file(self.manifest_path), "scope": scope}
        res = register_and_verify(self.registry, MATERIAL_ID, rec)
        remote = res.get("remote_record") or {}
        res["read_back"] = {"status": remote.get("status"), "size_bytes": remote.get("size_bytes"),
                            "scope_items": (remote.get("scope") or {}).get("items")}
        log.info("登记 %s：%s", rec["status"], res.get("registered"))
        return res


def source_url(url: str) -> str:
    return url if url.startswith("https://") else SOURCE_URL


def trial_request_limit() -> int:
    try:
        return max(1, int(os.environ.get("SKILLDEP_RESUME_TRIAL") or 0))
    except ValueError:
        return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_2dea79d6dd87",
        description="ChineseBQB 中文表情包合集 GitHub Release ZIP 续采",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="单素材字节上限，默认 20GB")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    if trial_n and trial_dir:
        root = Path(trial_dir)
        root.mkdir(parents=True, exist_ok=True)
        crawler = Crawler(root / "files", root / "manifest.json", max_bytes=args.max_bytes,
                          trial=trial_request_limit(), registry=None)
        budget = min(crawler.trial or 1, 2)
        for url, expected in sorted(crawler.todo(), key=lambda x: x[1])[:budget]:
            try:
                crawler.fetch(url, expected)
            except Stop as exc:
                crawler.stopped = str(exc)
                if exc.code != 1:
                    break
        out = {"trial": True, "requests": crawler.requests, "saved": crawler.saved,
               "files": sorted(p.name for p in crawler.files.glob("*.zip")), "stopped": crawler.stopped}
        _wj(root / "state.json", out)
        print(json.dumps(out, ensure_ascii=False), flush=True)
        return 0 if crawler.saved else 1
    try:
        from ..codehub import CodeHubSkillDep

        registry = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"CodeHub 初始化失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    try:
        assert_open(registry, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    crawler = Crawler(FILES, MANIFEST, max_bytes=args.max_bytes, registry=registry)
    out = crawler.run()
    try:
        res = crawler.register(out)
        out["register"] = {k: v for k, v in res.items() if k != "remote_record"}
    except Exception as exc:  # noqa: BLE001
        out["register_error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(out, ensure_ascii=False), flush=True)
        return 1
    print(json.dumps(out, ensure_ascii=False), flush=True)
    if out.get("errors") or out.get("stopped"):
        return 2 if "熔断" in str(out.get("stopped")) else 1
    return 0 if res.get("registered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
