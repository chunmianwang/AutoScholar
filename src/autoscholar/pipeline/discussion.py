"""多角色讨论协会 (Discussion Association) 模块。

每个阶段可以启用多角色讨论机制：
1. 多个提出者 (Proposer) 各自提出方案/观点
2. 审阅者 (Reviewer) 交叉审阅所有方案
3. 挑战者 (Challenger) 专门找问题/漏洞
4. 综合者 (Synthesizer) 整合反馈，生成共识版本
5. 迭代直到达成共识或达到最大轮数

典型流程：
  Proposer A → Proposer B → ...
       ↓
  所有方案汇集
       ↓
  Reviewer 1 审阅 A, B, ...
  Reviewer 2 审阅 A, B, ...
       ↓
  挑战者提出尖锐问题
       ↓
  提出者回应修订
       ↓
  综合者生成共识版本
       ↓
  用户确认 或 下一轮迭代
"""

from __future__ import annotations

import abc
import dataclasses
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from ..config import ResolvedAPIConfig


class RoleType(Enum):
    """讨论角色类型。"""
    PROPOSER = "proposer"      # 提出者：生成初始方案
    REVIEWER = "reviewer"      # 审阅者：审查并给出反馈
    CHALLENGER = "challenger" # 挑战者：专门找问题/漏洞
    SYNTHESIZER = "synthesizer" # 综合者：整合形成共识


@dataclass
class RoleConfig:
    """单个角色的配置。"""
    name: str                          # 角色名称（如 "方法论专家"）
    role_type: RoleType                # 角色类型
    description: str                   # 角色描述（注入 prompt）
    model: str | None = None           # 可选：指定模型（默认继承阶段配置）
    max_tokens: int | None = None      # 可选：指定 max_tokens


@dataclass
class DiscussionConfig:
    """讨论协会的整体配置。"""
    enabled: bool = False              # 是否启用讨论机制
    max_rounds: int = 3                # 最大讨论轮数
    min_proposers: int = 2             # 最少提出者数量
    min_reviewers: int = 1             # 最少审阅者数量
    require_consensus: bool = True     # 是否必须达成共识
    consensus_threshold: float = 0.7   # 共识阈值（0-1）
    roles: list[RoleConfig] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> DiscussionConfig:
        """从字典解析讨论配置。"""
        if not d.get("enabled", False):
            return cls(enabled=False)

        roles = []
        for role_dict in d.get("roles", []):
            roles.append(RoleConfig(
                name=role_dict["name"],
                role_type=RoleType(role_dict["type"]),
                description=role_dict.get("description", ""),
                model=role_dict.get("model"),
                max_tokens=role_dict.get("max_tokens"),
            ))

        return cls(
            enabled=True,
            max_rounds=d.get("max_rounds", 3),
            min_proposers=d.get("min_proposers", 2),
            min_reviewers=d.get("min_reviewers", 1),
            require_consensus=d.get("require_consensus", True),
            consensus_threshold=d.get("consensus_threshold", 0.7),
            roles=roles,
        )

    def get_proposers(self) -> list[RoleConfig]:
        return [r for r in self.roles if r.role_type == RoleType.PROPOSER]

    def get_reviewers(self) -> list[RoleConfig]:
        return [r for r in self.roles if r.role_type == RoleType.REVIEWER]

    def get_challengers(self) -> list[RoleConfig]:
        return [r for r in self.roles if r.role_type == RoleType.CHALLENGER]

    def get_synthesizer(self) -> RoleConfig | None:
        synths = [r for r in self.roles if r.role_type == RoleType.SYNTHESIZER]
        return synths[0] if synths else None


@dataclass
class Proposal:
    """单个方案/观点。"""
    id: str
    proposer_name: str
    content: str
    round: int
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Review:
    """单个审阅意见。"""
    id: str
    reviewer_name: str
    target_proposal_id: str
    content: str
    rating: float = 0.0  # 0-1，方案评分
    issues: list[str] = field(default_factory=list)  # 发现的问题
    suggestions: list[str] = field(default_factory=list)  # 修改建议


@dataclass
class DiscussionRound:
    """一轮讨论的结果。"""
    round_num: int
    proposals: list[Proposal] = field(default_factory=list)
    reviews: list[Review] = field(default_factory=list)
    challenges: list[Review] = field(default_factory=list)
    synthesizer_result: str = ""
    consensus_reached: bool = False
    user_approved: bool = False


@dataclass
class DiscussionResult:
    """完整讨论过程的结果。"""
    ok: bool
    final_consensus: str = ""
    rounds: list[DiscussionRound] = field(default_factory=list)
    summary: str = ""
    error: str = ""

    def to_markdown(self) -> str:
        """将讨论结果转换为可读的 Markdown 格式。"""
        lines = ["# 讨论协会结果\n"]

        for rnd in self.rounds:
            lines.append(f"## 第 {rnd.round_num} 轮\n")

            if rnd.proposals:
                lines.append("### 提出方案\n")
                for p in rnd.proposals:
                    lines.append(f"**{p.proposer_name}**:")
                    lines.append(f"```
{p.content}
```\n")

            if rnd.reviews:
                lines.append("### 审阅意见\n")
                for r in rnd.reviews:
                    lines.append(f"**{r.reviewer_name}** 对方案 {r.target_proposal_id}:")
                    lines.append(f"评分: {r.rating:.1%}")
                    if r.issues:
                        lines.append("发现问题:")
                        for issue in r.issues:
                            lines.append(f"- {issue}")
                    if r.suggestions:
                        lines.append("修改建议:")
                        for sugg in r.suggestions:
                            lines.append(f"- {sugg}")
                    lines.append("")

            if rnd.challenges:
                lines.append("### 挑战意见\n")
                for c in rnd.challenges:
                    lines.append(f"**{c.reviewer_name}** 挑战:")
                    lines.append(f"```
{c.content}
```\n")

            if rnd.synthesizer_result:
                lines.append("### 综合结果\n")
                lines.append(f"```
{rnd.synthesizer_result}
```\n")

            if rnd.consensus_reached:
                lines.append("✅ 本轮达成共识\n")
            if rnd.user_approved:
                lines.append("✅ 用户已确认\n")

        lines.append("\n## 最终共识\n")
        lines.append(f"```
{final_consensus}
```\n")

        return "\n".join(lines)


class DiscussionAgent(abc.ABC):
    """
    讨论协会 Agent 基类。

    子类需要实现：
    - build_proposer_prompt(proposal_num: int) -> str
    - build_reviewer_prompt(proposals: list[Proposal]) -> str
    - build_challenger_prompt(proposals: list[Proposal], reviews: list[Review]) -> str
    - build_synthesizer_prompt(proposals: list[Proposal], reviews: list[Review], challenges: list[Review]) -> str
    """

    def __init__(
        self,
        config: ResolvedAPIConfig,
        discussion_config: DiscussionConfig,
        stage_name: str,
    ):
        self.api = config
        self.discussion = discussion_config
        self.stage_name = stage_name

    # ── 子类必须实现 ──────────────────────────────────────────────────────────

    @abc.abstractmethod
    def build_proposer_prompt(self, round_num: int, index: int, total: int) -> str:
        """构建提出者的 system prompt。"""
        ...

    @abc.abstractmethod
    def build_reviewer_prompt(
        self,
        proposals: list[Proposal],
        target_index: int,
    ) -> str:
        """构建审阅者的 system prompt。"""
        ...

    @abc.abstractmethod
    def build_challenger_prompt(
        self,
        proposals: list[Proposal],
        reviews: list[Review],
    ) -> str:
        """构建挑战者的 system prompt。"""
        ...

    @abc.abstractmethod
    def build_synthesizer_prompt(
        self,
        proposals: list[Proposal],
        reviews: list[Review],
        challenges: list[Review],
    ) -> str:
        """构建综合者的 system prompt。"""
        ...

    @abc.abstractmethod
    def call_api(self, system: str, user_message: str) -> tuple[str, int]:
        """调用 LLM API，返回 (response_text, tokens_used)。"""
        ...

    # ── 讨论流程 ──────────────────────────────────────────────────────────────

    def run_discussion(
        self,
        initial_topic: str,
        user_context: str = "",
        max_rounds: int | None = None,
    ) -> DiscussionResult:
        """
        执行完整的讨论流程。

        Args:
            initial_topic: 讨论的主题/问题
            user_context: 额外的用户上下文信息
            max_rounds: 最大轮数（默认使用配置）

        Returns:
            DiscussionResult: 完整的讨论结果
        """
        if not self.discussion.enabled:
            return DiscussionResult(
                ok=False,
                error="讨论机制未启用",
            )

        max_rounds = max_rounds or self.discussion.max_rounds
        proposers = self.discussion.get_proposers()
        reviewers = self.discussion.get_reviewers()
        challengers = self.discussion.get_challengers()
        synthesizer = self.discussion.get_synthesizer()

        if len(proposers) < self.discussion.min_proposers:
            return DiscussionResult(
                ok=False,
                error=f"提出者数量不足：需要至少 {self.discussion.min_proposers} 个",
            )

        all_rounds: list[DiscussionRound] = []
        current_proposals: list[Proposal] = []

        for round_num in range(1, max_rounds + 1):
            round_result = DiscussionRound(round_num=round_num)

            # 1. 各个提出者生成方案
            for i, proposer in enumerate(proposers):
                prompt = self.build_proposer_prompt(round_num, i + 1, len(proposers))
                user_msg = f"主题：{initial_topic}\n\n{user_context}"
                if round_num > 1 and current_proposals:
                    user_msg += f"\n\n## 上一轮反馈\n"
                    for p in current_proposals:
                        user_msg += f"\n### {p.proposer_name} 的方案\n{p.content}\n"

                content, tokens = self.call_api(prompt, user_msg)
                proposal = Proposal(
                    id=f"p{round_num}_{i}",
                    proposer_name=proposer.name,
                    content=content,
                    round=round_num,
                )
                round_result.proposals.append(proposal)

            current_proposals = round_result.proposals

            # 2. 审阅者交叉审阅
            for reviewer in reviewers:
                for target_idx in range(len(current_proposals)):
                    prompt = self.build_reviewer_prompt(current_proposals, target_idx)
                    user_msg = f"请审阅以下方案并给出反馈：\n\n{current_proposals[target_idx].content}"
                    content, _ = self.call_api(prompt, user_msg)

                    review = Review(
                        id=f"r{round_num}_{len(round_result.reviews)}",
                        reviewer_name=reviewer.name,
                        target_proposal_id=current_proposals[target_idx].id,
                        content=content,
                    )
                    round_result.reviews.append(review)

            # 3. 挑战者找问题
            for challenger in challengers:
                prompt = self.build_challenger_prompt(current_proposals, round_result.reviews)
                user_msg = "请从各个角度挑战这些方案，指出潜在问题。"
                content, _ = self.call_api(prompt, user_msg)

                challenge = Review(
                    id=f"c{round_num}_{len(round_result.challenges)}",
                    reviewer_name=challenger.name,
                    target_proposal_id="all",
                    content=content,
                )
                round_result.challenges.append(challenge)

            # 4. 综合者生成共识
            if synthesizer:
                prompt = self.build_synthesizer_prompt(
                    current_proposals,
                    round_result.reviews,
                    round_result.challenges,
                )
                user_msg = "请综合各方意见，生成共识方案。"
                consensus, _ = self.call_api(prompt, user_msg)
                round_result.synthesizer_result = consensus

                # 检查是否达成共识（简化判断：综合者是否生成内容）
                round_result.consensus_reached = bool(consensus.strip())

            all_rounds.append(round_result)

            # 如果已达共识且不需要用户确认，可以提前结束
            if round_result.consensus_reached and not self.discussion.require_consensus:
                break

        final_round = all_rounds[-1]
        return DiscussionResult(
            ok=True,
            final_consensus=final_round.synthesizer_result or "\n\n".join(
                p.content for p in final_round.proposals
            ),
            rounds=all_rounds,
            summary=f"完成 {len(all_rounds)} 轮讨论",
        )


# ── 工具函数 ─────────────────────────────────────────────────────────────────

def create_default_discussion_config(
    stage_key: str,
    num_proposers: int = 2,
    num_reviewers: int = 2,
    use_challenger: bool = True,
) -> DiscussionConfig:
    """
    创建默认的讨论配置。

    为不同阶段提供合理的默认角色：
    - literature: 领域专家、文献分析专家
    - experiment_design: 方法论专家、统计学家、实验设计专家
    - analysis: 数据科学家、统计学家、可视化专家
    - writing: 写作专家、审稿人
    - review: 审稿人、领域专家、方法论专家
    """
    role_templates = {
        "literature": [
            ("领域专家", RoleType.PROPOSER, "你是该领域的资深专家，对研究前沿有深刻理解"),
            ("文献分析专家", RoleType.PROPOSER, "你擅长系统性文献综述，能识别研究空白"),
        ],
        "experiment_design": [
            ("方法论专家", RoleType.PROPOSER, "你精通研究方法论，能设计严谨的实验方案"),
            ("统计学家", RoleType.PROPOSER, "你专长统计分析，确保实验结果具有统计显著性"),
            ("实验设计专家", RoleType.PROPOSER, "你擅长设计可重复的实验流程"),
        ],
        "analysis": [
            ("数据科学家", RoleType.PROPOSER, "你擅长数据分析和机器学习建模"),
            ("统计学家", RoleType.PROPOSER, "你专长假设检验和统计推断"),
            ("可视化专家", RoleType.PROPOSER, "你擅长创建清晰有效的数据可视化"),
        ],
        "writing": [
            ("学术写作专家", RoleType.PROPOSER, "你擅长清晰、严谨的学术写作"),
            ("审稿人", RoleType.PROPOSER, "你熟悉学术论文的审稿标准"),
        ],
        "review": [
            ("审稿人", RoleType.REVIEWER, "你有多年的学术审稿经验"),
            ("方法论专家", RoleType.REVIEWER, "你擅长评估研究方法的严谨性"),
        ],
    }

    templates = role_templates.get(stage_key, [
        ("专家A", RoleType.PROPOSER, "你是领域专家"),
        ("专家B", RoleType.PROPOSER, "你是领域专家"),
    ])

    roles = []
    for i, (name, rtype, desc) in enumerate(templates[:num_proposers]):
        roles.append(RoleConfig(name=name, role_type=RoleType.PROPOSER, description=desc))

    for i in range(num_reviewers):
        roles.append(RoleConfig(
            name=f"审阅者{i+1}",
            role_type=RoleType.REVIEWER,
            description="你擅长审阅和给出建设性反馈",
        ))

    if use_challenger:
        roles.append(RoleConfig(
            name="挑战者",
            role_type=RoleType.CHALLENGER,
            description="你专门从不同角度找问题，确保方案没有漏洞",
        ))

    roles.append(RoleConfig(
        name="综合者",
        role_type=RoleType.SYNTHESIZER,
        description="你擅长整合各方意见，形成统一的共识方案",
    ))

    return DiscussionConfig(
        enabled=True,
        max_rounds=3,
        min_proposers=2,
        min_reviewers=1,
        require_consensus=True,
        roles=roles,
    )