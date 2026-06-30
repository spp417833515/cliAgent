// 客户端命令(本地处理,不发模型)—— 像原生 CLI 的 /resume、/clear、/help。
// 单独成**纯模块**以便单测(与 spec.js 同款),把"哪些是本地命令 + 如何识别"收口在此。

export const CLIENT_CMDS = {
  resume: 'switch', sessions: 'switch',                         // 调出"切换/新建记忆"
  new: 'newmem', clear: 'newmem',                               // 同一会话开新空白记忆(= Claude Code /new、/clear)
  help: 'help', config: 'config', cost: 'cost', doctor: 'doctor',
  subagents: 'subagents',                                       // 回看本会话子代理的完整对话(读磁盘 transcript)
}

// 让本地命令出现在 `/` 补全菜单(CLI 的 get_server_info 不含这些)。
export const CLIENT_CMD_LIST = [
  { name: 'new', description: '开新对话:同一会话、空白记忆(= /new)', client: true },
  { name: 'clear', description: '清空上下文,开新空白对话(= Claude Code /clear)', client: true },
  { name: 'resume', description: '切换 / 新建当前会话的记忆', client: true },
  { name: 'config', description: '打开会话配置面板', client: true },
  { name: 'cost', description: '本会话累计花费(本地汇总)', client: true },
  { name: 'doctor', description: '诊断:后端 / CLI / 会话状态', client: true },
  { name: 'subagents', description: '回看本会话子代理的完整对话', client: true },
  { name: 'help', description: '查看可用命令与内联控件', client: true },
]

// 判定整条输入是否一个"光秃的本地命令"(无参数 → 本地处理;带参 / 非本地 → 交给模型/服务端)。
// 返回 { local:true, name, action } 或 { local:false }。
export function classifyInput(text) {
  const m = /^\/(\S+)\s*$/.exec((text || '').trim())
  if (m) {
    const name = m[1].toLowerCase()
    const action = CLIENT_CMDS[name]
    if (action) return { local: true, name, action }
  }
  return { local: false }
}
