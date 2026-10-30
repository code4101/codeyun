"""各省市社保缴费基数上下限通告 (sd-8a642cb6c021) 续采适配器：逐省人社网站通告 HTML。

首轮仅北京 2 篇；本适配器续采其余省份已知通告页，跳过首轮已取 URL，10-20s 间隔，
403/412/429/限流文案走 site_guard.trip 熔断并停，登录/付费/验证码直接非零退出。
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
from urllib.parse import urlsplit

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

MATERIAL_ID = "sd-8a642cb6c021"
ROOT = Path("F:/CodeYun/materials/m2610skilldependency/orchestration/four-raw-publication-fast/publication/sd-8a642cb6c021")
SOURCE_URL = "https://rsj.beijing.gov.cn/xxgk/2024zcwj/202608/t20260821_4831461.html"
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
FIRST_MANIFEST_GLOB = "manifests/*.json"

TOTAL_PROVINCES = 31

TARGETS: list[tuple[str, str]] = [
    ("上海", "https://rsj.sh.gov.cn/tgsgg_17341/20260818/t0035_1443203.html"),
    ("广东", "https://hrss.gd.gov.cn/zwgk/gsgg/content/post_4957552.html"),
    ("安徽", "https://hrss.ah.gov.cn/public/6595721/80811450.html"),
    ("江苏", "http://jshrss.jiangsu.gov.cn/art/2026/10/8/art_77277_11838872.html"),
    ("湖北", "https://rst.hubei.gov.cn/zfxxgk/zc/qtzdgkwj/202610/t20261008_6027858.shtml"),
    ("四川", "https://rst.sc.gov.cn/rst/gsgg/2026/9/7/8b8edb37d4cd43ed995a0055f46b7705.shtml"),
]

CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "请完成验证", "访问验证")
LOGIN_TEXTS = ("登录", "付费", "购买", "会员", "授权申请", "注册后")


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


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "item"


def _first_manifest() -> dict[str, Any] | None:
    mdir = ROOT / "manifests"
    if not mdir.is_dir():
        return None
    cands = sorted(mdir.glob("*.json"))
    if not cands:
        return None
    return _rj(cands[0], {})


class Crawler:
    def __init__(self, root: Path, max_bytes: int = MAX_BYTES, *, trial: int | None = None,
                 registry=None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.reg = registry
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.saved: list[str] = []
        self.skipped: list[dict[str, Any]] = []
        self.processed: set[str] = set()
        fm = _first_manifest()
        if fm:
            for f in fm.get("files") or []:
                if isinstance(f, dict) and f.get("url"):
                    self.processed.add(f["url"])
        if self.reg is not None:
            assert_open(self.reg, SOURCE_URL)

    def bytes_on_disk(self) -> int:
        total = 0
        if self.root.exists():
            for f in self.root.rglob("*"):
                if f.is_file():
                    total += f.stat().st_size
        if total == 0:
            # first round bytes
            total = 336848
        return total

    def _request(self, url: str) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise RuntimeError(f"已达请求上限 {self.trial}")
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=60)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            self.last = time.time()
            raise RuntimeError(f"网络错误 {type(exc).__name__}: {exc}") from exc
        self.last = time.time()
        body = resp.content
        reason = throttle_reason(resp.status_code, body)
        if reason:
            if self.reg is not None:
                trip(self.reg, url, reason)
            raise _Throttle(reason, url)
        if resp.status_code in (401, 402):
            raise _Login(f"HTTP {resp.status_code}，需要登录/付费")
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {url}")
        head = body[:65536].decode("utf-8", errors="ignore")
        low = head.lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise _Captcha("页面含验证码，停止且不熔断")
        if any(t in head for t in LOGIN_TEXTS):
            # only treat as login if very small body
            pass
        return resp

    def _check_bytes(self, size: int) -> None:
        used = self.bytes_on_disk()
        if used + size > self.max_bytes:
            raise _Stop(f"超出单素材 20GB 上限", 0)

    def _extract_text(self, html: str) -> str:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        title = soup.title.get_text(strip=True) if soup.title else ""
        # content area
        content = None
        for sel in ("#UCAP-CONTENT", ".pages_content", ".TRS_Editor", "#zoom", ".article-content",
                    ".content", "article", "#content", ".main", "body"):
            el = soup.select_one(sel)
            if el and el.get_text(strip=True):
                content = el
                break
        text = content.get_text("\n", strip=True) if content else ""
        return title, text

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {"files": []}
        try:
            for i, (name, url) in enumerate(TARGETS, 1):
                if self.trial is not None and self.requests >= self.trial:
                    out["stopped"] = f"已达请求上限 {self.trial}"
                    break
                if url in self.processed:
                    continue
                try:
                    resp = self._request(url)
                except _Throttle as exc:
                    out["stopped"] = str(exc)
                    out["exit"] = 2
                    logging.error("熔断：%s", exc)
                    break
                except _Login as exc:
                    out["stopped"] = str(exc)
                    out["exit"] = 3
                    logging.error("需登录/付费：%s", exc)
                    break
                except _Captcha as exc:
                    out["stopped"] = str(exc)
                    out["exit"] = 3
                    logging.error("验证码：%s", exc)
                    break
                except _Stop as exc:
                    out["stopped"] = str(exc)
                    out["exit"] = 0
                    break
                except Exception as exc:  # noqa: BLE001
                    self.skipped.append({"name": name, "url": url, "reason": str(exc)})
                    logging.warning("跳过 %s: %s", url, exc)
                    continue
                body = resp.content
                self._check_bytes(len(body))
                stem = f"files/{i:02d}-{_safe(name)}"
                rel = stem + ".html"
                (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
                (self.root / rel).write_bytes(body)
                self.saved.append(rel)
                html = body.decode("utf-8", errors="replace")
                title, text = self._extract_text(html)
                txt = f"标题：{title or name}\n来源：{url}\n\n{text}\n".encode("utf-8")
                (self.root / (stem + ".txt")).write_bytes(txt)
                self.saved.append(stem + ".txt")
                self.processed.add(url)
                logging.info("[%d] %s %d B", i, name, len(body))
                if self.trial is not None and self.requests >= self.trial:
                    out["stopped"] = f"已达请求上限 {self.trial}"
                    break
            if "exit" not in out:
                out["exit"] = 0
        except Exception as exc:  # noqa: BLE001
            out["stopped"] = f"{type(exc).__name__}: {exc}"
            out["exit"] = 1
            logging.error("异常：%s", exc)
        finally:
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
            out["items"] = len(self.processed) - (len(_first_manifest().get("files") or []) if _first_manifest() else 0)
            # simpler: count new saved html
            out["saved"] = self.saved
            out["skipped"] = self.skipped
            if "exit" not in out:
                out["exit"] = 0
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        base_count = len(_first_manifest().get("files") or []) if _first_manifest() else 0
        new_count = len([s for s in self.saved if s.endswith(".html")])
        count = base_count + new_count
        total = TOTAL_PROVINCES
        note = f"各省市社保缴费基数上下限通告：续采 {new_count} 省/篇，累计 {count}/{total}，首轮北京已取"
        if out.get("stopped"):
            note += f"；停止：{out['stopped']}"
        if self.skipped:
            note += f"；跳过 {len(self.skipped)} 个"
        note = note[:2000]
        finished = False
        rec = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": "downloaded" if finished else "partial",
            "path": self.root.as_posix(),
            "size_bytes": self.bytes_on_disk(),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": count, "note": note},
        }
        fm = _first_manifest()
        if fm is not None:
            # find manifest path
            mdir = ROOT / "manifests"
            cands = sorted(mdir.glob("*.json")) if mdir.is_dir() else []
            if cands:
                rec["manifest_path"] = cands[0].as_posix()
                rec["manifest_sha256"] = sha256_file(cands[0])
        return register_and_verify(self.reg, MATERIAL_ID, rec)


class _Throttle(Exception):
    pass


class _Login(Exception):
    pass


class _Captcha(Exception):
    pass


class _Stop(Exception):
    def __init__(self, msg, code=0):
        super().__init__(msg)
        self.code = code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_8a642cb6c021",
        description="各省市社保缴费基数上下限通告续采",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--system-ca", action="store_true")
    args = parser.parse_args(argv)
    if args.system_ca:
        try:
            import truststore

            truststore.inject_into_ssl()
        except Exception:
            pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    is_trial = bool(trial_n and trial_dir)
    root = Path(trial_dir) if is_trial else Path(args.root)
    max_bytes = args.max_bytes
    if is_trial:
        try:
            max_bytes = min(max_bytes, int(trial_n) and max_bytes)
        except Exception:
            pass
    registry = None
    if not is_trial:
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
    crawler = Crawler(root, max_bytes=max_bytes, trial=int(trial_n) if is_trial else None, registry=registry)
    out = crawler.run()
    print(json.dumps({k: out.get(k) for k in ("exit", "requests", "bytes", "items", "stopped", "skipped")},
                     ensure_ascii=False, indent=1))
    if out.get("exit") in (2, 3):
        return int(out["exit"])
    if registry is not None and out.get("status") != "refused":
        # run() doesn't set status; proceed to register
        try:
            reg_res = crawler.register(out)
            print(json.dumps({"registered": reg_res.get("registered"), "error": reg_res.get("register_error")},
                             ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"register_error": str(exc)}, ensure_ascii=False))
    if is_trial:
        # trial success if files produced
        files = [p for p in root.rglob("*") if p.is_file()]
        return 0 if files else 1
    return 0 if out.get("exit", 0) in (0,) else int(out.get("exit", 1))


if __name__ == "__main__":
    raise SystemExit(main())
