# CodeYun 维护命令

从仓库根目录使用 `uv run python scripts/<领域>/<命令>.py --help`。依赖复用项目环境；涉及远端和业务配置时沿用 `import xlproject.loadenv`，不另存密钥或创建任务专属环境。

实现按用途归入 `runtime`、`deploy`、`devices`、`messaging`、`media`、`notes`、`attendance`、`fanxiu` 等目录。可复用业务逻辑仍由 `backend/core/<领域>` 提供，脚本只负责命令编排。`archive` 保存历史设计、一次性探针和停用迁移，脚本以 `.py.txt` / `.ps1.txt` 形式保留，不参与发现或测试。

根部仅保留外部调用所需的兼容入口，转发到领域实现；新增内部调用直接使用领域路径：

| 用途 | 稳定入口 |
| --- | --- |
| 运行与设备 | `resource_lease.py`、`codex_desktop.py`、`codeyun_watchdog.py`、`backend_release_state.py` |
| 业务命令与现有计划任务 | `wechat_agent.py`、`pull_wechat_peer.py`、`sync_wechat_freebill_peer.py`、`fanxiu_bt.py`、`baidu_netdisk_transfer.py` |
| 前端构建与发布 | `deploy_frontend_yun.py`、`benchmark_frontend_build.mjs`、`node_windows_hide_child_processes.cjs`、`prune_frontend_artifacts.ps1`、`build_dsp_static.py`、`check_prod.py` |

在线后端统一通过 `uv run dev.py --backend-release-status` 检查，再以 `uv run dev.py --restart-backend` 合并发布。公网前端使用已有带锁发布器，构建产物复用 `frontend/dist`。不要逐文件重启、复制完整构建目录或重建现有 Windows 计划任务。

截图、日志与一次性输出使用 `backend.core.temp_paths.codeyun_temp_root(...)`；长期数据进入配置的数据目录。原生桌面操作还须遵守根 `AGENTS.md` 的资源租约。
