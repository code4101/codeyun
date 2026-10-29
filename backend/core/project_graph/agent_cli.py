"""Public, selectively readable PG Agent context. Authentication stays local.

`context` reads a running task's connected index through the local API.
`overview` / `nodes` / `graph` / `node` read one graph directly from the local
database as its owner, with the same shapes as /files/{id}/agent/... (read-only).
`add-node` / `edit-node` / `rm-node` / `add-edge` / `rm-edge` write as the graph
owner through the same server-side commit as the HTTP write endpoints.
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


def write_graph(doc_id: int, call):
    """`await call(api, session, owner)` with one agent write endpoint as the graph owner."""
    import asyncio
    from fastapi import HTTPException
    from sqlmodel import Session
    from backend.api import project_graph_agent_view as api
    from backend.db import engine
    from backend.models import GraphResource, User
    with Session(engine) as session:
        entry = session.get(GraphResource, doc_id)
        if not entry or entry.deleted or entry.kind != 'document':
            raise SystemExit(f'图文件不存在：{doc_id}')
        try:
            return asyncio.run(call(api, session, session.get(User, entry.owner_id)))
        except HTTPException as exc:
            raise SystemExit(f'{exc.status_code} {exc.detail}') from exc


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
    nodes.add_argument('--todo', action='store_true', help='Only nodes with a todo field')
    due = commands.add_parser('due', help='Due todos (status=todo, nextTime<=now) with prerequisite state')
    due.add_argument('doc_id', type=int)
    due.add_argument('--now', help='ISO time with timezone; default now')
    graph = commands.add_parser('graph', help='Nodes and directed edges; --format md prints an indented tree')
    graph.add_argument('doc_id', type=int)
    graph.add_argument('--format', choices=['json', 'md'], default='json')
    node = commands.add_parser('node', help='One node body, times and neighbours')
    node.add_argument('doc_id', type=int)
    node.add_argument('node_id')
    node.add_argument('--depth', type=int, choices=[0, 1, 2], default=0)
    add_node = commands.add_parser('add-node', help='Create a node; --body is Markdown or plain text')
    add_node.add_argument('doc_id', type=int)
    add_node.add_argument('title')
    add_node.add_argument('--body')
    add_node.add_argument('--parent', help='Parent node id: adds parent→new edge and places nearby')
    edit_node = commands.add_parser('edit-node', help='Change title and/or replace the whole body')
    edit_node.add_argument('doc_id', type=int)
    edit_node.add_argument('node_id')
    edit_node.add_argument('--title')
    edit_node.add_argument('--body')
    edit_node.add_argument('--todo', help='JSON todo patch, e.g. {"status": "done"}; null removes the todo')
    rm_node = commands.add_parser('rm-node', help='Delete a node and its edges')
    rm_node.add_argument('doc_id', type=int)
    rm_node.add_argument('node_id')
    add_edge = commands.add_parser('add-edge', help='Create a directed edge')
    add_edge.add_argument('doc_id', type=int)
    add_edge.add_argument('source')
    add_edge.add_argument('target')
    add_edge.add_argument('--label', default='')
    rm_edge = commands.add_parser('rm-edge', help='Delete an edge')
    rm_edge.add_argument('doc_id', type=int)
    rm_edge.add_argument('edge_id')
    for command in (add_node, edit_node, rm_node, add_edge, rm_edge):
        command.add_argument('--expected-revision', type=int, help='Fail with 409 unless the file is at this revision')
    args = parser.parse_args()

    writes = {
        'add-node': lambda api, s, u: api.agent_add_node(args.doc_id, api.AddNode(
            title=args.title, body=args.body, parentId=args.parent, expectedRevision=args.expected_revision), s, u),
        'edit-node': lambda api, s, u: api.agent_edit_node(args.doc_id, args.node_id, api.EditNode(
            title=args.title, body=args.body, expectedRevision=args.expected_revision,
            **({'todo': json.loads(args.todo)} if args.todo is not None else {})), s, u),
        'rm-node': lambda api, s, u: api.agent_remove_node(args.doc_id, args.node_id, args.expected_revision, s, u),
        'add-edge': lambda api, s, u: api.agent_add_edge(args.doc_id, api.AddEdge(
            source=args.source, target=args.target, label=args.label, expectedRevision=args.expected_revision), s, u),
        'rm-edge': lambda api, s, u: api.agent_remove_edge(args.doc_id, args.edge_id, args.expected_revision, s, u),
    }
    if args.command in writes:
        print(json.dumps(write_graph(args.doc_id, writes[args.command]), ensure_ascii=False, indent=2))
        return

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
            return view.node_list(objects, body, args.sort, args.limit, args.offset, args.q, created, args.todo)
        if args.command == 'due':
            from datetime import datetime, timezone
            from backend.core.project_graph import todos
            moment = todos.parse_time(args.now) if args.now else datetime.now(timezone.utc).astimezone()
            nodes, edges = view.split(objects, created)
            return {'now': moment.isoformat(), 'items': todos.due(nodes, edges, moment)}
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
