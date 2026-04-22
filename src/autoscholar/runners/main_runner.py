"""
MainRunner — 主调度器

负责按顺序调用各阶段 Runner，是 cli.py 的核心委托对象。
cli.py 只做参数解析，所有执行逻辑都在这里。

独立运行（全流程）：
  python -m autoscholar.runners.main_runner
  python -m autoscholar.runners.main_runner --stage 3
  python -m autoscholar.runners.main_runner --from-stage 2 --to-stage 4
  python -m autoscholar.runners.main_runner --auto
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Type

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box

from ..config import AutoScholarConfig, load_config
from ..state import ProjectSession, STAGE_IDS, STAGE_NAMES
from .base_runner import BaseStageRunner, _resolve_session
from .stage01_runner import Stage01Runner
from .stage02_runner import Stage02Runner
from .stage03_runner import Stage03Runner
from .stage04_runner import Stage04Runner
from .stage05_runner import Stage05Runner

console = Console()

# 阶段编号 → Runner 类的映射（唯一维护点）
STAGE_RUNNER_MAP: dict[int, Type[BaseStageRunner]] = {
    1: Stage01Runner,
    2: Stage02Runner,
    3: Stage03Runner,
    4: Stage04Runner,
    5: Stage05Runner,
}

# 阶段编号 → stage_id 的映射
STAGE_ID_MAP: dict[int, str] = {
    1: "01_literature",
    2: "02_experiment_design",
    3: "03_analysis",
    4: "04_writing",
    5: "05_review",
}


class MainRunner:
    """
    主调度器：按顺序调用各阶段 Runner。

    用法：
      runner = MainRunner(config, session)
      runner.run_all(auto_mode=True)          # 全流程
      runner.run_stage(3)                     # 只运行阶段3
      runner.run_range(from_stage=2, to_stage=4)  # 运行阶段2-4
    """

    def __init__(self, config: AutoScholarConfig, session: ProjectSession) -> None:
        self.config = config
        self.session = session

    def run_all(
        self,
        stream: bool = True,
        auto_mode: bool = False,
        skip_completed: bool = True,
    ) -> bool:
        """
        运行全部5个阶段。
        skip_completed=True 时跳过已完成的阶段（支持断点续跑）。
        返回 True 表示全部成功。
        """
        return self.run_range(1, 5, stream=stream, auto_mode=auto_mode, skip_completed=skip_completed)

    def run_stage(self, stage_num: int, stream: bool = True, auto_mode: bool = False) -> bool:
        """运行单个阶段。返回 True 表示成功。"""
        runner_cls = STAGE_RUNNER_MAP.get(stage_num)
        if runner_cls is None:
            console.print(f"[red]无效阶段编号：{stage_num}（有效范围：1-5）[/red]")
            return False

        runner = runner_cls(self.config, self.session)
        result = runner.execute(stream=stream, auto_mode=auto_mode)

        if result.ok and not auto_mode:
            runner.prompt_user(result, auto_mode=False)

        return result.ok

    def run_range(
        self,
        from_stage: int,
        to_stage: int,
        stream: bool = True,
        auto_mode: bool = False,
        skip_completed: bool = True,
    ) -> bool:
        """
        运行指定范围内的阶段（含两端）。
        返回 True 表示全部成功。
        """
        for stage_num in range(from_stage, to_stage + 1):
            stage_id = STAGE_ID_MAP.get(stage_num, "")
            runner_cls = STAGE_RUNNER_MAP.get(stage_num)
            if runner_cls is None:
                continue

            # 跳过已完成的阶段
            if skip_completed and stage_id:
                state = self.session.stage(stage_id)
                if state.status == "completed":
                    console.print(
                        f"[dim]✓ 阶段{stage_num}（{STAGE_NAMES.get(stage_id, '')}）"
                        f"已完成，跳过。[/dim]"
                    )
                    continue

            runner = runner_cls(self.config, self.session)
            result = runner.execute(stream=stream, auto_mode=auto_mode)

            if not result.ok:
                console.print(f"\n[red]阶段{stage_num}失败，流程中止。[/red]")
                return False

            # 用户确认（非最后阶段 + 非自动模式）
            if stage_num < to_stage and not auto_mode:
                should_continue = runner.prompt_user(result, auto_mode=False)
                if not should_continue:
                    console.print(
                        f"\n[yellow]已在阶段{stage_num}暂停。"
                        f"准备好后运行 [bold]as run --stage {stage_num + 1}[/bold] 继续。[/yellow]"
                    )
                    return False
            elif stage_num == to_stage:
                runner.prompt_user(result, auto_mode=auto_mode)

        return True

    def print_status(self) -> None:
        """打印所有阶段的状态表。"""
        STATUS_COLORS = {
            "pending":      "dim",
            "running":      "yellow",
            "waiting_user": "cyan",
            "completed":    "green",
            "failed":       "red",
        }
        STATUS_ICONS = {
            "pending":      "○",
            "running":      "◎",
            "waiting_user": "◷",
            "completed":    "✓",
            "failed":       "✗",
        }

        table = Table(box=box.SIMPLE, show_header=True, header_style="bold")
        table.add_column("阶段", style="bold")
        table.add_column("主输出文件")
        table.add_column("状态")
        table.add_column("更新时间")
        table.add_column("下一步提示")

        result_files = {
            "01_literature":        "01_result.md",
            "02_experiment_design": "02_result.md",
            "03_analysis":          "03_result.md",
            "04_writing":           "04_result.md",
            "05_review":            "05_result.md",
        }

        for stage_id in STAGE_IDS:
            state = self.session.stage(stage_id)
            color = STATUS_COLORS.get(state.status, "white")
            icon  = STATUS_ICONS.get(state.status, "?")
            status_str = f"[{color}]{icon} {state.status}[/{color}]"
            updated = state.updated_at[:16].replace("T", " ") if state.updated_at else "-"
            next_action = state.next_action
            if len(next_action) > 35:
                next_action = next_action[:35] + "..."
            table.add_row(
                STAGE_NAMES.get(stage_id, stage_id),
                result_files.get(stage_id, "-"),
                status_str,
                updated,
                next_action or "-",
            )

        console.print(Panel(
            f"项目：[bold]{self.session.name}[/bold]\n"
            f"研究问题：{self.session.topic}",
            border_style="cyan",
        ))
        console.print(table)


# ── 独立运行入口 ──────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="AutoScholar 主调度器",
    )
    parser.add_argument("--project",    default=None, help="项目目录路径")
    parser.add_argument("--config",     default=None, help="配置文件路径")
    parser.add_argument("--stage",      type=int, default=None, help="只运行指定阶段（1-5）")
    parser.add_argument("--from-stage", type=int, default=1,    help="起始阶段（默认1）")
    parser.add_argument("--to-stage",   type=int, default=5,    help="结束阶段（默认5）")
    parser.add_argument("--no-stream",  action="store_true",    help="不使用流式输出")
    parser.add_argument("--auto",       action="store_true",    help="全自动模式（跳过用户确认）")
    parser.add_argument("--no-skip",    action="store_true",    help="不跳过已完成的阶段")
    parser.add_argument("--status",     action="store_true",    help="只查看状态，不运行")
    args = parser.parse_args(argv)

    cfg = load_config(Path(args.config) if args.config else None)
    session = _resolve_session(args.project, cfg)
    if session is None:
        sys.exit(1)

    runner = MainRunner(cfg, session)

    if args.status:
        runner.print_status()
        return

    stream = not args.no_stream
    skip = not args.no_skip

    if args.stage is not None:
        ok = runner.run_stage(args.stage, stream=stream, auto_mode=args.auto)
    else:
        ok = runner.run_range(
            from_stage=args.from_stage,
            to_stage=args.to_stage,
            stream=stream,
            auto_mode=args.auto,
            skip_completed=skip,
        )

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
