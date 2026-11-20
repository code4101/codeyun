# CodeYun

个人超级工具集成平台，将知识管理、文件阅读、任务调度和日常自动化集中到一个 Web 界面中，支持本地运行与自托管。

网站：[code4101.com](https://code4101.com/)

## 主要功能

- **知识与阅读**：星图笔记、Project Graph、PDF 图书馆与多标签工作台。
- **任务与设备**：集群管理、任务调度、运行状态与日志查看。
- **数据与自动化**：表格数据处理、课程考勤及业务自动化工具。
- **实用工具**：文件处理、媒体下载、计算与可视化工具。

## 技术栈

- 后端：Python、FastAPI、SQLModel、SQLite。
- 前端：Vue 3、TypeScript、Vite、Element Plus。
- 开发工具：uv、npm、pytest。

## 本地开发

需要 Python 3.10+、uv 和 Node.js/npm。后端依赖见 [backend/pyproject.toml](backend/pyproject.toml)；其中包含本地路径依赖，首次部署需按实际环境配置。部分业务功能还依赖本地扩展、外部服务或设备。

在已配置 Python 依赖的环境中，从仓库根目录执行：

```bash
npm install --prefix frontend
uv run dev.py
```

默认访问 [前端页面](http://localhost:5173) 和 [后端 API 文档](http://localhost:8000/docs)。`dev.py` 统一启动并管理前后端开发服务。

环境配置支持 `.env` 和系统环境变量，可通过 `CODEYUN_DATA_DIR` 指定数据目录。个人数据、密钥和运行产物应保存在源码之外。

常用检查：

```bash
uv run pytest
npm run check --prefix frontend
```

## 代码结构

```text
backend/
  api/routes/       按领域组织的 HTTP / WebSocket 适配
  api/protocols/    无路由的协议转换
  core/            领域应用、共享基础设施与状态所有者
  models/ schemas/ 数据表模型与公共请求/响应类型
  standard/        标准功能装配
  plugins/         插件装配与外部运行时适配
  services/        独立服务启动入口
  assets/ static/  私有种子资源 / 公开静态资源
  tests/           单元与集成测试
frontend/src/
  standard/        按领域组织的标准页面
  features/        可跨页面复用的领域能力
  components/      通用 UI 与工作台框架
  layout/ router/  布局与路由装配
  plugins/         插件页面装配
integrations/      外部项目集成与构建适配
scripts/           按领域组织的维护命令；根部保留外部调用入口
tests/             跨项目验收、共享夹具与手工验证
docs/              项目文档
dev.py             统一启动与发布入口
```

依赖方向为“页面 / API / 作业 → 领域能力 → 基础设施”；`standard` 和 `plugins` 负责装配。旧 Python 导入集中在 `api/_compat` 与 `core/_compat`，与新路径共享同一模块、缓存和锁；新增代码直接引用领域提供方。运行数据位于仓库外，历史探针在 `scripts/archive` 中以不可执行文本保留。

项目文档统一从 [文档中心](docs/文档中心.md) 进入，开发约定见 [AGENTS.md](AGENTS.md)。设计与实现细节以相关代码、类型和测试为准。

## 开源协议

本项目采用 [Apache License 2.0](LICENSE)。第三方组件和资源遵循各自的许可声明。
