"""sd-8bd889c2f76d 中华人民共和国国务院公报：续采 2000-2026 年各期目录页、文章页与各期 PDF。

首轮只取了 2026 年第 13046 号（issue_13046）目录、13 篇文章和当期 PDF。本适配器读取
``/gongbao/gbgl.json`` 的期号清单，按原相对路径跳过已下文件，只补往期目录、文章与 PDF。请求间隔
沿用首轮的 10-20 秒；403/412/429/限流文案经 ``site_guard.trip`` 熔断后停止。设置
``SKILLDEP_RESUME_TRIAL`` 与 ``SKILLDEP_RESUME_TRIAL_DIR`` 时只发有限请求、写入试跑目录且不登记 CodeHub。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

from ..acquire import register_and_verify
from ..codehub import CodeHubSkillDep
from ..progress import report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-8bd889c2f76d"
SOURCE_URL = "https://www.gov.cn/gongbao/"
CATALOG_URL = "https://www.gov.cn/gongbao/gbgl.json"
OUT_DIR = Path(
    "F:/data/m2610skilldep/通用办公/内容生产与表达/"
    "中华人民共和国国务院公报_sd-8bd889c2f76d/originals/sd-8bd889c2f76d"
)
MAX_BYTES = 20 * 1024 ** 3
GAP = (10.0, 20.0)
RETRY_WAITS = (60.0, 180.0)
MAX_RETRIES = 2
TRIAL_ARTICLES = 2
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
)
ARTICLE_RE = re.compile(r"content_\d+\.s?html?$", re.I)
PDF_RE = re.compile(r"\.pdf$", re.I)
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
GB = 1024 ** 3


class Stop(RuntimeError):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def host_of(url: str) -> str:
    return (url.split("//", 1)[-1].split("/", 1)[0].split(":", 1)[0]).lower()


def safe_rel(url: str) -> str:
    path = url.split("//", 1)[-1].split("/", 1)[-1]
    return re.sub(r"[^\w.-]", "_", path)[-80:] + ".html"


def issue_key(url: str) -> str:
    m = re.search(r"issue_(\d+)", url)
    return m.group(1) if m else re.sub(r"[^\w.-]", "_", url)[-40:]


class Crawler:
    def __init__(self, registry, base_dir: Path, files_dir: Path, *, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.base = Path(base_dir)
        self.files_dir = Path(files_dir)
        self.max_bytes = min(int(max_bytes), MAX_BYTES)
        self.max_requests = max_requests
        self.trial = trial
        self.trial_done = False
        self.trial_articles = 0
        self.base.mkdir(parents=True, exist_ok=True)
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.base / "manifest.json"
        self.state_path = self.base / "resume-state.json"
        self.meta: dict[str, Any] = {}
        self.manifest: dict[str, Any] = {"material_id": MATERIAL_ID, "files": []}
        self.by_path: dict[str, dict[str, Any]] = {}
        self.by_url: dict[str, dict[str, Any]] = {}
        self._load_manifest()
        self.state: dict[str, Any] = {
            "material_id": MATERIAL_ID,
            "started_at": now(),
            "skipped": [],
            "completed_issues": [],
            "requests": 0,
        }
        self.used_bytes = self._initial_used()
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": SOURCE_URL,
        })
        self.last = 0.0
        self.n = 0
        self.stop: Stop | None = None
        self.completed: set[str] = set()
        self.last_report_at = time.monotonic()
        self.last_report_bytes = self.used_bytes

    def _load_manifest(self) -> None:
        raw: dict[str, Any] = {}
        if self.manifest_path.is_file():
            try:
                raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                raw = {}
        self.meta = {k: v for k, v in raw.items()
                     if k not in ("material_id", "files", "file_count", "payload_bytes", "updated_at")}
        files = raw.get("files")
        entries = list(files.values()) if isinstance(files, dict) else (files if isinstance(files, list) else [])
        clean: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("path"):
                continue
            path = self.base / entry["path"]
            if not entry.get("size_bytes") and path.is_file():
                entry["size_bytes"] = path.stat().st_size
            clean.append(entry)
        self.manifest = {"material_id": MATERIAL_ID, "files": clean}
        self.by_path = {str(e["path"]): e for e in clean}
        self.by_url = {str(e["source_url"]): e for e in clean if e.get("source_url")}

    def _initial_used(self) -> int:
        total = 0
        for rel, entry in self.by_path.items():
            path = self.base / rel
            if path.is_file():
                total += path.stat().st_size
        return total

    def _save_manifest(self) -> None:
        files = sorted(self.manifest["files"], key=lambda e: str(e["path"]))
        data = {
            **self.meta,
            "material_id": MATERIAL_ID,
            "files": files,
            "file_count": len(files),
            "payload_bytes": sum(int(e.get("size_bytes") or 0) for e in files),
            "updated_at": now(),
            "source_page": SOURCE_URL,
            "failed": self.state.get("skipped", [])[-200:],
        }
        tmp = self.manifest_path.with_name("manifest.json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.manifest_path)

    def _save_state(self) -> None:
        self.state.update(
            updated_at=now(),
            requests=self.n,
            used_bytes=self.used_bytes,
            completed_issues=sorted(self.completed),
        )
        if self.stop is not None:
            self.state.update(stop=str(self.stop), exit=self.stop.code)
        tmp = self.state_path.with_name("resume-state.json.tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _pace(self) -> None:
        if self.last:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)

    def _get(self, url: str) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop(f"试跑请求数达到上限 {self.max_requests}", 0)
        last_exc: Exception | None = None
        for attempt in range(MAX_RETRIES + 1):
            self._pace()
            self.n += 1
            self.state["requests"] = self.n
            try:
                resp = self.session.get(url, timeout=(30, 120))
            except requests.RequestException as exc:
                last_exc = exc
                self.last = time.time()
                if attempt >= MAX_RETRIES:
                    break
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            self.last = time.time()
            reason = throttle_reason(resp.status_code, resp.content, expect_body=True)
            if reason:
                record = trip(self.reg, url, reason) if self.reg is not None else None
                if record:
                    self.state["site_block"] = record
                raise Stop(f"访问受限，已熔断并停止：{reason} {url}", 2)
            if resp.status_code == 401:
                raise Stop(f"需要登录，停止：{url}", 3)
            if resp.status_code >= 500:
                last_exc = RuntimeError(f"HTTP {resp.status_code}")
                if attempt >= MAX_RETRIES:
                    break
                time.sleep(random.uniform(*RETRY_WAITS))
                continue
            low = resp.content[:65536].decode("utf-8", errors="ignore").lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f"出现验证码/人机验证页面，停止且不写正式目录：{url}", 3)
            return resp
        raise Stop(f"网络或 5xx 连续失败：{url}（{last_exc}）", 5)

    def _verified(self, rel: str) -> bool:
        entry = self.by_path.get(rel)
        if not entry:
            return False
        path = self.base / rel
        return path.is_file() and path.stat().st_size == int(entry.get("size_bytes") or -1)

    def _unique_rel(self, rel: str, url: str) -> str:
        entry = self.by_path.get(rel)
        if entry and entry.get("source_url") not in (None, url):
            stem, ext = os.path.splitext(rel)
            rel = f"{stem}_{hashlib.sha1(url.encode('utf-8')).hexdigest()[:8]}{ext}"
        return rel

    def _write(self, rel: str, data: bytes, url: str, kind: str) -> dict[str, Any]:
        rel = self._unique_rel(rel, url)
        target = self.base / rel
        old = self.by_path.get(rel)
        old_size = target.stat().st_size if target.is_file() else 0
        if self.used_bytes - old_size + len(data) > self.max_bytes:
            raise Stop(f"达到单素材上限 {self.max_bytes} 字节", 4)
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        part.write_bytes(data)
        os.replace(part, target)
        entry = {
            "path": rel,
            "source_url": url,
            "size_bytes": len(data),
            "sha256": sha_of(data),
            "fetched_at": now(),
            "kind": kind,
        }
        self.manifest["files"] = [e for e in self.manifest["files"] if str(e.get("path")) != rel]
        self.manifest["files"].append(entry)
        self.by_path[rel] = entry
        self.by_url[url] = entry
        self.used_bytes += len(data) - old_size
        self._save_manifest()
        self._save_state()
        self._maybe_report()
        return entry

    def _maybe_report(self, force: bool = False) -> None:
        if self.reg is None:
            return
        current = time.monotonic()
        if not force and current - self.last_report_at < 600 and self.used_bytes - self.last_report_bytes < GB:
            return
        try:
            report_downloading(self.reg, MATERIAL_ID, self.base, self.used_bytes, source_url=SOURCE_URL)
        except Exception:
            pass
        self.last_report_at = current
        self.last_report_bytes = self.used_bytes

    def _skip(self, url: str, reason: str, issue_url: str = "") -> None:
        self.state.setdefault("skipped", []).append(
            {"url": url, "issue": issue_url, "reason": reason[:300], "at": now()}
        )
        self._save_state()

    def load_issues(self) -> list[dict[str, Any]]:
        rel = "files/gbgl.json"
        if self._verified(rel):
            raw = (self.base / rel).read_bytes()
        else:
            resp = self._get(CATALOG_URL)
            if resp.status_code != 200 or not resp.content.strip():
                raise Stop(f"期号清单不可用：HTTP {resp.status_code} {CATALOG_URL}", 1)
            raw = resp.content
            self._write(rel, raw, CATALOG_URL, "catalog")
        data = json.loads(raw.decode("utf-8-sig"))
        values = data[0]["values"]
        issues: list[dict[str, Any]] = []
        for year_key, entries in values.items():
            year = int(re.sub(r"\D", "", year_key))
            for label, meta in entries.items():
                number = int(re.sub(r"\D", "", label))
                url = str(meta.get("gname") or "").strip()
                if url:
                    issues.append({"year": year, "number": number, "url": url})
        issues.sort(key=lambda x: (x["year"], x["number"]), reverse=True)
        return issues

    def _issue_rel(self, url: str) -> str:
        key = issue_key(url)
        return f"files/issue_{key}.html" if key.isdigit() else f"files/issue_{safe_rel(url)}"

    def _article_rel(self, url: str) -> str:
        return f"files/{safe_rel(url)}"

    def _pdf_rel(self, url: str, issue_url: str) -> str:
        name = Path(url.split("?", 1)[0]).name or f"{issue_key(issue_url)}.pdf"
        name = re.sub(r"[^\w.-]", "_", name)
        if not PDF_RE.search(name):
            name += ".pdf"
        return f"files/attach/{name}"

    def parse_issue(self, url: str, data: bytes) -> tuple[list[str], list[str]]:
        soup = BeautifulSoup(data, "html.parser")
        articles: list[str] = []
        pdfs: list[str] = []
        for a in soup.select("div.box > ul > li > a[href]"):
            href = (a.get("href") or "").strip()
            if not href:
                continue
            full = requests.compat.urljoin(url, href)
            path = requests.compat.urlparse(full).path
            if ARTICLE_RE.search(path) and full not in articles:
                articles.append(full)
        for a in soup.select(".gbpdf a[href]"):
            href = (a.get("href") or "").strip()
            if not href:
                continue
            full = requests.compat.urljoin(url, href)
            parts = requests.compat.urlparse(full)
            if parts.hostname and parts.hostname.endswith("gov.cn") and PDF_RE.search(parts.path) and full not in pdfs:
                pdfs.append(full)
        return articles, pdfs

    def valid_article(self, data: bytes) -> bool:
        if len(data) < 3000:
            return False
        soup = BeautifulSoup(data, "html.parser")
        for selector in ("#UCAP-CONTENT", ".pages_content", "#zoom", ".trs_editor_view", ".article"):
            element = soup.select_one(selector)
            if element and len(element.get_text(strip=True)) >= 50:
                return True
        text = soup.get_text(" ", strip=True)
        return len(text) > 500 and ("国务院公报" in text or "中华人民共和国国务院" in text)

    def process_issue(self, issue: dict[str, Any]) -> bool:
        url = issue["url"]
        rel = self._issue_rel(url)
        if self._verified(rel):
            data = (self.base / rel).read_bytes()
        else:
            resp = self._get(url)
            if resp.status_code != 200:
                self._skip(url, f"HTTP {resp.status_code}", url)
                return False
            data = resp.content
            articles, pdfs = self.parse_issue(url, data)
            if not articles and not pdfs:
                self._skip(url, "目录页无文章或 PDF 链接", url)
                return False
            self._write(rel, data, url, "issue")
        articles, pdfs = self.parse_issue(url, data)
        if not articles and not pdfs:
            self._skip(url, "目录页无文章或 PDF 链接", url)
            return False
        complete = True
        for article in articles:
            if self.trial and self.trial_articles >= TRIAL_ARTICLES:
                self.trial_done = True
                complete = False
                break
            arel = self._article_rel(article)
            if self._verified(arel):
                continue
            resp = self._get(article)
            if resp.status_code != 200:
                self._skip(article, f"HTTP {resp.status_code}", url)
                complete = False
                continue
            body = resp.content
            if not self.valid_article(body):
                self._skip(article, "文章页内容为空或为错误页", url)
                complete = False
                continue
            self._write(arel, body, article, "article")
            self.trial_articles += 1
            if self.trial and self.trial_articles >= TRIAL_ARTICLES:
                self.trial_done = True
                complete = False
                break
        if not self.trial and not self.trial_done:
            for pdf in pdfs:
                prel = self._pdf_rel(pdf, url)
                if self._verified(prel):
                    continue
                resp = self._get(pdf)
                if resp.status_code != 200 or not resp.content.startswith(b"%PDF"):
                    self._skip(pdf, f"PDF 不可用 HTTP {resp.status_code}", url)
                    complete = False
                    continue
                self._write(prel, resp.content, pdf, "pdf")
        return complete

    def run(self) -> dict[str, Any]:
        try:
            if self.reg is not None:
                self._maybe_report(force=True)
            issues = self.load_issues()
            self.state["issues_total"] = len(issues)
            for issue in issues:
                if self.used_bytes >= self.max_bytes:
                    raise Stop(f"达到单素材上限 {self.max_bytes} 字节", 4)
                complete = self.process_issue(issue)
                if complete:
                    self.completed.add(issue["url"])
                self._save_state()
                if self.trial_done:
                    break
        except Stop as exc:
            self.stop = exc
            self.state["stop"] = str(exc)
            self.state["exit"] = exc.code
        except SiteBlocked as exc:
            self.stop = Stop(f"站点熔断中：{exc}", 2)
            self.state["stop"] = str(self.stop)
            self.state["exit"] = 2
        except Exception as exc:
            self.stop = Stop(f"{type(exc).__name__}: {exc}", 1)
            self.state["stop"] = str(self.stop)
            self.state["exit"] = 1
        finally:
            self.state["finished_at"] = now()
            self._save_manifest()
            self._save_state()
        return {
            "material_id": MATERIAL_ID,
            "requests": self.n,
            "files": len(self.manifest["files"]),
            "bytes": self.used_bytes,
            "completed_issues": len(self.completed),
            "trial": self.trial,
            "stop": str(self.stop) if self.stop else None,
            "exit": self.stop.code if self.stop else 0,
        }

    def _remaining_note(self, issues_total: int) -> str:
        pending = max(issues_total - len(self.completed), 0)
        note = (
            f"国务院公报 2000-2026 年 gbgl.json 共 {issues_total} 期：目录页、文章页及站内提供的 PDF；"
            f"已取 {len(self.manifest['files'])} 个文件、{self.used_bytes} 字节"
        )
        if pending:
            avg = self.used_bytes / max(len(self.completed), 1)
            remainder = int(avg * pending)
            note += f"；未取 {pending} 期，按已取均值估算余约 {remainder / GB:.2f} GB"
        stopped = self.state.get("stop")
        if stopped:
            note += f"；停止：{stopped}"
        skipped = self.state.get("skipped") or []
        if skipped:
            note += f"；{len(skipped)} 个页面/附件失败，详见 resume-state.json"
        return note[-2000:]

    def register(self, issues_total: int) -> dict[str, Any]:
        pending = issues_total - len(self.completed)
        stopped = self.state.get("stop")
        complete = pending == 0 and not stopped and self.stop is None
        status = "downloaded" if complete else "partial"
        note = self._remaining_note(issues_total)
        self._save_manifest()
        manifest_sha = sha_of(self.manifest_path.read_bytes())
        record: dict[str, Any] = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": status,
            "path": self.base.as_posix(),
            "size_bytes": self.used_bytes,
            "manifest_path": self.manifest_path.as_posix(),
            "manifest_sha256": manifest_sha,
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": len(self.manifest["files"]), "note": note},
        }
        if status == "failed":
            record["error"] = note[:500]
        return register_and_verify(self.reg, MATERIAL_ID, record)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_8bd889c2f76d",
        description="国务院公报续采：目录页、文章页与各期 PDF（机械续采，熔断即停）",
    )
    parser.add_argument("--out", type=Path, help="输出目录（默认首轮 originals/sd-8bd889c2f76d）")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="单素材字节上限，默认 20GB")
    parser.add_argument("--no-register", action="store_true", help="只爬取，不登记 CodeHub")
    args = parser.parse_args(argv)

    trial_n = int(os.environ.get("SKILLDEP_RESUME_TRIAL") or 0)
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = bool(trial_n and trial_dir)
    if trial_dir:
        files_dir = Path(trial_dir)
        base_dir = files_dir.parent
    elif args.out:
        base_dir = Path(args.out)
        files_dir = base_dir / "files"
    else:
        base_dir = OUT_DIR
        files_dir = base_dir / "files"

    registry = None
    if not trial and not args.no_register:
        try:
            registry = CodeHubSkillDep()
        except Exception as exc:
            print(json.dumps({"material_id": MATERIAL_ID, "error": f"CodeHub 初始化失败：{exc}"},
                             ensure_ascii=False), flush=True)
            return 1
        try:
            assert_open(registry, SOURCE_URL)
        except SiteBlocked as exc:
            print(json.dumps({"material_id": MATERIAL_ID, "error": f"站点熔断中：{exc}"},
                             ensure_ascii=False), flush=True)
            return 2

    crawler = Crawler(
        registry,
        base_dir,
        files_dir,
        max_bytes=args.max_bytes,
        max_requests=trial_n if trial else None,
        trial=trial,
    )
    out = crawler.run()
    issues_total = int(crawler.state.get("issues_total") or 0)
    code = int(out.get("exit") or 0)
    if not trial and not args.no_register and registry is not None:
        result = crawler.register(issues_total)
        out["register"] = {k: v for k, v in result.items() if k != "remote_record"}
        if not result.get("registered"):
            code = max(code, 1)
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
