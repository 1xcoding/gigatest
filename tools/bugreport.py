#!/usr/bin/env python3
"""Сбор минимальной диагностики для баг-репортов в GitHub Issues.

Утилита использует только стандартную библиотеку Python, не читает переменные
окружения и заменяет путь домашней папки на `~`. Вывод — Markdown или JSON.

Примеры:
    python tools/bugreport.py
    python tools/bugreport.py --json -o report.json
    python tools/bugreport.py --no-git
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

TOOL_NAME = "bugreport.py"
__version__ = "1.0.0"
SCHEMA_VERSION = 1
MAX_FIELD_LEN = 200


def clip(value, limit=MAX_FIELD_LEN):
    text = str(value)
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def redact_home(text, home=None):
    home = os.path.expanduser("~") if home is None else home
    if not home or home in ("~", "/", "\\"):
        return text
    variants = {home, home.replace("\\", "/"), home.replace("/", "\\")}
    result = text
    for variant in sorted(variants, key=len, reverse=True):
        if variant:
            result = result.replace(variant, "~")
    return result


def _redact_value(value, home=None):
    if isinstance(value, str):
        return clip(redact_home(value, home))
    if isinstance(value, dict):
        return {key: _redact_value(item, home) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_value(item, home) for item in value]
    return value


def _run_git(args, cwd):
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def collect_git(repo_dir):
    repo_dir = Path(repo_dir)
    if _run_git(["rev-parse", "--is-inside-work-tree"], repo_dir) != "true":
        return None
    commit = _run_git(["rev-parse", "--short", "HEAD"], repo_dir)
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], repo_dir)
    status = _run_git(["status", "--porcelain"], repo_dir)
    if branch == "HEAD":
        branch = "(detached)"
    return {
        "branch": branch or "(unknown)",
        "commit": commit or "(no commits)",
        "dirty": bool(status),
    }


def collect_system():
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "machine": platform.machine() or "(unknown)",
    }


def collect_info(repo_dir=None, include_git=True, now=None, home=None):
    moment = now or dt.datetime.now(dt.timezone.utc)
    home_dir = os.path.expanduser("~") if home is None else home
    info = {
        "schema": SCHEMA_VERSION,
        "tool": {"name": TOOL_NAME, "version": __version__},
        "generated_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "system": _redact_value(collect_system(), home_dir),
        "git": None,
    }
    if include_git:
        git_info = collect_git(repo_dir or Path.cwd())
        if git_info is not None:
            info["git"] = _redact_value(git_info, home_dir)
    return info


def render_markdown(info):
    system = info["system"]
    lines = [
        "**Диагностика** ({name} {version}, {generated})".format(
            name=info["tool"]["name"],
            version=info["tool"]["version"],
            generated=info["generated_at"],
        ),
        "",
        "- ОС: {os}".format(**system),
        "- Python: {python}".format(**system),
        "- Архитектура: {machine}".format(**system),
    ]
    git_info = info.get("git")
    if git_info:
        tail = "есть незакоммиченные изменения" if git_info["dirty"] else "рабочее дерево чистое"
        lines.append(
            "- Git: ветка `{branch}`, коммит `{commit}`, {tail}".format(tail=tail, **git_info)
        )
    else:
        lines.append("- Git: данные недоступны")
    return "\n".join(lines) + "\n"


def render_json(info):
    return json.dumps(info, ensure_ascii=False, indent=2) + "\n"


def write_output(text, output=None):
    if output:
        Path(output).write_text(text, encoding="utf-8")
        return
    stream = sys.stdout
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass
    stream.write(text)


def build_parser():
    parser = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description="Собирает минимальную диагностику для баг-репорта (Markdown или JSON).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="вывести данные в формате JSON вместо Markdown",
    )
    parser.add_argument(
        "--no-git",
        action="store_true",
        help="не собирать данные о ветке и коммите git",
    )
    parser.add_argument(
        "--repo",
        default=None,
        metavar="PATH",
        help="каталог репозитория для сбора данных git (по умолчанию текущий)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=None,
        metavar="FILE",
        help="записать результат в файл (UTF-8) вместо стандартного вывода",
    )
    parser.add_argument(
        "--version",
        action="version",
        version="{name} {version}".format(name=TOOL_NAME, version=__version__),
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    info = collect_info(repo_dir=args.repo, include_git=not args.no_git)
    text = render_json(info) if args.json else render_markdown(info)
    try:
        write_output(text, args.output)
    except OSError as error:
        print("Не удалось записать результат: {error}".format(error=error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
