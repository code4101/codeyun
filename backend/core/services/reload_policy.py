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
    LocalApi('backend/api/pokemon_tcg.py', '/api/pokemon-tcg', 'pokemon-tcg'),
    # HTTP adapter only: lease persistence/locking and authentication stay shared.
    LocalApi('backend/api/resource_leases.py', '/api/resource-leases', 'resource-leases'),
)


def locally_reloadable(relative_path: str) -> bool:
    return relative_path.replace('\\', '/').casefold() in {api.source.casefold() for api in LOCAL_APIS}
