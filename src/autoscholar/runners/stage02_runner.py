"""
阶段2控制器：实验设计

独立运行：
  python -m autoscholar.runners.stage02_runner
  python -m autoscholar.runners.stage02_runner --project ./workspace/my_proj

可调试/修改的控制点：
  pre_check()   → 修改对前序阶段完成的要求（如允许跳过阶段1）
  post_run()    → 在 data/ 下创建目录结构后的额外操作
  prompt_user() → 修改数据准备确认逻辑
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm
from rich.table import Table
from rich import box

from ..config import AutoScholarConfig
from ..pipeline.base import StageResult
from ..pipeline.stage02_experiment_design import ExperimentDesignAgent
from ..state import ProjectSession
from .base_runner import BaseStageRunner

console = Console()


class Stage02Runner(BaseStageRunner):
    """实验设计阶段控制器。"""

    stage_num = 2
    stage_id = "02_experiment_design"
    stage_name = "实验设计"
    result_filename = "02_result.md"

    def _build_agent(self) -> ExperimentDesignAgent:
        return ExperimentDesignAgent(self.config)

    def pre_check(self) -> tuple[bool, str]:
        """
        前置检查：
        - 阶段1的 01_result.md 必须存在
        """
        report_path = self.session.project_root / "01_literature" / "01_result.md"
        if not report_path.exists():
            return False, (
                "缺少文献分析报告（01_literature/01_result.md）。\n"
                "请先完成阶段1（文献调研），或手动创建该文件后重试。"
            )

        api_cfg = self.config.api_for("experiment_design")
        if not api_cfg.api_key:
            return False, "未配置 API Key。"

        console.print(
            f"[dim]  使用模型：{api_cfg.model}  "
            f"提案数量：{self.config.experiment_design.num_proposals}[/dim]"
        )
        return True, ""

    def post_run(self, result: StageResult) -> None:
        """后置操作：列出已创建的 data/ 子目录，提示用户准备数据。"""
        data_dir = self.session.project_root / "03_analysis" / "data"
        subdirs = [d for d in data_dir.iterdir() if d.is_dir()] if data_dir.exists() else []

        if subdirs:
            console.print("\n[dim]  已在 03_analysis/data/ 下创建以下数据目录：[/dim]")
            for d in subdirs:
                console.print(f"[dim]    └── {d.name}/[/dim]")

    def prompt_user(self, result: StageResult, auto_mode: bool = False) -> bool:
        """
        询问用户：
        1. 是否确认实验方案
        2. 数据是否准备好（非自动模式才提示）
        """
        if auto_mode:
            return True

        console.print(
            f"\n[yellow]请打开 [bold]02_experiment_design/02_result.md[/bold] "
            f"确认实验方案。\n"
            f"同时参考 [bold]02_experiment_design/data_requirements.md[/bold] "
            f"准备所需数据。[/yellow]"
        )

        if not Confirm.ask("实验方案符合预期？", default=True):
            console.print("[dim]已暂停。修改方案后可重新运行阶段2，或直接运行阶段3。[/dim]")
            return False

        # 检查数据是否已放入
        data_dir = self.session.project_root / "03_analysis" / "data"
        has_data = any(
            f.is_file() and f.name != "README.md"
            for f in data_dir.rglob("*")
        ) if data_dir.exists() else False

        if not has_data:
            console.print(
                "\n[yellow]⚠ 03_analysis/data/ 目录下尚未发现数据文件。\n"
                "请将数据放入对应子目录后，再运行阶段3（数据分析）。[/yellow]"
            )
            return Confirm.ask("数据已准备好，现在继续阶段3？", default=False)

        return True


if __name__ == "__main__":
    Stage02Runner.standalone()
