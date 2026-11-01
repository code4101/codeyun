"""微信「拍一拍」系统事件的只读识别。

4.x 存为 appmsg type 62（local_type=(62<<32)|49，归一化后 message_type=49），
旧版为 10002 ``<sysmsg type="pat">``。拍一拍不是任何人的发言，不能唤醒 AI，只作上下文。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

PAT_TYPES = {'49', '10002', '266287972401'}


def _xml(text: str) -> str:
    """去掉群聊正文前的 ``sender:\\n`` 前缀。"""
    start = text.find('<')
    return text[start:] if start >= 0 else ''


def parse_pat(text: str) -> dict | None:
    """解析拍一拍 XML；不是拍一拍时返回 None。"""
    body = _xml(str(text or ''))
    if 'pat' not in body:
        return None
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return None
    title = ''
    if root.tag == 'sysmsg' and root.get('type') == 'pat':
        info = root.find('pat')
    elif root.tag == 'msg' and (app := root.find('appmsg')) is not None and (app.findtext('type') or '').strip() == '62':
        info, title = app.find('patinfo'), (app.findtext('title') or '').strip()
    else:
        return None
    if info is None:
        return None
    field = lambda tag: (info.findtext(tag) or '').strip()
    return {'from_username': field('fromusername'), 'patted_username': field('pattedusername'),
            'chat_username': field('chatusername'), 'suffix': field('patsuffix'),
            'template': field('template'), 'title': title}


def is_pat_event(event: dict) -> bool:
    """收件事件是否为拍一拍（按 message_type 预筛后解析正文）。"""
    return str(event.get('message_type')) in PAT_TYPES and parse_pat(event.get('text') or '') is not None


def pat_label(pat: dict, names: dict | None = None) -> str:
    """``[拍一拍] A 拍了拍 B 后缀``；优先用 title，其次用 template 代入 names。"""
    text = pat.get('title') or ''
    if not text:
        names = names or {}
        text = re.sub(r'\$\{([^}]+)\}', lambda m: names.get(m.group(1)) or m.group(1), pat.get('template') or '')
    if not text:
        text = f"{pat['from_username']} 拍了拍 {pat['patted_username']} {pat['suffix']}".strip()
    return f'[拍一拍] {text.replace(chr(34), "").strip()}'
