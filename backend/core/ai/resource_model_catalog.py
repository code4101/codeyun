"""供应模型目录：首次精选，增量启用；保留人工取消及临时消失型号的历史。

目录属于资源宿主，所有设备共用。实际启用清单仍写供应配置；empty_selection
区分“明确全不选”和旧配置的“空值沿用内置默认”。查询目录不访问外网。
"""
from __future__ import annotations

import re
import time
from sqlmodel import Session
from backend.models import AppSetting
from lingnet.combos import family_of, model_generation_key


def read_resource_model_catalog(session: Session, user_id: int, resource: str) -> dict:
    row = session.get(AppSetting, f'user:{user_id}:ai_resource_models:{resource}')
    return dict(row.value) if row and isinstance(row.value, dict) else {}


def save_resource_model_catalog(session: Session, user_id: int, resource: str, catalog: dict) -> None:
    key = f'user:{user_id}:ai_resource_models:{resource}'
    row = session.get(AppSetting, key) or AppSetting(key=key, value={})
    row.value = dict(catalog)
    row.updated_at = time.time()
    session.add(row)
    session.commit()


def initial_resource_models(available: list[str], existing: list[str]) -> list[str]:
    """保留已有少量选择，再补每族一个近期通用型号，上限六个。

    首次不自动选日期快照、预览版、音频/图像/向量等专项型号；它们仍在目录供手选。
    不依据名称承诺调用能力，最终可用性以供应 API 为准。
    """
    selected = []
    skip = re.compile(r'\d{4}[-_]?\d{2}|preview|experimental|embedding|audio|realtime|image|tts|whisper|transcri|moderation|search|:|^ft:')
    families = set()
    for model in sorted(available, key=model_generation_key):
        if len(selected) >= 6:
            break
        family = family_of(model)
        if family not in families and not skip.search(model.lower()):
            selected.append(model)
            families.add(family)
    return list(dict.fromkeys([*selected, *(m for m in existing if m in available)]))[:6]


def merge_resource_model_catalog(previous: dict, discovered: list[str], selected: list[str]) -> tuple[dict, list[str]]:
    """非空的成功发现结果才更新；已见过的取消项不会因重现而重新启用。"""
    available = sorted(set(discovered), key=lambda m: (family_of(m), model_generation_key(m)))
    if not available:
        raise ValueError('供应返回空模型目录，保留原配置')
    seen = set(previous.get('seen', []))
    if previous.get('updated_at'):
        enabled = list(dict.fromkeys([*selected, *(m for m in available if m not in seen)]))
    else:
        enabled = [] if previous.get('empty_selection') else initial_resource_models(available, selected)
    catalog = {'available': available, 'seen': sorted(seen | set(available)),
               'updated_at': time.time(), 'empty_selection': not enabled}
    return catalog, enabled
