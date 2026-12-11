# 构建 harness 镜像（一次即可，所有 run 复用）

```powershell
docker build -f benchmarks/images/Dockerfile.claude -t codeyun-bench/harness-claude:2.1 .
docker build -f benchmarks/images/Dockerfile.codex  -t codeyun-bench/harness-codex:0.58.0 .
```

镜像只装运行时、浏览器和 CLI；任务素材与凭据都不进镜像。

## 凭据

- Claude Code：`ANTHROPIC_AUTH_TOKEN`，可选 `ANTHROPIC_BASE_URL`（DeepSeek / origincode 等兼容端点）
- Codex：`OPENAI_API_KEY`
- 模型相关变量写在 `benchmarks/config/model/*.yaml` 的 `env` 里，用 `${VAR}` 引用宿主环境变量

## 并行

```powershell
uv run python benchmarks/runner/run.py --task benchmarks/interface-patterns-reader/task `
    --harness claude-code --models deepseek-flash,claude-sonnet-5.5 --parallel 2
```

每个组合一个容器、一个 run 目录；产物自动发布到 `frontend/public/bench/runs/`，可在 `/tools/codeyun-bench` 查看。
