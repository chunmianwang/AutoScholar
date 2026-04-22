"""
AutoScholar Client CLI

用户交互入口，提供命令行界面来管理项目和执行各阶段任务。
使用计划审批制：每阶段执行前显示计划，用户批准后执行。

命令：
  as-client new <名称> [--topic <问题>]   创建新项目
  as-client run [--stage N]               运行阶段（带计划审批）
  as-client start                         启动交互式 Claude 会话
  as-client status                        查看项目状态
  as-client analyze [<问题>]              分析项目/回答问题
  as-client chat                          交互式聊天模式
  as-client list                          列出所有项目
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt, Confirm
from rich.table import Table

from .project_manager import ProjectManager, ProjectInfo, STAGE_NAMES, STAGE_IDS
from .plan_agent import PlanAgent
from .execute_agent import ExecuteAgent, ExecutionStatus

console = Console()


def main() -> None:
    """主入口。"""
    parser = argparse.ArgumentParser(
        prog="as-client",
        description="AutoScholar Client — 智能学术论文写作客户端",
    )
    sub = parser.add_subparsers(dest="command")

    # new - 创建新项目
    p_new = sub.add_parser("new", help="创建新研究项目")
    p_new.add_argument("name", help="项目名称")
    p_new.add_argument("--topic", default="", help="研究问题")
    p_new.add_argument("--workspace", default=None, help="工作区目录")

    # run - 运行阶段（带计划审批）
    p_run = sub.add_parser("run", help="运行阶段（带计划审批）")
    p_run.add_argument("--stage", type=int, default=None, help="阶段编号（1-5）")
    p_run.add_argument("--project", default=None, help="项目名称或路径")
    p_run.add_argument("--workspace", default=None, help="工作区目录")
    p_run.add_argument("--auto", action="store_true", help="自动批准计划")
    p_run.add_argument("--from-stage", type=int, default=1, help="起始阶段")
    p_run.add_argument("--to-stage", type=int, default=5, help="结束阶段")

    # status - 查看状态
    p_st = sub.add_parser("status", help="查看项目状态")
    p_st.add_argument("--project", default=None, help="项目名称或路径")
    p_st.add_argument("--workspace", default=None, help="工作区目录")

    # analyze - 分析项目
    p_analyze = sub.add_parser("analyze", help="分析项目状态或回答问题")
    p_analyze.add_argument("question", nargs="?", default="", help="问题（可选）")
    p_analyze.add_argument("--project", default=None, help="项目名称或路径")
    p_analyze.add_argument("--workspace", default=None, help="工作区目录")

    # chat - 交互式聊天
    p_chat = sub.add_parser("chat", help="交互式聊天模式")
    p_chat.add_argument("--project", default=None, help="项目名称或路径")
    p_chat.add_argument("--workspace", default=None, help="工作区目录")

    # list - 列出项目
    p_list = sub.add_parser("list", help="列出所有项目")
    p_list.add_argument("--workspace", default=None, help="工作区目录")

    # start - 启动交互式 Claude 会话
    p_start = sub.add_parser("start", help="启动交互式 Claude 会话执行当前阶段")
    p_start.add_argument("--stage", type=int, default=None, help="阶段编号（1-5），默认当前阶段")
    p_start.add_argument("--project", default=None, help="项目名称或路径")
    p_start.add_argument("--workspace", default=None, help="工作区目录")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        _show_welcome()
        return

    # 初始化项目管理器
    workspace = Path(args.workspace) if args.workspace else None
    pm = ProjectManager(workspace)

    # 执行命令
    try:
        if args.command == "new":
            _cmd_new(pm, args)
        elif args.command == "run":
            _cmd_run(pm, args)
        elif args.command == "status":
            _cmd_status(pm, args)
        elif args.command == "analyze":
            _cmd_analyze(pm, args)
        elif args.command == "chat":
            _cmd_chat(pm, args)
        elif args.command == "list":
            _cmd_list(pm, args)
        elif args.command == "start":
            _cmd_start(pm, args)
    except Exception as e:
        console.print(f"[red]错误: {e}[/red]")
        sys.exit(1)


def _show_welcome() -> None:
    """显示欢迎信息。"""
    console.print(Panel(
        "[bold cyan]AutoScholar Client[/bold cyan]\n"
        "[dim]智能学术论文写作客户端 — 基于 Claude Code CLI[/dim]\n\n"
        "使用 [bold]as-client --help[/bold] 查看帮助\n"
        "使用 [bold]as-client new <项目名> --topic <问题>[/bold] 创建新项目",
        border_style="cyan",
    ))


# ── 命令实现 ────────────────────────────────────────────────────────────────

def _cmd_new(pm: ProjectManager, args) -> None:
    """创建新项目。"""
    topic = args.topic
    if not topic:
        topic = Prompt.ask("[bold]请输入研究问题[/bold]")

    if not topic:
        console.print("[red]研究问题不能为空[/red]")
        return

    try:
        project = pm.create_project(args.name, topic)
        console.print(Panel(
            f"[green]✓ 项目创建成功[/green]\n\n"
            f"目录：[bold]{project.project_root}[/bold]\n"
            f"研究问题：{topic}\n\n"
            f"[dim]下一步：as-client run --project \"{args.name}\"[/dim]",
            title="AutoScholar Client",
            border_style="green",
        ))
    except ValueError as e:
        console.print(f"[red]错误: {e}[/red]")


def _cmd_run(pm: ProjectManager, args) -> None:
    """运行阶段（带计划审批）。"""
    # 加载项目
    project = _resolve_project(pm, args.project)
    if not project:
        console.print("[red]未找到项目[/red]")
        return

    # 创建 Plan Agent 和 Execute Agent
    plan_agent = PlanAgent(pm)
    exec_agent = ExecuteAgent(pm)

    # 生成计划
    console.print("[cyan]正在分析项目状态...[/cyan]")
    plan = plan_agent.generate_plan(project)

    # 显示计划
    plan_text = plan_agent.format_plan(plan)
    console.print(Panel(plan_text, title="执行计划", border_style="cyan"))

    # 等待用户审批
    if not args.auto:
        approved = Confirm.ask("\n[bold]是否批准此计划？[/bold]", default=True)
    else:
        approved = True

    if not approved:
        console.print("[yellow]计划已取消[/yellow]")
        return

    # 执行计划
    console.print("\n[cyan]开始执行...[/cyan]\n")

    # 确定要执行的阶段
    if args.stage:
        stage_ids = [STAGE_IDS[args.stage - 1]]
    else:
        # 从 from-stage 到 to-stage
        stage_ids = STAGE_IDS[args.from_stage - 1:args.to_stage]

    for stage_id in stage_ids:
        stage_name = STAGE_NAMES.get(stage_id, stage_id)
        console.print(f"\n[bold]执行阶段: {stage_name}[/bold]")

        result = exec_agent.execute_stage(
            project.project_root,
            stage_id,
            auto_approve=args.auto,
        )

        if result.status == ExecutionStatus.COMPLETED:
            console.print(f"[green]✓ {stage_name} 完成[/green]")
        elif result.status == ExecutionStatus.FAILED:
            console.print(f"[red]✗ {stage_name} 失败: {result.error}[/red]")
            break

    # 显示最终状态
    console.print("\n[bold]项目状态:[/bold]")
    _print_project_status(pm, project.project_root)


def _cmd_status(pm: ProjectManager, args) -> None:
    """查看项目状态。"""
    project = _resolve_project(pm, args.project)
    if not project:
        console.print("[red]未找到项目[/red]")
        return

    _print_project_status(pm, project.project_root)


def _print_project_status(pm: ProjectManager, project_root: Path) -> None:
    """打印项目状态表格。"""
    project = pm.open_project(path=project_root)

    table = Table(title=f"项目状态: {project.name}")
    table.add_column("阶段", style="cyan")
    table.add_column("状态", style="magenta")
    table.add_column("更新时间", style="dim")

    for stage_id in STAGE_IDS:
        state = project.stages.get(stage_id, None)
        stage_name = STAGE_NAMES.get(stage_id, stage_id)

        if state:
            status = state.status
            updated = state.updated_at[:16].replace("T", " ") if state.updated_at else "-"

            # 状态图标和颜色
            if status == "completed":
                icon = "✓"
                color = "green"
            elif status == "running":
                icon = "◎"
                color = "yellow"
            elif status == "failed":
                icon = "✗"
                color = "red"
            elif status == "waiting_user":
                icon = "◷"
                color = "cyan"
            else:
                icon = "○"
                color = "dim"

            table.add_row(stage_name, f"[{color}]{icon} {status}[/{color}]", updated)

    console.print(table)


def _cmd_analyze(pm: ProjectManager, args) -> None:
    """分析项目或回答问题。"""
    project = _resolve_project(pm, args.project)
    if not project:
        console.print("[red]未找到项目[/red]")
        return

    plan_agent = PlanAgent(pm)

    if args.question:
        # 回答具体问题
        console.print("[cyan]正在分析...[/cyan]")
        answer = plan_agent.call_claude_for_analysis(project, args.question)
        console.print(Panel(answer, title=f"问题: {args.question}", border_style="green"))
    else:
        # 显示项目分析
        analysis = plan_agent.analyze_project(project)
        console.print(Panel(analysis, title="项目分析", border_style="green"))


def _cmd_chat(pm: ProjectManager, args) -> None:
    """交互式聊天模式。"""
    project = _resolve_project(pm, args.project)
    if not project:
        console.print("[red]未找到项目[/red]")
        console.print("[dim]使用 as-client chat --project <项目名> 指定项目[/dim]")
        return

    plan_agent = PlanAgent(pm)

    console.print(Panel(
        "[bold cyan]AutoScholar Client 聊天模式[/bold cyan]\n"
        "[dim]输入问题获取帮助，或输入 'exit' 退出。[/dim]\n\n"
        "可用命令:\n"
        "  status - 查看项目状态\n"
        "  next   - 获取下一步建议\n"
        "  help   - 显示帮助",
        border_style="cyan",
    ))

    console.print()
    analysis = plan_agent.analyze_project(project)
    console.print(Panel(analysis, title="当前项目", border_style="green"))

    # 聊天循环
    while True:
        user_input = Prompt.ask("\n[bold cyan]>[/bold cyan] ")
        if not user_input:
            continue

        if user_input.lower() in ["exit", "quit", "q", "退出"]:
            console.print("[cyan]再见！[/cyan]")
            break

        # 处理特殊命令
        if user_input.lower() in ["status", "状态"]:
            _print_project_status(pm, project.project_root)
        elif user_input.lower() in ["next", "下一步", "建议"]:
            plan = plan_agent.generate_plan(project)
            plan_text = plan_agent.format_plan(plan)
            console.print(Panel(plan_text, title="执行计划", border_style="cyan"))
        elif user_input.lower() in ["help", "帮助", "?"]:
            console.print(Panel(
                "可用命令:\n"
                "  status - 查看项目状态\n"
                "  next   - 获取下一步建议\n"
                "  help   - 显示帮助\n"
                "  exit   - 退出",
                border_style="dim",
            ))
        else:
            # 调用 Claude 分析
            console.print("[cyan]正在分析...[/cyan]")
            answer = plan_agent.call_claude_for_analysis(project, user_input)
            console.print(Panel(answer, border_style="blue"))


def _cmd_list(pm: ProjectManager, args) -> None:
    """列出所有项目。"""
    projects = pm.list_projects()

    if not projects:
        console.print("[dim]暂无项目。使用 as-client new 创建新项目。[/dim]")
        return

    table = Table(title="项目列表")
    table.add_column("名称", style="cyan")
    table.add_column("研究问题", style="white")
    table.add_column("创建时间", style="dim")

    for p in projects:
        topic = p.topic[:50] + "..." if len(p.topic) > 50 else p.topic
        created = p.created_at[:10] if p.created_at else "-"
        table.add_row(p.name, topic, created)

    console.print(table)


def _cmd_start(pm: ProjectManager, args) -> None:
    """启动交互式 Claude 会话。"""
    # 加载项目
    project = _resolve_project(pm, args.project)
    if not project:
        console.print("[red]未找到项目[/red]")
        return

    # 确定要启动的阶段
    if args.stage:
        stage_id = STAGE_IDS[args.stage - 1]
    else:
        # 使用当前待执行的阶段
        stage_id = pm.get_next_stage(project.project_root)
        if not stage_id:
            console.print("[green]所有阶段已完成！[/green]")
            return

    stage_name = STAGE_NAMES.get(stage_id, stage_id)

    console.print(Panel(
        f"[bold cyan]启动交互式 Claude 会话[/bold cyan]\n\n"
        f"项目: {project.name}\n"
        f"阶段: {stage_name}\n\n"
        f"[dim]Claude 将在此阶段与您交互执行任务。\n"
        f"完成后输入 'exit' 或等待会话结束。[/dim]",
        border_style="cyan",
    ))

    # 确认启动
    if not Confirm.ask("\n[bold]确认启动 Claude 会话？[/bold]", default=True):
        console.print("[yellow]已取消[/yellow]")
        return

    # 创建执行 Agent 并启动交互式会话
    exec_agent = ExecuteAgent(pm)
    result = exec_agent.execute_stage_interactive(
        project.project_root,
        stage_id,
    )

    if result.status == ExecutionStatus.COMPLETED:
        console.print(f"\n[green]✓ {stage_name} 阶段完成[/green]")
    else:
        console.print(f"\n[red]✗ {stage_name} 阶段失败: {result.error}[/red]")

    # 显示更新后的状态
    console.print("\n[bold]项目状态:[/bold]")
    _print_project_status(pm, project.project_root)


def _resolve_project(pm: ProjectManager, project_arg: str | None) -> ProjectInfo | None:
    """解析项目参数。"""
    if project_arg:
        # 可能是名称或路径
        path = Path(project_arg)
        if path.exists():
            return pm.open_project(path=path)
        else:
            return pm.open_project(name=project_arg)

    # 尝试从当前目录
    if (Path.cwd() / "project.yaml").exists():
        try:
            return pm.open_project(path=Path.cwd())
        except Exception:
            pass

    # 使用最新的项目
    projects = pm.list_projects()
    if projects:
        return projects[0]

    return None


if __name__ == "__main__":
    main()