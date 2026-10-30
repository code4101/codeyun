"""NIST/SEMATECH e-Handbook resume crawler (sd-72e0afd56e6e)."""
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

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..page_set import CAPTCHA_TEXTS
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-72e0afd56e6e"
FIRST_ROUND = Path("F:/CodeYun/materials/m2610skilldependency/staging/psplib-nist-20261021/sd-72e0afd56e6e")
BASE = "https://www.itl.nist.gov/div898/handbook/"
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
ORIGINAL_OK = 5198
ORIGINAL_TOTAL = 6416
log = logging.getLogger(MATERIAL_ID)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_soft404(resp: requests.Response) -> bool:
    m = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.S | re.I)
    title = m.group(1).strip() if m else ""
    return title == "Information Technology Laboratory | NIST"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Stop(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


class Crawler:
    def __init__(self, out: Path, max_bytes: int, max_requests: int | None, trial: bool, registry: Any):
        self.out = Path(out)
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.trial = trial
        self.registry = registry
        self.session = requests.Session()
        self.session.headers["User-Agent"] = UA
        self.last = 0.0
        self.requests = 0
        self.saved_bytes = 0
        self.fetched: list[dict[str, Any]] = []
        self.skipped: list[dict[str, Any]] = []
        self.state = json.loads((FIRST_ROUND / "state.json").read_text(encoding="utf-8"))
        self.ok_urls = {v["url"] for v in self.state["items"].values() if v.get("status") == "ok"}

        def rel(u: str) -> str:
            return u.split("/div898/handbook/", 1)[1] if "/div898/handbook/" in u else u

        targets = [
            v
            for v in self.state["items"].values()
            if v.get("status") != "ok"
            and not v.get("alternative_of")
            and not rel(v["url"]).startswith("toolaids/")
        ]
        if trial:
            targets = sorted(targets, key=lambda v: (0 if v.get("kind") in ("image", "data") else 1, v["url"]))
        self.targets = targets

    def budget_ok(self) -> bool:
        if self.max_requests is not None and self.requests >= self.max_requests:
            return False
        return True

    def get(self, url: str) -> requests.Response:
        if not self.budget_ok():
            raise Stop("request limit reached", 0)
        if self.last:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=(30, 120))
        except requests.RequestException as exc:
            self.last = time.time()
            raise Stop(f"network error: {exc}", 5)
        self.last = time.time()
        reason = throttle_reason(resp.status_code, resp.content)
        if reason:
            if self.registry is not None:
                trip(self.registry, url, reason)
            raise Stop(f"throttle: {reason}: {url}", 2)
        if resp.status_code >= 500:
            raise Stop(f"HTTP {resp.status_code}: {url}", 5)
        low = resp.text.lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            raise Stop(f"captcha: {url}", 3)
        return resp

    def save_path(self, url: str) -> Path:
        parts = urlsplit(url)
        host = parts.hostname or ""
        rel = parts.path.lstrip("/")
        if not rel or rel.endswith("/"):
            rel += "index.htm"
        return self.out / "raw" / host / rel

    def process_target(self, item: dict[str, Any]) -> None:
        url = item["url"]
        if url in self.ok_urls:
            self.skipped.append({"url": url, "reason": "already ok"})
            return
        alt = item.get("alternative_of")
        candidates = []
        if alt and alt.get("url"):
            candidates.append(alt["url"])
        base, name = url.rsplit("/", 1)
        for cand_name in (name, name.upper(), name.lower(), name.capitalize(), name.title()):
            cand = base + "/" + cand_name
            if cand not in candidates:
                candidates.append(cand)
        done = False
        for cand in candidates:
            if cand in self.ok_urls:
                self.skipped.append({"url": url, "reason": "case variant already ok"})
                done = True
                break
            if not self.budget_ok():
                raise Stop("request limit reached", 0)
            try:
                resp = self.get(cand)
            except Stop:
                raise
            if is_soft404(resp):
                continue
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if item.get("kind") in ("data", "image") and "html" in ctype:
                continue
            data = resp.content
            if not data:
                continue
            if self.saved_bytes + len(data) > self.max_bytes:
                raise Stop("max bytes reached", 4)
            path = self.save_path(cand)
            if path.exists():
                self.skipped.append({"url": url, "reason": "exists"})
                done = True
                break
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(path.name + ".part")
            part.write_bytes(data)
            os.replace(part, path)
            sha = sha256_bytes(data)
            if alt and alt.get("sha256") and alt.get("url") == cand and sha != alt["sha256"]:
                self.skipped.append({"url": url, "reason": f"sha mismatch {sha} != {alt['sha256']}"})
                path.unlink(missing_ok=True)
                continue
            self.fetched.append({"url": cand, "orig_url": url, "path": str(path), "size": len(data), "sha256": sha})
            self.saved_bytes += len(data)
            self.ok_urls.add(cand)
            done = True
            break
        if not done:
            self.skipped.append({"url": url, "reason": "not found"})

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            for item in self.targets:
                if not self.budget_ok():
                    break
                try:
                    self.process_target(item)
                except Stop as exc:
                    if exc.code in (2, 3):
                        raise
                    log.warning("stop: %s", exc)
                    out["stopped"] = str(exc)
                    out["exit"] = exc.code
                    break
            out["finished"] = len(self.skipped) + len(self.fetched) >= len(self.targets)
        except Stop as exc:
            out["stopped"] = str(exc)
            out["exit"] = exc.code
            log.error("stopped: %s", exc)
        finally:
            out["requests"] = self.requests
            out["fetched"] = len(self.fetched)
            out["skipped"] = len(self.skipped)
        return out

    def total_bytes_on_disk(self) -> int:
        base = self.out
        return sum(p.stat().st_size for p in base.rglob("*") if p.is_file() and not p.name.endswith(".part"))

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        if self.registry is None:
            from ..codehub import CodeHubSkillDep

            self.registry = CodeHubSkillDep()
        assert_open(self.registry, BASE)
        manifest_path = self.out / "resume-manifest.json"
        manifest = {
            "material_id": MATERIAL_ID,
            "at": now(),
            "root": str(self.out),
            "files": {
                f["url"]: {"path": f["path"], "size_bytes": f["size"], "sha256": f["sha256"]}
                for f in self.fetched
            },
        }
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        manifest_sha = sha256_bytes(manifest_path.read_bytes())
        fetched_targets = len({f["orig_url"] for f in self.fetched})
        remaining = len(self.targets) - fetched_targets
        items = ORIGINAL_OK + fetched_targets
        note = (
            f"NIST/SEMATECH 工程统计手册：续采 {len(self.fetched)} 个文件；"
            f"原 {ORIGINAL_OK} + 新 {fetched_targets} = {items}；剩余 {remaining} 个未取（多为官方缺失页面）"
        )
        status = "downloaded" if remaining == 0 and not self.skipped else "partial"
        rec = {
            "device_id": self.registry.device_id,
            "device_name": self.registry.device_name,
            "availability": "windows_local",
            "status": status,
            "path": str(self.out),
            "size_bytes": self.total_bytes_on_disk(),
            "manifest_path": str(manifest_path),
            "manifest_sha256": manifest_sha,
            "source_url": BASE,
            "finished_at": now(),
            "scope": {"items": items, "total": ORIGINAL_TOTAL, "note": note[:2000], "page_limit": ORIGINAL_TOTAL},
        }
        return register_and_verify(self.registry, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sd_72e0afd56e6e")
    ap.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    ap.add_argument("--max-requests", type=int, default=None)
    ap.add_argument("--out", type=Path, default=FIRST_ROUND)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = bool(trial_n and trial_dir)

    out = Path(trial_dir) if trial else args.out
    max_requests = int(trial_n) if trial else args.max_requests
    max_bytes = args.max_bytes

    registry = None
    if not trial:
        try:
            from ..codehub import CodeHubSkillDep

            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"error": f"CodeHub init failed: {type(exc).__name__}: {exc}"}, ensure_ascii=False))
            return 1
        try:
            assert_open(registry, BASE)
        except SiteBlocked as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 2

    crawler = Crawler(out, max_bytes, max_requests, trial, registry)
    out_result = crawler.run()
    print(json.dumps({k: out_result.get(k) for k in ("status", "total", "blocked_at", "blocked_reason", "error", "site_block", "requests", "fetched", "skipped", "finished", "stopped", "exit")}, ensure_ascii=False), flush=True)

    if trial:
        ok = bool(crawler.fetched) and (out_result.get("exit") not in (2, 3))
        return 0 if ok else 1
    if out_result.get("exit") in (2, 3):
        print(json.dumps({"error": out_result.get("stopped")}, ensure_ascii=False))
        return out_result.get("exit", 1)
    reg = crawler.register(out_result)
    print(json.dumps({"registered": reg.get("registered"), "error": reg.get("register_error")}, ensure_ascii=False), flush=True)
    return 0 if reg.get("registered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
PYEOF