"""更新边界的唯一清单，由 Web 装配与开发文件监听共同使用。

仅审查过的无后台任务、无可变全局状态的单文件 API 可局部替换。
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


LOCAL_APIS = (
    LocalApi("backend/api/note_docs.py", "/api/note-docs", "note-docs"),
    LocalApi("backend/api/notes.py", "/api/notes", "notes"),
    LocalApi('backend/api/linux_do_books.py', '/api/linux-do-books', 'linux-do-books'),
    LocalApi('backend/api/pdf_documents.py', '/api/pdf-documents', 'pdf-documents'),
    LocalApi('backend/api/library_qa.py', '/api/library-qa', 'library-qa'),
    LocalApi('backend/api/skill_books.py', '/api/skill-books', 'skill-books'),
    LocalApi('backend/api/reader_workspace.py', '/api/reader-workspace', 'reader-workspace'),
    LocalApi('backend/api/library_annotations.py', '/api/library-annotations', 'library-annotations'),
    LocalApi('backend/api/library_reading_notes.py', '/api/library-reading-notes', 'library-reading-notes'),
    # Stateless adapters; shared stores, workers and auth retain their owners.
    LocalApi('backend/api/admin_downloads.py', '/api/admin-downloads', 'admin-downloads'),
    LocalApi('backend/api/admin_feature_access.py', '/api/admin/feature-access', 'admin-feature-access'),
    LocalApi('backend/api/proxy_traffic_audit.py', '/api/proxy-traffic-audit', 'proxy-traffic-audit'),
    LocalApi('backend/api/local_jobs.py', '/api/local-jobs', 'local-jobs'),
    LocalApi('backend/api/desktop_windows.py', '/api/desktop-windows', 'desktop-windows'),
    LocalApi('backend/api/resources.py', '/api/resources', 'resources'),
    LocalApi('backend/api/hardware_temperature.py', '/api/hardware-temperatures', 'hardware-temperatures'),
    LocalApi('backend/api/web_outline.py', '/api/web-outline', 'web-outline'),
    LocalApi('backend/api/notes_preparation.py', '/api/notes-preparation', 'notes-preparation'),
    LocalApi('backend/api/mystia.py', '/api/mystia', 'mystia'),
    LocalApi('backend/api/guigubahuang.py', '/api/guigubahuang', 'guigubahuang'),
    LocalApi('backend/api/volcano_princess.py', '/api/volcano-princess', 'volcano-princess'),
    LocalApi('backend/api/project_graph_runtime.py', '/api/project-graph/runtime', 'project-graph-runtime'),
    LocalApi('backend/api/common_sites.py', '/api/common-sites', 'common-sites'),
    LocalApi('backend/api/wechat_bots.py', '/api/wechat-bots', 'wechat-bots'),
    LocalApi('backend/api/admin_accounts.py', '/api/admin/accounts', 'admin'),
    LocalApi('backend/api/admin_images.py', '/api/admin/images', 'admin'),
    LocalApi('backend/api/admin_storage.py', '/api/admin/storage', 'admin'),
    LocalApi('backend/api/admin_jobs.py', '/api/admin/background-tasks', 'admin'),
    # Request DTOs and job/service owners stay in core.runtime; only HTTP moves.
    LocalApi('backend/api/runtime_management.py', '/api/runtime', 'runtime'),
    LocalApi('backend/api/cluster_services.py', '/api/cluster/services', 'cluster-services'),
    LocalApi('backend/api/services.py', '/api/service-control', 'service-control'),
    LocalApi('backend/api/service_ocr.py', '/api/services/ocr', 'services'),
    LocalApi('backend/api/pokemon_tcg.py', '/api/pokemon-tcg', 'pokemon-tcg'),
    # HTTP adapter only: lease persistence/locking and authentication stay shared.
    LocalApi('backend/api/resource_leases.py', '/api/resource-leases', 'resource-leases'),
    # The host owns the diagnostic run and collector; only the HTTP adapter moves.
    LocalApi('backend/api/browser_diagnostics.py', '/api/browser-diagnostics', 'browser-diagnostics'),
)


def locally_reloadable(relative_path: str) -> bool:
    return relative_path.replace('\\', '/').casefold() in {api.source.casefold() for api in LOCAL_APIS}


def read_through_data(relative_path: str) -> bool:
    """仅豁免已核验由提供方逐次读取的数据，不能按 JSON 扩展名忽略配置。

    作者库在每次连接时读取种子并核对版本；资料编辑不应中断 PDF 流等在途请求。
    """
    return relative_path.replace('\\', '/').casefold() == 'backend/core/paper_research/data/authors.json'
