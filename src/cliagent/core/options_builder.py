"""AgentConfig → ClaudeAgentOptions。

两大 gotcha:
  - system_prompt=None → CLI 是空提示 (不是内置的 claude_code 提示)。
  - setting_sources=None → 加载全部来源 (= CLI 默认, 含 CLAUDE.md); 传 [] 才隔离
    (SDK 0.2.87 源码核实, 与早期 Agent SDK 版本相反)。
本模块原样把 setting_sources 透传给 SDK, 由调用方在 MemorySpec 决定语义。
"""
from __future__ import annotations

from typing import Any

from claude_agent_sdk import AgentDefinition, ClaudeAgentOptions

from ..config import AgentConfig


def _build_system_prompt(cfg: AgentConfig):
    if cfg.system_prompt_preset:
        preset: dict[str, Any] = {"type": "preset", "preset": "claude_code"}
        if cfg.system_prompt_append:
            preset["append"] = cfg.system_prompt_append
        return preset
    return cfg.system_prompt  # str (完全覆盖) 或 None (空提示)


def _build_env(cfg: AgentConfig) -> dict[str, str]:
    # 双模式 env 注入(单一路径):
    #   - backend="anthropic"(reclaude 零配)→ 不注任何 ANTHROPIC_*,开箱即用。
    #   - backend="proxy"(提供商模式)→ 按 provider 定义显式注 BASE_URL/AUTH_TOKEN/API_KEY/MODEL
    #     (各字段存在才注;KEY 来自 data/providers/,只在子进程 env 里现身,永不入仓/不入 .pp/)。
    env = dict(cfg.extra_env)
    m = cfg.model
    if m.backend == "proxy":
        if m.base_url:
            env["ANTHROPIC_BASE_URL"] = m.base_url
        if m.auth_token:
            env["ANTHROPIC_AUTH_TOKEN"] = m.auth_token
        if m.api_key:
            env["ANTHROPIC_API_KEY"] = m.api_key
        if m.model:
            env["ANTHROPIC_MODEL"] = m.model
    return env


def _build_agents(agents):
    """dict[name -> AgentDefSpec | dict] → dict[name -> AgentDefinition];空 → None(SDK 默认)。

    SDK connect 对每个 value 调 dataclasses.asdict(),要求 AgentDefinition 实例;纯 dict 透传必崩
    (SDK-01)。单一出口归一:经 serving.schemas 来的是 AgentDefSpec(model_dump by_alias 出 SDK
    camelCase 全名),库用户直接传的是 dict(已是 SDK 键名)。脏键/缺字段由 schema 边界 422 拦,
    到此已干净 —— 故不在此 try/except 兜底(那是业务层缝补)。
    """
    if not agents:
        return None
    out = {}
    for name, spec in agents.items():
        d = spec.model_dump(by_alias=True, exclude_none=True) if hasattr(spec, "model_dump") else dict(spec)
        out[name] = AgentDefinition(**d)
    return out


def _to_sdk_dict(v):
    """对象型 SDK 配置(thinking / plugins 元素 / task_budget)归一为纯 dict。

    SDK 在 subprocess_cli 用下标 v["type"]/v["total"] 取子键,pydantic 实例不支持下标会崩;经 schema 来的
    是子模型(model_dump 出 snake 键 = SDK 键名),库用户直接传的是 dict → 原样。None 透传。
    与 _build_agents 同根:对象型配置在逻辑层单点归一,脏键/缺子键由 schema 边界 422 拦,此处不兜底。
    """
    return v.model_dump(exclude_none=True) if hasattr(v, "model_dump") else v


def build_options(cfg: AgentConfig, hooks, can_use_tool, cli_path: str | None) -> ClaudeAgentOptions:
    mem = cfg.memory
    return ClaudeAgentOptions(
        cli_path=cli_path,
        system_prompt=_build_system_prompt(cfg),
        mcp_servers=cfg.mcp_servers or {},
        allowed_tools=list(cfg.permissions.allowed_tools),
        disallowed_tools=list(cfg.permissions.disallowed_tools),
        permission_mode=cfg.permissions.permission_mode,
        model=cfg.model.model,
        cwd=str(mem.claude_md_dir) if mem.claude_md_dir else None,
        add_dirs=list(mem.extra_dirs),
        setting_sources=mem.setting_sources,
        env=_build_env(cfg),
        include_partial_messages=cfg.include_partial_messages,
        max_turns=cfg.max_turns,
        effort=cfg.effort,                  # 思考力度 (None → SDK 默认, 行为不变)
        enable_file_checkpointing=cfg.enable_file_checkpointing,
        extra_args=dict(cfg.extra_args),    # 含 replay-user-messages → UserMessage 带 uuid
        # 会话标识 / 恢复 (默认全空 → 行为不变)
        session_id=cfg.session_id,
        resume=cfg.resume,
        fork_session=cfg.fork_session,
        continue_conversation=cfg.continue_conversation,
        hooks=hooks,
        can_use_tool=can_use_tool,
        # SDK 直通配置 (Wave5;默认全空/False → 不改变行为)
        fallback_model=cfg.fallback_model,
        skills=cfg.skills,
        betas=list(cfg.betas),
        agents=_build_agents(cfg.agents),
        include_hook_events=cfg.include_hook_events,
        strict_mcp_config=cfg.strict_mcp_config,
        max_budget_usd=cfg.max_budget_usd,
        output_format=cfg.output_format,
        user=cfg.user,
        max_buffer_size=cfg.max_buffer_size,
        settings=cfg.settings,
        # SDK 全展 (R-S):配置面补齐 (默认 None/空 → 行为不变;load_timeout_ms 非 None 才覆盖 SDK 默认 60000)
        tools=cfg.tools,
        permission_prompt_tool_name=cfg.permission_prompt_tool_name,
        max_thinking_tokens=cfg.max_thinking_tokens,
        load_timeout_ms=(cfg.load_timeout_ms if cfg.load_timeout_ms is not None else 60_000),
        thinking=_to_sdk_dict(cfg.thinking),
        sandbox=cfg.sandbox,
        plugins=[_to_sdk_dict(p) for p in (cfg.plugins or [])],
        task_budget=_to_sdk_dict(cfg.task_budget),
    )
