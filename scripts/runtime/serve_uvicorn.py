"""Queue incoming connections during a staged CodeYun worker's application startup."""
from __future__ import annotations

import argparse
import os
import socket


def main() -> None:
    import uvicorn

    # Explicit Uvicorn CLI overrides and multi-worker deployments keep their original entry.
    if any(key.startswith('UVICORN_') for key in os.environ) or os.environ.get('WEB_CONCURRENCY', '1') != '1':
        uvicorn.main()
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app')
    parser.add_argument('--host', required=True)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    config = uvicorn.Config(args.app, host=args.host, port=args.port)
    family = socket.AF_INET6 if ':' in args.host else socket.AF_INET
    # The kernel holds the original connections while imports and ASGI lifespan run.
    # Uvicorn starts reading them only after startup, preserving auth and write semantics.
    with socket.create_server((args.host, args.port), family=family, backlog=config.backlog) as listener:
        server = uvicorn.Server(config)
        server.run(sockets=[listener])
        if not server.started:
            raise SystemExit(3)


if __name__ == '__main__':
    main()
