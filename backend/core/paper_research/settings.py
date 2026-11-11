"""论文调研的独立数据边界；CodeHub 只用于首次迁移，运行不依赖源服务。"""
from dataclasses import dataclass
from pathlib import Path
from backend.core.settings import get_settings as host_settings


@dataclass(frozen=True)
class ResearchSettings:
    data_dir: Path
    projects_dir: Path


def get_settings() -> ResearchSettings:
    root = host_settings().data_dir / 'paper-research'
    return ResearchSettings(data_dir=root, projects_dir=root / 'projects')


PLAN = Path(__file__).parent / 'data' / 'material-plan.json'
PROBLEM_MAP = PLAN.with_name('problem-map.json')
