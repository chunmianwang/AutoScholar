"""智能干预决策系统。

核心功能：
1. 由 AI（大模型）判断哪些操作需要用户介入
2. 当需要用户输入时，生成清晰的提示信息
3. 支持类似 Claude CLI 的交互式对话

典型场景：
- 需要下载数据集：提示具体数据集名称和下载链接
- 需要添加论文：提示相关论文题目或搜索关键词
- 实验方案需要确认：列出方案让用户选择
- 输出质量不够：提示具体问题和改进建议
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import anthropic

from ..config import ResolvedAPIConfig
from ..state import ProjectSession


class UserActionType(Enum):
    """用户操作类型。"""
    DOWNLOAD_DATASET = "download_dataset"   # 需要下载数据集
    ADD_PAPER = "add_paper"                 # 需要添加论文
    CONFIRM = "confirm"                     # 需要用户确认
    EDIT = "edit"                           # 需要用户编辑
    SKIP = "skip"                           # 跳过当前步骤
    PROVIDE_FEEDBACK = "provide_feedback"   # 需要用户提供反馈
    REVIEW_OUTPUT = "review_output"         # 需要用户审阅输出


@dataclass
class InterventionContext:
    """
    干预上下文 - 包含 AI 做决策所需的所有信息。
    """
    # 阶段信息
    stage_num: int = 0
    stage_name: str = ""
    current_step: str = ""

    # 步骤输入输出
    step_input: Any = None
    step_output: Any = None
    step_output_summary: str = ""  # 输出摘要（用于发送给 AI）

    # 历史结果
    previous_steps_results: dict[str, str] = field(default_factory=dict)

    # 质量评估
    quality_scores: dict[str, float] = field(default_factory=dict)

    # 错误信息
    errors: list[str] = field(default_factory=list)

    # 项目会话
    session: ProjectSession | None = None

    # 项目状态摘要
    project_status_summary: str = ""


@dataclass
class InterventionDecision:
    """
    干预决策 - AI 的判断结果。
    """
    # 是否需要用户输入
    need_user_input: bool = False

    # 需要用户做什么
    user_action_type: UserActionType = UserActionType.CONFIRM

    # 清晰描述需要用户做什么
    user_action_description: str = ""

    # 是否可以自动继续
    can_auto_continue: bool = True

    # 在什么条件下可以自动继续
    auto_continue_condition: str = ""

    # 决策理由
    decision_reason: str = ""

    # 决策置信度
    confidence: float = 0.5

    # 建议的操作选项
    suggested_options: list[str] = field(default_factory=list)


class SmartInterventionAgent:
    """
    智能干预决策 Agent。

    使用大模型分析上下文，判断是否需要用户介入，
    并生成清晰的操作提示。
    """

    def __init__(self, config: ResolvedAPIConfig) -> None:
        self.config = config
        self.client = anthropic.Anthropic(
            api_key=config.api_key,
            base_url=config.base_url or None,
        )
        self.model = config.model

    def should_intervene(self, context: InterventionContext) -> InterventionDecision:
        """
        分析上下文，AI 自动判断是否需要干预。

        返回 InterventionDecision 包含：
        - 是否需要用户输入
        - 需要用户做什么
        - 决策理由
        """
        prompt = self._build_analysis_prompt(context)

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2000,
                system=self._get_system_prompt(),
                messages=[{"role": "user", "content": prompt}],
            )

            text = "".join(
                block.text for block in response.content
                if hasattr(block, "text")
            )

            return self._parse_decision(text, context)

        except Exception as e:
            # 如果出错，默认不干预
            return InterventionDecision(
                need_user_input=False,
                can_auto_continue=True,
                decision_reason=f"分析出错，默认不干预: {e}",
                confidence=0.0,
            )

    def generate_user_prompt(self, decision: InterventionDecision) -> str:
        """
        为用户生成清晰的提示信息。
        """
        prompts = {
            UserActionType.DOWNLOAD_DATASET: f"""
## 需要下载数据集

{decision.user_action_description}

请执行以下操作：
1. 下载上述数据集
2. 将数据放入指定目录（通常在 03_analysis/data/ 下）
3. 完成后告诉我继续

**提示**：{decision.auto_continue_condition}
""",
            UserActionType.ADD_PAPER: f"""
## 需要添加论文

{decision.user_action_description}

请执行以下操作：
1. 查找并下载相关论文（PDF 格式）
2. 将论文放入 01_literature/input/ 目录
3. 完成后告诉我继续

**提示**：{decision.auto_continue_condition}
""",
            UserActionType.CONFIRM: f"""
## 需要您确认

{decision.user_action_description}

请选择：
{chr(10).join(f"- {opt}" for opt in decision.suggested_options)}

**提示**：{decision.auto_continue_condition}
""",
            UserActionType.EDIT: f"""
## 需要您编辑

{decision.user_action_description}

请编辑相关内容后告诉我继续。

**提示**：{decision.auto_continue_condition}
""",
            UserActionType.SKIP: f"""
## 建议跳过

{decision.decision_reason}

{decision.user_action_description}

是否跳过？请确认。
""",
            UserActionType.PROVIDE_FEEDBACK: f"""
## 需要您的反馈

{decision.user_action_description}

请提供您的反馈意见。
""",
            UserActionType.REVIEW_OUTPUT: f"""
## 请审阅输出

{decision.user_action_description}

请查看相关文件并给出反馈。
""",
        }

        return prompts.get(decision.user_action_type, f"""
## 需要您的帮助

{decision.user_action_description}

{decision.decision_reason}
""")

    def analyze_project_status(self, session: ProjectSession) -> str:
        """
        分析项目当前状态，返回摘要。
        """
        lines = [f"# 项目状态分析: {session.name}"]
        lines.append(f"\n主题: {session.topic}")

        # 各阶段状态
        lines.append("\n## 阶段状态")
        for stage_id in session.stage_ids:
            stage = session.stage(stage_id)
            status = stage.status.value if stage.status else "unknown"
            lines.append(f"- {stage_id}: {status}")
            if stage.last_run:
                lines.append(f"  - 上次运行: {stage.last_run.end_time}")

        # 输出文件
        lines.append("\n## 已生成文件")
        for stage_id in session.stage_ids:
            stage = session.stage(stage_id)
            if stage.outputs:
                lines.append(f"\n### {stage_id}")
                for key, path in stage.outputs.items():
                    lines.append(f"- {key}: {path}")

        return "\n".join(lines)

    def answer_question(self, question: str, session: ProjectSession) -> str:
        """
        回答用户关于项目的提问。
        """
        status = self.analyze_project_status(session)

        prompt = f"""
你是一个学术论文写作助手。请根据项目状态回答用户的问题。

## 项目状态
{status}

## 用户问题
{question}

请给出有帮助的回答。如果需要查看具体文件，可以告诉用户文件路径。
"""

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2000,
                system="你是一个友好的学术论文写作助手，擅长回答关于项目进度和内容的问题。",
                messages=[{"role": "user", "content": prompt}],
            )

            return "".join(
                block.text for block in response.content
                if hasattr(block, "text")
            )

        except Exception as e:
            return f"抱歉，分析时出错: {e}"

    def _get_system_prompt(self) -> str:
        return """你是一个智能决策系统，负责判断学术论文写作流程中是否需要用户介入。

你的任务是分析当前上下文，判断：
1. 是否需要用户输入（如下载数据集、添加论文、确认方案）
2. 如果需要，具体需要用户做什么
3. 是否可以自动继续

决策准则：
- 缺少必要数据/论文时，需要用户介入
- 多个方案需要选择时，需要用户确认
- 输出质量不达标时，可以建议用户修改或自动重试
- 一切就绪时，可以自动继续

请用 JSON 格式返回决策结果：
{
  "need_user_input": true/false,
  "user_action_type": "download_dataset/add_paper/confirm/edit/skip/provide_feedback/review_output",
  "user_action_description": "清晰描述需要用户做什么",
  "can_auto_continue": true/false,
  "auto_continue_condition": "在什么条件下可以自动继续",
  "decision_reason": "简短的决策理由",
  "confidence": 0.0-1.0,
  "suggested_options": ["选项1", "选项2"]
}"""

    def _build_analysis_prompt(self, context: InterventionContext) -> str:
        """构建分析用 prompt。"""
        lines = [
            f"## 当前阶段",
            f"- 阶段 {context.stage_num}: {context.stage_name}",
            f"- 当前步骤: {context.current_step}",
            "",
        ]

        if context.step_output_summary:
            lines.append("## 步骤输出摘要")
            lines.append(context.step_output_summary[:1000])  # 限制长度
            lines.append("")

        if context.previous_steps_results:
            lines.append("## 前置阶段结果")
            for step, result in list(context.previous_steps_results.items())[:3]:
                lines.append(f"- {step}: {result[:200]}...")
            lines.append("")

        if context.quality_scores:
            lines.append("## 质量评分")
            for aspect, score in context.quality_scores.items():
                lines.append(f"- {aspect}: {score:.2f}")
            lines.append("")

        if context.errors:
            lines.append("## 错误信息")
            for err in context.errors[:3]:
                lines.append(f"- {err}")
            lines.append("")

        if context.project_status_summary:
            lines.append("## 项目状态")
            lines.append(context.project_status_summary[:500])

        lines.append("\n请分析以上信息，判断是否需要用户介入。")

        return "\n".join(lines)

    def _parse_decision(self, text: str, context: InterventionContext) -> InterventionDecision:
        """解析 AI 返回的决策。"""
        import json
        import re

        # 尝试提取 JSON
        json_match = re.search(r'\{[^{}]*\}', text, re.DOTALL)
        if json_match:
            try:
                data = json.loads(json_match.group())
                return InterventionDecision(
                    need_user_input=data.get("need_user_input", False),
                    user_action_type=UserActionType(data.get("user_action_type", "confirm")),
                    user_action_description=data.get("user_action_description", ""),
                    can_auto_continue=data.get("can_auto_continue", True),
                    auto_continue_condition=data.get("auto_continue_condition", ""),
                    decision_reason=data.get("decision_reason", ""),
                    confidence=data.get("confidence", 0.5),
                    suggested_options=data.get("suggested_options", []),
                )
            except (json.JSONDecodeError, ValueError):
                pass

        # 如果无法解析 JSON，默认不干预
        return InterventionDecision(
            need_user_input=False,
            can_auto_continue=True,
            decision_reason="无法解析决策，默认继续",
            confidence=0.0,
        )


class InteractiveChatAgent:
    """
    交互式聊天 Agent - 类似 Claude CLI 的对话模式。
    """

    def __init__(self, config: ResolvedAPIConfig) -> None:
        self.config = config
        self.client = anthropic.Anthropic(
            api_key=config.api_key,
            base_url=config.base_url or None,
        )
        self.model = config.model
        self.conversation_history: list[dict[str, str]] = []

    def chat(self, user_input: str, session: ProjectSession) -> str:
        """
        处理用户输入，返回响应。
        """
        from .smart_intervention import SmartInterventionAgent

        # 初始化智能干预 Agent
        smart_agent = SmartInterventionAgent(self.config)

        # 特殊命令处理
        if user_input.lower() in ["status", "项目状态", "进度"]:
            return smart_agent.analyze_project_status(session)

        if user_input.lower().startswith("run") or user_input.lower().startswith("运行"):
            # 引导用户使用 run 命令
            return "请使用 `as run` 命令运行项目，或 `as run stage N` 运行特定阶段。"

        if user_input.lower().startswith("help") or user_input.lower() in ["帮助", "?"]:
            return self._get_help_text()

        # 通用对话
        status = smart_agent.analyze_project_status(session)

        # 追加到对话历史
        self.conversation_history.append({"role": "user", "content": user_input})

        prompt = f"""
## 项目状态
{status}

## 对话历史
{self._format_conversation()}

## 用户最新消息
{user_input}

请给出有帮助的回复。
"""

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=1500,
                system="你是一个友好的学术论文写作助手，可以回答问题、提供建议、解释概念。",
                messages=[{"role": "user", "content": prompt}],
            )

            text = "".join(
                block.text for block in response.content
                if hasattr(block, "text")
            )

            self.conversation_history.append({"role": "assistant", "content": text})
            return text

        except Exception as e:
            return f"抱歉，出错了: {e}"

    def _format_conversation(self) -> str:
        """格式化对话历史。"""
        if not self.conversation_history:
            return "（无历史对话）"

        lines = []
        for msg in self.conversation_history[-5:]:  # 最近 5 条
            role = "用户" if msg["role"] == "user" else "助手"
            lines.append(f"{role}: {msg['content'][:100]}")

        return "\n".join(lines)

    def _get_help_text(self) -> str:
        """获取帮助文本。"""
        return """
## AutoScholar 交互模式帮助

### 可用命令
- `status` / `项目状态` - 查看当前项目进度
- `run` / `运行` - 引导运行项目
- `help` / `帮助` - 显示此帮助
- `exit` / `quit` - 退出交互模式

### 示例问题
- "现在进行到哪一步了？"
- "实验方案有什么问题？"
- "帮我看看文献综述"
- "接下来应该做什么？"

### 直接执行
您也可以直接使用 CLI 命令：
- `as new` - 创建新项目
- `as run` - 运行项目
- `as run stage 2` - 运行特定阶段
- `as status` - 查看状态
"""