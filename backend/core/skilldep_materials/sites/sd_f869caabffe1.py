"""百度搜索资源平台 搜索学堂（sd-f869caabffe1）续采适配器：按 articleinfo?id= 编号串行取文章与正文图片。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.skilldep_materials.codehub import CodeHubSkillDep
from backend.core.skilldep_materials.site_guard import throttle_reason, trip
from backend.core.skilldep_materials.listing_crawl import CAPTCHA_TEXTS
from backend.core.skilldep_materials.acquire import register_and_verify

MATERIAL_ID = "sd-f869caabffe1"
SOURCE_URL = "https://ziyuan.baidu.com/college"
OUT_DIR = Path("F:/data/m2610skilldep/市场营销/内容营销与创意/百度搜索资源平台 搜索学堂_sd-f869caabffe1/originals/sd-f869caabffe1")
MAX_BYTES = 20 * 1024 ** 3
MAX_ID = 4000
GAP = (10.0, 15.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
CONSECUTIVE_404_LIMIT = 100
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"

trial_n = int(os.environ.get("SKILLDEP_RESUME_TRIAL") or 0)
trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
is_trial = bool(trial_n and trial_dir)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _log(*a: Any) -> None:
    print(datetime.now().strftime("%m-%d %H:%M:%S"), *a, flush=True)


class StopRun(Exception):
    pass


class BudgetExceeded(Exception):
    pass


_last_request = 0.0
requests_made = 0
registry = None
session = requests.Session()
session.trust_env = False
session.headers.update({"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9",
                       "Referer": SOURCE_URL, "X-Requested-With": "XMLHttpRequest"})


def _pace() -> None:
    global _last_request
    if _last_request:
        wait = random.uniform(*GAP) - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
    _last_request = time.time()


def _request(url: str) -> requests.Response:
    global requests_made
    if is_trial and requests_made >= trial_n:
        raise BudgetExceeded()
    for attempt in range(MAX_RETRIES + 1):
        _pace()
        requests_made += 1
        try:
            resp = session.get(url, timeout=60)
        except requests.RequestException as exc:
            if attempt >= MAX_RETRIES:
                raise
            time.sleep(random.uniform(*RETRY_WAITS))
            continue
        if resp.status_code in (500, 502, 503, 504):
            if attempt >= MAX_RETRIES:
                return resp
            time.sleep(random.uniform(*RETRY_WAITS))
            continue
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=True)
        if reason and reason.startswith("正文含") and len(body) > 20000:
            reason = None
        if reason:
            if registry is not None:
                trip(registry, url, reason)
            raise StopRun(f"限流（{reason}）：{url}")
        if "html" in (resp.headers.get("Content-Type") or "").lower() and len(body) < 20000:
            low = body.decode("utf-8", errors="ignore").lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise StopRun(f"验证码页：{url}")
        _last_request = time.time()
        return resp
    raise RuntimeError("unreachable")


def _load_manifest(base_dir: Path) -> dict[str, Any]:
    path = base_dir / "manifest.json"
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"material_id": MATERIAL_ID, "files": {}}


def _save_manifest(base_dir: Path, manifest: dict[str, Any]) -> None:
    base_dir.mkdir(parents=True, exist_ok=True)
    manifest = dict(manifest)
    manifest["file_count"] = len(manifest.get("files", {}))
    manifest["payload_bytes"] = sum(e.get("size_bytes", 0) for e in manifest["files"].values())
    manifest["updated_at"] = _now()
    path = base_dir / "manifest.json"
    tmp = path.with_name("manifest.json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _has(manifest: dict[str, Any], base_dir: Path, key: str) -> bool:
    entry = manifest.get("files", {}).get(key)
    if not entry:
        return False
    p = base_dir / entry["path"]
    return p.is_file() and p.stat().st_size == entry.get("size_bytes", -1)


def _article_id_from_key(key: str) -> str | None:
    m = re.search(r"articleinfo\?id=(\d+)", key)
    return m.group(1) if m else None


def _collect_images(data: dict[str, Any], base_url: str) -> list[str]:
    want: list[str] = []
    seen: set[str] = set()
    cur = data.get("current") or {}
    if cur.get("images"):
        for x in str(cur["images"]).split(","):
            x = x.strip()
            if x.startswith("http") and x not in seen:
                seen.add(x)
                want.append(x)
    article = data.get("article") or {}
    html = article.get("content") or cur.get("content") or ""
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception:
        soup = None
    if soup is not None:
        for im in soup.find_all("img"):
            src = (im.get("src") or "").strip()
            if src.startswith("//"):
                src = "https:" + src
            if src and not src.startswith("data:") and src.startswith("http"):
                u = urljoin(base_url, src)
                if u not in seen:
                    seen.add(u)
                    want.append(u)
    return want


def _safe_name(url: str, idx: int) -> str:
    name = re.sub(r"[^\w.\-]", "_", urlsplit(url).path.strip("/"))[-120:]
    return name if name else f"img{idx}"


def main(argv: list[str] | None = None) -> int:
    global registry
    parser = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sd_f869caabffe1")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--out", help="输出目录（覆盖）")
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args(argv)

    max_bytes = min(int(args.max_bytes or MAX_BYTES), MAX_BYTES)
    no_register = args.no_register or is_trial

    if trial_dir:
        files_dir = Path(trial_dir)
        base_dir = files_dir.parent
    elif args.out:
        base_dir = Path(args.out)
        files_dir = base_dir / "files"
    else:
        base_dir = OUT_DIR
        files_dir = base_dir / "files"

    files_dir.mkdir(parents=True, exist_ok=True)
    base_dir.mkdir(parents=True, exist_ok=True)

    manifest = _load_manifest(base_dir)
    manifest.setdefault("material_id", MATERIAL_ID)
    manifest.setdefault("files", {})

    if not no_register:
        try:
            registry = CodeHubSkillDep()
        except Exception as exc:
            _log("CodeHub 初始化失败", exc)
            return 1
        try:
            from backend.core.skilldep_materials.site_guard import assert_open
            assert_open(registry, SOURCE_URL)
        except Exception as exc:
            _log("站点熔断", exc)
            return 2

    used = sum(e.get("size_bytes", 0) for e in manifest["files"].values())
    skipped: list[dict[str, Any]] = []
    stop_reason = ""
    consecutive_404 = 0
    articles_saved = 0
    images_saved = 0

    def article_ids_saved() -> set[str]:
        out: set[str] = set()
        for key in manifest["files"]:
            aid = _article_id_from_key(key)
            if aid:
                out.add(aid)
        return out

    try:
        aid = 1
        while aid <= MAX_ID:
            if used >= max_bytes:
                stop_reason = "max_bytes"
                break
            if is_trial and requests_made >= trial_n:
                break

            url1 = f"{SOURCE_URL}/articleinfo?id={aid}"
            # if already saved, still ensure chapters/images
            if not _has(manifest, base_dir, url1):
                try:
                    resp = _request(url1)
                except BudgetExceeded:
                    break
                except StopRun as exc:
                    _log("STOP", exc)
                    stop_reason = str(exc)
                    break
                if resp.status_code == 404:
                    consecutive_404 += 1
                    if consecutive_404 >= CONSECUTIVE_404_LIMIT:
                        break
                    aid += 1
                    continue
                if resp.status_code >= 400:
                    skipped.append({"key": url1, "url": url1, "status_code": resp.status_code, "reason": f"HTTP {resp.status_code}", "at": _now()})
                    aid += 1
                    continue
                try:
                    data = resp.json()
                except ValueError:
                    skipped.append({"key": url1, "url": url1, "status_code": resp.status_code, "reason": "非 JSON", "at": _now()})
                    aid += 1
                    continue
                rel = f"files/articles/{aid}.html"
                (base_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                (base_dir / rel).write_bytes(resp.content)
                manifest["files"][url1] = {"path": rel, "source_url": url1, "size_bytes": len(resp.content),
                                          "sha256": hashlib.sha256(resp.content).hexdigest(),
                                          "content_type": resp.headers.get("Content-Type", ""), "fetched_at": _now()}
                _save_manifest(base_dir, manifest)
                used += len(resp.content)
                consecutive_404 = 0
                articles_saved += 1
            else:
                try:
                    data = json.loads((base_dir / manifest["files"][url1]["path"]).read_text(encoding="utf-8"))
                except (ValueError, OSError, KeyError):
                    aid += 1
                    continue
                consecutive_404 = 0

            # chapters
            chapters = max(1, int((data or {}).get("count") or 0))
            for pg in range(2, chapters + 1):
                if used >= max_bytes:
                    stop_reason = "max_bytes"
                    break
                if is_trial and requests_made >= trial_n:
                    break
                urlp = f"{url1}&page={pg}"
                if _has(manifest, base_dir, urlp):
                    continue
                try:
                    resp = _request(urlp)
                except BudgetExceeded:
                    break
                except StopRun as exc:
                    _log("STOP", exc)
                    stop_reason = str(exc)
                    break
                if resp.status_code == 404:
                    continue
                if resp.status_code >= 400:
                    skipped.append({"key": urlp, "url": urlp, "status_code": resp.status_code, "reason": f"HTTP {resp.status_code}", "at": _now()})
                    continue
                rel = f"files/articles/{aid}-p{pg:02d}.html"
                (base_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                (base_dir / rel).write_bytes(resp.content)
                manifest["files"][urlp] = {"path": rel, "source_url": urlp, "size_bytes": len(resp.content),
                                          "sha256": hashlib.sha256(resp.content).hexdigest(),
                                          "content_type": resp.headers.get("Content-Type", ""), "fetched_at": _now()}
                _save_manifest(base_dir, manifest)
                used += len(resp.content)
            if stop_reason:
                break

            # images (skip in trial to save requests)
            if not is_trial and not (os.environ.get("SKILLDEP_RESUME_TRIAL")):
                images = _collect_images(data or {}, url1)
                for idx, iu in enumerate(images):
                    if used >= max_bytes:
                        stop_reason = "max_bytes"
                        break
                    if _has(manifest, base_dir, iu):
                        continue
                    try:
                        resp = _request(iu)
                    except BudgetExceeded:
                        break
                    except StopRun as exc:
                        _log("STOP", exc)
                        stop_reason = str(exc)
                        break
                    if resp.status_code in (404, 410):
                        continue
                    if resp.status_code >= 400 or len(resp.content) < 200:
                        skipped.append({"key": iu, "url": iu, "status_code": resp.status_code, "reason": f"HTTP {resp.status_code}", "at": _now()})
                        continue
                    name = _safe_name(iu, idx)
                    rel = f"files/images/{name}"
                    # avoid overwriting different urls with same name
                    target = base_dir / rel
                    if target.exists() and target.stat().st_size != len(resp.content):
                        rel = f"files/images/{idx}_{name}"
                        target = base_dir / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(resp.content)
                    manifest["files"][iu] = {"path": rel, "source_url": iu, "size_bytes": len(resp.content),
                                            "sha256": hashlib.sha256(resp.content).hexdigest(),
                                            "content_type": resp.headers.get("Content-Type", ""), "fetched_at": _now()}
                    _save_manifest(base_dir, manifest)
                    used += len(resp.content)
                    images_saved += 1
                if stop_reason:
                    break

            aid += 1
    except StopRun as exc:
        stop_reason = str(exc)
    except BudgetExceeded:
        pass

    _save_manifest(base_dir, manifest)

    # registration
    if not no_register and registry is not None:
        try:
            art_count = len(article_ids_saved())
            if stop_reason or skipped:
                status = "partial"
            else:
                status = "downloaded"
            note = f"搜索学堂文章 {art_count} 篇"
            if images_saved:
                note += f"，本轮新取图片 {images_saved} 张"
            if stop_reason == "max_bytes":
                note += f"；超出单素材 20GB 上限，余量 {max(0, max_bytes - used)} 字节未取"
            elif stop_reason:
                note += f"（{stop_reason}）"
            if skipped:
                note += f"；跳过 {len(skipped)} 项"
            note = note[:1000]
            rec = {"device_id": registry.device_id, "device_name": registry.device_name,
                   "availability": "windows_local", "source_url": SOURCE_URL, "finished_at": _now(),
                   "status": status, "path": base_dir.as_posix(),
                   "size_bytes": used, "manifest_path": (base_dir / "manifest.json").as_posix(),
                   "manifest_sha256": hashlib.sha256((base_dir / "manifest.json").read_bytes()).hexdigest(),
                   "scope": {"items": art_count, "note": note}}
            res = register_and_verify(registry, MATERIAL_ID, rec)
            _log("REGISTER", status, res.get("registered"), res.get("register_error"))
        except Exception as exc:
            _log("登记失败", exc)

    _log("DONE", "articles", articles_saved, "images", images_saved, "used", used, "skipped", len(skipped), "stop", stop_reason)
    if "验证码" in stop_reason or "登录" in stop_reason:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())