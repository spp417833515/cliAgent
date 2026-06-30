# 审查报告:cliAgent vs paseo —— Claude Agent 能力是否封装完全

> 日期 2026-06-22 · 对比对象 https://github.com/getpaseo/paseo · 本次仅审查不改码
> 核实来源:`src/cliagent/core/agent.py`、`src/cliagent/config.py`(实读)+ paseo README

---

## 0. 一句话结论

| 问题 | 答案 |
|---|---|
| 我们封装了 **Claude Agent(SDK)的全部能力** 吗? | ✅ **基本完整**——控制/数据/配置三面齐,Claude 深度强于 paseo |
| 我们和 paseo **功能对等** 吗? | ❌ 不对等,但这是 **定位差异**(单 harness 深度 vs 多 CLI 广度),非缺陷 |
| "是否完全" 的正确标尺 | **Agent SDK 全集**,不是 paseo 全集(架构已锁:只维护一套 harness=Claude Code) |

---

## 1. 定位对比:不是同一类东西

```
paseo                              cliAgent(我们)
┌────────────────────────┐        ┌────────────────────────┐
│ 多 CLI 统一编排器       │        │ 单 harness 深度封装     │
│ Claude/Codex/Copilot/   │  vs    │ 只 Claude Code          │
│ OpenCode/Pi             │        │ (官方 Agent SDK 直驱)   │
│ 裸调各家 CLI            │        │ 不裸 spawn,SDK 编程接入 │
│ 多端 iOS/安卓/桌面/web  │        │ web 工作台              │
│ 语音控制                │        │ —                       │
│ daemon = MCP server     │        │ 我们 = MCP client       │
└────────────────────────┘        └────────────────────────┘
广度赢                              Claude 深度 + 可编程拦截赢
```

---

## 2. Claude Agent 能力覆盖审查(核心)

| 面 | 能力 | 状态 |
|---|---|---|
| **控制面** | interrupt / set_model / set_permission_mode / rewind_files / stop_task / get_context_usage / get_mcp_status / get_server_info / list_subagents / get_subagent_messages / reconnect_mcp / toggle_mcp | ✅ 全包 |
| **数据面** | 14 类消息事件(Task×3 / ServerTool / Hook / Mirror 等) | ✅ 全包 |
| **配置面** | 20+ 字段(system_prompt 三态 / 权限 / MCP / skills / agents / betas / thinking / sandbox / plugins / fork / resume / checkpoint…) | ✅ 全展 |
| **拦截面** | hooks 全生命周期 + can_use_tool(fail-closed)+ 声明式 policy | ✅ 强于 paseo |

> 故意未接(非遗漏,有第一性理由,见记忆 `sdk-full-integration`):投机 hook、对象型 session_store、盲转发 SystemMessage。

**结论:Claude Agent 能力面已"完全"。"封装拥有 Agent 全部功能"目标已达成。**

---

## 3. paseo 有、我们没有的(广度差距)

| paseo 能力 | 我们 | 处置建议 |
|---|---|---|
| 多 provider(Codex/Copilot/Pi…) | ❌ 只 Claude | **不补**(异构保真度低,架构已 defer) |
| 多端(iOS/安卓原生) | ❌ 只 web | 看产品方向,非核心 |
| 语音控制 | ❌ | 锦上添花 |
| 远程 daemon(`--host`) | ❌ 本地 | 中等价值 |
| 暴露为 MCP server | ❌ 我们是 client | **后续任务**(见 §4) |
| Agent 团队(Skills 编排) | 🟡 原生 passthrough 有,异构编排 defer | **本次不做**(见 §4) |

---

## 4. 两个未来项现状(本次不实现,仅记录)

### 4.1 MCP —— 方向要分清(用户裁定:后续任务)

```
我们现在:  cliAgent ──消费──► 外部 MCP 服务   (client,✅ 已完整)
paseo:      别的工具 ──调用──► paseo           (server,把自己暴露成 MCP)
```

- "封装 MCP" = 让 Agent **用** MCP 工具 → ✅ 已做完(mcp_store / get_mcp_status / 热重连)
- "封装 MCP" = 把 cliAgent **暴露成 MCP server** → ❌ 未做,新能力,留后续

### 4.2 Agent 团队(用户裁定:先不做)

| 维度 | 现状 | 差距 |
|---|---|---|
| 同构团队(都是 Claude 子代理) | ✅ 原生 `Agent` 工具 passthrough 直接可用 | 无 |
| 编排模式(handoff/loop/committee) | ❌ 无现成模式 | 可用 skill_store 仿 paseo Skills |
| 异构团队(每 teammate 不同模型) | ❌ defer | 需多模型路由 + 自建编排器(队列+黑板+mailbox) |

---

## 5. 总评

- **Claude Agent 能力封装:完全(达标)。** 无需为"对齐 Agent 功能"补任何东西。
- **与 paseo 的差距全在"广度"**(多 CLI / 多端 / 暴露成 server),且大部分按既定架构 **有意不做**。
- **下一步留作后续任务**:① MCP server 暴露(方向待定)② Agent 团队编排(暂缓)。

---

## 用户裁定记录(2026-06-22)

| 决策点 | 结论 |
|---|---|
| MCP 方向 | 后续任务,本次不做 |
| Agent 团队 | 先不做 |
| 本次交付 | 仅审查报告 |
