#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把指定的记忆条目归档（status → archived）——补上「查出问题之后能直接改」这一步。

五思（2026-11-28，新建 = 第 1 级）
  目的：Gemini 指出「42 个动作 95% 只读，conflict 找出了打架的条目、stale 找出了
        僵尸条目，然后呢？」——没有 archive，查完只能手写 SQL，于是拖着不改。
        这个脚本补的就是那一步。
  方案：接受 id 列表（支持 `lesson:327` 这种带层级前缀的，也支持裸 id），
        自动定位在七张分层表的哪一张，改 status='archived'；
        `--reason` 会在 content 开头插一行归档说明（可追溯为什么归档）；
        默认先打印「将要做什么」，加 `--yes` 才真改。
  边界：① id 不存在 → 报出来，不算失败
        ② 已经是 archived → 跳过并说明
        ③ 裸 id 在多张表里都有 → 全部列出，要求加层级前缀（不猜）
        ④ 只改 status 和 content，不碰 title/keywords/importance/updated_at
  验证：① `--dry-run` 不打库（改前改后 sha256 一致）
        ② 真归档后 status 变了、content 里有 reason
        ③ 不存在的 id 不崩
        ④ 已在 archived 的重复归档不报错
  退路：归档可逆——手动把 status 改回 active 即可；content 里的 reason 也可去掉。

用法：
    python mem.py archive staleness:0mvrl2qlu-158da5db     # 默认 dry-run，只打印
    python mem.py archive lesson:0mvrl2qlu --yes           # 真归档
    python mem.py archive lesson:0mvrl2qlu --yes --reason "一次性配额事件"
    python mem.py archive lesson:0mvrl2qlu --json
"""
import datetime
import io
import json
import os
import sqlite3
import sys

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(_here, "..", "..", "..", "..", "py-core")))
from mem_db import DB  # noqa: E402  —— 只取路径，不用它的 connect（那个是 mode=ro 只读）

TABLES = ("soul", "user", "rules", "fact", "lesson", "topic", "project")


def open_writable(db_path=None):
    """开一个**可写**连接。

    ⚠ 不能用 mem_db.connect()：它是 `file:...?mode=ro`，只读。
    这是本脚本唯一的写操作入口，所以自己开连接。
    """
    path = db_path or DB
    if not os.path.exists(path):
        raise RuntimeError("记忆库不存在: %s" % path)
    conn = sqlite3.connect(path)
    # 写前确认不是只读文件系统
    try:
        conn.execute("PRAGMA query_only = 0")
    except sqlite3.Error:
        pass
    return conn


def parse_args(argv):
    """手写解析（要支持 `archive <id...> [--yes] [--reason X]` 这种混合）。"""
    ids, yes, reason, as_json = [], False, None, False
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--yes":
            yes = True
        elif a == "--json":
            as_json = True
        elif a == "--reason":
            i += 1
            reason = argv[i] if i < len(argv) else None
        elif a.startswith("--reason="):
            reason = a.split("=", 1)[1]
        elif a.startswith("-"):
            pass  # 未知开关，忽略（mem.py 可能塞 --db 进来）
        else:
            ids.append(a)
        i += 1
    # 2026-11-29：按顺序去重。
    # 同一 ID 传两遍会让 plan 里出现两条，真归档时 --reason 前缀会插两次
    # （content 开头变成两行说明），而且第二次是"已归档→再归档"的无效操作。
    seen = set()
    uniq = []
    for x in ids:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq, yes, reason, as_json


def selftest():
    """边界自测（B 方案）：不碰真库、不写文件，只测参数解析。"""
    passed, failed = [], []

    def check(name, ok, detail=""):
        (passed if ok else failed).append(name)
        print("  %s %s%s" % ("✅" if ok else "❌", name, ("  → " + detail) if detail else ""))

    r = parse_args(["lesson:abc"])
    check("单个 level:id", r == (["lesson:abc"], False, None, False), repr(r))

    r = parse_args(["a", "--yes", "--reason", "说明"])
    check("--yes + --reason", r[0] == ["a"] and r[1] is True and r[2] == "说明", repr(r))

    r = parse_args(["b", "--reason=带等号"])
    check("--reason= 写法", r[2] == "带等号", repr(r))

    r = parse_args(["x", "y", "x", "z"])
    check("按顺序去重", r[0] == ["x", "y", "z"], repr(r[0]))

    r = parse_args(["--foo", "c"])
    check("未知开关被跳过", r[0] == ["c"], repr(r[0]))

    r = parse_args([])
    check("没有 id 不炸", r == ([], False, None, False), repr(r))

    print("\n自测：%d 通过 / %d 失败 / 共 %d" % (len(passed), len(failed), len(passed) + len(failed)))
    return 0 if not failed else 1


def find_entry(conn, token):
    """按 token 定位条目。支持 `level:id` 或裸 id。

    返回 (list_of_hits, error)。hits 里每项 = (table, id, status, content)。
    """
    if ":" in token:
        lv, mid = token.split(":", 1)
        if lv not in TABLES:
            return [], "未知层级 %r（应为 %s 之一）" % (lv, "/".join(TABLES))
        row = conn.execute(
            "SELECT id, status, content FROM %s WHERE id = ?" % lv, (mid,)
        ).fetchone()
        if not row:
            return [], "在 %s 表里找不到 id=%s" % (lv, mid)
        return [(lv, row[0], row[1], row[2])], None

    # 裸 id：七张表都查
    hits = []
    for t in TABLES:
        try:
            row = conn.execute(
                "SELECT id, status, content FROM %s WHERE id = ?" % t, (token,)
            ).fetchone()
        except sqlite3.OperationalError:
            continue
        if row:
            hits.append((t, row[0], row[1], row[2]))
    if not hits:
        return [], "七张表里都找不到 id=%s" % token
    if len(hits) > 1:
        return hits, "裸 id 在 %d 张表里都有，请加层级前缀（如 %s:%s）" % (
            len(hits),
            hits[0][0],
            token,
        )
    return hits, None


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ids, yes, reason, as_json = parse_args(argv)

    if not ids:
        print("用法: mem.py archive <level:id 或 id> [更多 id...] [--yes] [--reason 说明]")
        print()
        print("  --yes      真的写库（不给就只打印计划）")
        print("  --reason   会在 content 开头插入一行归档说明")
        print("  --json     输出 JSON")
        print()
        print("例子:")
        print("  mem.py archive lesson:0mvrl2qlu --yes --reason \"一次性配额事件\"")
        print("  mem.py archive fact:0mwxqg3pw project:0mwrwd31z --yes")
        return 0

    conn = open_writable()
    plan = []   # (table, id, status, action, note)
    errors = []

    for tok in ids:
        hits, err = find_entry(conn, tok)
        if err:
            errors.append((tok, err))
            continue
        for t, mid, status, content in hits:
            if status == "archived":
                plan.append((t, mid, status, "skip", "已经是 archived"))
            else:
                plan.append((t, mid, status, "archive", reason or ""))

    if as_json:
        print(json.dumps({
            "dry_run": not yes,
            "plan": [{"table": t, "id": i, "from": s, "action": a, "note": n}
                     for t, i, s, a, n in plan],
            "errors": [{"token": t, "error": e} for t, e in errors],
        }, ensure_ascii=False, indent=2))
    else:
        mode = "APPLY（写库）" if yes else "DRY-RUN（不写库，加 --yes 才真改）"
        print("=== 归档 · %s ===" % mode)
        if plan:
            for t, mid, status, action, note in plan:
                if action == "archive":
                    print("  [%s] %s  active → archived%s" % (
                        t, mid, ("  （%s）" % note) if note else ""))
                else:
                    print("  [%s] %s  %s" % (t, mid, note))
        else:
            print("  （没有可归档的条目）")
        if errors:
            print()
            print("⚠ %d 个 id 有问题:" % len(errors))
            for tok, e in errors:
                print("  %-40s %s" % (tok, e))

    if not yes:
        # --json 时只留纯 JSON（这两个 print 不能打，否则 json.loads 报 Extra data）
        if not as_json:
            print()
            print("结论：只做了计划，没有改库。加 --yes 执行。")
        return 0

    # 真改
    changed = 0
    conn.execute("BEGIN")
    try:
        for t, mid, status, action, note in plan:
            if action != "archive":
                continue
            if note:
                # 先读原文，再拼前缀写回（不能只写前缀，否则原文丢了）
                row = conn.execute(
                    "SELECT content FROM %s WHERE id = ?" % t, (mid,)
                ).fetchone()
                old = (row[0] if row else "") or ""
                prefix = (
                    "⚠ **已归档（%s）：%s**\n\n"
                    "---\n\n（以下为原文，仅存档）\n\n"
                    % (datetime.date.today().isoformat(), note)
                )
                conn.execute(
                    "UPDATE %s SET content = ?, status = 'archived' WHERE id = ?" % t,
                    (prefix + old, mid),
                )
            else:
                conn.execute(
                    "UPDATE %s SET status = 'archived' WHERE id = ?" % t, (mid,)
                )
            changed += 1
        conn.execute("COMMIT")
    except Exception as e:
        conn.execute("ROLLBACK")
        print("✗ 写库失败，已回滚: %s" % e)
        return 1
    finally:
        conn.close()

    if not as_json:
        print()
        print("结论：✅ 归档 %d 条%s" % (
        changed, ("；%d 个 id 没找到" % len(errors)) if errors else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
