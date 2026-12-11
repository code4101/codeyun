"""Render reports/figure-contact-sheet.html for quick human review."""
from __future__ import annotations

import html
import json
from pathlib import Path

HERE = Path(__file__).resolve()
OUT = HERE.parents[1]
BOOK = json.loads((OUT / "materials/book.json").read_text(encoding="utf-8"))
MANIFEST = json.loads((OUT / "reports/figure-manifest.json").read_text(encoding="utf-8"))
INK = {(row.get("pattern"), row.get("caption")): row for row in MANIFEST}

rows = []
for chapter in BOOK["chapters"]:
    for section in chapter["sections"]:
        for pattern in section["patterns"]:
            for block in pattern["content"]:
                for figure in block.get("figures") or []:
                    rows.append((chapter["title"], pattern["id"], pattern["title"], figure))
            for figure in pattern.get("rawFigures") or []:
                rows.append((chapter["title"], pattern["id"], pattern["title"], figure))


def card(chapter: str, pattern_id: str, title: str, figure: dict) -> str:
    image = figure.get("image")
    confidence = figure.get("confidence", "")
    meta = INK.get((pattern_id, figure["caption"]), {})
    preview = (
        f'<img loading="lazy" src="../materials/{html.escape(image)}" alt="">'
        if image
        else '<div class="empty">无图</div>'
    )
    return (
        '<figure class="card ' + confidence + '">'
        + preview
        + f'<figcaption><b>{html.escape(pattern_id)}</b> {html.escape(title)}'
        + f'<small>{html.escape(chapter)} · {confidence}'
        + (f' · ink {meta.get("ink")}' if meta.get("ink") else "")
        + (f' · {meta.get("where")}' if meta.get("where") else "")
        + "</small>"
        + f'<span>{html.escape(figure["caption"])}</span></figcaption></figure>'
    )


page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>图表裁切检查</title>
<style>
body{margin:0;padding:24px;font:14px/1.5 -apple-system,"Segoe UI",sans-serif;background:#f6f6f4;color:#1d1d1f}
h1{font-size:18px;font-weight:600;margin:0 0 4px}
p.meta{margin:0 0 20px;color:#6b6b70;font-size:12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:16px}
.card{margin:0;background:#fff;border:1px solid #e5e5e2;border-radius:6px;overflow:hidden}
.card img{display:block;width:100%;height:auto;background:#fafafa}
.card .empty{height:120px;display:flex;align-items:center;justify-content:center;color:#999;background:#fafafa;font-size:12px}
figcaption{padding:8px 10px;font-size:12px;display:flex;flex-direction:column;gap:2px}
figcaption span{color:#666;font-size:11px}
figcaption small{color:#8a8a90;font-size:11px}
.card.medium{border-color:#e8d9b5}
.card.missing{border-color:#e5c3c3}
</style>
<h1>《界面设计模式》插图裁切检查</h1>
<p class="meta">共 __COUNT__ 张 · 无图 __EMPTY__ 张</p>
<div class="grid">__CARDS__</div>
</html>"""

cards = "\n".join(card(*row) for row in rows)
empty = sum(1 for row in rows if not row[3].get("image"))
(OUT / "reports/figure-contact-sheet.html").write_text(
    page.replace("__COUNT__", str(len(rows))).replace("__EMPTY__", str(empty)).replace("__CARDS__", cards),
    encoding="utf-8",
)
print(len(rows), empty)
