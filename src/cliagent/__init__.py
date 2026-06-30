"""cliagent — 单一 Claude Code harness 封装库 (Phase 0).

公开 API:
    from cliagent import Agent, AgentConfig, ModelSpec, PermissionSpec, MemorySpec
    from cliagent import Middleware, Decision, MwContext
    from cliagent import events
"""
from .config import AgentConfig, MemorySpec, ModelSpec, PermissionSpec
from .core.agent import Agent
from .middleware.base import Decision, Middleware, MwContext
from . import events

__all__ = [
    "Agent",
    "AgentConfig",
    "ModelSpec",
    "PermissionSpec",
    "MemorySpec",
    "Middleware",
    "Decision",
    "MwContext",
    "events",
]
