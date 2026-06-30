"""解析要驱动的 Claude Code 二进制路径。

本机实测要点 (2026-05-31):
  - SDK 默认自动发现会找到 ~/.local/bin/claude.exe, 但它**未认证 → 401**。
  - 已认证的是 `reclaude` (= Claude Code 2.1.158, 带网关/设备认证)。
所以解析顺序优先 reclaude, 避免自动发现踩到 401 的 claude。
"""
from __future__ import annotations

import os
import shutil


# 优先尝试的二进制名 (reclaude 在 PATH 上, 已认证)
_PREFERRED = ("reclaude", "rec")


def resolve_cli_path(explicit: str | None = None, names: tuple[str, ...] = _PREFERRED) -> str | None:
    """返回 cli_path 给 ClaudeAgentOptions。

    纯函数: (显式覆盖, 候选二进制名顺序) → 路径。不感知 proxy/backend 等业务概念 ——
    "用哪族二进制" 的策略由业务层 _model_spec 经 ModelSpec.cli_names 决定并传入。
    优先级: 显式参数 > 环境变量 CLIAGENT_CLI_PATH > PATH 上的 names 顺序
    > None (回退到 SDK 自带的 claude 自动发现)。
    """
    if explicit:
        return str(explicit)

    env_path = os.environ.get("CLIAGENT_CLI_PATH")
    if env_path:
        return env_path

    for name in names:
        found = shutil.which(name)
        if found:
            return found

    # 回退: 让 SDK 自己找 claude (注意: 本机该路径是未认证的 401 版本)
    return None
