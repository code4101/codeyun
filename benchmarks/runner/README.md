# CodeYun Bench Runner

薄 runner：一次 run = task × harness × model，一个一次性容器。

## 组成

```
benchmarks/
  config/
    harness/*.yaml   # 怎么跑：镜像、命令、工作目录、要注入的环境变量
    model/*.yaml     # 谁来想：provider、模型名、凭据环境变量
  runner/run.py      # 建 run 目录、挂载、起容器、记录元数据
  interface-patterns-reader/task/
    instruction.md
    task.yaml
    tests/check_output.py
    environment/Dockerfile
```

## 用法

```powershell
uv run python benchmarks/runner/run.py --list
uv run python benchmarks/runner/run.py --task benchmarks/interface-patterns-reader/task `
    --harness claude-code --model claude-opus-4.5 --dry-run
uv run python benchmarks/runner/run.py --task benchmarks/interface-patterns-reader/task `
    --harness claude-code --model claude-opus-4.5
```

每次 run 落在 `benchmarks/runs/<run-id>/`：

```
meta.json       task / harness / model / 镜像 digest 字段 / 时间
prompt.md       实际发给 agent 的指令
materials/      任务素材副本
output/         agent 产物
logs/           容器输出
```

## 隔离

- `--network none`、`--cap-drop ALL`、`--security-opt no-new-privileges`
- 只挂载 materials（只读）、output（可写）、prompt.md（只读）
- 容器内 HOME 为空，无 skills、无 MCP、无历史
- 凭据只在运行时通过环境变量注入，不进镜像

## 当前限制

- 本机尚未安装 Docker，`--dry-run` 可以验证目录与命令，真实运行需要 Docker Desktop 或 WSL2 中的 Docker。
- 截图与自动检查需要在输出生成后单独执行，见 `task/tests/check_output.py`。
