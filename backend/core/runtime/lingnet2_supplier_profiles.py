"""Translate the audited LingNet matrix into native supplier profiles without copying secrets."""
from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from backend.core.runtime.lingnet2_quota import same_codex_account


FORMAT = 'codeyun-lingnet-supplier-profiles-v1'
FILENAME = 'supplier-profiles.json'
MAX_BYTES = 256 * 1024
LABELS = {'codex': 'CODEX', 'claude-code': 'CLAUDE', 'dsh': 'DSH'}
MODEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}')
EFFORT = re.compile(r'[a-z][a-z0-9_-]{0,31}')
PROXY = ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY')


def legacy_supplier_id(resource: str) -> str:
    return 'default' if resource == 'account:codex' else 'legacy_' + sha256(resource.encode()).hexdigest()[:12]


def supplier_profiles(evidence: dict, runtime: dict[str, str], resources: list[dict], capabilities: dict) -> dict:
    """Group measured model availability by the original resource ID for each chat harness."""
    digest = evidence.get('sourceDigest')
    if (not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest) or
            evidence.get('unsupportedHarnesses') or evidence.get('blockedModels')):
        raise ValueError('一代搭配仍有未接管的路由或模型')
    metadata = {row['id']: row for row in resources}
    harnesses = {}
    for ai, policy in evidence['source'].items():
        label = LABELS[ai]
        model_groups = defaultdict(list)
        for model, candidates in policy['routes'].items():
            for resource in candidates:
                model_groups[resource].append(model)
        profiles = []
        for resource, models in sorted(model_groups.items()):
            row = metadata.get(resource)
            if not row or row.get('disabled'):
                raise ValueError(f'{label} 的原供应在采集期间不可用')
            if resource.startswith('account:') and (ai != 'codex' or resource != 'account:codex'):
                raise ValueError(f'{label} 原官方账号尚未核验同一登录身份')
            efforts = {model: capabilities.get(ai, {}).get(model) for model in models}
            profiles.append({'id': legacy_supplier_id(resource), 'resource': resource, 'label': row['label'], 'models': models,
                             'efforts': {model: levels for model, levels in efforts.items() if levels is not None}})
        harnesses[ai] = {'home': runtime.get(f'LINGNET2_{label}_HOME'),
                         'executable': runtime.get(f'LINGNET2_{label}_EXECUTABLE'), 'profiles': profiles}
    return {'format': FORMAT, 'sourceDigest': digest, 'harnesses': harnesses}


def supplier_profile_settings(plan: dict, runtime: dict[str, str], directory: Path, *, create: bool = False) -> tuple[dict, dict]:
    """Use the same paths and resource identities in evidence verification and in the live launcher."""
    if plan.get('format') != FORMAT or not isinstance(plan.get('harnesses'), dict):
        raise ValueError('供应候选配置无效')
    additions, mapping = {}, {}
    profile_root = directory / 'supplier-home'
    if profile_root.resolve() != profile_root:
        raise ValueError('供应目录已被重定向')
    for ai, group in plan['harnesses'].items():
        prefix = 'LINGNET2_' + LABELS[ai]
        for suffix, field, kind in (('_HOME', 'home', Path.is_dir), ('_EXECUTABLE', 'executable', Path.is_file)):
            value = runtime.get(prefix + suffix)
            if not value or value != group[field] or not Path(value).is_absolute() or not kind(Path(value)):
                raise ValueError(f'{ai} 原运行器或授权目录与验封配置不符')
        if runtime.get(prefix + '_COMBINATION') or runtime.get(prefix + '_LEGACY_RESOURCE'):
            raise ValueError(f'{ai} 已有另一套组合或宿主供应配置')
        definitions = json.loads(runtime.get(prefix + '_SUPPLIERS', '[]'))
        ids = {row['id'] for row in definitions}
        mapping[ai] = {}
        for profile in group['profiles']:
            resource, supplier, models, label = (profile[key] for key in ('resource', 'id', 'models', 'label'))
            efforts = profile['efforts']
            if (not isinstance(resource, str) or not 0 < len(resource) <= 160 or resource != resource.strip() or
                    any(ord(c) < 32 or ord(c) == 127 for c in resource) or resource in mapping[ai] or
                    supplier != legacy_supplier_id(resource) or supplier in ids or not isinstance(label, str) or
                    not 0 < len(label.strip()) <= 80 or not isinstance(models, list) or not 0 < len(models) <= 100 or
                    any(not isinstance(model, str) or not MODEL.fullmatch(model) for model in models) or
                    len(set(models)) != len(models) or not isinstance(efforts, dict) or
                    any(model not in models or not isinstance(levels, list) or len(levels) > 20 or
                        any(not isinstance(level, str) or not EFFORT.fullmatch(level) for level in levels)
                        for model, levels in efforts.items())):
                raise ValueError(f'{ai} 供应候选的资源或模型清单无效')
            settings_prefix = prefix
            if supplier == 'default':
                if ai != 'codex' or not same_codex_account(runtime, Path.home() / '.codex'):
                    raise ValueError('Codex 官方供应的原登录身份未通过核验')
                current = ','.join(runtime.get(prefix + suffix, '') for suffix in ('_MODEL', '_MODELS'))
                models = list(dict.fromkeys([*(model.strip() for model in current.split(',') if model.strip()), *models]))
                efforts = {**efforts, **json.loads(runtime.get(prefix + '_MODEL_EFFORTS') or '{}')}
                # Keep the original resource label (e.g. "ChatGPT 账号") so the native picker
                # shows the same name as the first-generation channel list instead of an
                # invented "runner default" row.
                additions[prefix + '_LABEL'] = label.strip()
            else:
                definitions.append({'id': supplier, 'label': label})
                settings_prefix = prefix + '_SUPPLIER_' + supplier.upper()
                if any(name.startswith(settings_prefix + '_') for name in runtime):
                    raise ValueError(f'{ai} 的宿主供应与原运行配置重名')
                home = profile_root / LABELS[ai].lower() / supplier
                if home.resolve() != home:
                    raise ValueError('供应目录已被重定向')
                if create:
                    home.mkdir(parents=True, exist_ok=True, mode=0o700)
                if not home.is_dir():
                    raise ValueError('验封的供应目录缺失')
                additions[settings_prefix + '_HOME'] = str(home)
                additions[settings_prefix + '_MODEL'] = models[0]
                if runtime.get(prefix + '_EFFORTS'):
                    additions[settings_prefix + '_EFFORTS'] = runtime[prefix + '_EFFORTS']
                for name in PROXY:
                    if runtime.get(prefix + '_ENV_' + name):
                        additions[settings_prefix + '_ENV_' + name] = runtime[prefix + '_ENV_' + name]
            ids.add(supplier)
            mapping[ai][resource] = supplier
            additions[settings_prefix + '_LEGACY_RESOURCE'] = resource
            additions[settings_prefix + '_MODELS'] = ','.join(models)
            if efforts:
                additions[settings_prefix + '_MODEL_EFFORTS'] = json.dumps(efforts, sort_keys=True)
        additions[prefix + '_SUPPLIERS'] = json.dumps(definitions, ensure_ascii=False)
    return additions, mapping
