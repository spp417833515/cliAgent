"""Agent 配置 (纯数据, 可序列化)。

Phase 0 只覆盖单后端 (Anthropic / reclaude 直驱)。ModelSpec 预留了 backend
字段给 Phase 1 的多模型路由, 现在 default="anthropic" 即可。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass
class ModelSpec:
    """模型在 init 时选定。Phase 0 仅 backend='anthropic'。"""

    model: str | None = None              # None → 用 CLI 默认模型
    backend: Literal["anthropic", "proxy"] = "anthropic"
    cli_path: str | None = None           # 覆盖二进制路径 (默认解析到 reclaude)
    cli_names: tuple[str, ...] = ("reclaude", "rec")  # 选哪族二进制; proxy 显式传 ("claude",)
    # 以下为 Phase 1 (proxy) 预留, 现在不使用:
    base_url: str | None = None
    auth_token: str | None = None
    api_key: str | None = None


@dataclass
class PermissionSpec:
    allowed_tools: list[str] = field(default_factory=list)
    disallowed_tools: list[str] = field(default_factory=list)
    # None → 用 CLI 默认; 可选 default/acceptEdits/plan/bypassPermissions/dontAsk/auto
    permission_mode: str | None = None


@dataclass
class MemorySpec:
    """CLAUDE.md / 设置加载。

    SDK 0.2.87 语义 (已对源码核实, types.py:1807):
      - setting_sources=None → 加载全部来源 user/project/local (= CLI 默认, 含 CLAUDE.md)
      - setting_sources=[]   → 关闭所有 filesystem 设置 (隔离模式)
      - 必须包含 "project" 才会加载 CLAUDE.md
    """

    claude_md_dir: str | Path | None = None        # 作为 cwd, 项目 CLAUDE.md 从此加载
    setting_sources: list[str] | None = None       # None=全部; []=隔离; ["project"]=仅项目
    extra_dirs: list[str | Path] = field(default_factory=list)  # → add_dirs


@dataclass
class AgentConfig:
    name: str
    model: ModelSpec = field(default_factory=ModelSpec)

    # system_prompt 三态:
    #   - system_prompt=str, preset=False        → 完全覆盖
    #   - preset=True (+ append)                  → claude_code 预设 [+ 追加]
    #   - 都不设                                   → CLI 默认 (空提示)
    system_prompt: str | None = None
    system_prompt_preset: bool = False
    system_prompt_append: str | None = None

    permissions: PermissionSpec = field(default_factory=PermissionSpec)
    memory: MemorySpec = field(default_factory=MemorySpec)
    mcp_servers: dict[str, Any] = field(default_factory=dict)

    # 会话标识 / 恢复 (Phase 5 工作台: 最近任务真恢复)。约束 (SDK):
    #   - session_id 必须是合法 UUID; 与 resume 不可同设, 除非 fork_session=True。
    #   - resume 需配合正确的 memory.claude_md_dir(cwd): SDK 按 project_key+session_id 定位转写。
    #   - continue_conversation 与 resume 互斥。
    session_id: str | None = None
    resume: str | None = None
    fork_session: bool = False
    continue_conversation: bool = False

    max_turns: int | None = None
    include_partial_messages: bool = True
    cli_path: str | None = None            # 顶层覆盖 (model.cli_path 优先)

    # 文件检查点 / 回退 (rewind_files)。开启后 SDK 跟踪文件改动;
    # extra_args 里 replay-user-messages 让回放的 UserMessage 带 uuid 当检查点。
    enable_file_checkpointing: bool = False
    extra_args: dict[str, Any] = field(default_factory=dict)

    # 思考/推理力度 (SDK EffortLevel: low/medium/high/xhigh/max)。会话级, 在(重)建时生效。
    effort: str | None = None

    # ---- SDK 直通配置 (Wave5;默认全空/False = 行为不变)----
    fallback_model: str | None = None              # 主模型失败时备用
    skills: list[str] | None = None                # None=CLI 默认; ["all"]=全部; 具体列表=精选
    betas: list[str] = field(default_factory=list) # Beta 特性开关 (context_1m 另由 model[1m] 处理, 不在此)
    agents: dict[str, Any] | None = None           # 编程式预置子代理 {name: {description, prompt, ...}}
    include_hook_events: bool = False              # 消息流含 hook 生命周期 (配 events.HookEvent 做可观测)
    strict_mcp_config: bool = False                # 仅用本配置的 MCP, 忽略 CLI 自加载的其它
    max_budget_usd: float | None = None            # 本会话美元预算硬上限 (超则停)
    output_format: dict[str, Any] | None = None    # 结构化输出 schema (边界:会破坏流式对话, 默认空=关)
    user: str | None = None                        # 用户标识 (多租户场景)
    max_buffer_size: int | None = None             # CLI stdout 缓冲上限 (字节)
    settings: str | None = None                    # 额外设置 JSON 文件路径
    # ---- SDK 全展 (R-S):配置面补齐 (标量直通 + 对象型 TypedDict/list 直传;默认 None/空 = 行为不变)----
    tools: list[str] | None = None                 # 基础工具集/preset (None=不干预; []=禁用全部内置工具,边界)
    permission_prompt_tool_name: str | None = None # 自定义权限提示工具名
    max_thinking_tokens: int | None = None         # 思考 token 上限 (SDK 标 deprecated, thinking 优先)
    load_timeout_ms: int | None = None             # CLI 加载超时 (None → SDK 默认 60000)
    thinking: dict[str, Any] | None = None         # ThinkingConfig (TypedDict 直传;优先级由 SDK 仲裁)
    sandbox: dict[str, Any] | None = None          # SandboxSettings (TypedDict 直传;仅 macOS/Linux 生效)
    plugins: list[Any] = field(default_factory=list)  # SdkPluginConfig 列表 (直传)
    task_budget: dict[str, Any] | None = None      # TaskBudget (TypedDict 直传)

    # 中间件执行策略
    hook_timeout: float = 30.0
    fail_closed: bool = True               # 安全相关中间件超时/抛错 → 视为 block
    permission_default_deny: bool = True   # can_use_tool 弃权时 fail-closed 拒绝 (修复 #3)

    # 被中断/丢弃的一轮, 下次 chat() 前排空残帧的超时上限 (修复 #2)
    drain_timeout: float = 30.0

    extra_env: dict[str, str] = field(default_factory=dict)
