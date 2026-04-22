"""
AutoScholar Client

智能学术论文写作客户端，基于 Claude Code CLI 执行任务。
"""

from .project_manager import ProjectManager, ProjectInfo, StageState
from .plan_agent import PlanAgent, ExecutionPlan, ExecutionStep
from .execute_agent import ExecuteAgent, ExecutionResult, ExecutionStatus

__all__ = [
    "ProjectManager",
    "ProjectInfo",
    "StageState",
    "PlanAgent",
    "ExecutionPlan",
    "ExecutionStep",
    "ExecuteAgent",
    "ExecutionResult",
    "ExecutionStatus",
]