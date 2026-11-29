# -*- coding: utf-8 -*-
"""记忆维护统一入口（转发器）。不重写逻辑，只把子命令转发给现有脚本。

五思（2026-11-17 初版，2026-11-24 改造 = 第 1 级）
  目的：脚本三十多个，靠 ls 才想得全；给一个入口降低"要记住的名字数"。
        而且 CLI 名字（mem.py check audit）和 MCP 工具名（mem_check）不一致，
        两套要记，容易混。
  方案：**转发而不是重写**——调 subprocess 跑原脚本，原脚本一行不改、随时能退回直跑。
        **分组和命令从各 module.json 读**，不再硬编码第二份（2026-11-24 改）：
        原来 GROUPS 是手抄的，已经落后——module.json 里 mem_check 有 13 个命令，
        GROUPS 只抄了 8 个（daily/promises/weight2 都没）。一份数据两处维护必然走样。
        **也支持直接写动作名**：`mem.py daily` 等价于 `mem.py check daily`。
  边界：① 只转发，不复制逻辑 ② 找不到脚本时报清楚缺哪个 ③ 保留原脚本退出码
        ④ 动作名跨组重名时**报歧义并列出候选**，不瞎猜
  验证：① `mem.py list` 能列出 module.json 里的全部命令
        ② `mem.py check refs` 与直接跑 check-memory-refs.py 输出一致
        ③ `mem.py daily`（不带组名）能找到 ④ 传错名字提示可用项而不是崩
  退路：删掉本文件即可，原脚本全部可用。

用法：
  python mem.py list                  # 看所有组和命令
  python mem.py check                 # 全量体检（order 里那几项依次跑）
  python mem.py check refs            # 只跑文件引用检查
  python mem.py archive lesson:xxx     # 归档（补闭环）
  python mem.py daily                 # 日常体检
  python mem.py maint dedup           # 去重扫描
  python mem.py expand "备份"          # 关系展开
"""
import json
import os
import subprocess
import sys
from pathlib import Path

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = Path(__file__).resolve().parent
PY = sys.executable


def load_groups():
    """从 modules/<层>/<模块>/module.json 读分组。

    组的名字取 `tool` 去掉 `mem_` 前缀：mem_check → check、mem_maint → maint。
    这样加模块/加命令只改 module.json，本文件不用动。
    """
    groups = {}
    mod_root = HERE.parent / "modules"
    if not mod_root.is_dir():
        return groups
    for layer in sorted(mod_root.iterdir()):
        if not layer.is_dir():
            continue
        for mod in sorted(layer.iterdir()):
            mf = mod / "module.json"
            if not mf.is_file():
                continue
            try:
                m = json.loads(mf.read_text(encoding="utf-8"))
            except Exception:
                continue
            tool = str(m.get("tool") or "")
            gname = tool[4:] if tool.startswith("mem_") else (tool or mod.name)
            cmds = {}
            for k, v in (m.get("commands") or {}).items():
                if isinstance(v, dict):
                    rel = v.get("script")
                    preset = list(v.get("args") or [])
                else:
                    rel, preset = v, []
                # module.json 里的路径是**相对模块目录**（py/xxx.py），
                # 这里就地拼成完整路径——早期版本直接 HERE/rel 会全部"缺少脚本"。
                # 2026-11-24：**args 也要带上**！原来只取 script，导致 `mem.py clear`
                # （module.json 里写着 args: ["--clear-errors", "--yes"]）变成了不带参数的
                # `memory-alert.py`，只打印告警、根本没清。全量测试时才抓到。
                cmds[k] = {"script": str(mod / rel) if rel else None, "args": preset}
            groups[gname] = {
                "desc": str(m.get("description") or ""),
                "cmds": cmds,
                "order": list(m.get("order") or []),
                "layer": layer.name,
                "module": mod.name,
            }
    return groups


def find_command(groups, name):
    """按动作名跨组查找。返回 (组名, 脚本) 或 (None, 候选列表)。

    重名时不猜——报歧义让人指一下。
    """
    hits = [(g, info["cmds"][name]) for g, info in groups.items() if name in info["cmds"]]
    if len(hits) == 1:
        return hits[0][0], hits[0][1]
    return None, [g for g, _ in hits]


def run(spec, extra=None):
    """跑一个命令。spec 可以是 {"script","args"} 或纯路径字符串。"""
    if isinstance(spec, dict):
        script, preset = spec.get("script"), list(spec.get("args") or [])
    else:
        script, preset = spec, []
    # script 现在已是完整路径（load_groups 里拼好的）
    path = Path(script) if script else None
    if path is None or not path.exists():
        print("  ✗ 缺少脚本: %s" % script)
        return 127
    # 2026-11-24：**module.json 里声明的 args 要带上前置**，再接调用方传的。
    # 原来完全丢了 args，导致 `mem.py clear` 跑成了不带 --clear-errors 的 memory-alert.py。
    cmd = [PY, str(path)] + preset + (extra or [])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        out = (r.stdout or "").strip()
        if out:
            print(out)
        if r.stderr and r.returncode != 0:
            err_full = r.stderr or ""
            # 2026-11-29（#20 方案 A）：**记忆库不存在**是最常见的情况（没装 meow-memory），
            # 不打调用栈，改打一段能照着做的说明。
            if "记忆库不存在" in err_full:
                print_missing_db_help(err_full)
                return r.returncode
            # 其它错误：只打**最后一行**（错误原因通常在末尾），前面是调用栈——截断前 300 字
            # 会把 FileNotFoundError 那行切掉，用户只看到 `File "C:\..."`（2026-11-24 全量测试抓到）
            err_lines = [l for l in err_full.splitlines() if l.strip()]
            tail = err_lines[-1] if err_lines else ""
            print("  [stderr] %s" % tail[:300])
        return r.returncode
    except Exception as e:
        print("  ✗ 执行失败 %s: %s" % (script, e))
        return 1


def print_missing_db_help(err_text):
    """记忆库不存在时的说明。**只有它知道动作表**，所以提示放在这里。

    2026-11-29（#20 方案 A）。
    研究结论（issue #20，37 个动作在完全无库的隔离工作区逐个跑）：
      真不依赖活库 5 个：diag / list / help / start / file
      读了空库（能跑但 0 条）9 个，其余 21 个报错。
    """
    path = ""
    for line in err_text.splitlines():
        if "记忆库不存在" in line:
            # 2026-11-29（#20 后续）：异常文本是「记忆库不存在: <路径> —— 本插件不负责…」，
            # 半角冒号 + 「——」分隔。按冒号切会连后面的建议一起吞掉，
            # 实测显示成「找的是：mem.py list / start / file / status」（路径丢了）。
            rest = line.split("记忆库不存在", 1)[1].lstrip("：:").strip()
            path = rest.split("——", 1)[0].split("—", 1)[0].strip()
            break

    print("  ✗ 这个动作需要记忆库，但没找到。")
    if path:
        print("    找的是：%s" % path)
    print()
    print("  本插件**不负责写记忆**（那是 meow-memory 的事），它维护的是 meow-memory 的库。")
    print("  所以先确认：你的 DSH 装了 meow-memory 吗？")
    print()
    print("    · 没装 → 装上它之后，本插件的全部动作都能用")
    print("    · 装了但这台机器还没建库 → 跟它对话一次，它会自己建")
    print("    · 库在别的路径 → 设 `DSH_MEMORY_DB` 指过去，或在设置页改 `paths.memoryDb`")
    print()
    print("  没有库也能用的动作：")
    print("    mem.py list          看全部动作")
    print("    mem.py start         开工清单（不读库）")
    print("    mem.py file <词>     查文档与导出副本（读 memory-export/，不读活库）")
    print("    mem.py status 插件自检（--diag 出诊断包）")


def show_list(groups, as_json=False):
    if as_json:
        # 2026-11-24：给"接别的工具"用——`mem.py list --json` 输出结构化清单，
        # 以后要生成文档、做检查、喂给别的脚本都不用解析人类可读的输出。
        out = {}
        _root = str(HERE.parent) + os.sep
        for g, info in groups.items():
            rel = {}
            for k, spec in info["cmds"].items():
                v = spec.get("script") if isinstance(spec, dict) else spec
                if not v:
                    continue
                # 输出**相对插件根**的路径，不用绝对路径——`--json` 可能被别的工具/别人用，
                # 带 C:\Users\... 既没用又泄露本机布局。
                # 用字符串截断而不用 os.path.relpath：后者在 Windows 上对某些盘符组合会抛
                # ValueError（不同驱动器无法相对化），静默落到 except 就变回绝对路径。
                s = str(v)
                item = {"script": s[len(_root):] if s.startswith(_root) else s}
                if isinstance(spec, dict) and spec.get("args"):
                    item["args"] = list(spec["args"])
                rel[k] = item
            out[g] = {
                "desc": info["desc"],
                "layer": info.get("layer", ""),
                "module": info.get("module", ""),
                "order": info.get("order", []),
                "commands": rel,
            }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    print("记忆维护统一入口\n")
    for g, info in groups.items():
        print("【%s】%s" % (g, info["desc"]))
        for k, spec in info["cmds"].items():
            v = spec.get("script") if isinstance(spec, dict) else spec
            extra = ""
            if isinstance(spec, dict) and spec.get("args"):
                extra = "  [args: %s]" % " ".join(spec["args"])
            print("   mem.py %-6s %-10s → %s%s" % (g, k, v, extra))
        print()
    print("也可以直接用动作名：mem.py daily / mem.py start / mem.py archive")
    print()
    print("备份/恢复保持独立：backup-memory.ps1 / backup-meow.py / backup-watchdog.py /")
    print("                    memory-export.py / memory-restore.py")
    return 0


def main():
    args = sys.argv[1:]
    groups = load_groups()

    if not args or args[0] in ("list", "-h", "--help"):
        return show_list(groups, as_json=("--json" in sys.argv[1:]))

    first = args[0]

    # ① 正规写法：mem.py <组> [命令] [参数...]
    if first in groups:
        info = groups[first]
        sub = args[1] if len(args) > 1 else None
        if sub is None:
            if not info["order"]:
                print("【%s】的可用命令：%s" % (first, " / ".join(info["cmds"])))
                return 0
            print("=" * 60)
            print("全量体检：%d 项" % len(info["order"]))
            print("=" * 60)
            bad = 0
            for k in info["order"]:
                spec = info["cmds"][k]
                shown = spec.get("script") if isinstance(spec, dict) else spec
                print("\n----- %s (%s) -----" % (k, shown))
                if run(spec) != 0:
                    bad += 1
            print("\n" + "=" * 60)
            print("完成：%d 项，其中 %d 项返回非 0" % (len(info["order"]), bad))
            return 0 if bad == 0 else 1
        if sub not in info["cmds"]:
            print("未知命令：%s（【%s】可用：%s）" % (sub, first, " / ".join(info["cmds"])))
            return 1
        return run(info["cmds"][sub], args[2:])

    # ② 便捷写法：mem.py <动作名> —— 跨组找，不用记分组
    g, script_or_cands = find_command(groups, first)
    if g:
        return run(script_or_cands, args[1:])

    cands = script_or_cands
    if cands:
        print("命令「%s」在多个组里都有：%s" % (first, " / ".join(cands)))
        print("请写明分组，例如：mem.py %s %s" % (cands[0], first))
        return 1

    all_cmds = sorted({k for info in groups.values() for k in info["cmds"]})
    print("未知命令或分组：%s" % first)
    print("可用分组：%s" % " / ".join(groups))
    print("可用动作：%s" % " / ".join(all_cmds))
    return 1


if __name__ == "__main__":
    sys.exit(main())
