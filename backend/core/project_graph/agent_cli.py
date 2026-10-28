"""Public, selectively readable PG Agent context. Authentication stays local.

`context` reads a running task's connected index through the local API.
`overview` / `nodes` / `graph` / `node` read one graph directly from the local
database as its owner, with the same shapes as /files/{id}/agent/... (read-only).
"""
import argparse
import json
import sys
import urllib.parse


def read_graph(doc_id: int, render):
    """`render(entry, objects, collaborative, created, body)` under the graph owner's view."""
    from sqlmodel import Session
    from backend.api.project_graph_agent_view import body_reader
    from backend.api.project_graph_documents import graph_objects
    from backend.db import engine
    from backend.models import GraphResource, ResourceIdentity, User
    with Session(engine) as session:
        entry = session.get(GraphResource, doc_id)
        if not entry or entry.deleted or entry.kind != 'document':
            raise SystemExit(f'图文件不存在：{doc_id}')
        owner = session.get(User, entry.owner_id)
        objects, collaborative = graph_objects(session, entry)
        identity = session.get(ResourceIdentity, doc_id)
        created = int(identity.created_at * 1000) if identity else None
        return render(entry, objects, collaborative, created, body_reader(session, owner))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    context = commands.add_parser('context', help='Read the connected index, or one node body on demand')
    context.add_argument('doc_id', type=int)
    context.add_argument('task_id')
    context.add_argument('--node')
    overview = commands.add_parser('overview', help='Title, revision, size, agent instruction node and API list')
    overview.add_argument('doc_id', type=int)
    nodes = commands.add_parser('nodes', help='Node list with times, body size, degree and tags')
    nodes.add_argument('doc_id', type=int)
    nodes.add_argument('--sort', choices=['created_desc', 'created_asc', 'updated_desc'], default='created_desc')
    nodes.add_argument('--limit', type=int, default=50)
    nodes.add_argument('--offset', type=int, default=0)
    nodes.add_argument('-q', help='Substring of title or body')
    graph = commands.add_parser('graph', help='Nodes and directed edges; --format md prints an indented tree')
    graph.add_argument('doc_id', type=int)
    graph.add_argument('--format', choices=['json', 'md'], default='json')
    node = commands.add_parser('node', help='One node body, times and neighbours')
    node.add_argument('doc_id', type=int)
    node.add_argument('node_id')
    node.add_argument('--depth', type=int, choices=[0, 1, 2], default=0)
    args = parser.parse_args()

    if args.command == 'context':
        from backend.core.project_graph.agent_worker import task_api, materialize_body
        from backend.core.project_graph.agent_tasks import get_task
        task = get_task(args.doc_id, args.task_id)
        suffix = 'context' + ('?nodeId=' + urllib.parse.quote(args.node) if args.node else '')
        result = task_api(task, suffix)
        if args.node:
            result = {k: v for k, v in result.items() if k != 'details'} | materialize_body(result.get('details', []), args.task_id)
        print(json.dumps(result, ensure_ascii=False))
        return

    from backend.api.project_graph_agent_view import API_PREFIX, image_address
    from backend.core.project_graph import agent_view as view

    def render(entry, objects, collaborative, created, body):
        if args.command == 'overview':
            meta = {'id': entry.id, 'title': entry.title, 'revision': entry.revision,
                    'updatedAt': int(entry.updated_at * 1000), 'createdAt': created, 'collaborative': collaborative}
            return view.overview(objects, meta, body, f'{API_PREFIX}/{entry.id}/agent', created)
        if args.command == 'nodes':
            return view.node_list(objects, body, args.sort, args.limit, args.offset, args.q, created)
        if args.command == 'graph':
            return view.graph_markdown(objects, entry.title, created) if args.format == 'md' else view.graph(objects, created)
        result = view.node_detail(objects, args.node_id, body, image_address(entry.id), args.depth, created)
        if result is None:
            raise SystemExit(f'节点不存在：{args.node_id}')
        return result

    result = read_graph(args.doc_id, render)
    print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
