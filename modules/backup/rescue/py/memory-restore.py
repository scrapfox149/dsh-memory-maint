# -*- coding: utf-8 -*-
"""从「格式无关」的 memory-all.json 重建记忆库（救生圈，不依赖插件）。

用法：
    python memory-restore.py <目标库路径>     # 重建到指定路径
    python memory-restore.py --verify          # 重建到临时库并核对条数（不碰活库）

不覆盖活库——目标必须显式指定。

【救生圈的硬规矩】（2026-11-29 加固）
  ① 活库保护用「同文件判断」而不是字符串比较
     —— Windows 路径大小写不敏感，`c:\\...` 和 `C:\\...` 是同一个文件但字符串不等，
        原来的 abspath 比较会被小写盘符绕过，直接把活库 os.remove 掉。
  ② restore() 内部也检查一次（不只靠 main()）——防止被别的脚本 import 后直接调用绕过。
  ③ 重建前先清掉目标旁边的 -wal / -shm：残留的 WAL 会让新库读到旧数据或直接失败。
  ④ 源文件不存在、导出数据缺层、列拼不出来 —— 都明确报错，不裸崩不半成品。
"""
import json
import os
import sqlite3
import sys

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


# 【自包含】不依赖插件/契约层——本脚本要能在插件坏掉时独立运行。
def _ws():
    """内联的工作区根解析（py-core/paths.py 的镜像；改那边要同步改这里）。"""
    env = os.environ.get("DSH_MEMORY_WORKSPACE")
    if env and os.path.isdir(env):
        return env
    here = os.path.dirname(os.path.abspath(__file__))
    walk = here
    for _ in range(8):
        # 只认「装着库的 .dsh-meow」（不能只看目录名，会命中 ~/.dsh-meow 全局状态）
        if os.path.exists(os.path.join(walk, ".dsh-meow", "memory.db")):
            return walk
        parent = os.path.dirname(walk)
        if parent == walk:
            break
        walk = parent
    return here


# 源路径可覆盖，方便在别的机器上恢复
SRC = (os.environ.get("DSH_MEMORY_EXPORT_DIR")
       or os.environ.get("DSH_MEMORY_EXPORT")
       or os.path.join(_ws(), "memory-export"))
SRC = os.path.join(SRC, "memory-all.json")
LIVE = os.path.join(_ws(), ".dsh-meow", "memory.db")
DEFAULT_TEST = os.path.join(_ws(), "tmp", "restore-test.db")


def _live_candidates():
    """活库所有可能的位置。

    2026-11-29 补：memory-export.py 的 DB 认环境变量 DSH_MEMORY_DB，
    但这里原来只算默认路径 —— 用户用环境变量指定了活库的话，
    restore 会把它当普通目标直接删掉。两边必须对齐。
    """
    out = [LIVE]
    env = os.environ.get("DSH_MEMORY_DB")
    if env and env.strip():
        out.append(os.path.abspath(env.strip()))
    return out

TIERS = ["soul", "user", "rules", "project", "topic", "fact", "lesson"]
# 空层建表用的默认列（和 memory-export.py 的 COLS 对齐；多列无害，读的时候缺列会补 NULL）
DEFAULT_COLS = ["id", "title", "content", "importance", "keywords", "status",
                "project", "subcategory", "goal", "source_session",
                "created_at", "updated_at", "last_accessed_at", "hit_count", "corrected"]


def _strip_ext_prefix(p):
    """剥掉 Windows 的扩展长度路径前缀（四个字符的 ? 号前缀）。

    有前缀和没前缀指的是同一个文件，但字符串比较会不等。
    这里用 BS 拼，避免源码里出现反斜杠字面量（那会触发转义错误）。
    """
    BS = chr(92)
    ext = BS + BS + "?" + BS
    ext_unc = BS + BS + "?" + BS + "UNC" + BS
    if p.startswith(ext_unc):
        return BS + BS + p[len(ext_unc):]
    if p.startswith(ext):
        return p[len(ext):]
    return p


def _canonical(p):
    """尽量把路径归一到「同一个文件得到同一个字符串」。

    顺序很重要（2026-11-29 踩过）：
      1. 先剥 Windows 扩展长度前缀 —— realpath 拿到那种前缀行为不确定
      2. 再 abspath（补全相对路径）
      3. 再 realpath(strict=False) —— 解开符号链接 / Junction / 8.3 短名
      4. 再剥一次前缀（realpath 有可能加回来）
      5. normcase 统一大小写与分隔符
    """
    step1 = _strip_ext_prefix(p)
    try:
        step2 = os.path.abspath(step1)
        step3 = os.path.realpath(step2)
    except (OSError, ValueError):
        step3 = step1
    return os.path.normcase(_strip_ext_prefix(step3))


def _same_path(a, b):
    """判断两个路径是不是同一个文件。

    三层，从严到宽：
      1. os.path.samefile —— 比卷序列号 + 文件 ID，最可靠（要求两边都存在）
      2. 同一个目录 + 同样的文件名 —— 目标还不存在时也能判
      3. realpath + normcase 字符串比较 —— 兜底

    注意：三层都必须拿「剥过扩展前缀」的路径来算，
    否则带前缀和不带前缀的路径会比不上（那是两种写法指向同一个文件）。
    """
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        pass

    # 第 2 层：同一个目录、同样的文件名 → 同一个文件（目标还没建时走这条）
    try:
        # 2026-11-29 修：原来是 _strip_ext_prefix(os.path.abspath(x)) ——
        # abspath 先跑，对带 \\?\ 前缀的路径不会折叠其中的 .. 或 /。
        # 正确顺序是「先剥前缀，再 abspath」。
        a2 = os.path.abspath(_strip_ext_prefix(a))
        b2 = os.path.abspath(_strip_ext_prefix(b))
        da, db = os.path.dirname(a2), os.path.dirname(b2)
        if os.path.basename(a2).lower() == os.path.basename(b2).lower():
            if os.path.samefile(da, db):
                return True
            # 父目录某一侧不存在时 samefile 会抛，退回字符串比
            if _canonical(da) == _canonical(db):
                return True
    except (OSError, ValueError):
        pass

    # 第 3 层：兜底
    return _canonical(a) == _canonical(b)


def _is_live(target):
    """target 是不是活库（含各种绕法：小写盘符、.. 相对路径、已存在的别名）。"""
    return any(_same_path(target, p) for p in _live_candidates())


def _clean_sidecars(target):
    """删掉目标库旁边的 -wal / -shm。

    为什么要：SQLite 的 WAL 模式下，主库文件旁边有 memory.db-wal / -shm。
    只删主文件、留下 WAL，新库打开时可能读到 WAL 里的旧页面（脏数据），
    或者因为 WAL 的头部与主库不匹配直接报 "database disk image is malformed"。
    """
    removed = []
    for suffix in ("-wal", "-shm", "-journal"):
        p = target + suffix
        if os.path.exists(p):
            try:
                os.remove(p)
                removed.append(os.path.basename(p))
            except OSError as exc:
                print("  ⚠ 清不掉 %s：%s（继续尝试重建）" % (os.path.basename(p), exc))
    return removed


def restore(target):
    # ---- ② 内部再挡一次活库（防被 import 后直接调用绕过 main()）----
    if _is_live(target):
        raise RuntimeError("拒绝覆盖活库：%s\n"
                           "  （这是保护，不是 bug。要重建活库请手工操作并先备份。）" % LIVE)

    # 父目录不存在时 sqlite3.connect 会 "unable to open database file"（2026-11-24 CI 上踩的）
    _d = os.path.dirname(os.path.abspath(target))
    if _d and not os.path.isdir(_d):
        os.makedirs(_d, exist_ok=True)

    # ---- ④ 源文件检查 ----
    if not os.path.exists(SRC):
        raise RuntimeError("找不到导出文件：%s\n"
                           "  （先跑 memory-export.py 导出，或用 DSH_MEMORY_EXPORT_DIR 指定目录）" % SRC)
    try:
        with open(SRC, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise RuntimeError("导出文件不是合法 JSON：%s\n  %s" % (SRC, exc))
    # 2026-11-29 补：顶层不是对象时，data.get 会抛 AttributeError，
    # 报错是 "'list' object has no attribute 'get'" —— 用户看不懂。
    if not isinstance(data, dict):
        raise RuntimeError(
            "导出文件顶层不是对象：%s\n  期望形如 {tiers: {...}, counts: {...}}，实际是 %s"
            % (SRC, type(data).__name__))
    tiers = data.get("tiers") or {}
    if not isinstance(tiers, dict) or not tiers:
        raise RuntimeError("导出文件里没有 tiers 数据：%s" % SRC)

    # ---- ③ 清残留 ----
    removed = _clean_sidecars(target)
    if removed:
        print("  已清理残留：%s" % "、".join(removed))

    # 2026-11-29 修：原来先 os.remove(target) 再原地建库，
    # 中途失败（盘满 / 某行值不是标量）会旧库新库一起没。
    # 改成先在 target.tmp 上完整建好，成功后再替换。
    tmp_target = target + ".tmp"
    for garbage in (tmp_target, tmp_target + "-wal", tmp_target + "-shm", tmp_target + "-journal"):
        try:
            if os.path.exists(garbage):
                os.remove(garbage)
        except OSError:
            pass

    # ---- ⑦ try/finally 保证关库 ----
    con = None
    total = 0
    try:
        con = sqlite3.connect(tmp_target)
        for t in TIERS:
            rows = tiers.get(t, [])
            if not rows:
                # 2026-11-29 修：原来空层直接 continue → 不建表 →
                # 重建出的库缺表，再跑 export 会在闸②报「记忆库缺表」。
                # 现在用默认列建一张空表，保证 7 张表齐全。
                con.execute('create table "%s" (%s)'
                            % (t, ", ".join('"%s" TEXT' % c for c in DEFAULT_COLS)))
                print("  %-8s 0（建空表）" % t)
                continue
            cols = []
            for r in rows:
                for k in r:
                    if k not in cols:
                        cols.append(k)
            if not cols:      # ⑤ 全是空对象 → create table () 会语法错
                print("  ⚠ %s 层的行里没有任何字段，跳过" % t)
                continue
            col_sql = ", ".join('"%s"' % c for c in cols)
            con.execute('create table "%s" (%s)' % (t, col_sql))
            for r in rows:
                vals = [r.get(c) for c in cols]
                con.execute('insert into "%s" values (%s)'
                            % (t, ",".join("?" * len(cols))), vals)
            total += len(rows)
            print("  %-8s %d" % (t, len(rows)))
        con.commit()
        con.close()
        con = None
        # 全部成功 → 替换。替换前再清一次目标旁边的 -wal/-shm，
        # 否则新库打开时可能读到旧 WAL 里的页面。
        _clean_sidecars(target)
        os.replace(tmp_target, target)
    except Exception:
        # 重建失败就把 .tmp 半成品删掉 —— 原target 一字节没动
        try:
            if con is not None:
                con.close()
                con = None
        except Exception:
            pass
        for garbage in (tmp_target, tmp_target + "-wal", tmp_target + "-shm", tmp_target + "-journal"):
            try:
                if os.path.exists(garbage):
                    os.remove(garbage)
            except OSError:
                pass
        print("  重建失败，已清理临时文件；原库（如果存在）没有被动过。")
        raise
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass

    return total, data.get("counts", {})


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--verify":
        target = DEFAULT_TEST
    elif len(sys.argv) > 1:
        target = sys.argv[1]
    else:
        print("用法：memory-restore.py <目标库> | --verify")
        print("  活库位置：%s" % LIVE)
        return 1

    # ---- ① 活库保护（同文件判断，不是字符串比较）----
    if _is_live(target):
        print("拒绝覆盖活库：", LIVE)
        print("  （目标 %s 与活库是同一个文件）" % target)
        return 2

    print("恢复目标：", target)
    print("数据来源：", SRC)
    try:
        total, counts = restore(target)
    except RuntimeError as exc:
        print("❌ %s" % exc)
        return 2
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError) as exc:
        # 2026-11-29 补：原来只捕 RuntimeError，盘满 / 值不是标量 / JSON 顶层是 []
        # 这些都会裸崩出 traceback
        print("❌ 恢复失败：%s: %s" % (type(exc).__name__, exc))
        return 4
    print("恢复总条数：", total)

    if sys.argv[1] == "--verify":
        expected = sum(counts.values()) if counts else None
        ok = expected is None or total == expected
        print("导出时记录条数：", expected)
        print("校验：", "通过" if ok else "不一致")
        return 0 if ok else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
