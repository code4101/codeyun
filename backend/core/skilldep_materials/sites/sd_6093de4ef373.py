"""PBC branch penalty notices resume crawler (sd-6093de4ef373)."""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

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

MATERIAL_ID = "sd-6093de4ef373"
ROOT = Path("F:/data/m2610skilldep/金融/其他金融领域/中国人民银行行政处罚公示_sd-6093de4ef373")
SOURCE_URL = "http://www.pbc.gov.cn/zhengwugongkai/4081330/4081344/4081407/4081705/index.html"
MAX_BYTES = 20 * 1024 ** 3
GAP = (10.0, 20.0)
ATT = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".wps", ".et", ".zip", ".rar", ".ofd")
CAPTCHA_TEXTS = ("验证码", "captcha", "滑块", "安全验证")
LOGIN_TEXTS = ("登录", "注册", "会员", "授权")


class Throttle(Exception):
    pass


class LoginRequired(Exception):
    pass


class CaptchaRequired(Exception):
    pass


class BudgetExceeded(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rj(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "item"


def _parse_totalpage(html: bytes) -> int | None:
    m = re.search(rb'totalpage="(\d+)"', html)
    return int(m.group(1)) if m else None


def _parse_module(html: bytes) -> str | None:
    m = re.search(rb'moduleid="(\d+)"', html)
    if m:
        return m.group(1).decode("ascii")
    m = re.search(rb'/(\d+)-\d+\.html', html)
    return m.group(1).decode("ascii") if m else None


def _parse_branch_list(html: bytes, col: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html.decode("utf-8", errors="replace"), "html.parser")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        au = urljoin(col, a["href"].strip())
        if not au.startswith(col):
            continue
        tail = au[len(col):]
        if not re.match(r"[^/]+/index\.html$", tail):
            continue
        if au in seen:
            continue
        seen.add(au)
        row = a.find_parent("tr") or a.find_parent("li") or a.parent
        dt = re.search(r"\d{4}-\d{2}-\d{2}", row.get_text(" ")) if row else None
        out.append({"url": au, "title": a.get("title") or a.get_text(strip=True),
                    "date": dt.group(0) if dt else ""})
    return out


def _text_from_html(html: bytes) -> str:
    soup = BeautifulSoup(html.decode("utf-8", errors="replace"), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else ""
    return title, soup.get_text("\n", strip=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sd_6093de4ef373")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    is_trial = bool(trial_n and trial_dir)
    out_root = Path(trial_dir) if is_trial else Path(args.root)
    out_root.mkdir(parents=True, exist_ok=True)
    request_limit = int(trial_n) if is_trial else None
    max_bytes = int(args.max_bytes)
    requests_made = 0
    last_request_at = 0.0
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    saved: list[str] = []
    skipped: list[dict[str, Any]] = []
    stopped = False
    stop_reason = ""
    login_or_captcha = False
    new_articles = 0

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

    def used_bytes() -> int:
        return sum(f.stat().st_size for f in out_root.rglob("*") if f.is_file())

    def budget_ok() -> bool:
        return request_limit is None or requests_made < request_limit

    def fetch(url: str) -> requests.Response:
        nonlocal requests_made, last_request_at
        if request_limit is not None and requests_made >= request_limit:
            raise BudgetExceeded("已达到请求上限")
        if requests_made > 0:
            wait = random.uniform(*GAP) - (time.time() - last_request_at)
            if wait > 0:
                time.sleep(wait)
        requests_made += 1
        try:
            resp = session.get(url, timeout=60)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            last_request_at = time.time()
            raise RuntimeError(f"{type(exc).__name__}: {exc}") from exc
        last_request_at = time.time()
        body = resp.content
        reason = throttle_reason(resp.status_code, body)
        if reason:
            if registry is not None:
                trip(registry, url, reason)
            raise Throttle(f"{reason}: {url}")
        if resp.status_code in (401, 402):
            raise LoginRequired(f"HTTP {resp.status_code}: {url}")
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}: {url}")
        head = body[:65536].decode("utf-8", errors="ignore")
        low = head.lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise CaptchaRequired(f"页面出现验证码：{url}")
        if len(body) < 20000 and any(t in head for t in LOGIN_TEXTS):
            raise LoginRequired(f"页面需要登录：{url}")
        return resp

    branches_json = ROOT / "evidence" / "branches.json"
    branches_data: dict[str, Any] = _rj(branches_json, {}) or {}
    if not branches_data:
        print(json.dumps({"error": "branches.json 缺失"}, ensure_ascii=False))
        return 1

    try:
        for br, info in branches_data.items():
            if stopped or not budget_ok():
                break
            if not info.get("items"):
                continue
            list_url = info.get("list_url")
            if not list_url:
                continue
            col = list_url if list_url.endswith("/") else list_url.rsplit("/", 1)[0] + "/"
            br_dir = out_root / "originals" / "branches" / br
            pages_dir = br_dir / "pages"
            att_root = br_dir / "attachments"

            # first list page
            first_path = None
            first_bytes = None
            for name in ("list-001.html", "zf.html"):
                p = br_dir / name
                if p.is_file():
                    first_path = p
                    first_bytes = p.read_bytes()
                    break
            if first_bytes is None:
                try:
                    resp = fetch(list_url)
                except (Throttle, LoginRequired, CaptchaRequired, BudgetExceeded, RuntimeError) as exc:
                    if isinstance(exc, (Throttle, LoginRequired, CaptchaRequired)):
                        stopped = True
                        stop_reason = str(exc)
                        if isinstance(exc, (LoginRequired, CaptchaRequired)):
                            login_or_captcha = True
                    elif isinstance(exc, BudgetExceeded):
                        pass
                    else:
                        skipped.append({"branch": br, "url": list_url, "reason": str(exc)})
                    continue
                first_bytes = resp.content
                first_path = br_dir / "list-001.html"
                first_path.parent.mkdir(parents=True, exist_ok=True)
                first_path.write_bytes(first_bytes)
                saved.append(first_path.relative_to(out_root).as_posix())

            total_pages = info.get("list_pages_total") or _parse_totalpage(first_bytes) or 1
            module_id = _parse_module(first_bytes)

            for page in range(1, int(total_pages) + 1):
                if stopped or not budget_ok():
                    break
                if page == 1:
                    html_bytes = first_bytes
                    page_path = first_path
                else:
                    page_path = br_dir / f"list-{page:03d}.html"
                    if page_path.is_file():
                        html_bytes = page_path.read_bytes()
                    else:
                        if not module_id:
                            break
                        page_url = f"{col}{module_id}-{page}.html"
                        try:
                            resp = fetch(page_url)
                        except (Throttle, LoginRequired, CaptchaRequired, BudgetExceeded, RuntimeError) as exc:
                            if isinstance(exc, (Throttle, LoginRequired, CaptchaRequired)):
                                stopped = True
                                stop_reason = str(exc)
                                if isinstance(exc, (LoginRequired, CaptchaRequired)):
                                    login_or_captcha = True
                            elif isinstance(exc, BudgetExceeded):
                                pass
                            else:
                                skipped.append({"branch": br, "page": page, "url": page_url, "reason": str(exc)})
                            break
                        html_bytes = resp.content
                        page_path.parent.mkdir(parents=True, exist_ok=True)
                        page_path.write_bytes(html_bytes)
                        saved.append(page_path.relative_to(out_root).as_posix())

                rows = _parse_branch_list(html_bytes, col)
                seen_urls: set[str] = set()
                uniq: list[dict[str, Any]] = []
                for r in rows:
                    if r["url"] not in seen_urls:
                        seen_urls.add(r["url"])
                        uniq.append(r)

                for r in uniq:
                    if stopped or not budget_ok():
                        break
                    key = r["url"].rstrip("/").rsplit("/", 2)[1]
                    art_path = pages_dir / f"{key}.html"
                    if art_path.is_file():
                        new_articles += 0
                        continue
                    try:
                        resp = fetch(r["url"])
                    except (Throttle, LoginRequired, CaptchaRequired, BudgetExceeded, RuntimeError) as exc:
                        if isinstance(exc, (Throttle, LoginRequired, CaptchaRequired)):
                            stopped = True
                            stop_reason = str(exc)
                            if isinstance(exc, (LoginRequired, CaptchaRequired)):
                                login_or_captcha = True
                        elif isinstance(exc, BudgetExceeded):
                            pass
                        else:
                            skipped.append({"branch": br, "url": r["url"], "reason": str(exc)})
                        continue
                    body = resp.content
                    if used_bytes() + len(body) > max_bytes:
                        stopped = True
                        stop_reason = "超过单素材 20GB 上限"
                        break
                    art_path.parent.mkdir(parents=True, exist_ok=True)
                    art_path.write_bytes(body)
                    saved.append(art_path.relative_to(out_root).as_posix())
                    title, text = _text_from_html(body)
                    txt = f"标题：{title or r['title']}\n日期：{r.get('date', '')}\n原文：{r['url']}\n\n{text}\n".encode("utf-8")
                    art_path.with_suffix(".txt").write_bytes(txt)
                    saved.append(art_path.with_suffix(".txt").relative_to(out_root).as_posix())
                    new_articles += 1

                    soup = BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")
                    for a in soup.find_all("a", href=True):
                        if stopped or not budget_ok():
                            break
                        au = urljoin(r["url"], a["href"].strip())
                        if not au.lower().split("?")[0].endswith(ATT):
                            continue
                        att_name = au.rsplit("/", 1)[-1].split("?")[0] or "attachment"
                        att_path = att_root / key / _safe(att_name)
                        if att_path.is_file():
                            continue
                        try:
                            r2 = fetch(au)
                        except (Throttle, LoginRequired, CaptchaRequired, BudgetExceeded, RuntimeError) as exc:
                            if isinstance(exc, (Throttle, LoginRequired, CaptchaRequired)):
                                stopped = True
                                stop_reason = str(exc)
                                if isinstance(exc, (LoginRequired, CaptchaRequired)):
                                    login_or_captcha = True
                            elif isinstance(exc, BudgetExceeded):
                                pass
                            else:
                                skipped.append({"branch": br, "url": au, "reason": str(exc)})
                            continue
                        ab = r2.content
                        if used_bytes() + len(ab) > max_bytes:
                            stopped = True
                            stop_reason = "超过单素材 20GB 上限"
                            break
                        att_path.parent.mkdir(parents=True, exist_ok=True)
                        att_path.write_bytes(ab)
                        saved.append(att_path.relative_to(out_root).as_posix())
    except Exception as exc:  # noqa: BLE001
        stopped = True
        stop_reason = f"{type(exc).__name__}: {exc}"
        logging.exception("crawl failed")

    # count accumulated articles
    total_articles = 0
    for br_dir in (out_root / "originals" / "branches").glob("*/pages") if (out_root / "originals" / "branches").exists() else []:
        total_articles += len(list(br_dir.glob("*.html")))

    if login_or_captcha:
        print(json.dumps({"error": stop_reason or "需要登录/验证码", "requests": requests_made}, ensure_ascii=False))
        return 3

    status = "downloaded" if (not stopped and not skipped and not login_or_captcha) else "partial"
    note = f"分行行政处罚公示续采：累计 {total_articles} 篇；本次新增 {new_articles} 篇；未取/跳过 {len(skipped)} 项"
    if stopped:
        note += f"；停止：{stop_reason}"
    if skipped:
        note += "；明细见本地 state"
    note = note[:2000]

    if not is_trial and registry is not None:
        manifest_path = ROOT / "evidence" / "download-manifest.json"
        rec: dict[str, Any] = {
            "device_id": registry.device_id,
            "device_name": registry.device_name,
            "status": status,
            "availability": "windows_local",
            "path": out_root.as_posix(),
            "size_bytes": used_bytes(),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": total_articles, "note": note},
        }
        if manifest_path.is_file():
            rec["manifest_path"] = manifest_path.as_posix()
            rec["manifest_sha256"] = sha256_file(manifest_path)
        try:
            res = register_and_verify(registry, MATERIAL_ID, rec)
            print(json.dumps({"registered": res.get("registered"), "error": res.get("register_error")}, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"register_error": str(exc)}, ensure_ascii=False))

    print(json.dumps({
        "status": status, "requests": requests_made, "articles": total_articles,
        "new_articles": new_articles, "skipped": len(skipped), "stopped": stop_reason, "files": len(saved),
    }, ensure_ascii=False))

    if is_trial:
        files = [p for p in out_root.rglob("*") if p.is_file()]
        return 0 if files else 1
    return 0 if status in ("downloaded", "partial") else 1


if __name__ == "__main__":
    raise SystemExit(main())
