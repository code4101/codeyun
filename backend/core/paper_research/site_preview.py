"""Computer Use 题包仿真站预览：用题包自带的 environment/site/Dockerfile 起容器，和测评时跑的是同一份。

- 镜像 tag = cu-preview-<题包>:<site 目录内容 hash>，内容没变就复用；底座镜像（FROM cu-base:N）缺了就用 environment/base.Dockerfile 现建。
- 容器 cu-preview-<题包>，--rm，只映射到 127.0.0.1 的随机端口，打 label codeyun.cu-preview=<题包>。
- 仿真站数据在容器内存里，reset = 删容器重起，回到初始数据。
- 心跳记在 <data_dir>/computer-use/site-preview/heartbeats.json；reap 停掉超过 IDLE_SECONDS 没心跳的，且最多留 MAX_PREVIEWS 个。
后端经 request() 异步起（在后台线程里建镜像、起容器，先回 building / starting），CLI：start/stop/reset/list/reap。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from urllib.request import urlopen

LABEL = "codeyun.cu-preview"
HASH_LABEL = "codeyun.cu-preview.hash"
IDLE_SECONDS = 30 * 60
MAX_PREVIEWS = 3
DOCKER_BIN = "/Applications/Docker.app/Contents/Resources/bin"


def state_dir() -> Path:
    from backend.core.paper_research.settings import get_settings
    base = str(get_settings().data_dir)
    d = Path(base) / "computer-use" / "site-preview"
    d.mkdir(parents=True, exist_ok=True)
    return d


def docker_env() -> dict[str, str]:
    """launchd 下的后端 PATH 里可能没有 docker，补上 Docker Desktop 的 bin 和 socket。"""
    env = dict(os.environ)
    env["PATH"] = DOCKER_BIN + os.pathsep + env.get("PATH", os.defpath)
    sock = Path.home() / ".docker/run/docker.sock"
    if "DOCKER_HOST" not in env and sock.exists():
        env["DOCKER_HOST"] = "unix://" + str(sock)
    return env


def docker(*args: str, timeout: float = 60, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["docker", *args], env=docker_env(), capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"docker {args[0]} 失败：{(proc.stderr or proc.stdout).strip()[-2000:]}")
    return proc


# ---------- 题包信息 ----------

def site_hash(site: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(site.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store":
            h.update(p.relative_to(site).as_posix().encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()[:12]


def site_port(site: Path) -> int:
    text = (site / "Dockerfile").read_text(encoding="utf-8")
    m = re.search(r"--port\W+(\d+)", text) or re.search(r"^EXPOSE\s+(\d+)", text, re.M)
    return int(m.group(1)) if m else 8080


def base_image(site: Path) -> str:
    m = re.search(r"^FROM\s+(\S+)", (site / "Dockerfile").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def container_name(name: str) -> str:
    return f"cu-preview-{name}"


# ---------- 容器 ----------

def running() -> dict[str, dict]:
    """在跑的预览容器：题包名 -> {hash, port}。"""
    fmt = '{{.Label "%s"}}\t{{.Label "%s"}}\t{{.Ports}}' % (LABEL, HASH_LABEL)
    out = docker("ps", "--filter", f"label={LABEL}", "--format", fmt).stdout
    result = {}
    for line in out.splitlines():
        name, digest, ports = (line.split("\t") + ["", ""])[:3]
        m = re.search(r"127\.0\.0\.1:(\d+)->", ports)
        result[name] = {"hash": digest, "port": int(m.group(1)) if m else None}
    return result


def image_tag(name: str, site: Path) -> str:
    return f"cu-preview-{name.lower()}:{site_hash(site)}"


def has_image(tag: str) -> bool:
    return docker("image", "inspect", tag, check=False).returncode == 0


def ensure_image(name: str, site: Path) -> str:
    tag = image_tag(name, site)
    if has_image(tag):
        return tag
    base = base_image(site)
    base_file = site.parent / "base.Dockerfile"
    if base and docker("image", "inspect", base, check=False).returncode != 0 and base_file.is_file():
        docker("build", "-t", base, "-f", str(base_file), str(site.parent), timeout=3600)
    docker("build", "-t", tag, str(site), timeout=1800)
    return tag


def responds(port: int, path: str = "/") -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}{path}", timeout=1.5):
            return True
    except Exception as exc:  # noqa: BLE001 —— 4xx/5xx 也说明服务起来了
        return getattr(exc, "code", None) is not None


def stop(name: str) -> None:
    docker("rm", "-f", container_name(name), check=False)


def start(name: str, site: Path, entry: str = "/", reset: bool = False) -> int:
    """同步起（或复用）预览，返回本机端口。"""
    digest = site_hash(site)
    cur = running().get(name)
    if cur and not reset and cur["hash"] == digest and cur["port"] and responds(cur["port"], entry):
        heartbeat(name)
        return cur["port"]
    tag = ensure_image(name, site)
    stop(name)
    docker("run", "-d", "--rm", "--name", container_name(name), "--label", f"{LABEL}={name}",
           "--label", f"{HASH_LABEL}={digest}", "-p", f"127.0.0.1::{site_port(site)}", tag)
    heartbeat(name)
    port = running().get(name, {}).get("port")
    for _ in range(120):
        if port and responds(port, entry):
            reap()
            return port
        if name not in running():
            raise RuntimeError("仿真站容器启动后退出了")
        time.sleep(0.25)
    raise RuntimeError("仿真站 30 秒内没有响应")


# ---------- 心跳与回收 ----------

def _beats_file() -> Path:
    return state_dir() / "heartbeats.json"


_beats_lock = threading.Lock()


def load_beats() -> dict[str, float]:
    try:
        return json.loads(_beats_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def heartbeat(name: str) -> None:
    with _beats_lock:
        beats = load_beats()
        beats[name] = time.time()
        _beats_file().write_text(json.dumps(beats, ensure_ascii=False, indent=1), encoding="utf-8")


def choose_reap(beats: dict[str, float], names: list[str], now: float,
                idle: float = IDLE_SECONDS, limit: int = MAX_PREVIEWS) -> list[str]:
    """该停的预览：超过 idle 秒没心跳的（没记录算最久），剩下超过 limit 个就停最久没看的。"""
    stale = [n for n in names if now - beats.get(n, 0) > idle]
    alive = sorted((n for n in names if n not in stale), key=lambda n: beats.get(n, 0), reverse=True)
    return stale + alive[limit:]


def reap(idle: float = IDLE_SECONDS, limit: int = MAX_PREVIEWS) -> list[str]:
    names = list(running())
    victims = [n for n in choose_reap(load_beats(), names, time.time(), idle, limit) if n not in _jobs]
    for n in victims:
        stop(n)
    with _beats_lock:
        beats = load_beats()
        kept = {n: t for n, t in beats.items() if n in names and n not in victims or n in _jobs}
        if kept != beats:
            _beats_file().write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")
    return victims


# ---------- 后端用：异步起，先回“构建中” ----------

_jobs: dict[str, threading.Thread] = {}
_errors: dict[str, str] = {}
_job_status: dict[str, str] = {}
_jobs_lock = threading.Lock()


def request(name: str, site: Path, entry: str = "/", reset: bool = False) -> dict:
    """返回 {status: ready, port} / {status: building（要建镜像）| starting} / {status: error, detail}。"""
    with _jobs_lock:
        if name in _jobs:
            return {"status": _job_status.get(name, "starting")}
        if name in _errors and not reset:
            return {"status": "error", "detail": _errors.pop(name)}
        _errors.pop(name, None)
    if not reset:
        cur = running().get(name)
        if cur and cur["port"] and cur["hash"] == site_hash(site) and responds(cur["port"], entry):
            heartbeat(name)
            return {"status": "ready", "port": cur["port"]}

    def work() -> None:
        try:
            start(name, site, entry, reset)
        except Exception as exc:  # noqa: BLE001 —— 错误留给下一次轮询返回
            _errors[name] = str(exc)
        finally:
            with _jobs_lock:
                _jobs.pop(name, None)
                _job_status.pop(name, None)

    status = "starting" if has_image(image_tag(name, site)) else "building"
    with _jobs_lock:
        if name in _jobs:
            return {"status": _job_status.get(name, "starting")}
        _job_status[name] = status
        _jobs[name] = threading.Thread(target=work, name=f"cu-preview-{name}", daemon=True)
        _jobs[name].start()
    return {"status": status}


# ---------- CLI ----------

def find_task(name: str) -> Path:
    p = Path(name).expanduser()
    if (p / "environment" / "site" / "Dockerfile").is_file():
        return p
    root = Path(os.environ.get("CODEHUB_PROJECTS_DIR") or Path.home() / "data").expanduser() / "m2610computeruse"
    for d in (root / "tasks" / name, root / "local-eval" / "tasks" / name):
        if (d / "environment" / "site" / "Dockerfile").is_file():
            return d
    raise SystemExit(f"找不到带 environment/site/Dockerfile 的题包：{name}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("cmd", choices=["start", "stop", "reset", "list", "reap"])
    ap.add_argument("task", nargs="?", help="题包名或目录（start/stop/reset）")
    ap.add_argument("--idle", type=float, default=IDLE_SECONDS, help="reap：多少秒没心跳算闲置")
    args = ap.parse_args()
    if args.cmd == "list":
        beats, now = load_beats(), time.time()
        for n, info in running().items():
            ago = f"{(now - beats[n]) / 60:.0f} 分钟前" if n in beats else "无心跳"
            print(f"{n}\thttp://127.0.0.1:{info['port']}/\t{info['hash']}\t最后查看 {ago}")
    elif args.cmd == "reap":
        print("已停：", ", ".join(reap(args.idle)) or "无")
    elif not args.task:
        ap.error("要给题包名")
    elif args.cmd == "stop":
        stop(Path(args.task).name)
    else:
        task = find_task(args.task)
        port = start(task.name, task / "environment" / "site", reset=args.cmd == "reset")
        print(f"http://127.0.0.1:{port}/")


if __name__ == "__main__":
    main()
