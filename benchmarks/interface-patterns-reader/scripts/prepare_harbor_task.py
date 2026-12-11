"""Stage the task materials into environment/ for the Docker build context.

Harbor tasks build their own image per task, and the build context is
``environment/``.  Materials live once at the package root; this copies them in
before a build and is safe to re-run.
"""
from __future__ import annotations

import shutil
import os
from pathlib import Path

HERE = Path(__file__).resolve()
PACKAGE = HERE.parents[1]
SOURCE = PACKAGE / "materials"
TARGET = PACKAGE / "task" / "environment" / "materials"
SOURCE_PDF = Path(os.environ.get(
    "INTERFACE_PATTERNS_PDF",
    r"C:\home\chenkunze\data\m2603codeyun\codepc_mf\pdf-documents\user_2"
    r"\4234852928ae49d2df87b328424e2fa4d5d6010ccd4a8627fdd4ef154a0b5995.pdf",
))
SOURCE_TARGET = PACKAGE / "task" / "environment" / "source"


def main() -> None:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(SOURCE, TARGET)
    SOURCE_TARGET.mkdir(parents=True, exist_ok=True)
    pdf = SOURCE_TARGET / "book.pdf"
    if SOURCE_PDF.exists():
        shutil.copyfile(SOURCE_PDF, pdf)
    elif not pdf.exists():
        (SOURCE_TARGET / "README.md").write_text(
            "原始 PDF 未随任务包提供。设置 INTERFACE_PATTERNS_PDF 后重新运行 prepare_harbor_task.py。\n",
            encoding="utf-8",
        )
    print(TARGET)
    print(SOURCE_TARGET)


if __name__ == "__main__":
    main()
