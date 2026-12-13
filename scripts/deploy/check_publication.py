"""Reject private material before publishing Git objects.

Policies live in ignored plugin directories as publication-policy.json, with
``patterns`` (case-insensitive regular expressions) and an optional ``allow``
list. An allow entry names a path and the exact patterns that were reviewed as
non-private references in that file; omitting ``patterns`` allows every policy
pattern for that path. No policy contents or matched source lines are printed.
--staged checks the next commit; --refs checks every reachable blob, filename
and commit message, including deletions. The latter is intended for a local
pre-push hook, not only a HEAD scan.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
from pathlib import Path
import re
import subprocess
import sys


def git(*args: str) -> bytes:
    return subprocess.check_output(["git", *args])


def _allowed(path: str, matched: list[str], allow: list[dict]) -> bool:
    """Return true only when every matched policy pattern is reviewed for path."""
    for entry in allow:
        pattern = entry.get('path')
        if not isinstance(pattern, str) or not fnmatch.fnmatchcase(path, pattern):
            continue
        reviewed = entry.get('patterns')
        if reviewed is None or set(matched).issubset(reviewed):
            return True
    return False


def check(patterns: list[str], *, refs: list[str] | None = None,
          allow: list[dict] | None = None) -> list[str]:
    if not patterns:
        return []
    matcher = re.compile("|".join(f"(?:{pattern})" for pattern in patterns), re.I)
    regexes = [(pattern, re.compile(pattern, re.I)) for pattern in patterns]
    allow = allow or []
    objects: dict[str, str] = {}
    failures: list[str] = []
    if refs:
        for line in git("rev-list", "--objects", *refs).decode("utf-8", "replace").splitlines():
            oid, _, path = line.partition(" ")
            objects[oid] = path
        # Enumerate all changed paths once, including merge changes and root
        # trees. rev-list --objects alone lists only one path per shared blob.
        paths = git("log", "--format=", "--name-only", "-z", "--root", "--no-renames", "--diff-merges=first-parent", *refs)
        for path in paths.decode("utf-8", "replace").split("\0"):
            if not path:
                continue
            matched = [pattern for pattern, regex in regexes if regex.search(path)]
            if matched and not _allowed(path, matched, allow):
                failures.append("private filename in history")
                break
    else:
        for entry in git("ls-files", "--stage", "-z").decode("utf-8", "replace").split("\0"):
            if not entry:
                continue
            metadata, path = entry.split("\t", 1)
            _, oid, stage = metadata.split()
            if stage != "0":
                failures.append("unmerged index")
            matched = [pattern for pattern, regex in regexes if regex.search(path)]
            if matched and not _allowed(path, matched, allow):
                failures.append("private filename in index")
            objects[oid] = path
    with subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        assert process.stdin is not None and process.stdout is not None
        for oid, path in objects.items():
            process.stdin.write((oid + "\n").encode())
            process.stdin.flush()
            header = process.stdout.readline().split()
            if len(header) != 3:
                raise RuntimeError(f"Cannot inspect Git object {oid}")
            content = process.stdout.read(int(header[2]))
            process.stdout.read(1)
            kind = header[1]
            if kind == b"commit":
                content = content.partition(b"\n\n")[2]
            if kind in (b"blob", b"commit", b"tag"):
                text = content.decode("utf-8", "replace")
                if matcher.search(text):
                    matched = [pattern for pattern, regex in regexes if regex.search(text)]
                    if not _allowed(path, matched, allow):
                        failures.append(f"private {kind.decode()} {oid[:12]}")
        process.stdin.close()
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", action="append", type=Path)
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--refs", nargs="+")
    args = parser.parse_args()
    policies = args.policy
    if policies is None:
        root = Path(git("rev-parse", "--show-toplevel").decode().strip())
        policies = sorted((root / "backend/plugins/modules").glob("*/publication-policy.json"))
    policy_data = [json.loads(path.read_text(encoding="utf-8")) for path in policies]
    patterns = [pattern for data in policy_data for pattern in data["patterns"]]
    allow = [entry for data in policy_data for entry in data.get("allow", [])]
    failures = check(patterns, refs=args.refs, allow=allow)
    for failure in failures[:20]:
        print(failure, file=sys.stderr)
    print(f"Publication check: {len(policies)} policies; {len(failures)} violations")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
