"""Build and encode API documentation outside the serving event loop.

The host owns this endpoint, not a replaceable module. A build uses one route
snapshot; a concurrent API publication prevents that snapshot entering the live
cache. Existing requests may finish with their snapshot, just like API requests.
No worker is started at import: Starlette uses its existing sync endpoint pool.
"""
from copy import copy
import threading

from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route


def install_openapi_delivery(app: FastAPI) -> None:
    """Replace FastAPI's standard documentation endpoint, retaining its schema.

Call after route assembly. Custom OpenAPI implementations must provide their own
snapshot protocol; do not silently bypass them. Disabled docs remain disabled.
"""
    if not app.openapi_url:
        return
    if getattr(app.openapi, '__func__', None) is not FastAPI.openapi:
        raise ValueError('Custom OpenAPI generator requires an explicit snapshot contract')
    if getattr(app.state, 'openapi_delivery_installed', False):
        raise ValueError('OpenAPI delivery is already installed')
    if not hasattr(app.state, 'local_api_publish_lock'):
        app.state.local_api_publish_lock = threading.Lock()
    publication = app.state.local_api_publish_lock
    build_lock = threading.Lock()

    def deliver(request: Request):
        # Serialize cold builds, not health/business requests or API publication.
        with build_lock:
            with publication:
                root = request.scope.get('root_path', '').rstrip('/')
                if root and app.root_path_in_servers and not any(
                    server.get('url') == root for server in app.servers
                ):
                    app.servers.insert(0, {'url': root})
                    app.openapi_schema = None
                routes = app.router.routes
                schema = app.openapi_schema
                if schema is None:
                    snapshot = copy(app)
                    snapshot.router = copy(app.router)
                    snapshot.router.routes = list(routes)
                    snapshot.servers = list(app.servers)
                    snapshot.openapi_schema = None
            if schema is None:
                # Both Pydantic generation and JSON encoding run in this thread.
                schema = FastAPI.openapi(snapshot)
                with publication:
                    if app.router.routes is routes:
                        app.openapi_schema = schema
            return JSONResponse(schema)

    matches = [i for i, route in enumerate(app.router.routes)
               if getattr(route, 'path', None) == app.openapi_url]
    if len(matches) != 1:
        raise ValueError('Expected one host-owned OpenAPI route')
    routes = list(app.router.routes)
    routes[matches[0]] = Route(app.openapi_url, deliver, include_in_schema=False)
    app.router.routes = routes
    app.state.openapi_delivery_installed = True
