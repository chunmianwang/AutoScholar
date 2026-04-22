"""多模型探讨与决策系统。

核心功能：
1. 多模型并行讨论：多个不同模型对同一问题进行分析
2. 交叉审阅：各模型相互审阅对方的输出
3. 决策者机制：综合所有模型的输出，做出最终决策
4. 质量检查：术语专业性、用词简洁性、结构逻辑等

典型流程：
  Model A ─┐
  Model B ─┼─→ 交叉审阅 ─→ 决策者 → 最终输出
  Model C ─┘
"""

from __future__ import annotations

import abc
import dataclasses
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import anthropic

from ..config import ModelInstance, MultiModelConfig, QualityCheckConfig, ResolvedAPIConfig


class CheckAspect(Enum):
    """质量检查的各个方面。"""
    TERMINOLOGY = "terminology"       # 术语专业性
    CONCISENESS = "conciseness"       # 用词简洁性
    ACCURACY = "accuracy"             # 准确性
    FEASIBILITY = "feasibility"       # 可行性（实验设计）
    STRUCTURE = "structure"           # 结构（写作）
    LOGIC = "logic"                   # 逻辑连贯性


@dataclass
class ModelOutput:
    """单个模型的输出。"""
    model_name: str
    provider: str
    content: str
    tokens_used: int = 0
    latency_ms: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ModelReview:
    """单个模型对另一个模型输出的审阅意见。"""
    reviewer_name: str
    target_model_name: str
    content: str
    score: float = 0.0                # 0-1 评分
    issues: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


@dataclass
class QualityCheckResult:
    """质量检查结果。"""
    aspect: CheckAspect
    score: float                      # 0-1 分数
    details: str                      # 详细说明
    issues: list[str] = field(default_factory=list)
    passed: bool = True


@dataclass
class DecisionResult:
    """决策者的最终决策。"""
    final_output: str                 # 最终输出内容
    chosen_model: str                 # 选择的模型名称
    reasoning: str                    # 决策理由
    model_outputs: list[ModelOutput] = field(default_factory=list)
    reviews: list[ModelReview] = field(default_factory=list)
    quality_checks: list[QualityCheckResult] = field(default_factory=list)
    consensus_score: float = 0.0      # 共识程度 0-1


class MultiModelClient:
    """
    多模型客户端，管理多个模型实例的调用。
    支持不同 provider：anthropic, openai, google, deepseek 等。
    """

    def __init__(self, models: list[ModelInstance]) -> None:
        self.models = models
        self._clients: dict[str, Any] = {}

    def get_client(self, provider: str) -> Any:
        """获取指定 provider 的客户端。"""
        if provider not in self._clients:
            model_cfg = next((m for m in self.models if m.provider == provider), None)
            if not model_cfg:
                raise ValueError(f"未找到 provider={provider} 的模型配置")

            if provider == "anthropic":
                self._clients[provider] = anthropic.Anthropic(
                    api_key=model_cfg.resolved_api_key or model_cfg.api_key,
                    base_url=model_cfg.resolved_base_url or None,
                )
            elif provider == "openai":
                try:
                    import openai
                    self._clients[provider] = openai.OpenAI(
                        api_key=model_cfg.resolved_api_key or model_cfg.api_key,
                        base_url=model_cfg.resolved_base_url or None,
                    )
                except ImportError:
                    raise ImportError("请安装 openai 包: pip install openai")
            elif provider == "google":
                try:
                    import google.generativeai as genai
                    self._clients[provider] = genai
                    genai.configure(api_key=model_cfg.resolved_api_key or model_cfg.api_key)
                except ImportError:
                    raise ImportError("请安装 google-generativeai 包: pip install google-generativeai")
            elif provider == "deepseek":
                # DeepSeek 使用 OpenAI 兼容接口
                base_url = model_cfg.resolved_base_url or "https://api.deepseek.com/v1"
                try:
                    import openai
                    self._clients[provider] = openai.OpenAI(
                        api_key=model_cfg.resolved_api_key or model_cfg.api_key,
                        base_url=base_url,
                    )
                except ImportError:
                    raise ImportError("请安装 openai 包: pip install openai")
            elif provider == "azure":
                # Azure OpenAI
                try:
                    import openai
                    self._clients[provider] = openai.AzureOpenAI(
                        api_key=model_cfg.resolved_api_key or model_cfg.api_key,
                        base_url=model_cfg.resolved_base_url or "",
                        api_version="2024-02-01",
                    )
                except ImportError:
                    raise ImportError("请安装 openai 包: pip install openai")
            else:
                raise ValueError(f"不支持的 provider: {provider}")

        return self._clients[provider]

    def call(
        self,
        model: ModelInstance,
        messages: list[dict[str, Any]],
        system: str = "",
        max_tokens: int | None = None,
        stream: bool = False,
    ) -> tuple[str, int]:
        """调用单个模型。"""
        import time
        start = time.time()

        max_tokens = max_tokens or model.max_tokens
        client = self.get_client(model.provider)

        kwargs: dict[str, Any] = {
            "model": model.model,
            "max_tokens": max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system

        if model.provider == "anthropic":
            if stream:
                full_text = ""
                with client.messages.stream(**kwargs) as s:
                    for text in s.text_stream:
                        print(text, end="", flush=True)
                        full_text += text
                msg = s.get_final_message()
                tokens = msg.usage.input_tokens + msg.usage.output_tokens
                print()
                return full_text, tokens
            else:
                msg = client.messages.create(**kwargs)
                text = "".join(
                    block.text for block in msg.content if hasattr(block, "text")
                )
                tokens = msg.usage.input_tokens + msg.usage.output_tokens
                return text, tokens

        elif model.provider == "openai":
            if stream:
                full_text = ""
                response = client.chat.completions.create(**kwargs)
                for chunk in response:
                    if chunk.choices:
                        delta = chunk.choices[0].delta.content
                        if delta:
                            print(delta, end="", flush=True)
                            full_text += delta
                print()
                return full_text, response.usage.total_tokens if response.usage else 0
            else:
                msg = client.chat.completions.create(**kwargs)
                text = msg.choices[0].message.content or ""
                tokens = msg.usage.total_tokens if msg.usage else 0
                return text, tokens

        elif model.provider == "google":
            # Google Gemini
            import google.generativeai as genai
            # 转换 messages 格式
            contents = []
            for m in messages:
                role = "user" if m["role"] == "user" else "model"
                contents.append({"role": role, "parts": [{"text": m["content"]}]})

            generation_config = {
                "temperature": 0.9,
                "max_output_tokens": max_tokens,
            }

            model_name = model.model.replace("gemini-", "")
            gen_model = genai.GenerativeModel(model_name, system_instruction=system)
            response = gen_model.generate_content(contents, generation_config=generation_config)
            text = response.text
            # 估算 token（Google 不返回 usage）
            tokens = len(text) // 4
            return text, tokens

        elif model.provider == "deepseek":
            # DeepSeek 使用 OpenAI 兼容接口
            if stream:
                full_text = ""
                response = client.chat.completions.create(**kwargs)
                for chunk in response:
                    if chunk.choices:
                        delta = chunk.choices[0].delta.content
                        if delta:
                            print(delta, end="", flush=True)
                            full_text += delta
                print()
                return full_text, 0
            else:
                msg = client.chat.completions.create(**kwargs)
                text = msg.choices[0].message.content or ""
                return text, 0

        elif model.provider == "azure":
            # Azure OpenAI
            if stream:
                full_text = ""
                response = client.chat.completions.create(**kwargs)
                for chunk in response:
                    if chunk.choices:
                        delta = chunk.choices[0].delta.content
                        if delta:
                            print(delta, end="", flush=True)
                            full_text += delta
                print()
                return full_text, 0
            else:
                msg = client.chat.completions.create(**kwargs)
                text = msg.choices[0].message.content or ""
                return text, 0

        raise ValueError(f"不支持的 provider: {model.provider}")


class MultiModelDiscussionAgent:
    """
    多模型讨论 Agent。

    支持：
    1. 并行调用多个模型
    2. 交叉审阅机制
    3. 决策者综合决策
    4. 质量检查
    """

    def __init__(
        self,
        multi_model_config: MultiModelConfig,
        quality_check_config: QualityCheckConfig,
    ) -> None:
        self.config = multi_model_config
        self.quality_config = quality_check_config
        self.client = MultiModelClient(self.config.get_enabled_models())

    def run_discussion(
        self,
        task: str,
        system_prompt: str = "",
        context: str = "",
    ) -> DecisionResult:
        """
        执行多模型讨论并生成最终决策。

        Args:
            task: 任务描述/问题
            system_prompt: 系统提示词
            context: 额外上下文

        Returns:
            DecisionResult: 包含最终输出和所有过程信息
        """
        if not self.config.enabled or len(self.config.get_enabled_models()) < 1:
            # 无多模型配置，回退到单模型
            return self._fallback_single_model(task, system_prompt, context)

        models = self.config.get_enabled_models()
        outputs: list[ModelOutput] = []
        all_messages = [{"role": "user", "content": f"{context}\n\n{task}"}]

        # 1. 并行调用所有模型
        print(f"\n[多模型讨论] 正在调用 {len(models)} 个模型...\n")
        for model in models:
            print(f"--- 调用 {model.name} ({model.provider}/{model.model}) ---")
            content, tokens = self.client.call(
                model,
                all_messages,
                system=system_prompt,
                max_tokens=model.max_tokens,
                stream=True,
            )
            outputs.append(ModelOutput(
                model_name=model.name,
                provider=model.provider,
                content=content,
                tokens_used=tokens,
            ))
            print(f"[{model.name}] 完成，消耗 {tokens} tokens\n")

        # 2. 交叉审阅
        reviews = self._run_cross_review(outputs, system_prompt)

        # 3. 质量检查
        quality_checks = self._run_quality_check(outputs)

        # 4. 决策者生成最终输出
        decision = self._run_decision_maker(outputs, reviews, quality_checks, system_prompt)

        return decision

    def _fallback_single_model(
        self,
        task: str,
        system_prompt: str,
        context: str,
    ) -> DecisionResult:
        """单模型回退。"""
        models = self.config.models
        if not models:
            return DecisionResult(
                final_output="错误：未配置任何模型",
                chosen_model="",
                reasoning="无模型配置",
            )

        model = models[0]
        client = MultiModelClient([model])
        content, tokens = client.call(
            model,
            [{"role": "user", "content": f"{context}\n\n{task}"}],
            system=system_prompt,
        )

        return DecisionResult(
            final_output=content,
            chosen_model=model.name,
            reasoning="单模型模式（未启用多模型讨论）",
            model_outputs=[ModelOutput(
                model_name=model.name,
                provider=model.provider,
                content=content,
                tokens_used=tokens,
            )],
        )

    def _run_cross_review(
        self,
        outputs: list[ModelOutput],
        system_prompt: str,
    ) -> list[ModelReview]:
        """执行交叉审阅。"""
        reviews: list[ModelReview] = []
        models = self.config.get_enabled_models()

        # 每个模型审阅其他所有模型的输出
        for reviewer in models:
            for target in outputs:
                if reviewer.name == target.model_name:
                    continue  # 不审阅自己的输出

                review_prompt = f"""请审阅以下由 {target.model_name} 生成的输出：

{target.content}

请从以下方面进行审阅：
1. 准确性：内容是否正确
2. 完整性：是否涵盖所有必要信息
3. 逻辑性：推理是否合理
4. 创新性：是否有独特见解

请给出评分（0-1）和具体改进建议。"""

                client = MultiModelClient([reviewer])
                content, _ = client.call(
                    reviewer,
                    [{"role": "user", "content": review_prompt}],
                    system="你是一位严格的学术审稿人，擅长评估学术内容的质量。",
                )

                # 简单解析评分（实际可用更复杂的解析）
                score = self._parse_score(content)

                reviews.append(ModelReview(
                    reviewer_name=reviewer.name,
                    target_model_name=target.model_name,
                    content=content,
                    score=score,
                ))

                print(f"[{reviewer.name}] 审阅 [{target.model_name}] 完成，评分: {score:.2f}")

        return reviews

    def _run_quality_check(
        self,
        outputs: list[ModelOutput],
    ) -> list[QualityCheckResult]:
        """执行质量检查。"""
        if not self.quality_config.enabled:
            return []

        results: list[QualityCheckResult] = []

        # 使用第一个模型作为质量检查器
        models = self.config.get_enabled_models()
        if not models:
            return results

        checker = models[0]
        client = MultiModelClient([checker])

        all_content = "\n\n".join(
            f"=== {o.model_name} ===\n{o.content}" for o in outputs
        )

        checks_to_run = []
        if self.quality_config.check_terminology:
            checks_to_run.append(CheckAspect.TERMINOLOGY)
        if self.quality_config.check_conciseness:
            checks_to_run.append(CheckAspect.CONCISENESS)
        if self.quality_config.check_accuracy:
            checks_to_run.append(CheckAspect.ACCURACY)
        if self.quality_config.check_structure:
            checks_to_run.append(CheckAspect.STRUCTURE)
        if self.quality_config.check_logic:
            checks_to_run.append(CheckAspect.LOGIC)

        for aspect in checks_to_run:
            aspect_prompts = {
                CheckAspect.TERMINOLOGY: "检查术语的专业性和准确性",
                CheckAspect.CONCISENESS: "检查用词是否简洁明了",
                CheckAspect.ACCURACY: "检查内容的准确性",
                CheckAspect.STRUCTURE: "检查文章结构是否合理",
                CheckAspect.LOGIC: "检查逻辑是否连贯",
            }

            prompt = f"""请对以下内容进行质量检查：

{all_content}

检查方面：{aspect_prompts[aspect]}

请给出：
1. 评分（0-1）
2. 发现的问题列表
3. 改进建议"""

            content, _ = client.call(
                checker,
                [{"role": "user", "content": prompt}],
                system="你是一位专业的学术质量检查专家。",
            )

            score = self._parse_score(content)
            issues = self._parse_issues(content)

            results.append(QualityCheckResult(
                aspect=aspect,
                score=score,
                details=content,
                issues=issues,
                passed=score >= self.quality_config.min_score,
            ))

            print(f"[质量检查] {aspect.value}: {score:.2f} ({'通过' if score >= self.quality_config.min_score else '未通过'})")

        return results

    def _run_decision_maker(
        self,
        outputs: list[ModelOutput],
        reviews: list[ModelReview],
        quality_checks: list[QualityCheckResult],
        system_prompt: str,
    ) -> DecisionResult:
        """执行决策者生成最终输出。"""
        decision_model = self.config.get_decision_model()
        if not decision_model:
            # 没有决策者，直接合并所有输出
            combined = "\n\n---\n\n".join(
                f"### {o.model_name}\n{o.content}" for o in outputs
            )
            return DecisionResult(
                final_output=combined,
                chosen_model="combined",
                reasoning="无决策者配置，合并所有输出",
                model_outputs=outputs,
                reviews=reviews,
                quality_checks=quality_checks,
            )

        # 构建决策 prompt
        decision_prompt = "以下是多个模型对同一问题的回答：\n\n"

        for o in outputs:
            decision_prompt += f"## {o.model_name} 的回答：\n{o.content}\n\n"

        if reviews:
            decision_prompt += "\n## 交叉审阅意见：\n"
            for r in reviews:
                decision_prompt += f"- {r.reviewer_name} 审阅 {r.target_model_name}: 评分 {r.score:.2f}\n  {r.content[:200]}...\n"

        if quality_checks:
            decision_prompt += "\n## 质量检查结果：\n"
            for q in quality_checks:
                decision_prompt += f"- {q.aspect.value}: {q.score:.2f} ({'通过' if q.passed else '未通过'})\n"

        decision_prompt += "\n\n请综合以上所有意见，生成最终的决策结果。说明你选择了哪个模型的方案（或综合方案），并解释理由。"

        client = MultiModelClient([decision_model])
        content, tokens = client.call(
            decision_model,
            [{"role": "user", "content": decision_prompt}],
            system=system_prompt + "\n\n你是一位决策者，需要综合多方意见做出最佳决策。",
        )

        # 计算共识分数
        consensus = self._calculate_consensus(outputs, reviews)

        return DecisionResult(
            final_output=content,
            chosen_model=decision_model.name,
            reasoning="由决策者模型综合生成",
            model_outputs=outputs,
            reviews=reviews,
            quality_checks=quality_checks,
            consensus_score=consensus,
        )

    def _parse_score(self, text: str) -> float:
        """简单解析评分。"""
        import re
        # 尝试匹配 0.x 或 x/x 格式
        patterns = [
            r"评分[：:]\s*([0-9.]+)",
            r"score[：:]\s*([0-9.]+)",
            r"([0-9.]+)\s*/\s*10",
            r"([0-9.]+)\s*/\s*1",
        ]
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return float(match.group(1))
        return 0.5  # 默认分数

    def _parse_issues(self, text: str) -> list[str]:
        """简单解析问题列表。"""
        import re
        issues = re.findall(r"[-*]\s*(问题|issue|问题\d+)[:：]?\s*(.+)", text, re.IGNORECASE)
        return [f"{m[0]}: {m[1]}" for m in issues[:5]]

    def _calculate_consensus(
        self,
        outputs: list[ModelOutput],
        reviews: list[ModelReview],
    ) -> float:
        """计算共识程度。"""
        if not reviews:
            return 0.0

        total_score = sum(r.score for r in reviews)
        avg_score = total_score / len(reviews)
        return min(1.0, avg_score)