"""
阶段4控制器：论文写作

独立运行：
  python -m autoscholar.runners.stage04_runner
  python -m autoscholar.runners.stage04_runner --project ./workspace/my_proj

可调试/修改的控制点：
  pre_check()   → 修改对前序阶段的依赖要求（如允许跳过阶段3）
  post_run()    → 修改写作完成后的操作（如自动调用 LaTeX 编译）
  prompt_user() → 修改论文审阅确认逻辑
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm

from ..config import AutoScholarConfig
from ..pipeline.base import StageResult
from ..pipeline.stage04_writing import WritingAgent
from ..state import ProjectSession
from .base_runner import BaseStageRunner

console = Console()


class Stage04Runner(BaseStageRunner):
    """论文写作阶段控制器。"""

    stage_num = 4
    stage_id = "04_writing"
    stage_name = "论文写作"
    result_filename = "04_result.md"

    def _build_agent(self) -> WritingAgent:
        return WritingAgent(self.config)

    def pre_check(self) -> tuple[bool, str]:
        """
        前置检查：
        - 至少需要阶段1和阶段3的产出（阶段2可选，但建议有）
        """
        missing = []

        lit_path = self.session.project_root / "01_literature" / "01_result.md"
        if not lit_path.exists():
            missing.append("01_literature/01_result.md（文献分析报告）")

        results_path = self.session.project_root / "03_analysis" / "03_result.md"
        if not results_path.exists():
            missing.append("03_analysis/03_result.md（数据分析结论）")

        if missing:
            return False, "缺少以下前序阶段产出：\n" + "\n".join(f"  - {m}" for m in missing)

        # 阶段2产出可选，给出提示
        plan_path = self.session.project_root / "02_experiment_design" / "02_result.md"
        if not plan_path.exists():
            console.print("[yellow]  ⚠ 02_experiment_design/02_result.md 不存在，写作将跳过实验方案参考。[/yellow]")

        # 图表统计
        figures_dir = self.session.project_root / "03_analysis" / "figures"
        fig_count = len(list(figures_dir.glob("*.png"))) if figures_dir.exists() else 0

        api_cfg = self.config.api_for("writing")
        console.print(
            f"[dim]  使用模型：{api_cfg.model}  "
            f"输出格式：{self.config.writing.output_format}  "
            f"可用图表：{fig_count} 张[/dim]"
        )
        console.print(
            f"[dim]  章节：{', '.join(self.config.writing.sections)}[/dim]"
        )
        return True, ""

    def post_run(self, result: StageResult) -> None:
        """后置操作：检查 LaTeX 和 PDF 产出情况。"""
        writing_dir = self.session.project_root / "04_writing"

        paper_md = writing_dir / "04_result.md"
        if paper_md.exists():
            size_kb = round(paper_md.stat().st_size / 1024, 1)
            console.print(f"[dim]  论文 Markdown：{size_kb} KB[/dim]")

        paper_tex = writing_dir / "paper.tex"
        if paper_tex.exists():
            console.print("[dim]  LaTeX 文件：paper.tex ✓[/dim]")

        paper_pdf = writing_dir / "paper.pdf"
        if paper_pdf.exists():
            console.print("[dim]  PDF：paper.pdf ✓[/dim]")
        else:
            console.print(
                "[dim]  PDF 未生成（需要本地 LaTeX 编译器）。\n"
                "  可手动运行：cd 04_writing && xelatex paper.tex[/dim]"
            )

    def prompt_user(self, result: StageResult, auto_mode: bool = False) -> bool:
        """询问用户确认论文。"""
        if auto_mode:
            return True
        console.print(
            f"\n[yellow]请打开 [bold]04_writing/04_result.md[/bold] 阅读论文全文。\n"
            f"如有 LaTeX：[bold]04_writing/paper.pdf[/bold][/yellow]"
        )
        return Confirm.ask("论文内容符合预期，继续审稿阶段？", default=True)


if __name__ == "__main__":
    Stage04Runner.standalone()
