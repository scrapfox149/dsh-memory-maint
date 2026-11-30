/**
 * 设置页（lib/client.js）的渲染冒烟 —— 8 项
 *
 * 为什么需要：`node --check` 只查语法，抓不到"变量不在作用域里"这类运行时错误。
 * 2026-11-30 就是因为只跑了语法检查、把 warn 的 state 加错组件，
 * 结果整个设置页白屏（选项卡还在、内容全没了，用户当场看到）。
 *
 * 做法：假装宿主（window.__ModuleLoader__）+ 极简 React 桩，把 factory 跑起来，
 * 再把内部组件（FieldRow / GroupDetails）真渲染一次。
 * 不开 DSH、不开浏览器、不连真接口（fetch 是桩）。
 *
 * 用法：node tests/test-client-render.mjs     （node ≥ 18；路径按脚本自身定位，任何 cwd 都行）
 */

import fs from 'node:fs';
import vm from 'node:vm';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(HERE, '..', 'lib', 'client.js');

let src = fs.readFileSync(SRC, 'utf8');
const NEEDLE = 'return { inject, apply };';
if (!src.includes(NEEDLE)) throw new Error('找不到导出位置（lib/client.js 结构变了？）');
// 只改内存里的字符串，不落盘：把 factory 闭包里的内部组件露出来供测试调用
src = src.replace(NEEDLE, 'return { inject, apply, __t: { FieldRow, GroupDetails, SettingsPage } };');

let mod = null;
const windowStub = { __ModuleLoader__: { load: (m) => { mod = m; } } };

let hookIdx = 0;
const slots = [];
const sets = [];
const PRESET = [''];
let fetchMode = 'ok';
const fetchCalls = [];
const fetchStub = async (url, opt) => {
  fetchCalls.push(String(url));
  const body = JSON.parse((opt && opt.body) || '{}');
  const results = (body.paths || []).map((p) => {
    if (fetchMode === 'bad') return { path: p, driveOk: false, parentOk: false, exists: false, relative: false, malformed: false };
    if (fetchMode === 'malformed') return { path: p, driveOk: true, parentOk: true, exists: false, relative: false, malformed: true };
    return { path: p, driveOk: true, parentOk: true, exists: true, relative: false, malformed: false };
  });
  return {
    ok: true,
    status: 200,
    headers: { get: () => 'application/json' },   // safeJson 会先看 content-type
    json: async () => ({ ok: true, results }),
  };
};

const React = {
  createElement: (type, props, ...children) => ({ type, props: Object.assign({}, props || {}, { children }) }),
  useState: (init) => {
    const i = hookIdx++;
    if (i === 2) return [PRESET[0], (nv) => { sets.push(nv); }];   // FieldRow 的第 3 个 hook 是 warn
    if (!(i in slots)) slots[i] = typeof init === 'function' ? init() : init;
    return [slots[i], (nv) => { slots[i] = nv; sets.push(nv); }];
  },
  useEffect: (fn) => { hookIdx++; if (typeof fn === 'function') fn(); },
  useRef: (v) => { hookIdx++; return { current: v }; },
  useCallback: (fn) => { hookIdx++; return fn; },
};
const req = (n) => { if (n === 'react') return React; throw new Error('模块未提供: ' + n); };

vm.runInNewContext(src, {
  window: windowStub, console, require: req, fetch: fetchStub,
  setTimeout, clearTimeout, Promise, JSON, Math, Date, RegExp, Error,
  Object, Array, String, Number, Boolean, isNaN, parseInt, parseFloat, encodeURIComponent,
});
const api = mod.factory(req);
const { FieldRow, GroupDetails } = api.__t;

function walk(node, pred, out = []) {
  if (Array.isArray(node)) { for (const c of node) walk(c, pred, out); return out; }
  if (!node || typeof node !== 'object') return out;
  if (pred(node)) out.push(node);
  const k = node.props && node.props.children;
  for (const c of (Array.isArray(k) ? k : (k == null ? [] : [k]))) walk(c, pred, out);
  return out;
}
function texts(node, out = []) {
  if (typeof node === 'string') { out.push(node); return out; }
  if (Array.isArray(node)) { for (const c of node) texts(c, out); return out; }
  if (!node || typeof node !== 'object') return out;
  const k = node.props && node.props.children;
  for (const c of (Array.isArray(k) ? k : (k == null ? [] : [k]))) texts(c, out);
  return out;
}
const fresh = () => { hookIdx = 0; slots.length = 0; sets.length = 0; };
const tick = () => new Promise((r) => setTimeout(r, 30));

// ① 数组字段渲染
fresh(); PRESET[0] = ''; fetchMode = 'ok';
const el1 = FieldRow({ fullKey: 'backup.targets', fieldKey: 'targets', value: ['E:\\A'], onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
if (!el1) throw new Error('FieldRow 渲染返回空');
console.log('① 数组字段渲染：不抛错');

// ② 带警告状态渲染
fresh(); PRESET[0] = '「I:\\Bigpipe」盘符不存在'; fetchMode = 'ok';
const el2 = FieldRow({ fullKey: 'backup.targets', fieldKey: 'targets', value: ['E:\\A'], onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
const t2 = texts(el2).join(' ');
if (!t2.includes('盘符不存在')) throw new Error('警告没进树: ' + t2.slice(0, 120));
console.log('② 警告渲染到树里：通过');

// ③ 字符串字段渲染
fresh(); PRESET[0] = ''; fetchMode = 'ok';
const el3 = FieldRow({ fullKey: 'backup.exportDir', fieldKey: 'exportDir', value: 'E:\\x', onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
if (!el3) throw new Error('字符串字段渲染返回空');
console.log('③ 字符串字段渲染：不抛错');

// ④ 分组渲染（白屏就是死在这一层）
fresh(); PRESET[0] = ''; fetchMode = 'ok';
const gd = GroupDetails({ group: { id: 'x', title: '备份', sections: ['backup'], open: true }, cfg: { backup: { targets: ['E:\\A'], exportDir: 'E:\\x' } }, onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
if (!gd) throw new Error('GroupDetails 渲染返回空');
const fieldNodes = walk(gd, (n) => typeof n.type === 'function');
if (fieldNodes.length < 2) throw new Error('分组里没渲染出字段，只有 ' + fieldNodes.length + ' 个组件节点');
console.log('④ 分组渲染：不抛错，含 ' + fieldNodes.length + ' 个字段组件');

// ⑤ 提交后回填警告
fresh(); PRESET[0] = ''; fetchMode = 'ok';
const mk = () => FieldRow({ fullKey: 'backup.targets', fieldKey: 'targets', value: ['E:\\A'], onCommit: async () => ({ ok: true, warn: '「I:\\Bigpipe」盘符不存在' }), onPickDir: null, canPickDir: false });
walk(mk(), (n) => n.type === 'textarea')[0].props.onChange({ target: { value: 'I:\\Bigpipe' } });
hookIdx = 0;
await walk(mk(), (n) => n.type === 'textarea')[0].props.onBlur();
if (!sets.some((s) => String(s).includes('盘符不存在'))) throw new Error('提交后 setWarn 没收到文案: ' + JSON.stringify(sets));
console.log('⑤ 提交后回填警告：通过');

// ⑥ 加载自检：配置里已存坏路径时，打开页面就有提醒
fresh(); PRESET[0] = ''; fetchMode = 'bad';
FieldRow({ fullKey: 'backup.targets', fieldKey: 'targets', value: ['I:\\Bigpipe'], onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
await tick();
if (!fetchCalls.some((u) => u.includes('/check-paths'))) throw new Error('加载时没发起检查');
if (!sets.some((s) => String(s).includes('盘符不存在'))) throw new Error('加载自检没写回警告: ' + JSON.stringify(sets));
console.log('⑥ 加载自检：打开页面即提示（已请求 /check-paths）');

// ⑦ 连写也能在加载时识别
fresh(); PRESET[0] = ''; fetchMode = 'malformed';
FieldRow({ fullKey: 'backup.targets', fieldKey: 'targets', value: ['I:\\Bigpipe、n:\\birdeye'], onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
await tick();
if (!sets.some((s) => String(s).includes('一行一个'))) throw new Error('加载自检没识别连写: ' + JSON.stringify(sets));
console.log('⑦ 加载自检识别连写：通过');

// ⑧ 非路径字段不发请求
fresh(); PRESET[0] = ''; fetchMode = 'ok';
const before = fetchCalls.length;
FieldRow({ fullKey: 'agent.name', fieldKey: 'name', value: '鱼', onCommit: async () => ({ ok: true, warn: '' }), onPickDir: null, canPickDir: false });
await tick();
if (fetchCalls.length !== before) throw new Error('非路径字段也发了检查请求');
console.log('⑧ 非路径字段不发请求：通过');

console.log('全部通过（8 项）');
