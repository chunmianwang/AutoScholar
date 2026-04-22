"""
AutoScholar 智能管家 (Agent)

类似 Claude Code / Cline 的 AI 助手，可以：
1. 理解项目结构和状态
2. 自动分析并执行任务
3. 调用 AutoScholar 功能
4. 智能建议下一步操作

启动方式：
  python -m autoscholar.agent
  as agent
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

import anthropic

from .config import load_config, AutoScholarConfig, ResolvedAPIConfig
from .state import ProjectSession, STAGE_IDS, STAGE_NAMES
from .runners.main_runner import MainRunner
from .pipeline.smart_intervention import SmartInterventionAgent

console = {
    "print": print,
}


class TaskStatus(Enum):
    """任务状态。"""
    PENDING = "pending"         # 待处理
    IN_PROGRESS = "in_progress" # 进行中
    COMPLETED = "completed"     # 已完成
    FAILED = "failed"           # 失败


@dataclass
class ProjectTask:
    """项目任务。"""
    id: str
    description: str
    status: TaskStatus = TaskStatus.PENDING
    command: str = ""           # 要执行的命令
    result: str = ""            # 执行结果
    suggestion: str = ""        # AI 建议


@dataclass
class AgentContext:
    """Agent 上下文。"""
    session: ProjectSession | None = None
    config: AutoScholarConfig | None = None
    current_task: ProjectTask | None = None
    task_history: list[ProjectTask] = field(default_factory=list)
    project_root: Path | None = None


class AutoScholarAgent:
    """
    AutoScholar 智能管家。

    能力：
    1. 理解项目结构（目录、文件、状态）
    2. 分析项目进度和建议下一步
    3. 执行 AutoScholar 命令
    4. 运行任意 shell 命令
    5. 分析代码文件
    """

    def __init__(self, config: ResolvedAPIConfig, session: ProjectSession | None = None):
        self.config = config
        self.client = anthropic.Anthropic(
            api_key=config.api_key,
            base_url=config.base_url or None,
        )
        self.model = config.model
        self.session = session
        self.context = AgentContext(session=session, config=config)
        self.smart_agent = SmartInterventionAgent(config) if config else None

        # 项目根目录
        if session:
            self.context.project_root = session.project_root

    def _ensure_project(self) -> bool:
        """确保有活动项目。"""
        if self.session:
            return True

        # 尝试从当前目录或 workspace 找到项目
        from .runners.base_runner import _resolve_session
        cfg = load_config()
        self.session = _resolve_session(None, cfg)
        if self.session:
            self.context.session = self.session
            self.context.project_root = self.session.project_root
            return True
        return False

    def analyze_project(self) -> str:
        """
        分析项目状态，返回详细报告。
        """
        if not self._ensure_project():
            return "未找到项目。请先创建项目：as new <项目名> --topic <研究问题>"

        session = self.session

        # 获取项目结构
        project_root = session.project_root

        lines = [
            f"# 项目分析: {session.name}",
            f"\n**研究问题**: {session.topic}",
            f"\n**项目目录**: {project_root}",
            f"\n## 阶段状态",
        ]

        # 各阶段详情
        for stage_id in STAGE_IDS:
            state = session.stage(stage_id)
            stage_name = STAGE_NAMES.get(stage_id, stage_id)
            status = state.status
            updated = state.updated_at[:16].replace("T", " ") if state.updated_at else "未运行"

            icon = {
                "pending": "○",
                "running": "◎",
                "completed": "✓",
                "failed": "✗",
            }.get(status, "?")

            lines.append(f"- {stage_name}: [{status}] {icon} (更新时间: {updated})")

            # 如果阶段完成，列出输出文件
            if status == "completed" and state.last_run and state.last_run.output_files:
                lines.append(f"  - 输出文件:")
                for key, path in state.last_run.output_files.items():
                    lines.append(f"    - {key}: {path}")

        lines.append("\n## 目录结构")
        lines.append(self._get_directory_tree(project_root))

        return "\n".join(lines)

    def _get_directory_tree(self, root: Path, max_depth: int = 3) -> str:
        """获取目录树。"""
        lines = []

        def walk(path: Path, prefix: str = "", depth: int = 0):
            if depth > max_depth:
                return

            try:
                items = sorted(path.iterdir(), key=lambda x: (not x.is_dir(), x.name))
            except PermissionError:
                return

            for i, item in enumerate(items):
                is_last = i == len(items) - 1
                connector = "└── " if is_last else "├── "

                if item.name.startswith("."):
                    continue  # 跳过隐藏文件

                lines.append(f"{prefix}{connector}{item.name}")

                if item.is_dir():
                    new_prefix = prefix + ("    " if is_last else "│   ")
                    walk(item, new_prefix, depth + 1)

        walk(root)
        return "\n".join(lines[:50])  # 限制输出

    def get_next_suggestions(self) -> list[str]:
        """
        智能推荐下一步操作。
        """
        if not self._ensure_project():
            return ["创建新项目: as new <项目名> --topic <研究问题>"]

        suggestions = []
        session = self.session

        # 检查各阶段状态
        completed_count = 0
        for stage_id in STAGE_IDS:
            state = session.stage(stage_id)
            if state.status == "completed":
                completed_count += 1

        # 根据当前状态建议
        if completed_count == 0:
            suggestions.append("开始文献调研: as run --stage 1")
            suggestions.append("查看帮助: as help")

        if completed_count == 1:  # 文献调研完成
            suggestions.append("设计实验方案: as run --stage 2")
            suggestions.append("查看文献综述: cat 01_literature/01_result.md")

        if completed_count == 2:  # 实验设计完成
            suggestions.append("运行数据分析: as run --stage 3")
            suggestions.append("查看实验方案: cat 02_experiment_design/02_result.md")

        if completed_count == 3:  # 数据分析完成
            suggestions.append("开始论文写作: as run --stage 4")

        if completed_count == 4:  # 写作完成
            suggestions.append("进行审稿: as run --stage 5")

        if completed_count == 5:
            suggestions.append("全部完成！🎉")
            suggestions.append("查看最终论文: cat 04_writing/04_result.md")

        return suggestions[:5]

    def execute_command(self, cmd: str, auto_approve: bool = False) -> str:
        """
        执行命令并返回结果。
        """
        cmd = cmd.strip()

        # 解析命令
        if cmd.startswith("as "):
            return self._run_as_command(cmd[3:], auto_approve)
        elif cmd.startswith("./") or cmd.startswith("/"):
            return self._run_shell_command(cmd)
        else:
            # 可能是文件路径或通用命令
            if Path(cmd).exists():
                return self._analyze_file(cmd)
            return self._run_shell_command(cmd)

    def _run_as_command(self, cmd_args: str, auto_approve: bool = False) -> str:
        """运行 as 命令。"""
        # 添加 --auto 如果需要自动执行
        if auto_approve and "--auto" not in cmd_args:
            cmd_args += " --auto"

        cmd = f"python -m autoscholar.cli {cmd_args}"

        try:
            result = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=600,
            )
            output = result.stdout or result.stderr
            return output if output else "命令执行完成"
        except subprocess.TimeoutExpired:
            return "命令执行超时"
        except Exception as e:
            return f"执行错误: {e}"

    def _run_shell_command(self, cmd: str) -> str:
        """运行 shell 命令。"""
        try:
            result = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=60,
            )
            output = result.stdout or result.stderr
            return output if output else "命令执行完成（无输出）"
        except Exception as e:
            return f"执行错误: {e}"

    def _analyze_file(self, filepath: str) -> str:
        """分析文件内容。"""
        try:
            path = Path(filepath)
            if path.is_file():
                content = path.read_text(encoding="utf-8", errors="ignore")
                lines = content.split("\n")

                # 限制长度
                if len(lines) > 100:
                    content = "\n".join(lines[:100]) + f"\n... (共 {len(lines)} 行)"

                return f"## 文件: {filepath}\n\n```\n{content}\n```"
            elif path.is_dir():
                return self._get_directory_tree(path)
        except Exception as e:
            return f"读取错误: {e}"

        return "文件不存在或无法读取"

    def answer_with_context(self, question: str) -> str:
        """
        使用 AI 分析并回答问题，结合项目上下文。
        """
        if not self._ensure_project():
            return "未找到项目。请先创建项目。"

        project_analysis = self.analyze_project()
        suggestions = self.get_next_suggestions()

        prompt = f"""你是一个学术论文写作助手和项目管家。请根据以下项目信息回答用户的问题。

## 项目分析
{project_analysis}

## 建议的下一步操作
{chr(10).join(f"- {s}" for s in suggestions)}

## 用户问题
{question}

请给出有帮助的回答。如果需要执行命令，请明确告诉用户。"""

        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=1500,
                system="你是一个智能的项目管家，擅长分析项目状态并给出建议。",
                messages=[{"role": "user", "content": prompt}],
            )

            return "".join(
                block.text for block in response.content
                if hasattr(block, "text")
            )
        except Exception as e:
            return f"分析出错: {e}"

    def chat(self, user_input: str) -> str:
        """
        智能对话入口。
        """
        user_input = user_input.strip().lower()

        # 特殊命令
        if user_input in ["status", "状态", "项目状态"]:
            return self.analyze_project()

        if user_input in ["next", "下一步", "建议"]:
            suggestions = self.get_next_suggestions()
            return "## 建议的下一步操作\n\n" + "\n".join(f"- {s}" for s in suggestions)

        if user_input in ["help", "帮助", "?"]:
            return self._get_help()

        # 如果是命令，直接执行
        if user_input.startswith("run ") or user_input.startswith("as "):
            return self.execute_command(user_input)

        # 否则使用 AI 分析
        return self.answer_with_context(user_input)

    def _get_help(self) -> str:
        """获取帮助信息。"""
        return """
## AutoScholar 智能管家

### 可用命令
- `status` / `状态` - 查看项目状态
- `next` / `下一步` - 获取操作建议
- `as run` - 运行项目
- `as run --stage N` - 运行特定阶段
- `as new` - 创建新项目

### 自然语言问题
可以直接问我：
- "现在进行到哪一步了？"
- "接下来应该做什么？"
- "帮我看看实验方案有什么问题"
- "文献综述写得好吗？"

### 执行命令
直接输入命令执行：
- `as run --auto` - 自动运行全部
- `cat 01_literature/01_result.md` - 查看文件

### 退出
输入 `exit` 或 `quit` 退出
"""


def main():
    """主入口 - 启动智能管家。"""
    from rich.console import Console
    from rich.panel import Panel
    from rich.prompt import Prompt

    console = Console()

    # 加载配置
    cfg = load_config()
    api_cfg = cfg.api_for("literature")

    if not api_cfg or not api_cfg.api_key:
        console.print("[red]请先配置 API key 在 config.yaml 中[/red]")
        sys.exit(1)

    # 尝试加载项目
    from .runners.base_runner import _resolve_session
    session = _resolve_session(None, cfg)

    # 创建 Agent
    agent = AutoScholarAgent(api_cfg, session)

    # 打印欢迎
    console.print(Panel(
        "[bold cyan]AutoScholar 智能管家[/bold cyan]\n"
        "[dim]你的学术论文写作助手[/dim]\n\n"
        "输入问题获取帮助，或输入 'help' 查看命令。\n"
        "输入 'exit' 退出。",
        border_style="cyan",
    ))

    # 显示项目状态
    if session:
        status = agent.analyze_project()
        console.print(Panel(status, title="当前项目", border_style="green"))

        suggestions = agent.get_next_suggestions()
        console.print("\n[bold]建议的下一步操作：[/bold]")
        for s in suggestions:
            console.print(f"  • {s}")
    else:
        console.print("[yellow]未找到项目。请先创建项目：as new <项目名> --topic <问题>[/yellow]")

    console.print()

    # 对话循环
    while True:
        user_input = Prompt.ask("[bold cyan]AutoScholar >[/bold cyan] ")
        if not user_input:
            continue

        if user_input.lower() in ["exit", "quit", "q", "退出"]:
            console.print("[cyan]再见！[/cyan]")
            break

        # 执行命令或对话
        response = agent.chat(user_input)
        console.print(Panel(response, border_style="blue"))


if __name__ == "__main__":
    main()