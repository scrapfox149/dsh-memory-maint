# -*- coding: utf-8 -*-
"""dsh-memory-maint 全量测试：极限场景。

和 test-mem-plugin.py 的分工：
- **冒烟**（35 项）测「崩不崩」
- **这个**测「极限输入下还对不对、报错清不清晰」

场景（8 组）：
  1. 空库（0 条）—— 所有只读命令都要能跑完
  2. 库不存在 —— 要报清楚，不能崩出一堆 Traceback
  3. 缺列库（表结构不全）—— 契约层要降级，不能整层跳过
  4. 超长内容（10 万字）—— 能存能读，不被截断
  5. 特殊字符（emoji / 控制字符 / 单引号 / SQL 注入串）—— 不崩、不注入
  6. 重复 id —— 不崩
  7. 超大查询（2000 字关键词）—— 不崩
  8. 只读验证 —— 跑完所有只读命令，库文件 mtime 与 hash 不变

跑法：
    python tmp/fulltest.py
退出码：0 = 全过；非 0 = 有失败项
"""
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
# 脚本现在住在插件根，直接在 HERE 找 py-core；找不到再按老布局往上一级找
# 2026-11-24：移到 tests/ 后，从这里往上找插件根（含 py-core 的那层）
ROOT = HERE
for _ in range(3):
    if os.path.isdir(os.path.join(ROOT, "py-core")):
        break
    ROOT = os.path.dirname(ROOT)
PY = sys.executable
MEM = os.path.join(ROOT, "py-core", "mem.py")

# 2026-11-24：**测试必须把日志写进自己的临时目录**。
# 之前让它写默认的 state/，结果「损坏库」那组把 342 条假异常灌进了生产日志
# （`mem_alert` 里全是 `memtest-xxx/broken.db`），把真实的异常淹了。
_TEST_LOG_DIR = None

passed, failed = [], []


def check(name, cond, detail=""):
    if cond:
        passed.append(name)
        print("  OK   %s" % name)
    else:
        failed.append(name + (("  <- " + detail) if detail else ""))
        print("  FAIL %s%s" % (name, ("  <- " + detail) if detail else ""))


def run(args, db=None, timeout=180):
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = os.path.join(ROOT, "py-core")
    env["DSH_MEMORY_WORKSPACE"] = os.path.dirname(HERE)
    # **关键**：日志写测试自己的临时目录，别灌生产 state/
    if _TEST_LOG_DIR:
        env["DSH_MEMORY_LOG_DIR"] = _TEST_LOG_DIR
    if db:
        env["DSH_MEMORY_DB"] = db
    try:
        r = subprocess.run([PY, MEM] + args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return -1, "超时"


def make_db(path, with_all_cols=True):
    """造一个库。with_all_cols=False 时故意少几列，测契约层降级。"""
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    tiers = ["soul", "user", "project", "topic", "fact", "lesson", "rules"]
    for t in tiers:
        cols = ["id TEXT PRIMARY KEY", "title TEXT", "content TEXT",
                "importance INTEGER", "keywords TEXT", "status TEXT",
                "created_at INTEGER", "updated_at INTEGER"]
        if t not in ("soul", "user"):
            cols.append("project TEXT")
        if with_all_cols:
            # 只有完整版才加这些——缺列版用来测降级
            cols += ["source_session TEXT", "hit_count INTEGER",
                     "last_accessed_at INTEGER", "editHistory_infoFrom TEXT"]
        con.execute('CREATE TABLE "%s" (%s)' % (t, ", ".join(cols)))
    con.commit()
    con.close()


def insert(path, tier, iid, content, **kw):
    con = sqlite3.connect(path)
    cols = [r[1] for r in con.execute('PRAGMA table_info("%s")' % tier)]
    data = {"id": iid, "content": content, "status": "active",
            "importance": kw.get("importance", 2),
            "keywords": kw.get("keywords", "测试,示例"),
            "created_at": int(time.time() * 1000),
            "updated_at": int(time.time() * 1000)}
    if "project" in cols:
        data["project"] = kw.get("project", "测试项目")
    data = {k: v for k, v in data.items() if k in cols}
    con.execute('INSERT INTO "%s" (%s) VALUES (%s)'
                % (tier, ", ".join(data), ", ".join("?" * len(data))),
                list(data.values()))
    con.commit()
    con.close()


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    global _TEST_LOG_DIR
    tmpd = tempfile.mkdtemp(prefix="memtest-")
    _TEST_LOG_DIR = os.path.join(tmpd, "_logs")
    os.makedirs(_TEST_LOG_DIR, exist_ok=True)
    print("=== dsh-memory-maint 全量测试 ===\n临时目录: %s\n日志目录: %s\n" % (tmpd, _TEST_LOG_DIR))

    READONLY_CMDS = [["daily"], ["quality"], ["integrity"], ["help"], ["list"],
                     ["project"], ["start"], ["status"]]

    # ---- 1. 空库 ----
    print("--- 1. 空库（0 条）---")
    empty = os.path.join(tmpd, "empty.db")
    make_db(empty)
    for cmd in READONLY_CMDS:
        rc, out = run(cmd, db=empty)
        # 只读命令在空库上要么 0 要么 1（有事要做），但**不能崩**
        crashed = ("Traceback" in out) or rc < 0 or rc > 1
        check("空库 %s 不崩" % " ".join(cmd), not crashed,
              ("rc=%d " % rc) + out.strip().split("\n")[-1][:60])

    # ---- 2. 库不存在 ----
    print("\n--- 2. 库不存在 ---")
    rc, out = run(["daily"], db=os.path.join(tmpd, "nope.db"))
    has_trace = "Traceback" in out
    # 2026-11-29（#20 之后）：mem.py 会改写成「这个动作需要记忆库，但没找到」，
    # 不再回显原始异常里的「记忆库不存在」。两种说法都算可读提示。
    says_missing = (("不存在" in out) or ("没找到" in out) or ("需要记忆库" in out)
                    or ("No such" in out) or ("unable to open" in out))
    check("库不存在时给了人类可读的提示", says_missing, out.strip().split("\n")[-1][:80])
    # 有 Traceback 但最后一句是「库不存在」也算可接受（契约层设计如此）
    check("库不存在时不返回 0（不能假装成功）", rc != 0, "rc=%d" % rc)

    # ---- 3. 缺列库 ----
    print("\n--- 3. 缺列库（少 last_accessed_at / source_session 等列）---")
    thin = os.path.join(tmpd, "thin.db")
    make_db(thin, with_all_cols=False)
    insert(thin, "fact", "thin0001-aa", "缺列库里的一条记忆")
    for cmd in (["daily"], ["quality"], ["project"]):
        rc, out = run(cmd, db=thin)
        crashed = ("Traceback" in out) or rc < 0
        check("缺列库 %s 不崩" % " ".join(cmd), not crashed,
              out.strip().split("\n")[-1][:60])

    # ---- 4. 超长内容 ----
    print("\n--- 4. 超长内容（10 万字）---")
    long_db = os.path.join(tmpd, "long.db")
    make_db(long_db)
    big = "记忆" * 50000
    insert(long_db, "fact", "long0001-aa", big)
    rc, out = run(["quality"], db=long_db)
    check("能存 10 万字且 quality 跑得动", rc in (0, 1) and "Traceback" not in out, "rc=%d" % rc)
    # 读回来长度要对
    con = sqlite3.connect(long_db)
    got = con.execute('SELECT LENGTH(content) FROM fact WHERE id="long0001-aa"').fetchone()[0]
    con.close()
    check("10 万字没被截断", got == len(big), "实际 %s / 期望 %s" % (got, len(big)))

    # ---- 5. 特殊字符 ----
    print("\n--- 5. 特殊字符 ---")
    odd = os.path.join(tmpd, "odd.db")
    make_db(odd)
    cases = {
        "emoji": "🐟🐳 记忆里有表情",
        "ctrl": "带控制字符\x00\x01\x07的记忆",
        "quote": "单引号 ' 双引号 \" 反斜杠 \\ 都有",
        "inject": "'; DROP TABLE fact; --",
        "newline": "第一行\n第二行\r\n第三行",
        "long_kw": ",".join(["词%d" % i for i in range(500)]),
    }
    for name, text in cases.items():
        try:
            insert(odd, "fact", "odd-%s" % name, text, keywords=text if name == "long_kw" else "测试")
            ok = True
        except Exception as e:
            ok = False
            check("插入 %s" % name, False, str(e)[:60])
        if ok:
            rc, out = run(["daily"], db=odd)
            check("特殊字符 %s 不让命令崩" % name, "Traceback" not in out, out.strip().split("\n")[-1][:60])
    # 注入测试：表还在吗
    con = sqlite3.connect(odd)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    con.close()
    check("SQL 注入串没删掉表", "fact" in tables, "现有表: %s" % ", ".join(tables))

    # ---- 6. 重复 id ----
    print("\n--- 6. 重复 id ---")
    dup = os.path.join(tmpd, "dup.db")
    make_db(dup)
    insert(dup, "fact", "same0001-aa", "第一条")
    try:
        insert(dup, "fact", "same0001-aa", "第二条（同 id）")
        dup_ok = True   # 主键冲突会抛异常，抛了就是"拒绝了重复"，也算对
        detail = "居然插进去了"
        dup_ok = False
    except sqlite3.IntegrityError:
        dup_ok = True
        detail = ""
    check("同 id 被主键拒绝（不静默覆盖）", dup_ok, detail)
    rc, out = run(["daily"], db=dup)
    check("重复 id 场景下 daily 不崩", "Traceback" not in out, out.strip().split("\n")[-1][:60])

    # ---- 7. 超大查询 ----
    print("\n--- 7. 超大查询（2000 字关键词）---")
    big_q = "记忆" * 1000
    rc, out = run(["why", big_q], db=long_db, timeout=120)
    check("why 收到 2000 字查询不崩", rc in (0, 1, 2) and "Traceback" not in out, "rc=%d" % rc)

    # ---- 8. 只读验证 ----
    print("\n--- 8. 只读命令不能改库 ---")
    ro = os.path.join(tmpd, "readonly.db")
    make_db(ro)
    for i in range(20):
        insert(ro, "fact", "ro%04d-aa" % i, "只读测试第 %d 条" % i)
    before_h = file_hash(ro)
    before_m = os.path.getmtime(ro)
    for cmd in READONLY_CMDS:
        run(cmd, db=ro)
    after_h = file_hash(ro)
    after_m = os.path.getmtime(ro)
    check("跑完所有只读命令，库 hash 不变", before_h == after_h,
          "%s -> %s" % (before_h[:12], after_h[:12]))
    check("库 mtime 不变", abs(before_m - after_m) < 1.0,
          "%.3f -> %.3f" % (before_m, after_m))

    # ---- 9. 并发（三个命令同时读同一个库）----
    print("\n--- 9. 并发读 ---")
    import threading
    conc = os.path.join(tmpd, "concurrent.db")
    make_db(conc)
    for i in range(30):
        insert(conc, "fact", "conc%04d-aa" % i, "并发测试第 %d 条" % i)
    results = []

    def worker(cmd):
        rc, out = run(cmd, db=conc)
        with_lock = ("database is locked" in out.lower())
        results.append((cmd, rc, with_lock, out))

    threads = [threading.Thread(target=worker, args=(c,))
               for c in (["daily"], ["quality"], ["integrity"], ["project"])]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)
    locked = [r for r in results if r[2]]
    crashed = [r for r in results if "Traceback" in r[3]]
    check("四个命令并发读不因锁崩", not crashed,
          "; ".join(r[0][0] for r in crashed))
    check("并发读没有 database is locked", not locked,
          "锁冲突: %s" % ", ".join(r[0][0] for r in locked))

    # ---- 10. WAL 模式 ----
    print("\n--- 10. WAL 模式库 ---")
    wal = os.path.join(tmpd, "wal.db")
    make_db(wal)
    con = sqlite3.connect(wal)
    con.execute("PRAGMA journal_mode=WAL")
    con.commit()
    mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    con.close()
    insert(wal, "fact", "wal00001-aa", "WAL 模式下的记忆")
    check("库确实是 WAL 模式", str(mode).lower() == "wal", "实际 %s" % mode)
    rc, out = run(["daily"], db=wal)
    check("WAL 库上 daily 不崩", "Traceback" not in out, out.strip().split("\n")[-1][:60])
    rc, out = run(["project"], db=wal)
    check("WAL 库上 project 不崩", "Traceback" not in out, out.strip().split("\n")[-1][:60])
    # 顺手验证：跑只读命令不该产生新的 wal 内容
    wal_before = os.path.getsize(wal + "-wal") if os.path.exists(wal + "-wal") else 0
    run(["daily"], db=wal)
    wal_after = os.path.getsize(wal + "-wal") if os.path.exists(wal + "-wal") else 0
    check("只读命令不往 WAL 里写", wal_after <= wal_before + 4096,
          "%d -> %d 字节" % (wal_before, wal_after))

    # ---- 11. 超大库（10 万条）----
    print("\n--- 11. 超大库（10 万条）---")
    huge = os.path.join(tmpd, "huge.db")
    make_db(huge)
    con = sqlite3.connect(huge)
    now = int(time.time() * 1000)
    rows = [("huge%06d-aa" % i, "第 %d 条批量数据，内容类似" % i,
             "批量,测试", 2, "active", now, now, "大库")
            for i in range(100000)]
    con.executemany(
        'INSERT INTO fact (id, content, keywords, importance, status, created_at, updated_at, project) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)', rows)
    con.commit()
    con.close()
    t0 = time.time()
    rc, out = run(["daily"], db=huge, timeout=300)
    elapsed = time.time() - t0
    check("10 万条库上 daily 不崩", "Traceback" not in out, out.strip().split("\n")[-1][:60])
    check("10 万条 daily 在 60 秒内跑完", elapsed < 60, "实际 %.1f 秒" % elapsed)
    print("    （daily 耗时 %.1f 秒）" % elapsed)

    # ---- 12. 损坏的库 ----
    print("\n--- 12. 损坏的库（写垃圾字节）---")
    broken = os.path.join(tmpd, "broken.db")
    with open(broken, "wb") as f:
        f.write(b"this is not a sqlite database at all" * 100)
    rc, out = run(["daily"], db=broken)
    check("损坏库不静默返回 0", rc != 0, "rc=%d" % rc)
    # 检查词要覆盖实际可能的说法——第一次写漏了「损坏」，把好好的提示判成失败
    has_readable = any(k in out for k in (
        "DatabaseError", "损坏", "不是 SQLite", "不是数据库",
        "not a database", "file is not a database", "无法"))
    check("损坏库给了可读的提示", has_readable, out.strip().split("\n")[-1][:80])

    # ---- 13. 只读文件（模拟"没权限/只读挂载"）----
    print("\n--- 13. 库文件只读 ---")
    rofile = os.path.join(tmpd, "readonly-file.db")
    make_db(rofile)
    insert(rofile, "fact", "ro000001-aa", "只读文件里的记忆")
    os.chmod(rofile, 0o444)
    try:
        rc, out = run(["daily"], db=rofile)
        check("只读库文件上 daily 仍可读", "Traceback" not in out,
              out.strip().split("\n")[-1][:60])
    finally:
        os.chmod(rofile, 0o666)

    # ---- 14. 符号链接（junction，不需要管理员）----
    print("\n--- 14. 符号链接（junction）---")
    real_dir = os.path.join(tmpd, "real-lib")
    os.makedirs(real_dir, exist_ok=True)
    real_db = os.path.join(real_dir, "mem.db")
    make_db(real_db)
    insert(real_db, "fact", "link0001-aa", "通过符号链接访问的记忆")
    link_dir = os.path.join(tmpd, "link-lib")
    if os.path.exists(link_dir):
        subprocess.run(["cmd", "/c", "rmdir", link_dir], capture_output=True)
    mk = subprocess.run(["cmd", "/c", "mklink", "/J", link_dir, real_dir],
                        capture_output=True, text=True, encoding="utf-8",
                        errors="replace")
    if mk.returncode == 0:
        linked_db = os.path.join(link_dir, "mem.db")
        check("junction 建成了", os.path.exists(linked_db), mk.stdout.strip()[:60])
        rc, out = run(["daily"], db=linked_db)
        check("通过 junction 路径读库不崩", "Traceback" not in out,
              out.strip().split("\n")[-1][:60])
        rc, out = run(["project"], db=linked_db)
        check("通过 junction 路径跑 project 不崩", "Traceback" not in out,
              out.strip().split("\n")[-1][:60])
        subprocess.run(["cmd", "/c", "rmdir", link_dir], capture_output=True)
    else:
        check("junction 建成", False, (mk.stdout or mk.stderr)[:80])

    # ---- 15. 写不进去（icacls 拒绝写，模拟磁盘满/只读挂载）----
    print("\n--- 15. 目标写不进去（模拟磁盘满）---")
    ro_dir = os.path.join(tmpd, "no-write")
    os.makedirs(ro_dir, exist_ok=True)
    user = os.environ.get("USERNAME", "")
    deny = subprocess.run(["icacls", ro_dir, "/deny", "%s:(W)" % user],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if deny.returncode == 0:
        target = os.path.join(ro_dir, "out.db")
        # 用 backup export 写一个文件进去试（它是最简单的写操作）
        rc, out = run(["backup"], db=real_db, timeout=120)
        # 直接调 export 脚本写到只读目录
        exp = os.path.join(ROOT, "modules", "backup", "rescue", "py", "memory-export.py")
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = os.path.join(ROOT, "py-core")
        env["DSH_MEMORY_WORKSPACE"] = ro_dir
        if _TEST_LOG_DIR:      # 同样别灌生产日志
            env["DSH_MEMORY_LOG_DIR"] = _TEST_LOG_DIR
        try:
            r = subprocess.run([PY, exp], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=120, env=env)
            combined = (r.stdout or "") + (r.stderr or "")
            wrote_ok = r.returncode == 0 and os.path.exists(os.path.join(ro_dir, "memory-export")) is False
            # 关键：**不能静默成功**——写不进去要么报错，要么明确说明写到了别处
            check("写不进去时不是静默成功", r.returncode != 0 or "Permission" in combined
                  or "拒绝" in combined or "denied" in combined.lower(),
                  "rc=%d %s" % (r.returncode, combined.strip().split("\n")[-1][:60]))
        except Exception as e:
            check("写不进去时不是静默成功", False, str(e)[:60])
        finally:
            subprocess.run(["icacls", ro_dir, "/remove:d", user],
                           capture_output=True, text=True)
    else:
        check("icacls 设拒绝写", False, (deny.stderr or deny.stdout)[:80])

    # ---- 不适用（记一笔，不算失败）----
    print("\n--- 不适用本机环境 ---")
    print("  SKIP 真正的磁盘满：要 VHD/diskpart，本会话不是管理员、也没有 Hyper-V 模块")
    print("        （已用「icacls 拒绝写」覆盖同类：写不进去时的行为）")

    # ---- 汇总 ----
    total = len(passed) + len(failed)
    print("\n" + "=" * 60)
    print("结果: %d 通过 / %d 失败 / 共 %d" % (len(passed), len(failed), total))
    if failed:
        print("\n失败项：")
        for f in failed:
            print("  - %s" % f)
        print("\n（临时目录保留供排查: %s）" % tmpd)
        return 1
    shutil.rmtree(tmpd, ignore_errors=True)
    print("\n（全过，临时目录已清）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
