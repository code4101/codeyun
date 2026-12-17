"""One resource policy, independent of CLI/chat/desktop transports.

``ds`` is the logical DeepSeek Flash resource. Its default route is OpenCode Go;
the official DeepSeek endpoint is reserved for sessions explicitly pinned to it.
A provider outage must never change billing silently.
"""
import json
from pathlib import Path

CONFIG = Path(__file__).with_name("config.json")
OFFICIAL_SESSION_PROVIDERS = frozenset({"deepseek-official", "deepseek"})
DEFAULT_SESSION_PROVIDERS = frozenset({"", "opencode-go", "ds"})


def load_config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def set_business_agent(business: str, resource: str) -> dict:
    """Atomically select the main agent for NEW work; existing owners never migrate.

    Reading, switching and switching back require no model call or service restart.
    Domain execution/acceptance gates remain in the public dispatch boundary.
    """
    from filelock import FileLock
    from uuid import uuid4
    import hashlib
    from backend.core.temp_paths import codeyun_temp_root
    lock_name = hashlib.sha256(str(CONFIG.resolve()).encode()).hexdigest() + '.lock'
    with FileLock(str(codeyun_temp_root('agent-policy') / lock_name), timeout=10):
        config = load_config()
        if business not in config['businesses']:
            raise ValueError('未知业务')
        if resource not in {'codex', 'cc', 'ds'}:
            raise ValueError('业务主 agent 须为 codex、cc 或 ds')
        if business == 'attendance' and resource != 'codex':
            raise ValueError('考勤仅支持 codex')
        config['businesses'][business] = {'main': resource, 'aux': None}
        temporary = CONFIG.with_name(CONFIG.name + '.' + uuid4().hex + '.tmp')
        temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(CONFIG)
    return resolve(config, business=business)


def resolve(config: dict | None = None, *, business: str = "", pair: str = "") -> dict:
    """Resolve a task-local override without modifying the business defaults."""
    config = config or load_config()
    if pair:
        parts = [part.strip().lower() for part in pair.split("+")]
        if len(parts) not in (1, 2) or any(p not in config["resources"] for p in parts):
            raise ValueError("组合须为 codex/cc/ds 单资源或 A+B")
        profile = {"main": parts[0], "aux": parts[1] if len(parts) == 2 else None}
    else:
        if business and business not in config["businesses"]:
            raise ValueError("未知业务，请省略 business 使用默认，或明确 pair")
        profile = dict(config["businesses"].get(business, config["default"]))
    return {"business": business or None, **profile,
            "resources": {name: config["resources"][name] for name in profile.values() if name}}


def _route(config: dict, name: str) -> dict:
    route = config["resources"]["ds"].get(name)
    if not isinstance(route, dict):
        raise ValueError(f"DS 缺少 {name} 路由")
    if route.get("provider") not in {"opencode-go", "deepseek-official"}:
        raise ValueError("DS 路由供应无效")
    if not str(route.get("model") or "").strip() or not str(route.get("base_url") or "").strip():
        raise ValueError("DS 路由须包含模型和地址")
    return route


def ds_route(config: dict, usage: dict, session_provider: str = "") -> tuple[dict, str]:
    """Return the default OpenCode route, or the official route for a pinned session.

    ``usage`` remains a compatibility argument for older callers; no quota probe
    participates in routing.
    """
    normalized = (session_provider or "").strip().lower()
    if normalized in OFFICIAL_SESSION_PROVIDERS:
        return _route(config, "official"), "official_session"
    if normalized in DEFAULT_SESSION_PROVIDERS:
        return _route(config, "primary"), "opencode_default"
    raise ValueError("DS session provider mismatch")


def ds_agent_routes(config: dict, session_provider: str = "") -> list[dict]:
    """One route only: no automatic paid-provider fallback on failure."""
    route, _reason = ds_route(config, {}, session_provider)
    return [route]


def default_codex_ds_launch(config: dict | None = None) -> tuple[list[str], dict[str, str], dict]:
    """Bind an unattended Codex runner to the shared default DS route.

    Codex is only the execution harness here; the model and billing endpoint must
    come from the same DS policy used by other automations.  A caller that needs
    the official endpoint must opt in explicitly instead of inheriting this route.
    """
    import hashlib
    from uuid import uuid4

    config = config or load_config()
    route, reason = ds_route(config, {}, "")
    if route["provider"] != "opencode-go":
        raise ValueError("默认 DS 路由须为 OpenCode Go")
    env = codex_ds_environment(config)
    provider_id = "codeyun_ds_" + hashlib.sha256(route["base_url"].encode()).hexdigest()[:16]
    args = [
        "-c", f'model_provider="{provider_id}"',
        "-c", f'model_providers.{provider_id}.name="OpenCode Go"',
        "-c", f'model_providers.{provider_id}.base_url="{route["base_url"]}"',
        "-c", f'model_providers.{provider_id}.env_key="CODEYUN_DS_API_KEY"',
        "-c", f'model_providers.{provider_id}.wire_api="responses"',
        "-c", f'model_providers.{provider_id}.http_headers.x-opencode-session="{uuid4()}"',
    ]
    return args, env, {
        "model": route["model"], "models": [route["model"]],
        "provider": route["provider"], "reason": reason,
    }


def codex_ds_environment(config: dict | None = None) -> dict[str, str]:
    """Resolve the active OpenCode Go credential for each Codex turn.

    Long-lived chat workers keep one CxRunner across many turns. Reading the key
    only at process start pinned them to Go2 after its quota ran out; resolving
    per turn lets the existing Go1/Go2 selector move to an account with quota.
    """
    config = config or load_config()
    route, _reason = ds_route(config, {}, "")
    if route["provider"] != "opencode-go":
        raise ValueError("默认 DS 路由须为 OpenCode Go")
    key = read_ds_key(route)
    if not key:
        raise ValueError("缺少 OpenCode Go 授权")
    return {"CODEYUN_DS_API_KEY": key}


def select_ds_route(*, session_provider: str = "") -> tuple[dict, dict]:
    """Select the current DS route without querying third-party quotas."""
    route, reason = ds_route(load_config(), {}, session_provider)
    return route, {"available": False, "windows": [], "reason": reason}


def read_official_ds_key() -> str:
    """Reuse deployment environment or the existing public credential reader."""
    import os
    import sys
    root = Path(load_config()["codeyun_root"])
    sys.path.insert(0, str(root.parent / "xlproject" / "src"))
    import xlproject.loadenv  # noqa: F401
    from backend.core.codex.official_setup import read_existing_deepseek_token
    return os.environ.get("DEEPSEEK_API_KEY") or read_existing_deepseek_token()


def read_ds_key(route: dict) -> str:
    """Read the credential that belongs to a concrete DS route.

    OpenCode Go has independent accounts (Go1/Go2) with separate quota. When the
    active auth account is exhausted, reuse another configured OpenCode Go key
    so automations keep running without switching billing to official DeepSeek.
    """
    provider = str(route.get("provider") or "")
    if provider == "opencode-go":
        from backend.core.ai.providers.opencode_usage import select_opencode_go_credential
        return str(select_opencode_go_credential().get("key") or "")
    if provider == "deepseek-official":
        return read_official_ds_key()
    raise ValueError("未知 DS 供应")
