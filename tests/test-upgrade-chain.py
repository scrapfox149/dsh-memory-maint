# -*- coding: utf-8 -*-
"""升级链测试：装旧版 → 改配置 → 升新版 → 配置还在吗？

五思（2026-11-30，第 1 级 · 测试脚本）
  目的：发版六步的 ②。0.4.0 栽过「升级覆盖用户配置」，之后每版必须验一次。
  方案：git archive 取出上一个 tag → 解压成 plugin → 在独立工作区写一份改过的 config.json
        → 用当前源码整目录替换 plugin（模拟装新版）→ 跑新版，断言用户改的字段还在。
  边界：全在临时目录里做（不碰真库、真配置）；没有 git tag 时跳过（CI 环境）。
  验证：① 旧版能跑 ② 升级后 agent.name 还是改过的值 ③ config 段没少 ④ 新版能跑
  退路：纯临时目录，删掉即无副作用。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
passed, failed, skipped = [], [], []


def check(name, ok, detail=""):
    (passed if ok else failed).append(name)
    print("  %s %s%s" % ("✅" if ok else "❌", name, ("  → " + detail) if detail else ""))


def run(args, env=None, timeout=180, cwd=None):
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, env=env, cwd=cwd)
    return r


def main():
    tmpd = tempfile.mkdtemp(prefix="upgradelab-")
    print("=== 升级链测试 ===\n临时目录: %s\n" % tmpd)

    r = subprocess.run(["git", "tag", "--sort=-creatordate"], cwd=BASE,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    tags = [t for t in (r.stdout or "").split() if t.startswith("v")]
    if not tags:
        print("⏭ 跳过：仓库里没有 git tag（CI 环境）")
        return 0
    old_tag = tags[0]
    print("旧版 tag: %s" % old_tag)

    plugin = os.path.join(tmpd, "plugin")
    ws = os.path.join(tmpd, "ws")
    os.makedirs(plugin)
    os.makedirs(os.path.join(ws, ".dsh-meow"))

    # 1) 解出旧版代码
    # 2026-11-30：Windows 上 `git archive | tar -x` 读管道会报 "Failed to open '\\\\.\\tape0'"，
    # 改成先落盘 tar 再用 Python tarfile 解，跨平台稳定。
    import tarfile
    tar_path = os.path.join(tmpd, "old.tar")
    r = subprocess.run(["git", "archive", "--format=tar", "-o", tar_path, old_tag],
                       cwd=BASE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    ok_extract = False
    if r.returncode == 0 and os.path.isfile(tar_path):
        with tarfile.open(tar_path) as tf:
            tf.extractall(plugin)
        ok_extract = os.path.isfile(os.path.join(plugin, "py-core", "mem.py"))
    check("旧版代码解压成功", ok_extract, (r.stderr or "").strip()[:80])
    if not ok_extract:
        print("\n（旧版解不出来，后面的断言没有意义，先停）")
        return 1

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["DSH_MEMORY_WORKSPACE"] = ws
    env["DSH_MEMORY_DB"] = os.path.join(ws, ".dsh-meow", "memory.db")
    env["PYTHONPATH"] = os.path.join(plugin, "py-core")

    # 2) 旧版能跑
    r = run([PY, os.path.join(plugin, "py-core", "mem.py"), "start"], env=env)
    check("旧版能跑 start", r.returncode in (0, 1),
          "rc=%d %s" % (r.returncode, (r.stderr or r.stdout or "").strip()[-80:]))

    # 3) 用户改配置（模拟升级前的自定义）
    cfgp = os.path.join(ws, "tools", "dsh-memory-maint", "config.json")
    os.makedirs(os.path.dirname(cfgp), exist_ok=True)
    example = os.path.join(plugin, "config.example.json")
    with open(example, encoding="utf-8") as f:
        cfg = json.load(f)
    cfg.setdefault("agent", {})["name"] = "升级链测试"
    cfg.setdefault("backup", {})["targets"] = ["X:\\upgrade-a", "X:\\upgrade-b"]
    with open(cfgp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    with open(cfgp, encoding="utf-8") as f:
        before = json.load(f)
    print("  已写入用户配置: %s" % cfgp)

    # 4) 升级：整目录替换（模拟 npm 覆盖 node_modules）
    shutil.rmtree(plugin)
    # 真实 npm 包**不含 config.json**（files 白名单里只有 config.example.json），
    # 所以要排除它，否则测的是"插件根还带着配置"这个假象。
    shutil.copytree(BASE, plugin, ignore=shutil.ignore_patterns(
        "node_modules", "__pycache__", ".git", "tmp", "*.tgz", "archive",
        "config.json"))
    check("新版代码替换完成", os.path.isfile(os.path.join(plugin, "py-core", "mem.py")))

    # 5) 跑新版
    env["PYTHONPATH"] = os.path.join(plugin, "py-core")
    r = run([PY, os.path.join(plugin, "py-core", "mem.py"), "start"], env=env)
    out = (r.stdout or "") + (r.stderr or "")
    check("新版能跑 start", r.returncode in (0, 1),
          "rc=%d %s" % (r.returncode, out.strip()[-80:]))

    # 6) 断言：用户改的名字还生效（说明读到了工作区那份配置）
    probe = ("import sys, json; sys.path.insert(0, r'%s'); import paths; "
             "print(json.dumps({'name': paths.agent_name()}, ensure_ascii=False))"
             % os.path.join(plugin, "py-core"))
    rp = run([PY, "-c", probe], env=env)
    try:
        name = json.loads(rp.stdout)["name"]
    except Exception:
        name = "<解析失败:%s>" % (rp.stderr or rp.stdout or "")[-80:]
    check("升级后 agent.name 还是用户改过的值", name == "升级链测试", "实际 %r" % name)

    # 7) 断言：配置文件本身没被动（内容逐项在）
    with open(cfgp, encoding="utf-8") as f:
        after = json.load(f)
    check("配置文件还在且内容未变", after == before)
    check("backup.targets 还在",
          after.get("backup", {}).get("targets") == ["X:\\upgrade-a", "X:\\upgrade-b"],
          repr(after.get("backup", {}).get("targets")))

    # 8) 断言：这份「可能缺新段」的旧配置，新版能跑
    # 2026-11-30 复审意见：原来写 expect <= set(after.keys())，
    # 一旦以后 config.example.json 新增顶层段，老用户旧配置本来就没有这个段 → 必然误报。
    # 改成：拿这份旧配置直接跑新版 start，不崩、有结论，就算兼容。
    r = run([PY, os.path.join(plugin, "py-core", "mem.py"), "start"], env=env)
    out2 = (r.stdout or "") + (r.stderr or "")
    check("旧配置（可能缺新段）跑新版 start 不崩",
          r.returncode in (0, 1) and "Traceback" not in out2,
          "rc=%d %s" % (r.returncode,
                        out2.strip().splitlines()[-1][:60] if out2.strip() else "无输出"))

    # 9) 双份配置共存：插件根也放一份（不同值），工作区那份必须优先
    # 2026-11-30 复审意见点名的场景——「升级前插件根和工作区都有配置、两份不同」。
    plugin_cfg = os.path.join(plugin, "config.json")
    with open(plugin_cfg, "w", encoding="utf-8") as f:
        json.dump({"agent": {"name": "插件根旧值"}}, f, ensure_ascii=False)
    rp2 = run([PY, "-c", probe], env=env)
    try:
        name2 = json.loads(rp2.stdout)["name"]
    except Exception:
        name2 = "<解析失败:%s>" % (rp2.stderr or "")[-60:]
    check("双份配置时工作区优先", name2 == "升级链测试", "实际 %r" % name2)
    os.remove(plugin_cfg)

    total = len(passed) + len(failed)
    print("\n" + "=" * 60)
    print("升级链：%d 通过 / %d 失败 / 共 %d" % (len(passed), len(failed), total))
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
