"""Public, selectively readable PG Agent context. Authentication stays local."""
import argparse
import json
import sys
import urllib.parse

from backend.core.project_graph.agent_worker import task_api, materialize_body
from backend.core.project_graph.agent_tasks import get_task


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    context = commands.add_parser('context', help='Read the connected index, or one node body on demand')
    context.add_argument('doc_id', type=int)
    context.add_argument('task_id')
    context.add_argument('--node')
    args = parser.parse_args()
    task = get_task(args.doc_id, args.task_id)
    suffix = 'context' + ('?nodeId=' + urllib.parse.quote(args.node) if args.node else '')
    result = task_api(task, suffix)
    if args.node:
        result = {k: v for k, v in result.items() if k != 'details'} | materialize_body(result.get('details', []), args.task_id)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
