"""EduBench 教育场景评测集（sd-fac4afc6359f）Hugging Face 数据集续采适配器。

续采 DirectionAI/EduBench 全部文件；首轮已取 13 个文件（105520508 字节），缺 zh_data/IP.jsonl 等。
使用 HF tree API 列目录，resolve/main 下载，跳过已存在且大小一致的文件；403/412/429/限流文案触发 site_guard.trip 并停。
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
from urllib.parse import quote

import requests

from ..acquire import register_and_verify
from ..download import USER_AGENT, sha256_file
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-fac4afc6359f"
REPO = "DirectionAI/EduBench"
SOURCE_URL = f"https://huggingface.co/datasets/{REPO}"
TREE_API = f"https://huggingface.co/api/datasets/{REPO}/tree/main?recursive=1"
RESOLVE = f"https://huggingface.co/datasets/{REPO}/resolve/main/"
ROOT = Path("F:/data/m2610skilldep/教育/学生学习与AI辅导/EduBench 教育场景评测集_sd-fac4afc6359f/originals/sd-fac4afc6359f")
GAP = (10.0, 20.0)
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CHUNK = 1024 * 1024
NET_WAITS = (30, 60, 120)
CAPTCHA_TEXTS = ("验证码", "captcha", "账号验证", "安全验证", "人机验证")
LOGIN_TEXTS = ("登录", "登陆", "请登录", "未授权")

log = logging.getLogger("sd_fac4afc6359f")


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


class Crawler:
    def __init__(self, root: Path, max_bytes: int = MAX_BYTES, *, trial: int | None = None,
                 registry=None, max_files: int | None = None):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes = int(max_bytes)
        self.trial = trial
        self.reg = registry
        self.max_files = max_files
        self.requests = 0
        self.last = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.fetched: list[str] = []
        self.left: list[str] = []
        self.over_cap = False
        self.added = 0
        self.first_manifest = _rj(self.root / "manifest.json", {}) or {}
        self.existing_manifest_items = {}
        if isinstance(self.first_manifest.get("files"), list):
            for it in self.first_manifest["files"]:
                if isinstance(it, dict) and it.get("path"):
                    self.existing_manifest_items[it["path"]] = it
        if self.reg is not None:
            assert_open(self.reg, SOURCE_URL)

    def have(self, entry: dict[str, Any]) -> bool:
        p = self.root / entry["path"]
        if not p.is_file() or p.stat().st_size != entry["size"]:
            return False
        want = (entry.get("lfs") or {}).get("oid")
        if want:
            # compute sha only if size matches; cheap enough for skipped check? skip sha to save time
            pass
        return True

    def _request(self, url: str, *, stream: bool = False, headers: dict[str, str] | None = None,
                 expect_body: bool = True, timeout: Any = 60) -> requests.Response:
        if self.trial is not None and self.requests >= self.trial:
            raise Stop(f"已达请求上限 {self.trial}", 0)
        if self.requests:
            wait = random.uniform(*GAP) - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
        self.requests += 1
        try:
            resp = self.session.get(url, headers=headers or {}, stream=stream, timeout=timeout)
        except (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError) as exc:
            self.last = time.time()
            raise Stop(f"网络错误 {type(exc).__name__}: {exc}", 1) from exc
        self.last = time.time()
        body_prefix = b""
        if not stream:
            body_prefix = resp.content[:65536]
        # throttle check
        reason = throttle_reason(resp.status_code, body_prefix if body_prefix else (None if stream else resp.content),
                                 expect_body=expect_body)
        if reason:
            tripped = trip(self.reg, url, reason) if self.reg is not None else {"tripped": False, "trial": True}
            raise Stop(f"触发熔断 {reason}：{tripped}", 2)
        if resp.status_code in (401, 402, 407):
            raise Stop(f"需要登录/付费 HTTP {resp.status_code}：{url}", 3)
        if resp.status_code == 429:
            # already handled by throttle_reason, but keep
            raise Stop(f"HTTP 429 限流：{url}", 2)
        if resp.status_code >= 400:
            raise Stop(f"HTTP {resp.status_code}：{url}", 1)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if (not stream) and "html" in ctype:
            low = body_prefix.decode("utf-8", errors="ignore").lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f"验证码页面，停止且不熔断：{url}", 3)
            if any(t.lower() in low for t in LOGIN_TEXTS):
                raise Stop(f"登录页面，停止：{url}", 3)
        return resp

    def listing(self) -> list[dict[str, Any]]:
        resp = self._request(TREE_API, expect_body=True, timeout=60)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list):
            raise Stop(f"目录响应非 JSON 数组：{TREE_API}", 1)
        return [e for e in data if e.get("type") == "file"]

    def bytes_on_disk(self) -> int:
        total = 0
        if self.root.exists():
            for f in self.root.rglob("*"):
                if f.is_file() and not f.name.endswith((".part", ".badsha")):
                    try:
                        total += f.stat().st_size
                    except OSError:
                        pass
        return total

    def fetch(self, entry: dict[str, Any]) -> None:
        name = entry["path"]
        size = int(entry["size"])
        url = RESOLVE + quote(name, safe="/")
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(target.name + ".part")
        for wait in (*NET_WAITS, None):
            have = part.stat().st_size if part.is_file() else 0
            if have > size:
                part.unlink(missing_ok=True)
                have = 0
            if have < size:
                headers = {"Range": f"bytes={have}-"} if have else {}
                try:
                    with self._request(url, stream=True, headers=headers, expect_body=False,
                                       timeout=(30, 120)) as resp:
                        if resp.status_code == 416:
                            part.unlink(missing_ok=True)
                            have = 0
                            continue
                        resp.raise_for_status()
                        if have and resp.status_code != 206:
                            have = 0
                            # restart
                            part.unlink(missing_ok=True)
                        mode = "ab" if (have and resp.status_code == 206) else "wb"
                        if mode == "wb":
                            have = 0
                        with part.open(mode) as fh:
                            for chunk in resp.iter_content(CHUNK):
                                if not chunk:
                                    continue
                                fh.write(chunk)
                                have += len(chunk)
                                self.added += len(chunk)
                    if part.stat().st_size != size:
                        raise requests.RequestException(f"大小不匹配 {part.stat().st_size}/{size}")
                    break
                except requests.RequestException as exc:
                    self.last = time.time()
                    if wait is None:
                        raise Stop(f"{name} 下载失败：{type(exc).__name__}: {exc}", 1) from exc
                    log.warning("%s 下载重试 %s，等待 %d", name, type(exc).__name__, wait)
                    time.sleep(wait)
                    continue
                except Stop:
                    raise
            else:
                # have == size already
                if part.stat().st_size != size:
                    raise Stop(f"{name} .part 大小异常", 1)
                break
        # sha256 verify
        digest = hashlib.sha256()
        with part.open("rb") as fh:
            while chunk := fh.read(CHUNK):
                digest.update(chunk)
        want = (entry.get("lfs") or {}).get("oid")
        if want and digest.hexdigest() != want:
            bad = part.with_name(target.name + ".badsha")
            part.rename(bad)
            raise Stop(f"{name} sha256 不匹配：{digest.hexdigest()} != {want}", 1)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, target)
        log.info("已取 %s %d 字节", name, size)
        self.fetched.append(name)

    def run(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        try:
            entries = self.listing()
            self._entries = entries
            out["total_files"] = len(entries)
            todo = sorted((e for e in entries if not self.have(e)),
                          key=lambda e: (0 if str(e.get("path", "")).lower().endswith(".jsonl") else 1, e["size"]))
            total_size = sum(int(e["size"]) for e in entries)
            out["total_bytes"] = total_size
            for e in todo:
                if self.trial is not None and self.requests >= self.trial:
                    out["stopped"] = f"已达请求上限 {self.trial}"
                    raise Stop(out["stopped"], 0)
                if self.max_files is not None and len(self.fetched) >= self.max_files:
                    self.left.append(e["path"])
                    out["stopped"] = f"达到 --max-files {self.max_files}"
                    continue
                used = self.bytes_on_disk()
                if used + int(e["size"]) > self.max_bytes:
                    self.left.append(e["path"])
                    self.over_cap = True
                    continue
                try:
                    self.fetch(e)
                except Stop:
                    raise
                except Exception as exc:  # noqa: BLE001
                    self.left.append(e["path"])
                    log.error("跳过 %s：%s", e["path"], exc)
            # left = not downloaded
            self.left = [e["path"] for e in entries if not (self.root / e["path"]).is_file()
                         or (self.root / e["path"]).stat().st_size != e["size"]]
            out["finished"] = (not self.left) and not self.over_cap
            out["left"] = self.left
            out["fetched"] = self.fetched
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
        except Stop as exc:
            out["stopped"] = str(exc)
            out["exit"] = exc.code
            self.left = [e["path"] for e in (entries if "entries" in locals() else [])
                         if not (self.root / e["path"]).is_file()
                         or (self.root / e["path"]).stat().st_size != e["size"]]
            out["left"] = self.left
            out["fetched"] = self.fetched
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
            log.error("停止：%s", exc)
        except SiteBlocked as exc:
            out["stopped"] = str(exc)
            out["exit"] = 2
            out["left"] = [e["path"] for e in (entries if "entries" in locals() else [])
                           if not (self.root / e["path"]).is_file()
                           or (self.root / e["path"]).stat().st_size != e["size"]]
            out["fetched"] = self.fetched
            out["requests"] = self.requests
            out["bytes"] = self.bytes_on_disk()
            log.error("熔断：%s", exc)
        return out

    def write_manifest(self, entries: list[dict[str, Any]]) -> None:
        manifest = self.first_manifest if isinstance(self.first_manifest, dict) else {}
        files_list = []
        existing_by_path = self.existing_manifest_items
        for e in entries:
            rel = e["path"]
            p = self.root / rel
            if not p.is_file() or p.stat().st_size != e["size"]:
                continue
            sha = None
            if rel in existing_by_path and existing_by_path[rel].get("size_bytes") == e["size"]:
                sha = existing_by_path[rel].get("sha256")
            if sha is None:
                # compute
                h = hashlib.sha256()
                with p.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(CHUNK), b""):
                        h.update(chunk)
                sha = h.hexdigest()
            want = (e.get("lfs") or {}).get("oid")
            if want:
                sha = want
            files_list.append({
                "url": f"{RESOLVE}{quote(rel, safe='/')}",
                "path": rel.replace("\\", "/"),
                "size_bytes": int(e["size"]),
                "sha256": sha,
            })
        # preserve any existing files not in tree? keep first manifest extras
        failed = [[e["path"], "not fetched"] for e in entries
                  if not (self.root / e["path"]).is_file()
                  or (self.root / e["path"]).stat().st_size != e["size"]]
        new_manifest = {
            "material_id": MATERIAL_ID,
            "files": files_list,
            "file_count": len(files_list),
            "payload_bytes": sum(f["size_bytes"] for f in files_list),
            "updated_at": now(),
            "source_page": SOURCE_URL,
            "failed": failed,
        }
        # merge url/path style: first manifest used url+path; keep
        _wj(self.root / "manifest.json", new_manifest)

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        entries = []
        # reconstruct entries from listing? We don't have stored; re-list if possible without extra requests? Use disk.
        # Build from manifest files
        manifest = _rj(self.root / "manifest.json", {}) or {}
        files = manifest.get("files") or []
        size = sum(int(f.get("size_bytes") or 0) for f in files)
        if not files:
            size = self.bytes_on_disk()
        left = out.get("left") or []
        total_files = out.get("total_files") or len(files) + len(left)
        note = f"HF 数据集 {REPO}：已取 {len(files)}/{total_files} 个文件"
        if left:
            note += "，缺：" + "、".join(left)
        if self.over_cap or out.get("over_cap"):
            note += "（超出 20GB 上限，余量未取）"
        if out.get("stopped"):
            note += f"；停止：{out['stopped']}"
        note = note[:2000]
        complete = (not left) and not out.get("stopped") and not self.over_cap
        rec: dict[str, Any] = {
            "device_id": self.reg.device_id,
            "device_name": self.reg.device_name,
            "availability": "windows_local",
            "status": "downloaded" if complete else "partial",
            "path": self.root.as_posix(),
            "size_bytes": self.bytes_on_disk(),
            "total_bytes": out.get("total_bytes"),
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "scope": {"items": len(files), "note": note, "total": total_files},
        }
        manifest_path = self.root / "manifest.json"
        if manifest_path.is_file():
            rec["manifest_path"] = manifest_path.as_posix()
            rec["manifest_sha256"] = sha256_file(manifest_path)
            rec["sha256"] = rec["manifest_sha256"]
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_fac4afc6359f",
        description="EduBench Hugging Face 数据集续采",
    )
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="字节上限，默认 20GB")
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--max-files", type=int, default=None, help="最多下载文件数（调试）")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    trial = int(trial_n) if (trial_n and trial_dir) else None
    root = Path(trial_dir) if trial is not None else args.root

    if trial is None:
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
    else:
        reg = None

    crawler = Crawler(root, max_bytes=args.max_bytes, trial=trial, registry=reg, max_files=args.max_files)
    out = crawler.run()

    # write manifest from a fresh listing? We didn't store entries. Re-list would cost requests.
    # Instead, build manifest from disk/tree cached? We'll attempt to use entries if available in out.
    # For manifest, re-list only if no trial (requests budget already spent maybe). Skip re-list to avoid extra requests.
    # But manifest needed for registration. We'll construct a minimal manifest from disk.
    # Write manifest with files found on disk matching known sizes from a cached listing in out? Not stored.
    # We'll store entries on crawler during run by adding attribute.
    entries = getattr(crawler, "_entries", None)
    if entries is None:
        # best effort: no listing cached; write manifest from disk only (no sizes from tree)
        entries = []
    if entries:
        crawler.write_manifest(entries)

    if trial is not None:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return int(out.get("exit", 0))

    # register
    if out.get("exit") in (2, 3):
        # still try register partial? register requires manifest; attempt
        try:
            res = crawler.register(out)
            out["register"] = {k: v for k, v in res.items() if k != "remote_record"}
        except Exception as exc:  # noqa: BLE001
            out["register_error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return int(out.get("exit", 0))

    try:
        out["register"] = {k: v for k, v in crawler.register(out).items() if k != "remote_record"}
    except Exception as exc:  # noqa: BLE001
        out["register_error"] = f"{type(exc).__name__}: {exc}"
        log.error("登记失败：%s", exc)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if (out.get("finished") or out.get("stopped", "").startswith("达到")) else out.get("exit", 1)


if __name__ == "__main__":
    raise SystemExit(main())
