"""各省高院量刑指导意见实施细则 31 省（sd-d0585ae441dd）续采适配器。"""
from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # noqa: BLE001
    pass

from ..listing_crawl import ListModeCrawler, load_config

MATERIAL_ID = "sd-d0585ae441dd"
CONFIG_NAME = "sd-d0585ae441dd-sentencing-guidelines"
MAX_BYTES = 20 * 1024 ** 3
log = logging.getLogger("sd_d0585ae441dd")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.core.skilldep_materials.sites.sd_d0585ae441dd",
        description="各省高院量刑指导意见实施细则 31 省续采",
    )
    parser.add_argument("--config", default=CONFIG_NAME, help="listing_crawl 配置名或路径")
    parser.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    parser.add_argument("--out", help="输出目录（覆盖配置）")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    trial_n = os.environ.get("SKILLDEP_RESUME_TRIAL")
    trial_dir = os.environ.get("SKILLDEP_RESUME_TRIAL_DIR")
    is_trial = bool(trial_n and trial_dir)

    cfg = load_config(args.config)
    if args.out:
        cfg["out_dir"] = args.out
    if args.max_bytes:
        cfg["max_bytes"] = min(int(cfg.get("max_bytes") or args.max_bytes), args.max_bytes)
    if is_trial:
        cfg["out_dir"] = trial_dir
        limit = int(trial_n)
        cap = 2 if limit >= 2 else 1
        items = [x for x in (cfg.get("list") or []) if (x.get("url") or "").strip()]
        preferred = [x for x in items if "zmk99.cn" in (x.get("url") or "")]
        pool = preferred if preferred else items
        cfg["list"] = pool[:cap]
        cfg["max_items"] = cap
        cfg["max_pages"] = 1
        cfg["max_bytes"] = min(int(cfg.get("max_bytes") or MAX_BYTES), args.max_bytes or MAX_BYTES)

    registry = None
    if not is_trial:
        from ..codehub import CodeHubSkillDep
        from ..site_guard import SiteBlocked, assert_open

        try:
            registry = CodeHubSkillDep()
        except Exception as exc:  # noqa: BLE001
            print(json.dumps({"error": f"CodeHub 初始化失败：{type(exc).__name__}: {exc}"}, ensure_ascii=False))
            return 1
        try:
            assert_open(registry, cfg.get("source_url") or cfg.get("list_url"))
        except SiteBlocked as exc:
            print(json.dumps({"error": str(exc)}, ensure_ascii=False))
            return 2

    crawler = ListModeCrawler(cfg, registry=registry, log=lambda m: print(f"{_now()} {m}", flush=True))
    state = crawler.run()
    print(json.dumps({k: state.get(k) for k in ("status", "total", "blocked_at", "blocked_reason", "error", "site_block")}, ensure_ascii=False), flush=True)

    if registry is not None and state.get("status") != "refused":
        res = crawler.register()
        print(json.dumps({"registered": res.get("registered"), "error": res.get("register_error")}, ensure_ascii=False), flush=True)

    if is_trial:
        ok = state.get("status") in ("done", "blocked") and bool(crawler.manifest.get("files"))
        return 0 if ok else 1
    return 0 if state.get("status") in ("done", "blocked", "refused") else 1


if __name__ == "__main__":
    raise SystemExit(main())
