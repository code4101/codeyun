"""市场监管总局合同示范文本库（sd-3a349938096b）续采适配器。

完整列表来自 /api/content/SearchTemplates（全国 loc=false + 地方 loc=true），每条详情页 /View?id=...
含 Word/PDF 原件下载 /api/File/DownTemplate?id=...&type=1/2。首轮 8 种已取，按 Id 跳过。
请求间隔 10-20s；403/412/429 或限流文案触发 site_guard.trip 熔断。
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
from urllib.parse import unquote

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

MATERIAL_ID = "sd-3a349938096b"
ROOT = Path("F:/CodeYun/materials/m2610skilldependency/orchestration/four-raw-publication-fast/publication/sd-3a349938096b")
BASE = "https://htsfwb.samr.gov.cn"
SOURCE_URL = "https://htsfwb.samr.gov.cn/"
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
FIRST_BYTES = 6908751


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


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


def _ext_from_response(resp: requests.Response) -> str:
    cd = resp.headers.get("Content-Disposition") or ""
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I)
    if m:
        name = unquote(m.group(1))
        suf = Path(name).suffix.lower()
        if suf:
            return suf
    m = re.search(r'filename="?([^";]+)"?', cd, re.I)
    if m:
        suf = Path(m.group(1)).suffix.lower()
        if suf:
            return suf
    ct = (resp.headers.get("Content-Type") or "").lower()
    if "pdf" in ct:
        return ".pdf"
    if "openxmlformats" in ct and "word" in ct:
        return ".docx"
    if "msword" in ct:
        return ".doc"
    return ".bin"


class Crawler:
    def __init__(self, root: Path, max_bytes: int = MAX_BYTES, *, trial: int | None = None,
                 registry=None):
        self.root = Path(root)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.reg = registry
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.saved: list[str] = []
        self.processed: set[str] = set()
        self.skipped: list[dict[str, Any]] = []
        self.totals: dict[str, int] = {}
        self.first_manifest_path = self._find_first_manifest()
        self.first_manifest = _rj(self.first_manifest_path, {}) if self.first_manifest_path else {}
        for f in (self.first_manifest.get("files") or []):
            if isinstance(f, dict) and f.get("url"):
                m = re.search(r"[?&]id=([^&]+)", f["url"])
                if m:
                    self.processed.add(m.group(1))
        if self.reg is not None:
            assert_open(self.reg, SOURCE_URL)

    def _find_first_manifest(self) -> Path | None:
        mdir = self.root / "manifests"
        if not mdir.is_dir():
            return None
        cands = sorted(mdir.glob("*.json"))
        return cands[0] if cands else None

    def bytes_on_disk(self) -> int:
        total = 0
        if self.root.exists():
            for f in self.root.rglob("*"):
                if f.is_file():
                    total += f.stat().st_size
        if total == 0 and self.first_manifest:
            total = FIRST_BYTES
        return total

    def _request(self, url: str) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f"已达到试跑请求上限 {self.trial}", 0)
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=60)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            self.last = time.time()
            raise Stop(f"网络错误：{type(exc).__name__}: {exc}", 1) from exc
        self.last = time.time()
        body = resp.content
        reason = throttle_reason(resp.status_code, body, expect_body=True)
        if reason:
            if self.reg is not None:
                trip(self.reg, url, reason)
            raise Stop(f"触发熔断 {reason}：{url}", 2)
        if resp.status_code in (401, 402):
            raise Stop(f"HTTP {resp.status_code}，需要登录/付费", 3)
        if resp.status_code >= 400:
            raise Stop(f"HTTP {resp.status_code}：{url}", 1)
        head = body[:65536].decode("utf-8", errors="ignore").lower()
        if any(t.lower() in head for t in CAPTCHA_TEXTS):
            raise Stop("页面出现验证码，停止且不绕过", 3)
        return resp

    def _save(self, rel: str, data: bytes) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.saved.append(rel)

    def _check_bytes(self, size: int) -> None:
        used = self.bytes_on_disk()
        if used + size > self.max_bytes:
            raise Stop(f"超过单素材上限 {self.max_bytes} 字节", 0)

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        total_templates = 0
        try:
            for loc, loc_param in (("national", "false"), ("local", "true")):
                page = 1
                while True:
                    if self.trial is not None and self.requests >= self.trial:
                        out["stopped"] = f"达到试跑请求上限 {self.trial}"
                        raise Stop(out["stopped"], 0)
                    list_url = f"{BASE}/api/content/SearchTemplates?loc={loc_param}&p={page}"
                    resp = self._request(list_url)
                    try:
                        data = resp.json()
                    except ValueError as exc:
                        raise Stop(f"列表页非 JSON：{resp.content[:120]!r}", 1) from exc
                    self._save(f"metadata/{loc}/page-{page:03d}.json", json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
                    items = data.get("Data") or []
                    total = int(data.get("Total") or 0)
                    self.totals[loc] = total
                    total_templates += 0
                    if not items:
                        break
                    for item in items:
                        if self.trial is not None and self.requests >= self.trial:
                            out["stopped"] = f"达到试跑请求上限 {self.trial}"
                            raise Stop(out["stopped"], 0)
                        iid = str(item.get("Id") or "").strip()
                        if not iid or iid in self.processed:
                            continue
                        title = item.get("Title") or iid
                        # 1) 查看页
                        try:
                            r_view = self._request(f"{BASE}/View?id={iid}")
                        except Stop as exc:
                            if exc.code in (2, 3):
                                raise
                            self.skipped.append({"id": iid, "url": f"{BASE}/View?id={iid}", "reason": str(exc)})
                            continue
                        self._check_bytes(len(r_view.content))
                        view_rel = f"files/{loc}/{_safe(iid)}.html"
                        self._save(view_rel, r_view.content)
                        # 2) Word
                        word_url = f"{BASE}/api/File/DownTemplate?id={iid}&type=1"
                        try:
                            r_word = self._request(word_url)
                            self._check_bytes(len(r_word.content))
                            ext = _ext_from_response(r_word)
                            word_rel = f"files/{loc}/{_safe(iid)}-word{ext}"
                            self._save(word_rel, r_word.content)
                        except Stop as exc:
                            if exc.code in (2, 3):
                                raise
                            self.skipped.append({"id": iid, "url": word_url, "reason": str(exc)})
                        # 3) PDF
                        pdf_url = f"{BASE}/api/File/DownTemplate?id={iid}&type=2"
                        try:
                            r_pdf = self._request(pdf_url)
                            self._check_bytes(len(r_pdf.content))
                            ext = _ext_from_response(r_pdf)
                            pdf_rel = f"files/{loc}/{_safe(iid)}-pdf{ext}"
                            self._save(pdf_rel, r_pdf.content)
                        except Stop as exc:
                            if exc.code in (2, 3):
                                raise
                            self.skipped.append({"id": iid, "url": pdf_url, "reason": str(exc)})
                        self.processed.add(iid)
                    if page * 10 >= total or len(items) < 10:
                        break
                    page += 1
            out["finished"] = True
        except Stop as exc:
            out["stopped"] = str(exc)
            out["exit"] = exc.code
            logging.error("停止：%s", exc)
        except SiteBlocked as exc:
            out["stopped"] = str(exc)
            out["exit"] = 2
            logging.error("熔断：%s", exc)
        finally:
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
            out["items"] = len(self.processed)
            out["total"] = max(sum(self.totals.values()) if self.totals else 0, 601)
            out["skipped"] = self.skipped
            if "exit" not in out:
                out["exit"] = 0
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        total = out.get("total") or sum(self.totals.values()) or 601
        note = f"市场监管总局合同示范文本库：已取 {len(self.processed)} 份/共 {total} 份（含首轮 8 份）"
        if out.get("stopped"):
            note += f"；停止：{out['stopped']}"
        if self.skipped:
            note += f"；跳过 {len(self.skipped)} 个附件"
        note = note[:2000]
        finished = bool(out.get("finished")) and len(self.processed) >= total
        rec = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": "downloaded" if finished else "partial",
            "path": self.root.as_posix(),
            "size_bytes": self.bytes_on_disk(),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": len(self.processed), "note": note},
        }
        if self.first_manifest_path is not None:
            rec["manifest_path"] = self.first_manifest_path.as_posix()
            rec["manifest_sha256"] = sha256_file(self.first_manifest_path)
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_3a349938096b",
        description="htsfwb.samr.gov.cn 合同示范文本库续采适配器",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="字节上限，默认 20GB")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--system-ca", action="store_true", help="使用 Windows 证书库")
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
    if trial_n and trial_dir:
        crawler = Crawler(Path(trial_dir), max_bytes=args.max_bytes, trial=int(trial_n), registry=None)
        out = crawler.run()
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return int(out.get("exit", 0))
    try:
        from ..codehub import CodeHubSkillDep

        reg = CodeHubSkillDep()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"CodeHub 连接失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    try:
        assert_open(reg, SOURCE_URL)
    except SiteBlocked as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    crawler = Crawler(args.root, max_bytes=args.max_bytes, registry=reg)
    out = crawler.run()
    if out.get("exit") in (1, 2, 3):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return int(out["exit"])
    out["register"] = {k: v for k, v in crawler.register(out).items() if k != "remote_record"}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
