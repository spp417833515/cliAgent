import { a as requireReact, g as getDefaultExportFromCjs } from './index-CFbPqoyw.js';

var jsxRuntime$2 = {exports: {}};

var reactJsxRuntime_production_min = {};

/**
 * @license React
 * react-jsx-runtime.production.min.js
 *
 * Copyright (c) Facebook, Inc. and its affiliates.
 *
 * This source code is licensed under the MIT license found in the
 * LICENSE file in the root directory of this source tree.
 */

var hasRequiredReactJsxRuntime_production_min;

function requireReactJsxRuntime_production_min () {
	if (hasRequiredReactJsxRuntime_production_min) return reactJsxRuntime_production_min;
	hasRequiredReactJsxRuntime_production_min = 1;
	'use strict';var f=requireReact(),k=Symbol.for("react.element"),l=Symbol.for("react.fragment"),m=Object.prototype.hasOwnProperty,n=f.__SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED.ReactCurrentOwner,p={key:!0,ref:!0,__self:!0,__source:!0};
	function q(c,a,g){var b,d={},e=null,h=null;void 0!==g&&(e=""+g);void 0!==a.key&&(e=""+a.key);void 0!==a.ref&&(h=a.ref);for(b in a)m.call(a,b)&&!p.hasOwnProperty(b)&&(d[b]=a[b]);if(c&&c.defaultProps)for(b in a=c.defaultProps,a)void 0===d[b]&&(d[b]=a[b]);return {$$typeof:k,type:c,key:e,ref:h,props:d,_owner:n.current}}reactJsxRuntime_production_min.Fragment=l;reactJsxRuntime_production_min.jsx=q;reactJsxRuntime_production_min.jsxs=q;
	return reactJsxRuntime_production_min;
}

var jsxRuntime$1 = jsxRuntime$2.exports;

var hasRequiredJsxRuntime;

function requireJsxRuntime () {
	if (hasRequiredJsxRuntime) return jsxRuntime$2.exports;
	hasRequiredJsxRuntime = 1;
	"use strict";
	if (true) {
	  jsxRuntime$2.exports = requireReactJsxRuntime_production_min();
	} else {
	  module.exports = require("./cjs/react-jsx-runtime.development.js");
	}
	return jsxRuntime$2.exports;
}

var jsxRuntimeExports = requireJsxRuntime();
const jsxRuntime = /*@__PURE__*/getDefaultExportFromCjs(jsxRuntimeExports);

// 逻辑层(纯函数):流式状态行的格式化与动词推导。无 React、无副作用,参数进→结果出,便于单测。
// 状态行口径(05 决策 #1/#2/#3):`✻ 动词…(用时 · ↓输出 ↑输入)`,token 只读显示后端 usage,不前端累加。

// 用时:毫秒 → 紧凑串。<60s 显 "Ns";否则 "MmSs"。
function fmtElapsed(ms) {
  const s = Math.max(0, Math.floor((ms || 0) / 1000));
  if (s < 60) return s + 's'
  return Math.floor(s / 60) + 'm' + (s % 60) + 's'
}

// token:数值 → 紧凑串。<1000 原样;否则 "X.Xk"。
function fmtTokens(n) {
  const v = n || 0;
  return v < 1000 ? String(v) : (v / 1000).toFixed(1) + 'k'
}

// 动词:运行中工具→调用工具中;已出文本→生成中;有思考内容→思考中;否则(刚发出、还没任何输出)→ 处理中。
// 注:只有真收到 thinking 增量(m.thinking 非空)才显"思考中",不再一发出就误显思考中。
function streamVerb(m) {
  if (m.compacting && !(m.content && m.content.length)) return '压缩上下文中'
  const tools = m.tools || [];
  const last = tools[tools.length - 1];
  if (last && last.result == null && last.is_error == null) return '调用工具中'
  if (m.content && m.content.length) return '生成中'
  if (m.thinking && m.thinking.length) return '思考中'
  return '处理中'
}

export { fmtTokens as a, fmtElapsed as f, jsxRuntimeExports as j, streamVerb as s };
//# sourceMappingURL=status-B9PRjlHr.js.map
