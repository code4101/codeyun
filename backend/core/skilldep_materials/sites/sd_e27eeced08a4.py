"""深圳市住建局造价信息查询系统 建设工程价格信息（sd-e27eeced08a4）续采适配器。

首轮只取了入口页；本适配器按站点公开 JSON 接口续采全部期数的价格明细：

* ``POST /szzjxx/priceinfo/pc/yearinfo`` 取年份；
* ``POST /szzjxx/priceinfo/pc/currentyear`` 取该年的期数；
* ``POST /szzjxx/priceinfo/pc/all`` 按期数分页取价格明细。

每期落盘一个 JSON（期数元数据 + 全部价格行），已通过校验的期数文件直接跳过，
不重下。请求串行，间隔沿用 10–20 秒。403/412/429/限流文案用 ``site_guard.trip``
熔断并以退出码 2 停止；登录/付费/验证码以退出码 3 停止；达到单素材 20GB 上限
以退出码 4 停止；网络/5xx 重试后仍失败以退出码 5 停止。结束时用
``register_and_verify`` 登记 ``downloaded`` 或 ``partial`` + ``scope.note`` 并读回。

试跑（环境变量 ``SKILLDEP_RESUME_TRIAL`` 与 ``SKILLDEP_RESUME_TRIAL_DIR``）只写
试跑目录、不登记 CodeHub，且不发超过上限的请求。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import random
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
from ..download import sha256_file
from ..progress import ProgressReporter
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = "sd-e27eeced08a4"
BASE = "https://zjj.sz.gov.cn"
SOURCE_URL = "https://zjj.sz.gov.cn/szzjxx/web/pc/index"
API = BASE + "/szzjxx/priceinfo/pc"
OUT = Path("F:/data/m2610skilldep/设计/跨二级通用/深圳建设工程价格信息（深圳市住建局造价信息查询系统）"
           "_sd-e27eeced08a4/originals/sd-e27eeced08a4")
GAP = (10.0, 20.0)
RETRY_WAIT = (60.0, 180.0)
MAX_RETRIES = 2
PAGE_ROWS = 5000
TRIAL_MAX_REQUESTS = 4
GB = 1024 ** 3
MAX_BYTES = 20 * GB
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
LOGIN_TEXTS = ("请登录", "登录", "订阅", "购买", "付费", "会员", "注册", "授权")
CAPTCHA_TEXTS = ("验证码", "captcha", "人机验证", "安全验证", "滑动验证")
SPECIAL_TEXTS = ("访问过于频繁", "请求过于频繁", "系统繁忙", "限制访问")
log = logging.getLogger("sd_e27eeced08a4")


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


class Transient(RuntimeError):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _wj(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _rj(path: Path, default: Any = None) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


class Crawler:
    def __init__(self, registry, *, out: Path, max_bytes: int = MAX_BYTES,
                 max_requests: int | None = None, trial: bool = False):
        self.reg = registry
        self.out = Path(out)
        self.files = self.out if trial else self.out / "files"
        self.periods_dir = self.files / "periods"
        self.index_dir = self.files / "index"
        self.state_path = self.out / "state.json"
        self.manifest_path = self.out / "manifest.json"
        self.max_bytes = int(max_bytes)
        self.max_requests = max_requests
        self.trial = trial
        self.n = 0
        self.reporter: ProgressReporter | None = None
        self.st: dict[str, Any] = _rj(self.state_path, {}) or {}
        self.st.setdefault("material_id", MATERIAL_ID)
        self.st.setdefault("periods", {})
        self.st.setdefault("years_map", {})
        self.st.setdefault("year_list", [])
        self.st.setdefault("skipped", [])
        self.manifest: dict[str, Any] = _rj(self.manifest_path, {}) or {}
        self.manifest.setdefault("material_id", MATERIAL_ID)
        self.manifest.setdefault("files", {})
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": UA,
            "Referer": SOURCE_URL,
            "Origin": BASE,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/plain, */*",
        })
        self.files.mkdir(parents=True, exist_ok=True)
        self.periods_dir.mkdir(parents=True, exist_ok=True)
        self.index_dir.mkdir(parents=True, exist_ok=True)

    # -- persistence -------------------------------------------------------
    def save_state(self) -> None:
        self.st["updated_at"] = now()
        _wj(self.state_path, self.st)

    def save_manifest(self) -> None:
        files = self.manifest.get("files") or {}
        self.manifest.update(
            file_count=len(files),
            payload_bytes=sum(int(e.get("size_bytes") or 0) for e in files.values()),
            updated_at=now(),
        )
        _wj(self.manifest_path, self.manifest)

    def used_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.out.rglob("*") if p.is_file())

    # -- http --------------------------------------------------------------
    def _trip(self, reason: str, url: str) -> None:
        info: dict[str, Any] = {}
        if self.reg is not None:
            info = trip(self.reg, url, reason)
        raise Stop(f"站点限流熔断 {reason}：{url} {info}", 2)

    def _call(self, path: str, data: dict[str, Any]) -> requests.Response:
        url = API + path
        last: str = "未请求"
        for attempt in range(MAX_RETRIES + 1):
            if self.max_requests is not None and self.n >= self.max_requests:
                raise Stop(f"达到请求数上限 {self.max_requests}", 0)
            if self.n:
                wait = random.uniform(*GAP)
                log.info("等待 %.1f 秒后请求 %s", wait, path)
                time.sleep(wait)
            self.n += 1
            self.st["requests"] = self.n
            try:
                resp = self.session.post(url, data=data, timeout=(30, 120))
            except requests.RequestException as exc:
                last = f"{type(exc).__name__}: {exc}"
                if attempt < MAX_RETRIES:
                    wait = random.uniform(*RETRY_WAIT)
                    log.warning("网络失败，%.0f 秒后重试：%s", wait, last)
                    time.sleep(wait)
                    continue
                raise Stop(f"网络连续失败：{url} {last}", 5) from exc
            body = resp.content
            if reason := throttle_reason(resp.status_code, body):
                self._trip(reason, url)
            if resp.status_code in (401, 402):
                raise Stop(f"需要登录/付费（HTTP {resp.status_code}），停止：{url}", 3)
            if resp.status_code in (500, 502, 503, 504):
                last = f"HTTP {resp.status_code}"
                if attempt < MAX_RETRIES:
                    wait = random.uniform(*RETRY_WAIT)
                    log.warning("%s，%.0f 秒后重试：%s", last, wait, url)
                    time.sleep(wait)
                    continue
                raise Stop(f"HTTP {resp.status_code} 重试后仍失败：{url}", 5)
            if resp.status_code != 200:
                raise Stop(f"HTTP {resp.status_code}，停止：{url}", 5)
            return resp
        raise Stop(f"请求重试后仍失败：{url} {last}", 5)

    def _json(self, resp: requests.Response, url: str) -> Any:
        body = resp.content
        if not body.strip():
            raise Stop(f"空响应：{url}", 5)
        try:
            return json.loads(body.decode("utf-8-sig"))
        except Exception:  # noqa: BLE001
            text = body[:65536].decode("utf-8", errors="ignore")
            low = text.lower()
            if any(t.lower() in low for t in CAPTCHA_TEXTS):
                raise Stop(f"返回验证码页，停止且不绕过：{url}", 3)
            if any(t in text for t in LOGIN_TEXTS):
                raise Stop(f"返回登录/付费页面，停止：{url}", 3)
            if any(t in text for t in SPECIAL_TEXTS):
                self._trip(f"限流文案：{text[:120]}", url)
            if text.lstrip().lower().startswith(("<!doctype", "<html")):
                raise Stop(f"返回 HTML 页面而非 JSON（可能需登录或接口变更）：{url}", 3)
            raise Stop(f"响应不是合法 JSON：{url} {text[:160]!r}", 5)

    # -- endpoints ---------------------------------------------------------
    def fetch_years(self) -> list[str]:
        data = self._json(self._call("/yearinfo", {}), API + "/yearinfo")
        if not isinstance(data, list) or not data:
            raise Stop("年份列表为空或格式不符", 5)
        years = [str(x.get("yearNum")) for x in data if isinstance(x, dict) and x.get("yearNum")]
        if not years:
            raise Stop("年份列表里没有 yearNum", 5)
        _wj(self.index_dir / "yearinfo.json", data)
        self.st["year_list"] = years
        self.save_state()
        return years

    def fetch_periods(self, year: str) -> list[dict[str, Any]]:
        url = API + "/currentyear"
        data = self._json(self._call("/currentyear", {"year": year}), url)
        if not isinstance(data, list):
            raise Stop(f"{year} 年期的列表格式不符", 5)
        periods = [p for p in data if isinstance(p, dict) and p.get("id") and p.get("yearMonth")]
        periods.sort(key=lambda p: str(p.get("yearMonth")), reverse=True)
        _wj(self.index_dir / f"periods-{year}.json", data)
        self.st.setdefault("years_map", {})[str(year)] = {"periods": len(periods), "at": now()}
        self.save_state()
        return periods

    def fetch_page(self, period_id: str, page: int, rows: int) -> tuple[list[dict[str, Any]], int]:
        url = API + "/all"
        data = self._json(self._call("/all", {
            "key": "", "categoryIds": "", "periodId": period_id,
            "rows": rows, "page": page, "order": "asc", "sort": "sequencenum",
        }), url)
        if not isinstance(data, dict) or not isinstance(data.get("rows"), list) or data.get("total") is None:
            raise Stop(f"期数 {period_id} 第 {page} 页格式不符", 5)
        try:
            total = int(data["total"])
        except (TypeError, ValueError) as exc:
            raise Stop(f"期数 {period_id} total 不是整数：{data.get('total')!r}", 5) from exc
        return data["rows"], total

    # -- period files ------------------------------------------------------
    def _period_key(self, period: dict[str, Any]) -> str:
        return str(period.get("yearMonth") or period.get("id"))

    def _period_path(self, period: dict[str, Any]) -> Path:
        return self.periods_dir / f"{period.get('yearMonth')}_{period.get('id')}.json"

    def _adopt(self, key: str, period: dict[str, Any], target: Path) -> bool:
        try:
            data = _rj(target, None)
        except Exception:  # noqa: BLE001
            return False
        if not isinstance(data, dict):
            return False
        saved = data.get("period") or {}
        if str(saved.get("id")) != str(period.get("id")):
            return False
        rows = data.get("rows") or []
        total = data.get("total")
        if total is not None and len(rows) < int(total):
            return False
        self._remember(key, period, target, len(rows), total)
        return True

    def _period_done(self, key: str, period: dict[str, Any]) -> bool:
        target = self._period_path(period)
        info = (self.st.get("periods") or {}).get(key)
        if info and info.get("outcome") in ("done", "empty") and target.is_file():
            size = target.stat().st_size
            if int(info.get("size_bytes") or -1) == size and sha256_file(target) == info.get("sha256"):
                return True
        if target.is_file() and self._adopt(key, period, target):
            self.save_state()
            self.save_manifest()
            return True
        return False

    def _remember(self, key: str, period: dict[str, Any], target: Path,
                  rows: int, total: int | None) -> None:
        size = target.stat().st_size
        digest = sha256_file(target)
        rel = _rel(target, self.out)
        self.st.setdefault("periods", {})[key] = {
            "id": period.get("id"), "yearMonth": period.get("yearMonth"),
            "year": period.get("yearNum"), "periodName": period.get("periodName"),
            "outcome": "empty" if not rows and total == 0 else "done",
            "path": rel, "rows": rows, "total": total, "size_bytes": size,
            "sha256": digest, "at": now(),
        }
        source = f"{API}/all#{period.get('id')}"
        self.manifest.setdefault("files", {})[source] = {
            "path": rel, "source_url": API + "/all", "period_id": period.get("id"),
            "period_name": period.get("periodName"), "year_month": period.get("yearMonth"),
            "rows": rows, "total": total, "size_bytes": size, "sha256": digest,
            "fetched_at": now(),
        }
        self.save_state()
        self.save_manifest()

    def fetch_period(self, period: dict[str, Any], key: str) -> dict[str, Any]:
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        total: int | None = None
        page = 1
        while True:
            if self.used_bytes() >= self.max_bytes:
                raise Stop("达到单素材 20GB 上限", 4)
            page_rows, total = self.fetch_page(str(period["id"]), page, PAGE_ROWS)
            if total == 0 and not page_rows:
                break
            if not page_rows:
                break
            new = [r for r in page_rows
                   if isinstance(r, dict) and str(r.get("id") or json.dumps(r, ensure_ascii=False)) not in seen]
            for row in new:
                seen.add(str(row.get("id") or json.dumps(row, ensure_ascii=False)))
            rows.extend(new)
            if total is not None and len(rows) >= total:
                break
            if not new:
                raise Stop(f"期数 {period.get('yearMonth')} 第 {page} 页没有新增行（total={total}）", 5)
            if self.trial:
                break
            page += 1
            if page > 10000:
                raise Stop(f"期数 {period.get('yearMonth')} 页码异常", 5)
        if total is not None and len(rows) < total and not self.trial:
            raise Stop(f"期数 {period.get('yearMonth')} 只取到 {len(rows)}/{total} 行", 5)
        target = self._period_path(period)
        payload = {
            "material_id": MATERIAL_ID,
            "period": period,
            "total": total,
            "row_count": len(rows),
            "complete": bool(total is not None and len(rows) >= total) and not self.trial,
            "source_url": API + "/all",
            "fetched_at": now(),
            "rows": rows,
        }
        _wj(target, payload)
        if not self.trial:
            self._remember(key, period, target, len(rows), total)
            log.info("期数 %s：%d/%s 行，%d 字节", period.get("yearMonth"), len(rows), total,
                     target.stat().st_size)
        return payload

    # -- run ---------------------------------------------------------------
    def run(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        self.st.update(status="running", started_at=now(), pid=os.getpid(), skipped=[])
        self.st.pop("stop", None)
        self.save_state()
        try:
            if not self.trial and self.reg is not None:
                assert_open(self.reg, SOURCE_URL)
                self.reporter = ProgressReporter(
                    self.reg, MATERIAL_ID, self.out, source_url=SOURCE_URL,
                    baseline_bytes=0, announce=True)
                self.reporter.update(self.used_bytes())
            years = self.fetch_years()
            periods: list[dict[str, Any]] = []
            seen_periods: set[str] = set()
            for year in years:
                for period in self.fetch_periods(year):
                    pid = str(period.get("id"))
                    if pid in seen_periods:
                        continue
                    seen_periods.add(pid)
                    periods.append(period)
            periods.sort(key=lambda p: str(p.get("yearMonth")), reverse=True)
            keys = [self._period_key(p) for p in periods]
            self.st["period_keys"] = keys
            self.st["periods_total"] = len(periods)
            self.save_state()
            for period in periods:
                key = self._period_key(period)
                if self._period_done(key, period):
                    log.info("跳过已取期数 %s", key)
                    continue
                self.fetch_period(period, key)
                if self.reporter is not None:
                    self.reporter.update(self.used_bytes())
            self.st["status"] = "done"
        except SiteBlocked as exc:
            self.st.update(status="refused", stop={"reason": str(exc), "code": 2, "at": now()})
            result.update(exit=2, stopped=str(exc))
            log.error("站点熔断中：%s", exc)
        except Stop as exc:
            normal = exc.code == 0 and self.trial
            self.st.update(status="done" if normal else "stopped",
                           stop={"reason": str(exc), "code": exc.code, "at": now()})
            result.update(exit=exc.code, stopped=str(exc))
            log.info("停止（退出码 %d）：%s", exc.code, exc)
        except Exception as exc:  # noqa: BLE001
            self.st.update(status="failed", stop={"reason": f"{type(exc).__name__}: {exc}", "code": 1,
                                                  "at": now()})
            result.update(exit=1, stopped=str(exc))
            log.exception("运行失败：%s", exc)
        finally:
            if self.reporter is not None:
                self.reporter.close()
            self.st["requests"] = self.n
            self.st["finished_at"] = now()
            self.save_state()
            self.save_manifest()
        result.update(requests=self.n, periods_total=self.st.get("periods_total"),
                      periods_done=sum(1 for key in self.st.get("period_keys") or []
                                       if (self.st.get("periods") or {}).get(key, {}).get("outcome")
                                       in ("done", "empty")),
                      bytes_on_disk=self.used_bytes(), stop=self.st.get("stop"))
        return result

    def run_trial(self) -> dict[str, Any]:
        result: dict[str, Any] = {}
        try:
            years = self.fetch_years()
            year = str(datetime.now().year)
            if year not in years:
                year = years[0]
            periods = self.fetch_periods(year)
            if periods:
                self.fetch_period(periods[0], self._period_key(periods[0]))
            self.st["status"] = "done"
        except Stop as exc:
            self.st.update(status="done" if exc.code == 0 else "stopped",
                           stop={"reason": str(exc), "code": exc.code, "at": now()})
            result.update(exit=exc.code, stopped=str(exc))
            log.info("试跑停止（退出码 %d）：%s", exc.code, exc)
        finally:
            self.st["requests"] = self.n
            self.st["finished_at"] = now()
            self.save_state()
        files = sorted(p.relative_to(self.out).as_posix() for p in self.out.rglob("*") if p.is_file())
        result.update(requests=self.n, files=files, bytes_on_disk=self.used_bytes())
        return result

    # -- registration ------------------------------------------------------
    def _rows_total(self) -> int:
        return sum(int(v.get("rows") or 0) for v in (self.st.get("periods") or {}).values())

    def register(self, result: dict[str, Any] | None = None) -> dict[str, Any]:
        result = result or {}
        self.save_manifest()
        keys = self.st.get("period_keys") or []
        done = [k for k in keys
                if (self.st.get("periods") or {}).get(k, {}).get("outcome") in ("done", "empty")]
        missing = [k for k in keys if k not in done]
        complete = (self.st.get("status") == "done" and bool(keys) and not missing
                    and not self.st.get("skipped") and not self.st.get("stop"))
        total_bytes = int(self.manifest.get("payload_bytes") or 0)
        rows_total = self._rows_total()
        if complete:
            note = (f"深圳建设工程价格信息（公开接口价格明细）：已取 {len(done)}/{len(keys)} 期、"
                    f"{rows_total} 条，共 {total_bytes} 字节；首轮入口页保留。")
        else:
            note = (f"深圳建设工程价格信息（公开接口价格明细）：已取 {len(done)}/{len(keys)} 期、"
                    f"{rows_total} 条，共 {total_bytes} 字节；首轮入口页保留。")
            if missing:
                note += "未取期数：" + "、".join(missing[:20]) + ("等" if len(missing) > 20 else "") + "。"
            remaining = max(0, self.max_bytes - self.used_bytes())
            note += f"单素材 20GB 上限内余量约 {remaining} 字节。"
            if self.st.get("stop"):
                note += f"停止原因：{self.st['stop'].get('reason')}。"
        rec = {
            "device_id": self.reg.device_id, "device_name": self.reg.device_name,
            "status": "downloaded" if complete else "partial",
            "availability": "windows_local",
            "path": self.out.as_posix(),
            "size_bytes": total_bytes,
            "source_url": SOURCE_URL,
            "finished_at": now(),
            "manifest_path": self.manifest_path.as_posix(),
            "manifest_sha256": sha256_file(self.manifest_path),
            "scope": {"items": len(done), "note": note[:2000]},
        }
        res = register_and_verify(self.reg, MATERIAL_ID, rec)
        remote = res.get("remote_record") or {}
        res["read_back"] = {
            "status": remote.get("status"),
            "size_bytes": remote.get("size_bytes"),
            "scope_items": (remote.get("scope") or {}).get("items"),
            "scope_note": (remote.get("scope") or {}).get("note"),
        }
        log.info("登记 %s：%s", rec["status"], res.get("registered"))
        return res


def _trial_limits() -> tuple[int | None, Path | None]:
    raw_n, raw_dir = os.environ.get("SKILLDEP_RESUME_TRIAL"), os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    if not raw_n or not raw_dir:
        return None, None
    try:
        limit = max(1, int(raw_n))
    except ValueError:
        limit = 1
    return min(limit, TRIAL_MAX_REQUESTS), Path(raw_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_e27eeced08a4",
        description="深圳建设工程价格信息续采（可续跑，熔断即停）",
    )
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES, help="单素材字节上限，默认 20GB")
    parser.add_argument("--max-requests", type=int, help="本轮最多 HTTP 请求数（调试用）")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    trial_limit, trial_dir = _trial_limits()
    if trial_limit is not None and trial_dir is not None:
        trial_dir.mkdir(parents=True, exist_ok=True)
        crawler = Crawler(None, out=trial_dir, max_bytes=args.max_bytes,
                          max_requests=trial_limit, trial=True)
        out = crawler.run_trial()
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 0 if crawler.n else 1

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
    crawler = Crawler(registry, out=args.out, max_bytes=args.max_bytes, max_requests=args.max_requests)
    out = crawler.run()
    try:
        out["register"] = crawler.register(out)
    except Exception as exc:  # noqa: BLE001
        out["register_error"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1), flush=True)
    if out.get("exit") in (1, 2, 3, 4, 5):
        return out["exit"]
    return 0 if out["register"].get("registered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
