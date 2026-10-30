"""sd-8d00e03a5e1d (JDDC 2.1): the dialogue data is released only after an emailed application.

The GitHub README (hrlinlp/jddc2.1) asks applicants to fill in a form and email the
authors from an organisation address; there is no public download link. That is a
gated source, so nothing can be crawled mechanically. This entry exits non-zero so
the resume queue records the reason instead of treating the run as progress.
"""
from __future__ import annotations

import sys

MATERIAL_ID = 'sd-8d00e03a5e1d'
REASON = ('JDDC 2.1 数据集需填写申请表并用机构邮箱发邮件给作者（lihaoran24@jd.com）审批后才提供，'
          '无公开下载链接；仓库快照 zip 已取全（README 即全部内容），数据本体无法机械续采。')


def main() -> int:
    print(f'{MATERIAL_ID}: {REASON}', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
