"""Prepare and launch one Bench run in an isolated working directory.

The harness and supply environment comes from Lingnet's Combos launcher, so
this module never reimplements provider protocols. It only adds the
non-interactive invocation for each harness, confines the process to a fresh
run directory, and records the result.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from backend.core.runtime.lingnet_combinations import combination_manager

from . import tasks
from .diagnosis import classify_failure, diagnose_log
from .store import new_run_id, runs_root, write_run_meta

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000
FATAL_RETRY_COOLDOWN_SECONDS = 300
QUOTA_RETRY_COOLDOWN_SECONDS = 1800
MAX_QUOTA_RETRY_COOLDOWN_SECONDS = 7 * 24 * 60 * 60
DEFAULT_MAX_TURNS = 100
DEFAULT_MAX_BUDGET_USD = 20.0
DEFAULT_MAX_TOTAL_TOKENS = 30_000_000
_FATAL_RETRY_KINDS = {"quota", "auth", "model"}
_FATAL_LABELS = {"quota": "额度不足", "auth": "认证失败", "model": "模型不可用"}
_RESET_IN = re.compile(r"resets?\s+in\s+((?:\d+\s*[dhm]\s*)+)", re.I)
_RESET_PART = re.compile(r"(\d+)\s*([dhm])", re.I)

_KEEP_ENV = {
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES",
    "APPDATA", "LOCALAPPDATA", "PUBLIC", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
    "LANG", "LC_ALL", "TZ", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy", "API_TIMEOUT_MS",
}
_KEEP_PREFIXES = ("ANTHROPIC_", "CLAUDE_", "CODEX_", "OPENCODE_", "XDG_", "DSH_", "LINGNET_")


def _positive_int(value: Any, default: int) -> int:
    if value in (None, ""):
        return default
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return default


def _positive_float(value: Any, default: float) -> float:
    if value in (None, ""):
        return default
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return default


def _run_limit(agent: dict[str, Any], key: str, task_value: Any, parse: Any, default: Any) -> Any:
    """Resolve one run guardrail: explicit run override > task metadata > default."""
    return parse(agent.get(key), parse(task_value, default))


def _section_sample(section: dict[str, Any], limit: int = 2) -> dict[str, Any]:
    patterns = []
    for pattern in section.get("patterns", []):
        if len(patterns) >= limit:
            break
        patterns.append({
            "id": pattern.get("id"),
            "no": pattern.get("no"),
            "title": pattern.get("title"),
            "leadFigures": [figure for figure in pattern.get("leadFigures", []) if figure.get("image")][:1],
            "content": (pattern.get("content") or [])[:2],
            "raw": (pattern.get("raw") or [])[:1],
        })
    return {
        "id": section.get("id"),
        "no": section.get("no"),
        "title": section.get("title"),
        "intro": (section.get("intro") or [])[:2],
        "introFigures": [figure for figure in section.get("introFigures", []) if figure.get("image")][:2],
        "patterns": patterns,
    }


def _write_material_guide(materials: Path, book: dict[str, Any]) -> None:
    """Make the browser-global and compact samples used by previous Bench runs."""
    (materials / "book.js").write_text(
        "window.BOOK_DATA = " + json.dumps(book, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    sample = {"meta": book.get("meta", {}), "chapters": []}
    for chapter in book.get("chapters", []):
        sections = [_section_sample(section) for section in chapter.get("sections", [])
                    if section.get("patterns") or section.get("introFigures")]
        if sections:
            sample["chapters"].append({"id": chapter.get("id"), "title": chapter.get("title"),
                                       "sections": sections[:2]})
        if len(sample["chapters"]) >= 2:
            break
    (materials / "sample.json").write_text(json.dumps(sample, ensure_ascii=False, indent=1), encoding="utf-8")
    for chapter in book.get("chapters", []):
        for section in chapter.get("sections", []):
            if section.get("no") == "5.4":
                pattern = next((item for item in section.get("patterns", []) if item.get("content")),
                               (section.get("patterns") or [{}])[0])
                (materials / "sample-5.4.json").write_text(json.dumps(
                    {"meta": book.get("meta", {}), "chapter": chapter.get("title"),
                     "section": section, "pattern": pattern},
                    ensure_ascii=False, indent=1), encoding="utf-8")
                break
    (materials / "schema.md").write_text(
        "# 素材结构\n\n"
        "`materials/book.js` 加载后赋值 `window.BOOK_DATA`，内容与 `materials/book.json` 相同。"
        "`materials/sample.json` 是两章的缩小样本，`materials/sample-5.4.json` 是带插图的 5.4 节样本。"
        "不要在页面里内联整本 `book.json`。\n\n"
        "```\n"
        "BOOK_DATA\n"
        "  meta: {title, subtitle, edition, author, translator, chapterCount, sectionCount, patternCount}\n"
        "  chapters[]: {id, title, sections[]}\n"
        "    sections[]: {id, no, title, intro: string[], introFigures: Figure[], patterns[]}\n"
        "      patterns[]: {id, no, title, leadFigures?: Figure[], content: Block[], raw: string[], rawFigures?: Figure[]}\n"
        "        Block: {label: string, paras: string[], figures: Figure[]}\n"
        "        Figure: {caption: string, image: string|null, confidence: high|medium|missing}\n"
        "  appendices[]: {id, title, parts[]} 或 {id, title, paras: string[]}\n"
        "    parts[]: {id, title, paras: string[], figures?: Figure[]}\n"
        "```\n\n"
        "- `content` 的五个 Block：它是什么 / 什么时候使用 / 为什么使用 / 如何使用 / 示例；短篇用 `raw`。\n"
        "- `leadFigures` 是模式正文主图，固定排在「它是什么」之前；有图就必须渲染。\n"
        "- 短篇的插图在 `rawFigures`；节导语插图在 `introFigures`。\n"
        "- `image` 相对 `materials/`，例如 `figures/5.4/fig-5-1.webp`；`null` 表示图未裁出，只保留图注。\n"
        "- 不展示原书页码或印刷目录；素材中的页眉页脚断句可按上下文清理，但不要编造。\n"
        "- 推荐 `<script src=\"../materials/book.js\"></script>`，从 `window.BOOK_DATA` 渲染；图片用 `../materials/figures/...`。\n",
        encoding="utf-8",
    )


def validate_agent(agent: dict[str, Any], catalog: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    harness = next((item for item in catalog.get("harnesses", []) if item.get("id") == agent["harness"]), None)
    if not harness:
        raise ValueError("所选 Harness 不在当前供应目录中。")
    if not harness.get("installed"):
        raise ValueError(f"{harness.get('label') or agent['harness']} 未安装。")
    resource = next((item for item in harness.get("resources", []) if item.get("id") == agent["resource"]), None)
    if not resource:
        raise ValueError("所选供应不能用于这个 Harness。")
    if agent["model"] not in resource.get("models", []):
        raise ValueError("所选供应不提供这个模型。")
    effort = harness.get("efforts", {}).get(agent["model"], {})
    if agent.get("effort") and agent["effort"] not in (effort.get("levels") or []):
        raise ValueError("所选推理强度不适用于这个模型。")
    return harness, resource


def _prepare_run(agent: dict[str, Any], catalog: dict[str, Any], run_id: str) -> tuple[Path, dict[str, Any]]:
    harness, resource = validate_agent(agent, catalog)

    task_id = str(agent.get("taskId") or tasks.DEFAULT_TASK_ID)
    version = tasks.require_clean_task(task_id)
    working_task = tasks.task_dir(task_id)
    run_dir = runs_root() / run_id
    if run_dir.exists():
        raise ValueError("运行目录已存在，请重试。")
    snapshot_parent = run_dir / ".task-snapshot"
    try:
        for name in ("output", "logs", ".home", ".tmp"):
            (run_dir / name).mkdir(parents=True, exist_ok=True)
        snapshot_root = tasks.export_task_snapshot(task_id, version, snapshot_parent)
        task_path = snapshot_root / "task"
        meta = tasks.task_meta_from_dir(task_path)
        materials = (task_path / str(meta.get("materials") or "../materials")).resolve()
        if not materials.is_dir():
            raise ValueError("题目素材目录不存在")
        shutil.copytree(materials, run_dir / "materials")
        readme = materials.parent / "README.md"
        if readme.exists():
            shutil.copyfile(readme, run_dir / "materials" / "README.md")
        book_file = run_dir / "materials" / "book.json"
        if book_file.is_file():
            _write_material_guide(run_dir / "materials", json.loads(book_file.read_text(encoding="utf-8")))

        (run_dir / "source").mkdir()
        # The original PDF is an ignored local input; link it after checking the
        # tracked task tree so runs still receive the same source file.
        source_dir = working_task / "environment" / "source"
        if source_dir.is_dir():
            for source in source_dir.iterdir():
                if source.is_file():
                    try:
                        os.link(source, run_dir / "source" / source.name)
                    except OSError:
                        shutil.copyfile(source, run_dir / "source" / source.name)

        tests_src = task_path / "tests"
        checks_dir = run_dir / "checks"
        if tests_src.is_dir():
            shutil.copytree(tests_src, checks_dir)
        test_relative = str((meta.get("tests") or ["tests/check_output.py"])[0])
        if test_relative.startswith("tests/"):
            check_path = checks_dir.joinpath(*test_relative.split("/")[1:])
        else:
            source_check = task_path / test_relative
            if not source_check.is_file():
                raise ValueError("题目检查脚本不存在")
            checks_dir.mkdir(parents=True, exist_ok=True)
            check_path = checks_dir / source_check.name
            shutil.copyfile(source_check, check_path)
        if not check_path.is_file():
            raise ValueError("题目检查脚本不存在")

        prompt = (
            "你当前的工作目录是任务根目录。素材在 `materials/`，产物写入 `output/`，"
            "入口为 `output/index.html`。\n\n" + tasks.read_instruction_from_dir(task_path) + "\n"
        )
        (run_dir / "prompt.md").write_text(prompt, encoding="utf-8")

        after = tasks.task_version(task_id)
        if after.get("error") or after.get("dirty") or after.get("tree") != version.get("tree"):
            raise ValueError("题目在准备运行期间发生变化，请重新提交。")

        now = datetime.now().astimezone().isoformat()
        record = {
            "id": run_id,
            "taskId": task_id,
            "taskVersion": str(version.get("versionLabel") or ""),
            "taskVersionNumber": int(version.get("versionNumber") or 0),
            "taskCommit": str(version.get("commit") or ""),
            "taskTree": str(version.get("tree") or ""),
            "agentId": agent.get("id"),
            "agentName": agent.get("displayName") or agent.get("name") or "",
            "harnessId": agent["harness"],
            "harnessLabel": harness.get("label") or agent["harness"],
            "harnessVersion": harness.get("version") or "",
            "resourceId": agent["resource"],
            "resourceLabel": resource.get("label") or agent["resource"],
            "modelId": agent["model"],
            "modelLabel": agent["model"],
            "model": agent["model"],
            "effort": agent.get("effort") or "",
            "startedAt": now,
            "timeoutSeconds": int(meta.get("timeout_seconds") or 3600),
            "maxTurns": _run_limit(agent, "maxTurns", meta.get("max_turns"), _positive_int, DEFAULT_MAX_TURNS),
            "maxBudgetUsd": _run_limit(agent, "maxBudgetUsd", meta.get("max_budget_usd"), _positive_float, DEFAULT_MAX_BUDGET_USD),
            "maxTotalTokens": _run_limit(agent, "maxTotalTokens", meta.get("max_total_tokens"), _positive_int, DEFAULT_MAX_TOTAL_TOKENS),
            "status": "running",
            "durationMs": 0,
            "outputUrl": "",
            "notes": "",
            "_checkPath": str(check_path),
        }
        return run_dir, record
    except Exception:
        shutil.rmtree(run_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(snapshot_parent, ignore_errors=True)


def _clean_environment(source: dict[str, str], run_dir: Path, harness: str, resource: str = "") -> dict[str, str]:
    env: dict[str, str] = {}
    for key, value in source.items():
        if key in _KEEP_ENV or key.upper() in _KEEP_ENV or key.startswith(_KEEP_PREFIXES):
            env[key] = value
    home = run_dir / ".home"
    env.update({
        "HOME": str(home),
        "USERPROFILE": str(home),
        "TMP": str(run_dir / ".tmp"),
        "TEMP": str(run_dir / ".tmp"),
        "TMPDIR": str(run_dir / ".tmp"),
        "NO_COLOR": "1",
        "TERM": "dumb",
        "PYTHONIOENCODING": "utf-8",
    })
    # Lingnet's combo homes are keyed by harness + model. Two parallel runs of
    # the same pair would otherwise share one config directory, so copy the
    # generated, secret-free config into this run and point the harness at it.
    if harness == "claude-code":
        env["CLAUDE_CONFIG_DIR"] = str(run_dir / ".claude")
        # Claude Code's default 5-minute streaming watchdogs abort long
        # high-effort turns (e.g. writing a large file) and trigger repeated
        # retries that end in ECONNRESET. Raise them to the 30-minute cap.
        env.setdefault("CLAUDE_STREAM_IDLE_TIMEOUT_MS", "1800000")
        env.setdefault("API_TIMEOUT_MS", "1800000")
    elif harness == "codex":
        target_home = run_dir / ".codex"
        target_home.mkdir(exist_ok=True)
        if resource.startswith("account:"):
            # Keep the official login but not the daily config: copying only
            # auth.json and the model cache gives the run a clean home without
            # global AGENTS.md, MCP servers, memories or session history.
            from backend.core.codex.official_setup import resolve_codex_home
            native_home = resolve_codex_home()
            auth = native_home / "auth.json"
            if not auth.is_file():
                raise ValueError("官方 Codex 账号未登录：找不到 auth.json")
            shutil.copyfile(auth, target_home / "auth.json")
            native_cache = native_home / "models_cache.json"
            if native_cache.is_file():
                shutil.copyfile(native_cache, target_home / "models_cache.json")
                shutil.copyfile(native_cache, target_home / "models.json")
        else:
            source_home = env.get("CODEX_HOME")
            if source_home:
                config = Path(source_home) / "config.toml"
                if config.is_file():
                    shutil.copyfile(config, target_home / "config.toml")
            # Model metadata is a non-secret cache; without it the CLI falls
            # back to generic metadata and may degrade context/reasoning setup.
            from backend.core.codex.official_setup import resolve_codex_home
            native_cache = resolve_codex_home() / "models_cache.json"
            if native_cache.is_file():
                shutil.copyfile(native_cache, target_home / "models_cache.json")
                shutil.copyfile(native_cache, target_home / "models.json")
            config_path = target_home / "config.toml"
            if config_path.is_file() and (target_home / "models.json").is_file():
                lines = [line for line in config_path.read_text(encoding="utf-8").splitlines()
                         if not line.strip().startswith("model_catalog_json")]
                entry = f"model_catalog_json = {json.dumps(str(target_home / 'models.json'))}"
                index = next((i for i, line in enumerate(lines) if line.lstrip().startswith("[")), len(lines))
                lines.insert(index, entry)
                config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        env["CODEX_HOME"] = str(target_home)
    elif harness == "opencode":
        target = run_dir / "opencode.json"
        source_config = env.get("OPENCODE_CONFIG")
        if source_config and Path(source_config).is_file():
            shutil.copyfile(source_config, target)
        env.update({"OPENCODE_CONFIG": str(target), "XDG_DATA_HOME": str(run_dir / "data"),
                    "XDG_CONFIG_HOME": str(run_dir / "config")})
    elif harness == "dsh":
        target_home = run_dir / ".dsh"
        source_home = env.get("DSH_HOME")
        if source_home and Path(source_home).is_dir():
            shutil.copytree(source_home, target_home, dirs_exist_ok=True)
        env["DSH_HOME"] = str(target_home)
    # The background service may start without proxy variables; harnesses still
    # need the OS proxy to reach region-restricted providers.
    from backend.core.agents.cli import system_proxy_environment

    return system_proxy_environment(env)


def _invocation(harness: str, effort: str, prompt: str, *,
                max_turns: int = DEFAULT_MAX_TURNS,
                max_budget_usd: float = DEFAULT_MAX_BUDGET_USD) -> list[str]:
    if harness == "claude-code":
        args = ["-p", prompt, "--output-format", "stream-json", "--verbose",
                "--dangerously-skip-permissions", "--strict-mcp-config",
                "--disable-slash-commands", "--no-session-persistence"]
        if max_turns > 0:
            args += ["--max-turns", str(max_turns)]
        if max_budget_usd > 0:
            args += ["--max-budget-usd", f"{max_budget_usd:.2f}"]
        if effort:
            args += ["--effort", effort]
        return args
    if harness == "codex":
        args = ["exec", "--sandbox", "danger-full-access", "--skip-git-repo-check", "--json", "--ephemeral"]
        if effort:
            args += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        args.append(prompt)
        return args
    if harness == "opencode":
        args = ["run", "--format", "json", "--auto", "--pure"]
        if effort:
            args += ["--variant", effort]
        args.append(prompt)
        return args
    if harness == "dsh":
        return ["--profile", "headless", prompt]
    raise ValueError(f"{harness} 没有配置非交互启动方式。")


def _kill_tree(pid: int) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15)
        else:
            os.killpg(os.getpgid(pid), 9)
    except (OSError, subprocess.SubprocessError):
        pass


def _run_checker(output: Path, check: Path) -> dict[str, Any]:
    try:
        result = subprocess.run([sys.executable, str(check), str(output)],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        return {"passed": result.returncode == 0,
                "output": ((result.stdout or "") + (result.stderr or "")).strip()[:4000]}
    except (OSError, subprocess.SubprocessError) as error:
        return {"passed": False, "output": str(error)[:4000]}


def _wait_for_exit(proc: subprocess.Popen, timeout_seconds: int) -> tuple[int, bool]:
    try:
        return proc.wait(timeout=max(1, int(timeout_seconds))), False
    except subprocess.TimeoutExpired:
        _kill_tree(proc.pid)
        try:
            return proc.wait(timeout=15), True
        except subprocess.TimeoutExpired:
            return -1, True


def finalize_result(run_dir: Path, meta: dict[str, Any], *, code: int, timed_out: bool,
                    duration_ms: int, check_path: Path | None = None,
                    budget_exceeded: str = "", log_offset: int = 0) -> None:
    check: dict[str, Any] | None = None
    failure_kind = ""
    passed = False
    if budget_exceeded:
        notes = f"运行预算已用尽：{budget_exceeded}"
        failure_kind = "budget"
    elif timed_out:
        notes = "运行超时。"
        failure_kind = "timeout"
    elif code != 0:
        diagnosis = diagnose_log(run_dir / "logs" / "agent.log", start_offset=log_offset)
        if diagnosis:
            notes = diagnosis["notes"]
            failure_kind = diagnosis["kind"]
        else:
            notes = f"Harness 未正常结束（退出码 {code}）。"
            failure_kind = "harness"
        # Claude Code can stop cleanly at max turns after writing the complete
        # deliverable. The task checker is the acceptance source of truth, so a
        # harness limit/crash must not hide a result that already satisfies it.
        if failure_kind in ("budget", "harness") and check_path and check_path.is_file():
            check = _run_checker(run_dir / "output", check_path)
            if check["passed"]:
                notes = f"产物已通过结构检查（{notes}）。"
                failure_kind = ""
                passed = True
    else:
        if check_path and check_path.is_file():
            check = _run_checker(run_dir / "output", check_path)
        else:
            check = {"passed": False, "output": "检查脚本不存在。"}
        if check["passed"]:
            notes = "运行完成，已通过结构检查。"
            passed = True
        else:
            first = next((line.strip() for line in check["output"].splitlines() if line.strip()), "")
            notes = "运行完成，但结构检查未通过。" + (f" {first[:160]}" if first else "")
            failure_kind = "check"
    retry_count = _positive_int(meta.get("retryCount"), 0)
    if retry_count > 0:
        if passed and code == 0:
            notes = f"运行完成，自动重试 {retry_count} 次后通过结构检查。"
        else:
            notes = f"{notes}（已自动重试 {retry_count} 次）"
    finished: dict[str, Any] = {
        "exit": code,
        "durationMs": duration_ms,
        "timedOut": timed_out,
        "checkPassed": passed,
        "failureKind": failure_kind,
        "notes": " ".join(notes.splitlines()).strip(),
    }
    for key in ("attempts", "retryCount"):
        value = meta.get(key)
        if value not in (None, ""):
            finished[key] = value
    if check is not None:
        finished["check"] = json.dumps(check, ensure_ascii=False, separators=(",", ":"))
    marker = run_dir / "logs" / "finished.txt"
    marker.parent.mkdir(parents=True, exist_ok=True)
    temporary = marker.with_name(marker.name + ".tmp")
    temporary.write_text(
        "\n".join(f"{key}={str(value).lower() if isinstance(value, bool) else value}" for key, value in finished.items()) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, marker)
    meta.pop("_startedMonotonic", None)
    meta.pop("_checkPath", None)
    meta.update({
        "status": "success" if passed else "failed",
        "durationMs": duration_ms,
        "outputUrl": f"/api/bench/runs/{meta['id']}/output/index.html" if passed else "",
        "notes": notes,
    })
    if check is not None:
        meta["check"] = check
    else:
        meta.pop("check", None)
    if failure_kind:
        meta["failureKind"] = failure_kind
    else:
        meta.pop("failureKind", None)
    write_run_meta(run_dir, meta)


def _spawn_worker(run_dir: Path, env: dict[str, str]) -> subprocess.Popen:
    """Start a detached worker so a backend restart never kills a Bench run."""
    command = [sys.executable, "-m", "backend.standard.bench.worker", str(run_dir)]
    worker_log = run_dir / "logs" / "worker.log"
    worker_log.parent.mkdir(parents=True, exist_ok=True)
    with worker_log.open("ab") as log:
        if os.name == "nt":
            base = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                return subprocess.Popen(
                    command, cwd=_REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=base | _CREATE_BREAKAWAY_FROM_JOB,
                )
            except OSError:
                return subprocess.Popen(
                    command, cwd=_REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=base,
                )
        return subprocess.Popen(
            command, cwd=_REPO_ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def _run_started_at(meta: dict[str, Any], path: Path) -> datetime | None:
    started = str(meta.get("startedAt") or "")
    if started:
        try:
            return datetime.fromisoformat(started)
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except OSError:
        return None


def _run_finished_at(meta: dict[str, Any], path: Path) -> datetime | None:
    started = _run_started_at(meta, path)
    if started is None:
        return None
    return started + timedelta(milliseconds=int(meta.get("durationMs") or 0))


def _quota_cooldown_seconds(meta: dict[str, Any]) -> int:
    text = " ".join(str(meta.get(key) or "") for key in ("notes", "message"))
    match = _RESET_IN.search(text)
    if not match:
        return QUOTA_RETRY_COOLDOWN_SECONDS
    seconds = 0
    for amount, unit in _RESET_PART.findall(match.group(1)):
        seconds += int(amount) * {"d": 86400, "h": 3600, "m": 60}[unit.lower()]
    if seconds <= 0:
        return QUOTA_RETRY_COOLDOWN_SECONDS
    return min(MAX_QUOTA_RETRY_COOLDOWN_SECONDS,
               max(FATAL_RETRY_COOLDOWN_SECONDS, seconds + 60))


def _recent_fatal_failure(agent: dict[str, Any]) -> str | None:
    """Stop hammering a resource/model that just failed for quota or auth."""
    root = runs_root()
    if not root.exists():
        return None
    now = datetime.now().astimezone()
    latest: tuple[datetime, Path, dict[str, Any]] | None = None
    for path in root.glob("*/meta.json"):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(meta, dict):
            continue
        harness = meta.get("harnessId") or meta.get("harness")
        resource = meta.get("resourceId") or meta.get("resource")
        model = meta.get("model") or meta.get("modelId")
        if harness != agent.get("harness") or resource != agent.get("resource") or model != agent.get("model"):
            continue
        started = _run_started_at(meta, path)
        if started is None:
            continue
        if latest is None or started > latest[0]:
            latest = (started, path, meta)
    if latest is None:
        return None
    _, path, meta = latest
    finished_at = _run_finished_at(meta, path)
    if finished_at is None:
        return None
    stored_kind = str(meta.get("failureKind") or "")
    notes = str(meta.get("notes") or "").strip()
    kind = stored_kind
    if meta.get("status") != "failed":
        return None
    if notes:
        derived = classify_failure(notes)
        if stored_kind in _FATAL_RETRY_KINDS and derived not in ("harness", ""):
            kind = derived
        elif stored_kind not in _FATAL_RETRY_KINDS and derived in _FATAL_RETRY_KINDS:
            kind = derived
    if kind not in _FATAL_RETRY_KINDS:
        return None
    cooldown = _quota_cooldown_seconds(meta) if kind == "quota" else FATAL_RETRY_COOLDOWN_SECONDS
    age = (now - finished_at).total_seconds()
    if age < 0 or age >= cooldown:
        return None
    remaining = max(1, int(math.ceil(cooldown - age)))
    if remaining >= 86400:
        wait = f"{remaining // 86400} 天 {(remaining % 86400) // 3600} 小时"
    elif remaining >= 3600:
        wait = f"{remaining // 3600} 小时 {(remaining % 3600) // 60} 分钟"
    else:
        wait = f"{max(1, math.ceil(remaining / 60))} 分钟"
    reason = notes
    return (f"上次相同配置因{_FATAL_LABELS[kind]}失败，{wait}内不再重复提交"
            + (f"（{reason}）" if reason else "") + "。请补充额度/认证或更换供应、模型后再试。")


def _format_quota_reset(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def _resource_quota_block(agent: dict[str, Any]) -> str | None:
    """Reject a launch before creating a run when its OpenCode Go account is spent."""

    resource = str(agent.get("resource") or "").strip()
    if not resource:
        return None
    try:
        from backend.core.ai.providers.opencode_usage import opencode_go_resource_quota_state

        state = opencode_go_resource_quota_state(resource)
    except Exception:  # noqa: BLE001 - missing quota data must not block unrelated resources
        return None
    if not state or state.get("state") != "exhausted":
        return None
    label = str(state.get("label") or resource).strip()
    reason = str(state.get("reason") or "").strip()
    reset = _format_quota_reset(state.get("reset_at"))
    detail = f"（{reason}）" if reason else ""
    when = f"，预计 {reset} 恢复" if reset else ""
    return f"{label} 额度已耗尽{detail}{when}。请更换供应/模型后再试，避免继续消耗该账号额度。"


def launch_run(agent: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    blocked = _resource_quota_block(agent) or _recent_fatal_failure(agent)
    if blocked:
        raise ValueError(blocked)
    run_id = new_run_id()
    run_dir, meta = _prepare_run(agent, catalog, run_id)
    check_path = str(meta.pop("_checkPath", "") or "")
    try:
        command, env, _ = combination_manager().launch(
            model=agent["model"], harness=agent["harness"], resource=agent["resource"], probe=True,
        )
        command = [*command, *_invocation(
            agent["harness"], agent.get("effort") or "",
            (run_dir / "prompt.md").read_text(encoding="utf-8"),
            max_turns=_positive_int(meta.get("maxTurns"), DEFAULT_MAX_TURNS),
            max_budget_usd=_positive_float(meta.get("maxBudgetUsd"), DEFAULT_MAX_BUDGET_USD),
        )]
        worker_env = _clean_environment(env, run_dir, agent["harness"], agent.get("resource") or "")
        (run_dir / ".launch.json").write_text(json.dumps({
            "command": command,
            "checkPath": check_path,
            "timeoutSeconds": int(meta.get("timeoutSeconds") or 3600),
        }, ensure_ascii=False), encoding="utf-8")
        write_run_meta(run_dir, meta)
        proc = _spawn_worker(run_dir, worker_env)
    except Exception as error:
        try:
            (run_dir / ".launch.json").unlink(missing_ok=True)
        except OSError:
            pass
        meta.update({"status": "failed", "notes": f"启动失败：{str(error)[:300]}", "failureKind": "launch"})
        write_run_meta(run_dir, meta)
        raise

    meta["workerPid"] = proc.pid
    return {key: value for key, value in meta.items() if not key.startswith("_")}
