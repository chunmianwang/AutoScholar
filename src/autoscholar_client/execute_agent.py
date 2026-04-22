"""
AutoScholar Client - Execute Agent

负责调用 Claude Code CLI 执行任务，监控执行过程。
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable

from .project_manager import (
    ProjectManager,
    STAGE_IDS,
    STAGE_NAMES,
)


class ExecutionStatus(Enum):
    """执行状态。"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class ExecutionResult:
    """执行结果。"""
    status: ExecutionStatus
    stage_id: str
    output: str = ""
    error: str = ""
    duration: float = 0
    tokens_used: int = 0


@dataclass
class ExecutionContext:
    """执行上下文。"""
    project_root: Path
    stage_id: str
    working_dir: Path | None = None
    env: dict[str, str] = field(default_factory=dict)
    callbacks: list[Callable[[str], None]] = field(default_factory=list)


class ExecuteAgent:
    """
    执行 Agent。

    职责：
    1. 调用 Claude Code CLI 执行任务
    2. 监控执行过程
    3. 处理输出和错误
    4. 更新项目状态
    """

    def __init__(self, project_manager: ProjectManager):
        self.project_manager = project_manager

    def execute_stage(
        self,
        project_root: Path,
        stage_id: str,
        auto_approve: bool = False,
        on_output: Callable[[str], None] | None = None,
    ) -> ExecutionResult:
        """
        执行指定阶段。

        Args:
            project_root: 项目根目录
            stage_id: 阶段ID
            auto_approve: 是否自动批准
            on_output: 输出回调函数

        Returns:
            ExecutionResult 对象
        """
        start_time = time.time()

        # 更新状态为 running
        self.project_manager.update_stage_status(
            project_root,
            stage_id,
            "running",
            f"开始执行 {STAGE_NAMES.get(stage_id, stage_id)}",
        )

        # 检查 Claude CLI 是否可用
        if not self._check_claude_available():
            return ExecutionResult(
                status=ExecutionStatus.FAILED,
                stage_id=stage_id,
                error="Claude Code CLI 不可用，请确保已安装",
                duration=time.time() - start_time,
            )

        # 构建执行上下文
        context = ExecutionContext(
            project_root=project_root,
            stage_id=stage_id,
            working_dir=project_root,
            callbacks=[on_output] if on_output else [],
        )

        # 执行
        try:
            result = self._execute_with_claude(context, auto_approve)
            result.duration = time.time() - start_time
            return result
        except Exception as e:
            return ExecutionResult(
                status=ExecutionStatus.FAILED,
                stage_id=stage_id,
                error=str(e),
                duration=time.time() - start_time,
            )

    def execute_stage_interactive(
        self,
        project_root: Path,
        stage_id: str,
    ) -> ExecutionResult:
        """
        启动交互式 Claude Code 终端会话。

        用户可以直接与 Claude 对话，Claude 会根据项目上下文执行任务。

        Args:
            project_root: 项目根目录
            stage_id: 阶段ID

        Returns:
            ExecutionResult 对象
        """
        stage_name = STAGE_NAMES.get(stage_id, stage_id)

        # 更新状态为 running
        self.project_manager.update_stage_status(
            project_root,
            stage_id,
            "running",
            f"启动交互式 Claude 会话: {stage_name}",
        )

        # 构建初始提示词
        prompts_dir = Path(__file__).parent.parent.parent / "prompts"
        system_prompt = self._build_system_prompt(stage_id, prompts_dir)
        user_prompt = self._build_user_prompt(
            ExecutionContext(project_root=project_root, stage_id=stage_id),
            stage_id
        )

        # 启动交互式 Claude 会话（不等待完成）
        self._launch_interactive_claude(
            project_root=project_root,
            system_prompt=system_prompt,
            initial_prompt=user_prompt,
        )

        # 注意：这里不自动更新为 completed
        # 因为用户可能还在 tmux 中与 Claude 交互
        # 用户需要手动运行命令来标记完成，或者下次启动时检测

        return ExecutionResult(
            status=ExecutionStatus.COMPLETED,
            stage_id=stage_id,
            output="tmux 会话已启动，请在 tmux 窗口中与 Claude 交互",
        )

    def _launch_interactive_claude(
        self,
        project_root: Path,
        system_prompt: str,
        initial_prompt: str,
    ) -> None:
        """
        启动交互式 Claude Code 会话（不阻塞）。

        Args:
            project_root: 项目根目录
            system_prompt: 系统提示词
            initial_prompt: 初始用户提示词
        """
        # 构建完整的初始消息
        full_prompt = f"""{system_prompt}

---

## 初始任务

{initial_prompt}

请先分析项目状态，然后开始执行当前阶段的任务。在执行过程中，随时可以与用户确认细节。

完成后请汇报：
- 产出了哪些文件
- 主要结论
- 下一步建议"""

        try:
            print("\n" + "=" * 60)
            print("启动交互式 Claude 会话...")
            print("项目目录:", project_root)
            print("=" * 60 + "\n")

            # 使用 tmux 启动 Claude 会话
            success = self._launch_with_tmux(project_root, full_prompt)

            if not success:
                print("\n" + "=" * 60)
                print("无法自动启动 tmux 会话")
                print("=" * 60)
                print("""
请按以下步骤操作：

1. 启动 tmux:
   tmux new -s autoscholar

2. 在 tmux 窗口中运行:
   cd {project_dir}
   claude

3. Claude 启动后，输入以下任务：
{full_prompt[:500]}...

4. 完成任务后，输入 'exit' 退出
5. 回到原终端运行: as-client status 查看状态
""".format(project_dir=project_root, full_prompt=full_prompt))

        except KeyboardInterrupt:
            print("\n用户中断会话")
        except Exception as e:
            print(f"执行错误: {e}")

    def _launch_with_tmux(self, project_root: Path, full_prompt: str) -> bool:
        """使用 tmux 启动 Claude 会话，并等待完成。"""
        import shutil

        # 检查 tmux 是否可用
        if not shutil.which("tmux"):
            print("tmux 不可用")
            return False

        try:
            # 获取阶段信息
            stage_id = "literature"
            stage_info = {
                "literature": ("01_literature", "文献调研"),
                "experiment_design": ("02_experiment_design", "实验设计"),
                "analysis": ("03_analysis", "数据分析"),
                "writing": ("04_writing", "论文写作"),
                "review": ("05_review", "审稿与修订"),
            }
            stage_dir, stage_name = stage_info.get(stage_id, stage_info["literature"])

            # 检查当前是否在 tmux 中
            in_tmux = os.environ.get("TMUX", "") != ""

            # 创建锁文件用于同步
            lock_file = project_root / ".claude_session.lock"
            # 删除旧锁文件
            if lock_file.exists():
                lock_file.unlink()

            # 创建启动脚本，会在退出时删除锁文件
            startup_script = project_root / ".claude_session.sh"
            startup_script.write_text(f'''#!/bin/bash
cd "{project_root}/{stage_dir}"
echo "========================================"
echo "AutoScholar - {stage_name}"
echo "项目目录: {project_root}"
echo "========================================"
echo ""
echo "初始任务提示:"
echo "{full_prompt[:800]}"
echo ""
echo "开始与 Claude 交互..."
echo "========================================"
echo ""

# 启动 claude
claude

# Claude 退出后，删除锁文件表示完成
rm -f "{lock_file}"
echo "Claude 会话已结束"
''')
            startup_script.chmod(0o755)

            if in_tmux:
                # 在当前 tmux session 中创建新窗口（分离模式）
                window_name = f"stage-{stage_dir}"

                # 创建新窗口并执行脚本
                subprocess.run(
                    ["tmux", "new-window", "-d", "-n", window_name,
                     "-c", str(project_root / stage_dir),
                     f"bash {startup_script}"],
                    check=False,
                )

                print("\n" + "=" * 60)
                print(f"✓ 已在 tmux 新窗口启动 Claude: {window_name}")
                print(f"  工作目录: {project_root / stage_dir}")
                print("=" * 60)
                print(f"""
👇 切换到 Claude 窗口操作:
   Ctrl+b 然后按 n (切换到下一个窗口)
   或 Ctrl+b 然后按 {window_name[0]} 快速跳转

👇 窗口内操作:
   - Claude 会自动加载，描述你的任务
   - 完成任务后输入 'exit' 退出

👇 等待完成:
   - 退出后此终端会自动继续
   - 或按 Ctrl+C 取消等待
""")

                # 等待锁文件被删除（即用户退出 claude）
                print("等待 Claude 会话结束...")
                import time
                while lock_file.exists():
                    time.sleep(1)

                print("\n✓ Claude 会话已结束")
                return True

            else:
                # 不在 tmux 中，给出详细说明
                print("""
============================================================
当前不在 tmux 环境中
============================================================

【推荐方式】请按以下步骤操作：

1. 在另一个终端启动 tmux:
   tmux new -s autoscholar

2. 在 tmux 窗口中运行:
   cd {project_dir}/{stage_dir}
   bash {script}

3. 与 Claude 交互完成任务

4. 退出 Claude 后，运行:
   as-client status --project "测试项目"
""".format(
                    project_dir=project_root,
                    stage_dir=stage_dir,
                    script=startup_script
                ))
                return True

        except Exception as e:
            print(f"tmux 启动失败: {e}")
            return False

    def _execute_with_claude(
        self,
        context: ExecutionContext,
        auto_approve: bool,
    ) -> ExecutionResult:
        """
        使用 Claude Code CLI 执行任务。

        Args:
            context: 执行上下文
            auto_approve: 是否自动批准

        Returns:
            ExecutionResult 对象
        """
        stage_id = context.stage_id
        stage_name = STAGE_NAMES.get(stage_id, stage_id)

        # 构建 prompts 路径
        prompts_dir = Path(__file__).parent.parent.parent / "prompts"

        # 构建系统提示词
        system_prompt = self._build_system_prompt(stage_id, prompts_dir)

        # 构建用户提示词
        user_prompt = self._build_user_prompt(context, stage_id)

        # 更新状态文件中的 next_action
        self.project_manager.update_stage_status(
            context.project_root,
            stage_id,
            "running",
            f"正在调用 Claude 执行 {stage_name}...",
        )

        # 调用 Claude CLI
        output = self._run_claude(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            project_root=context.project_root,
            callbacks=context.callbacks,
        )

        # 判断执行结果
        if "error" in output.lower() or "失败" in output or "failed" in output.lower():
            status = ExecutionStatus.FAILED
            self.project_manager.update_stage_status(
                context.project_root,
                stage_id,
                "failed",
                output[:200],
            )
        else:
            status = ExecutionStatus.COMPLETED
            self.project_manager.update_stage_status(
                context.project_root,
                stage_id,
                "completed",
                f"{stage_name} 完成",
            )

        return ExecutionResult(
            status=status,
            stage_id=stage_id,
            output=output,
            duration=0,
        )

    def _build_system_prompt(self, stage_id: str, prompts_dir: Path) -> str:
        """构建系统提示词。"""
        # 读取对应阶段的 prompt
        prompt_map = {
            "literature": "stage01_literature.md",
            "experiment_design": "stage02_experiment_design.md",
            "analysis": "stage03_analysis.md",
            "writing": "stage04_writing.md",
            "review": "stage05_review.md",
        }

        prompt_file = prompts_dir / prompt_map.get(stage_id, "stage01_literature.md")

        if prompt_file.exists():
            return prompt_file.read_text(encoding="utf-8")

        # 默认提示词
        return f"""你是一个学术论文写作助手，负责执行 AutoScholar 的 {STAGE_NAMES.get(stage_id, stage_id)} 阶段。

请根据项目目录中的现有文件和分析结果，完成该阶段的任务。

记住：
1. 每个阶段的产出文件必须保存到项目目录中
2. 完成后更新 state.json 状态文件
3. 如果需要用户确认，等待用户输入后再继续"""

    def _build_user_prompt(self, context: ExecutionContext, stage_id: str) -> str:
        """构建用户提示词。"""
        project_root = context.project_root

        # 读取项目信息
        import yaml
        project_yaml = {}
        if (project_root / "project.yaml").exists():
            with open(project_root / "project.yaml", encoding="utf-8") as f:
                project_yaml = yaml.safe_load(f) or {}

        project_name = project_yaml.get("name", "未命名项目")
        topic = project_yaml.get("topic", "")

        # 读取上一阶段的输出（如果有）
        prev_outputs = self._get_previous_outputs(project_root, stage_id)

        prompt = f"""## 项目信息
- 项目名称: {project_name}
- 研究问题: {topic}
- 项目目录: {project_root}

## 当前阶段
{STAGE_NAMES.get(stage_id, stage_id)} (阶段 {STAGE_IDS.index(stage_id) + 1})

## 上一阶段产出
{prev_outputs}

## 任务
请执行当前阶段的任务。

步骤：
1. 分析上一阶段的产出
2. 执行该阶段的核心任务
3. 将产出保存到对应目录
4. 更新 state.json 状态文件

完成后请汇报：
- 产出了哪些文件
- 遇到了什么问题
- 下一步建议做什么"""

        return prompt

    def _get_previous_outputs(self, project_root: Path, stage_id: str) -> str:
        """获取上一阶段的输出。"""
        stage_index = STAGE_IDS.index(stage_id)
        if stage_index == 0:
            return "这是第一个阶段，无上一阶段产出"

        # 获取上一阶段
        prev_stage_id = STAGE_IDS[stage_index - 1]
        prev_stage_dir = project_root / prev_stage_id

        # 读取上一阶段的 result 文件
        result_file = prev_stage_dir / f"0{stage_index}_result.md"
        if result_file.exists():
            content = result_file.read_text(encoding="utf-8", errors="ignore")
            # 限制长度
            lines = content.split("\n")
            if len(lines) > 50:
                content = "\n".join(lines[:50]) + "\n...(省略)"
            return content

        return f"上一阶段 ({STAGE_NAMES.get(prev_stage_id, prev_stage_id)}) 产出未找到"

    def _run_claude(
        self,
        system_prompt: str,
        user_prompt: str,
        project_root: Path,
        callbacks: list[Callable[[str], None]],
    ) -> str:
        """
        运行 Claude Code CLI。

        Args:
            system_prompt: 系统提示词
            user_prompt: 用户提示词
            project_root: 项目根目录
            callbacks: 输出回调

        Returns:
            执行输出
        """
        # 使用 --print 模式获取输出
        cmd = ["claude", "--print", "-p", user_prompt]

        try:
            # 设置环境变量
            env = os.environ.copy()
            env["CLAUDE_PROJECT_DIR"] = str(project_root)

            # 运行命令
            process = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=project_root,
                env=env,
            )

            # 发送系统提示词（通过 stdin）
            # Claude Code CLI 使用不同的接口，这里我们用一种简化的方式
            full_prompt = f"{system_prompt}\n\n---\n\n{user_prompt}"

            stdout, stderr = process.communicate(
                input=full_prompt,
                timeout=600,
            )

            output = stdout or stderr

            # 调用回调
            for cb in callbacks:
                cb(output)

            return output

        except subprocess.TimeoutExpired:
            process.kill()
            return "执行超时 (10分钟)"
        except FileNotFoundError:
            return "错误: 未找到 Claude CLI，请确保已安装并配置在 PATH 中"
        except Exception as e:
            return f"执行错误: {e}"

    def _check_claude_available(self) -> bool:
        """检查 Claude CLI 是否可用。"""
        try:
            result = subprocess.run(
                ["claude", "--version"],
                capture_output=True,
                timeout=5,
            )
            return result.returncode == 0
        except Exception:
            return False

    def execute_with_plan_approval(
        self,
        project_root: Path,
        plan_steps: list[str],
        on_output: Callable[[str], None] | None = None,
    ) -> list[ExecutionResult]:
        """
        按计划步骤执行多个阶段（带审批）。

        Args:
            project_root: 项目根目录
            plan_steps: 计划步骤列表
            on_output: 输出回调

        Returns:
            ExecutionResult 列表
        """
        results = []

        for step in plan_steps:
            # 解析步骤获取 stage_id
            stage_id = self._parse_stage_from_step(step)

            if stage_id and stage_id in STAGE_IDS:
                result = self.execute_stage(
                    project_root,
                    stage_id,
                    on_output=on_output,
                )
                results.append(result)

                # 如果失败，停止执行
                if result.status == ExecutionStatus.FAILED:
                    break
            else:
                results.append(ExecutionResult(
                    status=ExecutionStatus.FAILED,
                    stage_id="unknown",
                    error=f"无法解析步骤: {step}",
                ))

        return results

    def _parse_stage_from_step(self, step: str) -> str | None:
        """从步骤描述中解析 stage_id。"""
        step_lower = step.lower()

        if "文献" in step_lower or "literature" in step_lower:
            return "literature"
        elif "实验" in step_lower or "experiment" in step_lower:
            return "experiment_design"
        elif "分析" in step_lower or "analysis" in step_lower:
            return "analysis"
        elif "写作" in step_lower or "writing" in step_lower:
            return "writing"
        elif "审稿" in step_lower or "review" in step_lower:
            return "review"

        return None