"""
阶段1控制器：文献调研

独立运行：
  python -m autoscholar.runners.stage01_runner
  python -m autoscholar.runners.stage01_runner --project ./workspace/my_proj
  python -m autoscholar.runners.stage01_runner --no-stream

可调试/修改的控制点：
  pre_check()   → 修改前置条件（如强制要求本地 PDF 存在）
  post_run()    → 修改后置操作（如自动打开报告文件）
  prompt_user() → 修改用户确认逻辑
"""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm

from ..config import AutoScholarConfig
from ..pipeline.base import StageResult
from ..pipeline.stage01_literature import LiteratureAgent
from ..state import ProjectSession
from .base_runner import BaseStageRunner

console = Console()


class Stage01Runner(BaseStageRunner):
    """文献调研阶段控制器。"""

    stage_num = 1
    stage_id = "01_literature"
    stage_name = "文献调研"
    result_filename = "01_result.md"

    def _build_agent(self) -> LiteratureAgent:
        return LiteratureAgent(self.config)

    def pre_check(self) -> tuple[bool, str]:
        """
        前置检查：
        - 研究问题不能为空
        - （可选）检查 API key 是否配置
        """
        if not self.session.topic.strip():
            return False, "研究问题（topic）为空，请检查 project.yaml 中的 topic 字段。"

        api_cfg = self.config.api_for("literature")
        if not api_cfg.api_key:
            return False, (
                "未配置 API Key。\n"
                "请设置环境变量 ANTHROPIC_API_KEY，"
                "或在 config.yaml 的 llm.api_key 中填写。"
            )

        # 提示本地 PDF 情况（不阻断，只是告知）
        input_dir = self.session.project_root / "01_literature" / "input"
        pdf_count = len(list(input_dir.glob("*.pdf"))) if input_dir.exists() else 0
        if pdf_count > 0:
            console.print(f"[dim]  发现本地 PDF：{pdf_count} 篇（将与网络检索结果合并分析）[/dim]")
        else:
            console.print("[dim]  未发现本地 PDF，将仅使用网络检索。[/dim]")
            console.print(f"[dim]  （如需添加 PDF，请放入 01_literature/input/ 后重新运行）[/dim]")

        return True, ""

    def post_run(self, result: StageResult) -> None:
        """后置操作：提示用户报告位置。"""
        report_path = self.session.project_root / "01_literature" / "01_result.md"
        if report_path.exists():
            size_kb = round(report_path.stat().st_size / 1024, 1)
            console.print(f"[dim]  报告大小：{size_kb} KB[/dim]")

    def prompt_user(self, result: StageResult, auto_mode: bool = False) -> bool:
        """询问用户是否确认文献分析结果。"""
        if auto_mode:
            return True
        console.print(
            f"\n[yellow]请打开 [bold]01_literature/01_result.md[/bold] 审阅文献分析报告。\n"
            f"重点检查：研究背景是否准确、Gap 分析是否与你的研究方向吻合。[/yellow]"
        )
        return Confirm.ask("文献分析报告符合预期，继续进行实验设计？", default=True)


# ── 独立运行入口 ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    Stage01Runner.standalone()
