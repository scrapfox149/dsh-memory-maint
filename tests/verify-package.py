# -*- coding: utf-8 -*-
"""安装包验证：包内容 + 干净环境装上去能不能用。

五思（2026-11-30，第 1 级 · 测试脚本）
  目的：发版六步的 ③④。0.5.0 栽过「包里带 config.json 覆盖用户配置」，
        0.5.1 打包时又发现 __pycache__ 被收进包（10 个 .pyc / 150 KB）。
  方案：① 用 tarfile 查包内容（禁用项 / 必需项）
        ② 解包到临时目录当"安装位置"
        ③ 用临时工作区 + 空库跑各入口命令，断言能跑、不崩、有输出
  边界：全程临时目录；不碰真库、真配置；tgz 不存在时明确报错。
  验证：包内容 4 条 + 入口命令 14 条，全过才算"装得上、跑得动"。
  退路：临时目录，删掉即可。
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
passed, failed = [], []


def check(name, ok, detail=""):
    (passed if ok else failed).append(name)
    print("  %s %s%s" % ("✅" if ok else "❌", name, ("  → " + detail) if detail else ""))


def run(args, env, timeout=180, cwd=None):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, env=env, cwd=cwd)


def main():
    tgz = None
    for i, a in enumerate(sys.argv[1:]):
        if a == "--tgz" and i + 2 <= len(sys.argv[1:]):
            tgz = sys.argv[i + 2]
    if not tgz:
        cand = os.path.join(BASE, "..", "..", "tmp", "pack")
        if os.path.isdir(cand):
            files = sorted((os.path.join(cand, f) for f in os.listdir(cand) if f.endswith(".tgz")),
                           key=os.path.getmtime, reverse=True)
            tgz = files[0] if files else None
    if not tgz or not os.path.isfile(tgz):
        print("❌ 找不到 tgz（先打包，或传 --tgz <路径>）")
        return 1

    print("=== 安装包验证 ===\n包: %s\n" % tgz)

    # ── ① 包内容 ────────────────────────────────────────────────
    print("【① 包内容】")
    with tarfile.open(tgz) as tf:
        names = [n for n in tf.getnames() if not tf.getmember(n).isdir()]
    bad_pyc = [n for n in names if "__pycache__" in n or n.endswith(".pyc")]
    bad_tests = [n for n in names if n.startswith("package/tests/")]
    bad_conf = [n for n in names if n.endswith("/config.json")]
    has_example = any(n.endswith("config.example.json") for n in names)
    has_entry = any(n.endswith("py-core/mem.py") for n in names)
    check("无 __pycache__ / .pyc", not bad_pyc, str(bad_pyc[:2]))
    check("无 tests/", not bad_tests, str(bad_tests[:2]))
    check("无用户 config.json", not bad_conf, str(bad_conf[:2]))
    check("有 config.example.json", has_example)
    check("有插件入口 py-core/mem.py", has_entry)
    # 2026-11-30 复审意见：files 白名单包整个目录时，这些最容易漏进包
    # （调试库 / 日志 / 包套包 / 环境文件 / 系统与编辑器垃圾 / 其他缓存）
    junk_suffix = (".db", ".sqlite", ".sqlite3", ".log", ".env", ".pyo",
                   ".tgz", ".swp", ".swo", ".bak", ".pytest_cache")
    junk_names = (".DS_Store", "Thumbs.db", "desktop.ini")
    junk = [n for n in names
            if n.endswith(junk_suffix) or n.endswith("~")
            or any(n.split("/")[-1] == j for j in junk_names)]
    check("无调试/环境垃圾（db/log/env/DS_Store 等）", not junk, str(junk[:3]))
    print("  文件数: %d" % len(names))

    # ── ② 解包 ──────────────────────────────────────────────────
    print("\n【② 解包到临时安装目录】")
    tmpd = tempfile.mkdtemp(prefix="install-")
    with tarfile.open(tgz) as tf:
        tf.extractall(tmpd)
    pkg = os.path.join(tmpd, "package")
    check("解包后插件入口存在", os.path.isfile(os.path.join(pkg, "py-core", "mem.py")))
    check("解包后无 config.json",
          not os.path.isfile(os.path.join(pkg, "config.json")))

    ws = os.path.join(tmpd, "ws")
    db = os.path.join(ws, ".dsh-meow", "memory.db")
    os.makedirs(os.path.join(ws, ".dsh-meow"), exist_ok=True)
    mk = run([PY, os.path.join(BASE, "tests", "test-make-db.py"), db], env=dict(os.environ))
    check("空库造好", os.path.isfile(db), (mk.stderr or "")[-60:])

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = os.path.join(pkg, "py-core")
    env["DSH_MEMORY_WORKSPACE"] = ws
    env["DSH_MEMORY_DB"] = db
    mem = os.path.join(pkg, "py-core", "mem.py")

    # ── ③ 入口命令 ──────────────────────────────────────────────
    print("\n【③ 干净环境下各入口能跑】")
    cmds = [
        (["list"], "list"),
        (["start"], "start"),
        (["status"], "status"),
        (["status", "--json"], "status --json"),
        (["quality", "--summary"], "quality --summary"),
        (["integrity"], "integrity"),
        (["conflict"], "conflict"),
        (["stale"], "stale"),
        (["daily"], "daily"),
        (["promises"], "promises"),
        (["assets", "dsh"], "assets"),
        (["project", "dsh", "--json"], "project --json"),
        # 2026-11-30 复审：recall 要传时间窗口（7d），传关键词只会得到「认不出这个窗口」——
        # 那样测的是「报错不崩」，不是「真查到了」。
        (["recall", "7d"], "recall"),
        (["expand", "备份"], "expand"),
        (["file", "备份"], "file"),
        (["why", "备份"], "why"),
    ]
    for args, label in cmds:
        r = run([PY, mem] + args, env=env)
        out = (r.stdout or "") + (r.stderr or "")
        ok = r.returncode in (0, 1) and "Traceback" not in out and out.strip()
        check("%s 能跑" % label, bool(ok), "rc=%d %s" % (r.returncode, out.strip().splitlines()[-1][:60] if out.strip() else "无输出"))

    # ── ④ --json 必须是纯 JSON ──────────────────────────────────
    print("\n【④ --json 是纯 JSON】")
    for args, label in ((["status", "--json"], "status"),
                        (["project", "dsh", "--json"], "project"),
                        (["list", "--json"], "list")):
        r = run([PY, mem] + args, env=env)
        try:
            json.loads(r.stdout)
            check("%s --json 可整段解析" % label, True)
        except Exception as e:
            check("%s --json 可整段解析" % label, False, str(e)[:60])

    total = len(passed) + len(failed)
    print("\n" + "=" * 60)
    print("安装包验证：%d 通过 / %d 失败 / 共 %d" % (len(passed), len(failed), total))
    for f in failed:
        print("  ❌ %s" % f)
    if not failed:
        shutil.rmtree(tmpd, ignore_errors=True)
        print("（全过，临时目录已清）")
    else:
        print("（临时目录保留供排查: %s）" % tmpd)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
