# AGENTS.md

## 默认策略

- 默认依据相关代码、测试、配置、类型和公共接口调查，不预读全库文档。
- 仅在跨模块架构、业务语义、部署运维、历史决策或文档维护时，按需读取 `docs/文档中心.md` 指向的最小必要正文，并用代码和测试核验实现事实。
- 若 CodeYun 编排仓库外运行时，同时检查其真实入口、公共接口和状态文件。
- 用户说“Tool Panel”“工具面板框架”或“工作台（Workbench）”时，使用 `frontend-ui` 技能，按 `frontend/src/components/editor-workspace/workspaceMenu.ts` 的术语与代码入口定位共享 UI；涉及具体业务时再进入对应装配组件。

## 前端交互

- 能用拖拽、双击、快捷键直接操作的，不再另做菜单项或按钮（如拖动换组/排序、双击改名、Delete 删除）；必须弹出的菜单和浮层按内容宽度（`width: max-content`），不撑满容器。
- Markdown 正文编辑统一复用 `frontend/src/components/rich-text/PlateEditor.tsx` 的 `markdown` 模式，Vue 页面经 `VuePlateEditorHost.ts` 接入，格式扩展放在共享的 `plateMarkdownKit.tsx`。HTML 正文编辑复用 `HtmlNoteEditor.tsx`（wangEditor），Vue 页面经 `VueHtmlNoteEditorHost.ts` 接入。AI 消息流式阅读复用灵网 `MarkdownContent.vue`。

## 运行约定

- 命令默认在仓库根目录 `C:\home\chenkunze\slns\codeyun` 执行。
- Python 命令优先使用 `uv run`；启动开发环境用 `uv run dev.py`，测试用 `uv run pytest`，临时命令用 `uv run python ...`。
- 在线宿主采用 staged 批次发布：已准入 API 自动局部更新；共享后端修改验证完成后，先用 `uv run dev.py --backend-release-status` 核对待发布项，再用 `uv run dev.py --restart-backend` 合并发布并核验健康与生效状态。并发编辑时协调发布，不逐文件重启，也不把磁盘修改当成已生效。
- 前端依赖安装用 `npm install --prefix frontend`，单独启动用 `npm run dev --prefix frontend`。
- 前端验证构建统一复用 `frontend/dist`，后一次覆盖前一次；不要按任务或版本在临时目录保存完整 dist 副本。确需隔离并行构建时，任务完成后清理其输出，不能留下历史副本。
- Windows 后台脚本必须隐藏窗口：Python subprocess 使用 `CREATE_NO_WINDOW`，PowerShell `Start-Process` 使用 `-WindowStyle Hidden`；不要通过 `Win32_Process.Create`/WMI 启动后台脚本，其默认会弹出控制台。
- 仅在 `uv` 不可用时使用 `.\.venv\Scripts\python.exe`，不要依赖全局 Python 或其他项目的虚拟环境。
- 根目录只保留项目说明、配置和统一启动入口；可复用维护脚本放 `scripts/`，测试放对应测试目录，一次性探针放系统临时目录，不以 `test_*.py` 命名业务查询脚本。

## 环境与临时产物

- `https://code4101.com` 回源本机 `localhost`，不是独立公网实例。数据通常位于仓库外的 `CODEYUN_DATA_DIR`；结果不一致时先核对实际进程环境和数据目录。
- 截图、日志、探针 JSON、临时数据库及一次性输出写入 `%TEMP%\codeyun\...`；Python 优先使用 `backend.core.temp_paths.codeyun_temp_root(...)`，不要污染源码目录。
- `%TEMP%` 仅为路径说明：PowerShell 使用 `$env:TEMP`，Python 使用上述临时目录 API，不把未展开的环境变量占位符当作目录名。
- 创建大体积临时副本前评估空间；结束后停止相关进程、删除副本并复核空间。非阻断清理待办的精确路径、占用与原因写入内部运维记录，不反复附加到用户功能答复；用户主动查询或影响当前目标时再报告。必须披露的权限与自动审查阻断仍按上级规则说明。
- 临时依赖环境、下载解压副本、发布包由创建方在任务结束时清理；程序用 `try/finally` 保证失败也回收。需跨次运行保留的缓存必须设置容量或过期上限；需要长期保留的成果进入正式数据目录，不把 Temp 当归档。共享依赖优先复用，避免每个任务复制一份环境。

## 删除安全

- 文件删除与批量清理优先使用可审查的 PowerShell 脚本，先预览目标和预计释放空间，再在已授权范围内执行；脚本核验绝对路径、仓库边界、链接及占用状态，并记录结果。脚本同样受安全审查，不用改写脚本或更换执行工具绕过明确的策略拒绝。
- 禁止递归删除或移动仓库根、工作区根、`.git` 或包含 Git 仓库的父目录。递归操作前必须解析并核验绝对目标，禁止使用空变量、未定义变量、通配符或命令替换确定目标。
- Windows 删除或移动须在同一 PowerShell 进程内完成，不得跨 shell 传递路径。临时产物误写入仓库时，只报告路径，未经授权不要删除。

## API 与 Agent 边界

- 灵网供应查询、切换和恢复统一用 `uv run python scripts/runtime/lingnet_supplier.py`，参数见 `--help`。先预览影响范围，再用 `--apply` 执行。

- 本机微信操作统一使用 `code4102`（考勤机器人，`wxid_gxgjjgft1oj722`）的归档和发信接口。让机器人处理并回复时，直接调用机器人执行入口，由 4102 回群。禁止尝试用个人微信号 4101 代发触发消息。
- Codex 默认自行完成开发；用户明确要求外部 agent 委派时，资源名称和执行契约遵循 `C:/home/chenkunze/slns/skills/agent-collaboration/SKILL.md`。正常导图内容操作沿用 pgraph 公共 API。
- 以公共 API schema、类型、docstring 和 CLI `--help` 为契约；不要调用私有函数、读取内部数据库/WAL，或拼低层流程补偿接口缺口。
- ID 解析、落盘、锁、事务、并发、幂等、去重、内部轮询和迁移属于提供方。接口不能表达业务意图时，修复高层接口并补测试。

## 资源租约

- 本机原生桌面的焦点、输入和剪贴板统一使用资源 `gui:desktop:local`；执行 GUI 前通过 `uv run python scripts/runtime/resource_lease.py acquire --owner <任务标识>` 取得租约。工程已提供租约时复用其 token，不重复申请。
- 每次 GUI 动作前通过同一 CLI 的 `check --token <token>` 核验；失败立即停止 GUI。租约默认 5 分钟，到期自动失效；仅最后 1 分钟允许任务显式 `renew --token <token>`，到期时间重置为当前时刻后 5 分钟，不自动续期。
- 完成或取消后 `release --token <token>`。通用 Python/API 契约见 `backend/core/runtime/resource_leases.py` 和 `/api/resource-leases`；独立 ADB/浏览器协议等不争用原生桌面焦点的操作沿用其自身资源调度。
- 跨进程业务任务需要到期接管时，使用同一租约机制。工程仅在完成工作步骤后调用 `progress()` 核验并按需续租，在 `fence()` 内完成短本地提交。模型、网络和 GUI 调用在提交区外执行；外部写入先持久化发送意图，接管时依据结果证据处理未确认意图。

## 文档维护

- 仅在新增、移动或改变文档权威关系时维护 `docs/文档中心.md`；本文件不复制目录树、业务导航或领域规则。
- 计划、研究和历史材料不能覆盖当前架构与公共契约；移动文档时同步修复有效引用。
- 项目文档统一放在 `docs/`。凡修与考勤的领域文档以各自技能为权威，具体入口及本地目录联接见 `docs/文档中心.md`。
