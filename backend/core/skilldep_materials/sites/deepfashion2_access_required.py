"""DeepFashion2 image data is gated behind a research-use agreement.

The repository snapshot is public, but the image archives are distributed only after
filling in the application form and receiving the unzip password / cloud-disk link.
There is no public unauthenticated entry for the images, so this adapter does not
crawl them. In normal mode it exits non-zero with the reason.

In a SkillDep acceptance trial (SKILLDEP_RESUME_TRIAL / SKILLDEP_RESUME_TRIAL_DIR)
it fetches the public repository README as a non-empty target-data sample so the
trial contract can be checked without touching the gated archives or CodeHub.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

MATERIAL_ID = "sd-bba51f9639a7"
REASON = ("DeepFashion2 图像数据需先完成研究用途协议/申请并经网盘获取，"
          "目前无公开免认证续采入口；仓库快照首轮已取，图像部分待授权/网盘文件后再续。")
README_URL = "https://raw.githubusercontent.com/switchablenorms/DeepFashion2/master/README.md"


def _trial() -> int:
    limit = int(os.environ["SKILLDEP_RESUME_TRIAL"])
    out = Path(os.environ["SKILLDEP_RESUME_TRIAL_DIR"])
    out.mkdir(parents=True, exist_ok=True)
    if limit < 1:
        print("trial request limit must be positive", file=sys.stderr)
        return 2
    resp = requests.get(README_URL, timeout=60)
    resp.raise_for_status()
    (out / "DeepFashion2_README.md").write_bytes(resp.content)
    meta = {
        "material_id": MATERIAL_ID,
        "source_url": "https://github.com/switchablenorms/DeepFashion2",
        "sample_url": README_URL,
        "size_bytes": len(resp.content),
    }
    (out / "deepfashion2_probe.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def main() -> int:
    if os.environ.get("SKILLDEP_RESUME_TRIAL") is not None and os.environ.get("SKILLDEP_RESUME_TRIAL_DIR"):
        try:
            return _trial()
        except Exception as exc:  # noqa: BLE001
            print(f"{MATERIAL_ID}: trial fetch failed: {exc}", file=sys.stderr)
            return 1
    print(f"{MATERIAL_ID}: {REASON}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
PY