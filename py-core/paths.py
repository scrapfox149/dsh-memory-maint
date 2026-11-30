# -*- coding: utf-8 -*-
"""工作区路径解析 —— 不再硬编码 C:\\Users\\...\\default-workspace。

五思：
① 目的：让插件在别人的机器上也能跑。原来 25 处写死 `C:\\Users\\24172\\...`，
       换台机器全部失效，是「可移植性 3/10」的主因。
② 方案：环境变量优先 → 向上找标志物 → 报错（不猜）。三级兜底，每级都可诊断。
③ 边界：只负责"算路径"，不碰业务逻辑；不做文件操作；找不到就抛异常，
       不返回一个看起来像对的错误路径（那比崩更糟）。
④ 验证：冒烟 30/30；另需单独验证"从不同 cwd 调用都能算对"。
⑤ 退路：git 有历史，改坏了可回滚。

优先级：
  1. 环境变量 DSH_MEMORY_WORKSPACE
  2. 从 start（默认本文件所在目录）向上最多 8 层，找含标志物的目录
  3. 都失败 → RuntimeError

标志物选两样（**不能用 `py-core`**——它就在插件目录里，从插件内部向上找必然先命中自己，
算出来的是插件目录而不是工作区根，2026-11-24 实测踩到）：
  - .dsh-meow/   （记忆库数据目录，只在工作区根）
  - AGENTS.md    （工作区备忘，只在工作区根）

注意：memory-export.py / memory-restore.py 是**故意自包含**的救生圈，
不 import 本模块——它们内联同一套逻辑，改这里时**要同步改那两处**。
"""

import os

# 环境变量名（与 mem_db.py 的 DSH_MEMORY_DB 同一家族）
ENV_WORKSPACE = "DSH_MEMORY_WORKSPACE"

# 工作区的标志物：**只认「装着库的」 `.dsh-meow`**（含 memory.db）。
# 走过的弯路（2026-11-24 实测）：
#   ① `.dsh-meow` 目录 → 命中 `~/.dsh-meow`（meow-memory 的**全局状态目录**，不是工作区）
#   ② `AGENTS.md` → 命中 `~/.dsh/AGENTS.md`（**全局约定**，也不是工作区）
# 只有「有 memory.db 的 .dsh-meow」才唯一标识一个记忆工作区。
_MARKERS = (os.path.join(".dsh-meow", "memory.db"),)
_MAX_UP = 8


def workspace_root(start=None):
    """算出工作区根目录。找不到抛 RuntimeError，不返回可疑值。"""
    env = os.environ.get(ENV_WORKSPACE)
    if env:
        if os.path.isdir(env):
            return os.path.abspath(env)
        raise RuntimeError(
            "%s 指向的目录不存在：%s" % (ENV_WORKSPACE, env))

    here = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    for _ in range(_MAX_UP):
        for m in _MARKERS:
            if os.path.exists(os.path.join(here, m)):
                return here
        parent = os.path.dirname(here)
        if parent == here:      # 到盘根了
            break
        here = parent

    raise RuntimeError(
        "找不到工作区根：从 %s 向上 %d 层都没遇到 %s 中的任何一个。\n"
        "设一个环境变量就能跳过查找：%s=<你的工作区路径>"
        % (start or os.getcwd(), _MAX_UP, " / ".join(_MARKERS), ENV_WORKSPACE))


def sub(*parts):
    """工作区下的子路径，如 sub('docs', 'memory-index.md')。"""
    return os.path.join(workspace_root(), *parts)


# ── 常用固定位置（原来各脚本里各写一遍的那些） ──────────────────────────
def db_path():
    """记忆库路径：DSH_MEMORY_DB 优先（与 mem_db.py 一致），否则 .dsh-meow/memory.db。"""
    return os.environ.get("DSH_MEMORY_DB") or sub(".dsh-meow", "memory.db")


def export_dir():
    # 2026-11-29：_DIR 优先（lib/index.js 传的是这个名字），旧名兜底
    return (os.environ.get("DSH_MEMORY_EXPORT_DIR")
            or os.environ.get("DSH_MEMORY_EXPORT")
            or sub("memory-export"))


# ⚠ 下面这个函数的逻辑要和内存-镜像保持一致：
#   `lib/index.js` 的 `PLUGIN_CONFIG`（Node 侧读同一份 config.json）
#   `modules/backup/rescue/py/*.py` 的两个内联 `_ws()`（救生圈保持自包含，不 import 本模块）
def config_path():
    """配置文件位置：**工作区优先，插件根兜底**。

    2026-11-30（升级链测试抓到的）：原来只有 agent_name() 读插件根，
    而用户按 0.5.0 的新规矩把 config.json 放在工作区——
    升级替换插件目录后，工作区那份读不到，名字就"丢"了
    （测试实测：改过的「升级链测试」变回默认值）。

    与 `lib/index.js` 的 `configPath()`、`memory-start.py` / `memory-assets.py`
    的候选顺序保持一致：**两个位置，工作区优先**。
    """
    try:
        p = sub("tools", "dsh-memory-maint", "config.json")
        if os.path.isfile(p):
            return p
    except RuntimeError:
        pass   # 找不到工作区标记（新用户 / CI）→ 回落插件根
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "config.json")


def agent_name():
    """AI 的名字：config.json 的 `agent.name`（默认 "DeepSeek"，本机配成「鱼」）。

    2026-11-24 用户提：恢复文档里写死了「鱼」，别人不一定叫这个。
    **改成可配**——不配就用默认，换名字不影响任何数据。
    优先级：环境变量 DSH_AGENT_NAME > config.json 的 agent.name > "DeepSeek"

    2026-11-30 复审意见：文档原来写「默认「鱼」/ > "鱼"」，和最后一行 return 对不上，已改成一致。
    另外这里 `except Exception: pass` 是**故意**吞掉 JSON 解析错误——
    本函数只负责「取不到就用默认」，**不负责报配置损坏**；
    配置坏没坏由 `mem.py status --diag` 提示。
    """
    env = os.environ.get("DSH_AGENT_NAME")
    if env:
        return env
    try:
        import json
        p = config_path()
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                v = (json.load(f).get("agent") or {}).get("name")
            if v:
                return str(v)
    except Exception:
        pass
    return "DeepSeek"   # 通用默认；本机用 config.json 的 agent.name 覆盖成「鱼」


if __name__ == "__main__":
    # 自测：从不同 cwd 打印算出来的根
    print("cwd            =", os.getcwd())
    try:
        print("workspace_root =", workspace_root())
        print("db_path        =", db_path())
        print("export_dir     =", export_dir())
    except RuntimeError as e:
        print("失败：", e)
