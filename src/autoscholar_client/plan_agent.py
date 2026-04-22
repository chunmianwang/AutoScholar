"""
AutoScholar Client - Plan Agent

负责分析项目状态并生成执行计划，等待用户审批。
使用 Claude Code CLI 来分析和生成计划。
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .project_manager import (
    ProjectInfo,
    ProjectManager,
    STAGE_DIRS,
    STAGE_IDS,
    STAGE_NAMES,
)


@dataclass
class ExecutionStep:
    """执行步骤。"""
    step_id: str
    description: str
    stage_id: str
    command: str
    expected_outputs: list[str] = field(default_factory=list)
    estimated_time: str = ""


@dataclass
class ExecutionPlan:
    """执行计划。"""
    project_name: str
    current_status: str
    steps: list[ExecutionStep] = field(default_factory=list)
    reason: str = ""


class PlanAgent:
    """
    计划生成 Agent。

    职责：
    1. 分析项目当前状态
    2. 生成下一步执行计划
    3. 等待用户审批
    """

    def __init__(self, project_manager: ProjectManager):
        self.project_manager = project_manager

    def analyze_project(self, project: ProjectInfo) -> str:
        """
        分析项目状态，返回详细报告。

        Args:
            project: 项目信息

        Returns:
            格式化的状态报告
        """
        lines = [
            f"# 项目分析: {project.name}",
            f"",
            f"**研究问题**: {project.topic}",
            f"**项目目录**: {project.project_root}",
            f"",
            f"## 阶段状态",
        ]

        # 各阶段详情
        for stage_id in STAGE_IDS:
            state = project.stages.get(stage_id, None)
            stage_name = STAGE_NAMES.get(stage_id, stage_id)

            if state:
                status = state.status
                updated = state.updated_at[:16].replace("T", " ") if state.updated_at else "未运行"

                icon = {
                    "pending": "○ (待执行)",
                    "running": "◎ (进行中)",
                    "completed": "✓ (已完成)",
                    "failed": "✗ (失败)",
                }.get(status, f"? ({status})")

                lines.append(f"- **{stage_name}**: {icon}")
                lines.append(f"  - 更新于: {updated}")

                # 如果是失败状态，显示错误信息
                if status == "failed" and state.last_run:
                    lines.append(f"  - 错误: {state.last_run}")
            else:
                lines.append(f"- **{stage_name}**: ○ (待执行)")

        # 添加目录结构
        lines.append("")
        lines.append("## 目录结构")
        lines.append(self._get_directory_tree(project.project_root))

        return "\n".join(lines)

    def generate_plan(self, project: ProjectInfo) -> ExecutionPlan:
        """
        生成执行计划。

        Args:
            project: 项目信息

        Returns:
            ExecutionPlan 对象
        """
        # 找到下一个需要执行的阶段
        next_stage = self.project_manager.get_next_stage(project.project_root)

        if next_stage is None:
            return ExecutionPlan(
                project_name=project.name,
                current_status="全部完成",
                steps=[],
                reason="所有阶段已完成",
            )

        steps = []
        stage_name = STAGE_NAMES.get(next_stage, next_stage)

        # 根据阶段生成对应步骤
        if next_stage == "literature":
            steps.append(ExecutionStep(
                step_id="step_1",
                description=f"执行阶段1: {stage_name}",
                stage_id=next_stage,
                command=f"python -m autoscholar.runner stage01 --project {project.project_root}",
                expected_outputs=[
                    "01_literature/01_result.md",
                    "01_literature/search_results/",
                ],
                estimated_time="5-10分钟",
            ))

        elif next_stage == "experiment_design":
            steps.append(ExecutionStep(
                step_id="step_2",
                description=f"执行阶段2: {stage_name}",
                stage_id=next_stage,
                command=f"python -m autoscholar.runner stage02 --project {project.project_root}",
                expected_outputs=[
                    "02_experiment_design/02_result.md",
                    "02_experiment_design/data_requirements.md",
                ],
                estimated_time="3-5分钟",
            ))

        elif next_stage == "analysis":
            steps.append(ExecutionStep(
                step_id="step_3",
                description=f"执行阶段3: {stage_name}",
                stage_id=next_stage,
                command=f"python -m autoscholar.runner stage03 --project {project.project_root}",
                expected_outputs=[
                    "03_analysis/03_result.md",
                    "03_analysis/code/analysis_*.py",
                    "03_analysis/figures/",
                ],
                estimated_time="5-15分钟",
            ))

        elif next_stage == "writing":
            steps.append(ExecutionStep(
                step_id="step_4",
                description=f"执行阶段4: {stage_name}",
                stage_id=next_stage,
                command=f"python -m autoscholar.runner stage04 --project {project.project_root}",
                expected_outputs=[
                    "04_writing/04_result.md",
                    "04_writing/paper.tex",
                ],
                estimated_time="10-20分钟",
            ))

        elif next_stage == "review":
            steps.append(ExecutionStep(
                step_id="step_5",
                description=f"执行阶段5: {stage_name}",
                stage_id=next_stage,
                command=f"python -m autoscholar.runner stage05 --project {project.project_root}",
                expected_outputs=[
                    "05_review/review_*.md",
                    "05_review/05_result.md",
                    "05_review/paper_revised.md",
                ],
                estimated_time="5-10分钟",
            ))

        # 构建当前状态描述
        completed = self.project_manager.get_completed_stages(project.project_root)
        current_status = f"已完成 {len(completed)}/{len(STAGE_IDS)} 个阶段"

        return ExecutionPlan(
            project_name=project.name,
            current_status=current_status,
            steps=steps,
            reason=f"下一步: {stage_name}",
        )

    def format_plan(self, plan: ExecutionPlan) -> str:
        """
        格式化执行计划为可读文本。

        Args:
            plan: 执行计划

        Returns:
            格式化的计划文本
        """
        lines = [
            f"# 执行计划",
            f"",
            f"**项目**: {plan.project_name}",
            f"**当前状态**: {plan.current_status}",
            f"",
        ]

        if not plan.steps:
            lines.append("✓ 所有阶段已完成，无需执行。")
            return "\n".join(lines)

        lines.append(f"**原因**: {plan.reason}")
        lines.append("")
        lines.append("## 执行步骤")

        for i, step in enumerate(plan.steps, 1):
            lines.append(f"")
            lines.append(f"### 步骤 {i}: {step.description}")
            lines.append(f"")
            lines.append(f"- **阶段**: {STAGE_NAMES.get(step.stage_id, step.stage_id)}")
            lines.append(f"- **预计时间**: {step.estimated_time}")
            lines.append(f"- **预期输出**:")
            for output in step.expected_outputs:
                lines.append(f"  - `{output}`")

        return "\n".join(lines)

    def call_claude_for_analysis(self, project: ProjectInfo, question: str) -> str:
        """
        调用 Claude Code CLI 进行智能分析。

        Args:
            project: 项目信息
            question: 用户问题

        Returns:
            Claude 的回答
        """
        # 构建提示词
        project_analysis = self.analyze_project(project)

        prompt = f"""你是一个学术论文写作助手。请根据以下项目信息回答用户的问题。

## 项目分析
{project_analysis}

## 用户问题
{question}

请给出有帮助的回答。"""

        # 调用 Claude Code CLI
        try:
            result = subprocess.run(
                ["claude", "--print", prompt],
                capture_output=True,
                text=True,
                timeout=120,
            )
            return result.stdout if result.stdout else result.stderr
        except FileNotFoundError:
            return "错误: 未找到 Claude CLI，请确保已安装 Claude Code"
        except subprocess.TimeoutExpired:
            return "分析超时，请重试"
        except Exception as e:
            return f"分析出错: {e}"

    def _get_directory_tree(self, root: Path, max_depth: int = 3) -> str:
        """获取目录树。"""
        lines = []

        def walk(path: Path, prefix: str = "", depth: int = 0):
            if depth > max_depth:
                return

            try:
                items = sorted(path.iterdir(), key=lambda x: (not x.is_dir(), x.name))
            except PermissionError:
                return

            for i, item in enumerate(items):
                is_last = i == len(items) - 1
                connector = "└── " if is_last else "├── "

                if item.name.startswith("."):
                    continue

                lines.append(f"{prefix}{connector}{item.name}")

                if item.is_dir():
                    new_prefix = prefix + ("    " if is_last else "│   ")
                    walk(item, new_prefix, depth + 1)

        walk(root)
        return "\n".join(lines[:50])