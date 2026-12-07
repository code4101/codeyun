# CodeYun 本机守护与更新边界

本机只运行一个 CodeYun 实例。统一入口是仓库根目录 `uv run dev.py`；Web 更新、独立运行服务和故障恢复分别由各自所有者负责。日常操作见 [本地开发与部署排障](../../运维/运行手册/CodeYun本地开发与部署排障.md)。

## 所有权

| 组件 | 责任 | 退出与恢复边界 |
| --- | --- | --- |
| `dev.py` | 本仓库主控、端口及子进程收敛、源码检测、Web 批次发布、主控心跳 | 管理本仓库 Web/Vite；不接管其它项目 |
| `scripts/runtime/codeyun_watchdog.py` | 独立健康观测和故障恢复 | 主控心跳新鲜时退让；没有主控且服务失效才恢复主控 |
| `backend/core/services/monitor.py` | 常驻命令服务观测与恢复 | 由 Web lifespan 启停监控；不占 Local Job 队列 |
| `backend/core/services/task_runtime.py` | 命令服务调度、状态广播和设备调用 | 共享调度器由 Web lifespan 启停；导入 API 不启动它 |
| `scripts/runtime/run_lingnet.py` | 灵网原生 Node 服务及其托管者 | Web 只代理请求，Web 退出不终止独立核心和会话 worker |
| Local Job Worker、凡修 Kernel/Scheduler、OCR 等独立服务 | 各自执行及运行状态 | 按提供方生命周期更新，不由 HTTP handler 替换重建 |

守护不依赖后端 API 管理自己，后端启动时可以确保守护存在。守护已有跨进程锁；launcher 父进程与真正持锁的 active 进程要分别识别，不能仅凭进程数判定双开。

## Web 更新

`dev.py` 支持 `outer`、`staged`、`off`。代码默认值和运行配置是不同事实：当前宿主采用 `staged`，实际模式由发布状态核验。

- `staged`：已审查的局部 API/纯函数按现有装载协议更新；共享修改累计为待发布项，验证后统一发布。
- `outer`：文件监听可自动更新 Web 进程，适用于明确选择该方式的环境。
- `off`：不检测自动进程更新。

准确文件清单由 [reload_policy.py](../../../backend/core/services/reload_policy.py) 维护。不得递归 reload 任意模块，也不得通过忽略共享依赖掩盖待发布内容。局部切换失败保留旧代及在途请求的契约见 [作业与服务架构](./作业与服务架构.md)。Web 进程重启仍会断开属于它的连接，不能把局部更新的保证推广到整进程替换。

共享后端发布顺序：

```powershell
uv run dev.py --backend-release-status
uv run dev.py --restart-backend
uv run dev.py --backend-release-status
```

先核对待发布文件及并发编辑，再合并发布，核验 `active`、健康和实际接口。`dev.py` 自身修改需替换主控，沿用 `scripts/runtime/restart_dev_when_lingnet_idle.py`。

灵网采用独立核心时不属于 Web 重启边界，`dev.py` 的 `lingnet_busy_count()` 检测其健康后返回零；Web SSE 断开只结束观察连接，不取消运行。旧嵌入部署的兼容路径仍会等待活动轮次，最多 20 分钟。`--now` 是兼容选项，`--force` 跳过等待；不要将它们作为常规发布方式。灵网核心自身升级使用其公开 `/service/restart` 接口，沿用独立服务的空闲与 worker 交接协议。

## 故障恢复与单实例

主控存活时，守护只观察，不因短暂健康失败杀掉主控或另开隐藏实例。没有主控时，守护在启动宽限期后确认故障，再调用统一主控入口恢复。源码发布和故障恢复是两种触发原因，排障时分开取证。

进程清理只能覆盖命令行或工作目录明确属于当前仓库的实例。不得扩大到普通 Python/Node 进程、其他仓库或独立执行服务。后台启动使用隐藏窗口策略；用户主动打开的主控控制台可以保持可见。

## 后台进程启动

后台进程统一使用 [core/services/launcher.py](../../../backend/core/services/launcher.py) 的公共入口；`_subprocess.py` 负责操作系统细节。短命令使用 `run_quiet`/相关捕获接口，常驻进程使用 `popen_service` 或 Python 模块/脚本服务入口。具体参数以 docstring 为准，不在业务代码重新拼一套隐藏窗口策略。

Web 主进程由 `dev.py` 使用普通 Python 运行 uvicorn 并沿用主控控制台；已删除的 `uvicorn_hidden` 和 `runtime/process_launcher` 不再是调用入口。禁止在 Web 进程全局 monkey-patch `subprocess.Popen`。独立服务入口确需子进程无窗口兜底时，只在该服务进程内安装，避免影响宿主和用户交互程序。

## 观测与验收

- 本机及局域网入口分别核验；默认监听 `0.0.0.0` 不应在恢复时意外缩窄。
- `scripts/runtime/codeyun_stability_check.py --json` 用于按需健康检查；`--task-status` 查询计划任务，是否启用以实际配置为准。
- 可见控制台问题使用 `scripts/runtime/codeyun_popup_audit.py` 与 `codeyun_visible_console_monitor.py` 的公开入口；观察覆盖中断后不能拼接成连续稳定性证据。
- 发布状态、健康响应、实际接口、进程身份和故障日志共同构成验收；单次 200 或单测通过不能证明长期稳定，也不能代替公网 TLS/502 的独立证据。
- 日志、PID 与一次性诊断产物按 `AGENTS.md` 放仓库外。运行配置、默认值和脚本参数以对应 CLI `--help` 及提供方代码为准。
