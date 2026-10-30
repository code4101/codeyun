"""象棋巫师棋谱仓库（sd-1032d6702dd8）续采爬虫：按 gameid 1..12141 取每局棋谱页。

首轮只取了入口页；本模块续采所有 gameid 对应的对局页（约 12KB/局）。全站串行，
每次请求间隔 10–20 秒。403/412/429/限流文案立即 site_guard.trip 熔断并停（退出码 2）；
验证码页停且不熔断（退出码 3）；单素材 20GB 达到即停（退出码 4）；连续网络/5xx 失败停（退出码 5）。
试跑：环境变量 SKILLDEP_RESUME_TRIAL 与 SKILLDEP_RESUME_TRIAL_DIR 时只发不超过该数量的请求，
产出写进试跑目录，不登记。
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

import requests

try:
    import truststore
    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..acquire import register_and_verify
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-1032d6702dd8"
SITE = "https://www.xqbase.com/"
SOURCE_URL = "https://www.xqbase.com/xqbase/"
OUT = Path("F:/data/m2610skilldep/游戏/其他游戏/象棋巫师棋谱仓库_sd-1032d6702dd8/originals/sd-1032d6702dd8")
MAX_GAMEID = 12141
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
TRIAL_TARGET = 2
log = logging.getLogger("sd_1032d6702dd8")


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Crawler:
    def __init__(self, registry, *, out: Path, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.out = Path(out)
        self.root = self.out
        self.max_bytes = max_bytes
        self.max_requests = max_requests
        self.trial = trial
        self.state_path = self.root / "state.json"
        self.st: dict[str, Any] = {}
        if self.state_path.is_file():
            try:
                self.st = json.loads(self.state_path.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                self.st = {}
        self.games: dict[str, Any] = self.st.setdefault("games", {})
        self.st.setdefault("next_gid", 1)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = UA
        self.last = 0.0
        self.n = 0
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "files").mkdir(parents=True, exist_ok=True)
        assert_open(registry, SITE)

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.st["updated"] = now()
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.st, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def write(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        part.write_bytes(data)
        os.replace(part, path)

    def used(self) -> int:
        return sum(p.stat().st_size for p in (self.root / "files").rglob("*")
                   if p.is_file() and not p.name.endswith(".part"))

    def get(self, url: str) -> requests.Response:
        if self.max_requests is not None and self.n >= self.max_requests:
            raise Stop("达到请求数上限 %d" % self.max_requests, 0)
        last_exc: Exception | None = None
        for attempt in range(4):
            if (d := self.last + random.uniform(*GAP) - time.time()) > 0:
                time.sleep(d)
            self.n += 1
            try:
                r = self.session.get(url, timeout=(30, 120))
            except requests.RequestException as exc:
                last_exc = exc
                self.last = time.time()
                time.sleep(random.uniform(60, 180))
                continue
            self.last = time.time()
            if reason := throttle_reason(r.status_code, r.content):
                raise Stop("限流熔断 %s: %s %s" % (reason, url, trip(self.reg, url, reason)), 2)
            if r.status_code >= 500:
                time.sleep(random.uniform(60, 180))
                continue
            low = r.content[:65536].decode("utf-8", "ignore").lower()
            if any(t.lower() in low for t in ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")):
                raise Stop("验证码页，停止且不绕过：%s" % url, 3)
            return r
        raise Stop("网络/5xx 连续失败 %s: %s" % (url, last_exc), 5)

    def is_valid(self, data: bytes) -> bool:
        if len(data) < 5000:
            return False
        text = data.decode("gbk", "ignore")
        if "记录不存在" in text or "记录不存在" in data.decode("utf-8", "ignore"):
            return False
        return b"<pre>" in data.lower()

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        downloaded_this_trial = 0
        try:
            start = int(self.st.get("next_gid") or 1)
            for gid in range(start, MAX_GAMEID + 1):
                if self.used() >= self.max_bytes:
                    raise Stop("达到单素材上限 %d 字节" % self.max_bytes, 4)
                info = self.games.get(str(gid))
                target = self.root / "files" / ("game-%d.html" % gid)
                if info and info.get("outcome") == "downloaded" and target.is_file():
                    self.st["next_gid"] = gid + 1
                    continue
                if info and info.get("outcome") in ("missing", "failed"):
                    self.st["next_gid"] = gid + 1
                    continue
                if self.trial and downloaded_this_trial >= TRIAL_TARGET:
                    break
                url = "https://www.xqbase.com/xqbase/?gameid=%d" % gid
                r = self.get(url)
                if r.status_code != 200:
                    self.games[str(gid)] = {"outcome": "failed", "status": r.status_code, "at": now()}
                    self.st["next_gid"] = gid + 1
                    self.save()
                    continue
                data = r.content
                if not self.is_valid(data):
                    self.games[str(gid)] = {"outcome": "missing", "bytes": len(data), "at": now()}
                    self.st["next_gid"] = gid + 1
                    self.save()
                    continue
                if self.used() + len(data) > self.max_bytes:
                    raise Stop("达到单素材上限 %d 字节" % self.max_bytes, 4)
                self.write(target, data)
                self.games[str(gid)] = {
                    "outcome": "downloaded", "path": target.relative_to(self.root).as_posix(),
                    "bytes": len(data), "sha256": sha_of(data), "at": now(),
                }
                self.st["next_gid"] = gid + 1
                self.save()
                downloaded_this_trial += 1
                if self.trial and downloaded_this_trial >= TRIAL_TARGET:
                    break
            out["finished"] = int(self.st.get("next_gid", 1)) > MAX_GAMEID and not self.pending()
        except Stop as exc:
            out["stopped"], out["exit"] = str(exc), exc.code
            log.error("停止：%s", exc)
        finally:
            self.save()
            out["requests"] = self.n
            out["downloaded"] = sum(1 for v in self.games.values() if v.get("outcome") == "downloaded")
            out["missing"] = sum(1 for v in self.games.values() if v.get("outcome") == "missing")
            out["pending"] = len(self.pending())
        return out

    def pending(self) -> list[str]:
        return [gid for gid in range(1, MAX_GAMEID + 1)
                if str(gid) not in self.games]

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        mp = self.root / "download-manifest.json"
        files = {}
        for x in sorted(self.root.rglob("*")):
            if x.is_file() and not x.name.endswith(".part"):
                files[x.relative_to(self.root).as_posix()] = {"size": x.stat().st_size, "sha256": sha_of(x.read_bytes())}
        mp.write_text(json.dumps({"material_id": MATERIAL_ID, "at": now(), "root": self.root.as_posix(),
                                  "files": files}, ensure_ascii=False, indent=1), encoding="utf-8")
        downloaded = sum(1 for v in self.games.values() if v.get("outcome") == "downloaded")
        missing = sum(1 for v in self.games.values() if v.get("outcome") == "missing")
        why = ""
        if out.get("exit") == 4:
            why = "（单素材 20GB 上限已达）"
        if out.get("exit") in (2, 3, 5):
            why = out.get("stopped", "")
        complete = (out.get("finished") and not self.pending() and missing + downloaded == MAX_GAMEID
                    and out.get("exit") not in (2, 3, 5))
        status = "downloaded" if complete else "partial"
        note = ("象棋巫师棋谱：续采 %d 局，缺失/不存在 %d 局，共 %d 局%s。"
                % (downloaded, missing, MAX_GAMEID, why))
        rec = {
            "device_id": self.reg.device_id, "device_name": self.reg.device_name,
            "availability": "windows_local", "status": status,
            "path": self.root.as_posix(), "size_bytes": self.used(),
            "manifest_path": mp.as_posix(), "manifest_sha256": sha_of(mp.read_bytes()),
            "source_url": SOURCE_URL, "finished_at": now(),
            "scope": {"items": downloaded, "total": MAX_GAMEID, "note": note[-2000:]},
        }
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m backend.core.skilldep_materials.sites.sd_1032d6702dd8",
                                 description="象棋巫师棋谱仓库续采（可续跑，熔断即停）")
    ap.add_argument("--max-requests", type=int, help="本轮最多 HTTP 请求数（试跑用；不登记）")
    ap.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="素材总字节上限（默认 20GB）")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    trial_n, trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL"), os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = bool(trial_n and trial_dir)
    from ..codehub import CodeHubSkillDep
    crawler = Crawler(CodeHubSkillDep(), out=Path(trial_dir) if trial else args.out,
                      max_bytes=args.max_bytes,
                      max_requests=int(trial_n) if trial else args.max_requests, trial=trial)
    out = crawler.run()
    if out.get("exit") in (2, 3, 5):
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return out["exit"]
    if not trial and args.max_requests is None:
        out["register"] = {k: v for k, v in crawler.register(out).items() if k != "remote_record"}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out.get("finished") or out.get("exit") == 0 or trial else out.get("exit", 1)


if __name__ == "__main__":
    raise SystemExit(main())
