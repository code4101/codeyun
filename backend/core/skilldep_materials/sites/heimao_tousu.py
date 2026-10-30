"""黑猫投诉（tousu.sina.com.cn，sd-96f1c89d59fe）续采。

首轮（dl_sd-96f1c89d59fe.py）用受控无头浏览器正常浏览：首页“最新投诉”流（页面自身发出的 ``api/index/feed``
请求，监听保存 JSON）+ 逐条打开 feed 给出的投诉详情页保存渲染后 HTML，每个动作间隔 2–5 分钟；12 小时 deadline
到点结束，取 166 条详情 + 23 页 feed，队列里还剩 10 条待取、1 条失败。本模块沿用同一目录、同一
``evidence/download-state.json``、同一节奏（120–300 秒/动作，不调快），先清完队列再翻 feed 取新的。

平台累计约 3900 万条且无公开翻页接口，所以本素材只可能是“最新流样本”，登记恒为 ``partial`` + ``scope.note``，
note 里写明已取数与余量。403/412/429/限流文案立即 ``site_guard.trip`` 并停（退出码 2）；验证码页停且不熔断
（退出码 3，不绕过）；单素材 20GB 上限（退出码 4）。STOP 文件存在即停。

``python -m backend.core.skilldep_materials.sites.heimao_tousu [--max-items N] [--max-hours H] [--no-register]``，可重复运行。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import random
import re
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..acquire import register_and_verify
from ..progress import bytes_on_disk, report_downloading
from ..site_guard import SiteBlocked, assert_open, throttle_reason, trip

MATERIAL_ID = 'sd-96f1c89d59fe'
SOURCE_URL = 'https://tousu.sina.com.cn/'
PKG = Path('F:/data/m2610skilldep/市场营销/公关与舆情管理/黑猫投诉_sd-96f1c89d59fe')
WORK = Path('D:/skilldep-work/dl-2/f4')
STOP = WORK / 'STOP_sina'
PROFILE = WORK / 'sina-profile'
GAP = (120.0, 300.0)  # 首轮每个动作的间隔（秒）
DETAIL_WAIT = 6
GB = 1024 ** 3
MAX_BYTES = 20 * GB
CAPTCHA = ('验证码', '人机验证', '滑动验证', '安全验证')

log = logging.getLogger('heimao_tousu')


class Stop(RuntimeError):
    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def write_atomic(p: Path, data: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + '.part')
    tmp.write_bytes(data)
    os.replace(tmp, p)


class TousuResume:
    def __init__(self, registry, pkg: Path = PKG, *, max_hours: float = 12.0, max_bytes: int = MAX_BYTES):
        self.reg, self.pkg, self.max_bytes = registry, Path(pkg), max_bytes
        self.state_path = self.pkg / 'evidence' / 'download-state.json'
        self.st = json.loads(self.state_path.read_text('utf-8'))
        for k, v in (('feed_pages', {}), ('items', {}), ('queue', []), ('done', {}), ('failed', {})):
            self.st.setdefault(k, v)
        self.st.pop('ended', None)
        self.st.pop('stopped', None)
        self.deadline = time.time() + max_hours * 3600
        self.fetched = 0
        assert_open(registry, SOURCE_URL)

    def save_state(self) -> None:
        write_atomic(self.state_path, json.dumps(self.st, ensure_ascii=False, indent=1).encode('utf-8'))

    def pending(self) -> list[str]:
        return [s for s in self.st['queue'] if s not in self.st['done'] and s not in self.st['failed']]

    def pause(self) -> bool:
        end = time.time() + random.uniform(*GAP)
        while time.time() < end:
            if STOP.exists():
                return False
            time.sleep(5)
        return True

    def guard(self, tab, what: str) -> str | None:
        txt = tab.run_js('return document.body ? document.body.innerText : ""') or ''
        if reason := throttle_reason(200, txt.encode('utf-8'), expect_body=False):
            raise Stop(f'限流熔断 {reason}（{what}）：{trip(self.reg, SOURCE_URL, reason)}')
        if not txt.strip():
            return 'blank'
        if any(c in txt[:3000] for c in CAPTCHA) and '投诉编号' not in txt and '投诉对象' not in txt:
            return 'captcha'
        return None

    def save_feed(self, body: Any) -> int:
        data = (body or {}).get('result', {}).get('data', {}) if isinstance(body, dict) else {}
        pager = data.get('pager') or {}
        page = pager.get('current') or (len(self.st['feed_pages']) + 1)
        raw = json.dumps(body, ensure_ascii=False, indent=1).encode('utf-8')
        rel = f'originals/feed/page-{int(page):04d}.json'
        write_atomic(self.pkg / rel, raw)
        self.st['feed_pages'][str(page)] = {
            'path': rel, 'sha256': hashlib.sha256(raw).hexdigest(), 'items': len(data.get('lists') or []),
            'at': now(), 'item_count': pager.get('item_count')}
        for x in data.get('lists') or []:
            m = x.get('main') or {}
            if m.get('sn') and m['sn'] not in self.st['items']:
                url = m.get('url') or ''
                self.st['items'][m['sn']] = {'url': 'https:' + url if url.startswith('//') else url,
                                             'title': m.get('title'), 'company': m.get('cotitle'), 'ts': m.get('timestamp')}
                self.st['queue'].append(m['sn'])
        return int(page)

    def run(self, max_items: int | None = None) -> dict[str, Any]:
        from DrissionPage import ChromiumOptions, ChromiumPage

        out: dict[str, Any] = {'done_at_start': len(self.st['done'])}
        PROFILE.mkdir(parents=True, exist_ok=True)
        so = socket.socket()
        so.bind(('127.0.0.1', 0))
        port = so.getsockname()[1]
        so.close()
        co = ChromiumOptions(read_file=False).headless(True).set_local_port(port).set_user_data_path(str(PROFILE))
        co.set_argument('--no-sandbox')
        co.set_argument('--window-size', '1400,1800')
        browser = ChromiumPage(co)
        home = browser
        home.listen.start('api/index/feed')
        n = 0
        try:
            home.get(SOURCE_URL)
            if pk := home.listen.wait(timeout=30):
                log.info('feed page %s', self.save_feed(pk.response.body))
            elif self.guard(home, 'home') == 'captcha':
                raise Stop('验证码页，停止且不绕过：首页', 3)
            self.save_state()
            detail = browser.new_tab()
            while not STOP.exists():
                if max_items is not None and self.fetched >= max_items:
                    out['ended'] = 'max-items'
                    break
                if bytes_on_disk(self.pkg) >= self.max_bytes:
                    raise Stop(f'达到单素材上限 {self.max_bytes} 字节', 4)
                if time.time() > self.deadline:
                    out['ended'] = 'deadline'
                    break
                if n and not self.pause():
                    break
                n += 1
                if n % 50 == 1:
                    assert_open(self.reg, SOURCE_URL)
                if len(self.pending()) < 3:
                    self.more_feed(home)
                    continue
                self.fetch_detail(detail, self.pending()[0])
        except SiteBlocked as exc:
            raise Stop(str(exc), 2) from exc
        finally:
            self.save_state()
            try:
                browser.quit()
            except Exception:  # noqa: BLE001
                pass
        out.setdefault('ended', 'stop-file' if STOP.exists() else 'loop-exit')
        return out

    def more_feed(self, home) -> None:
        home.run_js('window.scrollTo(0, document.body.scrollHeight); if (window.jQuery) { jQuery(window).trigger("scroll"); }')
        pk = home.listen.wait(timeout=20)
        if not pk and (lm := home.ele('css:.load-more', timeout=3)):
            try:
                lm.click(by_js=True)
            except Exception as exc:  # noqa: BLE001
                log.warning('load-more click error %r', exc)
            pk = home.listen.wait(timeout=20)
        if pk:
            log.info('feed page %s (pending %d)', self.save_feed(pk.response.body), len(self.pending()))
        elif self.guard(home, 'feed') == 'captcha':
            raise Stop('验证码页，停止且不绕过：feed', 3)
        self.save_state()

    def fetch_detail(self, tab, sn: str) -> None:
        it = self.st['items'][sn]
        tab.get(it['url'])
        time.sleep(DETAIL_WAIT)
        g = self.guard(tab, sn)
        if g == 'captcha':
            raise Stop(f'验证码页，停止且不绕过：{sn}', 3)
        txt = tab.run_js('return document.body ? document.body.innerText : ""') or ''
        if g == 'blank' or '页面不存在' in txt[:2000] or '/complaint/view/' not in (tab.url or ''):
            self.st['failed'][sn] = g or f'页面不存在/跳转 {tab.url}'
            log.warning('fail %s %s', sn, self.st['failed'][sn])
            self.save_state()
            return
        html = tab.html
        raw = html.encode('utf-8')
        rel = f'originals/complaints/{sn}.html'
        write_atomic(self.pkg / rel, raw)
        imgs = [u for u in re.findall(r'src="([^"]+)"', html) if 's3anon.tousu.sina.com.cn' in u or 'tousu' in u and 'upload' in u]
        self.st['done'][sn] = {'path': rel, 'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw), 'at': now(), 'images': imgs[:30]}
        self.fetched += 1
        self.save_state()
        log.info('done %d: %s %s', len(self.st['done']), sn, it.get('title'))

    def progress(self) -> None:
        report_downloading(self.reg, MATERIAL_ID, self.pkg, source_url=SOURCE_URL)

    def register(self, out: dict[str, Any]) -> dict[str, Any]:
        done = self.st['done']
        dates = sorted(v['at'] for v in done.values())
        size = bytes_on_disk(self.pkg)
        note = (f'黑猫投诉：受控浏览器按首页“最新投诉”流逐条打开，取得投诉详情页 {len(done)} 条（投诉原文、投诉对象、诉求、处理进度与商家回复），'
                f'抓取时段 {dates[0][:16]}～{dates[-1][:16]}（UTC），feed JSON {len(self.st["feed_pages"])} 页，失败 {len(self.st["failed"])} 条；'
                f'沿用 2–5 分钟/次节奏，累计 {size / GB:.3f}GB，远未达 20GB 上限，余量约 {(self.max_bytes - size) / GB:.2f}GB；'
                f'平台累计约 3900 万条且无公开翻页，未按品牌系统抓取，队列待取 {len(self.pending())} 条；投诉附图平台已隐藏未取。'
                f'本轮结束原因：{out.get("ended")}')[:1000]
        rec = {'device_id': self.reg.device_id, 'device_name': self.reg.device_name, 'availability': 'windows_local',
               'source_url': SOURCE_URL, 'finished_at': now(), 'status': 'partial', 'path': self.pkg.as_posix(),
               'size_bytes': size, 'scope': {'items': len(done), 'note': note}}
        return register_and_verify(self.reg, MATERIAL_ID, rec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m backend.core.skilldep_materials.sites.heimao_tousu',
                                     description='黑猫投诉续采：先清队列再翻最新流（2–5 分钟/次，可续跑，熔断即停）')
    parser.add_argument('--max-items', type=int, metavar='N', help='本轮最多取 N 条详情（试跑；试跑不登记）')
    parser.add_argument('--max-hours', type=float, default=12.0, help='本轮最长运行小时数（默认 12，同首轮）')
    parser.add_argument('--max-bytes', type=int, default=MAX_BYTES, help='素材总字节上限（默认 20GB）')
    parser.add_argument('--no-register', action='store_true')
    parser.add_argument('--pkg', type=Path, default=PKG)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    from ..codehub import CodeHubSkillDep
    try:
        crawler = TousuResume(CodeHubSkillDep(), args.pkg, max_hours=args.max_hours, max_bytes=args.max_bytes)
        crawler.progress()
        out = crawler.run(args.max_items)
    except SiteBlocked as exc:
        print(str(exc))
        return 2
    except Stop as exc:
        print(json.dumps({'stopped': str(exc), 'exit': exc.code, 'fetched': crawler.fetched}, ensure_ascii=False, indent=1))
        return exc.code
    out['fetched'] = crawler.fetched
    if args.max_items is None and not args.no_register and crawler.st['done']:
        out['register'] = {k: v for k, v in crawler.register(out).items() if k != 'remote_record'}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
