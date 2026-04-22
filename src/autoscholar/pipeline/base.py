"""
所有阶段 Agent 的抽象基类。

每个阶段 Agent 负责：
1. 收集本阶段的输入文件
2. 构建 Claude API 的 messages 和 tools
3. 调用 Claude API（支持流式输出）
4. 将结果写入输出文件
5. 更新 StageState

API 配置继承：
  每个 Agent 初始化时调用 cfg.api_for(stage_key) 获取本阶段的
  ResolvedAPIConfig（已合并全局 + 阶段级覆盖）。
  因此 self._api.model / self._api.api_key 等字段始终有值。
"""

from __future__ import annotations

import abc
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anthropic

from ..config import AutoScholarConfig, ResolvedAPIConfig
from ..shared import read_text, write_text
from ..state import StageState, ProjectSession


@dataclass
class StageResult:
    """阶段运行结果。"""
    ok: bool
    output_files: dict[str, Path]   # 逻辑名 → 实际路径
    summary: str                     # 给用户看的摘要（1-3句话）
    tokens_used: int = 0
    error: str = ""


class StageAgent(abc.ABC):
    """
    阶段 Agent 基类。

    子类需声明：
    - stage_id: str            阶段 ID，如 "01_literature"
    - stage_key: str           配置 key，如 "literature"（用于查 api_for）
    - system_prompt_name: str  对应 prompts/ 下的 .md 文件名（不含扩展名）
    """

    stage_id: str = ""
    stage_key: str = ""           # 与 config.yaml 中的阶段块名称对应
    system_prompt_name: str = ""

    def __init__(self, config: AutoScholarConfig) -> None:
        self.config = config
        # 解析本阶段的完整 API 配置（全局 + 阶段覆盖）
        self._api: ResolvedAPIConfig = config.api_for(self.stage_key)
        self._client = self._build_client()

    def _build_client(self) -> anthropic.Anthropic:
        """根据本阶段的 API 配置构建 Anthropic 客户端。"""
        kwargs: dict[str, Any] = {"api_key": self._api.api_key}
        if self._api.base_url:
            kwargs["base_url"] = self._api.base_url
        return anthropic.Anthropic(**kwargs)

    # ── 子类必须实现 ──────────────────────────────────────────────────────────

    @abc.abstractmethod
    def run(self, session: ProjectSession, **kwargs: Any) -> StageResult:
        """执行本阶段的核心逻辑。"""
        ...

    # ── 工具方法 ──────────────────────────────────────────────────────────────

    @property
    def model(self) -> str:
        """本阶段实际使用的模型（已合并全局 + 阶段覆盖）。"""
        return self._api.model

    @property
    def max_tokens(self) -> int:
        """本阶段实际使用的 max_tokens。"""
        return self._api.max_tokens

    def load_system_prompt(self) -> str:
        """从 prompts/ 目录加载系统提示词。"""
        # 查找顺序：项目根 prompts/ → 包内 prompts/
        candidates = [
            Path("prompts") / f"{self.system_prompt_name}.md",
            Path(__file__).parent.parent.parent.parent / "prompts" / f"{self.system_prompt_name}.md",
        ]
        for p in candidates:
            if p.exists():
                return p.read_text(encoding="utf-8")
        return f"You are an AI research assistant. Stage: {self.stage_id}."

    def call_claude(
        self,
        messages: list[dict[str, Any]],
        system: str = "",
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
        stream: bool = False,
    ) -> tuple[str, int]:
        """
        调用 Claude API，返回 (response_text, tokens_used)。
        max_tokens 默认使用本阶段配置的值（来自全局或阶段覆盖）。
        """
        """
        调用 Claude API，返回 (response_text, tokens_used)。
        stream=True 时将逐 token 打印到终端。
        """
        effective_max_tokens = max_tokens if max_tokens is not None else self.max_tokens
        kwargs: dict[str, Any] = {
            "model": self.model,
            "max_tokens": effective_max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = tools

        if stream:
            full_text = ""
            total_tokens = 0
            with self._client.messages.stream(**kwargs) as s:
                for text in s.text_stream:
                    print(text, end="", flush=True)
                    full_text += text
                msg = s.get_final_message()
                total_tokens = msg.usage.input_tokens + msg.usage.output_tokens
            print()  # 换行
            return full_text, total_tokens
        else:
            msg = self._client.messages.create(**kwargs)
            text = "".join(
                block.text for block in msg.content if hasattr(block, "text")
            )
            tokens = msg.usage.input_tokens + msg.usage.output_tokens
            return text, tokens

    def stage_dir(self, session: ProjectSession) -> Path:
        return session.project_root / self.stage_id

    def read_prev_output(self, session: ProjectSession, stage_id: str, key: str) -> str:
        """读取上一个阶段的某个输出文件内容。"""
        prev_state = session.stage(stage_id)
        rel = prev_state.outputs.get(key, "")
        if not rel:
            return ""
        return read_text(session.project_root / rel)

    def write_output(
        self,
        session: ProjectSession,
        state: StageState,
        filename: str,
        content: str,
        key: str,
    ) -> Path:
        """写入输出文件并更新 state.outputs。"""
        out_path = self.stage_dir(session) / filename
        write_text(out_path, content)
        rel = str(out_path.relative_to(session.project_root))
        state.set_output(key, rel)
        return out_path
