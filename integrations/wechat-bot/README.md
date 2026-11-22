# 微信机器人独立源码项目

当前可独立安装并验证模型连接。微信收发、附件、引用和配置页尚未接入这个项目；仓库里的 CodeYun 微信机器人保持原样。这里不需要 CodeYun 数据目录、Codex、Node.js 或 EXE。

Windows PowerShell，进入本目录（或复制本目录到独立位置）：

```powershell
uv sync --locked
Copy-Item config.example.toml config.toml
uv run --locked python -m wechat_bot check-config
```

修改 `config.toml` 的 `base_url` 和 `name`。当前支持兼容 Chat Completions 的供应商，地址填到 API 根路径，例如 `https://provider.example/v1`，程序会追加 `/chat/completions`。

把供应商密钥放进 `key_env` 指定的环境变量。测试时可在 PowerShell 交互输入，避免把密钥写进命令历史：

```powershell
$env:WECHAT_BOT_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'API Key' -AsSecureString)).Password
try { uv run --locked python -m wechat_bot test-model }
finally { Remove-Item Env:WECHAT_BOT_API_KEY }
```

测试连接会对配置的模型发一条短请求，可能产生少量费用。使用本机无鉴权模型时可删除 `key_env`。

`pyproject.toml` 声明 Python 版本和直接依赖，`uv.lock` 锁定依赖树。分发时携带二者及源码，不携带 `.venv`、`config.toml`、真实凭据或聊天数据。开发验证运行 `uv run --locked python -m unittest discover -s tests`。
