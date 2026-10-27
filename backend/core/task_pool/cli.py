"""Executor-facing task pool CLI (runs inside an attempt's native session).

``checkpoint --manifest <file> --operation-id ID --kind local|external
--phase intent|receipt|unknown [--status succeeded|failed]
[--evidence-file <UTF-8 text>]`` journals one operation through the public
``attempt_state.record_checkpoint`` (which owns the fence, guard and SQL).
The manifest is JSON ``{taskId, attempt, nonce}``. Prints one bounded JSON
line without the nonce. Exit codes: 0 recorded and allowed; 2 invalid input;
3 fenced (attempt no longer owns the task); 4 ``allowed: false`` (do not
perform the write); 1 internal error (no details echoed).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXIT_OK, EXIT_INTERNAL, EXIT_INVALID, EXIT_FENCED, EXIT_NOT_ALLOWED = 0, 1, 2, 3, 4
MAX_MANIFEST_BYTES = 4096
MAX_EVIDENCE_CHARS = 4000


def _manifest(path: str) -> tuple[str, int, str]:
    raw = Path(path).read_bytes()[:MAX_MANIFEST_BYTES + 1]
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError('manifest 过大')
    try:
        data = json.loads(raw.decode('utf-8'))
    except ValueError:
        raise ValueError('manifest 不是 UTF-8 JSON') from None
    task_id, attempt, nonce = (data.get(k) if isinstance(data, dict) else None for k in ('taskId', 'attempt', 'nonce'))
    if not (isinstance(task_id, str) and task_id and isinstance(nonce, str) and nonce
            and isinstance(attempt, int) and not isinstance(attempt, bool) and attempt > 0):
        raise ValueError('manifest 需要 taskId/attempt/nonce')
    return task_id, attempt, nonce


def _evidence(path: str | None) -> str:
    if not path:
        return ''
    with open(path, encoding='utf-8') as fh:
        text = fh.read(MAX_EVIDENCE_CHARS + 1)
    if len(text) > MAX_EVIDENCE_CHARS:
        raise ValueError(f'evidence 超过 {MAX_EVIDENCE_CHARS} 字，拒绝截断')
    return text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='task_pool')
    sub = parser.add_subparsers(dest='command', required=True)
    cp = sub.add_parser('checkpoint', help='记录当前 attempt 的一次操作 intent/receipt/unknown')
    cp.add_argument('--manifest', required=True)
    cp.add_argument('--operation-id', required=True)
    cp.add_argument('--kind', required=True, choices=('local', 'external'))
    cp.add_argument('--phase', required=True, choices=('intent', 'receipt', 'unknown'))
    cp.add_argument('--status', choices=('succeeded', 'failed'))
    cp.add_argument('--evidence-file')
    return parser


def main(argv=None, *, record=None, out=None) -> int:
    """Run the CLI; ``record`` defaults to ``attempt_state.record_checkpoint`` (inject for tests)."""
    out = out or sys.stdout
    args = _parser().parse_args(argv)

    def emit(code: int, payload: dict) -> int:
        out.write(json.dumps(payload, ensure_ascii=False) + '\n')
        return code

    from .attempt_state import AttemptFenced
    if record is None:
        from .attempt_state import record_checkpoint as record
    try:
        task_id, attempt, nonce = _manifest(args.manifest)
        evidence = _evidence(args.evidence_file)
        standing = record(task_id, attempt, nonce, args.operation_id, kind=args.kind, phase=args.phase,
                          status=args.status, evidence=evidence)
    except AttemptFenced:
        return emit(EXIT_FENCED, {'ok': False, 'error': 'fenced'})
    except (ValueError, OSError) as exc:
        message = str(exc)[:200] if isinstance(exc, ValueError) else '文件不可读'
        return emit(EXIT_INVALID, {'ok': False, 'error': 'invalid', 'message': message})
    except Exception:
        return emit(EXIT_INTERNAL, {'ok': False, 'error': 'internal'})
    receipt = {'ok': bool(standing['allowed']), 'taskId': task_id, 'attempt': attempt,
               **{k: standing[k] for k in ('operationId', 'kind', 'state', 'allowed', 'appended', 'pending')}}
    return emit(EXIT_OK if standing['allowed'] else EXIT_NOT_ALLOWED, receipt)


if __name__ == '__main__':
    sys.exit(main())
