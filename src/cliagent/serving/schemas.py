"""serving 层数据模型 + UI 目录常量 —— 纯 pydantic,无 cliagent 依赖(被 runtime/app 引用)。

注:下面请求体里的 session_id 一律指 **slot id**(工作台会话 id, ws_…),不是 transcript uuid。
"""
from __future__ import annotations

from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

# UI 工具面板用的内置工具目录(可在 UI 里再补自定义名,如 mcp__<server>__<tool>)。
BUILTIN_TOOLS = [
    "Task", "Bash", "BashOutput", "KillShell", "Read", "Write", "Edit",
    "NotebookEdit", "Glob", "Grep", "WebFetch", "WebSearch", "TodoWrite",
]
# R1:权限模式 / hook 事件 / hook 动作 收敛为 Literal —— 唯一信源。
# 非法值(auto / dontAsk / 拼错)在 schema 边界即 422,不再裸 str 直通 SDK。
# UI 目录常量从 Literal 派生(get_args),不另写一份 → 杜绝双信源。
PermissionMode = Literal["default", "acceptEdits", "plan", "bypassPermissions"]
HookEvent = Literal["on_tool_pre", "on_tool_post", "on_before_send", "on_turn_end"]
HookAction = Literal["block", "audit", "rewrite_input", "inject"]
PERMISSION_MODES = list(get_args(PermissionMode))
HOOK_EVENTS = list(get_args(HookEvent))
HOOK_ACTIONS = list(get_args(HookAction))
SETTING_SOURCES_MODES = ["all", "project", "isolated"]
EFFORT_LEVELS = ["low", "medium", "high", "xhigh", "max"]   # 思考力度(SDK EffortLevel)
MODELS = ["opus", "sonnet", "haiku"]   # 可选模型别名(空=CLI 默认);别名前向兼容, set_model 接受


def _setting_sources(mode: str | None) -> list[str] | None:
    # all → None(加载 user/project/local 全部, 含 CLAUDE.md); project → 仅项目; isolated → 全关
    return {"all": None, "project": ["project"], "isolated": []}.get(mode or "all", None)


# ----------------------------- 配置模型 -----------------------------
class HookRule(BaseModel):
    event: HookEvent
    action: HookAction
    tools: list[str] = Field(default_factory=list)
    reason: str = ""
    text: str = ""
    patch: dict = Field(default_factory=dict)


class AgentDefSpec(BaseModel):
    """编程式子代理定义(边界校验;字段名 snake,序列化 alias→SDK AgentDefinition 的 camelCase 全名)。

    SDK 要求 ClaudeAgentOptions.agents 的 value 是 AgentDefinition dataclass 实例(connect 时对每个
    value 调 asdict)。本子模型在 schema 边界收敛 agents:缺/非法字段即 422(对齐 permission_mode 的
    Literal 收敛 = 唯一信源),逻辑层 options_builder._build_agents 据此构造 AgentDefinition。
    """
    model_config = ConfigDict(populate_by_name=True)
    description: str                                                                       # 必填
    prompt: str                                                                            # 必填
    tools: list[str] | None = None
    disallowed_tools: list[str] | None = Field(default=None, serialization_alias="disallowedTools")
    model: str | None = None
    skills: list[str] | None = None
    memory: Literal["user", "project", "local"] | None = None
    mcp_servers: list | None = Field(default=None, serialization_alias="mcpServers")
    initial_prompt: str | None = Field(default=None, serialization_alias="initialPrompt")
    max_turns: int | None = Field(default=None, serialization_alias="maxTurns")
    background: bool | None = None
    effort: str | None = None
    permission_mode: PermissionMode | None = Field(default=None, serialization_alias="permissionMode")


class ThinkingSpec(BaseModel):
    """思考配置(SDK ThinkingConfig 三态)。SDK 在 subprocess_cli 按子键下标取值,缺键/非 dict 即崩 → 边界收敛。"""
    type: Literal["adaptive", "enabled", "disabled"]
    budget_tokens: int | None = None      # type=enabled 必填(SDK 取 t["budget_tokens"])
    display: str | None = None            # 可选(非 disabled)

    @model_validator(mode="after")
    def _require_budget_when_enabled(self):
        if self.type == "enabled" and self.budget_tokens is None:
            raise ValueError("thinking.type='enabled' 需要 budget_tokens")
        return self


class PluginSpec(BaseModel):
    """SDK 插件(仅 local;subprocess_cli 对非 local raise ValueError → 边界即拒为 422)。"""
    type: Literal["local"]
    path: str


class TaskBudgetSpec(BaseModel):
    """API 侧任务 token 预算(SDK 取 task_budget['total'])。"""
    total: int


class AgentSpec(BaseModel):
    cwd: str | None = None                         # 仅随 spec 记录;真正工作目录由独立 cwd 参数决定(build_config 不读此字段)
    system_prompt: str = ""                        # 空 → 用默认模板
    permission_mode: PermissionMode | None = None  # R1:Literal 收敛;auto/dontAsk/拼错 → 422
    allowed_tools: list[str] = Field(default_factory=list)
    disallowed_tools: list[str] = Field(default_factory=list)
    mcp_servers: dict = Field(default_factory=dict)
    hooks: list[HookRule] = Field(default_factory=list)
    setting_sources_mode: str = "all"
    effort: str | None = None                      # 思考力度 low/medium/high/xhigh/max(空=SDK 默认)
    model: str | None = None                       # 模型别名 opus/sonnet/haiku(空=CLI 默认)
    provider_id: str | None = None                 # 引用 data/providers/<id>(空=reclaude 零配);定义/KEY 只住软件级 data/,不入 .pp/
    mcp_refs: list[str] = Field(default_factory=list)  # 继承的全局 MCP 名字(建会话时导入项目 .mcp.json;模板可选继承)
    context_1m: bool = False                       # 开 1M 上下文窗口(reclaude 官方模型 → model 加 [1m] 后缀)
    # ---- SDK 直通配置(Wave5;默认全空/False = 行为不变,(重)建会话时生效)----
    fallback_model: str | None = None              # 主模型失败时备用
    skills: list[str] | None = None                # None=CLI 默认;["all"]=全部;具体列表=精选
    betas: list[str] = Field(default_factory=list) # Beta 特性开关
    agents: dict[str, AgentDefSpec] = Field(default_factory=dict)  # 编程式子代理(子模型校验:必填 description/prompt;空=无)
    include_hook_events: bool = False              # 消息流含 hook 生命周期(hook 可观测)
    strict_mcp_config: bool = False                # 仅用本配置 MCP,忽略 CLI 自加载
    max_budget_usd: float | None = None            # 本会话美元预算硬上限
    output_format: dict | None = None              # 结构化输出 schema(边界:破坏流式对话,默认空)
    user: str | None = None                        # 用户标识(多租户)
    max_buffer_size: int | None = None             # CLI stdout 缓冲上限(字节)
    settings: str | None = None                    # 额外设置 JSON 文件路径
    # ---- SDK 全展(R-S):配置面补齐(标量直通 + 对象型 dict 直传;默认 None/空 = 行为不变)----
    tools: list[str] | None = None                 # 基础工具集/preset(None=不干预;[]=禁用全部内置工具)
    permission_prompt_tool_name: str | None = None
    max_thinking_tokens: int | None = None
    load_timeout_ms: int | None = None             # None → SDK 默认 60000
    thinking: ThinkingSpec | None = None           # ThinkingConfig 三态(子模型校验:enabled 需 budget_tokens)
    sandbox: dict | None = None                    # SandboxSettings 直传(仅 macOS/Linux)
    plugins: list[PluginSpec] = Field(default_factory=list)  # SdkPluginConfig(仅 local;非 local → 422)
    task_budget: TaskBudgetSpec | None = None      # TaskBudget(子模型校验:total 必填)


# ----------------------------- 请求体 -----------------------------
class CloseBody(BaseModel):
    session_id: str
    cwd: str                   # 项目目录(R-B 归属守卫:close/interrupt 共用此 Body)


class ChatBody(BaseModel):
    session_id: str
    cwd: str | None = None      # slot 所属项目目录(.pp/ 落点后, 运行时按 cwd 定位, 不再全局扫描)
    message: str


class WsCreateBody(BaseModel):
    cwd: str
    spec: AgentSpec
    title: str | None = None


class WsPatchBody(BaseModel):
    cwd: str
    spec: AgentSpec | None = None
    title: str | None = None


class WsMemoryBody(BaseModel):
    cwd: str
    memory: str


class WsForkBody(BaseModel):
    cwd: str
    title: str | None = None


class ProviderBody(BaseModel):
    # 创建/编辑提供商。字段全可选:创建时 service 补默认(name/mode);编辑时仅「给出的字段」更新
    # (None 不覆盖 → 省略 api_key 即保留原 KEY,脱敏值无法回填)。
    name: str | None = None
    mode: str | None = None          # "claude"(默认,proxy 注入)/ "reclaude"
    base_url: str | None = None
    api_key: str | None = None
    auth_token: str | None = None
    model: str | None = None         # 默认模型全名
    models: list[str] | None = None  # 可选模型全名列表(→ C-4 下拉)
    cli_path: str | None = None


class TemplateBody(BaseModel):
    # Agent 模板 = 全量 spec 蓝图(name 走 URL 路径,故体内只需 spec)。
    spec: AgentSpec


class SkillBody(BaseModel):
    # 技能(name/scope 走 URL 路径)。傻瓜式:后端自动建目录 + SKILL.md。
    description: str = ""
    body: str = ""


class McpInstallBody(BaseModel):
    # 粘贴的 MCP JSON(接受 {"mcpServers":{...}} 或 {name:config});后端归一+校验+加到 scope。
    config: dict


class McpImportBody(BaseModel):
    # 从全局 MCP 库继承到项目:按本项目实路径替换 ${projectDir}/${home} 占位。
    cwd: str
    names: list[str] = Field(default_factory=list)


class SkillSyncBody(BaseModel):
    # C-iii 单向只读 pull:从 GitHub 仓库拉技能到全局技能库。
    repo_url: str
    subdir: str = ""


class PermissionBody(BaseModel):
    session_id: str            # slot id
    cwd: str
    permission_mode: PermissionMode   # R1:Literal;非法值 → 422


class ModelBody(BaseModel):
    session_id: str            # slot id
    cwd: str
    model: str | None = None   # opus / sonnet / haiku;空/None = CLI 默认


class PermissionDecisionBody(BaseModel):
    session_id: str            # slot id
    cwd: str                   # 项目目录(R-B 归属守卫:活实例必属本项目)
    request_id: str
    decision: str              # allow / deny / always
    answer: str | None = None  # AskUserQuestion 的选中选项(非空 → 以答案回传给模型,而非 allow/deny)


class RewindBody(BaseModel):
    session_id: str            # slot id
    cwd: str
    user_message_id: str       # 检查点(UserMessage uuid)


class StopTaskBody(BaseModel):
    session_id: str            # slot id
    cwd: str                   # 项目目录(R-B 归属守卫)
    task_id: str               # 要强杀的在途 task(后台 shell / 子代理)


class McpReconnectBody(BaseModel):
    session_id: str            # slot id
    cwd: str                   # 项目目录(R-B 归属守卫)
    name: str                  # MCP 服务名


class McpToggleBody(BaseModel):
    session_id: str            # slot id
    cwd: str                   # 项目目录(R-B 归属守卫)
    name: str                  # MCP 服务名
    enabled: bool              # True=启用(重连) / False=禁用(断开并移除工具)


# ----------------------------- 会话 transcript 级写操作(S2)-----------------------------
# 这里的 session_id 指【transcript uuid】(= slot 的 memory),非活实例;cwd 定位 ~/.claude/projects/<key>/。
class TranscriptForkBody(BaseModel):
    session_id: str
    cwd: str
    up_to_message_id: str | None = None   # 从该消息为止分叉(None=整段历史)
    title: str | None = None


class TranscriptRenameBody(BaseModel):
    session_id: str
    cwd: str
    title: str


class TranscriptTagBody(BaseModel):
    session_id: str
    cwd: str
    tag: str | None = None                # None=清除标签


class TranscriptDeleteBody(BaseModel):
    session_id: str
    cwd: str                              # 硬删单条 transcript(不可逆,前端二次确认)


class UploadBody(BaseModel):
    cwd: str
    name: str                  # 文件名
    data: str                  # base64(可带 data:URL 前缀)
