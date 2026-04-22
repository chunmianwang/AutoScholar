"""
阶段3：数据分析 (03_analysis)

输入：
  - 02_experiment_design/experiment_plan.md（阶段2产出）
  - 03_analysis/data/**（用户放入的数据文件）

输出：
  - 03_analysis/code/analysis_<n>.py   生成的分析代码
  - 03_analysis/figures/               自动生成的图表
  - 03_analysis/results.md             分析结论报告

核心特性：
  - AI 检测数据格式和质量，给出预处理建议
  - 对不适合的数据，给出具体原因和替代建议
  - 自动选择最合适的图表类型
  - 生成可复现的分析代码（用户可直接运行）
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..config import AutoScholarConfig
from ..shared import ensure_dir, read_text, write_text, utc_now
from ..state import ProjectSession
from .base import StageAgent, StageResult


class AnalysisAgent(StageAgent):
    stage_id = "03_analysis"
    stage_key = "analysis"
    system_prompt_name = "stage03_analysis"

    def run(self, session: ProjectSession, *, stream: bool = True) -> StageResult:
        """
        执行数据分析阶段。

        流程：
        1. 读取实验方案
        2. 扫描 data/ 目录，分析数据文件
        3. AI 评估数据质量 + 生成分析代码
        4. 执行代码，捕获输出
        5. AI 解读结果，生成图表 + results.md
        """
        state = session.stage(self.stage_id)
        sdir = self.stage_dir(session)

        # 检查前置条件
        plan_text = self.read_prev_output(session, "02_experiment_design", "plan")
        if not plan_text:
            return StageResult(
                ok=False,
                output_files={},
                summary="",
                error="缺少实验方案。请先完成阶段2（实验设计）。",
            )

        # 扫描数据目录
        data_dir = sdir / "data"
        data_inventory = self._scan_data_dir(data_dir)
        if not data_inventory:
            return StageResult(
                ok=False,
                output_files={},
                summary="",
                error=(
                    "03_analysis/data/ 目录为空。\n"
                    "请参考 02_experiment_design/data_requirements.md，"
                    "将数据文件放入对应子目录后重试。"
                ),
            )

        run = state.start_run(self.model)

        try:
            system = self.load_system_prompt()
            code_dir = ensure_dir(sdir / "code")
            figures_dir = ensure_dir(sdir / "figures")

            # ── Step 1: AI 评估数据质量 + 生成分析代码 ────────────────────────
            messages = [
                {
                    "role": "user",
                    "content": (
                        f"## 实验方案\n\n{plan_text}\n\n"
                        f"## 数据目录清单\n\n{self._format_inventory(data_inventory)}\n\n"
                        "请执行以下任务：\n"
                        "1. 评估每个数据文件是否适合对应的实验方案（格式、规模、质量）\n"
                        "2. 对不适合的数据，给出具体原因和改进/替代建议\n"
                        "3. 对适合的数据，生成完整的 Python 分析代码，包括：\n"
                        "   - 数据加载和预处理\n"
                        "   - 核心分析（统计检验/模型训练/对比实验等）\n"
                        "   - 图表生成（matplotlib/plotly，选择最合适的图表类型）\n"
                        "   - 结果保存到 figures/ 目录\n"
                        "4. 代码需要是完整可运行的 Python 脚本\n\n"
                        f"图表输出目录：{figures_dir}\n"
                        f"图表格式：{', '.join(self.config.analysis.figure_formats)}\n"
                        f"图表 DPI：{self.config.analysis.figure_dpi}\n\n"
                        "请先输出数据评估报告（用 ## 数据质量评估 标记），"
                        "然后输出 Python 代码（用 ```python 代码块），"
                        "代码块之前用注释说明这段代码对应哪个实验方案。"
                    ),
                }
            ]

            print("\n[阶段3] 正在让 Claude 评估数据并生成分析代码...\n")
            response, tokens_gen = self.call_claude(
                messages, system=system, max_tokens=8192, stream=stream
            )

            # 提取代码块
            code_blocks = self._extract_code_blocks(response)
            assessment = self._extract_assessment(response)

            # 保存代码文件
            code_paths = []
            for i, code in enumerate(code_blocks, 1):
                code_path = code_dir / f"analysis_{i:02d}.py"
                write_text(code_path, code)
                code_paths.append(code_path)
                print(f"  代码已保存：{code_path.name}")

            # ── Step 2: 执行代码 ──────────────────────────────────────────────
            exec_outputs = []
            for code_path in code_paths:
                print(f"\n[阶段3] 执行 {code_path.name}...")
                rc, stdout, stderr = self._execute_code(
                    code_path,
                    cwd=sdir,
                    timeout=self.config.analysis.execution_timeout,
                )
                exec_outputs.append({
                    "script": code_path.name,
                    "returncode": rc,
                    "stdout": stdout[:3000],
                    "stderr": stderr[:2000],
                    "success": rc == 0,
                })
                if rc != 0:
                    print(f"  警告：{code_path.name} 执行失败（返回码 {rc}）")
                    print(f"  错误：{stderr[:500]}")
                else:
                    print(f"  {code_path.name} 执行成功")

            # 扫描生成的图表
            figures = list(figures_dir.glob("*.png")) + list(figures_dir.glob("*.pdf"))

            # ── Step 3: AI 解读结果，生成 results.md ─────────────────────────
            exec_summary = json.dumps(exec_outputs, ensure_ascii=False, indent=2)
            figures_list = "\n".join(f"- {f.name}" for f in figures) or "（无图表生成）"

            messages2 = [
                {
                    "role": "user",
                    "content": (
                        f"## 实验方案\n\n{plan_text}\n\n"
                        f"## 数据质量评估\n\n{assessment}\n\n"
                        f"## 代码执行结果\n\n```json\n{exec_summary}\n```\n\n"
                        f"## 生成的图表\n\n{figures_list}\n\n"
                        "请根据以上信息：\n"
                        "1. 总结每个实验的核心发现和结论\n"
                        "2. 分析哪些假设得到了验证，哪些没有\n"
                        "3. 指出数据或实验的局限性\n"
                        "4. 描述每张图表展示的内容及其意义\n"
                        "5. 给出对论文写作阶段的建议（哪些结果值得重点展示）\n\n"
                        "请用 Markdown 格式输出完整的 results.md 内容。"
                    ),
                }
            ]

            print("\n[阶段3] 正在让 Claude 解读分析结果...\n")
            results_text, tokens_interp = self.call_claude(
                messages2, system=system, max_tokens=6000, stream=stream
            )

            # 保存结果
            results_path = self.write_output(session, state, "03_result.md", results_text, "results")

            # 保存数据评估报告
            assessment_path = sdir / "data_assessment.md"
            write_text(assessment_path, assessment)
            state.set_output("data_assessment", "03_analysis/data_assessment.md")

            total_tokens = tokens_gen + tokens_interp
            state.next_action = (
                "分析完成。请查看 03_analysis/03_result.md 和 figures/ 目录中的图表，"
                "确认结论无误后运行阶段4（论文写作）。"
            )
            state.finish_run(run, tokens_used=total_tokens)

            return StageResult(
                ok=True,
                output_files={
                    "results": results_path,
                    "figures_dir": figures_dir,
                },
                summary=(
                    f"数据分析完成。"
                    f"生成 {len(code_paths)} 个分析脚本，"
                    f"{len(figures)} 张图表，"
                    f"结论报告见 03_analysis/03_result.md。"
                ),
                tokens_used=total_tokens,
            )

        except Exception as e:
            state.finish_run(run, error=str(e))
            return StageResult(ok=False, output_files={}, summary="", error=str(e))

    # ── 私有方法 ──────────────────────────────────────────────────────────────

    def _scan_data_dir(self, data_dir: Path) -> list[dict[str, Any]]:
        """扫描数据目录，返回文件清单。"""
        if not data_dir.exists():
            return []
        inventory = []
        supported_extensions = {".csv", ".xlsx", ".xls", ".json", ".parquet", ".txt", ".tsv", ".npy", ".npz"}
        for f in data_dir.rglob("*"):
            if f.is_file() and f.suffix.lower() in supported_extensions and f.name != "README.md":
                stat = f.stat()
                inventory.append({
                    "path": str(f.relative_to(data_dir.parent.parent)),
                    "name": f.name,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "extension": f.suffix.lower(),
                    "subdir": f.parent.name if f.parent != data_dir else "",
                })
        return inventory

    def _format_inventory(self, inventory: list[dict[str, Any]]) -> str:
        if not inventory:
            return "（数据目录为空）"
        lines = []
        for item in inventory:
            subdir = f"[{item['subdir']}] " if item["subdir"] else ""
            lines.append(f"- {subdir}{item['name']} ({item['size_kb']} KB, {item['extension']})")
        return "\n".join(lines)

    def _extract_code_blocks(self, text: str) -> list[str]:
        """从 Markdown 文本中提取所有 Python 代码块。"""
        import re
        pattern = re.compile(r"```python\n(.*?)```", re.DOTALL)
        return [m.group(1).strip() for m in pattern.finditer(text)]

    def _extract_assessment(self, text: str) -> str:
        """提取数据质量评估部分。"""
        marker = "## 数据质量评估"
        if marker in text:
            idx = text.index(marker)
            # 找到下一个 ## 标题或代码块作为结束
            rest = text[idx:]
            import re
            end_match = re.search(r"\n## |\n```python", rest[len(marker):])
            if end_match:
                return rest[:len(marker) + end_match.start()].strip()
            return rest.strip()
        return "（AI 未单独生成数据质量评估部分，请参考完整响应）"

    def _execute_code(
        self,
        script_path: Path,
        cwd: Path,
        timeout: int = 300,
    ) -> tuple[int, str, str]:
        """在子进程中执行 Python 脚本。"""
        try:
            result = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired:
            return -1, "", f"执行超时（>{timeout}s）"
        except Exception as e:
            return -1, "", str(e)
