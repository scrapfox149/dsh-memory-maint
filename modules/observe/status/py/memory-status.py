# -*- coding: utf-8 -*-
"""插件自检与诊断包：报当前状态 + 有没有毛病，并支持导出脱敏诊断包。

五思（2026-11-18，第 1 级；2026-11-29 吸收 memory-diag.py）
  目的：插件应该能自己回答"我现在是什么状态、有没有报错"，并在出故障时一条命令
        吐出同时面向 AI（第一读者）与人类（发 issue 前复核）的脱敏诊断包，而不是
        让用户自己翻目录找日志、或靠外部 test-mem-plugin.py 跑一遍才知道。
  方案：轻量检查 + 按需诊断——
        ① 扫描 modules/ 看模块与脚本清单 ② 用 compile() 验语法（**不执行**，所以快）
        ③ 检查 py-core 契约层在不在 ④ 检查库路径与条目统计（诊断模式补 -wal/-shm）
        ⑤ 诊断模式（--diag）复用上述真体检结果，叠加环境变量快照、运行根/双配置分裂检测、
           本地 HTTP 300ms 探活、memory-all.json 备份检查、脱敏配置与非空日志，
           按「倒金字塔」文本或稳定英文 schema JSON 输出
  边界：只读（除非显式传 --out 写目标文件）；默认模式 **3 秒内返回**，HTTP 探活限 300ms；
        不做全命令实跑（那是 test-mem-plugin.py 的活）；不改任何业务数据；纯标准库。
  验证：① 正常 `mem.py status` 输出与既有口径一致 ② 故意弄坏一个 .py 报出语法错误
        ③ 库不存在或损坏时说明白而不是崩 ④ `--diag` / `--diag --json` / `--diag --out`
        输出倒金字塔与稳定英文键名 ⑤ `--selftest` 验脱敏（含 /、\\、home、key 精确匹配）与渲染
  退路：独立脚本，删掉不影响任何其他功能；未传 --diag 时完全走原轻量体检路径。

用法：
  python memory-status.py                         # 默认体检（人类可读）
  python memory-status.py --json                  # 默认体检（结构化）
  python memory-status.py --diag                  # 诊断包（倒金字塔文本）
  python memory-status.py --diag --out diag.txt   # 诊断包写到文件
  python memory-status.py --diag --json           # 诊断包（英文稳定 schema JSON）
  python memory-status.py --selftest              # 自测脱敏与渲染（不碰真实环境）
"""
import datetime
import http.client
import json
import io
import os
import platform
import re
import sqlite3
import sys
import time

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
# 向上找到含 py-core 的那层（不写死层数，将来目录再深也不会错）
ROOT = HERE
for _ in range(6):
    if os.path.isdir(os.path.join(ROOT, "py-core")):
        break
    ROOT = os.path.dirname(ROOT)
MODULES = os.path.join(ROOT, "modules")
PY_CORE = os.path.join(ROOT, "py-core")

# 让契约层可导入
if PY_CORE not in sys.path:
    sys.path.insert(0, PY_CORE)

DIAG_SCHEMA_VERSION = 1

# 诊断包采集的环境变量白名单（均做路径脱敏）
ENV_KEYS = (
    "DSH_MEMORY_WORKSPACE",
    "DSH_MEMORY_DB",
    "DSH_MEMORY_LOG_DIR",
    "DSH_MEMORY_EXPORT",
    "DSH_MEMORY_EXPORT_DIR",
    "DSH_MEMORY_PYTHON",
    "PYTHONPATH",
)

# 脱敏规则：
#   - SECRET_SUBSTR_KEYS：键名包含这些子串即替换为 ***
#   - SECRET_EXACT_KEYS：仅完整键名相等时命中（避免 "key" 误杀 keyword / keywords）
SECRET_SUBSTR_KEYS = ("token", "password", "passwd", "secret", "cookie", "auth", "apikey", "api_key")
SECRET_EXACT_KEYS = frozenset(("key",))
KEEP_TAIL = 2

_STOP_CHARS = r"""\s"',;<>|*?\(\)\[\]\{\}（）【】，。；："""
_RE_WIN_ABS = re.compile(
    r"[A-Za-z]:(?:\\\\|\\|/)"
    r"(?:[^" + _STOP_CHARS + r"]+(?:\s+(?=[^" + _STOP_CHARS + r"]*[\\/]))*)+"
)
_RE_UNIX_HOME = re.compile(
    r"/(?:Users|home)/[^/" + _STOP_CHARS + r"]+(?:/[^/" + _STOP_CHARS + r"]+)*"
)


def _build_home_regex(home_dir=None):
    """构造当前用户主目录正则（覆盖 \\、/、\\\\ 三种写法，优先匹配双反斜杠）。"""
    home = home_dir if home_dir is not None else os.path.expanduser("~")
    if not home or home == "~":
        return None
    norm = os.path.normpath(home).rstrip("\\/")
    if len(norm) <= 3:
        return None
    variants = []
    for cand in (norm.replace("\\", "\\\\"), norm, norm.replace("\\", "/")):
        if cand and cand not in variants:
            variants.append(cand)
    variants.sort(key=len, reverse=True)
    pat = "(?:" + "|".join(re.escape(v) for v in variants) + r")(?=$|[\\/" + _STOP_CHARS + r"])"
    flags = re.IGNORECASE if os.name == "nt" else 0
    return re.compile(pat, flags)


_RE_HOME = _build_home_regex()


def _mask_path(s, home_re=None):
    """先将用户主目录统一替换为 ~，再将剩余绝对路径压成 …\\最后两段。"""
    if not isinstance(s, str) or not s:
        return s

    hre = _RE_HOME if home_re is None else home_re
    if hre is not None:
        s = hre.sub("~", s)

    def _repl_win(m):
        full = m.group(0)
        sep = "\\\\" if "\\\\" in full else ("/" if "/" in full else "\\")
        parts = [p for p in re.split(r"[\\/]+", full) if p]
        if len(parts) == 3 and parts[1].lower() == "users":
            return "…" + sep + parts[1] + sep + "***"
        if len(parts) > KEEP_TAIL:
            return "…" + sep + sep.join(parts[-KEEP_TAIL:])
        return "…" + sep + full

    def _repl_unix(m):
        full = m.group(0)
        parts = [p for p in full.split("/") if p]
        if len(parts) <= 2:
            return "…/" + parts[0] + "/***"
        return "…/" + "/".join(parts[-KEEP_TAIL:])

    s = _RE_WIN_ABS.sub(_repl_win, s)
    s = _RE_UNIX_HOME.sub(_repl_unix, s)
    return s


def _is_secret_key(key):
    low = str(key).lower()
    if low in SECRET_EXACT_KEYS:
        return True
    return any(tok in low for tok in SECRET_SUBSTR_KEYS)


def _mask_obj(o, drop_comments=False, home_re=None):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if drop_comments and str(k).startswith("_comment"):
                continue
            if _is_secret_key(k):
                out[k] = "***"
            else:
                out[k] = _mask_obj(v, drop_comments=drop_comments, home_re=home_re)
        return out
    if isinstance(o, list):
        return [_mask_obj(x, drop_comments=drop_comments, home_re=home_re) for x in o]
    if isinstance(o, str):
        return _mask_path(o, home_re=home_re)
    return o


def check_modules():
    """分层扫描 modules/<层>/<模块>/module.json + 验脚本语法"""
    mods = []
    if not os.path.isdir(MODULES):
        return mods
    for layer in sorted(os.listdir(MODULES)):
        layer_dir = os.path.join(MODULES, layer)
        if not os.path.isdir(layer_dir):
            continue
        for name in sorted(os.listdir(layer_dir)):
            d = os.path.join(layer_dir, name)
            if not os.path.isdir(d):
                continue
            mf = os.path.join(d, "module.json")
            ok_manifest, tool, cmd_count = False, "", 0
            if os.path.exists(mf):
                try:
                    with open(mf, encoding="utf-8") as f:
                        meta = json.load(f)
                    tool = meta.get("tool", "")
                    cmd_count = len(meta.get("commands", {}))
                    ok_manifest = bool(tool)
                except Exception:
                    ok_manifest = False
            else:
                # 2026-11-28：没有 module.json 的目录是**被别的模块引用的脚本库**，
                # 不是独立模块（如 observe/status、observe/alert 合并后）。
                # 以前会报「模块缺 manifest ❌」，属于误报，这里直接跳过。
                continue
            scripts, bad = [], []
            pd = os.path.join(d, "py")
            if os.path.isdir(pd):
                for f in sorted(os.listdir(pd)):
                    if not f.endswith(".py"):
                        continue
                    scripts.append(f)
                    fp = os.path.join(pd, f)
                    try:
                        with open(fp, encoding="utf-8") as sf:
                            src = sf.read()
                        compile(src, fp, "exec")
                    except SyntaxError as e:
                        bad.append("%s 第 %s 行: %s" % (f, e.lineno, e.msg))
                    except Exception as e:
                        bad.append("%s: %s" % (f, e))
            mods.append({"name": name, "layer": layer, "manifest_ok": ok_manifest,
                         "tool": tool, "commands": cmd_count,
                         "scripts": scripts, "bad": bad})
    return mods


def count_shared_scripts():
    """统计 modules/observe/ 下无 module.json 的共享脚本数（与主模块口径一致）。"""
    shared = 0
    obs = os.path.join(MODULES, "observe")
    if os.path.isdir(obs):
        for _layer in os.listdir(obs):
            _pd = os.path.join(obs, _layer, "py")
            if os.path.isdir(_pd):
                if not os.path.exists(os.path.join(obs, _layer, "module.json")):
                    shared += len([f for f in os.listdir(_pd) if f.endswith(".py")])
    return shared


def build_known_issues(mods, shared):
    """动态生成长期说明，避免脚本数/工具数写死后过时。"""
    total_scripts = sum(len(m["scripts"]) for m in mods)
    all_scripts = total_scripts + shared
    tool_cnt = sum(1 for m in mods if m.get("tool"))
    cmd_cnt = sum(m.get("commands", 0) for m in mods)
    return [
        "当前共 %d 个脚本（模块 %d + 共享 %d）；除 backup/rescue 的 export/restore 有意自包含外，其余走契约层（load/fetch/count_status_sql）"
        % (all_scripts, total_scripts, shared),
        "保命工具 export/restore 已并入 backup 层（自包含），并由备份脚本同步到两处 archive/tools/，插件坏了也能独立执行",
        "已声明 %d 个工具 / %d 个动作；**改完工作区代码要同步到 profile**"
        "（`~/.dsh/profiles/desktop/node_modules/dsh-memory-maint`），"
        "`lib/index.js` 的改动要重启宿主才生效" % (tool_cnt, cmd_cnt),
    ]


def check_core():
    return {
        "py_core": os.path.isdir(PY_CORE),
        "mem_db": os.path.exists(os.path.join(PY_CORE, "mem_db.py")),
    }


def check_db():
    try:
        from mem_db import count_status_sql, DB
    except Exception as e:
        return {"error": "契约层导入失败: %s" % e}
    info = {"path": DB, "exists": os.path.exists(DB)}
    if not info["exists"]:
        return info
    try:
        info["mtime"] = datetime.datetime.fromtimestamp(os.path.getmtime(DB)).strftime("%Y-%m-%d %H:%M")
        info["size_kb"] = round(os.path.getsize(DB) / 1024.0, 1)
        # 契约层用 SQL 数（count_status_sql），不再自己连库
        tiers = count_status_sql(DB)
        info["tiers"] = tiers
        info["total_active"] = sum(v["active"] for v in tiers.values() if v)
    except (sqlite3.Error, RuntimeError, OSError, ValueError) as e:
        # 2026-11-29 修：原来只捕 sqlite3.Error，
        # 但 mem_db.connect() 在「库损坏 / 不是 SQLite」时抛的是 **RuntimeError**，
        # 库路径是目录时也是 RuntimeError —— 漏捕就把堆栈直接冒到用户面前了。
        info["error"] = "%s: %s" % (type(e).__name__, e)
    return info


def collect_problems(mods, core, db):
    problems = []
    for m in mods:
        if not m["manifest_ok"]:
            problems.append("模块 %s 的 module.json 缺失或无效" % m["name"])
        for b in m["bad"]:
            problems.append("脚本 %s/%s → %s" % (m["name"], "py", b))
    if not core["mem_db"]:
        problems.append("契约层 py-core/mem_db.py 不存在")
    if not db.get("exists"):
        problems.append("记忆库不存在：%s" % db.get("path"))
    # 2026-11-29 修：库「存在但读不了」（损坏 / 不是 SQLite / 权限）时，
    # exists 是 True 但 error 有值 —— 原来这里不看 error，会报「一切正常」。
    elif db.get("error"):
        problems.append("记忆库读不了：%s | %s" % (db.get("path"), db.get("error")))
    return problems


def _plugin_meta():
    try:
        with open(os.path.join(ROOT, "package.json"), encoding="utf-8-sig") as f:
            d = json.load(f)
        return d.get("name") or "?", d.get("version") or "?"
    except Exception:
        return "?", "?"


def _workspace_root():
    # 2026-11-29（#22）：原来只试 `paths.workspace_root()`（从 __file__ 往上找）。
    # **从 profile 副本跑时 __file__ 不在工作区里，永远找不到** —— 实测踩到。
    # 现在：先按 __file__ 找；失败再按 cwd 找（从工作区跑 profile 那份时的常见情形）；
    # 都失败才认环境变量。
    try:
        import paths
        return str(paths.workspace_root())
    except Exception:
        pass
    try:
        import paths
        return str(paths.workspace_root(os.getcwd()))
    except Exception:
        pass
    env = os.environ.get("DSH_MEMORY_WORKSPACE")
    return env if env else None


def _state_dir(ws):
    env = os.environ.get("DSH_MEMORY_LOG_DIR")
    if env:
        return env
    if ws:
        return os.path.join(ws, "tools", "dsh-memory-maint", ".local", "state")
    return None


def _same_file_path(a, b):
    """两个**目录**路径是否指向同一处（大小写不敏感，Windows）。"""
    if not a or not b:
        return False
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _same_file(a, b):
    if not a or not b:
        return False
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _check_config_files(ws):
    """检测工作区配置与插件根配置各自存在性（防双份配置分裂）并读取生效那份。"""
    ws_cfg = os.path.join(ws, "tools", "dsh-memory-maint", "config.json") if ws else None
    plugin_cfg = os.path.join(ROOT, "config.json")
    ws_exists = bool(ws_cfg and os.path.exists(ws_cfg))
    plugin_exists = os.path.exists(plugin_cfg)
    split = bool(ws_exists and plugin_exists and not _same_file(ws_cfg, plugin_cfg))
    active = ws_cfg if ws_exists else (plugin_cfg if plugin_exists else None)

    cfg_raw = None
    cfg_error = None
    if active:
        try:
            with open(active, encoding="utf-8-sig") as f:
                cfg_raw = json.load(f)
            if not isinstance(cfg_raw, dict):
                cfg_error = "配置顶层不是 JSON 对象"
                cfg_raw = None
        except Exception as e:
            cfg_error = _mask_path("%s: %s" % (type(e).__name__, e))

    meta = {
        "active": _mask_path(active) if active else None,
        "workspace_exists": ws_exists,
        "plugin_root_exists": plugin_exists,
        "split": split,
    }
    return meta, cfg_raw, cfg_error


def _check_db_sidecars(db_path):
    """检查 SQLite -wal / -shm 伴生文件存在性与大小。"""
    out = {}
    for suffix, key in (("-wal", "wal"), ("-shm", "shm")):
        if not db_path:
            out[key] = {"exists": False, "size_kb": None}
            continue
        p = db_path + suffix
        exists = os.path.exists(p)
        size_kb = None
        if exists:
            try:
                size_kb = round(os.path.getsize(p) / 1024.0, 1)
            except OSError:
                size_kb = None
        out[key] = {"exists": exists, "size_kb": size_kb}
    return out


def _check_backup(ws, cfg_raw):
    """检查 memory-export/memory-all.json 是否存在及修改时间。"""
    export_dir = (
        os.environ.get("DSH_MEMORY_EXPORT_DIR")
        or os.environ.get("DSH_MEMORY_EXPORT")
    )
    if not export_dir and isinstance(cfg_raw, dict):
        b = cfg_raw.get("backup")
        if isinstance(b, dict) and isinstance(b.get("exportDir"), str) and b["exportDir"].strip():
            cand = b["exportDir"].strip()
            export_dir = cand if os.path.isabs(cand) or not ws else os.path.join(ws, cand)
    if not export_dir and ws:
        export_dir = os.path.join(ws, "memory-export")

    if not export_dir:
        return {"export_dir": None, "path": None, "exists": False, "mtime": None, "size_kb": None}

    fp = os.path.join(export_dir, "memory-all.json")
    exists = os.path.exists(fp)
    mtime = None
    size_kb = None
    if exists:
        try:
            mtime = datetime.datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M")
            size_kb = round(os.path.getsize(fp) / 1024.0, 1)
        except OSError:
            pass
    return {
        "export_dir": _mask_path(export_dir),
        "path": _mask_path(fp),
        "exists": exists,
        "mtime": mtime,
        "size_kb": size_kb,
    }


def _read_loaded_actions(ws):
    """读宿主写的 loaded-actions.json。读不了/坏了都返回 None（当"无记录"）。"""
    sd = _state_dir(ws)
    if not sd:
        return None
    p = os.path.join(sd, "loaded-actions.json")
    if not os.path.exists(p):
        return None
    try:
        with io.open(p, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        # 读到半个 JSON 也当"无记录"——**绝不拖崩 status**（宿主那边是原子写，
        # 正常不会有半截；这里只是最后一道保险）
        return None


def _disk_actions():
    """磁盘上 module.json 声明的全部动作：{(tool, action): script}"""
    out = {}
    mods_dir = os.path.join(ROOT, "modules")
    if not os.path.isdir(mods_dir):
        return out
    for layer in sorted(os.listdir(mods_dir)):
        base = os.path.join(mods_dir, layer)
        if not os.path.isdir(base):
            continue
        for dir_name in sorted(os.listdir(base)):
            mf = os.path.join(base, dir_name, "module.json")
            if not os.path.exists(mf):
                continue
            try:
                with io.open(mf, encoding="utf-8") as f:
                    meta = json.load(f)
            except Exception:
                continue
            tool = meta.get("tool")
            if not tool:
                continue
            for act, spec in (meta.get("commands") or {}).items():
                script = spec if isinstance(spec, str) else (spec or {}).get("script") or ""
                out[(tool, act)] = script
    return out


def _pid_alive(pid):
    """进程还在不在。Windows 上用 OpenProcess，不用 os.kill(pid, 0)。"""
    if not pid:
        return False
    if os.name != "nt":
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    try:
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        # 还活着的话退出码是 STILL_ACTIVE(259)
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return bool(ok) and code.value == 259
    except Exception:
        return False


def _check_tool_sync(ws):
    """对比「宿主加载的动作」和「磁盘上的动作」。

    返回 dict：
      status: 'ok' | 'none' | 'stale' | 'other-copy'
      text:   给人看的一行摘要
      lines:  详细 diff（只在不一致时非空）
      is_problem: 要不要算进 problems（只有 stale 算）
    """
    info = _read_loaded_actions(ws)
    if not info:
        return {"status": "none",
                "text": "· 尚无记录（还没通过宿主启动过）",
                "lines": [], "is_problem": False}

    # 闸②：宿主进程已经不在 → 这是历史旧记录
    if not _pid_alive(info.get("hostPid")):
        return {"status": "none",
                "text": "· 尚无记录（上次的宿主已退出，那条记录已过期）",
                "lines": [], "is_problem": False}

    # 闸①：宿主加载的副本 vs 当前脚本所在
    #
    # 2026-11-29 实测修正：**工作区和 profile 本来就不是同一份** ——
    #   工作区 tools/dsh-memory-maint  = 开发版（改这里）
    #   profile/node_modules/...       = 运行版（宿主跑这个）
    # 这是正常的工作方式，报成"⚠ 不一致"会让 status 永远红、daily 永远提示。
    #
    # 正确做法：
    #   · 当前在**开发目录** → 动作对比**跳过**（比的是两份不同代码，没意义），只中性说明
    #   · 当前就在**宿主加载的那份** → 正常比对（这时才可能真发现"改了没重启"）
    host_root = info.get("pluginRoot") or ""
    if host_root and not _same_file_path(host_root, ROOT):
        return {"status": "other-copy",
                "text": "· 宿主跑的是 profile 副本，当前在开发目录（动作对比跳过）",
                "lines": [], "is_problem": False}

    loaded = {}
    for t_ in (info.get("tools") or []):
        tool = t_.get("tool")
        for a in (t_.get("actions") or []):
            if tool and a.get("action"):
                loaded[(tool, a["action"])] = a.get("script") or ""
    disk = _disk_actions()

    only_disk = sorted(set(disk) - set(loaded))      # 磁盘新增（未加载）
    only_host = sorted(set(loaded) - set(disk))      # 磁盘已删（宿主仍残留）
    changed = sorted(k for k in (set(disk) & set(loaded)) if disk[k] != loaded[k])

    n_loaded = len(loaded)
    if not (only_disk or only_host or changed):
        return {"status": "ok",
                "text": "✅ 已同步（%d 个工具 / %d 个动作）" % (
                    len(info.get("tools") or []), n_loaded),
                "lines": [], "is_problem": False}

    lines = []
    if only_disk:
        lines.append("磁盘新增（未加载）：%s" %
                     ", ".join("%s:%s" % k for k in only_disk[:6]) +
                     ("…" if len(only_disk) > 6 else ""))
    if only_host:
        lines.append("磁盘已删（宿主仍残留）：%s" %
                     ", ".join("%s:%s" % k for k in only_host[:6]) +
                     ("…" if len(only_host) > 6 else ""))
    if changed:
        lines.append("脚本路径已变更：%s" %
                     ", ".join("%s:%s" % k for k in changed[:6]) +
                     ("…" if len(changed) > 6 else ""))
    lines.append("→ 重启宿主即可同步")

    # 版本附注：只在"磁盘版本 < 宿主已加载版本"时加，不瞎猜
    try:
        with io.open(os.path.join(ROOT, "package.json"), encoding="utf-8") as f:
            disk_ver = json.load(f).get("version")
    except Exception:
        disk_ver = None
    host_ver = info.get("version")
    if disk_ver and host_ver and disk_ver != host_ver:
        # 粗略比：只判断"看起来更低"，不做完整 semver
        try:
            def _v(s):
                return tuple(int(x) for x in str(s).split(".")[:3])
            if _v(disk_ver) < _v(host_ver):
                lines.append("磁盘版本 %s 低于宿主已加载的 %s —— 可能装的是旧版" %
                             (disk_ver, host_ver))
        except Exception:
            pass

    return {"status": "stale",
            "text": "⚠ 不一致（宿主加载 %d 个动作，磁盘 %d 个）" % (n_loaded, len(disk)),
            "lines": lines, "is_problem": True}


def _check_http_server():
    """本地配置 HTTP 服务探活：127.0.0.1:19527（固定），严格 300ms 超时。"""
    # 2026-11-29（#25）：端口固定 19527 —— 和 lib/index.js 保持一致。
    # 原来这里读环境变量，但前端写死 19527，两边一改一不改就永远对不上。
    port = 19527
    host = "127.0.0.1"
    t0 = time.monotonic()
    conn = None
    try:
        conn = http.client.HTTPConnection(host, port, timeout=0.3)
        conn.request("GET", "/config")
        resp = conn.getresponse()
        resp.read(256)
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
        return {
            "host": host,
            "port": port,
            "reachable": True,
            "status_code": resp.status,
            "elapsed_ms": elapsed_ms,
            "error": None,
        }
    except Exception as e:
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
        return {
            "host": host,
            "port": port,
            "reachable": False,
            "status_code": None,
            "elapsed_ms": elapsed_ms,
            "error": _mask_path("%s: %s" % (type(e).__name__, e)),
        }
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _tail_lines(path, n):
    if not path or not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
        return lines[-n:]
    except OSError:
        return []


def _parse_errors_jsonl(lines, home_re=None):
    """每行尽量还原为真实 JSON 对象并脱敏；解析失败才退回脱敏原串。"""
    out = []
    for raw in lines:
        try:
            obj = json.loads(raw)
            out.append(_mask_obj(obj, home_re=home_re))
        except Exception:
            out.append(_mask_path(raw, home_re=home_re))
    return out


def collect_diag():
    """收集面向 AI 与人类共读的诊断包（英文稳定 schema）。"""
    pkg_name, pkg_ver = _plugin_meta()
    ws = _workspace_root()
    st = _state_dir(ws)

    mods = check_modules()
    shared = count_shared_scripts()
    core = check_core()
    db_raw = check_db()
    problems = [_mask_path(p) for p in collect_problems(mods, core, db_raw)]

    cfg_meta, cfg_raw, cfg_error = _check_config_files(ws)
    if cfg_error:
        problems.append("配置文件无法读取：%s | %s" % (cfg_meta.get("active") or "config.json", cfg_error))

    db_diag = _mask_obj(db_raw)
    db_diag["sidecars"] = _check_db_sidecars(db_raw.get("path"))

    env_vars = {}
    for k in ENV_KEYS:
        val = os.environ.get(k)
        env_vars[k] = _mask_path(val) if val is not None else None

    errs_raw = _tail_lines(os.path.join(st, "errors.jsonl") if st else None, 12)
    run_raw = _tail_lines(os.path.join(st, "runtime.log") if st else None, 12)
    sync_raw = _tail_lines(os.path.join(st, "tool-sync.log") if st else None, 8)

    backup_info = _check_backup(ws, cfg_raw)
    http_info = _check_http_server()

    masked_cfg = (
        {"error": cfg_error}
        if cfg_error
        else (_mask_obj(cfg_raw, drop_comments=True) if cfg_raw is not None else None)
    )

    total_scripts = sum(len(m["scripts"]) for m in mods)
    in_node_modules = "node_modules" in ROOT.replace("\\", "/").split("/")

    return {
        "schema_version": DIAG_SCHEMA_VERSION,
        "ok": not problems,
        "problems": problems,
        "plugin": {
            "name": pkg_name,
            "version": pkg_ver,
            "run_root": _mask_path(ROOT),
            "in_node_modules": in_node_modules,
        },
        "env": {
            "os": platform.platform(),
            "python": sys.version.split()[0],
            "workspace": _mask_path(ws) if ws else None,
            "state_dir": _mask_path(st) if st else None,
            "config_files": cfg_meta,
            "vars": env_vars,
        },
        "checks": {
            "modules": {
                "count": len(mods),
                "scripts": total_scripts,
                "shared_scripts": shared,
                "detail": [
                    {
                        "name": m["name"],
                        "layer": m["layer"],
                        "tool": m["tool"],
                        "commands": m["commands"],
                        "scripts": len(m["scripts"]),
                        "manifest_ok": m["manifest_ok"],
                        "bad": m["bad"],
                    }
                    for m in mods
                ],
            },
            "core": core,
            "db": db_diag,
            "backup": backup_info,
            "http_config_server": http_info,
        },
        "logs": {
            "errors_jsonl": _parse_errors_jsonl(errs_raw),
            "runtime_log": [_mask_path(x) for x in run_raw],
            "tool_sync_log": [_mask_path(x) for x in sync_raw],
        },
        "config": masked_cfg,
    }


def render_diag_text(d):
    """倒金字塔渲染：前 10 行置顶结论头，中段只展开非空日志，尾段给脱敏配置与环境明细。"""
    out = []
    pl = d.get("plugin") or {}
    env = d.get("env") or {}
    chk = d.get("checks") or {}
    mods = chk.get("modules") or {}
    db = chk.get("db") or {}
    bk = chk.get("backup") or {}
    hp = chk.get("http_config_server") or {}
    logs = d.get("logs") or {}
    probs = d.get("problems") or []

    # ---- 顶部结论头（控制在前 10 行内） ----
    if db.get("error"):
        db_brief = "❌ 读不了"
    elif not db.get("exists"):
        db_brief = "❌ 不存在"
    else:
        db_brief = "✅ %s KB / %s active" % (db.get("size_kb", "?"), db.get("total_active", "?"))
    bk_brief = ("✅ %s" % (bk.get("mtime") or "存在")) if bk.get("exists") else "⚠ 缺失"
    hp_brief = ("✅ :%s (%sms)" % (hp.get("port"), hp.get("elapsed_ms"))) if hp.get("reachable") else ("未监听 :%s" % hp.get("port"))
    err_cnt = len(logs.get("errors_jsonl") or [])

    out.append("=== dsh-memory-maint 诊断包（schema v%s）===" % d.get("schema_version", DIAG_SCHEMA_VERSION))
    out.append("状态：%s" % ("✅ 正常（0 个问题）" if d.get("ok") else "❌ 异常（%d 个问题）" % len(probs)))
    out.append("插件：%s v%s | OS：%s | Python：%s" % (
        pl.get("name", "?"), pl.get("version", "?"), env.get("os", "?"), env.get("python", "?")))
    out.append("概况：模块 %s / 脚本 %s | 库 %s | 备份 %s | HTTP %s | 最近错误 %d 条" % (
        mods.get("count", 0), mods.get("scripts", 0), db_brief, bk_brief, hp_brief, err_cnt))
    if probs:
        out.append("问题：")
        for p in probs:
            out.append("  ✗ %s" % p)
    out.append("")

    # ---- 中段：只展开有内容的日志（空日志压成一行，不截断长行） ----
    log_specs = (
        ("errors.jsonl", logs.get("errors_jsonl") or []),
        ("runtime.log", logs.get("runtime_log") or []),
        ("tool-sync.log", logs.get("tool_sync_log") or []),
    )
    empty_logs = []
    for title, items in log_specs:
        if not items:
            empty_logs.append(title)
            continue
        out.append("## 日志：%s（%d 条）" % (title, len(items)))
        for item in items:
            if isinstance(item, str):
                out.append("  | " + item)
            else:
                out.append("  | " + json.dumps(item, ensure_ascii=False))
        out.append("")
    if empty_logs:
        out.append("空日志（无记录）：%s" % "、".join(empty_logs))
        out.append("")

    # ---- 尾段：体检明细 + 环境与双配置分裂 + 脱敏配置 ----
    out.append("## 体检明细")
    shared = mods.get("shared_scripts", 0)
    out.append("  模块：%d 个 / 脚本 %d 个%s" % (
        mods.get("count", 0), mods.get("scripts", 0),
        ("（另有 %d 个共享脚本）" % shared) if shared else ""))
    for m in mods.get("detail") or []:
        flag = "✅" if (m.get("manifest_ok") and not m.get("bad")) else "❌"
        out.append("    %s %s/%s (%s) 命令 %d / 脚本 %d%s" % (
            flag, m.get("layer", ""), m.get("name", ""), m.get("tool") or "无",
            m.get("commands", 0), m.get("scripts", 0),
            (" 坏 %d" % len(m.get("bad") or [])) if m.get("bad") else ""))
        for b in m.get("bad") or []:
            out.append("      ✗ %s" % b)
    core = chk.get("core") or {}
    out.append("  契约层：py_core=%s mem_db=%s" % (core.get("py_core"), core.get("mem_db")))

    sc = db.get("sidecars") or {}
    wal = sc.get("wal") or {}
    shm = sc.get("shm") or {}
    wal_s = ("存在 %s KB" % wal.get("size_kb")) if wal.get("exists") else "无"
    shm_s = ("存在 %s KB" % shm.get("size_kb")) if shm.get("exists") else "无"
    out.append("  记忆库：%s | exists=%s | size=%s KB | -wal=%s | -shm=%s" % (
        db.get("path") or "?", db.get("exists"), db.get("size_kb"), wal_s, shm_s))
    if db.get("error"):
        out.append("    error: %s" % db["error"])
    elif db.get("tiers"):
        tier_parts = ["%s=%d" % (t, v["active"]) for t, v in db["tiers"].items() if v]
        out.append("    active 分层：%s" % (" ".join(tier_parts) or "无"))

    out.append("  导出备份：%s | exists=%s | mtime=%s | size=%s KB" % (
        bk.get("path") or "（未知）", bk.get("exists"), bk.get("mtime") or "-", bk.get("size_kb")))
    out.append("  本地 HTTP：%s:%s | reachable=%s | status=%s | %sms%s" % (
        hp.get("host"), hp.get("port"), hp.get("reachable"), hp.get("status_code"),
        hp.get("elapsed_ms"), (" | %s" % hp["error"]) if hp.get("error") else ""))
    out.append("")

    out.append("## 运行环境（已脱敏）")
    out.append("  运行根：%s%s" % (
        pl.get("run_root") or "?",
        "（desktop/node_modules 副本）" if pl.get("in_node_modules") else "（开发目录）"))
    out.append("  工作区：%s" % (env.get("workspace") or "（未找到）"))
    out.append("  state 目录：%s" % (env.get("state_dir") or "（未找到）"))
    cf = env.get("config_files") or {}
    out.append("  配置文件：active=%s | workspace_exists=%s | plugin_root_exists=%s%s" % (
        cf.get("active") or "（无，使用内置默认）",
        cf.get("workspace_exists"), cf.get("plugin_root_exists"),
        " ⚠ 存在双份配置" if cf.get("split") else ""))

    env_vars = env.get("vars") or {}
    set_vars = [(k, v) for k, v in env_vars.items() if v is not None]
    unset_vars = [k for k, v in env_vars.items() if v is None]
    if set_vars:
        out.append("  环境变量（已设置）：")
        for k, v in set_vars:
            out.append("    %s = %s" % (k, v))
    if unset_vars:
        out.append("  环境变量（未设置）：%s" % ", ".join(unset_vars))
    out.append("")

    out.append("## 配置（已脱敏，省略 _comment）")
    out.append(json.dumps(d.get("config"), ensure_ascii=False, indent=2))
    out.append("")
    out.append("=== 诊断包结束 ===")
    return "\n".join(out)


def selftest():
    """只验脱敏、JSONL 还原与倒金字塔渲染，不依赖真实环境/网络/数据库。"""
    passed, failed = [], []

    def check(name, cond, detail=""):
        (passed if cond else failed).append(name + ((" -> " + str(detail)) if detail and not cond else ""))

    fake_home_re = _build_home_regex(r"C:\Users\alice")

    # ① 主目录三种写法统一替换成 ~
    m_bs = _mask_path(r"C:\Users\alice\docs\a.md", home_re=fake_home_re)
    m_fs = _mask_path("C:/Users/alice/docs/a.md", home_re=fake_home_re)
    m_bs2 = _mask_path(r"C:\\Users\\alice\\docs\\a.md", home_re=fake_home_re)
    check("home 单反斜杠替换为 ~", m_bs == r"~\docs\a.md", m_bs)
    check("home 正斜杠替换为 ~", m_fs == "~/docs/a.md", m_fs)
    check("home 双反斜杠替换为 ~", m_bs2 == r"~\\docs\\a.md", m_bs2)

    # ② 其余绝对路径脱敏（含单反斜杠、正斜杠、双反斜杠）
    p_bs = _mask_path(r"D:\Users\hidden\User\Documents\ws\tools\x", home_re=fake_home_re)
    p_fs = _mask_path("D:/Users/hidden/Documents/ws/tools/x", home_re=fake_home_re)
    p_bs2 = _mask_path(r'{"err":"D:\\Users\\hidden\\ws\\tools\\x"}', home_re=fake_home_re)
    check("Windows 反斜杠路径保留最后两段", r"tools\x" in p_bs and "hidden" not in p_bs, p_bs)
    check("Windows 正斜杠路径保留最后两段", "tools/x" in p_fs and "hidden" not in p_fs, p_fs)
    check("JSON 双反斜杠路径不漏用户名", r"tools\\x" in p_bs2 and "hidden" not in p_bs2, p_bs2)

    # ③ 敏感键精确/子串脱敏，且不误杀 keyword/keywords
    masked = _mask_obj(
        {
            "_comment": "注释应被删",
            "token": "abc123",
            "apiKey": "xyz",
            "key": "raw-key",
            "keyword": "保留我",
            "keywords": ["备份", "恢复"],
            "nested": {"password": "p", "agent": "鱼"},
        },
        drop_comments=True,
        home_re=fake_home_re,
    )
    check("token 被脱敏", masked["token"] == "***")
    check("apiKey 被脱敏", masked["apiKey"] == "***")
    check("完整键名 key 被脱敏", masked["key"] == "***")
    check("keyword 不被误杀", masked["keyword"] == "保留我", masked["keyword"])
    check("keywords 不被误杀", masked["keywords"] == ["备份", "恢复"], masked["keywords"])
    check("嵌套 password 被脱敏", masked["nested"]["password"] == "***")
    check("_comment 键被过滤", "_comment" not in masked)

    # ④ errors.jsonl 解析为真实对象，坏行退回脱敏字符串
    parsed_errs = _parse_errors_jsonl(
        [
            r'{"script":"x.py","error":"open D:\\Users\\hidden\\ws\\tools\\a.db failed"}',
            r"broken line C:\Users\alice\secret.txt",
        ],
        home_re=fake_home_re,
    )
    check("errors.jsonl 合法行还原为 dict", isinstance(parsed_errs[0], dict))
    check("errors.jsonl dict 内路径已脱敏", "hidden" not in parsed_errs[0]["error"], parsed_errs[0]["error"])
    check("errors.jsonl 坏行退回脱敏串", isinstance(parsed_errs[1], str) and "alice" not in parsed_errs[1], parsed_errs[1])

    # ⑤ 倒金字塔渲染：顶部结论头、不截断长行、空日志压成一行
    long_msg = "E" * 380 + "_TAIL_MARKER"
    fake_diag = {
        "schema_version": DIAG_SCHEMA_VERSION,
        "ok": False,
        "problems": ["记忆库不存在：~\\memory.db"],
        "plugin": {"name": "dsh-memory-maint", "version": "0.5.1", "run_root": r"~\ws\dsh-memory-maint", "in_node_modules": False},
        "env": {
            "os": "Windows-11",
            "python": "3.12.0",
            "workspace": r"~\ws",
            "state_dir": r"~\ws\.local\state",
            "config_files": {"active": r"~\ws\config.json", "workspace_exists": True, "plugin_root_exists": False, "split": False},
            "vars": {"DSH_MEMORY_WORKSPACE": r"~\ws", "DSH_MEMORY_DB": None},
        },
        "checks": {
            "modules": {"count": 4, "scripts": 17, "shared_scripts": 2, "detail": []},
            "core": {"py_core": True, "mem_db": True},
            "db": {"path": r"~\memory.db", "exists": False, "sidecars": {"wal": {"exists": False, "size_kb": None}, "shm": {"exists": False, "size_kb": None}}},
            "backup": {"path": r"~\memory-all.json", "exists": False, "mtime": None, "size_kb": None},
            "http_config_server": {"host": "127.0.0.1", "port": 19527, "reachable": False, "status_code": None, "elapsed_ms": 1.2, "error": "refused"},
        },
        "logs": {
            "errors_jsonl": [{"msg": long_msg}],
            "runtime_log": [],
            "tool_sync_log": [],
        },
        "config": {"agent": {"name": "鱼"}},
    }
    txt = render_diag_text(fake_diag)
    top10 = "\n".join(txt.splitlines()[:10])
    check("结论头置顶在前 10 行", "异常（1 个问题）" in top10 and "记忆库不存在" in top10, top10)
    check("长日志不被 [:300] 硬切", "_TAIL_MARKER" in txt)
    check("空日志压成一行", "空日志（无记录）：runtime.log、tool-sync.log" in txt)
    check("渲染包含结束行", "=== 诊断包结束 ===" in txt)

    total = len(passed) + len(failed)
    print("memory-status 自测：%d 通过 / %d 失败 / 共 %d" % (len(passed), len(failed), total))
    for f in failed:
        print("  ❌ %s" % f)
    return 0 if not failed else 1


def _write_out_file(out_path, text):
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")


def run_diag(as_json, out_path):
    d = collect_diag()
    text = json.dumps(d, ensure_ascii=False, indent=2) if as_json else render_diag_text(d)
    if out_path:
        _write_out_file(out_path, text)
        print("诊断包已写到：%s" % out_path)
        print("（把整个文件贴给 AI 或插件开发者，或作为 issue 附件；已自动脱敏）")
        if d["ok"]:
            print("结论：✅ 诊断包已生成（当前无异常）")
        else:
            print("结论：⚠ 诊断包已生成（发现 %d 个问题）" % len(d["problems"]))
    else:
        print(text)
        if not as_json:
            print()
            print("结论：✅ 诊断包已输出（用 --out 文件名 可以存成文件）")
    return 0


def run_status(as_json, out_path):
    mods = check_modules()
    shared = count_shared_scripts()
    core = check_core()
    db = check_db()
    problems = collect_problems(mods, core, db)
    # 2026-11-29（#22）：宿主加载的动作 vs 磁盘上的动作。
    # 只有"真不一致"才进 problems；"尚无记录"是中性信息（新用户/CI 都很正常）。
    tool_sync = _check_tool_sync(_workspace_root())
    if tool_sync.get("is_problem"):
        msg = "宿主加载的工具与磁盘不一致：%s" % tool_sync["text"].lstrip("⚠ ")
        if tool_sync.get("lines"):
            msg += " —— " + "；".join(tool_sync["lines"][:2])
        problems.append(msg)
    known_issues = build_known_issues(mods, shared)

    total_scripts = sum(len(m["scripts"]) for m in mods)
    result = {
        "ok": not problems,
        "modules": len(mods),
        "scripts": total_scripts,
        "detail": [{"name": m["name"], "tool": m["tool"], "commands": m["commands"],
                    "scripts": len(m["scripts"]), "bad": len(m["bad"])} for m in mods],
        "core": core,
        "db": db,
        "problems": problems,
        "known_issues": known_issues,
        "tool_sync": {"status": tool_sync["status"], "text": tool_sync["text"],
                      "lines": tool_sync.get("lines") or []},
    }

    if as_json:
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if out_path:
            _write_out_file(out_path, text)
            print("自检 JSON 已写到：%s" % out_path)
        else:
            print(text)
        return 0 if not problems else 1

    lines = []
    lines.append("=== dsh-memory-maint 自检 ===\n")
    lines.append("模块 %d 个 / 脚本 %d 个%s" % (
        len(mods), total_scripts,
        ("（另有 %d 个共享脚本，共 %d 个 .py）" % (shared, total_scripts + shared)) if shared else ""))
    for m in mods:
        flag = "✅" if (m["manifest_ok"] and not m["bad"]) else "❌"
        lines.append("  %s %-8s %-8s %-12s 命令 %d / 脚本 %d%s"
                     % (flag, m["layer"][:8], m["name"], m["tool"] or "(无 tool)", m["commands"], len(m["scripts"]),
                        ("  坏 %d" % len(m["bad"])) if m["bad"] else ""))
        for b in m["bad"]:
            lines.append("       ✗ %s" % b)

    # 2026-11-24：DEVELOPING.md 移进 docs/ 了，两处都找
    dev_doc = os.path.join(ROOT, "DEVELOPING.md")
    if not os.path.exists(dev_doc):
        dev_doc = os.path.join(ROOT, "docs", "DEVELOPING.md")
    lines.append("\n契约层: %s" % ("✅ py-core/mem_db.py" if all(core.values()) else "❌ 缺文件"))
    lines.append("维护规范: %s" % ("✅ DEVELOPING.md" if os.path.exists(dev_doc) else "⚠ 缺 DEVELOPING.md（改插件前先看它）"))
    if db.get("error"):
        lines.append("记忆库: ❌ %s" % db["error"])
    elif not db.get("exists"):
        lines.append("记忆库: ❌ 不存在 %s" % db.get("path"))
    else:
        lines.append("记忆库: ✅ %s（%s，%s KB，共 %d 条 active）"
                     % (db["path"].split("/")[-1], db.get("mtime", "?"),
                        db.get("size_kb", "?"), db.get("total_active", 0)))
        for t, v in (db.get("tiers") or {}).items():
            if v:
                lines.append("    %-8s active %3d  stale %3d  archived %3d" % (t, v["active"], v["stale"], v["archived"]))

    # 2026-11-29（#22）：宿主加载状态。✅ 和 · 都算正常，只有 ⚠ 进 problems。
    lines.append("宿主加载: %s" % tool_sync["text"])
    for _l in (tool_sync.get("lines") or []):
        lines.append("    %s" % _l)

    lines.append("\n已知问题（长期）：")
    for i in known_issues:
        lines.append("  · %s" % i)

    lines.append("\n结论：%s" % ("✅ 一切正常" if not problems else "❌ %d 个问题" % len(problems)))
    if problems:
        for p in problems:
            lines.append("  ✗ %s" % p)

    text = "\n".join(lines)
    if out_path:
        _write_out_file(out_path, text)
        print("自检结果已写到：%s" % out_path)
    else:
        print(text)
    return 0 if not problems else 1


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()

    as_diag = "--diag" in args
    as_json = "--json" in args
    out_path = None
    if "--out" in args:
        idx = args.index("--out")
        if idx + 1 >= len(args) or args[idx + 1].startswith("--"):
            print("❌ --out 后面需要跟目标文件路径")
            return 1
        out_path = args[idx + 1]

    if as_diag:
        return run_diag(as_json=as_json, out_path=out_path)
    return run_status(as_json=as_json, out_path=out_path)


if __name__ == "__main__":
    sys.exit(main())
