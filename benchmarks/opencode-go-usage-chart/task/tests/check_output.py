"""Validate a generated usage chart against the task contract.

Checks cover offline delivery and the mechanical parts of the chart contract:
three quota windows and dashed reference-line styling. Visual quality and data
accuracy are judged by humans.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HTML_REF = re.compile(r"""(?:src|href)\s*=\s*["']([^"']+)["']""", re.I)
EXTERNAL = re.compile(r"^(?:https?:)?//", re.I)
DASHED = re.compile(r"stroke-dasharray|strokeDasharray|borderDash|setLineDash|lineDash|dasharray", re.I)
CHART = re.compile(
    r"<svg\b|<canvas\b|getContext\s*\(|createElementNS\s*\(|new\s+Chart\s*\(|echarts|d3\.|plotly|highcharts",
    re.I,
)
WINDOWS = {
    "5 小时": re.compile(r"5\s*小时|rolling|5\s*h\b|5\s*[-–]?\s*hour", re.I),
    "每周": re.compile(r"每周|weekly", re.I),
    "每月": re.compile(r"每月|monthly", re.I),
}
TEXT_SUFFIXES = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".svg", ".txt"}
MAX_CHECK_BYTES = 4 * 1024 * 1024


def collect_text(output: Path) -> str:
    chunks: list[str] = []
    used = 0
    for path in sorted(output.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        data = path.read_bytes()
        remaining = MAX_CHECK_BYTES - used
        if remaining <= 0:
            break
        chunks.append(data[:remaining].decode("utf-8", errors="replace"))
        used += min(len(data), remaining)
    return "\n".join(chunks)


def check(output: Path) -> list[str]:
    failures: list[str] = []
    index = output / "index.html"
    if not index.is_file():
        return [f"缺少入口文件：{index}"]
    output_bytes = sum(path.stat().st_size for path in output.rglob("*") if path.is_file())
    if output_bytes < 4000:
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
        if not target.is_relative_to(output.resolve()) or not target.exists():
            failures.append(f"引用的本地资源不存在：{ref}")

    text = collect_text(output)
    for label, pattern in WINDOWS.items():
        if not pattern.search(text):
            failures.append(f"图表缺少“{label}”窗口")
    if not CHART.search(text):
        failures.append("未发现图表渲染（SVG、Canvas 或图表库）")
    if not DASHED.search(text):
        failures.append("未发现虚线样式（基准虚线）")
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
