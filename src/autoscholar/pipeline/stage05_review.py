"""
阶段5：审稿与修订 (05_review)

输入：
  - 04_writing/paper.md（阶段4产出）

输出：
  - 05_review/review_<n>.md       每位模拟审稿人的意见
  - 05_review/review_summary.md   综合审稿意见
  - 05_review/revision_notes.md   作者回应（Author Response）
  - 05_review/paper_revised.md    修订后论文

流程：
  1. 模拟 N 位审稿人，每人从不同角度给出意见（方法/表达/新颖性/可复现性）
  2. 汇总审稿意见，识别共同问题
  3. 生成 Author Response（逐条回应）
  4. 根据可接受的意见修订论文
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..shared import write_text
from ..state import ProjectSession
from .base import StageAgent, StageResult


REVIEWER_PERSONAS = {
    "methodology": (
        "你是一位专注于研究方法论的资深审稿人。"
        "你特别关注：实验设计是否严谨、对照实验是否充分、"
        "统计显著性检验、方法的适用范围与局限性。"
    ),
    "clarity": (
        "你是一位注重写作清晰度的审稿人。"
        "你特别关注：论文结构是否清晰、论点是否有充分论据、"
        "图表是否自解释、技术术语是否定义明确。"
    ),
    "novelty": (
        "你是一位把关学术贡献度的审稿人。"
        "你特别关注：本文相对于现有工作的新颖性、贡献是否足够显著、"
        "是否充分对比了最新的相关工作。"
    ),
    "reproducibility": (
        "你是一位关注可复现性的审稿人。"
        "你特别关注：实验细节是否充分描述、超参数是否报告、"
        "代码/数据是否可用、结果是否可被独立复现。"
    ),
}

REVIEW_SCORES = ["强烈拒绝(1)", "拒绝(3)", "边界线(5)", "接受(7)", "强烈接受(9)"]


class ReviewAgent(StageAgent):
    stage_id = "05_review"
    stage_key = "review"
    system_prompt_name = "stage05_review"

    def run(self, session: ProjectSession, *, stream: bool = True) -> StageResult:
        """
        执行审稿与修订阶段。
        """
        state = session.stage(self.stage_id)
        sdir = self.stage_dir(session)

        paper_text = self.read_prev_output(session, "04_writing", "paper_md")
        if not paper_text:
            return StageResult(
                ok=False,
                output_files={},
                summary="",
                error="缺少论文草稿。请先完成阶段4（论文写作）。",
            )

        run = state.start_run(self.model)

        try:
            system = self.load_system_prompt()
            total_tokens = 0
            aspects = self.config.review.review_aspects
            num_reviewers = self.config.review.num_reviewers

            # 最多取 num_reviewers 个 aspect
            selected_aspects = aspects[:num_reviewers]

            # ── Step 1: 模拟多位审稿人 ────────────────────────────────────────
            all_reviews: list[str] = []
            for i, aspect in enumerate(selected_aspects, 1):
                persona = REVIEWER_PERSONAS.get(aspect, REVIEWER_PERSONAS["methodology"])
                print(f"\n[阶段5] 审稿人 {i}（{aspect}）正在审稿...")
                messages = [
                    {
                        "role": "user",
                        "content": (
                            f"{persona}\n\n"
                            f"## 待审论文\n\n{paper_text}\n\n"
                            "请按以下格式给出审稿意见：\n\n"
                            "### 总体评分\n<评分（1-10）及一句话判断>\n\n"
                            "### 论文摘要（你的理解）\n\n"
                            "### 优点\n- （列举 3-5 个）\n\n"
                            "### 主要问题\n- （列举 3-5 个，每个问题具体说明）\n\n"
                            "### 次要问题\n- （可选，具体指出需改进的细节）\n\n"
                            "### 修改建议\n（具体、可操作的修改建议）\n\n"
                            "### 最终建议\n<强烈接受/接受/边界线/拒绝/强烈拒绝>"
                        ),
                    }
                ]
                review_text, tokens = self.call_claude(
                    messages,
                    system=f"你是一位{aspect}方向的专业学术审稿人，用中文给出严格但建设性的审稿意见。",
                    max_tokens=3000,
                    stream=stream,
                )
                total_tokens += tokens
                all_reviews.append(f"## 审稿人 {i}（{aspect}）\n\n{review_text}")
                review_path = sdir / f"review_{i:02d}_{aspect}.md"
                write_text(review_path, f"## 审稿人 {i}（{aspect}）\n\n{review_text}")
                state.set_output(f"review_{i}", f"05_review/review_{i:02d}_{aspect}.md")

            # ── Step 2: 汇总审稿意见 ──────────────────────────────────────────
            combined_reviews = "\n\n---\n\n".join(all_reviews)
            print("\n[阶段5] 正在汇总审稿意见...")
            summary_messages = [
                {
                    "role": "user",
                    "content": (
                        f"以下是 {len(selected_aspects)} 位审稿人的意见：\n\n"
                        f"{combined_reviews}\n\n"
                        "请汇总所有审稿意见：\n"
                        "1. 各审稿人的总体评分和态度\n"
                        "2. 所有审稿人共同关注的核心问题（按重要性排序）\n"
                        "3. 各审稿人独有的问题\n"
                        "4. 综合来看，论文的主要优势和不足\n"
                        "5. 若想接受，最关键的 3 个必须修改项"
                    ),
                }
            ]
            summary_text, tokens_sum = self.call_claude(
                summary_messages,
                system="你是论文编辑，负责汇总多位审稿人的意见，用中文给出清晰的总结。",
                max_tokens=3000,
                stream=stream,
            )
            total_tokens += tokens_sum
            summary_path = self.write_output(session, state, "05_result.md", summary_text, "review_summary")

            # ── Step 3: 生成 Author Response ──────────────────────────────────
            print("\n[阶段5] 正在生成作者回应...")
            response_messages = [
                {
                    "role": "user",
                    "content": (
                        f"## 论文\n\n{paper_text[:3000]}...\n\n"
                        f"## 综合审稿意见\n\n{summary_text}\n\n"
                        "请以论文作者身份，生成专业的 Author Response：\n"
                        "1. 感谢审稿人的认真意见\n"
                        "2. 逐条回应每个核心问题（接受/部分接受/礼貌拒绝，附理由）\n"
                        "3. 说明将如何修改论文\n"
                        "4. 对拒绝修改的意见，提供充分的学术论据"
                    ),
                }
            ]
            author_response, tokens_ar = self.call_claude(
                response_messages,
                system="你是一位严谨的学术研究者，正在撰写专业的 Author Response。",
                max_tokens=3000,
                stream=stream,
            )
            total_tokens += tokens_ar
            self.write_output(session, state, "revision_notes.md", author_response, "revision_notes")

            # ── Step 4: 修订论文 ──────────────────────────────────────────────
            if self.config.review.auto_revise:
                print("\n[阶段5] 正在根据审稿意见修订论文...")
                revise_messages = [
                    {
                        "role": "user",
                        "content": (
                            f"## 原始论文\n\n{paper_text}\n\n"
                            f"## 需要修改的核心问题\n\n{summary_text}\n\n"
                            "请根据审稿意见修订论文，输出完整的修订后 Markdown 论文。"
                            "在修改的地方用 <!-- REVISED: 原因 --> 注释标注修改理由。"
                        ),
                    }
                ]
                revised_paper, tokens_rev = self.call_claude(
                    revise_messages,
                    system=system,
                    max_tokens=8192,
                    stream=stream,
                )
                total_tokens += tokens_rev
                revised_path = self.write_output(session, state, "paper_revised.md", revised_paper, "paper_revised")

            state.next_action = (
                "审稿与修订完成！"
                "最终论文见 05_review/paper_revised.md，"
                "审稿意见汇总见 05_review/05_result.md，"
                "作者回应见 05_review/revision_notes.md。"
            )
            state.finish_run(run, tokens_used=total_tokens)
            state.mark_completed()

            return StageResult(
                ok=True,
                output_files={"review_summary": summary_path},
                summary=(
                    f"审稿完成。{len(selected_aspects)} 位模拟审稿人已给出意见，"
                    f"综合汇总见 05_review/05_result.md，"
                    f"修订后论文见 05_review/paper_revised.md。"
                ),
                tokens_used=total_tokens,
            )

        except Exception as e:
            state.finish_run(run, error=str(e))
            return StageResult(ok=False, output_files={}, summary="", error=str(e))
