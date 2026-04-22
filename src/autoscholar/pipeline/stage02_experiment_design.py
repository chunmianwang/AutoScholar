"""
阶段2：实验设计 (02_experiment_design)

输入：
  - 01_literature/01_result.md（阶段1产出）
  - project.yaml 中的 topic

输出：
  - 02_experiment_design/02_result.md     实验方案（供用户确认）
  - 02_experiment_design/data_requirements.md   数据需求清单

支持讨论协会机制（可选）：
  - 多个提出者各自提出实验方案
  - 审阅者交叉审阅
  - 挑战者提出问题
  - 综合者形成共识
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import anthropic

from ..config import AutoScholarConfig, DiscussionConfig, ResolvedAPIConfig
from ..state import ProjectSession
from .base import StageAgent, StageResult


class ExperimentDesignAgent(StageAgent):
    stage_id = "02_experiment_design"
    stage_key = "experiment_design"
    system_prompt_name = "stage02_experiment_design"

    def __init__(self, config: AutoScholarConfig) -> None:
        super().__init__(config)
        self.discussion_config = config.discussion_for(self.stage_key)

    def run(self, session: ProjectSession, *, stream: bool = True) -> StageResult:
        """
        执行实验设计阶段。

        流程：
        1. 读取文献分析报告
        2. 如果讨论机制启用：运行多角色讨论
        3. 否则：直接让 Claude 提出 N 个实验方案
        4. 生成数据需求清单
        5. 写入 02_result.md 和 data_requirements.md
        6. 在 03_analysis/data/ 下创建对应子目录
        """
        state = session.stage(self.stage_id)
        sdir = self.stage_dir(session)
        topic = session.topic

        # 检查前置条件
        lit_report = self.read_prev_output(session, "01_literature", "report")
        if not lit_report:
            return StageResult(
                ok=False,
                output_files={},
                summary="",
                error="缺少文献分析报告。请先完成阶段1（文献调研）。",
            )

        run = state.start_run(self.model)

        try:
            # 根据配置决定是否使用讨论机制
            if self.discussion_config.is_enabled():
                print("\n[阶段2] 启用讨论协会机制...\n")
                result_text = self._run_with_discussion(topic, lit_report, stream)
            else:
                result_text = self._run_direct(topic, lit_report, stream)

            # 拆分实验方案和数据需求
            plan_text, data_req_text = self._split_response(result_text)

            # 写入输出文件
            plan_path = self.write_output(session, state, "02_result.md", plan_text, "plan")
            req_path = self.write_output(session, state, "data_requirements.md", data_req_text, "data_requirements")

            # 在 03_analysis/data/ 下创建数据子目录（方便用户放数据）
            self._create_data_dirs(session, data_req_text)

            state.next_action = (
                "请审阅 02_experiment_design/02_result.md 中的实验方案，"
                "并将所需数据放入 03_analysis/data/<对应目录>/ 后，运行阶段3（数据分析）。"
            )
            state.finish_run(run, tokens_used=0)

            num = self.config.experiment_design.num_proposals
            return StageResult(
                ok=True,
                output_files={"plan": plan_path, "data_requirements": req_path},
                summary=(
                    f"实验设计完成。已提出 {num} 个实验方案，"
                    f"详见 02_experiment_design/02_result.md。"
                    f"数据需求清单见 02_experiment_design/data_requirements.md，"
                    f"请按需准备数据并放入 03_analysis/data/ 对应目录。"
                ),
            )

        except Exception as e:
            state.finish_run(run, error=str(e))
            return StageResult(ok=False, output_files={}, summary="", error=str(e))

    def _run_direct(self, topic: str, lit_report: str, stream: bool) -> str:
        """直接生成实验方案（无讨论机制）。"""
        system = self.load_system_prompt()
        num = self.config.experiment_design.num_proposals

        messages = [
            {
                "role": "user",
                "content": (
                    f"## 研究问题\n{topic}\n\n"
                    f"## 文献分析报告\n\n{lit_report}\n\n"
                    f"请基于以上文献分析，提出 {num} 个具体可行的实验方案。\n"
                    "每个方案需要包含：实验目的、核心假设、实验设计、"
                    "所需数据（格式/规模/存放路径）、预期评估指标、"
                    "Python 代码框架（伪代码），以及风险评估。\n\n"
                    "之后，请汇总所有方案的数据需求，生成一份数据需求清单，"
                    "方便用户按需准备数据。\n\n"
                    "请用 Markdown 格式输出，先输出实验方案（用 --- 分隔），"
                    "最后用 ## 数据需求清单 标记数据需求部分。"
                ),
            }
        ]

        print("\n[阶段2] 正在设计实验方案...\n")
        response, _ = self.call_claude(messages, system=system, max_tokens=8192, stream=stream)
        return response

    def _run_with_discussion(self, topic: str, lit_report: str, stream: bool) -> str:
        """使用讨论协会机制生成实验方案。"""
        discussion = self.discussion_config
        proposers = [r for r in discussion.roles if r.type == "proposer"]
        reviewers = [r for r in discussion.roles if r.type == "reviewer"]
        challengers = [r for r in discussion.roles if r.type == "challenger"]
        synthesizers = [r for r in discussion.roles if r.type == "synthesizer"]

        # 如果没有足够的角色，报错
        if len(proposers) < discussion.min_proposers:
            return self._run_direct(topic, lit_report, stream)

        all_proposals: list[str] = []
        base_prompt = f"## 研究问题\n{topic}\n\n## 文献分析报告\n\n{lit_report}\n\n"

        for round_num in range(1, discussion.max_rounds + 1):
            print(f"\n=== 第 {round_num} 轮讨论 ===\n")

            round_proposals: list[str] = []

            # 1. 各提出者提出方案
            for i, proposer in enumerate(proposers):
                user_msg = base_prompt
                if round_num > 1 and all_proposals:
                    user_msg += "\n## 上一轮方案\n"
                    for j, prop in enumerate(all_proposals):
                        user_msg += f"\n方案 {j+1}:\n{prop}\n"

                user_msg += f"\n\n请作为 {proposer.name}（{proposer.description}），提出你的实验方案。"

                system_msg = f"你是一位专业的学术研究者，负责提出实验设计。"
                response, _ = self.call_claude(
                    [{"role": "user", "content": user_msg}],
                    system=system_msg,
                    max_tokens=proposer.max_tokens or 4096,
                    stream=stream,
                )
                round_proposals.append(f"### {proposer.name} 的方案\n{response}")
                print(f"[{proposer.name}] 已提交方案\n")

            all_proposals.extend(round_proposals)

            # 2. 审阅者审阅
            all_reviews = []
            for reviewer in reviewers:
                for j, proposal in enumerate(round_proposals):
                    user_msg = f"{proposal}\n\n请作为 {reviewer.name}（{reviewer.description}），审阅以上方案并给出反馈。"
                    system_msg = "你是一位资深的学术审稿人，擅长评估研究方案的严谨性和可行性。"

                    response, _ = self.call_claude(
                        [{"role": "user", "content": user_msg}],
                        system=system_msg,
                        max_tokens=reviewer.max_tokens or 2048,
                        stream=stream,
                    )
                    all_reviews.append(f"### {reviewer.name} 的审阅意见\n{response}")
                    print(f"[{reviewer.name}] 已完成审阅\n")

            # 3. 挑战者提问
            for challenger in challengers:
                user_msg = "\n\n".join(all_proposals) + "\n\n请作为挑战者，专门从不同角度找出这些方案的潜在问题。"
                system_msg = "你是一位严格的学术批评者，专门寻找方案中的漏洞和问题。"

                response, _ = self.call_claude(
                    [{"role": "user", "content": user_msg}],
                    system=system_msg,
                    max_tokens=challenger.max_tokens or 2048,
                    stream=stream,
                )
                print(f"[挑战者] 已提出问题\n")

            # 4. 综合者生成共识
            if synthesizers:
                synthesizer = synthesizers[0]
                user_msg = (
                    "以下是各提出者的方案和审阅意见：\n\n"
                    + "\n\n".join(all_proposals)
                    + "\n\n" + "\n\n".join(all_reviews)
                    + f"\n\n请作为 {synthesizer.name}（{synthesizer.description}），"
                    "综合各方意见，形成一个统一的实验方案。"
                )
                system_msg = "你是一位专业的学术综合者，擅长整合不同意见形成共识。"

                consensus, _ = self.call_claude(
                    [{"role": "user", "content": user_msg}],
                    system=system_msg,
                    max_tokens=synthesizer.max_tokens or 4096,
                    stream=stream,
                )
                print(f"[综合者] 已生成共识方案\n")

                # 用共识方案替换所有方案
                all_proposals = [f"### 综合方案\n{consensus}"]

                # 如果不需要继续讨论，可以用 break
                if discussion.require_consensus:
                    break
            else:
                # 如果没有综合者，用最后一个方案
                break

        # 生成最终输出
        final_plan = "\n\n---\n\n".join(all_proposals)

        # 生成数据需求
        system = self.load_system_prompt()
        messages = [
            {
                "role": "user",
                "content": (
                    f"## 研究问题\n{topic}\n\n"
                    f"## 实验方案\n\n{final_plan}\n\n"
                    "请汇总以上方案的数据需求，生成数据需求清单。"
                    "格式：## 数据需求清单\n- 数据集名称 / 格式 / 预期规模 / 存放位置"
                ),
            }
        ]

        data_req, _ = self.call_claude(messages, system=system, max_tokens=2048, stream=False)

        return final_plan + "\n\n" + data_req

    def _split_response(self, response: str) -> tuple[str, str]:
        """从 Claude 响应中拆分实验方案和数据需求。"""
        marker = "## 数据需求清单"
        if marker in response:
            idx = response.index(marker)
            return response[:idx].strip(), response[idx:].strip()
        # 如果没有拆分标记，全部作为实验方案
        data_req = "## 数据需求清单\n\n（AI 未单独生成数据需求，请参考实验方案中的所需数据部分）"
        return response.strip(), data_req

    def _create_data_dirs(self, session: ProjectSession, data_req_text: str) -> None:
        """
        解析数据需求中提到的目录，在 03_analysis/data/ 下预创建目录。
        识别格式：`存放位置：03_analysis/data/<子目录名>/`
        """
        data_base = session.project_root / "03_analysis" / "data"
        pattern = re.compile(r"03_analysis/data/([^\s/`]+)")
        subdirs = pattern.findall(data_req_text)
        for subdir in set(subdirs):
            target = data_base / subdir
            target.mkdir(parents=True, exist_ok=True)
            # 放一个 README 提示用户
            readme = target / "README.md"
            if not readme.exists():
                readme.write_text(
                    f"# 数据目录：{subdir}\n\n"
                    "请将对应数据文件放入此目录。\n"
                    "支持格式：CSV、Excel (.xlsx)、JSON、Parquet、文本文件等。\n",
                    encoding="utf-8",
                )