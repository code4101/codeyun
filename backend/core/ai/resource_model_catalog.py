"""供应模型目录：首次精选，增量启用；保留人工取消及临时消失型号的历史。

目录属于资源宿主，所有设备共用。实际启用清单仍写供应配置；empty_selection
区分“明确全不选”和旧配置的“空值沿用内置默认”。查询目录不访问外网。
"""
from __future__ import annotations

import re
import time
from sqlmodel import Session
from backend.models import AppSetting
from backend.core.ai.model_catalog import catalog_family_of as family_of, model_generation_key, normalize_catalog_family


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
    common = ['GPT', 'Claude', 'DeepSeek', 'Qwen', 'Gemini', 'GLM', 'Kimi', 'MiniMax', 'Grok', 'Llama', 'Mistral', '豆包']
    for model in sorted(available, key=lambda m: (common.index(family_of(m)) if family_of(m) in common else len(common), model_generation_key(m))):
        if len(selected) >= 6:
            break
        family = family_of(model)
        if family in common and family not in families and not skip.search(model.lower()):
            selected.append(model)
            families.add(family)
    return list(dict.fromkeys([*selected, *(m for m in existing if m in available)]))[:6]


def resource_model_families(catalog: dict, selected: list[str]) -> list[dict]:
    """只从该供应自身的目录派生家族，不能混入其他供应商的全局并集。"""
    available = catalog.get('available') if catalog.get('updated_at') else [*catalog.get('available', []), *selected]
    groups: dict[str, list[str]] = {}
    for model in sorted(set(available or []), key=model_generation_key):
        groups.setdefault(family_of(model), []).append(model)
    enabled = {normalize_catalog_family(f) for f in catalog.get('enabled_families', [family_of(m) for m in selected])}
    return [{'family': f, 'models': models, 'enabled': f in enabled} for f, models in sorted(groups.items())]


def select_resource_families(catalog: dict, selected: list[str], families: list[str]) -> tuple[dict, list[str]]:
    """选择已有家族即启用其已发现型号；拒绝手工添加目录之外的家族。"""
    groups = resource_model_families(catalog, selected)
    supported = {g['family'] for g in groups}
    wanted = set(families)
    if wanted - supported:
        raise ValueError('该供应不支持这些家族：' + '、'.join(sorted(wanted - supported)))
    models = [m for g in groups if g['family'] in wanted for m in g['models']]
    return {**catalog, 'enabled_families': sorted(wanted), 'empty_selection': not models}, models


def merge_resource_model_catalog(previous: dict, discovered: list[str], selected: list[str]) -> tuple[dict, list[str]]:
    """非空的成功发现结果才更新；已见过的取消项不会因重现而重新启用。"""
    available = sorted(set(discovered), key=lambda m: (family_of(m), model_generation_key(m)))
    if not available:
        raise ValueError('供应返回空模型目录，保留原配置')
    seen = set(previous.get('seen', []))
    families = previous.get('enabled_families')
    if families is not None:
        families = sorted({normalize_catalog_family(f) for f in families})
    if families is None and selected:
        families = sorted({family_of(m) for m in selected})
    retained = [m for m in selected if m in available]
    if previous.get('updated_at'):
        enabled = list(dict.fromkeys([*retained, *(m for m in available if m not in seen)]))
    else:
        enabled = [] if previous.get('empty_selection') else retained or initial_resource_models(available, [])
    if families is not None:
        enabled = [m for m in enabled if family_of(m) in families]
    catalog = {**previous, 'available': available, 'seen': sorted(seen | set(available) | set(selected)),
               'updated_at': time.time(), 'last_attempt_at': time.time(), 'source_status': 'api',
               'error': '', 'source_url': '', 'empty_selection': not enabled,
               'enabled_families': families if families is not None else sorted({family_of(m) for m in enabled})}
    return catalog, enabled


def refresh_resource_model_catalog(resource: str, *, force: bool = False) -> dict:
    """宿主统一发现目录：跨设备单飞、成功缓存一天，失败缓存十五分钟。

    只查询模型列表，不发推理；整体停用时复用历史目录，不取 Key、不访问供应接口。
    """
    import hashlib
    from filelock import FileLock
    from backend.core.settings import get_settings
    from backend.core.ai import resource_service
    from backend.core.ai.model_catalog import discover_resource_models

    locks = get_settings().data_dir / 'cache' / 'resource-model-catalog'
    locks.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(resource.encode()).hexdigest()
    with FileLock(str(locks / f'{name}.lock'), timeout=60):
        item = next((r for r in resource_service.list_model_resources() if r['id'] == resource), None)
        if item is None:
            raise ValueError('供应不存在')
        catalog = item.get('model_catalog') or {}
        if item.get('disabled'):
            return item
        ttl = 900 if catalog.get('error') else 86400
        if not force and time.time() - catalog.get('last_attempt_at', catalog.get('updated_at', 0)) < ttl:
            return item
        try:
            secret = resource_service.get_model_resource(resource) or {}
            models = discover_resource_models(item, secret.get('api_key', ''))
            if not models:
                raise ValueError('接口返回空目录，保留原配置')
        except Exception as exc:
            error = '接口鉴权失败（401）' if getattr(exc, 'code', None) == 401 else str(exc)[:180]
            try:
                from backend.core.ai.resource_model_sources import discover_public_model_catalog
                public = discover_public_model_catalog(item)
                if public:
                    return resource_service.save_model_resource(resource, {'discovered_models': public['models'],
                        'catalog_source': 'public', 'catalog_source_url': public['source_url'], 'catalog_error': error}) or item
            except Exception:
                pass  # 公共页面不可读时保留上次目录，不能用推测补齐。
            return resource_service.save_model_resource(resource, {'catalog_error': error}) or item
        return resource_service.save_model_resource(resource, {'discovered_models': models}) or item
