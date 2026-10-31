"""IF Archive 文字冒险解法目录（sd-d56a73bbfb9a）续采适配器。

递归遍历 IF Archive 的 solutions 目录索引（含树外 alias 与跨树 hints 目录），
下载首轮未采集的文件。请求间隔 10-20s（首轮不调快）；403/412/429 或限流文案 ->
site_guard.trip 熔断并停；登录/付费/验证码 -> 停且不熔断；单素材 20GB。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-d56a73bbfb9a"
ROOT = Path("F:/CodeYun/materials/m2610skilldependency/staging/public-four-new-sites-acquisition/sd-d56a73bbfb9a")
SOURCE_URL = "https://ifarchive.org/indexes/if-archive/solutions/"
SOURCE_MANIFEST = ROOT / "acquisition" / "14a36fb26fb63a9d8568ecdb9efc900f67402b42ff8ea3588096454905a823f7.json"
PRIOR_BYTES = 71174980
PRIOR_FILES = 869
MAX_BYTES = 20 * 1024 ** 3
GAP = (10.0, 20.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
CHUNK = 1 << 18
BLOCK_STATUSES = {403, 412, 429}
TRANSIENT_STATUSES = {500, 502, 503, 504}
BLOCK_TEXTS = ("访问过于频繁", "请求过于频繁", "操作过于频繁", "限制访问")
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
LOGIN_TEXTS = ("登录", "付费", "购买", "会员", "授权申请", "注册后")
CROSS_TREE_ROOTS = (
    "https://ifarchive.org/indexes/if-archive/infocom/hints/",
    "https://ifarchive.org/indexes/if-archive/level9/hints/",
    "https://ifarchive.org/indexes/if-archive/magnetic-scrolls/hints/",
    "https://ifarchive.org/indexes/if-archive/phoenix/hints/",
)

log = logging.getLogger("sd_d56a73bbfb9a")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


class Stop(Exception):
    def __init__(self, message: str, code: int = 0, throttle: bool = False):
        super().__init__(message)
        self.code = code
        self.throttle = throttle


class Crawler:
    def __init__(self, root: Path, *, max_bytes: int = MAX_BYTES, trial: int | None = None,
                 registry: Any = None):
        self.root = Path(root)
        self.max_bytes = min(int(max_bytes or MAX_BYTES), MAX_BYTES)
        self.trial = trial
        self.registry = registry
        self.is_trial = trial is not None
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.requests = 0
        self.last_request_at: float | None = None
        self.dir_queue: list[str] = [SOURCE_URL]
        self.visited_dirs: set[str] = set()
        self.downloaded_urls: set[str] = set()
        self.new_urls: set[str] = set()
        self.skipped: list[dict[str, Any]] = []
        self.stopped_reason: str | None = None
        self.completed = False
        self.manifest_path = self.root / "manifest.json"
        self.manifest = self._load_manifest()
        self.skip_urls: set[str] = set()
        if not self.is_trial:
            self._seed_manifest()
            try:
                src = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))
                self.skip_urls = {f["url"] for f in src.get("files", [])}
            except Exception:
                self.skip_urls = set()
            self.skip_urls |= set(self.manifest.get("files", {}).keys())
        self.new_bytes_total = 0

    # -- manifest helpers --
    def _load_manifest(self) -> dict[str, Any]:
        if self.manifest_path.is_file():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"material_id": MATERIAL_ID, "name": "IF Archive 文字冒险解法目录",
                "config": "sd-d56a73bbfb9a-ifarchive", "files": {}}

    def _save_manifest(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_name(self.manifest_path.name + ".tmp")
        tmp.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.manifest_path)

    def _seed_manifest(self) -> None:
        if self.manifest.get("files"):
            return
        try:
            src = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))
        except Exception:
            return
        files = {}
        for f in src.get("files", []):
            files[f["url"]] = {"path": f.get("path"), "source_url": f["url"],
                               "size_bytes": f.get("bytes", 0), "sha256": f.get("sha256"),
                               "fetched_at": f.get("fetched_at") or now()}
        self.manifest["files"] = files
        self._save_manifest()

    # -- http helpers --
    def _sleep_gap(self) -> None:
        if self.last_request_at is not None:
            time.sleep(random.uniform(*GAP))
        self.last_request_at = time.time()

    def _budget_ok(self) -> bool:
        if self.is_trial and self.requests >= int(self.trial or 0):
            return False
        return True

    def _check_body(self, url: str, body: bytes, status: int) -> None:
        if status in BLOCK_STATUSES:
            reason = f"HTTP {status}"
            if self.registry is not None:
                trip(self.registry, url, reason)
            raise Stop(reason, 2, throttle=True)
        head = body[:65536].decode("utf-8", errors="ignore")
        hit = next((t for t in BLOCK_TEXTS if t in head), None)
        if hit:
            reason = f"正文含“{hit}”"
            if self.registry is not None:
                trip(self.registry, url, reason)
            raise Stop(reason, 2, throttle=True)
        low = head.lower()
        cap_hit = next((t for t in CAPTCHA_TEXTS if t.lower() in low), None)
        if cap_hit:
            raise Stop(f"页面出现验证码（“{cap_hit}”），停止且不绕过", 3)
        if any(t in head for t in LOGIN_TEXTS):
            raise Stop(f"页面需要登录/付费：{url}", 3)

    def _fetch(self, url: str) -> requests.Response:
        if not self._budget_ok():
            raise Stop(f"达到试跑请求上限 {self.trial}", 0)
        self._sleep_gap()
        self.requests += 1
        last_reason = ""
        for attempt in range(MAX_RETRIES + 1):
            try:
                resp = self.session.get(url, timeout=60, stream=False)
                body = resp.content
                if resp.status_code in TRANSIENT_STATUSES:
                    raise requests.HTTPError(f"HTTP {resp.status_code}")
                self._check_body(url, body, resp.status_code)
                return resp
            except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
                last_reason = f"{type(exc).__name__}: {exc}"
            except requests.HTTPError as exc:
                last_reason = str(exc)
                if "HTTP 5" not in last_reason:
                    # non-transient http error
                    raise
            if attempt < MAX_RETRIES:
                wait = random.uniform(*RETRY_WAITS)
                log.warning("重试 %s：%s，等待 %.0fs", url, last_reason, wait)
                time.sleep(wait)
        raise Stop(f"{url} 失败（{last_reason}）", 1)

    def _download(self, url: str) -> None:
        if not self._budget_ok():
            raise Stop(f"达到试跑请求上限 {self.trial}", 0)
        self._sleep_gap()
        self.requests += 1
        resp = self.session.get(url, timeout=120, stream=True)
        try:
            first = b""
            chunks = resp.iter_content(CHUNK)
            for chunk in chunks:
                first += chunk
                if len(first) >= 65536:
                    break
            body_head = first if not first.startswith(b"%PDF") else b""
            self._check_body(url, body_head, resp.status_code)
            if resp.status_code in TRANSIENT_STATUSES:
                raise Stop(f"HTTP {resp.status_code}", 1)
            resp.raise_for_status()

            # read full body
            data = first
            for chunk in chunks:
                data += chunk
                if len(data) > self.max_bytes:
                    break
            if len(data) > self.max_bytes:
                self.stopped_reason = "max_bytes"
                raise Stop("超过单素材字节上限", 4)

            used = self.total_bytes()
            if used + len(data) > self.max_bytes:
                self.stopped_reason = "max_bytes"
                raise Stop("超过单素材字节上限", 4)

            relpath = urlsplit(url).path
            marker = "/if-archive/"
            if marker in relpath:
                relpath = relpath.split(marker, 1)[1]
            else:
                relpath = Path(urlsplit(url).path).name
            target_rel = "files/" + relpath.lstrip("/")
            target = self.root / target_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            sha = sha256_bytes(data)
            self.manifest.setdefault("files", {})[url] = {
                "path": target_rel.replace("\\", "/"),
                "source_url": url,
                "size_bytes": len(data),
                "sha256": sha,
                "fetched_at": now(),
            }
            self.downloaded_urls.add(url)
            self.new_urls.add(url)
            self._save_manifest()
            log.info("下载 %d B %s", len(data), url)
        finally:
            resp.close()
    # override bytes to track new correctly
    def new_bytes(self) -> int:
        return sum(self.manifest["files"][u].get("size_bytes", 0) for u in self.new_urls if u in self.manifest.get("files", {}))

    def total_bytes(self) -> int:
        return PRIOR_BYTES + self.new_bytes()

    def allowed_dir(self, url: str) -> bool:
        if url.startswith("https://ifarchive.org/indexes/if-archive/solutions/"):
            return True
        return any(url.startswith(r) for r in CROSS_TREE_ROOTS)

    def run(self) -> dict[str, Any]:
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.is_trial and self.registry is not None:
            try:
                assert_open(self.registry, SOURCE_URL)
            except SiteBlocked as exc:
                log.error("REFUSED %s", exc)
                return {"status": "refused", "error": str(exc)}
        try:
            while self.dir_queue:
                if self.is_trial and not self._budget_ok():
                    self.stopped_reason = f"达到试跑请求上限 {self.trial}"
                    break
                dir_url = self.dir_queue.pop(0)
                if dir_url in self.visited_dirs:
                    continue
                if not self.allowed_dir(dir_url):
                    continue
                self.visited_dirs.add(dir_url)
                log.info("目录 %s", dir_url)
                resp = self._fetch(dir_url)
                html = resp.text
                from bs4 import BeautifulSoup
                from urllib.parse import urljoin
                soup = BeautifulSoup(html, "html.parser")
                dir_links: list[str] = []
                file_links: list[str] = []
                for a in soup.select("a[href]"):
                    href = (a.get("href") or "").strip()
                    if not href:
                        continue
                    full = urljoin(dir_url, href).split("#", 1)[0]
                    pth = urlsplit(full).path
                    if pth.startswith("/indexes/"):
                        if not pth.endswith("/"):
                            full = full + "/"
                        if full not in self.visited_dirs:
                            dir_links.append(full)
                    elif pth.startswith("/if-archive/") and not full.endswith("/"):
                        file_links.append(full)
                for d in dir_links:
                    if self.allowed_dir(d) and d not in self.visited_dirs and d not in self.dir_queue:
                        self.dir_queue.append(d)
                for furl in file_links:
                    if furl in self.skip_urls:
                        continue
                    if furl in self.downloaded_urls:
                        continue
                    if self.is_trial and not self._budget_ok():
                        self.stopped_reason = f"达到试跑请求上限 {self.trial}"
                        break
                    # max bytes check
                    if self.total_bytes() >= self.max_bytes:
                        self.stopped_reason = "max_bytes"
                        break
                    try:
                        self._download(furl)
                    except Stop as exc:
                        if exc.throttle:
                            if self.registry is not None:
                                trip(self.registry, furl, str(exc))
                            self.stopped_reason = str(exc)
                            raise
                        if exc.code in (3, 4):
                            self.stopped_reason = str(exc)
                            raise
                        self.skipped.append({"url": furl, "reason": str(exc), "at": now()})
                        log.warning("跳过 %s：%s", furl, exc)
                if self.stopped_reason:
                    break
            if not self.stopped_reason:
                self.completed = True
        except Stop as exc:
            self.stopped_reason = str(exc)
            if exc.throttle and self.registry is not None:
                # already tripped
                pass
            log.error("停止：%s", exc)
        except SiteBlocked as exc:
            self.stopped_reason = str(exc)
            log.error("REFUSED %s", exc)
        except Exception as exc:
            self.stopped_reason = f"{type(exc).__name__}: {exc}"
            log.error("FAILED %s", exc)

        return {
            "status": "done" if (self.completed and not self.skipped and not self.stopped_reason) else "partial",
            "requests": self.requests,
            "new_files": len(self.new_urls),
            "total_bytes": self.total_bytes(),
            "stopped_reason": self.stopped_reason,
        }

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        if self.manifest_path.is_file() is False:
            self._save_manifest()
        pending = [] if self.completed else ["remaining"]
        total_items = PRIOR_FILES + len(self.new_urls)
        status = "downloaded" if (self.completed and not self.skipped and not self.stopped_reason) else "partial"
        note = "IF Archive 文字冒险解法目录续采：首轮 869 个原件已取，本轮新增 {} 个文件".format(len(self.new_urls))
        if self.stopped_reason:
            note += f"；停止：{self.stopped_reason}"
        if self.skipped:
            note += f"；跳过 {len(self.skipped)} 个（明细见 state）"
        if not self.completed:
            note += "；目录尚未遍历完"
        rem = max(0, self.max_bytes - self.total_bytes())
        tail = ("；单素材上限 20GB，首轮 {} 字节，本轮新增 {} 字节，"
                "合计 {} 字节，余量 {} 字节").format(PRIOR_BYTES, self.new_bytes(), self.total_bytes(), rem)
        note = (note[:2000 - len(tail)] + tail)[:2000]
        rec = {
            "device_id": self.registry.device_id,
            "device_name": self.registry.device_name,
            "availability": "windows_local",
            "status": status,
            "path": self.root.as_posix(),
            "size_bytes": self.total_bytes(),
            "manifest_path": self.manifest_path.as_posix(),
            "manifest_sha256": sha256_file(self.manifest_path),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": total_items, "note": note[:2000]},
        }
        return register_and_verify(self.registry, MATERIAL_ID, rec)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sd_d56a73bbfb9a",
                                     description="IF Archive 文字冒险解法目录续采")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    is_trial = bool(trial_n and trial_dir)
    root = Path(trial_dir) if is_trial else Path(args.root)
    max_bytes = args.max_bytes
    trial = int(trial_n) if is_trial else None
    registry = None
    if not is_trial:
        try:
            from ..codehub import CodeHubSkillDep
            registry = CodeHubSkillDep()
        except Exception as exc:
            print(json.dumps({"error": f"CodeHub 连接失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            return 1
        try:
            assert_open(registry, SOURCE_URL)
        except SiteBlocked as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 2
    crawler = Crawler(root, max_bytes=max_bytes, trial=trial, registry=registry)
    out = crawler.run()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    exit_code = 0
    if out.get("stopped_reason") and "验证码" in str(out.get("stopped_reason")):
        exit_code = 3
    elif out.get("stopped_reason") and "登录" in str(out.get("stopped_reason")):
        exit_code = 3
    elif out.get("stopped_reason") and "上限" in str(out.get("stopped_reason")):
        exit_code = 0
    elif out.get("status") == "refused":
        exit_code = 2
    if (not is_trial and registry is not None and not args.no_register
            and (crawler.total_bytes() > PRIOR_BYTES or len(crawler.new_urls) >= 0)):
        try:
            reg_res = crawler.register(out)
            print(json.dumps({"registered": reg_res.get("registered"),
                             "error": reg_res.get("register_error")}, ensure_ascii=False))
            if not reg_res.get("registered"):
                exit_code = 1
        except Exception as exc:
            print(json.dumps({"register_error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            exit_code = 1
    if is_trial:
        return 0 if out.get("status") in ("done", "partial") and crawler.new_urls else 1
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
