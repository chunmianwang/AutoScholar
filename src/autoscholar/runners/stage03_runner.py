"""
阶段3控制器：数据分析

独立运行：
  python -m autoscholar.runners.stage03_runner
  python -m autoscholar.runners.stage03_runner --project ./workspace/my_proj

可调试/修改的控制点：
  pre_check()   → 修改数据目录的检查逻辑（如允许特定格式/最小文件数）
  post_run()    → 修改图表生成后的处理（如自动打开图表目录）
  prompt_user() → 修改分析结果确认逻辑
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm
from rich.table import Table
from rich import box

from ..config import AutoScholarConfig
from ..pipeline.base import StageResult
from ..pipeline.stage03_analysis import AnalysisAgent
from ..state import ProjectSession
from .base_runner import BaseStageRunner

console = Console()

# 支持的数据文件格式
SUPPORTED_EXTENSIONS = {".csv", ".xlsx", ".xls", ".json", ".parquet", ".txt", ".tsv", ".npy", ".npz"}


class Stage03Runner(BaseStageRunner):
    """数据分析阶段控制器。"""

    stage_num = 3
    stage_id = "03_analysis"
    stage_name = "数据分析"
    result_filename = "03_result.md"

    def _build_agent(self) -> AnalysisAgent:
        return AnalysisAgent(self.config)

    def pre_check(self) -> tuple[bool, str]:
        """
        前置检查：
        - 阶段2的 02_result.md 必须存在
        - 03_analysis/data/ 下必须有数据文件
        - 列出数据清单供用户确认
        """
        plan_path = self.session.project_root / "02_experiment_design" / "02_result.md"
        if not plan_path.exists():
            return False, (
                "缺少实验方案（02_experiment_design/02_result.md）。\n"
                "请先完成阶段2（实验设计），或手动创建该文件后重试。"
            )

        # 扫描数据文件
        data_dir = self.session.project_root / "03_analysis" / "data"
        data_files = self._scan_data(data_dir)

        if not data_files:
            return False, (
                "03_analysis/data/ 目录下没有数据文件。\n"
                f"支持格式：{', '.join(sorted(SUPPORTED_EXTENSIONS))}\n"
                "请参考 02_experiment_design/data_requirements.md 准备数据后重试。"
            )

        # 打印数据清单
        self._print_data_inventory(data_files)

        api_cfg = self.config.api_for("analysis")
        console.print(f"[dim]  使用模型：{api_cfg.model}  超时：{self.config.analysis.execution_timeout}s[/dim]")
        return True, ""

    def post_run(self, result: StageResult) -> None:
        """后置操作：统计生成的图表文件。"""
        figures_dir = self.session.project_root / "03_analysis" / "figures"
        if figures_dir.exists():
            figures = list(figures_dir.glob("*.png")) + list(figures_dir.glob("*.pdf"))
            if figures:
                console.print(f"\n[dim]  生成图表 {len(figures)} 张：[/dim]")
                for f in sorted(figures):
                    size_kb = round(f.stat().st_size / 1024, 1)
                    console.print(f"[dim]    └── {f.name} ({size_kb} KB)[/dim]")

    def prompt_user(self, result: StageResult, auto_mode: bool = False) -> bool:
        """询问用户确认分析结论。"""
        if auto_mode:
            return True
        console.print(
            f"\n[yellow]请查看 [bold]03_analysis/03_result.md[/bold] 确认分析结论，\n"
            f"以及 [bold]03_analysis/figures/[/bold] 中的图表是否符合预期。[/yellow]"
        )
        return Confirm.ask("分析结论和图表符合预期，继续论文写作？", default=True)

    # ── 私有工具 ──────────────────────────────────────────────────────────────

    def _scan_data(self, data_dir: Path) -> list[dict]:
        if not data_dir.exists():
            return []
        files = []
        for f in data_dir.rglob("*"):
            if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS and f.name != "README.md":
                files.append({
                    "name": f.name,
                    "subdir": f.parent.name if f.parent != data_dir else "(根目录)",
                    "size_kb": round(f.stat().st_size / 1024, 1),
                    "ext": f.suffix.lower(),
                })
        return files

    def _print_data_inventory(self, files: list[dict]) -> None:
        table = Table(box=box.SIMPLE, show_header=True, header_style="dim")
        table.add_column("文件名")
        table.add_column("所在目录")
        table.add_column("大小")
        table.add_column("格式")
        for f in files:
            table.add_row(f["name"], f["subdir"], f"{f['size_kb']} KB", f["ext"])
        console.print("\n[dim]  检测到以下数据文件：[/dim]")
        console.print(table)


if __name__ == "__main__":
    Stage03Runner.standalone()
