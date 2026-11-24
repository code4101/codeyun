"""更新边界的唯一清单，由 Web 装配与开发文件监听共同使用。

仅审查过的无后台任务、无可变全局状态的 API 可局部替换。
同域多个适配文件须显式列入 sources，全部构建成功后原子切换；禁止互相导入
API 或依赖未声明的子路由刷新，共享逻辑应引用稳定提供方。
共享依赖、数据库模型、鉴权与启动代码仍需整进程更新，不能仅为减少
重启而忽略它们。每迁入一个模块，须验证失败保留旧版与在途请求隔离。

准入契约：导出一个仅含 HTTP 路由的 APIRouter，不拥有 lifespan、启动/停止
回调、挂载应用或 WebSocket；导入不得启动线程、写外部状态或注册任务。
导入副作用及共享依赖须代码审查，运行时结构校验不能替代审查。
既有 plugins.register(app) 是启动装配入口，不在这里重新执行。
独立服务由 Service 管理，单次工作由 Local Job 管理；本清单只切换请求处理层。
配置是否即时生效由配置提供方决定，不能仅凭文件扩展名免除重启。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class LocalApi:
    source: str
    prefix: str
    tag: str
    companions: tuple[str, ...] = ()

    @property
    def sources(self) -> tuple[str, ...]:
        """Explicit HTTP peers sharing one namespace; never recursively reload imports."""
        return (self.source, *self.companions)


# Pure reading projections behind stable Python facades. State, helper contracts,
# transactions and lifecycle implementations are deliberately excluded.
LOCAL_FUNCTION_SOURCES = frozenset({
    "backend/core/project_graph/reading_projection.py",
    "backend/core/library/reading_policy.py",
    "backend/core/fanxiu/activity/daily_activity_projection.py",
})

LOCAL_APIS = (
    LocalApi("backend/api/routes/reference_data/exchange_rates.py", "/api/exchange-rates", "reference-data"),
    LocalApi("backend/api/routes/project_graph/project_graph_files.py", "/api/project-graph/files", "project-graph-files", (
        "backend/api/routes/project_graph/project_graph_collaboration.py", "backend/api/routes/project_graph/project_graph_agents.py",
        "backend/api/routes/project_graph/project_graph_documents.py", "backend/api/routes/project_graph/project_graph_agent_view.py",
    )),
    LocalApi("backend/api/routes/notes/note_docs.py", "/api/note-docs", "note-docs"),
    LocalApi("backend/api/routes/notes/notes.py", "/api/notes", "notes"),
    LocalApi('backend/api/routes/library/linux_do_books.py', '/api/linux-do-books', 'linux-do-books'),
    LocalApi('backend/api/routes/library/pdf_documents.py', '/api/pdf-documents', 'pdf-documents'),
    LocalApi('backend/api/routes/library/library_qa.py', '/api/library-qa', 'library-qa'),
    LocalApi('backend/api/routes/library/skill_books.py', '/api/skill-books', 'skill-books'),
    LocalApi('backend/api/routes/library/reader_workspace.py', '/api/reader-workspace', 'reader-workspace'),
    LocalApi('backend/api/routes/library/library_annotations.py', '/api/library-annotations', 'library-annotations'),
    LocalApi('backend/api/routes/library/library_reading_notes.py', '/api/library-reading-notes', 'library-reading-notes'),
    # Stateless adapters; shared stores, workers and auth retain their owners.
    LocalApi('backend/api/routes/admin/admin_downloads.py', '/api/admin-downloads', 'admin-downloads'),
    LocalApi('backend/api/routes/admin/admin_feature_access.py', '/api/admin/feature-access', 'admin-feature-access'),
    LocalApi('backend/api/routes/runtime/proxy_traffic_audit.py', '/api/proxy-traffic-audit', 'proxy-traffic-audit'),
    LocalApi('backend/api/routes/runtime/local_jobs.py', '/api/local-jobs', 'local-jobs'),
    LocalApi('backend/api/routes/devices/desktop_windows.py', '/api/desktop-windows', 'desktop-windows'),
    LocalApi('backend/api/routes/resources/resources.py', '/api/resources', 'resources'),
    LocalApi('backend/api/routes/runtime/hardware_temperature.py', '/api/hardware-temperatures', 'hardware-temperatures'),
    LocalApi('backend/api/routes/web_content/web_outline.py', '/api/web-outline', 'web-outline'),
    LocalApi('backend/api/routes/notes/notes_preparation.py', '/api/notes-preparation', 'notes-preparation'),
    LocalApi('backend/api/routes/notes/digital_footprint.py', '/api/digital-footprint', 'digital-footprint'),
    LocalApi('backend/api/routes/mystia/mystia.py', '/api/mystia', 'mystia'),
    LocalApi('backend/api/routes/guigubahuang/guigubahuang.py', '/api/guigubahuang', 'guigubahuang'),
    LocalApi('backend/api/routes/volcano_princess/volcano_princess.py', '/api/volcano-princess', 'volcano-princess'),
    LocalApi('backend/api/routes/project_graph/project_graph_runtime.py', '/api/project-graph/runtime', 'project-graph-runtime'),
    LocalApi('backend/api/routes/reference_data/common_sites.py', '/api/common-sites', 'common-sites'),
    LocalApi('backend/api/routes/messaging/wechat_bots.py', '/api/wechat-bots', 'wechat-bots'),
    LocalApi('backend/api/routes/admin/admin_accounts.py', '/api/admin/accounts', 'admin'),
    LocalApi('backend/api/routes/admin/admin_images.py', '/api/admin/images', 'admin'),
    LocalApi('backend/api/routes/admin/admin_storage.py', '/api/admin/storage', 'admin'),
    LocalApi('backend/api/routes/admin/admin_jobs.py', '/api/admin/background-tasks', 'admin'),
    # Request DTOs and job/service owners stay in core.runtime; only HTTP moves.
    LocalApi('backend/api/routes/runtime/runtime_management.py', '/api/runtime', 'runtime'),
    LocalApi('backend/api/routes/runtime/cluster_services.py', '/api/cluster/services', 'cluster-services'),
    LocalApi('backend/api/routes/runtime/services.py', '/api/service-control', 'service-control'),
    LocalApi('backend/api/routes/ocr/service_ocr.py', '/api/services/ocr', 'services'),
    LocalApi('backend/api/routes/pokemon_tcg/pokemon_tcg.py', '/api/pokemon-tcg', 'pokemon-tcg'),
    # HTTP adapter only: lease persistence/locking and authentication stay shared.
    LocalApi('backend/api/routes/runtime/resource_leases.py', '/api/resource-leases', 'resource-leases'),
    # The host owns the diagnostic run and collector; only the HTTP adapter moves.
    LocalApi('backend/api/routes/runtime/browser_diagnostics.py', '/api/browser-diagnostics', 'browser-diagnostics'),
)


def locally_reloadable(relative_path: str) -> bool:
    return relative_path.replace('\\', '/').casefold() in ({source.casefold() for api in LOCAL_APIS for source in api.sources} | LOCAL_FUNCTION_SOURCES)


def read_through_data(relative_path: str) -> bool:
    """仅豁免已核验由提供方逐次读取的数据，不能按 JSON 扩展名忽略配置。

    作者库在每次连接时读取种子并核对版本；资料编辑不应中断 PDF 流等在途请求。
    """
    return relative_path.replace('\\', '/').casefold() == 'backend/core/paper_research/data/authors.json'


def independently_updated_source(relative_path: str) -> bool:
    """Audited Kernel-only source; Scheduler fingerprints and replaces idle Kernel.

    Web control/recognition does not import this gameplay implementation. A busy
    Kernel finishes its current Cell before the existing scheduler code-current
    gate loads the new generation. This is process replacement, not Python reload.
    Other tasks include Web-shared contracts and must not be broadly excluded.
    """
    return relative_path.replace("\\", "/").casefold() == (
        "backend/core/fanxiu/data_annotation/tasks/prayer_soul_upgrade.py"
    )
