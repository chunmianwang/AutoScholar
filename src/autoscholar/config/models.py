"""AutoScholar 配置数据模型。

API 配置的继承规则：
  全局 llm 块定义默认值（provider / api_key / base_url / model / max_tokens）。
  每个阶段可以在自己的块内放 api: 子块，只写需要覆盖的字段。
  未写的字段自动继承全局。

优先级（高 → 低）：
  阶段 api 块 > 全局 llm 块 > 内置默认值
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# ── 阶段 key（用于索引） ──────────────────────────────────────────────────────
STAGE_KEYS = [
    "literature",
    "experiment_design",
    "analysis",
    "writing",
    "review",
]


def _resolve_env(value: str) -> str:
    """将 ${ENV_VAR} 替换为环境变量值。"""
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        env_var = value[2:-1]
        return os.environ.get(env_var, "")
    return value


# ── 全局 LLM 默认配置 ─────────────────────────────────────────────────────────

@dataclass
class GlobalLLMConfig:
    """全局 LLM 配置，作为所有阶段的默认值。"""
    provider: str = "anthropic"
    api_key: str = ""
    base_url: str = ""                   # 自定义 endpoint（留空=官方地址）
    model: str = "claude-sonnet-4-6"     # 全局默认模型
    max_tokens: int = 8192

    @property
    def resolved_api_key(self) -> str:
        key = _resolve_env(self.api_key)
        return key or os.environ.get("ANTHROPIC_API_KEY", "")

    @property
    def resolved_base_url(self) -> str:
        return _resolve_env(self.base_url)


# ── 阶段级 API 覆盖 ───────────────────────────────────────────────────────────

@dataclass
class StageAPIOverride:
    """
    某个阶段对全局 LLM 配置的覆盖。
    None 表示"使用全局默认"，非 None 才覆盖。
    """
    provider: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None
    max_tokens: int | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> StageAPIOverride:
        return cls(
            provider=d.get("provider"),
            api_key=d.get("api_key"),
            base_url=d.get("base_url"),
            model=d.get("model"),
            max_tokens=d.get("max_tokens"),
        )

    def is_empty(self) -> bool:
        return all(v is None for v in [
            self.provider, self.api_key, self.base_url, self.model, self.max_tokens
        ])


# ── 解析后的阶段 API 配置（已合并全局 + 覆盖） ────────────────────────────────

@dataclass
class ResolvedAPIConfig:
    """
    某个阶段实际使用的 API 配置（全局 + 阶段覆盖合并后的结果）。
    所有字段都保证有值，可直接使用。
    """
    provider: str
    api_key: str
    base_url: str
    model: str
    max_tokens: int

    def __repr__(self) -> str:
        masked_key = self.api_key[:8] + "..." if len(self.api_key) > 8 else "***"
        base_url_display = self.base_url if self.base_url else "(官方地址)"
        return (
            f"ResolvedAPIConfig(provider={self.provider!r}, "
            f"model={self.model!r}, key={masked_key}, "
            f"base_url={base_url_display!r}, "
            f"max_tokens={self.max_tokens})"
        )


# ── 多模型配置 ────────────────────────────────────────────────────────────────

@dataclass
class ModelInstance:
    """单个模型实例配置。"""
    name: str = ""                      # 实例名称（如 "GPT-4", "Claude-Opus"）
    provider: str = "anthropic"         # 提供商：anthropic / openai / google / deepseek 等
    model: str = ""                     # 模型名称
    api_key: str = ""                   # API Key
    base_url: str = ""                  # 自定义 endpoint
    max_tokens: int = 8192              # 最大输出 token
    weight: float = 1.0                 # 权重（决策时考虑）
    enabled: bool = True                # 是否启用

    @property
    def resolved_api_key(self) -> str:
        return _resolve_env(self.api_key) or os.environ.get("ANTHROPIC_API_KEY", "")

    @property
    def resolved_base_url(self) -> str:
        return _resolve_env(self.base_url)


@dataclass
class MultiModelConfig:
    """多模型讨论配置。"""
    enabled: bool = False               # 是否启用多模型讨论
    models: list[ModelInstance] = field(default_factory=list)
    max_discussion_rounds: int = 2      # 最大讨论轮数
    enable_decision_maker: bool = True  # 是否启用决策者
    decision_model: str = ""            # 决策者使用的模型名称（为空则用第一个模型）
    consensus_threshold: float = 0.7    # 共识阈值

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> MultiModelConfig:
        if not d.get("enabled", False):
            return cls(enabled=False)

        models = []
        for m in d.get("models", []):
            models.append(ModelInstance(
                name=m.get("name", ""),
                provider=m.get("provider", "anthropic"),
                model=m.get("model", ""),
                api_key=m.get("api_key", ""),
                base_url=m.get("base_url", ""),
                max_tokens=m.get("max_tokens", 8192),
                weight=m.get("weight", 1.0),
                enabled=m.get("enabled", True),
            ))

        return cls(
            enabled=True,
            models=models,
            max_discussion_rounds=d.get("max_discussion_rounds", 2),
            enable_decision_maker=d.get("enable_decision_maker", True),
            decision_model=d.get("decision_model", ""),
            consensus_threshold=d.get("consensus_threshold", 0.7),
        )

    def get_enabled_models(self) -> list[ModelInstance]:
        return [m for m in self.models if m.enabled]

    def get_decision_model(self) -> ModelInstance | None:
        """获取决策者模型。"""
        if not self.decision_model:
            return self.models[0] if self.models else None
        for m in self.models:
            if m.name == self.decision_model:
                return m
        return self.models[0] if self.models else None


@dataclass
class TemplateConfig:
    """模板配置（用于写作阶段）。"""
    enabled: bool = False               # 是否启用模板
    templates: list[str] = field(default_factory=list)  # 模板文件路径列表
    template_dir: str = "templates"     # 模板目录
    max_template_tokens: int = 8000     # 模板最大 token 数

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> TemplateConfig:
        return cls(
            enabled=d.get("enabled", False),
            templates=d.get("templates", []),
            template_dir=d.get("template_dir", "templates"),
            max_template_tokens=d.get("max_template_tokens", 8000),
        )


@dataclass
class QualityCheckConfig:
    """质量检查配置。"""
    enabled: bool = False               # 是否启用质量检查
    check_terminology: bool = True      # 检查术语专业性
    check_conciseness: bool = True      # 检查用词简洁性
    check_accuracy: bool = True         # 检查准确性
    check_feasibility: bool = True      # 检查可行性（实验设计阶段）
    check_structure: bool = True        # 检查结构（写作阶段）
    check_logic: bool = True            # 检查逻辑连贯性
    min_score: float = 0.7              # 最低通过分数

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> QualityCheckConfig:
        return cls(
            enabled=d.get("enabled", False),
            check_terminology=d.get("check_terminology", True),
            check_conciseness=d.get("check_conciseness", True),
            check_accuracy=d.get("check_accuracy", True),
            check_feasibility=d.get("check_feasibility", True),
            check_structure=d.get("check_structure", True),
            check_logic=d.get("check_logic", True),
            min_score=d.get("min_score", 0.7),
        )


@dataclass
class InterventionPointConfig:
    """单个干预点配置。"""
    name: str = ""                      # 步骤名称
    enabled: bool = True                # 是否启用
    allow_skip: bool = True             # 是否允许跳过
    allow_regenerate: bool = True       # 是否允许重新生成
    allow_edit: bool = True             # 是否允许编辑


@dataclass
class InterventionConfig:
    """运行时干预配置。"""
    enabled: bool = True                # 是否启用干预
    auto_continue_threshold: float = 0.8  # 自动继续阈值
    points: list[InterventionPointConfig] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> InterventionConfig:
        if not d.get("enabled", True):
            return cls(enabled=False)

        points = []
        for p in d.get("points", []):
            points.append(InterventionPointConfig(
                name=p.get("name", ""),
                enabled=p.get("enabled", True),
                allow_skip=p.get("allow_skip", True),
                allow_regenerate=p.get("allow_regenerate", True),
                allow_edit=p.get("allow_edit", True),
            ))

        return cls(
            enabled=d.get("enabled", True),
            auto_continue_threshold=d.get("auto_continue_threshold", 0.8),
            points=points,
        )


# ── 各阶段业务配置 ────────────────────────────────────────────────────────────

@dataclass
class DiscussionRoleConfig:
    """单个讨论角色的配置。"""
    name: str = ""                      # 角色名称
    type: str = "proposer"              # proposer / reviewer / challenger / synthesizer
    description: str = ""               # 角色描述
    model: str | None = None            # 可选：指定模型
    max_tokens: int | None = None       # 可选：指定 max_tokens


@dataclass
class DiscussionConfig:
    """讨论协会配置。"""
    enabled: bool = False               # 是否启用
    max_rounds: int = 3                 # 最大讨论轮数
    min_proposers: int = 2              # 最少提出者数量
    min_reviewers: int = 1              # 最少审阅者数量
    require_consensus: bool = True      # 是否必须达成共识
    consensus_threshold: float = 0.7    # 共识阈值
    roles: list[DiscussionRoleConfig] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> DiscussionConfig:
        if not d.get("enabled", False):
            return cls(enabled=False)

        roles = []
        for role_dict in d.get("roles", []):
            roles.append(DiscussionRoleConfig(
                name=role_dict.get("name", ""),
                type=role_dict.get("type", "proposer"),
                description=role_dict.get("description", ""),
                model=role_dict.get("model"),
                max_tokens=role_dict.get("max_tokens"),
            ))

        return cls(
            enabled=d.get("enabled", False),
            max_rounds=d.get("max_rounds", 3),
            min_proposers=d.get("min_proposers", 2),
            min_reviewers=d.get("min_reviewers", 1),
            require_consensus=d.get("require_consensus", True),
            consensus_threshold=d.get("consensus_threshold", 0.7),
            roles=roles,
        )

    def is_enabled(self) -> bool:
        return self.enabled and len(self.roles) > 0


@dataclass
class LiteratureConfig:
    api: StageAPIOverride = field(default_factory=StageAPIOverride)
    discussion: DiscussionConfig = field(default_factory=DiscussionConfig)
    multi_model: MultiModelConfig = field(default_factory=MultiModelConfig)
    quality_check: QualityCheckConfig = field(default_factory=QualityCheckConfig)
    intervention: InterventionConfig = field(default_factory=InterventionConfig)
    semantic_scholar_enabled: bool = True
    semantic_scholar_api_key: str = ""
    semantic_scholar_max_results: int = 30
    arxiv_enabled: bool = True
    arxiv_max_results: int = 20
    local_pdf_dir: str = "01_literature/input"
    max_tokens_per_paper: int = 4000


@dataclass
class ExperimentDesignConfig:
    api: StageAPIOverride = field(default_factory=StageAPIOverride)
    discussion: DiscussionConfig = field(default_factory=DiscussionConfig)
    multi_model: MultiModelConfig = field(default_factory=MultiModelConfig)
    quality_check: QualityCheckConfig = field(default_factory=QualityCheckConfig)
    intervention: InterventionConfig = field(default_factory=InterventionConfig)
    feasibility_check: bool = True      # 启用可行性检查
    num_proposals: int = 3
    require_user_approval: bool = True


@dataclass
class AnalysisConfig:
    api: StageAPIOverride = field(default_factory=StageAPIOverride)
    discussion: DiscussionConfig = field(default_factory=DiscussionConfig)
    multi_model: MultiModelConfig = field(default_factory=MultiModelConfig)
    quality_check: QualityCheckConfig = field(default_factory=QualityCheckConfig)
    intervention: InterventionConfig = field(default_factory=InterventionConfig)
    execution_timeout: int = 300
    figure_formats: list[str] = field(default_factory=lambda: ["png", "pdf"])
    figure_dpi: int = 300
    auto_select_figure_type: bool = True


@dataclass
class WritingConfig:
    api: StageAPIOverride = field(default_factory=StageAPIOverride)
    discussion: DiscussionConfig = field(default_factory=DiscussionConfig)
    multi_model: MultiModelConfig = field(default_factory=MultiModelConfig)
    quality_check: QualityCheckConfig = field(default_factory=QualityCheckConfig)
    intervention: InterventionConfig = field(default_factory=InterventionConfig)
    template: TemplateConfig = field(default_factory=TemplateConfig)
    output_format: str = "both"          # markdown / latex / both
    sections: list[str] = field(default_factory=lambda: [
        "abstract", "introduction", "related_work",
        "method", "experiments", "conclusion",
    ])
    style_hint: str = ""
    latex_template: str = "acl"


@dataclass
class ReviewConfig:
    api: StageAPIOverride = field(default_factory=StageAPIOverride)
    discussion: DiscussionConfig = field(default_factory=DiscussionConfig)
    multi_model: MultiModelConfig = field(default_factory=MultiModelConfig)
    quality_check: QualityCheckConfig = field(default_factory=QualityCheckConfig)
    intervention: InterventionConfig = field(default_factory=InterventionConfig)
    num_reviewers: int = 3
    review_aspects: list[str] = field(default_factory=lambda: [
        "methodology", "clarity", "novelty", "reproducibility",
    ])
    auto_revise: bool = True


@dataclass
class WorkspaceConfig:
    base_dir: str = "./workspace"
    git_enabled: bool = True
    log_level: str = "info"


# ── 顶层配置 ─────────────────────────────────────────────────────────────────

@dataclass
class AutoScholarConfig:
    llm: GlobalLLMConfig = field(default_factory=GlobalLLMConfig)
    literature: LiteratureConfig = field(default_factory=LiteratureConfig)
    experiment_design: ExperimentDesignConfig = field(default_factory=ExperimentDesignConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    writing: WritingConfig = field(default_factory=WritingConfig)
    review: ReviewConfig = field(default_factory=ReviewConfig)
    workspace: WorkspaceConfig = field(default_factory=WorkspaceConfig)

    @property
    def base_dir(self) -> Path:
        return Path(self.workspace.base_dir)

    # ── 核心方法：获取某阶段的完整 API 配置 ──────────────────────────────────

    def api_for(self, stage_key: str) -> ResolvedAPIConfig:
        """
        返回某阶段的实际 API 配置（全局 + 阶段覆盖合并）。

        stage_key: "literature" | "experiment_design" | "analysis" | "writing" | "review"

        覆盖规则：阶段 api 块中非 None 的字段覆盖全局，None 的字段继承全局。
        """
        stage_cfg_map: dict[str, Any] = {
            "literature":        self.literature,
            "experiment_design": self.experiment_design,
            "analysis":          self.analysis,
            "writing":           self.writing,
            "review":            self.review,
        }
        stage = stage_cfg_map.get(stage_key)
        override: StageAPIOverride = stage.api if stage and hasattr(stage, "api") else StageAPIOverride()

        # 逐字段：阶段有值则用阶段值，否则用全局值
        provider = override.provider if override.provider is not None else self.llm.provider
        model    = override.model    if override.model    is not None else self.llm.model
        max_tok  = override.max_tokens if override.max_tokens is not None else self.llm.max_tokens

        # api_key / base_url 还需要解析环境变量
        raw_key = override.api_key if override.api_key is not None else self.llm.api_key
        api_key = _resolve_env(raw_key) or os.environ.get("ANTHROPIC_API_KEY", "")

        raw_url  = override.base_url if override.base_url is not None else self.llm.base_url
        base_url = _resolve_env(raw_url)

        return ResolvedAPIConfig(
            provider=provider,
            api_key=api_key,
            base_url=base_url,
            model=model,
            max_tokens=max_tok,
        )

    def discussion_for(self, stage_key: str) -> DiscussionConfig:
        """获取某阶段的讨论配置。"""
        stage_cfg_map = {
            "literature":        self.literature,
            "experiment_design": self.experiment_design,
            "analysis":          self.analysis,
            "writing":           self.writing,
            "review":            self.review,
        }
        stage = stage_cfg_map.get(stage_key)
        if stage and hasattr(stage, "discussion"):
            return stage.discussion
        return DiscussionConfig()

    def multi_model_for(self, stage_key: str) -> MultiModelConfig:
        """获取某阶段的多模型配置。"""
        stage_cfg_map = {
            "literature":        self.literature,
            "experiment_design": self.experiment_design,
            "analysis":          self.analysis,
            "writing":           self.writing,
            "review":            self.review,
        }
        stage = stage_cfg_map.get(stage_key)
        if stage and hasattr(stage, "multi_model"):
            return stage.multi_model
        return MultiModelConfig()

    def quality_check_for(self, stage_key: str) -> QualityCheckConfig:
        """获取某阶段的质量检查配置。"""
        stage_cfg_map = {
            "literature":        self.literature,
            "experiment_design": self.experiment_design,
            "analysis":          self.analysis,
            "writing":           self.writing,
            "review":            self.review,
        }
        stage = stage_cfg_map.get(stage_key)
        if stage and hasattr(stage, "quality_check"):
            return stage.quality_check
        return QualityCheckConfig()

    def template_for(self, stage_key: str) -> TemplateConfig:
        """获取某阶段的模板配置。"""
        if stage_key == "writing":
            return self.writing.template
        return TemplateConfig()

    def intervention_for(self, stage_key: str) -> InterventionConfig:
        """获取某阶段的干预配置。"""
        stage_cfg_map = {
            "literature":        self.literature,
            "experiment_design": self.experiment_design,
            "analysis":          self.analysis,
            "writing":           self.writing,
            "review":            self.review,
        }
        stage = stage_cfg_map.get(stage_key)
        if stage and hasattr(stage, "intervention"):
            return stage.intervention
        return InterventionConfig()

    # 保留向后兼容的快捷属性（cli.py 等地方用到）
    @property
    def api_key(self) -> str:
        return self.llm.resolved_api_key


# ── 工具函数 ──────────────────────────────────────────────────────────────────

def _deep_merge(base: dict, override: dict) -> dict:
    """深度合并两个字典，override 优先。"""
    result = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(result.get(k), dict):
            result[k] = _deep_merge(result[k], v)
        else:
            result[k] = v
    return result


def _parse_stage_api(raw: dict[str, Any]) -> StageAPIOverride:
    """从阶段配置字典中解析 api: 子块。"""
    api_raw = raw.get("api", {}) or {}
    return StageAPIOverride.from_dict(api_raw)


# ── 配置加载 ──────────────────────────────────────────────────────────────────

def load_config(config_path: Path | None = None) -> AutoScholarConfig:
    """
    加载配置文件。查找顺序：
    1. 显式传入的 config_path
    2. 当前目录 config.yaml
    3. ~/.autoscholar/config.yaml
    4. 全部使用默认值
    """
    raw: dict[str, Any] = {}

    candidates: list[Path] = []
    if config_path:
        candidates.append(config_path)
    candidates += [
        Path("config.yaml"),
        Path.home() / ".autoscholar" / "config.yaml",
    ]

    for p in candidates:
        if p.exists():
            with open(p, encoding="utf-8") as f:
                loaded = yaml.safe_load(f) or {}
            raw = _deep_merge(raw, loaded)
            break

    cfg = AutoScholarConfig()

    # ── 全局 LLM ─────────────────────────────────────────────────────────────
    if llm_raw := raw.get("llm"):
        cfg.llm.provider  = llm_raw.get("provider",   cfg.llm.provider)
        cfg.llm.api_key   = llm_raw.get("api_key",    cfg.llm.api_key)
        cfg.llm.base_url  = llm_raw.get("base_url",   cfg.llm.base_url)
        cfg.llm.model     = llm_raw.get("model",      cfg.llm.model)
        cfg.llm.max_tokens = llm_raw.get("max_tokens", cfg.llm.max_tokens)

    # ── 阶段1：文献调研 ───────────────────────────────────────────────────────
    if lit_raw := raw.get("literature"):
        cfg.literature.api = _parse_stage_api(lit_raw)
        cfg.literature.discussion = DiscussionConfig.from_dict(lit_raw.get("discussion", {}))
        cfg.literature.multi_model = MultiModelConfig.from_dict(lit_raw.get("multi_model", {}))
        cfg.literature.quality_check = QualityCheckConfig.from_dict(lit_raw.get("quality_check", {}))
        cfg.literature.intervention = InterventionConfig.from_dict(lit_raw.get("intervention", {}))
        ss = lit_raw.get("sources", {}).get("semantic_scholar", {})
        ax = lit_raw.get("sources", {}).get("arxiv", {})
        cfg.literature.semantic_scholar_enabled    = ss.get("enabled",     cfg.literature.semantic_scholar_enabled)
        cfg.literature.semantic_scholar_api_key    = ss.get("api_key",     cfg.literature.semantic_scholar_api_key)
        cfg.literature.semantic_scholar_max_results = ss.get("max_results", cfg.literature.semantic_scholar_max_results)
        cfg.literature.arxiv_enabled               = ax.get("enabled",     cfg.literature.arxiv_enabled)
        cfg.literature.arxiv_max_results           = ax.get("max_results", cfg.literature.arxiv_max_results)
        cfg.literature.local_pdf_dir        = lit_raw.get("local_pdf_dir",        cfg.literature.local_pdf_dir)
        cfg.literature.max_tokens_per_paper = lit_raw.get("max_tokens_per_paper", cfg.literature.max_tokens_per_paper)

    # ── 阶段2：实验设计 ───────────────────────────────────────────────────────
    if ed_raw := raw.get("experiment_design"):
        cfg.experiment_design.api = _parse_stage_api(ed_raw)
        cfg.experiment_design.discussion = DiscussionConfig.from_dict(ed_raw.get("discussion", {}))
        cfg.experiment_design.multi_model = MultiModelConfig.from_dict(ed_raw.get("multi_model", {}))
        cfg.experiment_design.quality_check = QualityCheckConfig.from_dict(ed_raw.get("quality_check", {}))
        cfg.experiment_design.intervention = InterventionConfig.from_dict(ed_raw.get("intervention", {}))
        cfg.experiment_design.feasibility_check = ed_raw.get("feasibility_check", cfg.experiment_design.feasibility_check)
        cfg.experiment_design.num_proposals      = ed_raw.get("num_proposals",      cfg.experiment_design.num_proposals)
        cfg.experiment_design.require_user_approval = ed_raw.get("require_user_approval", cfg.experiment_design.require_user_approval)

    # ── 阶段3：数据分析 ───────────────────────────────────────────────────────
    if an_raw := raw.get("analysis"):
        cfg.analysis.api = _parse_stage_api(an_raw)
        cfg.analysis.discussion = DiscussionConfig.from_dict(an_raw.get("discussion", {}))
        cfg.analysis.multi_model = MultiModelConfig.from_dict(an_raw.get("multi_model", {}))
        cfg.analysis.quality_check = QualityCheckConfig.from_dict(an_raw.get("quality_check", {}))
        cfg.analysis.intervention = InterventionConfig.from_dict(an_raw.get("intervention", {}))
        cfg.analysis.execution_timeout     = an_raw.get("execution_timeout",     cfg.analysis.execution_timeout)
        cfg.analysis.figure_formats        = an_raw.get("figure_formats",        cfg.analysis.figure_formats)
        cfg.analysis.figure_dpi            = an_raw.get("figure_dpi",            cfg.analysis.figure_dpi)
        cfg.analysis.auto_select_figure_type = an_raw.get("auto_select_figure_type", cfg.analysis.auto_select_figure_type)

    # ── 阶段4：论文写作 ───────────────────────────────────────────────────────
    if wr_raw := raw.get("writing"):
        cfg.writing.api = _parse_stage_api(wr_raw)
        cfg.writing.discussion = DiscussionConfig.from_dict(wr_raw.get("discussion", {}))
        cfg.writing.multi_model = MultiModelConfig.from_dict(wr_raw.get("multi_model", {}))
        cfg.writing.quality_check = QualityCheckConfig.from_dict(wr_raw.get("quality_check", {}))
        cfg.writing.intervention = InterventionConfig.from_dict(wr_raw.get("intervention", {}))
        cfg.writing.template = TemplateConfig.from_dict(wr_raw.get("template", {}))
        cfg.writing.output_format  = wr_raw.get("output_format",  cfg.writing.output_format)
        cfg.writing.sections       = wr_raw.get("sections",       cfg.writing.sections)
        cfg.writing.style_hint     = wr_raw.get("style_hint",     cfg.writing.style_hint)
        cfg.writing.latex_template = wr_raw.get("latex_template", cfg.writing.latex_template)

    # ── 阶段5：审稿修订 ───────────────────────────────────────────────────────
    if rv_raw := raw.get("review"):
        cfg.review.api = _parse_stage_api(rv_raw)
        cfg.review.discussion = DiscussionConfig.from_dict(rv_raw.get("discussion", {}))
        cfg.review.multi_model = MultiModelConfig.from_dict(rv_raw.get("multi_model", {}))
        cfg.review.quality_check = QualityCheckConfig.from_dict(rv_raw.get("quality_check", {}))
        cfg.review.intervention = InterventionConfig.from_dict(rv_raw.get("intervention", {}))
        cfg.review.num_reviewers   = rv_raw.get("num_reviewers",   cfg.review.num_reviewers)
        cfg.review.review_aspects  = rv_raw.get("review_aspects",  cfg.review.review_aspects)
        cfg.review.auto_revise     = rv_raw.get("auto_revise",     cfg.review.auto_revise)

    # ── 工作区 ────────────────────────────────────────────────────────────────
    if ws_raw := raw.get("workspace"):
        cfg.workspace.base_dir    = ws_raw.get("base_dir",    cfg.workspace.base_dir)
        cfg.workspace.git_enabled = ws_raw.get("git_enabled", cfg.workspace.git_enabled)
        cfg.workspace.log_level   = ws_raw.get("log_level",   cfg.workspace.log_level)

    return cfg
