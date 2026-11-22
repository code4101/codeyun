"""Standalone diagnostics; never start a WeChat listener or send a chat message."""

import argparse
from pathlib import Path
import sys

import httpx

from .model import ModelConfig, ModelError, complete


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check-config", "test-model"])
    parser.add_argument("--config", default="config.toml", type=Path)
    args = parser.parse_args()
    try:
        config = ModelConfig.load(args.config)
        if args.action == "test-model":
            with httpx.Client(timeout=20, follow_redirects=False) as client:
                complete(config, client, [{"role": "user", "content": "Reply with OK."}])
            print("模型连接和回复正常。")
        else:
            print("模型配置格式正常，未发起网络请求。")
    except ModelError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
