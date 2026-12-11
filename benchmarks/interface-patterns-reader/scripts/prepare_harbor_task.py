"""Stage the task materials into environment/ for the Docker build context.

Harbor tasks build their own image per task, and the build context is
``environment/``.  Materials live once at the package root; this copies them in
before a build and is safe to re-run.
"""
from __future__ import annotations

import shutil
from pathlib import Path

HERE = Path(__file__).resolve()
PACKAGE = HERE.parents[1]
SOURCE = PACKAGE / "materials"
TARGET = PACKAGE / "task" / "environment" / "materials"


def main() -> None:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(SOURCE, TARGET)
    print(TARGET)


if __name__ == "__main__":
    main()
