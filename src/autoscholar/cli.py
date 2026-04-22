"""
AutoScholar CLI — 瘦入口

只负责：
  1. 参数解析
  2. 创建/定位项目（ProjectSession）
  3. 委托给 MainRunner 或各阶段 Runner

所有执行逻辑在 runners/ 中，cli.py 不包含任何阶段业务逻辑。

命令：
  as new <名称> [--topic <问题>]   创建新项目
  as run [--stage N]               运行阶段（不填则全流程）
  as run --from-stage 2 --to 4     运行阶段2到4
  as status                        查看状态
  as menu                          交互式 TUI 菜单
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt, Confirm

from .config import load_config, AutoScholarConfig
from .shared import ensure_dir
from .state import ProjectSession, STAGE_IDS, STAGE_NAMES
from .runners.base_runner import _resolve_session
from .runners.main_runner import MainRunner, STAGE_RUNNER_MAP
from .pipeline.smart_intervention import InteractiveChatAgent

console = Console()


# ── 主入口 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="as",
        description="AutoScholar — 自动学术论文科研系统",
    )
    sub = parser.add_subparsers(dest="command")

    # new
    p_new = sub.add_parser("new", help="创建新研究项目")
    p_new.add_argument("name", help="项目名称")
    p_new.add_argument("--topic",  default="", help="研究问题")
    p_new.add_argument("--config", default=None)

    # run
    p_run = sub.add_parser("run", help="运行阶段")
    p_run.add_argument("--stage",      type=int, default=None, help="阶段编号（1-5）")
    p_run.add_argument("--from-stage", type=int, default=1,    help="起始阶段（默认1）")
    p_run.add_argument("--to-stage",   type=int, default=5,    help="结束阶段（默认5）")
    p_run.add_argument("--project",    default=None)
    p_run.add_argument("--config",     default=None)
    p_run.add_argument("--no-stream",  action="store_true")
    p_run.add_argument("--auto",       action="store_true", help="全自动，跳过用户确认")
    p_run.add_argument("--no-skip",    action="store_true", help="不跳过已完成阶段")
    p_run.add_argument("--smart",      action="store_true", default=True, help="启用智能干预（默认开启）")
    p_run.add_argument("--no-smart",   action="store_true", help="禁用智能干预")

    # interact - 交互式聊天模式
    p_interact = sub.add_parser("interact", help="交互式聊天模式（类似 Claude CLI）")
    p_interact.add_argument("--project", default=None)
    p_interact.add_argument("--config",  default=None)

    # ask - 快速提问
    p_ask = sub.add_parser("ask", help="快速提问（分析项目状态）")
    p_ask.add_argument("question", help="问题内容")
    p_ask.add_argument("--project", default=None)
    p_ask.add_argument("--config",  default=None)

    # agent - 智能管家模式
    p_agent = sub.add_parser("agent", help="智能管家模式（类似 Claude CLI）")
    p_agent.add_argument("--project", default=None)
    p_agent.add_argument("--config",  default=None)

    # status
    p_st = sub.add_parser("status", help="查看项目状态")
    p_st.add_argument("--project", default=None)

    # menu
    sub.add_parser("menu", help="交互式 TUI 菜单")

    args = parser.parse_args()

    if args.command is None or args.command == "menu":
        _interactive_menu()
    elif args.command == "new":
        _cmd_new(args)
    elif args.command == "run":
        _cmd_run(args)
    elif args.command == "status":
        _cmd_status(args)
    elif args.command == "interact":
        _cmd_interact(args)
    elif args.command == "ask":
        _cmd_ask(args)
    elif args.command == "agent":
        _cmd_agent(args)
    else:
        parser.print_help()


# ── 子命令实现 ────────────────────────────────────────────────────────────────

def _cmd_new(args) -> None:
    cfg = load_config(Path(args.config) if args.config else None)
    topic = args.topic or Prompt.ask("[bold]请输入研究问题[/bold]")
    base_dir = ensure_dir(Path(cfg.workspace.base_dir))
    session = ProjectSession.create(base_dir, args.name, topic, git_enabled=cfg.workspace.git_enabled)
    console.print(Panel(
        f"[green]✓ 项目创建成功[/green]\n\n"
        f"目录：[bold]{session.project_root}[/bold]\n"
        f"研究问题：{topic}\n\n"
        f"[dim]可选：将 PDF 放入 01_literature/input/\n"
        f"然后运行 [bold]as run[/bold] 开始自动科研流程[/dim]",
        title="AutoScholar",
        border_style="green",
    ))


def _cmd_run(args) -> None:
    cfg = load_config(Path(args.config) if args.config else None)
    session = _resolve_session(args.project, cfg)
    if session is None:
        sys.exit(1)

    runner = MainRunner(cfg, session)
    stream = not args.no_stream
    skip   = not args.no_skip

    if args.stage is not None:
        ok = runner.run_stage(args.stage, stream=stream, auto_mode=args.auto)
    else:
        ok = runner.run_range(
            from_stage=args.from_stage,
            to_stage=args.to_stage,
            stream=stream,
            auto_mode=args.auto,
            skip_completed=skip,
        )
    sys.exit(0 if ok else 1)


def _cmd_status(args) -> None:
    cfg = load_config()
    session = _resolve_session(args.project, cfg)
    if session is None:
        sys.exit(1)
    MainRunner(cfg, session).print_status()


def _cmd_interact(args) -> None:
    """交互式聊天模式 - 类似 Claude CLI。"""
    from .config import ResolvedAPIConfig

    cfg = load_config(Path(args.config) if args.config else None)
    session = _resolve_session(args.project, cfg)
    if session is None:
        console.print("[red]未找到项目。请先创建项目或指定 --project[/red]")
        sys.exit(1)

    # 获取 API 配置
    api_cfg = cfg.api_for("literature")
    if not api_cfg or not api_cfg.api_key:
        console.print("[red]未配置 API key，请在 config.yaml 中配置[/red]")
        sys.exit(1)

    # 创建交互式聊天 Agent
    chat_agent = InteractiveChatAgent(api_cfg)

    console.print(Panel(
        "[bold cyan]AutoScholar 交互模式[/bold cyan]\n"
        "[dim]输入问题获取帮助，或输入 'help' 查看命令。输入 'exit' 退出。[/dim]",
        border_style="cyan",
    ))

    # 显示项目状态
    from .pipeline.smart_intervention import SmartInterventionAgent
    smart_agent = SmartInterventionAgent(api_cfg)
    status = smart_agent.analyze_project_status(session)
    console.print(Panel(status, title="当前项目状态", border_style="green"))
    console.print()

    # 聊天循环
    while True:
        user_input = Prompt.ask("[bold cyan]>[/bold cyan] ")
        if not user_input:
            continue

        if user_input.lower() in ["exit", "quit", "q", "退出"]:
            console.print("[cyan]再见！[/cyan]")
            break

        response = chat_agent.chat(user_input, session)
        console.print(Panel(response, border_style="blue"))


def _cmd_ask(args) -> None:
    """快速提问 - 分析项目状态。"""
    from .pipeline.smart_intervention import SmartInterventionAgent

    cfg = load_config(Path(args.config) if args.config else None)
    session = _resolve_session(args.project, cfg)
    if session is None:
        console.print("[red]未找到项目。请先创建项目或指定 --project[/red]")
        sys.exit(1)

    # 获取 API 配置
    api_cfg = cfg.api_for("literature")
    if not api_cfg or not api_cfg.api_key:
        console.print("[red]未配置 API key，请在 config.yaml 中配置[/red]")
        sys.exit(1)

    smart_agent = SmartInterventionAgent(api_cfg)
    response = smart_agent.answer_question(args.question, session)
    console.print(Panel(response, title=f"问题: {args.question}", border_style="green"))


def _cmd_agent(args) -> None:
    """启动智能管家模式。"""
    from .agent import main as agent_main
    agent_main()


# ── 交互式 TUI 菜单 ───────────────────────────────────────────────────────────

def _interactive_menu() -> None:
    cfg = load_config()

    while True:
        console.clear()
        console.print(Panel(
            "[bold cyan]AutoScholar[/bold cyan] — 自动学术论文科研系统\n"
            "[dim]基于 Claude API 的五阶段学术写作流水线[/dim]",
            border_style="cyan",
        ))

        current_session = _find_current_session(cfg)

        choices: list[tuple[str, str]] = []
        if current_session:
            runner = MainRunner(cfg, current_session)
            runner.print_status()
            choices += [
                ("run_all",   "一键运行全部阶段（自动模式）"),
                ("run_stage", "单独运行某个阶段"),
                ("open",      "切换/打开其他项目"),
            ]
        else:
            choices += [
                ("new",  "新建研究项目"),
                ("open", "打开已有项目"),
            ]
        choices.append(("quit", "退出"))

        console.print()
        for i, (key, label) in enumerate(choices, 1):
            console.print(f"  [bold]{i}[/bold]. {label}")

        choice = Prompt.ask("\n请选择", default="1")
        try:
            action = choices[int(choice) - 1][0]
        except (ValueError, IndexError):
            continue

        if action == "quit":
            break
        elif action == "new":
            _menu_new(cfg)
        elif action == "open":
            current_session = _menu_open(cfg)
        elif action == "run_all" and current_session:
            runner = MainRunner(cfg, current_session)
            runner.run_all(stream=True, auto_mode=True)
            Prompt.ask("\n[dim]按 Enter 返回菜单[/dim]")
        elif action == "run_stage" and current_session:
            _menu_run_stage(cfg, current_session)


def _menu_new(cfg: AutoScholarConfig) -> ProjectSession | None:
    name  = Prompt.ask("项目名称")
    topic = Prompt.ask("研究问题")
    if not name or not topic:
        console.print("[red]项目名和研究问题不能为空[/red]")
        return None
    base_dir = ensure_dir(Path(cfg.workspace.base_dir))
    session = ProjectSession.create(base_dir, name, topic, git_enabled=cfg.workspace.git_enabled)
    console.print(f"[green]✓ 项目创建成功：{session.project_root}[/green]")
    return session


def _menu_open(cfg: AutoScholarConfig) -> ProjectSession | None:
    base = Path(cfg.workspace.base_dir)
    if not base.exists():
        console.print("[red]workspace 目录不存在[/red]")
        return None
    projects = [d for d in base.iterdir() if (d / "project.yaml").exists()]
    if not projects:
        console.print("[dim]暂无已有项目[/dim]")
        return None
    for i, p in enumerate(projects, 1):
        console.print(f"  {i}. {p.name}")
    try:
        idx = int(Prompt.ask("选择", default="1")) - 1
        return ProjectSession.open(projects[idx])
    except Exception as e:
        console.print(f"[red]{e}[/red]")
        return None


def _menu_run_stage(cfg: AutoScholarConfig, session: ProjectSession) -> None:
    STATUS_ICONS = {"pending": "○", "running": "◎", "waiting_user": "◷", "completed": "✓", "failed": "✗"}
    STATUS_COLORS = {"pending": "dim", "running": "yellow", "waiting_user": "cyan", "completed": "green", "failed": "red"}

    console.print("\n选择要运行的阶段：")
    for num, runner_cls in STAGE_RUNNER_MAP.items():
        state = session.stage(runner_cls.stage_id)
        icon  = STATUS_ICONS.get(state.status, "?")
        color = STATUS_COLORS.get(state.status, "white")
        console.print(f"  [bold]{num}[/bold]. [{color}]{icon}[/{color}] {runner_cls.stage_name}")

    stage_num = int(Prompt.ask("阶段编号（1-5）", default="1"))
    runner = MainRunner(cfg, session)
    runner.run_stage(stage_num, stream=True, auto_mode=False)
    Prompt.ask("\n[dim]按 Enter 返回菜单[/dim]")


def _find_current_session(cfg: AutoScholarConfig) -> ProjectSession | None:
    if (Path(".") / "project.yaml").exists():
        try:
            return ProjectSession.open(Path("."))
        except Exception:
            pass
    base = Path(cfg.workspace.base_dir)
    if base.exists():
        projects = sorted(
            [d for d in base.iterdir() if (d / "project.yaml").exists()],
            key=lambda d: d.stat().st_mtime,
            reverse=True,
        )
        if projects:
            try:
                return ProjectSession.open(projects[0])
            except Exception:
                pass
    return None


if __name__ == "__main__":
    main()
