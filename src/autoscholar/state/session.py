"""
AutoScholar 阶段状态管理。

每个阶段目录下有一个 state.json，记录该阶段的进度、输入输出文件路径、
运行历史和错误信息，支持断点续跑。

state.json 数据结构：
{
  "stage_id": "01_literature",
  "status": "pending" | "running" | "waiting_user" | "completed" | "failed",
  "created_at": "<ISO UTC>",
  "updated_at": "<ISO UTC>",
  "inputs": {
    // 本阶段消费的文件（key: 逻辑名, value: 相对路径）
    "topic": "project.yaml"
  },
  "outputs": {
    // 本阶段产出的文件（key: 逻辑名, value: 相对路径）
    "report": "01_literature/analysis_report.md"
  },
  "runs": [
    {
      "run_id": "abc12345",
      "started_at": "<ISO UTC>",
      "finished_at": "<ISO UTC>",
      "model": "claude-sonnet-4-6",
      "tokens_used": 12345,
      "status": "completed" | "failed",
      "error": null | "<error message>"
    }
  ],
  "user_notes": "",          // 用户在审阅时填写的备注
  "next_action": ""          // AI 给出的下一步建议
}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..shared import generate_id, read_json, utc_now, write_json

StageStatus = Literal["pending", "running", "waiting_user", "completed", "failed"]

STAGE_IDS = [
    "01_literature",
    "02_experiment_design",
    "03_analysis",
    "04_writing",
    "05_review",
]

STAGE_NAMES = {
    "01_literature":        "文献调研",
    "02_experiment_design": "实验设计",
    "03_analysis":          "数据分析",
    "04_writing":           "论文写作",
    "05_review":            "审稿与修订",
}


@dataclass
class RunRecord:
    run_id: str
    started_at: str
    model: str
    finished_at: str = ""
    tokens_used: int = 0
    status: str = "running"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "model": self.model,
            "tokens_used": self.tokens_used,
            "status": self.status,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RunRecord:
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class StageState:
    """单个阶段的状态对象。"""
    stage_id: str
    stage_dir: Path
    status: StageStatus = "pending"
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    inputs: dict[str, str] = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)
    runs: list[RunRecord] = field(default_factory=list)
    user_notes: str = ""
    next_action: str = ""

    # ── 持久化 ────────────────────────────────────────────────────────────────

    @property
    def state_path(self) -> Path:
        return self.stage_dir / "state.json"

    def save(self) -> None:
        self.updated_at = utc_now()
        write_json(self.state_path, {
            "stage_id": self.stage_id,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "runs": [r.to_dict() for r in self.runs],
            "user_notes": self.user_notes,
            "next_action": self.next_action,
        })

    @classmethod
    def load(cls, stage_dir: Path, stage_id: str) -> StageState:
        """从 state.json 加载，不存在则返回初始状态。"""
        raw = read_json(stage_dir / "state.json")
        if raw is None:
            return cls(stage_id=stage_id, stage_dir=stage_dir)
        obj = cls(
            stage_id=raw["stage_id"],
            stage_dir=stage_dir,
            status=raw.get("status", "pending"),
            created_at=raw.get("created_at", utc_now()),
            updated_at=raw.get("updated_at", utc_now()),
            inputs=raw.get("inputs", {}),
            outputs=raw.get("outputs", {}),
            user_notes=raw.get("user_notes", ""),
            next_action=raw.get("next_action", ""),
        )
        obj.runs = [RunRecord.from_dict(r) for r in raw.get("runs", [])]
        return obj

    # ── 状态操作 ──────────────────────────────────────────────────────────────

    def start_run(self, model: str) -> RunRecord:
        run = RunRecord(run_id=generate_id("run_"), started_at=utc_now(), model=model)
        self.runs.append(run)
        self.status = "running"
        self.save()
        return run

    def finish_run(self, run: RunRecord, *, tokens_used: int = 0, error: str | None = None) -> None:
        run.finished_at = utc_now()
        run.tokens_used = tokens_used
        run.status = "failed" if error else "completed"
        run.error = error
        self.status = "failed" if error else "waiting_user"
        self.save()

    def mark_completed(self) -> None:
        self.status = "completed"
        self.save()

    def mark_failed(self, reason: str = "") -> None:
        self.status = "failed"
        if reason:
            self.next_action = reason
        self.save()

    def set_output(self, key: str, rel_path: str) -> None:
        self.outputs[key] = rel_path
        self.save()

    @property
    def is_done(self) -> bool:
        return self.status == "completed"

    @property
    def name(self) -> str:
        return STAGE_NAMES.get(self.stage_id, self.stage_id)


class ProjectSession:
    """
    一个研究项目的全局会话，管理所有五个阶段的状态。

    project.yaml 数据结构：
    {
      "project_id": "proj_abc123",
      "name": "项目名",
      "topic": "研究问题描述",
      "created_at": "<ISO UTC>",
      "updated_at": "<ISO UTC>",
      "current_stage": "01_literature",
      "git_enabled": true
    }
    """

    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root
        self._meta: dict[str, Any] = {}
        self._stages: dict[str, StageState] = {}
        self._load()

    # ── 持久化 ────────────────────────────────────────────────────────────────

    def _load(self) -> None:
        from ..shared import read_yaml
        meta = read_yaml(self.project_root / "project.yaml") or {}
        self._meta = meta
        for sid in STAGE_IDS:
            sdir = self.project_root / sid
            sdir.mkdir(parents=True, exist_ok=True)
            self._stages[sid] = StageState.load(sdir, sid)

    def save_meta(self) -> None:
        from ..shared import write_yaml
        self._meta["updated_at"] = utc_now()
        write_yaml(self.project_root / "project.yaml", self._meta)

    # ── 项目元信息 ────────────────────────────────────────────────────────────

    @property
    def project_id(self) -> str:
        return self._meta.get("project_id", "")

    @property
    def name(self) -> str:
        return self._meta.get("name", "Untitled Project")

    @property
    def topic(self) -> str:
        return self._meta.get("topic", "")

    @property
    def current_stage(self) -> str:
        return self._meta.get("current_stage", "01_literature")

    def set_current_stage(self, stage_id: str) -> None:
        self._meta["current_stage"] = stage_id
        self.save_meta()

    # ── 阶段访问 ──────────────────────────────────────────────────────────────

    def stage(self, stage_id: str) -> StageState:
        return self._stages[stage_id]

    def all_stages(self) -> list[StageState]:
        return [self._stages[sid] for sid in STAGE_IDS]

    def next_pending_stage(self) -> StageState | None:
        for sid in STAGE_IDS:
            s = self._stages[sid]
            if s.status != "completed":
                return s
        return None

    # ── 工厂方法 ──────────────────────────────────────────────────────────────

    @classmethod
    def create(
        cls,
        base_dir: Path,
        name: str,
        topic: str,
        git_enabled: bool = True,
    ) -> ProjectSession:
        """创建新项目。"""
        from ..shared import ensure_dir, slugify, write_yaml
        project_id = generate_id("proj_")
        project_root = base_dir / slugify(name)
        ensure_dir(project_root)

        # 初始化各阶段目录
        for sid in STAGE_IDS:
            ensure_dir(project_root / sid)
        # 阶段3需要 data/ 子目录供用户放数据
        ensure_dir(project_root / "03_analysis" / "data")
        ensure_dir(project_root / "03_analysis" / "code")
        ensure_dir(project_root / "03_analysis" / "figures")
        # 阶段1需要 input/ 子目录供用户放 PDF
        ensure_dir(project_root / "01_literature" / "input")
        ensure_dir(project_root / "01_literature" / "search_results")
        # 阶段4需要 sections/ 子目录
        ensure_dir(project_root / "04_writing" / "sections")

        meta = {
            "project_id": project_id,
            "name": name,
            "topic": topic,
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "current_stage": "01_literature",
            "git_enabled": git_enabled,
        }
        write_yaml(project_root / "project.yaml", meta)

        if git_enabled:
            try:
                import subprocess
                subprocess.run(["git", "init"], cwd=project_root, capture_output=True)
                gitignore = "*.pyc\n__pycache__/\n*.tmp\n"
                (project_root / ".gitignore").write_text(gitignore)
            except Exception:
                pass

        return cls(project_root)

    @classmethod
    def open(cls, project_root: Path) -> ProjectSession:
        """打开已有项目。"""
        if not (project_root / "project.yaml").exists():
            raise FileNotFoundError(f"项目不存在：{project_root}")
        return cls(project_root)
