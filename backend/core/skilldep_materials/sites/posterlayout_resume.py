"""Stop PosterLayout resume until its dataset release agreement is authorized."""
from __future__ import annotations

import sys


MESSAGE = (
    'PosterLayout 数据集下载受 Release Agreement 约束：请先签署协议并发送至 '
    'yinsibo@stu.pku.edu.cn，获得授权后再安排续采。未获授权时不访问网盘、不登记 CodeHub。'
)


def main() -> int:
    print(MESSAGE, file=sys.stderr)
    return 3


if __name__ == '__main__':
    raise SystemExit(main())
