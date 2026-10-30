"""全国标准信息公共服务平台检索接口：工业设计与人类工效学国标（sd-1edef59e45e0）续采适配器。

续采范围：std.samr.gov.cn 检索接口的两组查询（人类工效学 70 项、工业设计 5 项），
逐条访问 openstd 详情页并保存元数据/证据；已下载的 22 份 PDF 及 53 条无公开全文缺口
（见首轮 manifest.items）跳过。请求间隔 10-20s，403/412/429 或限流文案触发 site_guard.trip 熔断。

``SKILLDEP_RESUME_TRIAL`` + ``SKILLDEP_RESUME_TRIAL_DIR`` 同时存在时，只发不超过该数量的请求，
产出写入试跑目录，不登记 CodeHub。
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
from urllib.parse import quote

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

MATERIAL_ID = "sd-1edef59e45e0"
ROOT = Path("F:/CodeYun/materials/m2610skilldependency/staging/standards-fulltext-20261021/sd-1edef59e45e0")
SOURCE_URL = "https://std.samr.gov.cn/gb/search/gbQueryPage?searchText=%E4%BA%BA%E7%B1%BB%E5%B7%A5%E6%95%88%E5%AD%A6"
QUERIES = ("人类工效学", "工业设计")
PAGE_SIZE = 50
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 18
RETRY_WAITS = (60, 120)
CAPTCHA_TEXTS = ("人机验证", "安全验证", "访问验证", "请输入验证码", "验证码错误", "captcha")
LOGIN_TEXTS = ("登录", "付费", "购买", "会员")

log = logging.getLogger("sd_1edef59e45e0")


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


def _code_dir(code: str) -> str:
    return code.replace("/", "_").replace(" ", "_")


def _strip_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", "", text or "").strip()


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
        self.first_manifest_path = self._find_first_manifest()
        self.first_manifest = _rj(self.first_manifest_path, {}) if self.first_manifest_path else {}
        self.processed_codes = {it.get("code") for it in (self.first_manifest.get("items") or [])
                                if isinstance(it, dict)}
        if self.reg is not None:
            for url in (SOURCE_URL, "https://std.samr.gov.cn/", "https://openstd.samr.gov.cn/"):
                assert_open(self.reg, url)

    def _find_first_manifest(self) -> Path | None:
        mdir = self.root / "manifests"
        if not mdir.is_dir():
            return None
        cands = sorted(mdir.glob("*.json"))
        return cands[0] if cands else None

    def bytes_on_disk(self) -> int:
        if self.first_manifest and isinstance(self.first_manifest.get("files"), list):
            return sum(int(f.get("size") or 0) for f in self.first_manifest["files"])
        total = 0
        if self.root.exists():
            for f in self.root.rglob("*"):
                if f.is_file():
                    total += f.stat().st_size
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
            tripped = trip(self.reg, url, reason) if self.reg is not None else {"tripped": False, "trial": True}
            raise Stop(f"触发熔断 {reason}：{tripped}", 2)
        if resp.status_code in (401, 403, 407, 429):
            raise Stop(f"HTTP {resp.status_code}，需要登录/付费或被限制", 3)
        if resp.status_code >= 400:
            raise Stop(f"HTTP {resp.status_code}", 1)
        low = body[:65536].decode("utf-8", errors="ignore").lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise Stop("页面出现验证码，停止且不绕过", 3)
        return resp

    def _save(self, rel: str, data: bytes) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.saved.append(rel)

    def _sleep_gap(self) -> None:
        pass

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            for query in QUERIES:
                page = 1
                while True:
                    if self.trial is not None and self.requests >= self.trial:
                        out["stopped"] = f"达到试跑请求上限 {self.trial}"
                        raise Stop(out["stopped"], 0)
                    url = ("https://std.samr.gov.cn/gb/search/gbQueryPage?searchText="
                           + quote(query) + f"&pageSize={PAGE_SIZE}&pageNumber={page}")
                    resp = self._request(url)
                    try:
                        data = resp.json()
                    except ValueError as exc:
                        raise Stop(f"列表页非 JSON：{resp.content[:120]!r}", 1) from exc
                    rel = f"metadata/{query}/page-{page:03d}.json"
                    self._save(rel, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
                    rows = data.get("rows") or []
                    total = int(data.get("total") or 0)
                    if not rows:
                        break
                    for row in rows:
                        if self.trial is not None and self.requests >= self.trial:
                            out["stopped"] = f"达到试跑请求上限 {self.trial}"
                            raise Stop(out["stopped"], 0)
                        code = (row.get("C_STD_CODE") or "").strip()
                        name = _strip_tags(row.get("C_C_NAME") or "")
                        samr_id = (row.get("id") or "").strip()
                        if code in self.processed_codes:
                            continue
                        if not samr_id:
                            continue
                        # 1) samr 详情页（含 hcno）
                        samr_url = f"https://std.samr.gov.cn/gb/search/gbDetailed?id={samr_id}"
                        r2 = self._request(samr_url)
                        cdir = _code_dir(code)
                        self._save(f"evidence/{cdir}/gbDetailed.html", r2.content)
                        hcs = sorted(set(re.findall(r"hcno=([0-9A-F]{32})", r2.text)))
                        if not hcs:
                            self.processed_codes.add(code)
                            continue
                        hcno = hcs[0]
                        # 2) openstd 详情页
                        if self.trial is not None and self.requests >= self.trial:
                            out["stopped"] = f"达到试跑请求上限 {self.trial}"
                            raise Stop(out["stopped"], 0)
                        openstd_url = f"https://openstd.samr.gov.cn/bzgk/std/newGbInfo?hcno={hcno}"
                        r3 = self._request(openstd_url)
                        self._save(f"evidence/{cdir}/newGbInfo.html", r3.content)
                        self.processed_codes.add(code)
                    if page * PAGE_SIZE >= total or len(rows) < PAGE_SIZE:
                        break
                    page += 1
            out["finished"] = True
        except Stop as exc:
            out["stopped"] = str(exc)
            out["exit"] = exc.code
            log.error("停止：%s", exc)
        except SiteBlocked as exc:
            out["stopped"] = str(exc)
            out["exit"] = 2
            log.error("熔断：%s", exc)
        finally:
            out["pending"] = []
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        note = (self.first_manifest.get("coverage_note")
                or "全国标准信息公共服务平台检索接口：工业设计与人类工效学国标")
        if out.get("stopped"):
            note = f"{note}；续采停止：{out['stopped']}"[:1900]
        if out.get("pending"):
            note = f"{note}；剩余 {len(out['pending'])} 条未取"[:1900]
        downloaded = len([it for it in (self.first_manifest.get("items") or [])
                          if isinstance(it, dict) and it.get("outcome") == "downloaded"])
        total_listed = len(self.first_manifest.get("items") or []) or 75
        rec = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": "downloaded" if (out.get("finished") and not out.get("pending")
                                       and downloaded >= total_listed) else "partial",
            "path": self.root.as_posix(),
            "size_bytes": self.bytes_on_disk(),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": downloaded, "note": note[:2000]},
        }
        if self.first_manifest_path is not None:
            rec["manifest_path"] = self.first_manifest_path.as_posix()
            rec["manifest_sha256"] = sha256_file(self.first_manifest_path)
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_1edef59e45e0",
        description="std.samr.gov.cn 工业设计与人类工效学国标续采适配器",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="字节上限，默认 20GB")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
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
