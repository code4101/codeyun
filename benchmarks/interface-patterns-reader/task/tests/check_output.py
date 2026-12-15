"""Validate a generated static site against the task contract.

Checks cover structure, offline delivery and obvious contract violations.  They
are intentionally mechanical: visual quality is judged by humans, not here.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HTML_REF = re.compile(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", re.I)
EXTERNAL = re.compile(r"^(?:https?:)?//", re.I)


def check(output: Path) -> list[str]:
    failures: list[str] = []
    index = output / "index.html"
    if not index.is_file():
        return [f"缺少入口文件：{index}"]
    # A multi-file static site may keep index.html as a small shell and put
    # its content in sibling scripts/styles. Measure the delivered output
    # instead of requiring the entry HTML alone to be large.
    output_bytes = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    if output_bytes < 2000:
        failures.append(f"产物文件总量过小：{output_bytes} 字节")

    html = index.read_text(encoding="utf-8", errors="replace")
    references = HTML_REF.findall(html)
    external = [ref for ref in references if EXTERNAL.match(ref)]
    if external:
        failures.append("引用了外部网络资源：" + ", ".join(sorted(set(external))[:5]))

    for ref in references:
        if EXTERNAL.match(ref) or ref.startswith(("#", "data:", "javascript:", "mailto:", "tel:")):
            continue
        target = (output / ref.split("#", 1)[0].split("?", 1)[0]).resolve()
        if not target.exists():
            failures.append(f"引用的本地资源不存在：{ref}")

    if "原书 p." in html:
        failures.append("页面出现了原书页码标注")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", nargs="?", default="output")
    args = parser.parse_args()
    failures = check(Path(args.output))
    for failure in failures:
        print("FAIL", failure)
    if not failures:
        print("PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
