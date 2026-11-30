/**
 * dsh-memory-maint — 记忆库维护插件主入口
 *
 * 设计（2026-11-17 定）：
 *   ① 逻辑只有一份，在 Python（modules/xxx/py/ 与 py-core/），本文件不实现任何业务算法
 *   ② 本层只做三件事：发现模块 → 注册工具 → 调 Python 并把 stdout 变成工具结果
 *   ③ 调用是单行道 Node → Python；Python 不回调本层
 *   ④ 数据通路唯一：Python 侧一律走 py-core/mem_db.py 契约层
 *
 * 加新模块 = 在 modules/ 下加一个目录 + module.json，本文件不用改。
 */
import { execFile } from 'node:child_process';
import { readdirSync, readFileSync, writeFileSync, existsSync, appendFileSync, mkdirSync, statSync, renameSync, unlinkSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { homedir } from 'node:os';
// 2026-11-28：Config 的 schema 必须用 **zod**（不是那个独立实现的轻量 schema 库）。
// 依据：dsh-context（describe 列表里有它 ✓）的 Config 就是 z.object(...)，顶层 node_modules 有 zod 4.6.7。
// 2026-11-28：设置页数据走本地回环 HTTP（不依赖宿主的 settings.describe）
import { createServer } from 'node:http';

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, '..');

/**
 * 找工作区根。
 * 优先级：环境变量 → 向上找「装着库的 .dsh-meow」→ 退回插件目录。
 *
 * 2026-11-24 踩过的两个坑（标志物选错，从 profile 往上找会撞上全局目录）：
 *   - `.dsh-meow` 目录   → 命中 `~/.dsh-meow`（meow-memory 的**全局状态目录**，不是工作区）
 *   - `AGENTS.md`       → 命中 `~/.dsh/AGENTS.md`（**全局约定**，也不是工作区）
 * 只有「有 memory.db 的 .dsh-meow」才唯一标识一个记忆工作区。
 * 另外标志物里**不能有 py-core**——它就在插件目录里，会先命中自己。
 */
/**
 * 从 meow-memory 的 window-index.json 里猜工作区。
 * `~/.dsh-meow/window-index.json` 记录 `sessionId -> workspace`，取出现最多的那个。
 * ⚠ 这是 meow-memory 的文件，格式可能变——所以**只在最后兜底**，并且失败就当没找到。
 */
function workspaceFromWindowIndex() {
  try {
    const p = join(homedir(), '.dsh-meow', 'window-index.json');
    if (!existsSync(p)) return null;
    const m = JSON.parse(readFileSync(p, 'utf8'));
    const counts = new Map();
    for (const ws of Object.values(m)) {
      if (typeof ws !== 'string') continue;
      if (!existsSync(join(ws, '.dsh-meow', 'memory.db'))) continue;   // 只认真装库的
      counts.set(ws, (counts.get(ws) || 0) + 1);
    }
    let best = null, bestN = 0;
    for (const [ws, n] of counts) if (n > bestN) { best = ws; bestN = n; }
    return best;
  } catch (e) {
    return null;
  }
}

function findWorkspace() {
  // ① 环境变量（最快、最明确）
  const env = process.env.DSH_MEMORY_WORKSPACE;
  if (env) return env;

  // ② 宿主进程的 cwd（如果宿主恰好是从工作区启动的）
  try {
    const cwd = process.cwd();
    if (existsSync(join(cwd, '.dsh-meow', 'memory.db'))) return cwd;
  } catch (e) { /* 拿不到就往下走 */ }

  // ③ 从 ROOT 往上找（只认「装着库的 .dsh-meow」）
  let dir = ROOT;
  for (let i = 0; i < 8; i += 1) {
    if (existsSync(join(dir, '.dsh-meow', 'memory.db'))) return dir;
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }

  // ④ meow-memory 的 window-index（最后兜底：它是别人的文件，格式可能变）
  const fromIndex = workspaceFromWindowIndex();
  if (fromIndex) return fromIndex;

  return ROOT;
}
const WORKSPACE = findWorkspace();

// 读插件根的 config.json（2026-11-24：用户提「备份救生部分也要让人可以控制」——
// 我们这边路径是写死的，别人那边没有 memory-export/ 这类目录）。
// 救生脚本**保持自包含**（它们只认环境变量，不读 config.json），
// 所以由这里把配置翻译成环境变量传下去。
/**
 * 配置文件路径 —— **工作区优先，插件根兜底，并做一次性迁移**。
 *
 * 2026-11-25 实测的坑：`config.json` 原来打进包里（`package.json` 的 `files` 有它），
 * 而升级 = 删旧包目录 + 装新包 → **用户改过的 `agent.name` / `backup.targets` / `paths`
 * 会被包里的版本覆盖**（实测：改过的名字变回打包者机器上的名字）。
 * 结论：**配置必须跟着用户走，不能跟着包走**。
 *
 * 老用户（0.4.0 及以前）的配置在插件根，那份会被升级删掉，
 * 所以这里**把它复制到工作区**（只做一次；工作区已有就不动）。
 */
function configPath() {
  const ws = join(WORKSPACE, 'tools', 'dsh-memory-maint', 'config.json');
  if (existsSync(ws)) return ws;
  const inPlugin = join(ROOT, 'config.json');
  if (existsSync(inPlugin)) {
    // 一次性迁移：老配置搬到工作区（失败就算了，照旧读插件根那份）
    try {
      mkdirSync(dirname(ws), { recursive: true });
      writeFileSync(ws, readFileSync(inPlugin, 'utf8'), 'utf8');
      return ws;
    } catch {
      return inPlugin;
    }
  }
  return inPlugin;      // 都没有 → 返回它，loadPluginConfig 会当"没有配置"用默认值
}

function loadPluginConfig() {
  try {
    const p = configPath();
    if (!existsSync(p)) return {};
    const raw = readFileSync(p, 'utf8');
    // 剥 BOM（记事本 / PowerShell 存的 UTF-8 带 U+FEFF，JSON.parse 会失败）
    const text = raw.charCodeAt(0) === 0xFEFF ? raw.slice(1) : raw;
    return JSON.parse(text);
  } catch (e) {
    return {};   // 配置坏了就当没有，不影响工具可用（写的时候 readConfigStrict 会拦）
  }
}

// 日志统一写工作区那份（否则工具写 node_modules 副本、命令行写工作区，两份分裂）
const WORKSPACE_STATE = process.env.DSH_MEMORY_LOG_DIR
  || join(WORKSPACE, 'tools', 'dsh-memory-maint', '.local', 'state');
const MODULES_DIR = join(ROOT, 'modules');

// Python：优先环境变量，否则宿主运行时自带的解释器（拼在用户主目录下，不写死用户名）
const PY =
  process.env.DSH_MEMORY_PYTHON ||
  join(homedir(), '.dsh', 'dsh-runtimes', 'dsh-next-primary-runtime', 'dependencies', 'python', 'python.exe');

/** 记一条运行流水到 state/runtime.log（失败静默，不影响主流程） */
function logRun(script, ok, elapsedMs, note = '', extra = '') {
  try {
    const dir = WORKSPACE_STATE;   // 统一写工作区那份（不再用 ROOT/state，那是 node_modules 副本）
    mkdirSync(dir, { recursive: true });
    const d = new Date();
    const pad = n => String(n).padStart(2, '0');
    const ts = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
               `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
    const line = `${ts} | ${script.slice(0, 26).padEnd(26)} | ${ok ? 'OK  ' : 'FAIL'} | ` +
                 `${String(Math.round(elapsedMs)).padStart(6)}ms | ${String(note).slice(0, 80)}` +
                 (extra ? ` args=${String(extra).slice(0, 40)}` : '') + '\n';
    appendFileSync(join(dir, 'runtime.log'), line, 'utf8');
  } catch {}
}

/** 跑一个 Python 脚本，返回 {ok, out, err} */
function runPython(scriptPath, args = [], timeoutMs = 180000) {
  return new Promise((resolve) => {
    const start = Date.now();
    // 2026-11-25：**每次跑脚本时重新读配置**，不在模块加载时缓存。
    // 否则改了配置还得重启宿主，和 #16「能改但要重启 = 半个功能」是同一个病。
    const cfg = loadPluginConfig();
    const exportDir = cfg?.backup?.exportDir;
    execFile(
      PY,
      [scriptPath, ...args],
      {
        timeout: timeoutMs,
        encoding: 'utf8',
        maxBuffer: 8 * 1024 * 1024,
        env: {
          ...process.env,
          PYTHONIOENCODING: 'utf-8',
          // py-core 里放契约层 mem_db.py，各模块脚本要能 import 到它
          PYTHONPATH: join(ROOT, 'py-core') + (process.env.PYTHONPATH ? ';' + process.env.PYTHONPATH : ''),
          // 2026-11-24：必须把工作区显式传给 Python。
          // 插件装在 profile 里（~/.dsh/profiles/desktop/node_modules/...），
          // py-core/paths.py 的 workspace_root() 从 __file__ 往上找标志物，
          // 从那里往上会先撞见 ~/.dsh 或 ~/.dsh-meow，算出错误的根，命令直接报「记忆库不存在」。
          DSH_MEMORY_WORKSPACE: WORKSPACE,
          DSH_MEMORY_LOG_DIR: WORKSPACE_STATE,
          // 备份导出目录可配：config.json 的 backup.exportDir（空 = 用默认 workspace/memory-export）。
          // 救生脚本只认这个环境变量，不直接读 config.json——保持"插件坏了也能跑"的自包含性。
          ...(exportDir ? { DSH_MEMORY_EXPORT: String(exportDir), DSH_MEMORY_EXPORT_DIR: String(exportDir) } : {}),
        },
      },
      (err, stdout, stderr) => {
        const elapsed = Date.now() - start;
        const outText = (stdout || '').trim();
        // 2026-11-24：**「有警告」不等于「跑崩了」**。
        // memory-daily / quality / integrity 这类检查脚本，有该做的事时**故意返回 1**
        // （好让计划任务知道"今天有事"）。但它们会把「结论：」打出来——那才是"跑完了"的信号。
        // 之前只看 err（退出码非 0）就判 FAIL，runtime.log 里全是假的 FAIL。
        const hasConclusion = outText.includes('结论：');
        const reallyFailed = !!err && !hasConclusion;
        const note = reallyFailed
          ? String(err.message || err).slice(0, 80)
          : (hasConclusion && err ? '有警告（退出码非 0，但输出完整）' : '');
        logRun(scriptPath.split(/[\\/]/).pop() || scriptPath,
               !reallyFailed, elapsed, note, (args || []).join(' '));
        resolve({
          ok: !reallyFailed,
          out: outText,
          err: (stderr || '').trim() || (reallyFailed ? String(err.message || err) : ''),
        });
      },
    );
  });
}

/** 分层扫描 modules/<层>/<模块>/module.json —— 加模块不用改本文件 */
// 层名不再硬编码：自动扫描 modules/ 下的子目录（2026-11-18 修）
// 加新层 = 建目录，本文件不用改。注册顺序按目录名排序，feature 恰好在前。
function discoverLayers() {
  if (!existsSync(MODULES_DIR)) return [];
  return readdirSync(MODULES_DIR)
    .filter((d) => {
      const p = join(MODULES_DIR, d);
      try {
        return statSync(p).isDirectory() && d !== '__pycache__';
      } catch {
        return false;
      }
    })
    .sort();
}

function loadModules() {
  if (!existsSync(MODULES_DIR)) return [];
  const out = [];
  for (const layer of discoverLayers()) {
    const base = join(MODULES_DIR, layer);
    if (!existsSync(base)) continue;
    for (const dirName of readdirSync(base)) {
      const mf = join(base, dirName, 'module.json');
      if (!existsSync(mf)) continue;
      try {
        const meta = JSON.parse(readFileSync(mf, 'utf8'));
        out.push({ ...meta, dirName, layer });
      } catch (e) {
        // 单个模块清单坏了不该拖垮其他
      }
    }
  }
  return out;
}

/** 把一个模块变成一个工具定义 */
function buildTool(mod) {
  const actions = Object.keys(mod.commands || {});
  const firstAction = actions[0];
  return {
    name: mod.tool,
    description: `${mod.description}\n可用动作：${actions.join(' / ')}`,
    parameters: {
      type: 'object',
      additionalProperties: false,
      properties: {
        action: {
          type: 'string',
          enum: actions,
          description: `要执行的动作，默认 ${firstAction}`,
        },
        args: {
          type: 'array',
          items: { type: 'string' },
          description: '透传给该动作的额外参数（如关键词、--days 30）',
        },
      },
    },
    output: {
      schema: {
        type: 'object',
        additionalProperties: false,
        properties: {
          ok: { type: 'boolean' },
          action: { type: 'string' },
          output: { type: 'string' },
          error: { type: 'string' },
        },
      },
      render: (_a, v) => {
        const parts = [];
        if (v.error) parts.push(`执行失败：${v.error}`);
        if (v.output) parts.push(v.output);
        return [{ type: 'text', text: parts.join('\n') || '（无输出）' }];
      },
    },
    async execute(args) {
      const action = args?.action || firstAction;
      const cmd = (mod.commands || {})[action];
      if (!cmd) {
        return { ok: false, action, error: `未知动作：${action}` };
      }
      // commands 支持两种写法（2026-11-18）：
      //   "clear": "py/x.py"                         —— 纯脚本路径
      //   "clear": {"script":"py/x.py","args":[...]} —— 带预设参数
      // 后者用来区分"同一脚本不同动作"（如 alert 的 list / clear）
      const script = typeof cmd === 'string' ? cmd : cmd.script;
      const presetArgs = (typeof cmd === 'object' && Array.isArray(cmd.args)) ? cmd.args : [];
      const scriptPath = join(MODULES_DIR, mod.layer || 'feature', mod.dirName, script);
      if (!existsSync(scriptPath)) {
        return { ok: false, action, error: `脚本不存在：${script}` };
      }
      const extraArgs = Array.isArray(args?.args) ? args.args : [];
      const r = await runPython(scriptPath, [...presetArgs, ...extraArgs]);
      // 返回值必须是"无损 JSON"：undefined 会让宿主报
      // "value is not lossless JSON"（2026-11-18 踩过）。用 null 或不带该字段。
      const result = { ok: !!r.ok, action, output: String(r.out || "") };
      if (!r.ok) {
        // 2026-11-19 改：脚本常把「用法提示」打到 stdout 再 exit 1，此时
        // err.message 只是 Node 的 "Command failed: ..."，很唬人。
        // 优先用脚本自己的输出当错误信息。
        const own = String(r.out || "").trim();
        const tail = String(r.err || "").trim();
        if (own && own !== tail) {
          result.error = own;
        } else if (tail) {
          result.error = tail;
        }
      }
      return result;
    },
  };
}

// Cordis 依赖注入：不声明 inject，ctx.tools 取不到（会报
// "cannot get property tools without inject"）。meow-memory 也是 ["tools"]。
// Cordis 函数式插件必须导出 name —— 宿主从 Config 派生 settings 命名空间时要拿它，
// 没有的话 runtime 名是空的，派生器直接跳过本插件（2026-11-28 查出来的头号嫌疑）。
export const name = 'dsh-memory-maint';
export const inject = ['tools'];

/**
 * 工具级开关（config.json 的 `tools` 段）+ **即时生效**。
 *
 * 五思（2026-11-25，按 DEVELOPING.md 的要求）：
 *   ① 目的：改 `config.json` 的 tools 段，**不重启宿主**就生效。
 *      用户原话：「模块是否启用应该即时生效，不是吗？」
 *   ② 方案：`fs.watch` 监听 config.json + `ctx.tools.register()` 返回的 disposer
 *      重新评估——变 false 就调 disposer 摘掉，变 true 就重新注册。
 *   ③ 边界：轮询间隔内多次改（只看 mtime，不会漏）、读到坏 JSON（回落全开）、
 *      文件被删（同上）、disposer 不是函数（判 typeof）、
 *      重复注册（Map 记录，先摘再挂）、轮询起不来（降级成"要重启"，不崩）。
 *   ④ 验证：改 tools.mem_maint=false → 不重启 → 日志出现「-1」且工具消失；
 *      改回 true → 不重启 → 日志「+1」且工具回来；写坏 JSON → 不崩、回落全开。
 *   ⑤ 退路：最坏情况退回"改配置要重启"（旧行为），功能不受影响。
 */
function installToolSwitches(ctx) {
  const mods = loadModules();
  /** toolName -> disposer（register 的返回值；不是函数就存 null） */
  const live = new Map();

  // 2026-11-25 用户定：**默认关闭备份**。
  // `mem_backup` 是救生工具（导出/恢复），但**别人的备份路径我们不知道**
  // （默认 targets 为空 → 跑起来什么也不做）。默认关，等用户配好路径自己开。
  const DEFAULT_OFF = new Set(['mem_backup']);

  /** 按当前配置重算"哪些该在"，返回 {added, removed} */
  function syncTools() {
    const toolsCfg = loadPluginConfig()?.tools || {};
    let added = 0;
    let removed = 0;
    for (const mod of mods) {
      if (!mod.tool) continue;
      // 普通工具：不配 = 开（`!== false`）；DEFAULT_OFF 里的：**配了 true 才开**
      const want = DEFAULT_OFF.has(mod.tool)
        ? toolsCfg[mod.tool] === true
        : toolsCfg[mod.tool] !== false;
      const has = live.has(mod.tool);
      if (want && !has) {
        try {
          const disposer = ctx.tools.register(buildTool(mod));
          live.set(mod.tool, typeof disposer === 'function' ? disposer : null);
          added += 1;
        } catch (e) {
          ctx.logger?.warn?.(`dsh-memory-maint: 注册 ${mod.tool} 失败 ${String(e)}`);
        }
      } else if (!want && has) {
        const disposer = live.get(mod.tool);
        if (typeof disposer === 'function') {
          try { disposer(); } catch { /* 摘不掉就留着，下次再试 */ }
        }
        live.delete(mod.tool);
        removed += 1;
      }
    }
    return { added, removed };
  }

  const first = syncTools();
  const off = mods.filter((m) => m.tool && !live.has(m.tool)).length;
  ctx.logger?.info?.(`dsh-memory-maint: 注册 ${live.size} 个工具` +
    (off ? `，按配置停用 ${off} 个` : ''));

  // 2026-11-29（#22）：把「宿主这次到底加载了哪些动作」写下来。
  // 目的：装完新版**不重启**时，命令行 `mem.py` 能读最新的 module.json（每次新进程），
  // 工具里却还是旧的 —— 用户会困惑「命令行能用，工具里说没有」。
  // 发现不一致就提示「重启宿主」。
  //
  // ⚠ **必须写 `mods`（全量），不能写 `live`（实际注册的）**：
  //    `DEFAULT_OFF`（如 mem_backup）+ 工具热开关会让 `live` 少几个，
  //    state 里少写了它们，对比磁盘就会**永远误报「少了 N 个动作，请重启」**。
  //    这一点是协作者指出的，实测确认（它把两者分得很清：第 394 行 `off` 就是这么算的）。
  function writeLoadedActions() {
    try {
      mkdirSync(WORKSPACE_STATE, { recursive: true });
      const tools = mods.filter((m) => m.tool).map((m) => ({
        tool: m.tool,
        actions: Object.entries(m.commands || {}).map(([k, v]) => ({
          action: k,
          // commands 的值可能是字符串路径，也可能是 {script, args, skipIf}
          script: typeof v === 'string' ? v : (v && v.script) || '',
        })),
      }));
      let version = null;
      try { version = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8')).version; }
      catch { /* 读不到版本不影响主功能 */ }
      const payload = {
        at: new Date().toISOString(),
        hostPid: process.pid,
        pluginRoot: ROOT,        // 宿主实际加载的代码根（可能是 profile 副本）
        version,                 // 磁盘版本低于它 → "装的是旧版"
        tools,                   // **全量**
      };
      // 原子写：同目录 .tmp.<pid> 再 rename（复用已有的 writeFileAtomic 思路）
      const target = join(WORKSPACE_STATE, 'loaded-actions.json');
      const tmp = `${target}.tmp.${process.pid}`;
      writeFileSync(tmp, JSON.stringify(payload, null, 2), 'utf8');
      renameSync(tmp, target);
    } catch (e) {
      // 写不了不影响功能，只是下一次 status 不知道"宿主加载了什么"
      ctx.logger?.warn?.(`dsh-memory-maint: 写 loaded-actions.json 失败 ${String(e)}`);
    }
  }
  writeLoadedActions();

  // 轮询配置文件的 mtime —— **不用 fs.watch**。
  // 2026-11-25 实测：fs.watch 在 Windows 上第一次触发之后就再也不触发了
  // （同一个文件被 truncate + write 几次，只有第一次报 change），
  // 导致"改回 true"那次没有任何日志、工具也没回来。
  // 日志不可靠 = 排障时眼睛是坏的，所以换成 1 秒轮询 mtime：
  // 可靠、可控，代价只是每秒一次 stat（可忽略）。
  //
  // 路径必须与 loadPluginConfig 一致（工作区优先）——
  // 否则"改了工作区那份却不生效"，比不监听更迷惑。
  // 2026-11-25 验收时发现的坑：`configPath()` **会随"用户后来在工作区建了配置"而变**。
  // 原来只在启动时算一次 → 启动时工作区没配置（盯的是插件根那个不存在的路径）
  // → 用户后来在工作区建了 config.json，轮询根本不认。
  // 所以：**每次轮询重新算路径**，路径本身变了也算一次变化。
  let lastPath = configPath();
  let lastMtime = 0;
  try { lastMtime = statSync(lastPath).mtimeMs; } catch { /* 文件不存在就等它出现 */ }
  let pollTimer = null;
  try {
    pollTimer = setInterval(() => {
      const cfgPath = configPath();          // ← 每次重新算（可能从插件根切到工作区）
      let m = 0;
      try { m = statSync(cfgPath).mtimeMs; } catch { m = 0; }   // 被删 → 0，下次出现再比
      if (cfgPath === lastPath && m === lastMtime) return;      // 路径和 mtime 都没变 → 不动
      lastPath = cfgPath;
      lastMtime = m;
      const r = syncTools();
      // ① 自己写一份流水（不动宿主 logger）——
      //    2026-11-25 实测：宿主对**内容完全相同**的日志做去重，写成 `log.repeated {"repeats":N}`，
      //    「改回 true」那次（本该是 +1 -0）就这样消失了，只剩 +0 -1 那几条被合并。
      //    日志不可靠 = 排障时眼睛是坏的（用户原话），所以这份自己管。
      try {
        mkdirSync(WORKSPACE_STATE, { recursive: true });
        const d = new Date();
        const pad = (n) => String(n).padStart(2, '0');
        const ts = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
                   `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
        appendFileSync(join(WORKSPACE_STATE, 'tool-sync.log'),
          `${ts} | mtime=${m} | +${r.added} -${r.removed} | 现在 ${live.size} 个\n`);
      } catch { /* 写不了就只靠宿主日志，不影响功能 */ }
      // ② 宿主日志照打（能看见就行；内容带上 mtime，让每次都是新消息，避开去重）
      ctx.logger?.info?.(`dsh-memory-maint: 配置变了 → 工具同步（+${r.added} -${r.removed}，现在 ${live.size} 个，mtime=${m}）`);
    }, 1000);
    pollTimer.unref?.();    // 不阻止进程退出
  } catch (e) {
    // 起不了轮询就降级：改配置仍需重启（旧行为），但不影响已有工具
    ctx.logger?.warn?.(`dsh-memory-maint: 无法轮询 config.json（${String(e)}），改配置仍需重启`);
  }

  return { first, stop: () => { try { pollTimer && clearInterval(pollTimer); } catch { /* ignore */ } } };
}

/* ------------------------------------------------------------------ */
/* 设置页数据：本地回环 HTTP（2026-11-28）                             */
/*                                                                     */
/* 为什么不用宿主的 settings.describe()：这个宿主（dsh 0.1.7）不认第三方 */
/* 插件的 Config，试了 10 种写法都进不去 namespaces 列表。而本插件本来   */
/* 就自己读写 config.json（1 秒轮询 mtime），所以前端直接 fetch 这份文件 */
/* 即可，零宿主耦合。                                                    */
/* ------------------------------------------------------------------ */

const CONFIG_HTTP_HOST = '127.0.0.1';
// 2026-11-29（#25）：端口固定。前端是 classic script，拿不到后端配置，
// 所以「支持改端口」只能是半个功能 —— 改了前端就连不上。
// 宁可稳，不摆一个看起来能改实际会断的开关。
const CONFIG_HTTP_PORT = 19527;

const DEFAULT_CONFIG = {
  agent: { name: '鱼' },
  start: {
    expandOnPyChanges: true,
    expandOnDocsOnly: false,
    timeoutSeconds: 10,
    showTodoCount: true,
    showAssets: true,
  },
  selftest: { legacy: [] },
  backup: { exportDir: '', targets: [] },
  paths: { archives: [], snapshotDir: '', historyDir: '', backupLog: '' },
  assets: {},
  tools: {
    mem_day: true,
    mem_maint: true,
    mem_query: true,
    mem_backup: false,
  },
};

/** 合并默认值与磁盘 config.json（保留磁盘上新增的段和所有 _comment） */
function readMergedConfig() {
  const disk = loadPluginConfig();
  const out = {};
  const allSecs = new Set([...Object.keys(DEFAULT_CONFIG), ...Object.keys(disk || {})]);
  for (const sec of allSecs) {
    const defVal = DEFAULT_CONFIG[sec];
    const diskVal = disk ? disk[sec] : undefined;
    if (
      defVal && typeof defVal === 'object' && !Array.isArray(defVal) &&
      diskVal && typeof diskVal === 'object' && !Array.isArray(diskVal)
    ) {
      out[sec] = { ...defVal, ...diskVal };
    } else {
      out[sec] = diskVal !== undefined ? diskVal : defVal;
    }
  }
  return out;
}

/** 写入目标：有独立工作区时始终写工作区，避免写进 node_modules 副本（升级会被覆盖） */
function writableConfigPath() {
  if (WORKSPACE && WORKSPACE !== ROOT) {
    return join(WORKSPACE, 'tools', 'dsh-memory-maint', 'config.json');
  }
  return configPath();
}

/** 按 path 数组原地修改 config.json 并写回磁盘（保留原有 _comment 和其它段） */
/**
 * 原子写：先写同目录的 .tmp，再 rename 覆盖。
 *
 * 为什么（2026-11-29）：直接 writeFileSync 时如果进程被杀/断电，
 * 会留下「写了一半的 config.json」——那份文件 JSON.parse 必然失败，
 * 而 loadPluginConfig 遇到坏文件返回 {}，于是下一次写入会把整份配置清空。
 * 原子写把「可能被中断的窗口」缩到 rename 这一瞬间（rename 在同一分区上是原子的）。
 */
function writeFileAtomic(file, content) {
  // 2026-11-29：tmp 名带 pid，避免多实例/手动遗留同名 .tmp 互相误删
  const tmp = `${file}.tmp.${process.pid}`;
  writeFileSync(tmp, content, 'utf8');
  // renameSync 在 Windows 上遇到「目标正被别的进程打开」会抛 EPERM/EACCES/EBUSY
  // （常见于杀软实时扫描、OneDrive 同步、以及本插件自己 spawn 的 Python 正读配置的那一瞬）。
  // 短暂重试几次就能过去。
  let lastErr = null;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    try {
      renameSync(tmp, file);
      return;
    } catch (e) {
      lastErr = e;
      const code = e && e.code;
      if (code !== 'EPERM' && code !== 'EACCES' && code !== 'EBUSY') break;
      // 忙等几十毫秒再试（这是同步路径，用 Atomics.wait 也要 SharedArrayBuffer，太重）
      const until = Date.now() + 30 * (attempt + 1);
      while (Date.now() < until) { /* spin */ }
    }
  }
  try { unlinkSync(tmp); } catch { /* 清理失败就算了 */ }
  throw lastErr || new Error('写文件失败');
}

/**
 * 严格读配置：把「文件不存在」和「文件坏了」区分开。
 *
 * loadPluginConfig 是**读**用的，坏了返回 {} 让工具还能跑（宽容是对的）；
 * 但**写**绝不能沿用那个宽容 —— 拿到 {} 再写回去，等于拿空配置覆盖用户全部设置。
 *
 * 返回 { ok, data, reason }：
 *   ok=true  文件不存在（可以按默认值写）或解析成功
 *   ok=false 文件存在但解析失败 —— 调用方必须拒绝写入
 */
function readConfigStrict() {
  const p = writableConfigPath();
  // 2026-11-29：不再用 existsSync 前置判断。
  // Node 的 existsSync 遇到 EACCES/EPERM 也返回 false —— 那会把「没权限读」
  // 误判成「文件不存在」，然后允许按 {} 重建，**把读不了的配置覆盖掉**。
  // 现在只认 ENOENT 是"可以新建"，别的错误一律当"读不了，拒绝写"。
  let raw;
  try {
    raw = readFileSync(p, 'utf8');
  } catch (e) {
    const code = e && e.code;
    if (code === 'ENOENT') return { ok: true, data: {}, reason: '文件不存在' };
    if (code === 'EISDIR') return { ok: false, data: null, reason: '这个路径是个目录，不是文件' };
    return { ok: false, data: null, reason: `读不了（${code || String((e && e.message) || e)}）` };
  }
  // 2026-11-29：剥 BOM。
  // Windows 记事本 / PowerShell `Out-File -Encoding UTF8` 存的 UTF-8 会带 U+FEFF，
  // JSON.parse 遇到它直接抛错 —— 用户看到"配置坏了"，但肉眼看文件完全正常。
  // 注意 \uFEFF 不是空白字符，raw.trim() 去不掉它。
  const text = raw.charCodeAt(0) === 0xFEFF ? raw.slice(1) : raw;
  if (!text.trim()) return { ok: false, data: null, reason: '文件是空的' };
  try {
    const data = JSON.parse(text);
    if (!data || typeof data !== 'object' || Array.isArray(data)) {
      return { ok: false, data: null, reason: '顶层不是对象' };
    }
    return { ok: true, data, reason: '' };
  } catch (e) {
    return { ok: false, data: null, reason: `JSON 语法错误（${String(e.message || e)}）` };
  }
}

function writeConfigByPath(pathArr, value) {
  const forbidden = new Set(['__proto__', 'prototype', 'constructor']);
  if (!Array.isArray(pathArr) || !pathArr.length || pathArr.some((k) => typeof k !== 'string' || forbidden.has(k))) {
    throw new Error('非法的配置路径');
  }
  const p = writableConfigPath();
  // 严格读：文件坏了就拒绝写，不要拿 {} 把用户配置清空
  const strict = readConfigStrict();
  if (!strict.ok) {
    throw new Error(
      `配置文件已损坏，为避免覆盖你的设置，本次写入已拒绝：${p}\n原因：${strict.reason}\n` +
      '处理方式：把这份文件改名备份，再重试（会自动按默认值重建）；或手动修好 JSON。'
    );
  }
  const disk = strict.data;
  let cur = disk;
  for (let i = 0; i < pathArr.length - 1; i += 1) {
    const key = pathArr[i];
    if (!cur[key] || typeof cur[key] !== 'object' || Array.isArray(cur[key])) {
      cur[key] = {};
    }
    cur = cur[key];
  }
  cur[pathArr[pathArr.length - 1]] = value;
  mkdirSync(dirname(p), { recursive: true });
  writeFileAtomic(p, JSON.stringify(disk, null, 2) + '\n');   // 原子写：不会留半截文件
  return { config: readMergedConfig(), file: p };
}

const DEFAULT_CHECKLIST = [
  '## 四问（开工前）',
  '> 以 > 开头的行是说明，memory-start.py 不会打印',
  '1. 目标是什么？做到什么程度算完成？',
  '2. 影响哪些文件或数据？有没有不可逆操作？',
  '3. 有没有现成工具或历史记忆可先查？',
  '4. 改完怎么验证生效，而不是只看没报错？',
  '',
  '## 五思（造工具 / 改脚本 / 批量操作）',
  '目的 → 方案 → 边界 → 验证 → 退路',
].join('\n') + '\n';
/** 计算开工清单文件路径（尊重 config.json 的 start.checklist，默认 start-checklist.md） */
function checklistPath() {
  const cfg = loadPluginConfig();
  const raw = cfg?.start?.checklist;
  const name = (typeof raw === 'string' && raw.trim()) ? raw.trim() : 'start-checklist.md';
  // 绝对路径直接用，否则放在工作区 config.json 同目录
  if (/^(?:[a-zA-Z]:[\\/]|\/)/.test(name)) {
    // 2026-11-29：自定义绝对路径**只允许 .md / .txt**。
    // 不限制的话，配一个 C:\...\启动\x.cmd 就等于「在任意已存在目录写可执行文件」。
    // 注意：这里不能抛 —— readChecklist() 也调它，抛了连读都崩。
    // 所以把原因带出去，由 writeChecklist 拒绝写。
    const ok = /\.(?:md|markdown|txt)$/i.test(name);
    return {
      writeFile: name,
      fallbackFile: null,
      invalidReason: ok ? null : '自定义清单路径只支持 .md / .txt 文件，当前配置：' + name,
    };
  }
  return {
    writeFile: join(dirname(writableConfigPath()), name),
    fallbackFile: join(ROOT, name),
    invalidReason: null,
  };
}
/** 读取开工清单：工作区优先 → 插件根兜底 → 内置默认（永不 404） */
function readChecklist() {
  const { writeFile, fallbackFile } = checklistPath();
  if (existsSync(writeFile)) {
    return { text: readFileSync(writeFile, 'utf8'), file: writeFile, isDefault: false };
  }
  if (fallbackFile && existsSync(fallbackFile)) {
    return { text: readFileSync(fallbackFile, 'utf8'), file: writeFile, isDefault: false };
  }
  return { text: DEFAULT_CHECKLIST, file: writeFile, isDefault: true };
}
/** 写回开工清单（始终写工作区路径，下次 mem.py start 直接生效） */
function writeChecklist(text) {
  if (typeof text !== 'string') throw new Error('text 必须是字符串');
  const { writeFile, invalidReason } = checklistPath();
  // 配置里的绝对路径后缀不合规 → 拒绝写（读还能读，只是不让你写到可执行文件上）
  if (invalidReason) throw new Error(invalidReason);
  const dir = dirname(writeFile);
  // 2026-11-29 修：原来无条件 mkdirSync(recursive) —— 配上绝对路径就等于
  // 「能在任意位置建目录 + 写文件」。现在只有「插件默认位置」才允许自动建目录，
  // 用户自己配的绝对路径必须父目录已存在（不拦具体位置，只拦"凭空造"）。
  const defaultDir = dirname(writableConfigPath());
  const isDefaultPlace = dir.toLowerCase() === defaultDir.toLowerCase();
  if (!existsSync(dir)) {
    if (!isDefaultPlace) {
      throw new Error(`清单所在目录不存在：${dir}\n` +
        '（自定义绝对路径要求父目录已存在，避免在任意位置创建文件）');
    }
    mkdirSync(dir, { recursive: true });
  }
  writeFileAtomic(writeFile, text);          // 原子写：清单改一半不会留下坏文件
  return { text, file: writeFile };
}
/** 读取 JSON 请求体小工具 */
function readJsonBody(req, callback) {
  let body = '';
  req.on('data', (chunk) => {
    body += chunk;
    if (body.length > 1024 * 1024) req.destroy();
  });
  req.on('end', () => {
    try {
      callback(null, JSON.parse(body || '{}'));
    } catch (e) {
      callback(e);
    }
  });
}
/** 启动只监听 127.0.0.1 的极简配置与清单接口 */
function startConfigHttpServer(ctx) {
  const server = createServer((req, res) => {
    // ---- 来源校验（2026-11-29 修）----
    // 原来这里是 Access-Control-Allow-Origin: '*' —— 任何网页都能跨源读写这个接口，
    // 再配合「checklist 路径允许绝对路径」，等于「打开一个恶意网页就能往任意文件写东西」。
    // 现在：带 Origin 且不是本机的请求一律 403。
    //
    // 为什么放行「没有 Origin」：宿主页面在 Electron 里可能是 file://（Origin: null）或
    // 干脆不带 Origin 头；本机脚本（curl / node）也不带。浏览器不允许页面伪造 Origin，
    // 所以「没有 Origin 或 null」只可能来自本机加载的页面。
    const origin = req.headers.origin;
    // 2026-11-29 第三版：从「黑名单」改成「窄白名单」。
    //
    // 第二版只拦 http(s):// 的远程来源，放行所有非 http(s) 的 Origin ——
    // **这是个真漏洞**：任意恶意网页只要嵌一个
    //   <iframe sandbox="allow-scripts" src="...">
    // 向 127.0.0.1:19527 发请求，浏览器发出的 Origin 就是字符串 "null"，
    // 会直接跳过拦截并拿到 Access-Control-Allow-Origin: null。
    //
    // 现在：带 Origin 的请求，只有两类放行 ——
    //   ① 本机 http(s)：http(s)://(127.0.0.1|localhost|[::1])(:端口)?
    //   ② 宿主自己的协议：app://... 或 dsh-app://...（Electron 用这个）
    // 其余（含 "null"、chrome-extension://、file://）一律 403。
    //
    // 不带 Origin 头的（CLI / Python 脚本 / 本机 curl）照常放行 ——
    // 浏览器不允许网页伪造/省略 Origin，所以"没有 Origin"只可能来自本机。
    const LOCAL_HTTP = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/i;
    const HOST_APP = /^(?:dsh-)?app:\/\//i;
    let allowOrigin = null;      // null = 不回写 CORS 头
    if (origin) {
      if (LOCAL_HTTP.test(origin) || HOST_APP.test(origin)) {
        allowOrigin = origin;
      } else {
        ctx.logger?.warn?.(`dsh-memory-maint: 跨源请求被拒，Origin=${origin}`);
        res.writeHead(403);
        res.end(JSON.stringify({ ok: false, error: '跨源请求被拒绝（本接口只服务本机页面与宿主）' }));
        return;
      }
    }
    if (allowOrigin) res.setHeader('Access-Control-Allow-Origin', allowOrigin);
    res.setHeader('Vary', 'Origin');
    res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    if (req.method === 'OPTIONS') {
      res.writeHead(204);
      res.end();
      return;
    }
    const reqPath = (req.url || '').split('?')[0];
    if (reqPath === '/config' && req.method === 'GET') {
      res.writeHead(200);
      res.end(JSON.stringify({ ok: true, config: readMergedConfig(), file: writableConfigPath() }));
      return;
    }
    if (reqPath === '/config' && req.method === 'POST') {
      readJsonBody(req, (parseErr, payload) => {
        try {
          if (parseErr) throw parseErr;
          const { config, file } = writeConfigByPath(payload.path, payload.value);
          res.writeHead(200);
          res.end(JSON.stringify({ ok: true, config, file }));
        } catch (e) {
          res.writeHead(400);
          res.end(JSON.stringify({ ok: false, error: String(e && e.message ? e.message : e) }));
        }
      });
      return;
    }
    // ---- 路径存在性检查（2026-11-30）----
    // 设置页保存路径类字段前调用：用户填的目录/文件不存在时给警告，别静默存。
    // 只读探路，**不建目录**——备份脚本自己会 makedirs，所以「目标目录不存在」不算错；
    // 真正必然失败的是「盘符不存在」或「父目录不存在」，只对这两种报。
    if (reqPath === '/check-paths' && req.method === 'POST') {
      readJsonBody(req, (parseErr, payload) => {
        try {
          if (parseErr) throw parseErr;
          const list = Array.isArray(payload && payload.paths) ? payload.paths.slice(0, 50) : [];
          const results = list.map((raw) => {
            const p = String(raw == null ? '' : raw).trim();
            if (!p) return { path: p, empty: true, driveOk: true, parentOk: true, exists: false, relative: false };
            // 2026-11-30：把多个路径连写进一个框（顿号/分号/换行）——dirname 只取第一个，
            // 不识别就会「看着没问题」。单独标出来，让用户改成一格一个。
            if (/[、;；\n\r]/.test(p)) {
              return { path: p, driveOk: true, parentOk: true, exists: false, relative: false, malformed: true };
            }
            // 2026-11-30（复审意见）：相对路径要按**工作区根**解析后再探，
            // 不能用进程 cwd——否则一律误报「父目录不存在」。
            const isAbs = /^[a-zA-Z]:[\\/]/.test(p) || p.startsWith('/') || p.startsWith('\\\\');
            const target = isAbs ? p : join(WORKSPACE, p);
            const isWin = /^[a-zA-Z]:[\\/]/.test(target);
            const drive = isWin ? target.slice(0, 2) + '\\' : null;
            const driveOk = drive ? existsSync(drive) : true;
            const parent = dirname(target.replace(/[\\/]+$/, ''));
            const parentOk = existsSync(parent);
            return { path: p, driveOk, parentOk, exists: existsSync(target), relative: !isAbs };
          });
          res.writeHead(200);
          res.end(JSON.stringify({ ok: true, results }));
        } catch (e) {
          res.writeHead(400);
          res.end(JSON.stringify({ ok: false, error: String(e && e.message ? e.message : e) }));
        }
      });
      return;
    }
    if (reqPath === '/checklist' && req.method === 'GET') {
      try {
        const { text, file, isDefault } = readChecklist();
        res.writeHead(200);
        res.end(JSON.stringify({ ok: true, text, file, isDefault }));
      } catch (e) {
        res.writeHead(500);
        res.end(JSON.stringify({ ok: false, error: String(e && e.message ? e.message : e) }));
      }
      return;
    }
    if (reqPath === '/checklist' && req.method === 'POST') {
      readJsonBody(req, (parseErr, payload) => {
        try {
          if (parseErr) throw parseErr;
          const { text, file } = writeChecklist(payload.text);
          res.writeHead(200);
          res.end(JSON.stringify({ ok: true, text, file }));
        } catch (e) {
          res.writeHead(400);
          res.end(JSON.stringify({ ok: false, error: String(e && e.message ? e.message : e) }));
        }
      });
      return;
    }
    res.writeHead(404);
    res.end(JSON.stringify({ ok: false, error: 'not found' }));
  });
  server.on('error', (e) => {
    ctx.logger?.warn?.(`dsh-memory-maint: 本地配置 HTTP 启动失败（${String(e)}），不影响工具使用`);
  });
  server.listen(CONFIG_HTTP_PORT, CONFIG_HTTP_HOST, () => {
    ctx.logger?.info?.(`dsh-memory-maint: 本地配置接口就绪 http://${CONFIG_HTTP_HOST}:${CONFIG_HTTP_PORT}/config`);
  });
  server.unref?.();
  const close = () => { try { server.close(); } catch { /* ignore */ } };
  // 2026-11-29（#116，协作者从 meow-memory CHANGELOG 挖出来的教训）：
  // **不能只靠 `ctx.on('dispose')`** —— DSH 0.2.x 的 plugin_manager 在 disable→enable
  // 路径上不保证触发它，重新启用时 19527 会直接撞 EADDRINUSE。
  // `ctx.effect` 的返回值在 **fiber 卸载时必然调用**（cordis 的契约）。
  // 两条都挂：effect 是主路径，on('dispose') 留作双保险（close() 幂等）。
  try {
    if (typeof ctx.effect === 'function') ctx.effect(() => close);
  } catch { /* effect 不可用就退回只听 dispose */ }
  ctx.on?.('dispose', close);
  return close;
}

export function apply(ctx) {
  const mods = loadModules();
  // 2026-11-29（#116）：同 HTTP server —— `ctx.on('dispose')` 在 disable→enable 上不保证触发。
  // 用 ctx.effect 保证 fiber 卸载时一定停掉定时器（否则每次重载留一个空转 interval）。
  // 注意：switches 要在 effect 内创建，这样 stop 的生命周期和 effect 一致。
  let switches = null;
  try {
    if (typeof ctx.effect === 'function') {
      ctx.effect(() => {
        switches = installToolSwitches(ctx);
        return () => { try { switches?.stop?.(); } catch { /* ignore */ } };
      });
    } else {
      switches = installToolSwitches(ctx);
      ctx.on?.('dispose', () => { try { switches?.stop?.(); } catch { /* ignore */ } });
    }
  } catch (e) {
    ctx.logger?.warn?.(`dsh-memory-maint: 工具开关安装失败 ${String(e)}`);
    throw e;
  }
  startConfigHttpServer(ctx);
  const byLayer = mods.reduce((a, m) => ((a[m.layer] = (a[m.layer] || 0) + 1), a), {});
  ctx.logger?.info?.(`dsh-memory-maint: ${mods.length} 个模块已加载（` + JSON.stringify(byLayer) + '）');
}
