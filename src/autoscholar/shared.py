"""AutoScholar 公共工具函数。"""

from __future__ import annotations

import json
import re
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


# ── 时间 ──────────────────────────────────────────────────────────────────────

def utc_now() -> str:
    """返回 ISO 8601 UTC 时间字符串。"""
    return datetime.now(timezone.utc).isoformat()


def generate_id(prefix: str = "") -> str:
    """生成短唯一 ID。"""
    uid = uuid.uuid4().hex[:8]
    return f"{prefix}{uid}" if prefix else uid


# ── 文件 I/O ──────────────────────────────────────────────────────────────────

def ensure_dir(path: Path) -> Path:
    """确保目录存在，返回 Path。"""
    path.mkdir(parents=True, exist_ok=True)
    return path


def read_json(path: Path) -> Any:
    """读取 JSON 文件，不存在返回 None。"""
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, data: Any, indent: int = 2) -> None:
    """写入 JSON 文件（原子写入）。"""
    ensure_dir(path.parent)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
    tmp.replace(path)


def read_text(path: Path, default: str = "") -> str:
    """读取文本文件，不存在返回 default。"""
    if not path.exists():
        return default
    return path.read_text(encoding="utf-8")


def write_text(path: Path, content: str) -> None:
    """写入文本文件。"""
    ensure_dir(path.parent)
    path.write_text(content, encoding="utf-8")


def read_yaml(path: Path) -> Any:
    """读取 YAML 文件，不存在返回 None。"""
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def write_yaml(path: Path, data: Any) -> None:
    """写入 YAML 文件。"""
    ensure_dir(path.parent)
    with open(path, "w", encoding="utf-8") as f:
        yaml.dump(data, f, allow_unicode=True, default_flow_style=False)


def slugify(text: str) -> str:
    """将文本转为 slug（用于目录名/文件名）。"""
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_-]+", "_", text)
    return text[:64]


# ── 命令执行 ──────────────────────────────────────────────────────────────────

def run_command(
    cmd: list[str],
    cwd: Path | None = None,
    timeout: int = 60,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    """
    执行 shell 命令，返回 (returncode, stdout, stderr)。
    """
    result = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )
    return result.returncode, result.stdout, result.stderr


# ── 路径解析 ──────────────────────────────────────────────────────────────────

def resolve_project_root(project_name: str, base_dir: Path) -> Path:
    """返回某个项目的工作区根目录。"""
    return base_dir / project_name


def stage_dir(project_root: Path, stage_id: str) -> Path:
    """
    返回某个阶段的目录。
    stage_id: "01_literature" | "02_experiment_design" | "03_analysis" | "04_writing" | "05_review"
    """
    return project_root / stage_id
