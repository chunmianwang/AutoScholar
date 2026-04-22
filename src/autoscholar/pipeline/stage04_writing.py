"""
阶段4：论文写作 (04_writing)

输入：
  - 01_literature/01_result.md（文献分析）
  - 02_experiment_design/02_result.md（实验方案）
  - 03_analysis/03_result.md（数据分析结果）
  - project.yaml 中的 topic

输出：
  - 04_writing/04_result.md     完整论文
  - 04_writing/sections/<section>.md  各章节草稿
  - 04_writing/paper.tex        LaTeX 版本（可选）

支持功能：
  - 模板参考：参考多个样本论文的结构和写作风格
  - 多模型讨论：多个模型共同探讨写作方案
  - 质量检查：术语专业性、用词简洁性、结构逻辑
  - 内部审阅：写完后进行多轮修订
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import AutoScholarConfig, TemplateConfig
from ..shared import ensure_dir, write_text
from ..state import ProjectSession
from .base import StageAgent, StageResult


SECTION_PROMPTS = {
    "abstract": (
        "撰写论文 Abstract（150-250词）。需包含：研究背景/问题、方法核心、主要结果、意义。"
        "风格简洁，避免泛泛而谈，要有具体数字或结论。"
    ),
    "introduction": (
        "撰写 Introduction。结构：1) 研究背景与动机；2) 现有方法的不足（引用文献）；"
        "3) 本文的核心贡献（bullet list）；4) 论文结构概述。"
    ),
    "related_work": (
        "基于文献分析报告，撰写 Related Work。按主题分组，每组 2-4 篇论文，"
        "对比分析各方法的优缺点，最后指出本文与之的区别。"
    ),
    "method": (
        "撰写 Method/Methodology 章节。需包含：方法概述、形式化定义（如有）、"
        "各模块/步骤详细描述、算法伪代码（如适用）、复杂度分析。"
    ),
    "experiments": (
        "撰写 Experiments 章节。需包含：实验设置（数据集、评估指标、基线方法）、"
        "主要结果表格、消融实验、图表引用与分析、Case Study（如有）。"
        "直接引用分析结果中的具体数字。"
    ),
    "conclusion": (
        "撰写 Conclusion。需包含：主要贡献总结、局限性与未来工作方向。"
        "不超过 300 词，简洁有力。"
    ),
}


class WritingAgent(StageAgent):
    stage_id = "04_writing"
    stage_key = "writing"
    system_prompt_name = "stage04_writing"

    def __init__(self, config: AutoScholarConfig) -> None:
        super().__init__(config)
        self.template_config = config.template_for(self.stage_key)
        self.multi_model_config = config.multi_model_for(self.stage_key)
        self.quality_check_config = config.quality_check_for(self.stage_key)

    def run(self, session: ProjectSession, *, stream: bool = True) -> StageResult:
        """
        执行论文写作阶段。

        流程：
        1. 加载模板（如果启用）
        2. 读取所有前置阶段的输出
        3. 如果启用多模型讨论：运行多模型探讨
        4. 否则：直接生成论文（分段撰写 + 内部审阅 + 修订）
        5. 如果启用质量检查：运行质量检查
        6. 写入输出文件
        """
        state = session.stage(self.stage_id)
        sdir = self.stage_dir(session)
        sections_dir = ensure_dir(sdir / "sections")

        # 读取所有前置阶段的输出
        lit_result = self.read_prev_output(session, "01_literature", "report")
        exp_result = self.read_prev_output(session, "02_experiment_design", "plan")
        ana_result = self.read_prev_output(session, "03_analysis", "analysis")

        if not lit_result:
            return StageResult(
                ok=False,
                output_files={},
                summary="",
                error="缺少文献分析报告（阶段1）。",
            )

        # 扫描图表
        figures_dir = session.project_root / "03_analysis" / "figures"
        figures_list = "\n".join(
            f"- figures/{f.name}"
            for f in sorted(figures_dir.glob("*.png"))
        ) if figures_dir.exists() else "（无图表）"

        run = state.start_run(self.model)

        try:
            # 构建上下文
            context = self._build_context(
                session.topic, lit_result, exp_result, ana_result, figures_list
            )

            # 加载模板
            templates = self._load_templates() if self.template_config.enabled else ""

            # 确定使用哪种生成模式
            use_multi_model = (
                self.multi_model_config.enabled
                and len(self.multi_model_config.get_enabled_models()) > 1
            )

            if use_multi_model:
                final_paper = self._run_with_multi_model(context, templates, stream)
            else:
                final_paper = self._run_standard(
                    context, templates, stream, sdir, sections_dir
                )

            # 质量检查
            quality_report = ""
            if self.quality_check_config.enabled:
                quality_report = self._run_quality_check(final_paper)
                # 将质量检查报告附加到输出
                final_paper += f"\n\n---\n\n## 质量检查报告\n\n{quality_report}"

            # 写入输出
            out_path = self.write_output(session, state, "04_result.md", final_paper, "paper")

            # 生成 LaTeX（如果配置要求）
            if self.config.writing.output_format in ("latex", "both"):
                tex_content = self._md_to_latex_stub(final_paper, session.name)
                paper_tex_path = self.write_output(session, state, "paper.tex", tex_content, "paper_tex")
                self._try_compile_pdf(sdir)

            state.next_action = (
                "论文已生成。请查看 04_writing/04_result.md，"
                "如有需要可运行阶段5（审稿）进行修订。"
            )
            state.finish_run(run, tokens_used=0)

            return StageResult(
                ok=True,
                output_files={"paper": out_path},
                summary=f"论文写作完成，详见 04_writing/04_result.md",
            )

        except Exception as e:
            state.finish_run(run, error=str(e))
            return StageResult(ok=False, output_files={}, summary="", error=str(e))

    def _build_context(
        self,
        topic: str,
        lit_result: str,
        exp_result: str,
        ana_result: str,
        figures_list: str,
    ) -> str:
        """构建论文写作的上下文。"""
        context = f"## 研究主题\n{topic}\n\n"

        if lit_result:
            context += f"## 文献分析\n\n{lit_result}\n\n"

        if exp_result:
            context += f"## 实验设计\n\n{exp_result}\n\n"

        if ana_result:
            context += f"## 数据分析结果\n\n{ana_result}\n\n"

        if figures_list:
            context += f"## 可用图表\n\n{figures_list}\n\n"

        # 添加写作要求
        sections = self.config.writing.sections
        context += f"""## 写作要求

请按照以下结构撰写论文：
{chr(10).join(f"- {s}" for s in sections)}

输出格式：{self.config.writing.output_format}
风格提示：{self.config.writing.style_hint or '无'}
"""
        return context

    def _load_templates(self) -> str:
        """加载模板内容。"""
        if not self.template_config.enabled:
            return ""

        templates_dir = Path(self.template_config.template_dir)
        if not templates_dir.exists():
            # 尝试项目目录下的 templates
            templates_dir = Path(".") / "templates"
            if not templates_dir.exists():
                return ""

        template_contents = []
        for tmpl_name in self.template_config.templates:
            tmpl_path = templates_dir / tmpl_name
            if tmpl_path.exists():
                content = tmpl_path.read_text(encoding="utf-8")
                # 截取前 max_template_tokens 个字符
                max_tokens = self.template_config.max_template_tokens
                # 粗略估算：1 token ≈ 4 字符
                max_chars = max_tokens * 4
                if len(content) > max_chars:
                    content = content[:max_chars] + "\n\n...（模板过长，已截断）"
                template_contents.append(f"### 模板：{tmpl_name}\n\n{content}")

        if template_contents:
            return "\n\n---\n\n".join(template_contents)
        return ""

    def _run_standard(
        self,
        context: str,
        templates: str,
        stream: bool,
        sdir: Path,
        sections_dir: Path,
    ) -> str:
        """
        标准写作流程：分段撰写 → 内部审阅 → 修订。
        """
        system = self.load_system_prompt()
        total_tokens = 0
        section_contents: dict[str, str] = {}
        sections = self.config.writing.sections

        # 构建模板提示
        template_hint = ""
        if templates:
            template_hint = f"\n\n## 参考模板\n\n{templates}\n\n请参考上述模板的结构和写作风格，撰写论文。"

        # ── Pass 1: 逐节撰写 ──────────────────────────────────────────────
        for section in sections:
            if section not in SECTION_PROMPTS:
                continue
            print(f"\n[阶段4] 正在撰写 {section}...")

            user_content = (
                f"{context}\n{template_hint}\n\n"
                f"## 当前任务\n\n{SECTION_PROMPTS[section]}\n\n"
                f"请直接输出 {section} 的 Markdown 内容，不需要章节标题（会自动添加）。"
            )

            messages = [{"role": "user", "content": user_content}]
            text, tokens = self.call_claude(
                messages, system=system, max_tokens=4096, stream=stream
            )
            total_tokens += tokens
            section_contents[section] = text

            # 保存各节草稿
            section_path = sections_dir / f"{section}.md"
            write_text(section_path, text)

        # ── Pass 2: Reviewer Check ─────────────────────────────────────────
        draft = self._assemble_paper(section_contents)
        print("\n[阶段4] 正在进行内部审阅...")
        review_messages = [
            {
                "role": "user",
                "content": (
                    f"以下是论文草稿：\n\n{draft}\n\n"
                    "请以严格审稿人的视角检查这篇论文，给出具体修改意见：\n"
                    "1. 逻辑和结构问题\n"
                    "2. 论据不充分的地方\n"
                    "3. 表达不清晰的句子\n"
                    "4. 缺失的实验/分析\n"
                    "5. 引用不规范的地方\n\n"
                    "请按章节给出具体的修改建议。"
                ),
            }
        ]
        review_feedback, tokens_rv = self.call_claude(
            review_messages, system=system, max_tokens=4096, stream=stream
        )
        total_tokens += tokens_rv
        write_text(sdir / "internal_review.md", review_feedback)

        # ── Pass 3: 修订 ──────────────────────────────────────────────────
        print("\n[阶段4] 正在根据审阅意见修订论文...")
        revise_messages = [
            {
                "role": "user",
                "content": (
                    f"## 论文草稿\n\n{draft}\n\n"
                    f"## 审阅意见\n\n{review_feedback}\n\n"
                    "请根据审阅意见修订论文，输出完整的修订后 Markdown 论文。"
                ),
            }
        ]
        final_paper, tokens_rev = self.call_claude(
            revise_messages, system=system, max_tokens=8192, stream=stream
        )
        total_tokens += tokens_rev

        return final_paper

    def _run_with_multi_model(
        self,
        context: str,
        templates: str,
        stream: bool,
    ) -> str:
        """使用多模型讨论生成论文。"""
        from .multi_model import MultiModelDiscussionAgent

        multi_agent = MultiModelDiscussionAgent(
            self.multi_model_config,
            self.quality_check_config,
        )

        template_hint = ""
        if templates:
            template_hint = f"\n\n## 参考模板\n\n{templates}\n\n请参考上述模板的结构和写作风格，撰写论文。"

        task = context + template_hint
        system = self.load_system_prompt()

        result = multi_agent.run_discussion(
            task=task,
            system_prompt=system,
        )

        return result.final_output

    def _run_quality_check(self, paper: str) -> str:
        """运行质量检查。"""
        checks = []
        if self.quality_check_config.check_terminology:
            checks.append("术语专业性")
        if self.quality_check_config.check_conciseness:
            checks.append("用词简洁性")
        if self.quality_check_config.check_structure:
            checks.append("论文结构")
        if self.quality_check_config.check_logic:
            checks.append("逻辑连贯性")

        prompt = f"""请对以下论文进行质量检查：

{paper}

检查方面：{', '.join(checks)}

对于每个方面，请给出：
1. 评分（0-1）
2. 发现的问题（如有）
3. 改进建议（如有）

最后给出总体评分和是否通过的结论。"""

        system = "你是一位专业的学术论文审稿人，擅长评估论文质量。"
        response, _ = self.call_claude(
            [{"role": "user", "content": prompt}],
            system=system,
            max_tokens=4096,
            stream=False,
        )

        return response

    def _assemble_paper(self, sections: dict[str, str]) -> str:
        """将各节内容组装为完整论文。"""
        section_titles = {
            "abstract":     "Abstract",
            "introduction": "1. Introduction",
            "related_work": "2. Related Work",
            "method":       "3. Method",
            "experiments":  "4. Experiments",
            "conclusion":   "5. Conclusion",
        }
        parts = []
        for key, content in sections.items():
            title = section_titles.get(key, key.replace("_", " ").title())
            parts.append(f"## {title}\n\n{content}")
        return "\n\n---\n\n".join(parts)

    def _md_to_latex_stub(self, md_text: str, title: str) -> str:
        """生成基础 LaTeX 框架。"""
        template = self.config.writing.latex_template
        preamble = {
            "acl": r"\documentclass[11pt]{article}" + "\n" + r"\usepackage[hyperref]{acl2023}",
            "neurips": r"\documentclass{article}" + "\n" + r"\usepackage{neurips_2024}",
            "iclr": r"\documentclass{article}" + "\n" + r"\usepackage{iclr2025_conference}",
            "ieee": r"\documentclass[conference]{IEEEtran}",
        }.get(template, r"\documentclass{article}")

        body = md_text.replace("\\", "\\\\").replace("&", "\\&").replace("%", "\\%")

        return (
            f"{preamble}\n"
            r"\usepackage{amsmath,amssymb,graphicx,booktabs}" + "\n"
            r"\usepackage[utf8]{inputenc}" + "\n\n"
            r"\title{" + title + "}\n"
            r"\author{AutoScholar}" + "\n\n"
            r"\begin{document}" + "\n"
            r"\maketitle" + "\n\n"
            + body + "\n\n"
            r"\end{document}"
        )

    def _try_compile_pdf(self, sdir: Path) -> None:
        """尝试用 pdflatex / xelatex 编译 paper.tex。"""
        import subprocess
        tex_path = sdir / "paper.tex"
        if not tex_path.exists():
            return
        for compiler in ["xelatex", "pdflatex"]:
            try:
                result = subprocess.run(
                    [compiler, "-interaction=nonstopmode", "paper.tex"],
                    cwd=sdir,
                    capture_output=True,
                    timeout=120,
                )
                if result.returncode == 0:
                    print(f"  PDF 编译成功（{compiler}）")
                    return
            except (FileNotFoundError, subprocess.TimeoutExpired):
                continue
        print("  提示：未找到 LaTeX 编译器，PDF 未生成。")