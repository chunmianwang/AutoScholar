"""
AutoScholar Client - Project Manager

负责项目的创建、加载和管理。
复用现有 AutoScholar 的项目结构和状态管理。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml


# 阶段定义
STAGE_IDS = [
    "literature",
    "experiment_design",
    "analysis",
    "writing",
    "review",
]

STAGE_NAMES = {
    "literature": "文献调研",
    "experiment_design": "实验设计",
    "analysis": "数据分析",
    "writing": "论文写作",
    "review": "审稿与修订",
}

STAGE_DIRS = {
    "literature": "01_literature",
    "experiment_design": "02_experiment_design",
    "analysis": "03_analysis",
    "writing": "04_writing",
    "review": "05_review",
}


@dataclass
class StageState:
    """阶段状态。"""
    status: str = "pending"  # pending, running, completed, failed
    updated_at: str = ""
    last_run: str = ""


@dataclass
class ProjectInfo:
    """项目信息。"""
    name: str
    topic: str
    created_at: str = ""
    project_root: Path | None = None
    stages: dict[str, StageState] = field(default_factory=dict)


class ProjectManager:
    """
    项目管理器。

    负责：
    1. 创建新项目
    2. 加载已有项目
    3. 管理项目状态
    4. 协调各阶段执行
    """

    def __init__(self, workspace_dir: Path | str | None = None):
        if workspace_dir is None:
            workspace_dir = Path.cwd() / "workspace"
        self.workspace_dir = Path(workspace_dir)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

    def create_project(self, name: str, topic: str, git_enabled: bool = True) -> ProjectInfo:
        """
        创建新项目。

        Args:
            name: 项目名称
            topic: 研究问题
            git_enabled: 是否启用 git

        Returns:
            ProjectInfo 对象
        """
        # 清理项目名（用于目录名）
        safe_name = self._sanitize_name(name)
        project_root = self.workspace_dir / safe_name

        if project_root.exists():
            raise ValueError(f"项目已存在: {project_root}")

        # 创建项目目录结构
        project_root.mkdir(parents=True, exist_ok=True)

        # 创建各阶段目录
        for stage_id in STAGE_IDS:
            stage_dir = project_root / STAGE_DIRS[stage_id]
            stage_dir.mkdir(parents=True, exist_ok=True)

            # 为阶段1创建 input 目录（用于放PDF）
            if stage_id == "literature":
                (stage_dir / "input").mkdir(parents=True, exist_ok=True)

            # 为阶段3创建 data 目录（用于放实验数据）
            if stage_id == "analysis":
                (stage_dir / "data").mkdir(parents=True, exist_ok=True)
                (stage_dir / "code").mkdir(parents=True, exist_ok=True)
                (stage_dir / "figures").mkdir(parents=True, exist_ok=True)

            # 为阶段4创建 sections 目录
            if stage_id == "writing":
                (stage_dir / "sections").mkdir(parents=True, exist_ok=True)

        # 创建 project.yaml
        project_yaml = {
            "name": name,
            "topic": topic,
            "created_at": datetime.now().isoformat(),
            "git_enabled": git_enabled,
        }
        with open(project_root / "project.yaml", "w", encoding="utf-8") as f:
            yaml.dump(project_yaml, f, allow_unicode=True)

        # 初始化阶段状态
        stages = {}
        for stage_id in STAGE_IDS:
            stages[stage_id] = StageState(status="pending")
        self._save_state(project_root, stages)

        # 初始化 git 仓库
        if git_enabled:
            self._init_git(project_root)

        return ProjectInfo(
            name=name,
            topic=topic,
            created_at=project_yaml["created_at"],
            project_root=project_root,
            stages=stages,
        )

    def open_project(self, name: str | None = None, path: Path | None = None) -> ProjectInfo:
        """
        打开已有项目。

        Args:
            name: 项目名称（相对于 workspace）
            path: 项目路径（绝对路径）

        Returns:
            ProjectInfo 对象
        """
        if path:
            project_root = Path(path)
        elif name:
            project_root = self.workspace_dir / self._sanitize_name(name)
        else:
            # 尝试从当前目录
            if (Path.cwd() / "project.yaml").exists():
                project_root = Path.cwd()
            else:
                # 使用最新的项目
                project_root = self._get_latest_project()

        if not project_root or not (project_root / "project.yaml").exists():
            raise ValueError("未找到项目")

        return self._load_project(project_root)

    def _load_project(self, project_root: Path) -> ProjectInfo:
        """加载项目。"""
        # 读取 project.yaml
        with open(project_root / "project.yaml", encoding="utf-8") as f:
            project_yaml = yaml.safe_load(f)

        # 读取状态
        stages = self._load_state(project_root)

        return ProjectInfo(
            name=project_yaml.get("name", ""),
            topic=project_yaml.get("topic", ""),
            created_at=project_yaml.get("created_at", ""),
            project_root=project_root,
            stages=stages,
        )

    def _load_state(self, project_root: Path) -> dict[str, StageState]:
        """加载项目状态。"""
        stages = {}
        for stage_id in STAGE_IDS:
            state_file = project_root / STAGE_DIRS[stage_id] / "state.json"
            if state_file.exists():
                with open(state_file, encoding="utf-8") as f:
                    data = yaml.safe_load(f) or {}
                    stages[stage_id] = StageState(
                        status=data.get("status", "pending"),
                        updated_at=data.get("updated_at", ""),
                        last_run=data.get("last_run", ""),
                    )
            else:
                stages[stage_id] = StageState(status="pending")
        return stages

    def _save_state(self, project_root: Path, stages: dict[str, StageState]) -> None:
        """保存项目状态。"""
        for stage_id, state in stages.items():
            state_file = project_root / STAGE_DIRS[stage_id] / "state.json"
            with open(state_file, "w", encoding="utf-8") as f:
                yaml.dump({
                    "status": state.status,
                    "updated_at": state.updated_at,
                    "last_run": state.last_run,
                }, f, allow_unicode=True)

    def update_stage_status(
        self,
        project_root: Path,
        stage_id: str,
        status: str,
        last_run: str = "",
    ) -> None:
        """
        更新阶段状态。

        Args:
            project_root: 项目根目录
            stage_id: 阶段ID
            status: 新状态
            last_run: 最后运行信息
        """
        stages = self._load_state(project_root)
        if stage_id in stages:
            stages[stage_id].status = status
            stages[stage_id].updated_at = datetime.now().isoformat()
            if last_run:
                stages[stage_id].last_run = last_run
        self._save_state(project_root, stages)

    def get_next_stage(self, project_root: Path) -> str | None:
        """
        获取下一个待执行的阶段。

        Returns:
            阶段ID，如果全部完成则返回 None
        """
        stages = self._load_state(project_root)
        for stage_id in STAGE_IDS:
            if stages.get(stage_id, StageState()).status != "completed":
                return stage_id
        return None

    def get_completed_stages(self, project_root: Path) -> list[str]:
        """获取已完成的阶段列表。"""
        stages = self._load_state(project_root)
        return [
            stage_id
            for stage_id, state in stages.items()
            if state.status == "completed"
        ]

    def _sanitize_name(self, name: str) -> str:
        """清理项目名称，生成安全的目录名。"""
        # 替换非法字符
        safe = name.replace("/", "-").replace("\\", "-")
        safe = safe.replace(":", "-").replace("*", "-")
        safe = safe.replace("?", "-").replace('"', "-")
        safe = safe.replace("<", "-").replace(">", "-")
        safe = safe.replace("|", "-")
        # 去除空格
        safe = safe.strip()
        return safe

    def _get_latest_project(self) -> Path | None:
        """获取最新的项目目录。"""
        if not self.workspace_dir.exists():
            return None

        projects = [
            d for d in self.workspace_dir.iterdir()
            if d.is_dir() and (d / "project.yaml").exists()
        ]

        if not projects:
            return None

        # 按修改时间排序
        projects.sort(key=lambda d: d.stat().st_mtime, reverse=True)
        return projects[0]

    def _init_git(self, project_root: Path) -> None:
        """初始化 git 仓库。"""
        import subprocess

        try:
            subprocess.run(
                ["git", "init"],
                cwd=project_root,
                capture_output=True,
                check=True,
            )
            # 创建 .gitignore
            gitignore = project_root / ".gitignore"
            with open(gitignore, "w") as f:
                f.write("__pycache__/\n*.pyc\n.env\n*.pdf\ndata/\nfigures/\n*.log\n")
        except Exception:
            pass  # git 不可用时忽略

    def list_projects(self) -> list[ProjectInfo]:
        """列出所有项目。"""
        if not self.workspace_dir.exists():
            return []

        projects = []
        for d in self.workspace_dir.iterdir():
            if d.is_dir() and (d / "project.yaml").exists():
                try:
                    projects.append(self._load_project(d))
                except Exception:
                    continue

        return sorted(projects, key=lambda p: p.created_at, reverse=True)