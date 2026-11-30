from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import posixpath
import re
import secrets
import shlex
import socket
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from backend.core.runtime.frontend_delta import MANIFEST, available_manifest_program, delta_program, dist_manifest, manifest_delta, precompress, write_delta_zip, capture_frontend_compression
from backend.core.services.launcher import apply_background_node_env, node_script_command, run_quiet
from backend.core.settings import ROOT_DIR, get_settings


PUBLIC_FRONTEND_DEPLOY_TASK_KEY = "public_frontend_deploy"
PUBLIC_FRONTEND_DEPLOY_TITLE = "公网前端发布"

FRONTEND_INCLUDE_ROOTS = (
    "src",
    "attendance-feedback",
    "public",
    "tooling",
    "offline-library",
)
FRONTEND_INCLUDE_FILES = (
    "index.html",
    "package.json",
    "package-lock.json",
    "vite.config.ts",
    "tsconfig.json",
    "tsconfig.app.json",
    "tsconfig.node.json",
)
FRONTEND_EXCLUDED_DIRS = {
    ".codeyun-state",
    ".vite",
    "dist",
    "node_modules",
}
FRONTEND_EXCLUDED_FILES = {
    "src/components.d.ts",
    "src/auto-imports.d.ts",
    "components.d.ts",
    "auto-imports.d.ts",
}


class PublicFrontendDeployError(RuntimeError):
    pass


def _load_env_file() -> None:
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    load_dotenv(ROOT_DIR.parent / "xlproject" / ".env")
    load_dotenv(ROOT_DIR / ".env")


def _shared_ssh_password(username: str) -> str | None:
    """Read a shared SSH credential from XL_SERVICES."""
    try:
        from pyxllib.prog.xlenv import XlHosts
    except (ImportError, ModuleNotFoundError):
        return None

    try:
        services = XlHosts.get_df("XL_SERVICES")
    except (AssertionError, KeyError, TypeError, ValueError):
        return None
    passwords = {
        str(accounts[username])
        for accounts in services.loc[services["service"].eq("ssh"), "accounts"]
        if isinstance(accounts, dict) and accounts.get(username)
    }
    return passwords.pop() if len(passwords) == 1 else None


def _state_path() -> Path:
    return (get_settings().data_dir / "deploy" / "public_frontend_deploy_state.json").resolve(strict=False)


LOCK_WAIT_SECONDS = 1800.0
LOCK_STALE_SECONDS = 3600.0
LOCK_POLL_SECONDS = 2.0


def _lock_path() -> Path:
    return _state_path().with_name("public_frontend_deploy.lock")


def _lock_is_stale(path: Path) -> bool:
    """A lock whose owner process is gone, or older than any real build+upload."""
    try:
        owner = json.loads(path.read_text(encoding="utf-8") or "{}")
        age = time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        owner, age = {}, LOCK_STALE_SECONDS + 1
    if age > LOCK_STALE_SECONDS:
        return True
    pid = owner.get("pid") if isinstance(owner, dict) else None
    if isinstance(pid, int):
        import psutil
        return not psutil.pid_exists(pid)
    return False


@contextlib.contextmanager
def _deploy_lock(timeout_seconds: float | None = None, *, poll_seconds: float | None = None):
    """Exclusive build+deploy: concurrent vite builds share frontend/dist and the
    remote release switch. Yields True when it had to wait for another run."""
    path = _lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + (LOCK_WAIT_SECONDS if timeout_seconds is None else timeout_seconds)
    token = f"{os.getpid()}:{time.time_ns()}"
    waited = False
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _lock_is_stale(path):
                _append_log("清理陈旧的公网前端发布锁", [str(path)])
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                continue
            if time.monotonic() >= deadline:
                raise PublicFrontendDeployError(f"另一个公网前端发布仍在进行，等待超时：{path}")
            if not waited:
                _append_log('等待当前前端发布结束')
            waited = True
            time.sleep(LOCK_POLL_SECONDS if poll_seconds is None else poll_seconds)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump({"pid": os.getpid(), "token": token, "acquired_at": _now_text()}, file)
        break
    try:
        yield waited
    finally:
        with contextlib.suppress(OSError, ValueError):
            if json.loads(path.read_text(encoding="utf-8")).get("token") == token:
                path.unlink()


def _log_path() -> Path:
    return (get_settings().data_dir / "logs" / "public-frontend-deploy.log").resolve(strict=False)


def _frontend_dir() -> Path:
    return (ROOT_DIR / "frontend").resolve(strict=False)


def _dist_dir() -> Path:
    return (_frontend_dir() / "dist").resolve(strict=False)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def _now_text() -> str:
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _new_release_id(now: dt.datetime | None = None) -> str:
    """Microsecond prefix keeps releases sortable; the suffix breaks exact ties."""
    return (now or dt.datetime.now()).strftime("%Y%m%d%H%M%S%f") + "-" + secrets.token_hex(3)


def _lingnet_web_dir() -> Path:
    # 与 frontend/vite.config.ts 的 @lingnet 别名解析一致
    raw = os.environ.get("CODEYUN_LINGNET_WEB") or "../../lingnet/lingnet/web"
    return (_frontend_dir() / raw).resolve(strict=False)


def _frontend_input_key(path: Path, frontend_dir: Path) -> str:
    try:
        return path.relative_to(frontend_dir).as_posix()
    except ValueError:
        return path.resolve(strict=False).as_posix()


def _iter_frontend_inputs() -> list[Path]:
    frontend_dir = _frontend_dir()
    files: list[Path] = []
    for relative_root in FRONTEND_INCLUDE_ROOTS:
        root = frontend_dir / relative_root
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            relative_parts = path.relative_to(frontend_dir).parts
            relative_path = path.relative_to(frontend_dir).as_posix()
            if any(part in FRONTEND_EXCLUDED_DIRS for part in relative_parts):
                continue
            if relative_path in FRONTEND_EXCLUDED_FILES:
                continue
            files.append(path)
    for relative_file in FRONTEND_INCLUDE_FILES:
        path = frontend_dir / relative_file
        if path.is_file():
            files.append(path)
    # 论文配色与后端补全调度共用目录规则；规则变化也必须触发前端重建。
    venue_policy = frontend_dir.parent / "backend/core/paper_research/data/venue-ranks.json"
    if venue_policy.is_file():
        files.append(venue_policy)
    lingnet_web = _lingnet_web_dir()
    if lingnet_web.is_dir():
        for directory, subdirs, names in os.walk(lingnet_web):
            root = Path(directory)
            excluded = {"node_modules", "__pycache__"}
            if root == lingnet_web:
                # Vite aliases the standalone fallback entry points to host components.
                excluded.add("standalone")
            subdirs[:] = [name for name in subdirs if name not in excluded]
            files.extend(path for name in names if name not in excluded and (path := root / name).is_file())
    return sorted(set(files), key=lambda item: _frontend_input_key(item, frontend_dir))


PLUGIN_PRODUCTS = "public/plugins/"


def compute_frontend_fingerprint(*, exclude_plugins: bool = False, include_files: bool = False) -> dict[str, Any]:
    """`exclude_plugins`: the site sources only (prebuilt plugin products under public/plugins
    are copied verbatim, so a plugin-only change needs no vite build).

    Hash file contents rather than mtimes. Build/export tools may rewrite identical
    plugin products with a new timestamp; treating that as a source change would
    start another full build immediately after the previous release.
    """
    frontend_dir = _frontend_dir()
    digest = hashlib.sha256()
    file_count = 0
    total_size = 0
    newest_mtime = 0.0
    file_fingerprints = {}
    for path in _iter_frontend_inputs():
        stat = path.stat()
        relative = _frontend_input_key(path, frontend_dir)
        if exclude_plugins and relative.startswith(PLUGIN_PRODUCTS):
            continue
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        file_digest = hashlib.sha256() if include_files else None
        with path.open("rb") as file:
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(chunk)
                if file_digest is not None:
                    file_digest.update(chunk)
        if file_digest is not None:
            file_fingerprints[relative] = file_digest.hexdigest()
        digest.update(b"\n")
        file_count += 1
        total_size += int(stat.st_size)
        newest_mtime = max(newest_mtime, float(stat.st_mtime))
    return {
        **({'files': file_fingerprints} if include_files else {}),
        "fingerprint": digest.hexdigest(),
        "file_count": file_count,
        "total_size": total_size,
        "newest_mtime": newest_mtime,
        "newest_mtime_text": (
            dt.datetime.fromtimestamp(newest_mtime).replace(microsecond=0).isoformat(sep=" ")
            if newest_mtime
            else ""
        ),
    }


def _append_log(title: str, lines: list[str] | None = None) -> None:
    log_path = _log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8", errors="replace") as file:
        file.write(f"\n[{_now_text()}] {title}\n")
        for line in lines or []:
            file.write(f"{line}\n")


def _build_frontend(timeout_seconds: float = 300.0) -> None:
    log_path = _log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    # 自动发布不继承手工终端临时设置；大项目的 Vite 构建需要显式堆上限。
    node_options = env.get('NODE_OPTIONS', '')
    if not re.search(r'--max[-_]old[-_]space[-_]size(?:[=\s]|$)', node_options):
        env['NODE_OPTIONS'] = f'{node_options} --max-old-space-size=8192'.strip()
    apply_background_node_env(env, root_dir=ROOT_DIR)
    vite_entry = _frontend_dir() / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite_entry.is_file():
        raise PublicFrontendDeployError(f"前端构建失败：缺少 Vite 入口 {vite_entry}，请先安装前端依赖。")
    command = node_script_command(vite_entry, "build", "--manifest")
    with log_path.open("ab") as log_file:
        log_file.write(f"\n[{_now_text()}] node vite.js build --manifest\n".encode("utf-8"))
        log_file.flush()
        try:
            result = run_quiet(
                command,
                cwd=os.fspath(_frontend_dir()),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                timeout=max(1.0, float(timeout_seconds)),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PublicFrontendDeployError(f"前端构建失败：{exc}") from exc
    if result.returncode != 0:
        raise PublicFrontendDeployError(f"前端构建失败，退出码 {result.returncode}，请查看日志：{log_path}")
    _validate_frontend_build()


def _validate_frontend_build() -> None:
    """Do not let a chunking change publish eager feature bundles or invalid CSS."""
    tests = [path for name in ('startupBundle.test.mjs', 'viewportUnitFallback.test.mjs', 'publicViewportFallback.test.mjs')
             if (path := _frontend_dir() / 'tests' / name).is_file()]
    if tests:
        node = node_script_command(_frontend_dir() / 'node_modules/vite/bin/vite.js')[0]
        env = os.environ.copy()
        env.update({'CODEYUN_VERIFY_BUILD': '1', 'npm_lifecycle_event': 'test:viewport-build'})
        with _log_path().open('ab') as output:
            run_quiet([node, '--test', *(str(path) for path in tests)], cwd=str(_frontend_dir()),
                      stdout=output, stderr=subprocess.STDOUT, env=env, check=True, timeout=60)


def _create_dist_zip(release_id: str) -> Path:
    dist_dir = _dist_dir()
    if not (dist_dir / "index.html").is_file():
        raise PublicFrontendDeployError("前端构建产物缺少 index.html，取消上传。")
    assets_dir = dist_dir / "assets"
    if not assets_dir.is_dir() or not any(assets_dir.iterdir()):
        raise PublicFrontendDeployError("前端构建产物缺少 assets，取消上传。")
    zip_path = Path(tempfile.gettempdir()) / f"codeyun-frontend-dist-{release_id}.zip"
    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in dist_dir.rglob("*"):
                if path.is_file() and path.name != MANIFEST:
                    archive.write(path, path.relative_to(dist_dir).as_posix())
            # The next deploy diffs against this release (incremental upload).
            archive.writestr(MANIFEST, json.dumps(dist_manifest(dist_dir), sort_keys=True))
    except BaseException:
        zip_path.unlink(missing_ok=True)
        raise
    return zip_path


def _manifest_cache_path() -> Path:
    return (get_settings().data_dir / "state" / "public_frontend_manifest_cache.json").resolve(strict=False)


def _sync_plugin_products() -> int:
    """Mirror plugin assets and apply the iframe transformation from Vite."""
    import shutil
    source, target = _frontend_dir() / "public" / "plugins", _dist_dir() / "plugins"
    wanted = {path.relative_to(source).as_posix() for path in source.rglob("*") if path.is_file()} if source.is_dir() else set()
    copied = 0
    for name in wanted:
        src, dst = source / name, target / name
        if dst.is_file() and dst.stat().st_size == src.stat().st_size and dst.stat().st_mtime_ns == src.stat().st_mtime_ns:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied += 1
    if target.is_dir():
        for path in target.rglob("*"):
            # Precompressed siblings are kept here and pruned with their source by precompress().
            if path.is_file() and path.suffix not in (".gz", ".br") and path.relative_to(target).as_posix() not in wanted:
                path.unlink()
    if "project-graph/embed.html" in wanted:
        command = node_script_command(_frontend_dir() / "tooling/syncPublicViewportFallback.mts", str(_dist_dir()))
        run_quiet(command, cwd=str(_frontend_dir()), check=True, timeout=30)
    return copied


@contextlib.contextmanager
def _step(timings: dict[str, float], name: str):
    started = time.monotonic()
    try:
        yield
    finally:
        timings[name] = round(time.monotonic() - started, 1)


def _ssh_config() -> dict[str, Any]:
    _load_env_file()
    host = os.getenv("YUN_SERVER_HOST") or "code4101.com"
    port = int(os.getenv("YUN_SERVER_PORT") or "22")
    username = os.getenv("YUN_USER_CHENKUNZE") or os.getenv("YUN_SERVER_USER") or "chenkunze"
    password = (
        os.getenv("YUN_USER_PASS_CHENKUNZE")
        or os.getenv("YUN_SERVER_PASS")
        or _shared_ssh_password(username)
    )
    direct_interface_text = (os.getenv("YUN_SERVER_DIRECT_INTERFACE_INDEX") or "").strip()
    if not password:
        raise PublicFrontendDeployError(
            "未能从共享环境配置的 XL_SERVICES 读取公网服务器 SSH 凭据，无法上传前端 dist。"
        )
    direct_interface_index: int | None = None
    if direct_interface_text:
        try:
            direct_interface_index = int(direct_interface_text)
        except ValueError as exc:
            raise PublicFrontendDeployError(
                "YUN_SERVER_DIRECT_INTERFACE_INDEX 必须是 Windows 网络接口索引。"
            ) from exc
        if direct_interface_index <= 0:
            raise PublicFrontendDeployError("YUN_SERVER_DIRECT_INTERFACE_INDEX 必须大于 0。")
    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "direct_interface_index": direct_interface_index,
    }


def _open_direct_socket(host: str, port: int, interface_index: int, timeout: float = 15.0) -> socket.socket:
    """Open an IPv4 TCP socket pinned to a Windows egress interface.

    Paramiko does not use HTTP proxy environment variables, but a system-level
    TUN adapter can still capture its TCP route. IP_UNICAST_IF (31) makes the
    route choice explicit for this one SSH connection.
    """
    if os.name != "nt":
        raise PublicFrontendDeployError(
            "YUN_SERVER_DIRECT_INTERFACE_INDEX 当前只支持 Windows；请移除此配置或实现对应平台路由。"
        )
    try:
        addresses = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except OSError as exc:
        raise PublicFrontendDeployError(f"无法解析 yun 服务器地址：{exc}") from exc
    if not addresses:
        raise PublicFrontendDeployError("无法解析 yun 服务器的 IPv4 地址。")

    errors: list[str] = []
    for family, socktype, protocol, _canonical_name, sockaddr in addresses:
        direct_socket = socket.socket(family, socktype, protocol)
        try:
            direct_socket.settimeout(max(1.0, float(timeout)))
            direct_socket.setsockopt(socket.IPPROTO_IP, 31, socket.htonl(interface_index))
            direct_socket.connect(sockaddr)
            return direct_socket
        except OSError as exc:
            errors.append(str(exc))
            direct_socket.close()
    detail = errors[-1] if errors else "未知错误"
    raise PublicFrontendDeployError(
        f"通过 Windows 网络接口 {interface_index} 直连 yun 服务器失败：{detail}"
    )


def _run_ssh(client: Any, command: str, *, sudo: bool = False, password: str = "", timeout: float = 120.0) -> tuple[str, str]:
    full_command = command
    if sudo:
        full_command = "sudo -S -p '' bash -lc " + shlex.quote(command)
    stdin, stdout, stderr = client.exec_command(full_command, timeout=timeout)
    if sudo:
        stdin.write(password + "\n")
        stdin.flush()
    out = stdout.read().decode("utf-8", errors="replace")
    err = stderr.read().decode("utf-8", errors="replace")
    code = stdout.channel.recv_exit_status()
    if code != 0:
        raise PublicFrontendDeployError(f"远端命令失败：{command}\n{err or out}".strip())
    return out, err


CONNECT_ATTEMPTS, CONNECT_RETRY_SECONDS = 3, 5.0
UPLOAD_CHUNK_BYTES = 4 * 1024 * 1024
UPLOAD_CHUNK_ATTEMPTS = 4


def _upload_file_chunked(config: dict[str, Any], local_path: Path, remote_path: str) -> None:
    """Upload a large release in short-lived, verified chunks.

    The yun SSH gateway closes long single-file transfers. Each chunk uses a
    fresh connection, is retried independently and is removed on failure so a
    later retry cannot concatenate stale bytes.
    """
    import paramiko

    total_size = local_path.stat().st_size
    offsets = list(range(0, total_size, UPLOAD_CHUNK_BYTES)) or [0]
    part_paths = [f"{remote_path}.part{index:04d}" for index in range(len(offsets))]
    assembly_path = f"{remote_path}.assembling"

    def open_client() -> Any:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        direct_socket: socket.socket | None = None
        try:
            interface_index = config.get("direct_interface_index")
            if interface_index is not None:
                direct_socket = _open_direct_socket(
                    str(config["host"]), int(config["port"]), int(interface_index), timeout=15
                )
            client.connect(
                str(config["host"]),
                port=int(config["port"]),
                username=str(config["username"]),
                password=str(config["password"]),
                timeout=15,
                banner_timeout=15,
                auth_timeout=15,
                channel_timeout=30,
                allow_agent=False,
                look_for_keys=False,
                sock=direct_socket,
            )
            transport = client.get_transport()
            if transport is not None:
                transport.set_keepalive(20)
            return client
        except BaseException:
            client.close()
            if direct_socket is not None:
                direct_socket.close()
            raise

    def clean_remote_temporary() -> None:
        command = "rm -f " + " ".join(shlex.quote(item) for item in [*part_paths, assembly_path, remote_path])
        try:
            client = open_client()
            try:
                _run_ssh(client, command, timeout=60)
            finally:
                client.close()
        except Exception:
            pass

    clean_remote_temporary()
    try:
        with local_path.open("rb") as source:
            for index, offset in enumerate(offsets):
                source.seek(offset)
                payload = source.read(min(UPLOAD_CHUNK_BYTES, max(0, total_size - offset)))
                last_error: Exception | None = None
                for attempt in range(UPLOAD_CHUNK_ATTEMPTS):
                    client = None
                    sftp = None
                    try:
                        client = open_client()
                        sftp = client.open_sftp()
                        get_channel = getattr(sftp, 'get_channel', None)
                        if callable(get_channel):
                            get_channel().settimeout(30)
                        with contextlib.suppress(OSError):
                            sftp.remove(part_paths[index])
                        sftp.putfo(io.BytesIO(payload), part_paths[index], file_size=len(payload), confirm=True)
                        break
                    except Exception as exc:
                        last_error = exc
                        _append_log(
                            "公网前端分片上传失败，准备重试",
                            [f"分片 {index + 1}/{len(part_paths)}，第 {attempt + 1} 次：{exc}"],
                        )
                        if attempt + 1 < UPLOAD_CHUNK_ATTEMPTS:
                            time.sleep(CONNECT_RETRY_SECONDS * (attempt + 1))
                    finally:
                        if sftp is not None:
                            sftp.close()
                        if client is not None:
                            client.close()
                else:
                    raise PublicFrontendDeployError(
                        f"公网前端分片 {index + 1}/{len(part_paths)} 上传失败：{last_error}"
                    ) from last_error

        command = " && ".join(
            [
                "cat " + " ".join(shlex.quote(item) for item in part_paths) + " > " + shlex.quote(assembly_path),
                f"test \"$(stat -c%s {shlex.quote(assembly_path)})\" -eq {total_size}",
                f"mv -f {shlex.quote(assembly_path)} {shlex.quote(remote_path)}",
                "rm -f " + " ".join(shlex.quote(item) for item in part_paths),
            ]
        )
        client = open_client()
        try:
            _run_ssh(client, command, timeout=120)
        finally:
            client.close()
    except BaseException:
        clean_remote_temporary()
        raise


def _deploy_zip_to_yun(zip_path: Path | None, release_id: str, timings: dict[str, float] | None = None) -> str:
    """Upload a release: only changed files when the live release has a manifest (hard-linked from
    it on the host and verified there), else the whole archive (`zip_path`, built on demand)."""
    timings = {} if timings is None else timings
    try:
        import paramiko
    except Exception as exc:
        raise PublicFrontendDeployError(f"缺少 paramiko，无法上传到 yun：{exc}") from exc

    config = _ssh_config()
    remote_base = "/var/www/codeyun-frontend"
    remote_release = posixpath.join(remote_base, "releases", release_id)
    remote_zip = f"/tmp/codeyun-frontend-dist-{release_id}.zip"
    username = str(config["username"])
    password = str(config["password"])
    direct_socket: socket.socket | None = None
    owns_zip = zip_path is None

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        interface_index = config.get("direct_interface_index")
        connect_started = time.monotonic()
        # A single connect timeout to yun has failed whole deploys; retry it a few times.
        for attempt in range(CONNECT_ATTEMPTS):
            try:
                if interface_index is not None:
                    direct_socket = _open_direct_socket(
                        str(config["host"]),
                        int(config["port"]),
                        int(interface_index),
                        timeout=15,
                    )
                client.connect(
                    str(config["host"]),
                    port=int(config["port"]),
                    username=username,
                    password=password,
                    timeout=15,
                    banner_timeout=15,
                    auth_timeout=15,
                    channel_timeout=30,
                    allow_agent=False,
                    look_for_keys=False,
                    sock=direct_socket,
                )
                get_transport = getattr(client, "get_transport", None)
                transport = get_transport() if callable(get_transport) else None
                if transport is not None:
                    transport.set_keepalive(20)
                break
            except (OSError, EOFError) as exc:  # socket.timeout is an OSError; paramiko SSHException too
                if direct_socket is not None:
                    direct_socket.close()
                    direct_socket = None
                client.close()
                if attempt == CONNECT_ATTEMPTS - 1:
                    raise
                _append_log("连接 yun 失败，稍后重试", [f"第 {attempt + 1} 次：{exc}"])
                time.sleep(CONNECT_RETRY_SECONDS * (attempt + 1))
                client = paramiko.SSHClient()
                client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        _run_ssh(
            client,
            f"mkdir -p {shlex.quote(remote_base + '/releases')} && chown {shlex.quote(username)}:{shlex.quote(username)} {shlex.quote(remote_base)} {shlex.quote(remote_base + '/releases')}",
            sudo=True,
            password=password,
        )
        timings["connect"] = round(time.monotonic() - connect_started, 1)
        sftp = client.open_sftp()
        get_channel = getattr(sftp, 'get_channel', None)
        if callable(get_channel):
            get_channel().settimeout(30)
        try:
            applied = _upload_delta(client, sftp, config, remote_base, remote_release, release_id, timings)
            if not applied:
                if zip_path is None:
                    with _step(timings, "zip"):
                        zip_path = _create_dist_zip(release_id)
                with _step(timings, "upload_full"):
                    _upload_file_chunked(config, zip_path, remote_zip)
        finally:
            sftp.close()
        extract = "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])"
        from backend.core.runtime.frontend_asset_retention import asset_retention_program
        retain = asset_retention_program(remote_base, remote_release)
        switch_started = time.monotonic()
        _run_ssh(
            client,
            " && ".join(
                [
                    *([] if applied else [
                        f"rm -rf {shlex.quote(remote_release)}",
                        f"mkdir -p {shlex.quote(remote_release)}",
                        f"python3 -c {shlex.quote(extract)} {shlex.quote(remote_zip)} {shlex.quote(remote_release)}",
                    ]),
                    f"test -f {shlex.quote(posixpath.join(remote_release, 'index.html'))}",
                    f"test -d {shlex.quote(posixpath.join(remote_release, 'assets'))}",
                    f"python3 -c {shlex.quote(retain)}",
                    f"rm -f {shlex.quote(remote_zip)}",
                    f"ln -sfn {shlex.quote(remote_release)} {shlex.quote(remote_base + '/current.tmp')}",
                    f"mv -Tf {shlex.quote(remote_base + '/current.tmp')} {shlex.quote(remote_base + '/current')}",
                ]
            ),
            timeout=180,
        )
        timings["extract_retain_switch"] = round(time.monotonic() - switch_started, 1)
        from backend.core.runtime.frontend_asset_retention import prune_frontend_releases
        import inspect
        cleanup = inspect.getsource(prune_frontend_releases) + (
            f'\nimport json\nprint(json.dumps(prune_frontend_releases({remote_base!r}, {remote_release!r})))\n')
        cleanup_out, _ = _run_ssh(client, 'python3 -c ' + shlex.quote(cleanup), timeout=120)
        _append_log('清理历史前端版本（只保留当前和上一版）', [cleanup_out.strip()])
    finally:
        client.close()
        if direct_socket is not None:
            direct_socket.close()
        # Full fallback archives are created here, so this scope owns cleanup.
        # The caller's zip_path stays None and cannot clean this local value.
        if owns_zip and zip_path is not None:
            zip_path.unlink(missing_ok=True)
    return remote_release


def _upload_delta(
    client: Any,
    sftp: Any,
    config: dict[str, Any],
    remote_base: str,
    remote_release: str,
    release_id: str,
    timings: dict[str, float],
) -> bool:
    """Changed files only, applied on the host into a hard-linked copy of the live release.
    False (the caller uploads the whole archive) when the live release has no readable
    manifest or the host's verification fails."""
    try:
        inventory = available_manifest_program(posixpath.join(remote_base, "current"))
        output, _ = _run_ssh(client, 'python3 -c ' + shlex.quote(inventory), timeout=60)
        remote_manifest = json.loads(output)
        if not isinstance(remote_manifest, dict):
            raise ValueError("manifest is not an object")
    except Exception as exc:
        _append_log("增量上传不可用，改为整包上传", [f"读取线上 manifest 失败：{exc}"])
        return False
    dist_dir = _dist_dir()
    zip_path = Path(tempfile.gettempdir()) / f"codeyun-frontend-delta-{release_id}.zip"
    remote_zip = f"/tmp/codeyun-frontend-delta-{release_id}.zip"
    try:
        with _step(timings, "manifest"):
            manifest = dist_manifest(dist_dir, _manifest_cache_path())
            changed, removed = manifest_delta(manifest, remote_manifest)
            timings['dist_mb'] = round(sum((dist_dir / name).stat().st_size for name in manifest) / 1e6, 2)
            timings['changed_mb'] = round(sum((dist_dir / name).stat().st_size for name in changed) / 1e6, 2)
            groups: dict[str, dict[str, Any]] = {}
            for name in changed:
                group = 'project-graph' if name.startswith('plugins/project-graph/') else name.split('/')[0]
                row = groups.setdefault(group, {'files': 0, 'bytes': 0})
                row['files'] += 1
                row['bytes'] += (dist_dir / name).stat().st_size
            _append_log('本次增量上传组成', [json.dumps(groups, ensure_ascii=False)])
        with _step(timings, "zip_delta"):
            write_delta_zip(dist_dir, zip_path, manifest, changed, removed)
        with _step(timings, "upload_delta"):
            if zip_path.stat().st_size <= UPLOAD_CHUNK_BYTES:
                try:
                    # A normal single-page delta fits one short transfer. Reuse
                    # the connected SFTP channel instead of three new SSH logins
                    # for cleanup, one part, and assembly.
                    sftp.put(str(zip_path), remote_zip)
                except Exception as exc:
                    _append_log('短增量上传失败，改为可重试的分片上传', [str(exc)])
                    _upload_file_chunked(config, zip_path, remote_zip)
            else:
                _upload_file_chunked(config, zip_path, remote_zip)
        with _step(timings, "apply_delta"):
            program = delta_program(posixpath.join(remote_base, "current"), remote_release, remote_zip)
            _run_ssh(client, f"python3 -c {shlex.quote(program)}; code=$?; rm -f {shlex.quote(remote_zip)}; exit $code", timeout=300)
        timings["delta_files"] = len(changed)
        timings["delta_removed"] = len(removed)
        timings["delta_mb"] = round(zip_path.stat().st_size / 1e6, 2)
        return True
    except Exception as exc:
        _append_log("增量发布失败，改为整包上传", [str(exc)[-1000:]])
        return False
    finally:
        zip_path.unlink(missing_ok=True)


def repair_public_frontend_assets() -> dict[str, Any]:
    """Restore old module URLs in the current release, without rebuilding or switching it."""
    import paramiko
    from backend.core.runtime.frontend_asset_retention import asset_retention_program
    config = _ssh_config()
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    direct_socket = None
    try:
        if config.get('direct_interface_index') is not None:
            direct_socket = _open_direct_socket(str(config['host']), int(config['port']), int(config['direct_interface_index']))
        client.connect(str(config['host']), port=int(config['port']), username=str(config['username']),
                       password=str(config['password']), timeout=20, sock=direct_socket)
        program = asset_retention_program('/var/www/codeyun-frontend', '/var/www/codeyun-frontend/current')
        out, _ = _run_ssh(client, 'python3 -c ' + shlex.quote(program), timeout=180)
        return json.loads(out)
    finally:
        client.close()
        if direct_socket is not None:
            direct_socket.close()


def benchmark_public_frontend_build(*, include_legacy: bool = True, probes: tuple[int, ...] = (0, 1, 0)) -> dict[str, Any]:
    """Compare a single-page edit before/after chunk isolation, using the real pipeline.

    Owns the deployment lock throughout. Reuses frontend/dist and keeps only small
    manifests/metrics; probe builds are never uploaded. The final build is normal
    production source and is validated before it becomes reusable by deployment.
    """
    import statistics
    from backend.core.temp_paths import codeyun_temp_root
    if not probes or probes[-1] != 0 or any(probe not in (0, 1) for probe in probes):
        raise ValueError('Benchmark must finish on normal production source (probe 0)')
    with _deploy_lock(poll_seconds=0.1):
        state = _read_json(_state_path())
        reusable_source = state.pop('built_source_fingerprint', None)
        _write_json(_state_path(), state)
        before = compute_frontend_fingerprint(exclude_plugins=True)['fingerprint']
        env = os.environ.copy()
        env['NODE_OPTIONS'] = '--max-old-space-size=8192'
        apply_background_node_env(env, root_dir=ROOT_DIR)
        rows, previous, previous_sources = [], {}, {}
        if not include_legacy and reusable_source == before and (_dist_dir() / 'index.html').is_file():
            previous['candidate'] = dist_manifest(_dist_dir())
            previous_sources['candidate'] = before
        restored = False
        try:
            with tempfile.TemporaryDirectory(dir=codeyun_temp_root('frontend-benchmark')) as temporary:
                plan = ([('legacy', 0), ('legacy', 1)] if include_legacy else []) + [('candidate', probe) for probe in probes]
                for profile, probe in plan:
                    row: dict[str, Any] = {'profile': profile, 'probe': probe}
                    round_inputs = compute_frontend_fingerprint(exclude_plugins=True, include_files=True)
                    round_source = round_inputs['fingerprint']
                    previous_compression = capture_frontend_compression(_dist_dir()) if profile == 'candidate' else None
                    with _step(row, 'build'):
                        with _log_path().open('ab') as output:
                            run_quiet(node_script_command(ROOT_DIR / 'scripts/deploy/benchmark_frontend_build.mjs', profile, str(probe)),
                                      cwd=str(_frontend_dir()), env=env, stdout=output, stderr=subprocess.STDOUT,
                                      check=True, timeout=360)
                    restored = profile == 'candidate' and probe == 0
                    if profile == 'candidate':
                        _validate_frontend_build()
                    after_inputs = compute_frontend_fingerprint(exclude_plugins=True, include_files=True)
                    row['stable_sources'] = round_source == after_inputs['fingerprint']
                    if not row['stable_sources']:
                        row['changed_inputs'] = [name for name in round_inputs['files'].keys() | after_inputs['files'].keys()
                                                 if round_inputs['files'].get(name) != after_inputs['files'].get(name)]
                    with _step(row, 'precompress'):
                        precompress(_dist_dir(), previous=previous_compression)
                    manifest = dist_manifest(_dist_dir())
                    vite = _read_json(_dist_dir() / '.vite/manifest.json')
                    entry = vite.get('index.html', {}).get('file')
                    row['entry_importers'] = sum('index.html' in chunk.get('imports', []) for chunk in vite.values())
                    row['entry'] = entry
                    if profile in previous and row['stable_sources'] and previous_sources.get(profile) == round_source:
                        changed, removed = manifest_delta(manifest, previous[profile])
                        archive = write_delta_zip(_dist_dir(), Path(temporary) / 'delta.zip', manifest, changed, removed)
                        row.update({'delta_files': len(changed), 'delta_mb': round(archive.stat().st_size / 1e6, 3)})
                        archive.unlink()
                    previous[profile] = manifest
                    previous_sources[profile] = round_source if row['stable_sources'] else None
                    rows.append(row)
                    print('BUILD_BENCHMARK ' + json.dumps(row), flush=True)
                    _write_json(get_settings().data_dir / 'deploy/public_frontend_benchmark.json', {'rounds': rows})
            _validate_frontend_build()
            after = compute_frontend_fingerprint(exclude_plugins=True)['fingerprint']
            state = _read_json(_state_path())
            if rows[-1]['stable_sources'] and previous_sources.get('candidate') == after:
                state['built_source_fingerprint'] = after
            _write_json(_state_path(), state)
            summary = {}
            for profile in ('legacy', 'candidate'):
                summary[profile] = {}
                for field in ('build', 'precompress', 'delta_mb'):
                    values = [row[field] for row in rows if row['profile'] == profile and field in row and row['stable_sources']]
                    summary[profile][field] = {'n': len(values), 'mean': round(statistics.mean(values), 3) if values else None,
                                             'sd': round(statistics.stdev(values), 3) if len(values) > 1 else None}
            result = {'rounds': rows, 'summary': summary, 'source_changed': before != after}
            _write_json(get_settings().data_dir / 'deploy/public_frontend_benchmark.json', result)
            return result
        finally:
            if not restored:
                # Failed/probe output is untrusted; the next deployment must
                # rebuild normal source. Retrying the same broken config here
                # would hide the first failure and waste another full build.
                state = _read_json(_state_path())
                state.pop('built_source_fingerprint', None)
                _write_json(_state_path(), state)


def maintain_public_frontend_releases(*, dry_run: bool = True) -> dict[str, Any]:
    """Preview or remove accumulated assets/releases; retain current and previous only."""
    import paramiko
    from backend.core.runtime.frontend_asset_retention import asset_retention_program
    # Maintenance should win the next gap between already queued builds.
    with _deploy_lock(poll_seconds=0.1):
        config = _ssh_config()
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        direct_socket = None
        try:
            if config.get('direct_interface_index') is not None:
                direct_socket = _open_direct_socket(str(config['host']), int(config['port']), int(config['direct_interface_index']))
            client.connect(str(config['host']), port=int(config['port']), username=str(config['username']),
                           password=str(config['password']), timeout=20, sock=direct_socket,
                           allow_agent=False, look_for_keys=False)
            program = asset_retention_program('/var/www/codeyun-frontend', '/var/www/codeyun-frontend/current',
                                              dry_run=dry_run, prune_releases=True)
            out, _ = _run_ssh(client, 'python3 -c ' + shlex.quote(program), timeout=180)
            result = json.loads(out)
            _append_log('前端历史资源维护', [json.dumps(result, ensure_ascii=False)])
            return result
        finally:
            client.close()
            if direct_socket is not None:
                direct_socket.close()


def run_public_frontend_deploy_check(*, force: bool = False, rebuild: bool = False,
                                   project_graph_build_dir: Path | None = None) -> dict[str, Any]:
    """Serialized: a request arriving during another run waits, then decides on
    the latest fingerprint (a forced request does not rebuild what that run just deployed)."""
    requested = time.monotonic()
    with _deploy_lock() as waited:
        acquired = time.monotonic()
        if rebuild:
            state = _read_json(_state_path())
            state.pop('built_source_fingerprint', None)
            _write_json(_state_path(), state)
        if project_graph_build_dir is not None:
            from backend.core.runtime.frontend_asset_inventory import synchronize_frontend_plugin
            result = synchronize_frontend_plugin(project_graph_build_dir, _frontend_dir() / 'public/plugins/project-graph')
            _append_log('同步当前 pgraph 构建，清理历史文件', [json.dumps(result)])
        result = _run_public_frontend_deploy_check(force=rebuild or (force and not waited))
        if isinstance(result.get('timings'), dict):
            result['timings'].update({'lock_wait': round(acquired - requested, 1),
                                      'execute': round(time.monotonic() - acquired, 1)})
            state = _read_json(_state_path())
            state['last_timings'] = result['timings']
            _write_json(_state_path(), state)
            _append_log('前端发布耗时（排队与执行分开）', [json.dumps(result['timings'])])
        return result


def _run_public_frontend_deploy_check(*, force: bool = False) -> dict[str, Any]:
    state_path = _state_path()
    state = _read_json(state_path)
    fingerprint = compute_frontend_fingerprint()
    current = str(fingerprint["fingerprint"])
    deployed = str(state.get("deployed_fingerprint") or "")
    if not force and current and current == deployed:
        message = "前端源文件无变化，跳过构建和上传。"
        _append_log(message, [f"fingerprint={current}", f"files={fingerprint['file_count']}"])
        state.update({
            "last_checked_at": _now_text(),
            "last_result": "skipped",
            "last_message": message,
            "last_fingerprint": current,
            "last_scan": fingerprint,
        })
        _write_json(state_path, state)
        print(message)
        return {"status": "skipped", "message": message, "fingerprint": current}

    release_id = _new_release_id()
    state.update({
        "last_checked_at": _now_text(),
        "last_result": "building",
        "last_message": "检测到前端变化，开始构建。",
        "last_fingerprint": current,
        "last_scan": fingerprint,
    })
    _write_json(state_path, state)
    _append_log("检测到前端变化，开始构建。", [f"release={release_id}", f"fingerprint={current}"])

    zip_path: Path | None = None
    timings: dict[str, float] = {}
    previous_compression = None
    try:
        source = str(compute_frontend_fingerprint(exclude_plugins=True)["fingerprint"])
        if source == state.get("built_source_fingerprint") and (_dist_dir() / "index.html").is_file():
            with _step(timings, "sync_plugins"):
                try:
                    timings["plugin_files"] = _sync_plugin_products()
                    _validate_frontend_build()
                except Exception:
                    state.pop("built_source_fingerprint", None)
                    raise
        else:
            # Vite overwrites dist. A failed or mixed build must not remain reusable.
            state.pop("built_source_fingerprint", None)
            _write_json(state_path, state)
            with _step(timings, 'reuse_compression'):
                previous_compression = capture_frontend_compression(_dist_dir())
            with _step(timings, "build"):
                _build_frontend()
        with _step(timings, "precompress"):  # served by nginx gzip_static
            timings["gz_files"] = precompress(_dist_dir(), previous=previous_compression)

        latest = compute_frontend_fingerprint()
        if latest["fingerprint"] != current:
            message = "构建期间前端源文件发生变化，本次产物暂缓发布。"
            state.pop("built_source_fingerprint", None)
            state.update({
                "last_finished_at": _now_text(),
                "last_result": "deferred",
                "last_message": message,
                "last_error": "",
                "last_scan": latest,
            })
            _write_json(state_path, state)
            _append_log(message, [f"before={current}", f"after={latest['fingerprint']}"])
            print(message)
            return {"status": "deferred", "message": message, "fingerprint": current, "timings": timings}

        state["built_source_fingerprint"] = source
        _write_json(state_path, state)
        remote_release = _deploy_zip_to_yun(None, release_id, timings=timings)
    except Exception as exc:
        message = str(exc)
        state.update({
            "last_finished_at": _now_text(),
            "last_result": "failed",
            "last_error": message,
            "last_failed_fingerprint": current,
        })
        _write_json(state_path, state)
        _append_log("公网前端发布失败", [message])
        raise
    finally:
        if zip_path is not None:
            try:
                zip_path.unlink()
            except FileNotFoundError:
                pass

    message = f"公网前端发布成功：{remote_release}"
    state.update({
        "deployed_at": _now_text(),
        "deployed_fingerprint": current,
        "deployed_release": remote_release,
        "last_finished_at": _now_text(),
        "last_result": "deployed",
        "last_message": message,
        "last_error": "",
        "last_timings": timings,
    })
    _write_json(state_path, state)
    _append_log("公网前端发布成功", [f"release={remote_release}", f"fingerprint={current}",
                                    "timings=" + json.dumps(timings, ensure_ascii=False)])
    print(message)
    return {
        "status": "deployed",
        "message": message,
        "fingerprint": current,
        "release": remote_release,
        "timings": timings,
    }


def build_public_frontend_deploy_log_lines(limit: int = 120) -> list[str]:
    state = _read_json(_state_path())
    fingerprint = compute_frontend_fingerprint()
    lines = [
        f"名称：{PUBLIC_FRONTEND_DEPLOY_TITLE}",
        f"状态：{state.get('last_result') or '未运行'}",
        f"当前指纹：{fingerprint.get('fingerprint') or '-'}",
        f"已发布指纹：{state.get('deployed_fingerprint') or '-'}",
        f"已发布版本：{state.get('deployed_release') or '-'}",
        f"上次检查：{state.get('last_checked_at') or '-'}",
        f"上次完成：{state.get('last_finished_at') or state.get('deployed_at') or '-'}",
        f"文件数：{fingerprint.get('file_count')}",
        f"日志：{_log_path()}",
    ]
    if state.get("last_message"):
        lines.append(f"消息：{state.get('last_message')}")
    if state.get('last_timings'):
        metrics = state['last_timings']
        lines.append(f"最近发布：目录 {metrics.get('dist_mb', '-')} MB；增量包 {metrics.get('delta_mb', '-')} MB；上传 {metrics.get('upload_delta', '-')} 秒")
        lines.append(f"最近耗时：排队 {metrics.get('lock_wait', '-')} 秒；构建 {metrics.get('build', '-')} 秒；压缩 {metrics.get('precompress', '-')} 秒；实际执行 {metrics.get('execute', '-')} 秒")
    if state.get("last_error"):
        lines.extend(["", f"最近错误：{state.get('last_error')}"])
    log_path = _log_path()
    if log_path.is_file():
        try:
            tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-max(1, int(limit)) :]
        except OSError:
            tail = []
        if tail:
            lines.extend(["", "最近日志：", *tail])
    return lines
