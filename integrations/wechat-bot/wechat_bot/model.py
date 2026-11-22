"""One model adapter, with no CodeYun, Codex, or WeChat runtime dependency."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import tomllib
from urllib.parse import urlsplit

import httpx


class ModelError(RuntimeError):
    """Safe to show to the local user: omits credentials and provider bodies."""


@dataclass(frozen=True)
class ModelConfig:
    base_url: str
    name: str
    key_env: str = ""

    @classmethod
    def load(cls, file: Path) -> "ModelConfig":
        try:
            with file.open("rb") as f:
                model = tomllib.load(f)["model"]
            if not isinstance(model, dict) or set(model) - {"base_url", "name", "key_env"}:
                raise ValueError
            base_url, name, key_env = model["base_url"], model["name"], model.get("key_env", "")
            if not all(isinstance(value, str) for value in (base_url, name, key_env)):
                raise ValueError
            if not name.strip() or (key_env and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key_env)):
                raise ValueError
            parts = urlsplit(base_url)
            _ = parts.port  # Validate the optional port.
            local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
            if (not parts.hostname or parts.username is not None or parts.query or parts.fragment
                    or any(c.isspace() or c == "\\" for c in base_url)
                    or (parts.scheme != "https" and not (local and parts.scheme == "http"))):
                raise ValueError
            return cls(base_url.rstrip("/"), name.strip(), key_env)
        except (OSError, ValueError, KeyError, TypeError):
            raise ModelError("无法读取模型配置；请检查配置文件、模型名称、API 地址和变量名。") from None


def complete(config: ModelConfig, client: httpx.Client, messages: list[dict[str, str]]) -> str:
    headers = {}
    if config.key_env:
        token = os.environ.get(config.key_env, "").strip()
        if not token or any(not 33 <= ord(c) <= 126 for c in token):
            raise ModelError("请设置有效的模型 API Key 环境变量。")
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = client.post(config.base_url + "/chat/completions", headers=headers,
                               json={"model": config.name, "messages": messages}, follow_redirects=False)
        if response.status_code != 200:
            raise ModelError(f"模型端点返回 HTTP {response.status_code}。")
        body = response.json()["choices"][0]["message"]["content"]
        if not isinstance(body, str) or not body.strip():
            raise ValueError
        return body
    except httpx.HTTPError:
        raise ModelError("无法连接模型端点；请检查网络和 API 地址。") from None
    except (ValueError, TypeError, KeyError, IndexError):
        raise ModelError("模型端点没有返回可用的文本回复。") from None
