"""
BaseStageRunner — 所有阶段控制器的抽象基类。

职责划分：
  pipeline/stageXX_*.py   纯 AI 交互逻辑（Agent），不关心 UI 和流程控制
  runners/stageXX_runner.py  阶段控制器：前置检查、调 Agent、后置处理、用户交互

每个子类需要实现：
  stage_num        int          阶段序号（1-5）
  stage_id         str          如 "01_literature"
  stage_name       str          如 "文献调研"
  result_filename  str          如 "01_result.md"
  _build_agent()   → StageAgent  构建本阶段的 Agent
  pre_check()      → (bool, str) 前置检查（返回 ok, 错误原因）
  post_run()       → None        运行成功后的后置操作（可选）
  prompt_user()    → bool        询问用户是否继续（可选，默认 True）

干预点机制：
  - 阶段前干预：pre_intervention()
  - 步骤前干预：before_step(step_name)
  - 步骤后干预：after_step(step_name, result)
  - 用户可修改输入、重新生成、跳过步骤

独立运行：
  python -m autoscholar.runners.stage01_runner
  python -m autoscholar.runners.stage01_runner --project ./workspace/my_project
"""

from __future__ import annotations

import abc
import argparse
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt

from ..config import AutoScholarConfig, DiscussionConfig, load_config
from ..pipeline.base import StageResult
from ..pipeline.smart_intervention import (
    SmartInterventionAgent,
    InterventionContext,
    InterventionDecision,
    UserActionType,
)
from ..state import ProjectSession, STAGE_NAMES

if TYPE_CHECKING:
    from ..pipeline.base import StageAgent

console = Console()


class InterventionMode(Enum):
    """干预模式。"""
    NONE = "none"           # 不干预
    BEFORE = "before"       # 步骤前干预
    AFTER = "after"         # 步骤后干预
    BOTH = "both"           # 前后都干预
    ASK = "ask"             # 询问用户选择


@dataclass
class InterventionPoint:
    """单个干预点配置。"""
    name: str                       # 步骤名称
    mode: InterventionMode = InterventionMode.ASK
    description: str = ""           # 描述
    allow_skip: bool = True         # 是否允许跳过
    allow_regenerate: bool = True   # 是否允许重新生成
    allow_edit: bool = True         # 是否允许编辑输入


@dataclass
class InterventionConfig:
    """阶段干预配置。"""
    enabled: bool = True            # 是否启用干预
    points: list[InterventionPoint] = field(default_factory=list)
    auto_continue_threshold: float = 0.8  # 自动继续的阈值

    def get_point(self, name: str) -> InterventionPoint | None:
        for p in self.points:
            if p.name == name:
                return p
        return None

    def should_intervene(self, point_name: str) -> bool:
        """判断是否需要干预。"""
        if not self.enabled:
            return False
        point = self.get_point(point_name)
        return point is not None


class BaseStageRunner(abc.ABC):
    """
    阶段控制器基类。

    控制流：
      validate() → pre_check() → _build_agent().run() → post_run() → prompt_user()
    """

    stage_num: int = 0              # 1-5
    stage_id: str = ""              # "01_literature"
    stage_name: str = ""            # "文献调研"
    result_filename: str = ""       # "01_result.md"（主输出文件名，仅用于提示）

    def __init__(self, config: AutoScholarConfig, session: ProjectSession) -> None:
        self.config = config
        self.session = session
        self.smart_intervention: SmartInterventionAgent | None = None
        self._init_smart_intervention()

    def _init_smart_intervention(self) -> None:
        """初始化智能干预 Agent。"""
        from ..config import InterventionConfig as ConfigIntervention
        from ..config.models import ResolvedAPIConfig

        # 获取阶段的干预配置
        intervention_cfg = self.config.intervention_for(self.stage_id) if hasattr(self.config, 'intervention_for') else None

        # 如果配置了智能干预，则初始化 Agent
        if intervention_cfg and intervention_cfg.get('enabled', False):
            # 从全局配置获取 API 信息
            api_cfg = self.config.api_for(self.stage_id)
            if api_cfg:
                self.smart_intervention = SmartInterventionAgent(api_cfg)

    # ── 子类必须实现 ──────────────────────────────────────────────────────────

    @abc.abstractmethod
    def _build_agent(self) -> "StageAgent":
        """构建本阶段的 Agent 实例。"""
        ...

    @abc.abstractmethod
    def pre_check(self) -> tuple[bool, str]:
        """
        前置检查：验证运行本阶段所需的条件是否满足。
        返回 (ok: bool, error_message: str)。
        ok=True 表示可以继续，False 表示阻断并打印 error_message。
        """
        ...

    # ── 子类可覆盖 ────────────────────────────────────────────────────────────

    def get_intervention_config(self) -> InterventionConfig:
        """
        获取本阶段的干预配置。
        子类可覆盖以自定义干预点。
        """
        return InterventionConfig(
            enabled=True,
            points=[
                InterventionPoint(
                    name="generate",
                    mode=InterventionMode.BOTH,
                    description="生成主输出",
                    allow_skip=False,
                    allow_regenerate=True,
                    allow_edit=True,
                ),
                InterventionPoint(
                    name="review",
                    mode=InterventionMode.AFTER,
                    description="审阅结果",
                    allow_skip=True,
                    allow_regenerate=True,
                    allow_edit=True,
                ),
            ],
        )

    def pre_intervention(self) -> bool:
        """
        阶段前干预：用户可在运行前修改配置/输入。
        如果启用了智能干预，AI 会自动判断是否需要用户介入。
        返回 False 表示用户取消阶段运行。
        """
        # 如果有智能干预 Agent，先让 AI 分析是否需要干预
        if self.smart_intervention:
            context = self._build_intervention_context("pre_stage")
            decision = self.smart_intervention.should_intervene(context)

            if decision.need_user_input:
                # AI 判断需要用户介入
                return self._handle_user_action(decision)

        return True

    def before_step(self, step_name: str, step_input: Any) -> Any:
        """
        步骤前干预：用户可修改步骤输入。
        返回修改后的输入。
        """
        return step_input

    def after_step(self, step_name: str, step_result: Any, auto_mode: bool = False) -> tuple[Any, bool]:
        """
        步骤后干预：用户可审查结果并决定下一步。
        如果启用了智能干预，AI 会自动判断是否需要用户介入。
        返回 (modified_result, should_continue)。
        """
        if auto_mode:
            return step_result, True

        # 如果有智能干预 Agent，让 AI 判断是否需要干预
        if self.smart_intervention:
            context = self._build_intervention_context("after_step", step_name, step_result)
            decision = self.smart_intervention.should_intervene(context)

            if decision.need_user_input:
                # AI 判断需要用户介入
                return self._handle_user_action_with_result(decision, step_result)

            # AI 判断可以自动继续，但可以给用户一个提示
            if decision.can_auto_continue and decision.auto_continue_condition:
                console.print(f"[dim]{decision.auto_continue_condition}[/dim]")

        # 使用传统的干预模式
        config = self.get_intervention_config()
        point = config.get_point(step_name)

        if not point or point.mode not in (InterventionMode.AFTER, InterventionMode.BOTH):
            return step_result, True

        console.print(f"\n[yellow]步骤 [{step_name}] 完成[/yellow]")
        console.print(f"结果：{str(step_result)[:200]}...")

        if not point.allow_skip and not point.allow_regenerate:
            return step_result, True

        # 询问用户操作
        choices = ["继续"]
        if point.allow_regenerate:
            choices.append("重新生成")
        if point.allow_edit:
            choices.append("编辑结果")
        if point.allow_skip:
            choices.append("跳过")

        console.print("\n[cyan]请选择操作：[/cyan]")
        for i, c in enumerate(choices):
            console.print(f"  {i+1}. {c}")

        choice = Prompt.ask("选择", choices=[str(i+1) for i in range(len(choices))], default="1")

        if choice == "1":  # 继续
            return step_result, True
        elif choice == "2" and point.allow_regenerate:  # 重新生成
            return None, "regenerate"
        elif choice == "3" and point.allow_edit:  # 编辑
            console.print("[cyan]请输入修改后的内容：[/cyan]")
            new_content = Prompt.ask("内容", default=str(step_result))
            return new_content, True
        elif choice == "4" and point.allow_skip:  # 跳过
            return step_result, False

        return step_result, True

    def post_run(self, result: StageResult) -> None:
        """
        运行成功后的后置操作（可选）。
        例如：检查输出文件是否完整、打印特定提示、创建辅助目录等。
        """

    def prompt_user(self, result: StageResult, auto_mode: bool = False) -> bool:
        """
        询问用户是否确认结果并继续下一阶段。
        auto_mode=True 时跳过确认，直接返回 True。
        返回 False 表示用户选择暂停。
        """
        if auto_mode:
            return True
        sdir = self.session.project_root / self.stage_id
        console.print(
            f"\n[yellow]请查看 [bold]{self.stage_id}/{self.result_filename}[/bold]，"
            f"确认结果后继续。[/yellow]"
        )
        return Confirm.ask("结果符合预期，继续下一阶段？", default=True)

    def _build_intervention_context(
        self,
        trigger: str,
        step_name: str = "",
        step_result: Any = None,
    ) -> InterventionContext:
        """
        构建干预上下文，供智能干预 Agent 分析。

        Args:
            trigger: 触发点 ("pre_stage", "after_step", etc.)
            step_name: 步骤名称
            step_result: 步骤结果
        """
        # 收集历史阶段结果
        previous_results = {}
        for stage_id in self.session.stage_ids:
            stage = self.session.stage(stage_id)
            if stage.status and stage.last_run:
                previous_results[stage_id] = stage.last_run.summary or ""

        # 获取质量评分（如果有）
        quality_scores = {}
        if step_result and hasattr(step_result, 'quality_score'):
            quality_scores['overall'] = step_result.quality_score

        # 构建项目状态摘要
        project_status = self.smart_intervention.analyze_project_status(self.session) if self.smart_intervention else ""

        # 输出摘要
        step_output_summary = ""
        if step_result:
            if hasattr(step_result, 'summary'):
                step_output_summary = step_result.summary or ""
            elif hasattr(step_result, 'output_files'):
                step_output_summary = str(step_result.output_files)[:500]
            else:
                step_output_summary = str(step_result)[:500]

        return InterventionContext(
            stage_num=self.stage_num,
            stage_name=self.stage_name,
            current_step=step_name or trigger,
            step_input=None,
            step_output=step_result,
            step_output_summary=step_output_summary,
            previous_steps_results=previous_results,
            quality_scores=quality_scores,
            errors=[],
            session=self.session,
            project_status_summary=project_status,
        )

    def _handle_user_action(self, decision: InterventionDecision) -> bool:
        """
        处理智能干预决策（阶段前）。
        返回是否继续执行。
        """
        if not self.smart_intervention:
            return True

        # 生成用户友好的提示
        prompt = self.smart_intervention.generate_user_prompt(decision)
        console.print(Panel(prompt, title="需要您的帮助", border_style="yellow"))

        # 根据决策类型处理
        if decision.user_action_type == UserActionType.CONFIRM:
            # 让用户确认选项
            if decision.suggested_options:
                console.print("\n[cyan]请选择：[/cyan]")
                for i, opt in enumerate(decision.suggested_options):
                    console.print(f"  {i+1}. {opt}")

                choice = Prompt.ask(
                    "选择",
                    choices=[str(i+1) for i in range(len(decision.suggested_options))],
                    default="1"
                )
                # 用户确认后可以继续
                return True
            return True

        elif decision.user_action_type == UserActionType.SKIP:
            # 询问是否跳过
            if Confirm.ask("是否确认跳过？", default=False):
                return False
            return True

        elif decision.user_action_type in (UserActionType.DOWNLOAD_DATASET, UserActionType.ADD_PAPER):
            # 等待用户完成操作后继续
            if Confirm.ask("完成后请确认继续", default=True):
                return True
            return False

        elif decision.user_action_type == UserActionType.EDIT:
            # 用户需要编辑内容
            console.print("[cyan]请完成编辑，完成后告诉我继续。[/cyan]")
            return True

        else:
            # 其他类型，等待用户确认
            return Confirm.ask("了解，继续执行？", default=True)

    def _handle_user_action_with_result(
        self,
        decision: InterventionDecision,
        step_result: Any,
    ) -> tuple[Any, bool]:
        """
        处理智能干预决策（步骤后）。
        返回 (modified_result, continue_flag)。
        """
        if not self.smart_intervention:
            return step_result, True

        # 生成用户友好的提示
        prompt = self.smart_intervention.generate_user_prompt(decision)
        console.print(Panel(prompt, title="需要您的帮助", border_style="yellow"))

        # 根据决策类型处理
        if decision.user_action_type == UserActionType.CONFIRM:
            # 让用户确认选项
            if decision.suggested_options:
                console.print("\n[cyan]请选择：[/cyan]")
                for i, opt in enumerate(decision.suggested_options):
                    console.print(f"  {i+1}. {opt}")

                choice = Prompt.ask(
                    "选择",
                    choices=[str(i+1) for i in range(len(decision.suggested_options))],
                    default="1"
                )
            return step_result, True

        elif decision.user_action_type == UserActionType.SKIP:
            if Confirm.ask("是否确认跳过此步骤？", default=False):
                return step_result, False
            return step_result, True

        elif decision.user_action_type == UserActionType.REVIEW_OUTPUT:
            # 让用户审阅输出
            if Confirm.ask("输出是否符合预期？", default=True):
                return step_result, True
            else:
                # 用户不满意，提供编辑选项
                new_content = Prompt.ask("请输入修改后的内容（或输入 'r' 重新生成）", default="r")
                if new_content.lower() == "r":
                    return None, "regenerate"
                return new_content, True

        elif decision.user_action_type == UserActionType.PROVIDE_FEEDBACK:
            # 需要用户反馈
            feedback = Prompt.ask("请提供您的反馈意见", default="")
            return step_result, True

        elif decision.user_action_type == UserActionType.EDIT:
            # 需要用户编辑
            new_content = Prompt.ask("请输入修改后的内容", default=str(step_result)[:500])
            return new_content, True

        # 默认返回原始结果并继续
        return step_result, True

    # ── 核心执行流程（不建议子类覆盖） ────────────────────────────────────────

    def execute(
        self,
        stream: bool = True,
        auto_mode: bool = False,
        enable_intervention: bool = True,
    ) -> StageResult:
        """
        完整执行本阶段。

        流程：
          1. 阶段前干预 (pre_intervention)
          2. 前置检查 (pre_check)
          3. 运行 Agent（期间可干预步骤）
          4. 后置处理 (post_run)
          5. 用户确认 (prompt_user)

        Args:
            stream: 是否使用流式输出
            auto_mode: 自动模式（跳过用户确认和干预）
            enable_intervention: 是否启用干预机制
        """
        # 打印阶段标题
        console.print(Panel(
            f"[bold]阶段 {self.stage_num}：{self.stage_name}[/bold]\n"
            f"[dim]主输出：{self.stage_id}/{self.result_filename}[/dim]",
            border_style="blue",
        ))

        # 阶段前干预
        if enable_intervention and not self.pre_intervention():
            console.print("[yellow]用户取消阶段运行[/yellow]")
            return StageResult(ok=False, output_files={}, summary="用户取消", error="用户取消")

        # 前置检查
        ok, reason = self.pre_check()
        if not ok:
            console.print(f"[red]✗ 前置检查失败：{reason}[/red]")
            return StageResult(ok=False, output_files={}, summary="", error=reason)

        # 运行 Agent
        agent = self._build_agent()

        # 如果启用干预，包装执行过程
        if enable_intervention:
            result = self._run_with_intervention(agent, stream, auto_mode)
        else:
            result = agent.run(self.session, stream=stream)

        if not result.ok:
            console.print(f"\n[red]✗ 阶段失败：{result.error}[/red]")
            return result

        # 成功提示
        console.print(f"\n[green]✓ {result.summary}[/green]")

        # 后置操作
        self.post_run(result)

        return result

    def _run_with_intervention(
        self,
        agent: "StageAgent",
        stream: bool,
        auto_mode: bool,
    ) -> StageResult:
        """
        带干预的执行流程。

        子类可覆盖此方法以自定义干预逻辑。
        默认实现对 generate 和 review 步骤提供干预。
        """
        config = self.get_intervention_config()

        # === 步骤前干预 ===
        if config.should_intervene("generate"):
            # 允许用户在生成前修改输入
            pass  # 具体实现由子类完成

        # === 运行 Agent ===
        result = agent.run(self.session, stream=stream)

        # === 步骤后干预 ===
        if result.ok and config.should_intervene("generate"):
            modified_result, continue_flag = self.after_step(
                "generate", result, auto_mode
            )

            if continue_flag == "regenerate":
                # 重新生成
                console.print("[cyan]正在重新生成...[/cyan]")
                result = agent.run(self.session, stream=stream)
            elif continue_flag is False:
                # 用户选择停止
                return StageResult(
                    ok=False,
                    output_files=result.output_files,
                    summary="用户中断",
                    error="用户选择停止",
                )
            elif modified_result != result:
                # 用户编辑了结果
                # 更新输出文件
                state = self.session.stage(self.stage_id)
                for key, path in result.output_files.items():
                    if hasattr(agent, 'write_output'):
                        agent.write_output(
                            self.session,
                            state,
                            path.name,
                            str(modified_result),
                            key,
                        )

        return result

    # ── 独立运行入口 ──────────────────────────────────────────────────────────

    @classmethod
    def standalone(cls, argv: list[str] | None = None) -> None:
        """
        独立运行入口，供 `if __name__ == "__main__"` 调用。

        用法：
          python -m autoscholar.runners.stageXX_runner
          python -m autoscholar.runners.stageXX_runner --project ./workspace/my_proj
          python -m autoscholar.runners.stageXX_runner --no-stream --auto
        """
        parser = argparse.ArgumentParser(
            description=f"AutoScholar 阶段{cls.stage_num}独立运行：{cls.stage_name}",
        )
        parser.add_argument("--project", default=None, help="项目目录路径")
        parser.add_argument("--config",  default=None, help="配置文件路径")
        parser.add_argument("--no-stream", action="store_true", help="不使用流式输出")
        parser.add_argument("--auto",    action="store_true", help="自动模式（跳过用户确认）")
        args = parser.parse_args(argv)

        cfg = load_config(Path(args.config) if args.config else None)
        session = _resolve_session(args.project, cfg)
        if session is None:
            sys.exit(1)

        runner = cls(cfg, session)
        result = runner.execute(stream=not args.no_stream, auto_mode=args.auto)
        sys.exit(0 if result.ok else 1)


# ── 工具函数（供各 runner 模块的 __main__ 使用） ──────────────────────────────

def _resolve_session(project_path: str | None, cfg: AutoScholarConfig) -> ProjectSession | None:
    """定位项目 Session。"""
    if project_path:
        try:
            return ProjectSession.open(Path(project_path))
        except FileNotFoundError as e:
            console.print(f"[red]{e}[/red]")
            return None

    # 检查当前目录
    if (Path(".") / "project.yaml").exists():
        try:
            return ProjectSession.open(Path("."))
        except Exception:
            pass

    # workspace 下最近的项目
    base = Path(cfg.workspace.base_dir)
    if base.exists():
        projects = sorted(
            [d for d in base.iterdir() if (d / "project.yaml").exists()],
            key=lambda d: d.stat().st_mtime,
            reverse=True,
        )
        if projects:
            try:
                return ProjectSession.open(projects[0])
            except Exception:
                pass

    console.print("[red]未找到项目。请用 --project 指定项目目录，或先运行 as new 创建项目。[/red]")
    return None
