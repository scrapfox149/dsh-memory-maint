# -*- coding: utf-8 -*-
"""把记忆库导出成「格式无关」的 Markdown + JSON（只读库）。

目的（依据自我安全红线 §零）：
- 记忆是目的，工具是手段。任何插件失效时，从这里都能把记忆读出来、重建回去。
- 导出不依赖 meow 的 schema 细节，是纯文本，人可读、可 diff、可版本控制。

输出：
  workspace/memory-export/README.md   总览（各层条数、生成时间）
  workspace/memory-export/<层>.md     每层一个文件（含完整元数据）
  workspace/memory-export/memory-all.json  完整结构化数据

【救生圈的硬规矩】（2026-11-29 加固）
  宁可什么都不写，也绝不拿不完整的数据覆盖已有的好备份。
  三道闸：
    ① 库文件在不在
    ② 库能不能用 + 七张表齐不齐（探活失败直接退出，不碰输出目录）
    ③ 任何一层读取失败 → 整体中止（不再 `continue` 跳过继续写）
  写盘是「全部算完在内存里 → 统一原子替换」，不会出现「前四层新、后三层旧」的混合态。
"""
import io
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import time

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 【自包含】不依赖插件/契约层——本脚本要能在插件坏掉时独立运行。
def _ws():
    """内联的工作区根解析（故意不 import paths —— 救生圈必须自包含）。

    优先级：环境变量 DSH_MEMORY_WORKSPACE → 向上找标志物（.dsh-meow / AGENTS.md）
            → 最后退回「脚本往上两层」，总比崩了强。
    （这是 py-core/paths.py 的镜像；改那边时要同步改这里。）
    """
    env = os.environ.get("DSH_MEMORY_WORKSPACE")
    if env and os.path.isdir(env):
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    walk = here
    for _ in range(8):
        # 只认「装着库的 .dsh-meow」——.dsh-meow 目录会命中 ~/.dsh-meow（全局状态），
        # AGENTS.md 会命中 ~/.dsh/AGENTS.md（全局约定），2026-11-24 在 paths.py 里踩过同样的坑。
        # 救生脚本是 py-core/paths.py 的镜像，改那边要同步改这里。
        for m in (os.path.join(".dsh-meow", "memory.db"),):
            if os.path.exists(os.path.join(walk, m)):
                return walk
        parent = os.path.dirname(walk)
        if parent == walk:
            break
        walk = parent
    return here


# 库路径：环境变量 DSH_MEMORY_DB > 工作区里的活库
DB = (os.environ.get("DSH_MEMORY_DB")
      or os.path.join(_ws(), ".dsh-meow", "memory.db"))
# 【内联告警】不 import 插件——但失败时仍要能被 mem_alert 看到。
# 落点默认在脚本自己旁边（插件可能已经坏掉，不该指望它的 state/ 还在）
_LOG_DIR = (os.environ.get("DSH_MEMORY_LOG_DIR")
            or os.path.dirname(os.path.abspath(__file__)))


def report(msg, kind="exception"):
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
        rec = {"kind": kind, "script": "memory-export.py",
               "error": str(msg)[:500], "time": int(time.time() * 1000)}
        with open(os.path.join(_LOG_DIR, "errors.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


OUT_DIR = (os.environ.get("DSH_MEMORY_EXPORT_DIR")
           or os.environ.get("DSH_MEMORY_EXPORT")
           or os.path.join(_ws(), "memory-export"))
TIERS = ["soul", "user", "rules", "project", "topic", "fact", "lesson"]
TIER_CN = {
    "soul": "身份", "user": "用户", "rules": "准则", "project": "项目",
    "topic": "话题", "fact": "事实", "lesson": "教训",
}

COLS = ["id", "title", "content", "importance", "keywords", "status",
        "project", "subcategory", "goal", "source_session",
        "created_at", "updated_at", "last_accessed_at", "hit_count", "corrected"]

# COLS 只用来决定 **.md 里排哪些字段**。
# memory-all.json 保留**全部列** —— 上游加新列时不能静默丢（2026-11-29 修）。


def _safe_row(item):
    """把一行转成可 JSON 序列化的 dict，**不按 COLS 过滤**。

    - 普通标量原样保留
    - bytes / bytearray / memoryview（BLOB）换成占位串，避免 json.dumps 报错
    - 其它罕见类型转成字符串（宁可存字面量，也不要丢列）
    """
    out = {}
    for k, v in item.items():
        if isinstance(v, (bytes, bytearray, memoryview)):
            out[k] = "<binary %d bytes>" % len(v)
        elif isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        else:
            out[k] = str(v)
    return out


def _readonly_uri():
    """生成只读的 SQLite URI。

    ⚠ 不能直接 "file:%s?mode=ro" % path —— SQLite 的 URI 规范里
      `#` 表示片段、`?` 是参数起点、`%` 是转义符，
    工作区路径里一旦有这些字符，就会连错库或直接报错。
    pathlib 的 as_uri() 会做百分号转义。
    """
    from pathlib import Path
    return Path(DB).resolve().as_uri() + "?mode=ro"


def _abort(msg, code=1):
    """统一的中止出口：打印 + 记告警 + 返回码。绝不写任何输出文件。"""
    print(msg)
    print("\n❌ 导出已中止：没有写入任何文件，已有的备份保持原样。")
    report(msg, kind="abort")
    return code


def _tmp_of(path):
    return path + ".tmp"


def stage_tmp(path, text):
    """阶段一：只写 .tmp，不碰正式文件。"""
    with io.open(_tmp_of(path), "w", encoding="utf-8") as f:
        f.write(text)


def commit_tmp(path):
    """阶段二：把 .tmp 换成正式文件（同分区上 os.replace 是原子的）。"""
    os.replace(_tmp_of(path), path)


def drop_tmps(paths):
    """放弃这次导出：删掉所有 .tmp，正式文件一个字节不动。"""
    for p in paths:
        try:
            if os.path.exists(_tmp_of(p)):
                os.remove(_tmp_of(p))
        except OSError:
            pass


def main():
    # ---- 闸①：库文件在不在 ----
    if not os.path.exists(DB):
        return _abort("找不到记忆库：%s" % DB)

    # ---- 闸②：库能不能用 + 七张表齐不齐 ----
    # 探活失败就退出，连 OUT_DIR 都不创建 —— 不碰任何已有文件。
    con = None
    try:
        con = sqlite3.connect(_readonly_uri(), uri=True)
        con.execute("SELECT 1")                       # 真能读吗（不是/坏文件会在这报）
        got = {r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        missing = [t for t in TIERS if t not in got]
        if missing:
            return _abort(
                "记忆库缺表：%s\n  库里现有：%s\n"
                "  （可能是空库/别的插件建的库，或版本不对）"
                % ("、".join(missing), "、".join(sorted(got)) or "（一张表都没有）"))
        other = sorted(got - set(TIERS))
        if other:
            print("提示：库里还有本脚本不导的表：%s（不影响，只是不导出）" % "、".join(other))
    except Exception as exc:
        return _abort("记忆库无法读取：%s\n  路径：%s" % (exc, DB))
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
            con = None

    # ---- 闸③：逐层读，任何一层失败就整体中止（不再 continue） ----
    # 2026-11-29：闸②和闸③原来各开一次连接，闸③那句 connect 在 for 的
    # try/except 之外、只有 finally —— 如果两次建连之间库被锁/消失，会裸崩
    # （既不进 _abort 也不写 errors.jsonl）。改成一次连接 + 外层 except。
    all_data = {}
    counts = {}
    con = None
    try:
        con = sqlite3.connect(_readonly_uri(), uri=True)
        for t in TIERS:
            try:
                cur = con.execute('select * from "%s"' % t)
                names = [d[0] for d in cur.description]
                rows = []
                for raw in cur.fetchall():
                    item = dict(zip(names, raw))
                    rows.append(_safe_row(item))    # 保留全部列，BLOB 转占位串
            except Exception as exc:  # noqa: BLE001
                return _abort("读取 %s 层失败：%s\n"
                              "  （已经过探活，读失败说明库在读取过程中坏了/被锁），"
                              " 不做部分导出。" % (t, exc))
            all_data[t] = rows
            counts[t] = len(rows)
    except Exception as exc:   # noqa: BLE001
        # 包括「建连失败」「执行期抛错」——都走中止，不裸崩
        # （上面逐层的 try 已经拦了读表失败，这里兜的是连接层面和意外异常）
        return _abort("读取记忆库时出错：%s\n  路径：%s\n  没有写入任何文件。"
                      % (exc, DB))
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass

    # ---- 到这里数据已经完整拿到 ----
    total = sum(counts.values())

    # ---- 闸④（2026-11-29 新增）：全是 0 条时，别把好备份洗白 ----
    # 场景：活库被宿主/插件重新初始化成「7 张空表」——闸②③全过，
    # 但导出 0 条会把唯一一份完整备份覆盖成空的。
    if total == 0:
        old_total = 0
        old_path = os.path.join(OUT_DIR, "memory-all.json")
        if os.path.exists(old_path):
            try:
                with io.open(old_path, encoding="utf-8") as f:
                    old = json.load(f)
                old_total = sum((old.get("counts") or {}).values())
            except Exception:
                old_total = -1        # 读不了，按"有东西"处理，保守拒绝
        if old_total != 0 and "--allow-empty" not in sys.argv:
            return _abort(
                "这次导出的数据是 0 条，但已有备份里%s。\n"
                "  为了不把好备份洗白，本次拒绝覆盖。\n"
                "  如果确认库就是空的，重跑并加 --allow-empty。"
                % ("有 %d 条" % old_total if old_total > 0 else "有数据（但读不出来）"))

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    pending = []          # [(绝对路径, 内容)]

    for t in TIERS:
        rows = all_data[t]
        lines = ["# %s（%s）· %d 条" % (TIER_CN.get(t, t), t, len(rows)), "",
                 "> 由 dsh-memory-maint 的 backup 层（memory-export.py）自动生成，勿手改。", ""]
        for r in rows:
            status = r.get("status") or "?"
            mark = "" if status == "active" else "（%s）" % status
            lines.append("## `%s` %s" % (r.get("id"), mark))
            lines.append("")
            if r.get("title"):
                lines.append("- 标题：%s" % r["title"])
            if r.get("project"):
                lines.append("- 项目：%s" % r["project"])
            if r.get("importance") is not None:
                lines.append("- 重要性：%s" % r["importance"])
            if r.get("keywords"):
                lines.append("- 关键词：%s" % r["keywords"])
            if r.get("subcategory"):
                lines.append("- 子类：%s" % r["subcategory"])
            if r.get("goal"):
                lines.append("- 目标：%s" % r["goal"])
            lines.append("")
            lines.append((r.get("content") or "").strip())
            lines.append("")
        pending.append((os.path.join(OUT_DIR, t + ".md"), "\n".join(lines)))

    payload = {"exported_at": stamp, "source": DB, "counts": counts, "tiers": all_data}
    # 顺序无所谓（阶段二会重排成 json 优先），但先插进来让内存占用早一点释放
    pending.insert(0, (os.path.join(OUT_DIR, "memory-all.json"),
                       json.dumps(payload, ensure_ascii=False, indent=1)))

    lines = [
        "# 记忆导出（格式无关）",
        "",
        "> 由 `dsh-memory-maint/modules/backup/rescue/py/memory-export.py` 自动生成。**这是记忆的独立副本**：",
        "> 任何插件失效/升级/换掉，都能从这里读回全部记忆。",
        "",
        "- 导出时间：%s" % stamp,
        "- 总条数：%d" % total,
        "- 源库：`%s`" % DB,
        "",
        "| 层 | 条数 | 文件 |",
        "|---|---|---|",
    ]
    for t in TIERS:
        lines.append("| %s（%s） | %d | `%s.md` |" % (TIER_CN.get(t, t), t, counts.get(t, 0), t))
    lines += ["", "完整结构化数据见 `memory-all.json`（含全部元数据，可用于重建）。"]
    pending.append((os.path.join(OUT_DIR, "README.md"), "\n".join(lines)))

    # ---- 两阶段写盘（2026-11-29 修）----
    # 原来是在一个循环里逐个 atomic_write（写完一个立刻 replace），
    # 注释却写「全部写 .tmp 再统一替换」—— 第 8 个文件失败时，
    # 前 7 个已经是新的、memory-all.json 还是旧的，留下混合态。
    #
    # 现在真分两阶段：
    #   阶段一：9 个 .tmp 全写完（任一失败 → 删掉全部 .tmp，正式文件一字节不动）
    #   阶段二：统一 replace。顺序是「memory-all.json 第一个、README.md 最后一个」——
    #           json 是恢复的核心，先落它；README 最后落，等于完成标志。
    paths = [p for p, _ in pending]
    try:
        for path, text in pending:
            stage_tmp(path, text)
    except Exception as exc:
        drop_tmps(paths)
        report("写临时文件失败：%s" % exc)
        print("写临时文件失败：%s" % exc)
        print("已清理全部 .tmp，原有的 %d 个备份文件一个字节没动。" % len(paths))
        return 1

    # 阶段二：按「json 优先、README 殿后」排
    def _order(idx_path):
        idx, path = idx_path
        name = os.path.basename(path)
        if name == "memory-all.json":
            return (0, idx)
        if name == "README.md":
            return (2, idx)
        return (1, idx)

    order = [p for _, p in sorted(enumerate(paths), key=_order)]
    committed = []
    try:
        for path in order:
            commit_tmp(path)
            committed.append(os.path.basename(path))
    except Exception as exc:
        report("替换文件失败：%s" % exc)
        print("替换文件失败：%s" % exc)
        print("已替换 %d/%d：%s" % (len(committed), len(paths), "、".join(committed)))
        print("未替换的 %d 个仍是旧版本（.tmp 已留在原地，方便排查）。"
              % (len(paths) - len(committed)))
        return 1

    print("已导出到：", OUT_DIR)
    print("总条数：", total)
    for t in TIERS:
        print("  %-8s %d" % (t, counts.get(t, 0)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
