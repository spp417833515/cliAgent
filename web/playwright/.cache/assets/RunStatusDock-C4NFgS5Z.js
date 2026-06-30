import { j as jsxRuntimeExports, f as fmtElapsed, a as fmtTokens } from './status-B9PRjlHr.js';
import { r as reactExports } from './index-CFbPqoyw.js';

function RunStatusDock({ ctxTokens = 0, sessionCost = 0, lastTurnCost = null, running = null, now = 0, rewindTarget = null, onRewind, shells = [], subagents = [], mcpServers = [], ctxUsage = null, onStopTask, onCtxClick, onLoadMcp, onReconnectMcp, onToggleMcp }) {
  const [openShell, setOpenShell] = reactExports.useState(false);
  const [openSub, setOpenSub] = reactExports.useState(false);
  const [openMcp, setOpenMcp] = reactExports.useState(false);
  const [openCtx, setOpenCtx] = reactExports.useState(false);
  const ref = reactExports.useRef(null);
  reactExports.useEffect(() => {
    if (!openShell && !openSub && !openMcp && !openCtx) return;
    const onDoc = (e) => {
      if (ref.current && !ref.current.contains(e.target)) {
        setOpenShell(false);
        setOpenSub(false);
        setOpenMcp(false);
        setOpenCtx(false);
      }
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [openShell, openSub, openMcp, openCtx]);
  const hasCtx = ctxTokens > 0;
  const hasShell = shells.length > 0;
  const hasSub = subagents.length > 0;
  const hasMcp = mcpServers.length > 0;
  const hasCost = sessionCost > 0;
  if (!hasCtx && !hasShell && !hasSub && !hasMcp && !hasCost && !running && !rewindTarget) return null;
  const pct = hasCtx && ctxUsage ? Math.min(100, Math.round(ctxUsage.percentage || 0)) : 0;
  const color = pct >= 90 ? "var(--err)" : pct >= 70 ? "#eab308" : "var(--accent)";
  const mcpBad = mcpServers.filter((s) => s.status === "failed" || s.status === "needs-auth").length;
  const mcpDot = (st) => st === "connected" ? "#22c55e" : st === "pending" ? "#eab308" : st === "disabled" ? "var(--muted)" : "var(--err)";
  return /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "runstat", ref, children: [
    /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-spacer" }),
    running && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-pill run", title: "主 Agent 运行中(用时 · ↓输出 ↑输入 ⚡缓存命中 ✎缓存创建 token)", children: [
      "✻ ",
      running.verb,
      "… ",
      fmtElapsed(now - (running.startedAt || now)),
      running.tokensOut > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs(jsxRuntimeExports.Fragment, { children: [
        " · ↓",
        fmtTokens(running.tokensOut)
      ] }),
      running.tokensIn > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs(jsxRuntimeExports.Fragment, { children: [
        " ↑",
        fmtTokens(running.tokensIn)
      ] }),
      running.cacheRead > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs(jsxRuntimeExports.Fragment, { children: [
        " ⚡",
        fmtTokens(running.cacheRead)
      ] }),
      running.cacheCreation > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs(jsxRuntimeExports.Fragment, { children: [
        " ✎",
        fmtTokens(running.cacheCreation)
      ] }),
      running.toolFails > 0 && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-fail", children: [
        " · ✗",
        running.toolFails
      ] })
    ] }),
    hasCost && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-pill cost", title: `本会话累计花费(本地汇总,仅已加载轮)· 本轮:$${(lastTurnCost || 0).toFixed(5)}`, children: [
      "💰 $",
      sessionCost.toFixed(4)
    ] }),
    rewindTarget && /* @__PURE__ */ jsxRuntimeExports.jsx(
      "button",
      {
        className: "rs-pill act rs-rewind",
        title: "把文件回退到最近一轮改动之前(对话历史不变)。仅活跃会话可用 —— 休眠后检查点回收即失效",
        onClick: () => onRewind && onRewind(rewindTarget),
        children: "↩ 撤销最近改动"
      }
    ),
    hasCtx && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-shwrap", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsxs(
        "button",
        {
          className: "rs-pill act",
          onClick: () => {
            const v = !openCtx;
            setOpenCtx(v);
            setOpenMcp(false);
            setOpenSub(false);
            setOpenShell(false);
            if (v && onCtxClick) onCtxClick();
          },
          title: `当前上下文 ${ctxTokens} / 最大 ${ctxUsage?.maxTokens ?? "?"}(${pct}%)。点开看精确分项与自动压缩状态(= /context)。`,
          children: [
            "🧠 ",
            fmtTokens(ctxTokens),
            "/",
            ctxUsage?.maxTokens ? fmtTokens(ctxUsage.maxTokens) : "?",
            /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-bar", children: /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-fill", style: { width: pct + "%", background: color } }) })
          ]
        }
      ),
      openCtx && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "rs-pop", children: ctxUsage == null ? /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "rs-shrow", children: /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: "加载中…" }) }) : ctxUsage.error ? /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "rs-shrow", children: /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-cmd", children: [
        "取明细失败:",
        ctxUsage.error
      ] }) }) : /* @__PURE__ */ jsxRuntimeExports.jsxs(jsxRuntimeExports.Fragment, { children: [
        /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: "合计(精确,= /context)" }),
          /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-st", children: [
            ctxUsage.totalTokens || 0,
            "/",
            ctxUsage.maxTokens || "?",
            "(",
            ctxUsage.percentage || 0,
            "%)"
          ] })
        ] }),
        ctxUsage.rawMaxTokens && ctxUsage.rawMaxTokens !== ctxUsage.maxTokens && /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: "原窗口(raw)" }),
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-st", children: ctxUsage.rawMaxTokens })
        ] }),
        /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: "模型" }),
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-st", children: ctxUsage.model || "?" })
        ] }),
        typeof ctxUsage.isAutoCompactEnabled === "boolean" && /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: "自动压缩(SDK 原生)" }),
          /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-st", children: [
            ctxUsage.isAutoCompactEnabled ? "开" : "关",
            ctxUsage.autoCompactThreshold ? " @ " + fmtTokens(ctxUsage.autoCompactThreshold) : ""
          ] })
        ] }),
        (ctxUsage.categories || []).filter((c) => (c.tokens || 0) > 0).map((c, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", children: [
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: c.name }),
          /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-st", children: c.tokens })
        ] }, i))
      ] }) })
    ] }),
    hasMcp && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-shwrap", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsxs("button", { className: "rs-pill act", onClick: () => {
        const v = !openMcp;
        setOpenMcp(v);
        setOpenShell(false);
        setOpenSub(false);
        setOpenCtx(false);
        if (v && onLoadMcp) onLoadMcp();
      }, title: "MCP 服务实时状态(点开可热重连/启停,不重启会话)", children: [
        "🔗 MCP",
        mcpBad > 0 ? " ⚠" + mcpBad : " ✓",
        " ▴"
      ] }),
      openMcp && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "rs-pop", children: mcpServers.map((s, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", title: s.error || s.status, children: [
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-dot", style: { background: mcpDot(s.status), animation: "none" } }),
        /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-cmd", children: [
          s.name,
          Array.isArray(s.tools) ? " · " + s.tools.length + " 工具" : ""
        ] }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-st", children: s.status }),
        (s.status === "failed" || s.status === "needs-auth") && /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "rs-stop", onClick: () => onReconnectMcp && onReconnectMcp(s.name), children: "重连" }),
        s.status !== "disabled" ? /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "rs-stop", onClick: () => onToggleMcp && onToggleMcp(s.name, false), children: "禁用" }) : /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "rs-stop", onClick: () => onToggleMcp && onToggleMcp(s.name, true), children: "启用" })
      ] }, s.name || i)) })
    ] }),
    hasSub && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-shwrap", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsxs("button", { className: "rs-pill act", onClick: () => {
        setOpenSub((v) => !v);
        setOpenShell(false);
        setOpenMcp(false);
        setOpenCtx(false);
      }, title: "子代理(主 Agent 派生的并行任务,点开可直接停止)", children: [
        "🤖 ",
        subagents.length,
        " 子代理 ▴"
      ] }),
      openSub && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "rs-pop", children: subagents.map((sa, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", title: sa.desc, children: [
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-dot" }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: sa.desc || "子代理" }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-st", children: sa.lastTool ? "正在用 " + sa.lastTool : "运行中" }),
        sa.task_id && /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "rs-stop", onClick: () => onStopTask && onStopTask(sa.task_id), children: "停止" })
      ] }, sa.task_id || i)) })
    ] }),
    hasShell && /* @__PURE__ */ jsxRuntimeExports.jsxs("span", { className: "rs-shwrap", children: [
      /* @__PURE__ */ jsxRuntimeExports.jsxs("button", { className: "rs-pill act", onClick: () => {
        setOpenShell((v) => !v);
        setOpenSub(false);
        setOpenMcp(false);
        setOpenCtx(false);
      }, title: "后台 shell(点开可直接停止)", children: [
        "🖥 ",
        shells.length,
        " shell ▴"
      ] }),
      openShell && /* @__PURE__ */ jsxRuntimeExports.jsx("div", { className: "rs-pop", children: shells.map((sh, i) => /* @__PURE__ */ jsxRuntimeExports.jsxs("div", { className: "rs-shrow", title: sh.desc, children: [
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-dot" }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-cmd", children: sh.desc || "后台 shell" }),
        /* @__PURE__ */ jsxRuntimeExports.jsx("span", { className: "rs-st", children: "运行中" }),
        sh.task_id && /* @__PURE__ */ jsxRuntimeExports.jsx("button", { className: "rs-stop", onClick: () => onStopTask && onStopTask(sh.task_id), children: "停止" })
      ] }, sh.task_id || i)) })
    ] })
  ] });
}

export { RunStatusDock as default };
//# sourceMappingURL=RunStatusDock-C4NFgS5Z.js.map
