# AutoScholar

**自动学术论文科研系统** — 基于 Claude API 的五阶段全自动学术写作流水线

---

## 核心理念

> 一个研究问题进去[text](.)，一篇论文出来。
> 每个阶段透明可审阅，人类随时可接管。

AutoScholar 将学术科研过程拆分为五个独立阶段，每个阶段：
- 有独立的文件夹和状态文件，**支持断点续跑**
- 产出具体的文件，**用户可审阅、可修改**
- 通过 CLI 可**单独触发**，也可**一键全流程运行**

---

## 五阶段流水线

```
研究问题
    │
    ▼
┌─────────────────────────────────────────┐
│  阶段1：文献调研  (01_literature/)       │
│  ├── 输入：本地 PDF / 网络检索           │
│  └── 输出：01_result.md        ◀ 用户审阅│
└──────────────────┬──────────────────────┘
                   │ 确认
    ▼
┌─────────────────────────────────────────┐
│  阶段2：实验设计  (02_experiment_design/)│
│  ├── 输入：文献分析报告                  │
│  ├── 输出：02_result.md         ◀ 用户确认│
│  └── 输出：data_requirements.md         │
└──────────────────┬──────────────────────┘
                   │ 用户准备数据
    ▼
┌─────────────────────────────────────────┐
│  阶段3：数据分析  (03_analysis/)         │
│  ├── 输入：data/ 目录（用户放入数据）    │
│  ├── 输出：code/analysis_*.py（可运行）  │
│  ├── 输出：figures/（论文级图表）        │
│  └── 输出：03_result.md        ◀ 用户审阅│
└──────────────────┬──────────────────────┘
                   │ 确认
    ▼
┌─────────────────────────────────────────┐
│  阶段4：论文写作  (04_writing/)          │
│  ├── 输入：前三阶段所有输出             │
│  ├── 输出：04_result.md（完整论文）     │
│  ├── 输出：paper.tex（LaTeX）           │
│  └── 输出：paper.pdf（如有编译器）      │
└──────────────────┬──────────────────────┘
                   │
    ▼
┌─────────────────────────────────────────┐
│  阶段5：审稿与修订  (05_review/)         │
│  ├── 输入：04_result.md                 │
│  ├── 输出：review_*.md（多位审稿人意见）│
│  ├── 输出：05_result.md（综合审稿意见） │
│  ├── 输出：revision_notes.md（作者回应）│
│  └── 输出：paper_revised.md             │
└─────────────────────────────────────────┘
```

---

## 工作区结构

每个研究项目创建后，目录结构如下：

```
workspace/
└── my_research_project/
    ├── project.yaml                    # 项目元信息
    │
    ├── 01_literature/
    │   ├── input/                      # ← 在此放入本地 PDF（可选）
    │   ├── search_results/             # 网络检索原始结果
    │   ├── 01_result.md                # ★ 阶段1产出：文献分析报告（供用户审阅）
    │   └── state.json                  # 阶段状态（自动维护）
    │
    ├── 02_experiment_design/
    │   ├── 02_result.md                # ★ 阶段2产出：实验方案（供用户确认）
    │   ├── data_requirements.md        # 数据需求清单（辅助文档）
    │   └── state.json
    │
    ├── 03_analysis/
    │   ├── data/                       # ← 在此放入实验数据
    │   │   └── <子目录>/               # 按实验方案自动创建
    │   │       └── README.md           # 数据格式说明
    │   ├── code/
    │   │   └── analysis_01.py         # 生成的分析代码（可直接运行）
    │   ├── figures/                    # 生成的图表（论文级质量）
    │   ├── 03_result.md                # ★ 阶段3产出：分析结论（供用户审阅）
    │   ├── data_assessment.md          # 数据质量评估报告（辅助文档）
    │   └── state.json
    │
    ├── 04_writing/
    │   ├── sections/                   # 各章节草稿
    │   │   ├── abstract.md
    │   │   ├── introduction.md
    │   │   ├── related_work.md
    │   │   ├── method.md
    │   │   ├── experiments.md
    │   │   └── conclusion.md
    │   ├── internal_review.md          # 内部审阅意见（辅助文档）
    │   ├── 04_result.md                # ★ 阶段4产出：完整论文（Markdown）
    │   ├── paper.tex                   # LaTeX 版本
    │   ├── paper.pdf                   # PDF（需 LaTeX 编译器）
    │   └── state.json
    │
    └── 05_review/
        ├── review_01_methodology.md    # 审稿人1意见
        ├── review_02_clarity.md        # 审稿人2意见
        ├── 05_result.md                # ★ 阶段5产出：综合审稿意见
        ├── revision_notes.md           # 作者回应（辅助文档）
        ├── paper_revised.md            # 修订后论文（辅助文档）
        └── state.json
```

---

## 快速开始

### 1. 安装

```bash
cd AutoScholar
pip install -e .
```

### 2. 配置

```bash
cp config.yaml.example config.yaml
# 编辑 config.yaml，填写 ANTHROPIC_API_KEY
export ANTHROPIC_API_KEY="sk-ant-..."
```

### 3. 创建项目

```bash
# 方式A：命令行
as new "大语言模型长文本理解" --topic "如何提升 LLM 在长文档（>32K token）上的问答准确率？"

# 方式B：交互式菜单
as
```

### 4. （可选）准备本地 PDF

```bash
# 将相关论文 PDF 放入阶段1的 input 目录
cp your_papers/*.pdf workspace/大语言模型长文本理解/01_literature/input/
```

### 5. 运行

```bash
# 方式A：全自动运行所有阶段
as run --auto

# 方式B：逐阶段运行（推荐，每阶段可审阅）
as run --stage 1    # 文献调研
# 审阅 01_literature/analysis_report.md
as run --stage 2    # 实验设计
# 审阅 02_experiment_design/experiment_plan.md，准备数据
as run --stage 3    # 数据分析
# 审阅 03_analysis/results.md 和图表
as run --stage 4    # 论文写作
as run --stage 5    # 审稿与修订

# 方式C：交互式菜单（最友好）
as menu
```

### 6. 查看状态

```bash
as status
```

输出示例：
```
 阶段          状态           更新时间            下一步
 文献调研      ✓ completed    2026-04-10 14:23    -
 实验设计      ✓ completed    2026-04-10 14:45    -
 数据分析      ◷ waiting_user 2026-04-10 15:12    请将数据放入 03_ana...
 论文写作      ○ pending      -                   -
 审稿与修订    ○ pending      -                   -
```

---

## 关键设计决策

### 阶段隔离，文件通信

每个阶段通过明确的文件传递数据，不依赖内存或数据库。
好处：
- 任何阶段可以单独重跑（修改数据后重跑阶段3，不影响阶段1、2）
- 用户可以直接编辑任何输出文件，下一阶段会读取修改后的版本
- 完全透明，没有黑盒

### 用户始终有控制权

在关键节点等待用户确认（可配置为自动跳过）：
- 阶段1 完成后：确认文献分析报告
- 阶段2 完成后：确认实验方案 + 准备数据
- 阶段3 完成后：确认分析结论

### 断点续跑

每个阶段的 `state.json` 记录运行状态。
如果中断，下次运行会从中断处继续（不重复已完成的工作）。

### 数据由用户提供，分析由 AI 做

AutoScholar **不自己生成假数据**。
阶段3 需要用户将真实数据放入 `03_analysis/data/`。
AI 的职责是：评估数据质量、生成分析代码、解读结果。

---

## 配置说明

关键配置项（详见 `config.yaml.example`）：

| 配置 | 说明 | 默认值 |
|-----|-----|-------|
| `llm.models.writing` | 写作阶段使用的模型 | `claude-opus-4-6` |
| `experiment_design.num_proposals` | AI 提出几个实验方案 | `3` |
| `experiment_design.require_user_approval` | 是否在阶段2后等待确认 | `true` |
| `analysis.execution_timeout` | 分析代码执行超时（秒） | `300` |
| `writing.output_format` | 论文输出格式 | `both`（md+tex） |
| `review.num_reviewers` | 模拟审稿人数量 | `3` |
| `review.auto_revise` | 是否自动根据审稿意见修订 | `true` |

---

## 与 DeepScientist 的关系

AutoScholar 在设计上参考了 DeepScientist 的部分模式（一题一仓库、文件驱动状态、人机协作），
但有不同的侧重点：

| 维度 | DeepScientist | AutoScholar |
|-----|--------------|-------------|
| 核心场景 | 机器学习实验 + 代码迭代 | 学术论文写作 |
| LLM | Codex / OpenAI | Claude API |
| 用户输入 | 论文/代码库 | 研究问题 + 数据 |
| 数据分析 | 跑 ML 实验 | 分析用户提供的数据 |
| 写作 | 部分支持 | 完整论文写作闭环 |
| 界面 | Web + TUI + 多渠道 | CLI + 简单 TUI |

---

## 依赖

- Python 3.11+
- `anthropic` >= 0.40（Claude API）
- `rich` + `textual`（终端界面）
- `pymupdf`（PDF 解析）
- `matplotlib` + `plotly`（图表）
- `pandas` + `numpy` + `scipy`（数据分析）
- LaTeX 编译器（可选，用于 PDF 输出）：`xelatex` 或 `pdflatex`

---

## 许可证

Apache-2.0
