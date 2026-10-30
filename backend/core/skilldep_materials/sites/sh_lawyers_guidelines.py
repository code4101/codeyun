"""上海律协业务指引（东方律师网）sd-7325c8099356 续采适配器。"""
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
from urllib.parse import urljoin

import requests

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-7325c8099356"
SITE = "https://www.lawyers.org.cn/"
LIST_URL = "https://www.lawyers.org.cn/studies/businessguide"
OUT = Path("F:/CodeYun/materials/m2610skilldependency/staging/shanghai-guide-20261021/sd-7325c8099356")
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
MAX_PAGES = 15
MIN_TEXT = 200
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
CAPTCHA_TEXTS = ("验证码", "captcha", "安全验证", "账号验证", "登录")
LOGIN_TEXTS = ("登录", "登陆", "会员", "权限", "注册")
ATTACH_EXT = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|zip|rar|7z|ofd)$", re.I)

log = logging.getLogger("sh_lawyers_guidelines")


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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


def info_id(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def list_articles(soup, base: str) -> list[dict[str, str]]:
    seen: dict[str, dict[str, str]] = {}
    for li in soup.select(".catalog-list li"):
        for a in li.select('a[href*="/info/"]'):
            url = urljoin(base, a["href"].strip())
            text = li.get_text(" ", strip=True)
            seen.setdefault(url, {"url": url, "title": text})
    if not seen:
        for a in soup.select('a[href*="/info/"]'):
            url = urljoin(base, a["href"].strip())
            seen.setdefault(url, {"url": url, "title": a.get_text(" ", strip=True)})
    return list(seen.values())


def extract_article(html: str, page_url: str) -> tuple[str, str, str, list[str]]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    box = soup.select_one(".m-info .content")
    if box is None:
        box = soup.select_one(".m-info .left")
    if box is None:
        return "", "", "", []
    for bad in box.select("script, style, iframe, .bdsharebuttonbox"):
        bad.decompose()
    head = soup.select_one(".m-info .left .top h2")
    title = head.get_text(" ", strip=True) if head else (soup.title.get_text(strip=True) if soup.title else "")
    h3 = soup.select_one(".m-info .left .top h3")
    h3_text = h3.get_text(" ", strip=True) if h3 else ""
    m = re.search(r"\d{4}-\d{2}-\d{2}", h3_text) or re.search(r"\d{4}-\d{2}-\d{2}", box.get_text(" ", strip=True))
    published = m.group(0) if m else ""
    text = box.get_text("\n", strip=True)
    attachments: list[str] = []
    for a in box.select("a[href]"):
        href = (a.get("href") or "").strip()
        if ATTACH_EXT.search(href.split("?")[0]):
            attachments.append(urljoin(page_url, href))
    dedup: list[str] = []
    for u in attachments:
        if u not in dedup:
            dedup.append(u)
    return title, published, text, dedup


class Crawler:
    def __init__(self, registry, *, out: Path, max_bytes: int, max_requests: int | None, trial: bool):
        self.reg = registry
        self.out = Path(out)
        self.root = self.out
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.trial = trial
        self.state_path = self.root / "state.json"
        self.st = _rj(self.state_path, {}) or {}
        self.cats: dict[str, Any] = self.st.setdefault("catalogs", {})
        self.cands: dict[str, Any] = self.st.setdefault("candidates", {})
        self.known = self.first_round_urls()
        self.session = requests.Session()
        self.session.headers["User-Agent"] = UA
        self.last = 0.0
        self.n = 0
        assert_open(registry, SITE)

    def first_round_urls(self) -> set[str]:
        urls: set[str] = set()
        base = OUT
        sp = base / "state.json"
        if sp.is_file():
            data = _rj(sp, {})
            for v in (data.get("parts") or {}).values():
                if v.get("verified") and v.get("url"):
                    urls.add(v["url"])
        for mp in (base / "manifests").glob("*.json"):
            data = _rj(mp, {})
            for f in data.get("files") or []:
                if f.get("url"):
                    urls.add(f["url"])
        return urls

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.st["updated"] = now()
        _wj(self.state_path, self.st)

    def used(self) -> int:
        total = 0
        if self.root.exists():
            for p in self.root.rglob("*"):
                if p.is_file() and not p.name.endswith(".part"):
                    total += p.stat().st_size
        return total

    def get(self, url: str) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop(f"达到请求上限 {self.max_requests}", 0)
        if self.n % 20 == 0 and self.n > 0:
            try:
                assert_open(self.reg, url)
            except SiteBlocked as exc:
                raise Stop(str(exc), 2) from exc
        last_exc: Exception | None = None
        for attempt in range(4):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.n += 1
            try:
                r = self.session.get(url, headers={"Referer": SITE}, timeout=(30, 120))
            except requests.RequestException as exc:
                last_exc = exc
                self.last = time.time()
                time.sleep(random.uniform(60, 180))
                continue
            self.last = time.time()
            if reason := throttle_reason(r.status_code, r.content):
                raise Stop(f"站点限流 {reason}: {url} {trip(self.reg, url, reason)}", 2)
            if r.status_code >= 500:
                time.sleep(random.uniform(60, 180))
                continue
            low = r.content[:65536].decode("utf-8", "ignore").lower()
            if "text/html" in (r.headers.get("Content-Type") or "").lower() and any(
                t.lower() in low for t in CAPTCHA_TEXTS + LOGIN_TEXTS
            ) and "catalog-list" not in low and "m-info" not in low:
                raise Stop(f"验证/登录页，停止且不熔断: {url}", 3)
            return r
        raise Stop(f"网络/5xx 失败 {url}: {last_exc}", 5)

    def write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(data)
        os.replace(part, path)

    def scan_list(self) -> None:
        c = self.st.setdefault("list", {"next_page": 1, "done": False, "first_url": None})
        while not c.get("done") and c.get("next_page", 1) <= MAX_PAGES:
            page = c["next_page"]
            r = self.get(f"{LIST_URL}?currentPageNo={page}&")
            if r.status_code != 200:
                raise Stop(f"列表页 HTTP {r.status_code}: p{page}", 5)
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(r.content.decode("utf-8", "replace"), "lxml")
            arts = list_articles(soup, SITE)
            if not arts:
                c["done"] = True
            elif page > 1 and arts and arts[0]["url"] == c.get("first_url"):
                c["done"] = True
            else:
                self.write(self.root / "catalog" / f"list-{page}.html", r.content)
                if page == 1:
                    c["first_url"] = arts[0]["url"] if arts else c.get("first_url")
                for a in arts:
                    if a["url"] not in self.known:
                        self.cands.setdefault(info_id(a["url"]), {**a, "page": page})
                c["next_page"] = page + 1
            self.save()
            if self.trial:
                return

    def pending(self) -> list[str]:
        return [k for k, v in self.cands.items() if v.get("outcome") not in ("downloaded", "no_content", "failed")]

    def scanning_left(self) -> bool:
        c = self.st.get("list", {})
        return not c.get("done", False)

    def do_article(self, key: str) -> None:
        cand = self.cands[key]
        if self.used() >= self.max_bytes:
            raise Stop(f"达到字节上限 {self.max_bytes}", 4)
        r = self.get(cand["url"])
        if r.status_code != 200:
            cand.update(outcome="failed", status=r.status_code, at=now())
            self.save()
            return
        html = r.content.decode("utf-8", "replace")
        title, published, text, attachments = extract_article(html, cand["url"])
        if len(text) < MIN_TEXT:
            cand.update(outcome="no_content", size=len(r.content), at=now())
            self.save()
            return
        aid = info_id(cand["url"])
        self.write(self.root / "files" / f"{aid}.html", r.content)
        self.write(
            self.root / "files" / f"{aid}.txt",
            f"{title or cand.get('title','')}\n{published}\n{cand['url']}\n\n{text}\n".encode("utf-8"),
        )
        cand.update(
            outcome="downloaded",
            title=title or cand.get("title", ""),
            published_at=published,
            size=len(r.content),
            sha256=sha_of(r.content),
            attachments=attachments,
            at=now(),
        )
        # attachments
        if attachments:
            att_dir = self.root / "files" / f"{aid}_附件"
            done_atts = []
            for link in attachments:
                if self.max_requests is not None and self.n >= self.max_requests:
                    break
                try:
                    ar = self.get(link)
                except Stop:
                    raise
                if ar.status_code != 200:
                    continue
                name = Path(link.split("?")[0]).name or "attachment.bin"
                if not ATTACH_EXT.search(name):
                    name = name + ".bin"
                self.write(att_dir / name, ar.content)
                done_atts.append(link)
            cand["attachments_downloaded"] = done_atts
        self.save()

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            if self.trial:
                self.scan_list()
                if len(self.pending()) < 2:
                    for u in list(self.known)[:2]:
                        self.cands.setdefault(info_id(u), {"url": u, "title": "", "page": 0})
                for k in self.pending()[:2]:
                    self.do_article(k)
            else:
                self.scan_list()
                # scan_list loops all pages (trial False)
                while self.pending():
                    self.do_article(self.pending()[0])
            out["finished"] = (not self.scanning_left()) and (not self.pending())
        except Stop as exc:
            out["stopped"], out["exit"] = str(exc), exc.code
            log.error("停止: %s", exc)
        finally:
            self.save()
            out["requests"], out["pending"] = self.n, len(self.pending())
        return out

    def manifest(self) -> Path:
        files = {}
        if self.root.exists():
            for x in sorted(self.root.rglob("*")):
                if x.is_file() and not x.name.endswith(".part"):
                    rel = x.relative_to(self.root).as_posix()
                    files[rel] = {"size": x.stat().st_size, "sha256": sha_of(x.read_bytes())}
        mp = self.root / "download-manifest.json"
        _wj(mp, {"material_id": MATERIAL_ID, "at": now(), "root": self.root.as_posix(), "files": files})
        return mp

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        downloaded = [v for v in self.cands.values() if v.get("outcome") == "downloaded"]
        total = len(self.cands)
        scanned_pages = self.st.get("list", {}).get("next_page", 1) - 1
        mp = self.manifest()
        all_done = (not self.scanning_left()) and (not self.pending()) and total > 0
        status = "downloaded" if all_done else "partial"
        why = "达到字节上限" if out.get("exit") == 4 else ""
        note = f"业务指引正文 {len(downloaded)}/{total or 236} 篇已取; 扫描 {scanned_pages} 个列表页; 已知未取 {len(self.pending())} 篇{why}"
        rec = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": status,
            "path": self.root.as_posix(),
            "size_bytes": self.used(),
            "manifest_path": mp.as_posix(),
            "manifest_sha256": sha_of(mp.read_bytes()),
            "source_url": LIST_URL,
            "finished_at": now(),
            "scope": {"items": len(downloaded), "total": total or 236, "note": note[-2000:]},
        }
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sh_lawyers_guidelines")
    ap.add_argument("--max-requests", type=int, default=None)
    ap.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    trial_n, trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL"), os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = bool(trial_n and trial_dir)
    from ..codehub import CodeHubSkillDep

    crawler = Crawler(
        CodeHubSkillDep(),
        out=Path(trial_dir) if trial else args.out,
        max_bytes=args.max_bytes,
        max_requests=int(trial_n) if trial else args.max_requests,
        trial=trial,
    )
    out = crawler.run()
    if out.get("exit") in (2, 3, 5):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out["exit"]
    if not trial and args.max_requests is None:
        out["register"] = {k: v for k, v in crawler.register(out).items() if k != "remote_record"}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if (out.get("finished") or out.get("exit") == 0 or trial) else out.get("exit", 1)


if __name__ == "__main__":
    raise SystemExit(main())
