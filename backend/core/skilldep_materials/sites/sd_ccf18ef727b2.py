"""品友互动 iPinYou RTB 数据集（sd-ccf18ef727b2）：百度网盘分享需登录/会员，无法机械续采。

官网仅提供百度网盘分享链接（surl=kTwX2mF），文件下载接口要求百度账号与 SVIP，
且分享列表/下载接口存在验证码与限流（HTTP 403/9019 need verify），无法在无登录
状态下稳定机械续采。首轮已取入口页 + 附件 1/2 个，余下按登录门控处理。
"""
from __future__ import annotations

import sys

MATERIAL_ID = 'sd-ccf18ef727b2'
REASON = ('百度网盘分享（surl=kTwX2mF）下载需要百度账号/SVIP 且接口存在验证码与限流'
          '（HTTP 403/9019 need verify），无法无登录机械续采；首轮已取入口页 + 附件 1/2 个。')


def main() -> int:
    print(f'{MATERIAL_ID}: {REASON}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
