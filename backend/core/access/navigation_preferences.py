"""Personal sidebar preferences, independent of the permission registry."""

from filelock import FileLock
from pydantic import BaseModel, ConfigDict, Field
from pyxllib.prog import read_json_state_dict, write_json_state

from backend.core.settings import get_settings


class NavigationPreferenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: str = Field(max_length=256, pattern=r"^(node|path):\S+$")
    title: str = Field(min_length=1, max_length=160)
    hidden: bool


def hidden_navigation(user_id: int, change: NavigationPreferenceChange | None = None) -> dict[str, str]:
    """Read or update one entry without overwriting another device's changes."""
    path = get_settings().data_dir / "navigation-preferences" / f"{user_id}.json"
    if change is None and not path.exists():
        return {}
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=5):
        items = dict(read_json_state_dict(path)) if path.exists() else {}
        if change is not None:
            if change.hidden:
                if change.key == "path:/system/my-account":
                    raise ValueError("我的账号不能隐藏")
                if len(items) >= 512 and change.key not in items:
                    raise ValueError("已达到个人菜单隐藏数量上限")
                items[change.key] = change.title
            else:
                items.pop(change.key, None)
            write_json_state(path, items)
    return items
