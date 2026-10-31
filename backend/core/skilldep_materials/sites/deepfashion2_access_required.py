"""Stop DeepFashion2 resume attempts until the dataset's access terms are met.

The repository snapshot is public, but the image archive is distributed after a
research-use agreement through an application / file-sharing workflow. This is
deliberately not a crawler: it must not attempt to fetch gated image archives.
"""
from __future__ import annotations

import sys


def main() -> int:
    print(
        "DeepFashion2 图像数据需要先完成研究用途协议/申请并经网盘获取；"
        "当前没有可公开续采的图像列表或免认证下载入口。未发起下载请求。",
        file=sys.stderr,
    )
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
