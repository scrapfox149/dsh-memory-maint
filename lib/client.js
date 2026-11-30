/**
 * dsh-memory-maint 设置页（前端 - React 版）
 *
 * ⚠ 本文件被宿主当 classic script 直接执行，必须用 window.__ModuleLoader__.load 包裹，
 *   通过 factory 返回 { inject, apply }。
 */

window.__ModuleLoader__.load({
  id: 'dsh-memory-maint',
  factory: (require) => {
    'use strict';

    const React = require('react');
    const h = React.createElement;
    const { useState, useEffect, useRef, useCallback } = React;

    // 尝试加载 react-dom（仅在宿主传入原生 DOM 容器时用于降级挂载）
    // TODO: 待确认 —— 宿主是否向插件暴露 react-dom/client 或 react-dom
    let createRoot = null;
    let legacyRender = null;
    try {
      const rdc = require('react-dom/client');
      if (rdc && typeof rdc.createRoot === 'function') createRoot = rdc.createRoot;
    } catch { /* 忽略，尝试旧版 react-dom */ }
    if (!createRoot) {
      try {
        const rd = require('react-dom');
        if (rd && typeof rd.createRoot === 'function') createRoot = rd.createRoot;
        else if (rd && typeof rd.render === 'function') legacyRender = rd.render;
      } catch { /* 宿主未暴露 react-dom，仅支持作为 React 函数组件返回元素树 */ }
    }

    /** 插件在 DSH 里的命名空间（要和 config.json 对应的那个一致） */
    const NS = 'dsh-memory-maint';

    /**
     * 轻量元数据覆盖表。漏写不影响渲染——没写到的键会自动按值类型兜底。
     */
  const UI_META = {
    // ---- 三个大分组标题 ----
    _groups: [
      { id: 'basic', title: '平时怎么用（常用开关）', sections: ['agent', 'start', 'tools'], open: true },
      { id: 'danger', title: '备份存放位置（改错会丢备份）', sections: ['backup', 'paths'], open: true, danger: true },
      { id: 'advanced', title: '项目资料文件夹（平时不用动）', sections: ['assets'], open: false },
    ],

    // ---- 七个小段的中文标题 ----
    _sections: {
      agent: '助手称呼',
      start: '每次干活前的提醒',
      tools: '功能开关',
      backup: '记忆备份',
      paths: '备份与记录存放位置',
      assets: '各项目资料文件夹',
      selftest: '内部自检名单',
    },

    // ---- 助手称呼 ----
    'agent.name': {
      label: '助手的名字',
      help: '生成备份和恢复说明时会用到这个称呼，不填默认叫「鱼」。想给助手换称呼时再改。',
    },

    // ---- 每次干活前的提醒 ----
    'start.expandOnPyChanges': {
      label: '改了工具代码时，展开开工检查单',
      help: '打开：发现工具代码有没保存的改动时，自动列出四问五思提醒，防改坏东西；关闭：只给一句简短提示。建议一直开着。',
    },
    'start.expandOnDocsOnly': {
      label: '只改了文档时，也展开开工检查单',
      help: '打开：哪怕只改了笔记或说明文字，也弹出完整检查单；关闭：改文档时不打扰。平时关着就行。',
    },
    'start.timeoutSeconds': {
      label: '开工检查最多等几秒',
      help: '超过这个秒数还没查完就自动跳过，防止卡住聊天。电脑慢、经常超时的话改大一点（比如 20）。',
    },
    'start.showTodoCount': {
      label: '开工时顺便报待办条数',
      help: '打开：每次开工提醒里顺带告诉你还有几件事没做完；关闭：不显示。嫌啰嗦再关。',
    },
    'start.showAssets': {
      label: '开工时列出手头项目资料',
      help: '打开：开工提醒里带上你登记的项目文件夹位置，方便顺手查；关闭：不列出。',
    },
    'start.checklist': {
      label: '开工检查单文件名',
      help: '决定开工时读哪份提醒清单，留空默认用 start-checklist.md。除非你想另换一份清单，否则不用改。',
    },

    // ---- 记忆备份（高危） ----
    'backup.exportDir': {
      label: '纯文本记忆导出位置',
      danger: true,
      help: '把记忆导成普通文本存到哪里（用来救命，软件坏了也能直接打开看）。留空存在默认位置，想换盘存放时再改。',
    },
    'backup.targets': {
      label: '备份副本存到哪几个文件夹',
      danger: true,
      help: '一行填一个文件夹，填几个就会自动存几份（建议填不同硬盘，防止一块盘坏了全丢）。写错会导致备份失败，点旁边按钮选最稳妥。',
    },

    // ---- 备份与记录存放位置（高危） ----
    'paths.archives': {
      label: '长期归档文件夹',
      danger: true,
      help: '存放历史归档和双盘副本的文件夹，一行一个。换硬盘或把归档搬家时再改，平时别动。',
    },
    'paths.snapshotDir': {
      label: '整包快照文件夹',
      danger: true,
      help: '每天凌晨自动打包的完整快照放哪里。路径写错会存不进也查不到快照，搬家时再改。',
    },
    'paths.historyDir': {
      label: '历史记忆库文件夹',
      danger: true,
      help: '用来存放过去几十份历史记忆库，误删误改时靠这里找回。除非把备份挪了地方，否则不要改。',
    },
    'paths.backupLog': {
      label: '备份记录文件位置',
      danger: true,
      help: '记录每天备份成没成功的日志路径，提醒程序靠它判断备份有没有断。写错会误报备份超时。',
    },

    // ---- 项目资料与内部名单 ----
    assets: {
      label: '项目资料文件夹',
      help: '登记每个项目对应的资料文件夹位置，开工提醒时会顺手列出来。新增或挪动项目目录时再改。',
    },
    'assets._hiddenIfEmpty': { hidden: true },
    'selftest.legacy': {
      label: '旧工具自检名单',
      hidden: true,
      help: '内部用来核对老功能有没有跑坏的名单，平时自动隐藏，不需要手动修改。',
    },
    'selftest._legacyCount': { hidden: true },

    // ---- 功能开关 ----
    'tools.mem_day': {
      label: '每日提醒与开工检查',
      help: '打开：助手能每天帮你看"今天该做什么"、开工提醒和到期约定；关闭：停用这组功能。建议一直开着。',
    },
    'tools.mem_maint': {
      label: '记忆整理与清理',
      help: '打开：助手能帮你查重、找互相打架的旧记忆、归档过时内容；关闭：停用整理功能。建议一直开着。',
    },
    'tools.mem_query': {
      label: '深度查找记忆',
      help: '打开：普通查找不够用时，助手能按项目、按文件或顺藤摸瓜深挖相关记忆；关闭：只留基础查找。建议一直开着。',
    },
    'tools.mem_backup': {
      label: '备份与恢复救生工具',
      help: '打开：允许助手导出纯文本和重建记忆库；关闭：隐藏这组功能。请先把上面的备份路径填好再打开，否则点它不会干活。',
    },
  };

    /* ------------------------------------------------------------------ */
    /* 小工具与展示组件                                                    */
    /* ------------------------------------------------------------------ */

    function Muted({ text }) {
      return h('div', { style: { color: '#888', fontSize: '12px', margin: '2px 0 8px' } }, text);
    }

    function WarnBox({ text }) {
      return h(
        'div',
        {
          style: {
            background: '#fff4e5',
            border: '1px solid #ffb74d',
            borderRadius: '4px',
            padding: '8px 10px',
            margin: '8px 0',
            fontSize: '13px',
            color: '#7a4b00',
          },
        },
        text
      );
    }

    /** 值 → 一句人话（显示"当前值"用，防手滑） */
    function preview(v) {
      if (Array.isArray(v)) return v.length ? v.join(' , ') : '（空）';
      if (v && typeof v === 'object') return JSON.stringify(v);
      return String(v);
    }

    /** 从 describe() 返回值中提取本插件的 nsRow */
    const CONFIG_API = 'http://127.0.0.1:19527/config';

// 2026-11-30：路径类字段在保存前探一下（盘符/父目录不存在就警告）。
// 依据：自用验证时用户填了两个不存在的路径（含不存在的盘符），设置页照单全收、
// 没有任何提示，直到真备份时才报错。目标目录不存在不算错（备份脚本自己会建），
// 只有盘符或父目录不存在才会必然失败。
const PATH_FIELDS = new Set([
  'backup.targets', 'backup.exportDir',
  'paths.archives', 'paths.snapshotDir', 'paths.historyDir', 'paths.backupLog',
]);
// 这些是**目录**字段：目标目录不存在时给轻提示（防手滑拼错）。
// paths.backupLog 是文件，首次运行前本来就不存在，不做这条检查。
const DIR_FIELDS = new Set([
  'backup.targets', 'backup.exportDir',
  'paths.archives', 'paths.snapshotDir', 'paths.historyDir',
]);
function isPathField(fullKey) {
  if (PATH_FIELDS.has(fullKey)) return true;
  if (fullKey.startsWith('assets.')) {
    const sub = fullKey.slice('assets.'.length);
    return !!sub && !sub.startsWith('_');
  }
  return false;
}
  const CHECKLIST_API = 'http://127.0.0.1:19527/checklist';

  /** 读 JSON 前先看 content-type：端口被别的程序占了会返回 HTML，直接 .json() 的报错会误导人 */
  async function safeJson(resp) {
    const ct = resp.headers.get('content-type') || '';
    if (!ct.includes('application/json')) {
      throw new Error('接口返回的不是 JSON（可能是 19527 端口被其他程序占用）');
    }
    return resp.json();
  }

  /* ------------------------------------------------------------------ */
  /* 设置页数据来自本地回环 HTTP（2026-11-28 改）                         */
  /*                                                                     */
  /* 原来走 remote.settings.describe()，但这个宿主（dsh 0.1.7）不认第三方 */
  /* 插件的 Config，describe 里永远没有本插件。插件服务端自己起了个只监听 */
  /* 127.0.0.1 的接口，直接读写 config.json，前端 fetch 它即可。          */
    /* ------------------------------------------------------------------ */
  /* 字段标签 + 问号气泡（悬浮查看 / 点击固定 / 点外或按 Esc 收起）       */
  /* ------------------------------------------------------------------ */

  function FieldLabel({ text, help, danger, extra, prefix, noBottomMargin }) {
    const [open, setOpen] = useState(false);
    const [pinned, setPinned] = useState(false);
    const btnRef = useRef(null);
    const bubbleRef = useRef(null);

    useEffect(() => {
      if (!open && !pinned) return;
      const onDocMouseDown = (e) => {
        const inBtn = btnRef.current && btnRef.current.contains(e.target);
        const inBubble = bubbleRef.current && bubbleRef.current.contains(e.target);
        if (!inBtn && !inBubble) {
          setPinned(false);
          setOpen(false);
        }
      };
      const onDocKeyDown = (e) => {
        if (e.key === 'Escape') {
          setPinned(false);
          setOpen(false);
        }
      };
      document.addEventListener('mousedown', onDocMouseDown);
      document.addEventListener('keydown', onDocKeyDown);
      return () => {
        document.removeEventListener('mousedown', onDocMouseDown);
        document.removeEventListener('keydown', onDocKeyDown);
      };
    }, [open, pinned]);

    const helpText = typeof help === 'string' ? help.trim() : '';

    const onToggleClick = (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (pinned) {
        setPinned(false);
        setOpen(false);
      } else {
        setPinned(true);
        setOpen(true);
      }
    };

    const labelContent = prefix
      ? h(
          'label',
          { style: { display: 'inline-flex', alignItems: 'center', gap: '8px', cursor: 'pointer' } },
          prefix,
          h('span', null, text)
        )
      : h('span', null, text);

    return h(
      'div',
      {
        // onMouseLeave 挂在外层：气泡是这个 div 的子元素，鼠标移向气泡不算离开
        onMouseLeave: () => { if (!pinned) setOpen(false); },
        style: {
          position: 'relative',
          display: 'flex',
          alignItems: 'center',
          gap: '6px',
          flexWrap: 'wrap',
          marginBottom: noBottomMargin ? '0' : '4px',
        },
      },
      labelContent,
      helpText
        ? h(
            'button',
            {
              ref: btnRef,
              type: 'button',
              // 不设 title：原生 tooltip 会和我们的黑气泡叠成两个（用户 2026-11-28 实测）
              'aria-label': text + ' 说明',
              'aria-expanded': open,
              onMouseEnter: () => { if (!pinned) setOpen(true); },
              onClick: onToggleClick,
              style: {
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                width: '16px',
                height: '16px',
                padding: 0,
                borderRadius: '50%',
                border: pinned ? '1px solid #666' : '1px solid #bbb',
                background: open ? '#eee' : 'transparent',
                color: pinned ? '#333' : '#777',
                fontSize: '11px',
                lineHeight: '1',
                cursor: 'pointer',
                flexShrink: 0,
              },
            },
            '?'
          )
        : null,
      extra || null,
      danger
        ? h('span', { style: { color: '#d32f2f', fontSize: '12px' } }, '⚠ 路径')
        : null,
      helpText && open
        // 2026-11-29：外面套一层透明容器，专门盖住按钮和气泡之间的 4px 缝。
        // 原来气泡是 top:calc(100% + 4px)，整块在父元素之外 ——
        // 鼠标从 ? 移向气泡要穿过那 4px，途中已经"离开"外层 div，
        // 触发 onMouseLeave（未 pinned 时）→ 气泡闪退。
        // 现在用 paddingTop:4px 把缝纳入气泡命中区，视觉上完全不变（padding 是透明的）。
        ? h(
            'div',
            {
              ref: bubbleRef,
              style: {
                position: 'absolute',
                left: 0,
                top: '100%',
                paddingTop: '4px',
                zIndex: 9999,
              },
            },
            h(
              'div',
              {
                role: 'tooltip',
                style: {
                  width: 'max-content',
                  maxWidth: 'min(360px, 100%)',
                  padding: '8px 10px',
                  borderRadius: '6px',
                  background: '#2c2c2c',
                  color: '#fff',
                  fontSize: '12px',
                  lineHeight: '1.5',
                  fontWeight: '400',
                  boxShadow: '0 4px 12px rgba(0, 0, 0, 0.2)',
                  whiteSpace: 'normal',
                  wordBreak: 'break-word',
                },
              },
              helpText
            )
          )
        : null
    );
  }

  /**
   * 路径字段的提醒文案（保存时 + 页面加载时共用）。
   * 2026-11-30：抽出来是因为提醒不能只在"刚保存"那一刻存在——
   * 配置里真存了坏路径时，重开设置页也要看得见。
   * 返回空串 = 没问题；探测本身失败也返回空串（不打扰用户）。
   */
  async function checkPathWarn(fullKey, list) {
    try {
      const cr = await fetch(CONFIG_API.replace(/\/config$/, '/check-paths'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: list }),
      });
      const cd = await safeJson(cr);
      // 文案分三类：盘符不存在 / 父目录不存在 / 目标目录尚不存在（仅目录字段，轻提示防拼错）
      const isDirField = DIR_FIELDS.has(fullKey) || fullKey.startsWith('assets.');
      const bad = ((cd && cd.results) || []).filter((x) => {
        if (x.malformed) return true;
        if (!x.driveOk || !x.parentOk) return true;
        return isDirField && !x.relative && !x.exists;
      });
      if (!bad.length) return '';
      return bad.map((x) => {
        if (x.malformed) return '「' + x.path + '」看起来把多个路径写在一个格里了，请一行一个';
        if (!x.driveOk) return '「' + x.path + '」盘符不存在';
        if (!x.parentOk) return '「' + x.path + '」父目录不存在';
        return '「' + x.path + '」目标目录尚不存在，请确认未拼错';
      }).join('；');
    } catch (e) {
      return '';   // 检查本身失败不阻塞任何事
    }
  }

  function FieldRow({ fullKey, fieldKey, value, onCommit, onPickDir, canPickDir }) {
    const meta = UI_META[fullKey] || {};

    // 文本 / 数字 / 数组控件用本地草稿态，失焦（onBlur）或回车时才提交
    const toDraft = (v) => {
      if (Array.isArray(v)) return v.join('\n');
      if (typeof v === 'number') return String(v);
      if (typeof v === 'string') return v;
      return '';
    };

    const [draft, setDraft] = useState(() => toDraft(value));

    useEffect(() => {
      setDraft(toDraft(value));
    }, [value]);

    // 2026-11-30：路径类字段的提醒就挂在这个字段上方。
    // 页面顶部状态条离得太远——用户改到第 8 个字段时它早滚出视野了。
    // 完全在组件内部实现（由 onCommit 返回值带回），不跨作用域。
    const [warn, setWarn] = useState('');
    const warnEl = warn
      ? h(
          'div',
          {
            style: {
              margin: '0 0 6px 0',
              padding: '6px 10px',
              borderLeft: '3px solid #e6a23c',
              background: '#fdf6ec',
              color: '#a06a00',
              fontSize: '12px',
              lineHeight: '1.6',
            },
          },
          '⚠ ' + warn
        )
      : null;

    // 2026-11-30（用户要求补齐）：挂载和值变化时自检一次。
    // 提醒只在"刚保存"那一刻存在的话，配置里真存了坏路径、重开页面就看不见了。
    const valueKey = JSON.stringify(value);
    useEffect(() => {
      if (!isPathField(fullKey)) return undefined;
      const list = (Array.isArray(value) ? value : [value])
        .map((v) => String(v == null ? '' : v).trim())
        .filter(Boolean);
      if (!list.length) { setWarn(''); return undefined; }
      let alive = true;
      checkPathWarn(fullKey, list)
        .then((w) => { if (alive) setWarn(w); })
        .catch(() => { /* 自检失败不打扰用户 */ });
      return () => { alive = false; };
    }, [fullKey, valueKey]);

    if (meta.hidden) return null;
    if (fieldKey.startsWith('_') && fieldKey !== '_comment') return null;

    // 内部自检名单不给用户看（2026-11-28：用户看到「内部自检名单」下面一行小字，反馈"是调试项吗"）
    if (fullKey === 'selftest.legacy' || fullKey === 'selftest._legacyCount') return null;

    const label = meta.label || fieldKey;
    const rowStyle = { margin: '10px 0' };

    // ---- 1. bool → 复选框（即时提交）----
    if (typeof value === 'boolean') {
      return h(
        'div',
        { style: rowStyle },
        h(FieldLabel, {
          text: label,
          help: meta.help,
          noBottomMargin: true,
          prefix: h('input', {
            type: 'checkbox',
            checked: value,
            onChange: (e) => onCommit(fullKey, e.target.checked),
          }),
        })
      );
    }

    // ---- 2. number → 数字框（失焦或回车提交）----
    if (typeof value === 'number') {
      const commitNumber = () => {
        const n = Number(draft);
        if (Number.isFinite(n) && n !== value) onCommit(fullKey, n);
      };
      return h(
        'div',
        { style: rowStyle },
        h(FieldLabel, { text: label, help: meta.help }),
        h('input', {
          type: 'number',
          value: draft,
          style: { width: '120px' },
          onChange: (e) => setDraft(e.target.value),
          onBlur: commitNumber,
          onKeyDown: (e) => { if (e.key === 'Enter') commitNumber(); },
        })
      );
    }

    // ---- 3. string → 文本框（失焦或回车提交，危险路径带提示与浏览按钮）----
    if (typeof value === 'string') {
      const commitString = async () => {
        if (draft !== value) {
          const r = await onCommit(fullKey, draft);
          if (r === false) { setDraft(toDraft(value)); setWarn(''); }   // 写失败就回滚显示
          else setWarn(r && r.warn ? r.warn : '');                      // 有提醒就贴字段上方
        }
      };
      return h(
        'div',
        { style: rowStyle },
        warnEl,
        h(FieldLabel, { text: label, help: meta.help, danger: meta.danger }),
        h('input', {
          type: 'text',
          value: draft,
          style: { width: '100%', boxSizing: 'border-box' },
          onChange: (e) => setDraft(e.target.value),
          onBlur: commitString,
          onKeyDown: (e) => { if (e.key === 'Enter') commitString(); },
        }),
        meta.danger
          ? h(
              'button',
              {
                type: 'button',
                disabled: !canPickDir,
                title: canPickDir ? '选择本地目录' : '当前宿主未提供目录选择服务，请手动输入路径',
                style: {
                  padding: '2px 8px',
                  marginTop: '4px',
                  fontSize: '12px',
                  cursor: canPickDir ? 'pointer' : 'not-allowed',
                  opacity: canPickDir ? 1 : 0.5,
                  whiteSpace: 'nowrap',
                },
                onClick: async () => {
                  if (!canPickDir || !onPickDir) return;
                  try {
                    const picked = await onPickDir();
                    if (picked) {
                      setDraft(picked);
                      if (picked !== value) {
                        const r = await onCommit(fullKey, picked);
                        if (r === false) { setDraft(toDraft(value)); setWarn(''); }
                        else setWarn(r && r.warn ? r.warn : '');
                      }
                    }
                  } catch { /* 用户取消，不算错误 */ }
                },
              },
              '浏览…'
            )
          : null,
        h('div', { style: { color: '#999', fontSize: '11px', marginTop: '2px' } }, '当前：' + preview(value))
      );
    }

    // ---- 4. array → 多行文本（一行一个，失焦提交）----
    if (Array.isArray(value)) {
      const commitArray = async () => {
        const arr = draft.split('\n').map((x) => x.trim()).filter((x) => x !== '');
        if (arr.join('\n') !== value.join('\n')) {
          const r = await onCommit(fullKey, arr);
          if (r === false) { setDraft(toDraft(value)); setWarn(''); }
          else setWarn(r && r.warn ? r.warn : '');
        }
      };
      return h(
        'div',
        { style: rowStyle },
        warnEl,
        h(FieldLabel, {
          text: label,
          help: meta.help,
          danger: meta.danger,
          extra: h('span', { style: { color: '#999', fontSize: '11px' } }, '(' + value.length + ' 项，一行一个)'),
        }),
        h('textarea', {
          rows: Math.min(8, Math.max(2, value.length + 1)),
          value: draft,
          style: { width: '100%', boxSizing: 'border-box', fontFamily: 'monospace', fontSize: '12px' },
          onChange: (e) => setDraft(e.target.value),
          onBlur: commitArray,
        }),
        meta.danger
          ? h(
              'button',
              {
                type: 'button',
                disabled: !canPickDir,
                title: canPickDir ? '选一个目录，追加到列表末尾' : '当前宿主未提供目录选择服务，请手动输入路径',
                style: {
                  padding: '2px 8px',
                  marginTop: '4px',
                  fontSize: '12px',
                  cursor: canPickDir ? 'pointer' : 'not-allowed',
                  opacity: canPickDir ? 1 : 0.5,
                  whiteSpace: 'nowrap',
                },
                onClick: async () => {
                  if (!canPickDir || !onPickDir) return;
                  try {
                    const picked = await onPickDir();
                    if (!picked) return;
                    // 数组是"一行一个"，追加到末尾并立即提交
                    const cur = draft.split('\n').map((x) => x.trim()).filter((x) => x !== '');
                    if (cur.includes(picked)) return;   // 已经有就不重复加
                    const next = cur.concat([picked]);
                    setDraft(next.join('\n'));
                    const r = await onCommit(fullKey, next);
                    if (r === false) { setDraft(toDraft(value)); setWarn(''); }
                    else setWarn(r && r.warn ? r.warn : '');
                  } catch { /* 用户取消，不算错误 */ }
                },
              },
              '浏览添加…'
            )
          : null
      );
    }

    // ---- 5. object → 只读 JSON ----
    if (value && typeof value === 'object') {
      return h(
        'div',
        { style: rowStyle },
        h(FieldLabel, {
          text: label,
          help: meta.help,
          extra: h('span', { style: { color: '#999', fontSize: '11px' } }, '(只读 JSON)'),
        }),
        h('textarea', {
          rows: 6,
          readOnly: true,
          value: JSON.stringify(value, null, 2),
          style: { width: '100%', boxSizing: 'border-box', fontFamily: 'monospace', fontSize: '12px', background: '#f7f7f7' },
        })
      );
    }

    // ---- null / undefined → 显示但不能编辑 ----
    return h(
      'div',
      { style: rowStyle },
      h(FieldLabel, { text: label, help: meta.help }),
      h(Muted, { text: '当前是空值（' + preview(value) + '），暂时不支持在这里新建' })
    );
  }

/*
 * assets 段的「+ 添加项目」行（2026-11-29，#24）。
 *
 * 为什么需要它：对象类型的段只渲染「已存在的键」，用户没法新增项目。
 * 后端 writeConfigByPath 本来就能建新键，所以这里只要把名字提交上去。
 */
function AddAssetRow({ fullPrefix, existingKeys, onCommit }) {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [hint, setHint] = useState('');

  const submit = async () => {
    const key = name.trim();
    if (!key) { setHint('先输入项目名'); return; }
    if (key.startsWith('_')) { setHint('不能用下划线开头（那是内部键）'); return; }
    if (existingKeys.indexOf(key) >= 0) { setHint('这个名字已经有了'); return; }
    setBusy(true);
    setHint('');
    // 值先给空字符串：路径为空的条目在读取时会被忽略，不会误显示一个假目录
    const ok = await onCommit(fullPrefix + '.' + key, '');
    setBusy(false);
    if (ok) { setName(''); setHint('已添加，接着填路径'); }
    else { setHint('保存失败，看上方提示'); }
  };

  return h(
    'div',
    { style: { display: 'flex', alignItems: 'center', gap: '8px', marginTop: '6px', paddingLeft: '4px', flexWrap: 'wrap' } },
    h('input', {
      type: 'text',
      value: name,
      placeholder: '新项目名',
      disabled: busy,
      onChange: (e) => { setName(e.target.value); setHint(''); },
      onKeyDown: (e) => { if (e.key === 'Enter') submit(); },
      style: {
        width: '160px', padding: '4px 8px', fontSize: '12px',
        border: '1px solid #ccc', borderRadius: '4px', background: '#fff',
      },
    }),
    h('button', {
      type: 'button',
      disabled: busy,
      onClick: submit,
      style: {
        padding: '4px 10px', fontSize: '12px', cursor: busy ? 'default' : 'pointer',
        border: '1px solid #bbb', borderRadius: '4px', background: busy ? '#f0f0f0' : '#fff',
      },
    }, busy ? '添加中…' : '+ 添加项目'),
    hint ? h('span', { style: { fontSize: '11px', color: '#888' } }, hint) : null
  );
}

function GroupDetails({ group, cfg, onCommit, onPickDir, canPickDir }) {
      const [isOpen, setIsOpen] = useState(Boolean(group.open));
      // selftest 是给开发者看的内部自检，不进设置页（2026-11-28 用户反馈）
    const secs = group.sections.filter((s) => cfg[s] !== undefined && s !== 'selftest');
      if (!secs.length) return null;

      return h(
        'details',
        {
          open: isOpen,
          onToggle: (e) => setIsOpen(e.currentTarget.open),
          style: { marginBottom: '12px' },
        },
        h(
          'summary',
          { style: { cursor: 'pointer', fontWeight: '600', padding: '6px 0', fontSize: '15px' } },
          group.title
        ),
        group.danger
          ? h(WarnBox, { text: '⚠ 路径写错会导致备份静默失效。改之前先确认目录真的存在。' })
          : null,
        secs.map((secName) => {
          const secData = cfg[secName];
          const isPlainObj = secData && typeof secData === 'object' && !Array.isArray(secData);

          return h(
            'div',
            { key: secName, style: { margin: '14px 0 18px', paddingLeft: '4px' } },
            h('div', { style: { fontWeight: '600', marginBottom: '2px', color: '#333' } }, (UI_META._sections && UI_META._sections[secName]) || secName),
            isPlainObj && typeof secData._comment === 'string'
              ? h(Muted, { text: secData._comment })
              : null,
            isPlainObj
              ? h(
                  'div',
                  null,
                  Object.entries(secData)
                    .filter(([k]) => k !== '_comment')
                    .map(([k, v]) =>
                      h(FieldRow, {
                        key: secName + '.' + k,
                        fullKey: secName + '.' + k,
                        fieldKey: k,
                        value: v,
                        onCommit,
                        onPickDir,
                        canPickDir,
                      })
                    ),
                  // assets 段额外给一个「添加项目」入口（#24：对象段原来只能改不能加）
                  secName === 'assets'
                    ? h(AddAssetRow, {
                        fullPrefix: 'assets',
                        existingKeys: Object.keys(secData).filter((k) => !k.startsWith('_')),
                        onCommit,
                      })
                    : null
                )
              : h(FieldRow, {
                  key: secName,
                  fullKey: secName,
                  fieldKey: secName,
                  value: secData,
                  onCommit: () => {},
                  onPickDir,
                  canPickDir,
                }),
          // 开工清单紧跟在 start 段下面（它是 start 的行为说明）
          secName === 'start' ? h(ChecklistSection, { key: 'checklist' }) : null
          );
        })
      );
    }

    /* ------------------------------------------------------------------ */
    /* 主设置页 React 组件                                                 */
    /* ------------------------------------------------------------------ */

  
  /* ------------------------------------------------------------------ */
  /* 开工清单编辑器（四问五思，用户自己写规则）                          */
  /* ------------------------------------------------------------------ */

  function ChecklistSection() {
    const [open, setOpen] = useState(false);
    const [loading, setLoading] = useState(false);
    const [text, setText] = useState('');
    const [draft, setDraft] = useState('');
    const [file, setFile] = useState('');
    const [isDefault, setIsDefault] = useState(false);
    const [msg, setMsg] = useState(null);   // { type: 'ok' | 'err' | 'warn', text }

    const load = async () => {
      setLoading(true);
      try {
        const resp = await fetch(CHECKLIST_API);
        const data = await safeJson(resp);
        if (!resp.ok || !data.ok) throw new Error((data && data.error) || ('HTTP ' + resp.status));
        setText(data.text || '');
        setDraft(data.text || '');
        setFile(data.file || '');
        setIsDefault(Boolean(data.isDefault));
        setMsg(null);
      } catch (e) {
        setMsg({ type: 'err', text: '读取开工清单失败：' + (e && e.message ? e.message : String(e)) });
      } finally {
        setLoading(false);
      }
    };

    const onToggle = (e) => {
      const nowOpen = e.currentTarget.open;
      setOpen(nowOpen);
      if (nowOpen && text === '' && !loading) load();
    };

    const save = async () => {
      // 温和提醒：格式可能写坏，但不阻止保存
      const warnings = [];
      if (!/^##\s+/m.test(draft)) warnings.push('没有 "## 标题" 行，开工时会把整段当成一条打印');
      if (!draft.trim()) warnings.push('内容是空的');
      try {
        const resp = await fetch(CHECKLIST_API, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: draft }),
        });
        const data = await safeJson(resp);
        if (!resp.ok || !data.ok) throw new Error((data && data.error) || ('HTTP ' + resp.status));
        setText(draft);
        setIsDefault(false);   // 文件已经写盘了，别再挂着"还没有自己的清单文件"
        if (data.file) setFile(data.file);
        setMsg({
          type: warnings.length ? 'warn' : 'ok',
          text: (warnings.length ? '⚠ ' + warnings.join('；') + '。' : '') + '已保存，下次 mem.py start 生效（不用重启）',
        });
      } catch (e) {
        setMsg({ type: 'err', text: '保存失败：' + (e && e.message ? e.message : String(e)) });
      }
    };

    const msgStyle = msg
      ? {
          padding: '6px 10px',
          margin: '8px 0',
          borderRadius: '4px',
          fontSize: '12px',
          background: msg.type === 'err' ? '#fdecea' : msg.type === 'warn' ? '#fff8e1' : '#edf7ed',
          color: msg.type === 'err' ? '#b71c1c' : msg.type === 'warn' ? '#8d6e00' : '#1e4620',
        }
      : null;

    return h(
      'details',
      { open, onToggle, style: { marginBottom: '12px' } },
      h(
        'summary',
        { style: { cursor: 'pointer', fontWeight: '600', padding: '6px 0', fontSize: '15px' } },
        '开工清单（四问五思）'
      ),
      h(Muted, {
        text: '格式：## 开头是分组标题，> 开头是说明（不打印），其它非空行是一条。改完下次 mem.py start 生效。',
      }),
      loading ? h(Muted, { text: '正在读取…' }) : null,
      msg ? h('div', { style: msgStyle }, msg.text) : null,
      isDefault
        ? h(WarnBox, { text: '当前还没有自己的清单文件，下面是内置默认。改完点保存就会写成你自己的。' })
        : null,
      h('textarea', {
        value: draft,
        rows: 14,
        spellCheck: false,
        style: {
          width: '100%',
          boxSizing: 'border-box',
          fontFamily: 'monospace',
          fontSize: '12px',
          lineHeight: '1.5',
          margin: '8px 0',
        },
        onChange: (e) => setDraft(e.target.value),
      }),
      h(
        'div',
        { style: { display: 'flex', gap: '8px', alignItems: 'center' } },
        h(
          'button',
          { type: 'button', onClick: save, style: { padding: '4px 14px', cursor: 'pointer' } },
          '保存'
        ),
        h(
          'button',
          { type: 'button', onClick: () => setDraft(text), style: { padding: '4px 10px', cursor: 'pointer' } },
          '撤销改动'
        ),
        file ? h('span', { style: { color: '#999', fontSize: '11px' } }, '文件：' + file) : null
      )
    );
  }

  function SettingsPage({ pickDirectory }) {
    const [loading, setLoading] = useState(true);
    const [errorMsg, setErrorMsg] = useState(null);
    const [cfg, setCfg] = useState(null);
    const [cfgFile, setCfgFile] = useState('');
    const [status, setStatus] = useState(null); // { type: 'ok' | 'err', text } | null

    const queueRef = useRef(Promise.resolve());
    const timerRef = useRef(null);

    // 目录选择（宿主 uiWorkspace 服务；拿不到就降级为不可用）
    const canPickDir = typeof pickDirectory === 'function' && pickDirectory !== null;
    const onPickDir = canPickDir
      ? async () => {
          try {
            const picked = await pickDirectory();
            return typeof picked === 'string' ? picked : '';
          } catch {
            return '';   // 用户取消，不算错误
          }
        }
      : null;

    const showStatus = useCallback((type, text) => {
      if (timerRef.current) clearTimeout(timerRef.current);
      setStatus({ type, text });
      if (type === 'ok') {
        timerRef.current = setTimeout(() => setStatus(null), 2500);
      }
    }, []);

    useEffect(() => {
      return () => {
        if (timerRef.current) clearTimeout(timerRef.current);
      };
    }, []);

    // 初次加载配置（走本地 HTTP，不依赖 remote.settings.describe）
    useEffect(() => {
      let cancelled = false;
      (async () => {
        try {
          const resp = await fetch(CONFIG_API);
          const data = await safeJson(resp);
          if (cancelled) return;

          if (!resp.ok || !data || !data.ok || !data.config || typeof data.config !== 'object') {
            const msg = '读取配置失败：' + (data && data.error ? data.error : ('HTTP ' + resp.status));
            console.warn('[dsh-memory-maint]', msg, data);
            setErrorMsg(msg);
            setLoading(false);
            return;
          }

          const secNames = Object.keys(data.config).filter((k) => k !== '_comment');
          if (!secNames.length) {
            setErrorMsg('配置对象为空。实际键：[' + Object.keys(data.config).join(', ') + ']');
            setLoading(false);
            return;
          }

          setCfg(data.config);
          if (data.file) setCfgFile(data.file);
          setLoading(false);
        } catch (e) {
          if (cancelled) return;
          const msg = e && e.message ? e.message : String(e);
          console.error('[dsh-memory-maint] 请求本地配置接口失败', e);
          setErrorMsg(
            '无法连接本地配置接口（' + CONFIG_API + '）：' + msg +
            '。若已重启宿主仍报错，请打开 DevTools 看是否报 CSP（Refused to connect）。'
          );
          setLoading(false);
        }
      })();

      return () => { cancelled = true; };
    }, []);

    // 串行写队列（POST 写回磁盘 config.json，服务端 1 秒轮询自动热生效）
    const handleCommit = useCallback(
      (fullKey, newValue) => {
        // ⚠ 返回 Promise<boolean>：成功后 true、失败 false。
        // FieldRow 靠它决定要不要把草稿态回滚（否则界面显示的和磁盘不一致）。
        const task = queueRef.current.then(async () => {
          const path = fullKey.split('.');
          try {
            // 2026-11-30：路径类字段先探一下——有问题只警告，不阻止保存
            let warnText = '';
            if (isPathField(fullKey)) {
              const list = (Array.isArray(newValue) ? newValue : [newValue])
                .map((v) => String(v == null ? '' : v).trim()).filter(Boolean);
              if (list.length) warnText = await checkPathWarn(fullKey, list);
            }
            const resp = await fetch(CONFIG_API, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ path, value: newValue }),
            });
            const data = await safeJson(resp);
            if (!resp.ok || !data || !data.ok) {
              throw new Error((data && data.error) || ('HTTP ' + resp.status));
            }
            if (data.config) setCfg(data.config);
            console.info('[dsh-memory-maint] 配置已写入', fullKey, '=', newValue);
            if (warnText) showStatus('warn', '已保存，但路径有提醒（看该字段上方）');
            else showStatus('ok', '已保存：' + fullKey);
            // 带回去，让 FieldRow 显示在自己上方
            return { ok: true, warn: warnText || '' };
          } catch (e) {
            const msg = e && e.message ? e.message : String(e);
            console.error('[dsh-memory-maint] 写入失败', fullKey, e);
            showStatus('err', '写入失败（' + fullKey + '）：' + msg);
            return false;
          }
        });
        // 队列本身不允许 reject，否则后续写会全部卡住
        queueRef.current = task.then(() => undefined);
        return task;
      },
      [showStatus]
    );

    // 计算分组（未归组的段自动补进"其他"）
    const groups = [];
    if (cfg) {
      const baseGroups = UI_META._groups.map((g) => ({ ...g }));
      const inGroup = new Set(baseGroups.flatMap((g) => g.sections));
      const secNames = Object.keys(cfg).filter((k) => k !== '_comment');
      const leftover = secNames.filter((s) => !inGroup.has(s));
      if (leftover.length) {
        baseGroups.push({ id: 'other', title: '其他', sections: leftover, open: true });
      }
      groups.push(...baseGroups);
    }

    return h(
      'div',
      null,
      h('h2', { style: { margin: '0 0 4px' } }, '记忆维护'),
      h(Muted, {
        text: '这些是 dsh-memory-maint 的本地配置，改完即时生效（不用重启）。' +
              (cfgFile ? ' 文件：' + cfgFile : ''),
      }),
      status
        ? h(
            'div',
            {
              style: {
                padding: '6px 10px',
                margin: '8px 0',
                borderRadius: '4px',
                fontSize: '12px',
                background: status.type === 'err' ? '#fdecea' : '#edf7ed',
                color: status.type === 'err' ? '#b71c1c' : '#1e4620',
              },
            },
            status.text
          )
        : null,
      loading ? h(Muted, { text: '正在加载配置...' }) : null,
      errorMsg ? h(WarnBox, { text: errorMsg }) : null,
      cfg
        ? groups.map((g) =>
            h(GroupDetails, {
              key: g.id,
              group: g,
              cfg,
              onCommit: handleCommit,
              onPickDir,
              canPickDir,
            })
          )
        : null
    );
  }

  // 2026-11-28：不再依赖 remote.settings（走本地 HTTP）
  const inject = ['slots', 'uiWorkspace'];

    function apply(ctx) {
      const slots = ctx.get ? ctx.get('slots') : ctx.slots;
      // 目录选择：桌面端优先用 globalThis.__DSH_DIRECTORY_PICKER__.pick()（这是
      // @deepseek-ai/dsh-client-ui-directory-picker 官方实现里的写法），浏览器端兜底 uiWorkspace。
      // 2026-11-28：用户实测「按钮能点但不弹窗」，怀疑桌面端走的是全局那个。
      const desktopPicker = globalThis.__DSH_DIRECTORY_PICKER__;
      const uiWorkspace = ctx.uiWorkspace;
      let pickDirectory = null;
      if (desktopPicker && typeof desktopPicker.pick === 'function') {
        pickDirectory = () => desktopPicker.pick();
      } else if (uiWorkspace && typeof uiWorkspace.pickDirectory === 'function') {
        pickDirectory = uiWorkspace.pickDirectory.bind(uiWorkspace);
      }

      if (!slots) {
        console.warn('[dsh-memory-maint] 前端缺少 slots 服务，设置页不加载');
        return;
      }

      let disposeSlot = null;
      const mountedRoots = new WeakMap();

      /**
       * 双形态兼容入口组件：
       * 1. React 函数组件形态（DSH 真实形态）：返回 React 元素树
       * 2. 原生 DOM 容器形态：若宿主传入 HTMLElement，则用 createRoot / render 挂载
       */
      function MemorySettingsSection(props) {
        const hostEl =
          props instanceof HTMLElement
            ? props
            : (props && (props.container || props.el));

        if (hostEl instanceof HTMLElement) {
          const element = h(SettingsPage, { pickDirectory });
          if (createRoot) {
            let root = mountedRoots.get(hostEl);
            if (!root) {
              root = createRoot(hostEl);
              mountedRoots.set(hostEl, root);
            }
            root.render(element);
          } else if (legacyRender) {
            legacyRender(element, hostEl);
          } else {
            // 降级提示：宿主传了 DOM 容器但未暴露 react-dom
            hostEl.textContent = '[dsh-memory-maint] 宿主传入了 DOM 容器，但未暴露 react-dom，无法挂载 React 设置页。';
          }
          return null;
        }

        return h(SettingsPage, { pickDirectory });
      }

      const register = () => {
        try {
          disposeSlot = slots.register(
            {
              name: 'settings.section',
              id: NS,
              order: 35,
              label: () => '记忆维护',
            },
            MemorySettingsSection
          );
          console.info('[dsh-memory-maint] 设置页已注册');
        } catch (e) {
          console.warn('[dsh-memory-maint] 注册设置页失败（插槽可能还没就绪）', e);
        }
      };

      try {
        if (typeof slots.inject === 'function') {
          slots.inject('settings.section', register);
        } else {
          register();
        }
      } catch (e) {
        console.warn('[dsh-memory-maint] slots.inject 失败，直接尝试注册', e);
        register();
      }

      return () => {
        if (typeof disposeSlot === 'function') {
          try { disposeSlot(); } catch { /* 摘不掉就算了 */ }
        }
      };
    }

    return { inject, apply };
  },
});
