# CodeYun Bench · 界面设计模式素材包

《界面设计模式》（第2版，Jenifer Tidwell）的结构化素材，供评测任务直接读取。素材与 UI 无关，任何 harness 都可使用。

## 目录

```
materials/
  book.json           # 全书单一入口
  figures/5.4/        # 人工校订的插图
  figures/ocr/        # 从扫描件裁切的插图
reports/
  quality-report.json      # 统计与校验
  figure-manifest.json     # 每张图的来源页、裁切框、置信度
  figure-contact-sheet.html# 缩略图总览，人工检查裁切质量
  defects.internal.json    # 内部缺陷记录，不进入 materials
scripts/
  build_materials.py       # assemble / figures 两阶段构建
  render_contact_sheet.py  # 生成缩略图总览
```

## book.json

```
meta       书名、版本、作者、统计
chapters[] 11 章 -> sections[] -> patterns[]
appendices 前言与致谢、参考文献
```

模式有两种形态：`content` 五段结构（它是什么 / 什么时候使用 / 为什么使用 / 如何使用 / 示例），或 `raw` 短文。二者不会重复同一段文字。短篇的插图在 `rawFigures`，节的引导插图在 `introFigures`。

图注统一为 `{"caption": "...", "image": "figures/...", "confidence": "high|medium|missing"}`。`image` 为 `null` 时表示该图未能可靠裁切，图注仍保留。模式正文主图放在 `leadFigures`，固定位于「它是什么」之前；短篇插图在 `rawFigures`，节导语插图在 `introFigures`。附录有两种形态：`parts[]`（前言）或直接 `paras[]`（参考文献）。

## 数据事实

- 11 章、33 节、125 个模式；卷首 5 篇短文作为附录，不进入章节。
- 111 个模式为五段结构，14 个为短文。
- 263 条图注，250 张插图：5.4 的 41 张来自人工校订（含 12 张模式主图），其余 209 张按 OCR 图注位置从 PDF 裁切（3× 渲染）。
- 不含原书页码、印刷目录和 `原书 p.` 标注。

## 已知问题

- 13 条图注没有图：11 条裁切区域为空白（图在相邻页或跨页），2 条页面缺少可判定的正文流。记录在 `figure-manifest.json`，`confidence` 为 `missing`。
- 35 张为 `medium`：边界可能含少量留白或相邻元素，建议看 `figure-contact-sheet.html` 抽查。
- OCR 正文仍可能残留少量页眉页脚断句，属于原始扫描质量，未改写原文。

## 重新生成

```powershell
uv run python benchmarks/interface-patterns-reader/scripts/build_materials.py assemble
uv run python benchmarks/interface-patterns-reader/scripts/build_materials.py figures
uv run python benchmarks/interface-patterns-reader/scripts/render_contact_sheet.py
```

`assemble` 读取 `frontend/public/demo/interface-patterns/` 的现有数据；`figures` 通过本地后端 OCR 接口与 PyMuPDF 裁图，页级 OCR 结果缓存在 `reports/.cache/`。
