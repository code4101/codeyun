"""SpreadsheetBench 完整数据 tar 续采（sd-e030749b5afa）。

下载仓库外部完整数据 tar（spreadsheetbench_912_v0.1.tar.gz），保留首轮 zip 于 originals。
单文件续采：已存在且大小/哈希匹配则跳过；403/412/429/限流文案触发 site_guard.trip 并停；
需要登录/付费/验证码则非零退出并说明；登记 downloaded 或 partial+scope.note。

``SKILLDEP_RESUME_TRIAL`` + ``SKILLDEP_RESUME_TRIAL_DIR`` 同时存在时只发不超过该数量的请求，
产出写入该目录、不写正式目录、不登记 CodeHub。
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

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

MATERIAL_ID = "sd-e030749b5afa"
ROOT = Path("F:/data/m2610skilldep/通用办公/数据处理与分析/SpreadsheetBench 真实表格操作题库_sd-e030749b5afa/originals/sd-e030749b5afa")
SOURCE_URL = "https://github.com/RUCKBReasoning/SpreadsheetBench"
FILE_URL = "https://raw.githubusercontent.com/RUCKBReasoning/SpreadsheetBench/main/data/spreadsheetbench_912_v0.1.tar.gz"
FILENAME = "spreadsheetbench_912_v0.1.tar.gz"
EXPECTED_SIZE = 95752357
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1 << 20
CAPTCHA_TEXTS = ("验证码", "captcha", "账号验证", "安全验证", "请登录", "login")
LOGIN_TEXTS = ("登录", "登陆", "注册", "会员", "付费", "购买")

log = logging.getLogger("sd_e030749b5afa")


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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
        self.manifest_path = self.root / "manifest.json"
        self.manifest = _rj(self.manifest_path, None) or {
            "material_id": MATERIAL_ID,
            "files": [],
            "file_count": 0,
            "payload_bytes": 0,
            "updated_at": now(),
            "source_page": SOURCE_URL,
            "failed": [],
            "extracted": [],
        }
        self.error: str | None = None
        if self.reg is not None:
            for url in (SOURCE_URL, FILE_URL):
                assert_open(self.reg, url)

    def bytes_on_disk(self) -> int:
        total = 0
        for e in self.manifest.get("files", []):
            p = self.root / e.get("path", "")
            if p.is_file():
                total += p.stat().st_size
        if total == 0 and self.root.exists():
            total = sum(f.stat().st_size for f in self.root.rglob("*") if f.is_file())
        return total

    def have(self) -> tuple[bool, dict[str, Any] | None]:
        for e in self.manifest.get("files", []):
            if e.get("url") != FILE_URL:
                continue
            p = self.root / e.get("path", "")
            if not p.is_file():
                continue
            if int(e.get("size_bytes") or 0) and p.stat().st_size != int(e.get("size_bytes")):
                continue
            if e.get("sha256"):
                try:
                    if sha256_file(p) != e["sha256"]:
                        continue
                except OSError:
                    continue
            return True, e
        p = self.root / "files" / FILENAME
        if p.is_file() and (not EXPECTED_SIZE or p.stat().st_size == EXPECTED_SIZE):
            return True, None
        return False, None

    def _request(self, url: str) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f"已达请求上限 {self.trial}", 0)
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, timeout=120, stream=True)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            self.last = time.time()
            raise Stop(f"网络错误 {type(exc).__name__}: {exc}", 1) from exc
        self.last = time.time()
        first = b""
        chunks = resp.iter_content(CHUNK)
        for chunk in chunks:
            first += chunk
            if len(first) >= 65536:
                break
        reason = throttle_reason(resp.status_code, first, expect_body=True)
        if reason:
            resp.close()
            tripped = trip(self.reg, url, reason) if self.reg is not None else {"tripped": False, "trial": True}
            raise Stop(f"限流熔断 {reason} {tripped}", 2)
        if resp.status_code in (401, 407):
            resp.close()
            raise Stop(f"HTTP {resp.status_code} 需要登录/付费", 3)
        if resp.status_code >= 400:
            resp.close()
            raise Stop(f"HTTP {resp.status_code}", 1)
        low = first.decode("utf-8", errors="ignore").lower()
        if any(t.lower() in low for t in CAPTCHA_TEXTS):
            resp.close()
            raise Stop("页面含验证码，停止且不绕过", 3)
        if any(t.lower() in low for t in LOGIN_TEXTS) and len(first) < 20000:
            resp.close()
            raise Stop("页面需要登录/付费，不写爬虫", 3)
        self._first = first
        self._chunks = chunks
        self._resp = resp
        return resp

    def fetch(self) -> None:
        if self.bytes_on_disk() >= self.max_bytes:
            raise Stop(f"达到上限 {self.max_bytes} 字节", 4)
        resp = self._request(FILE_URL)
        target = self.root / "files" / FILENAME
        part = target.with_name(target.name + ".part")
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        ctype = resp.headers.get("Content-Type", "")
        first = getattr(self, "_first", b"")
        chunks = getattr(self, "_chunks", None)
        try:
            with part.open("wb") as fh:
                if first:
                    fh.write(first)
                    digest.update(first)
                    size += len(first)
                if chunks is not None:
                    for chunk in chunks:
                        if not chunk:
                            continue
                        fh.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                        if size > self.max_bytes:
                            raise Stop(f"超过上限 {self.max_bytes} 字节", 4)
        except Stop:
            part.unlink(missing_ok=True)
            try:
                resp.close()
            except Exception:
                pass
            raise
        except (requests.RequestException, OSError) as exc:
            part.unlink(missing_ok=True)
            try:
                resp.close()
            except Exception:
                pass
            raise Stop(f"下载失败 {type(exc).__name__}: {exc}", 1) from exc
        finally:
            try:
                resp.close()
            except Exception:
                pass
        if size == 0:
            part.unlink(missing_ok=True)
            raise Stop("空文件", 1)
        os.replace(part, target)
        entry = {
            "url": FILE_URL,
            "final_url": getattr(resp, "url", FILE_URL),
            "path": f"files/{FILENAME}",
            "size_bytes": size,
            "sha256": digest.hexdigest(),
            "content_type": ctype,
            "fetched_at": now(),
        }
        files = [e for e in self.manifest.get("files", []) if e.get("url") != FILE_URL]
        files.append(entry)
        self.manifest["files"] = files
        self.manifest["file_count"] = len(files)
        self.manifest["payload_bytes"] = sum(int(e.get("size_bytes") or 0) for e in files)
        self.manifest["updated_at"] = now()
        _wj(self.manifest_path, self.manifest)

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            ok, _ = self.have()
            if not ok:
                self.fetch()
            ok, _ = self.have()
            if not ok:
                raise Stop("未取得文件", 1)
            out["finished"] = True
        except Stop as exc:
            out["stopped"] = str(exc)
            out["exit"] = exc.code
            self.error = str(exc)
            log.error("停止：%s", exc)
        except SiteBlocked as exc:
            out["stopped"] = str(exc)
            out["exit"] = 2
            self.error = str(exc)
            log.error("熔断：%s", exc)
        finally:
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
            out["files"] = 1 if self.have()[0] else 0
        return out

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        ok, _ = self.have()
        downloaded = 1 if ok else 0
        left = 0 if ok else 1
        size = self.bytes_on_disk()
        note = "仓库快照 zip 已于首轮保留；完整数据 tar spreadsheetbench_912_v0.1.tar.gz 已下载"
        if self.error:
            note = f"{note}；停止：{self.error}"[:1900]
        if left:
            rem = MAX_BYTES - size
            note = f"{note}；剩余 {rem} 字节未取"[:1900]
        rec = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": "downloaded" if ok else "failed" if not size else "partial",
            "path": self.root.as_posix(),
            "size_bytes": size,
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": downloaded, "note": note[:2000]},
        }
        if self.manifest_path.is_file():
            rec["manifest_path"] = self.manifest_path.as_posix()
            rec["manifest_sha256"] = sha256_file(self.manifest_path)
        if not ok and not size:
            rec["error"] = self.error or "未取得文件"
            rec.pop("scope", None)
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_e030749b5afa",
        description="SpreadsheetBench 完整数据 tar 续采",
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
        assert_open(reg, FILE_URL)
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
PY