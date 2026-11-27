"""共享 UI 发布验收：核验两个宿主的灵网源码指纹与布局契约一致。

两边构建发布后运行；漏发、旧构建及未提交源码差异都由实际指纹识别。
"""
from __future__ import annotations

import argparse
import json
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def shared_contract(version: dict) -> dict:
    """Compare the UI and dependencies present in both hosts."""
    runtime = dict(version["runtime_dependencies"])
    runtime.pop("x-markdown-vue", None)
    runtime.pop("element-plus", None)
    return {
        "schema_version": version["schema_version"],
        "source_sha256": version["source_sha256"],
        "ui_contract": version["ui_contract"],
        "prompt_rail": version["prompt_rail"],
        "conversation_max_width": version["conversation_max_width"],
        "runtime_dependencies": runtime,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", action="append", help="宿主 origin，默认核验两个公网入口")
    args = parser.parse_args()
    versions = {}
    for origin in args.url or ["https://code4101.com", "https://data.code4101.com"]:
        request = Request(origin.rstrip("/") + "/lingnet-version.json", headers={"Cache-Control": "no-cache"})
        for attempt in range(3):
            try:
                with urlopen(request, timeout=30) as response:
                    version = json.load(response)
                break
            except URLError as error:
                if attempt == 2:
                    raise SystemExit(f"{origin}: 读取版本凭据失败：{error}") from error
                time.sleep(0.5)
        if version.get("schema_version") != 1 or len(version.get("source_sha256", "")) != 64:
            raise SystemExit(f"{origin}: 缺少有效灵网 UI 构建凭据")
        versions[origin] = version
    same = len({json.dumps(shared_contract(v), sort_keys=True) for v in versions.values()}) == 1
    print(json.dumps({"aligned": same, "hosts": versions}, ensure_ascii=False, indent=2))
    if not same:
        raise SystemExit("灵网 UI 发布版本不一致，不能作为对齐完成交付")


if __name__ == "__main__":
    main()
