"""
阶段5控制器：审稿与修订

独立运行：
  python -m autoscholar.runners.stage05_runner
  python -m autoscholar.runners.stage05_runner --project ./workspace/my_proj

可调试/修改的控制点：
  pre_check()   → 修改对论文文件的检查逻辑
  post_run()    → 修改审稿完成后的操作（如生成 diff 报告）
  prompt_user() → 修改审稿结果确认逻辑（本阶段默认不需要确认）
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm

from ..config import AutoScholarConfig
from ..pipeline.base import StageResult
from ..pipeline.stage05_review import ReviewAgent
from ..state import ProjectSession
from .base_runner import BaseStageRunner

console = Console()


class Stage05Runner(BaseStageRunner):
    """审稿与修订阶段控制器。"""

    stage_num = 5
    stage_id = "05_review"
    stage_name = "审稿与修订"
    result_filename = "05_result.md"

    def _build_agent(self) -> ReviewAgent:
        return ReviewAgent(self.config)

    def pre_check(self) -> tuple[bool, str]:
        """
        前置检查：
        - 04_writing/04_result.md 必须存在
        """
        paper_path = self.session.project_root / "04_writing" / "04_result.md"
        if not paper_path.exists():
            return False, (
                "缺少论文文件（04_writing/04_result.md）。\n"
                "请先完成阶段4（论文写作）后再进行审稿。"
            )

        size_kb = round(paper_path.stat().st_size / 1024, 1)
        api_cfg = self.config.api_for("review")
        console.print(
            f"[dim]  论文大小：{size_kb} KB  "
            f"审稿人数量：{self.config.review.num_reviewers}  "
            f"使用模型：{api_cfg.model}[/dim]"
        )
        console.print(
            f"[dim]  审稿维度：{', '.join(self.config.review.review_aspects[:self.config.review.num_reviewers])}[/dim]"
        )
        return True, ""

    def post_run(self, result: StageResult) -> None:
        """后置操作：列出所有审稿产出文件。"""
        review_dir = self.session.project_root / "05_review"
        output_files = [
            ("05_result.md",       "综合审稿意见"),
            ("revision_notes.md",  "作者回应"),
            ("paper_revised.md",   "修订后论文"),
        ]
        console.print("\n[dim]  审稿产出文件：[/dim]")
        for filename, desc in output_files:
            path = review_dir / filename
            if path.exists():
                size_kb = round(path.stat().st_size / 1024, 1)
                console.print(f"[dim]    ✓ {filename} ({size_kb} KB) — {desc}[/dim]")
            else:
                console.print(f"[dim]    ✗ {filename} — {desc}（未生成）[/dim]")

        # 列出各审稿人文件
        individual_reviews = sorted(review_dir.glob("review_0*.md")) if review_dir.exists() else []
        if individual_reviews:
            console.print(f"[dim]    审稿人意见：{', '.join(f.name for f in individual_reviews)}[/dim]")

    def prompt_user(self, result: StageResult, auto_mode: bool = False) -> bool:
        """
        阶段5是最后阶段，不需要询问是否继续。
        只提示用户查看结果。
        """
        console.print(
            f"\n[green]全部阶段已完成！[/green]\n"
            f"  综合审稿意见：[bold]05_review/05_result.md[/bold]\n"
            f"  修订后论文：  [bold]05_review/paper_revised.md[/bold]\n"
            f"  作者回应：    [bold]05_review/revision_notes.md[/bold]"
        )
        return True  # 最后阶段，不阻断


if __name__ == "__main__":
    Stage05Runner.standalone()
