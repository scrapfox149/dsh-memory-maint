# -*- coding: utf-8 -*-
"""一个项目的记忆全景（统计视角，给人看）。

五思（2026-11-24，新建 = 第 1 级）
  目的：34 个动作全是「全库」视角，想问「某某某项目现在什么样」得自己拼：
        多少条？各层分布？最近动了什么？有没有待办？有没有重复嫌疑？
        注意：`memory_project`（MCP 工具）已有类似能力，但那是**注入给模型的格式**，
        信息密、不适合人快速扫。这个脚本是**统计视角**，短、可读、一眼看完。
  方案：`load()` 全库一遍，按 project 字段过滤（支持 `dsh` / `某某某项目` / 逗号多项目），
        输出：总数 + 各层分布 + 最近 5 条 + 待办 + 重复嫌疑（按 bigram 相似度粗筛）。
  边界：只读；项目不存在时列出所有可用项目名；重复嫌疑只是**粗筛**（阈值宽松），要点进去看。
  验证：与 `memory_project` 的条数对得上；空项目不崩。
  退路：独立脚本，删掉即可。

用法：
    python mem.py project 某某某项目
    python mem.py project dsh --recent 10
"""
import json
import os
import sys

if sys.stdout is not None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_here = os.path.dirname(os.path.abspath(__file__))
for _up in range(1, 5):
    _pc = os.path.join(_here, *([".."] * _up), "py-core")
    if os.path.isdir(_pc):
        sys.path.insert(0, _pc)
        break
from mem_db import load  # noqa: E402
from text import bigrams, jaccard  # noqa: E402

TIERS = ("project", "fact", "lesson", "topic", "rules", "user", "soul")
TIER_CN = {"project": "项目", "fact": "事实", "lesson": "经验", "topic": "话题",
           "rules": "规则", "user": "用户", "soul": "自身"}
DUP_TH = 0.55          # 重复嫌疑的粗筛阈值（宽松，只用来提示）


def projects_of(row):
    raw = (row.get("project") or "").strip()
    if not raw:
        return []
    return [p.strip() for p in raw.replace("，", ",").split(",") if p.strip()]


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        print("用法：mem.py project <项目名> [--recent N] [--decisions|--quotes|--todo] [--json]")
        print()
        # 列出所有项目名，方便直接复制
        names = {}
        for tier in TIERS:
            for r in load([tier]):
                if r.get("status") not in (None, "active"):
                    continue
                for p in projects_of(r):
                    names[p] = names.get(p, 0) + 1
        if names:
            print("现有项目（按条目数）：")
            for p, n in sorted(names.items(), key=lambda x: -x[1]):
                print("  %-20s %d 条" % (p, n))
            print()
            # 2026-11-28：加结论行，和其他动作统一（冒烟测试靠它判断"跑完了"）
            print("结论：共 %d 个项目，%d 条 active（明细：mem.py query project <项目名>）"
                  % (len(names), sum(names.values())))
        else:
            print("结论：库里还没有任何项目标记")
        return 0

    # 2026-11-25 #12/#13：--json 给程序看；--decisions/--quotes/--todo 按子类过滤（可组合）
    want_json = "--json" in args
    if want_json:
        args = [a for a in args if a != "--json"]
    SUBCATS = {"--decisions": "decisions", "--quotes": "quotes", "--todo": "todo"}
    picked = []
    for flag, name in SUBCATS.items():
        while flag in args:
            args.remove(flag)
            if name not in picked:
                picked.append(name)

    recent_n = 5
    if "--recent" in args:
        i = args.index("--recent")
        try:
            recent_n = max(1, min(50, int(args[i + 1])))
            del args[i:i + 2]
        except Exception:
            print("--recent 需要一个数字")
            return 1

    if not args:
        print("用法：mem.py project <项目名> [--recent N] [--decisions|--quotes|--todo] [--json]")
        return 1

    want = args[0]
    rows = []
    for tier in TIERS:
        for r in load([tier]):
            if r.get("status") not in (None, "active"):
                continue
            if want in projects_of(r):
                rows.append((tier, r))

    if not rows:
        if want_json:
            print(json.dumps({"project": want, "total": 0, "subcategories": picked,
                              "items": []}, ensure_ascii=False, indent=1))
            return 0
        print("项目「%s」下没有 active 条目。" % want)
        print("（跑 `mem.py project` 不带参数，看现有项目名）")
        return 1

    # 2026-11-25 #13：按子类过滤（只对 project 层的 subcategory 有意义）
    if picked:
        rows = [(t, r) for t, r in rows
                if t == "project" and (r.get("subcategory") or "") in picked]

    # 2026-11-25 #12：--json 输出结构化数据（给程序/agent 用，不用解析文本）
    if want_json:
        items = [{
            "id": r.get("id"),
            "tier": t,
            "subcategory": r.get("subcategory") or "",
            "project": r.get("project") or "",
            "content": r.get("content") or "",
            "updated_at": r.get("updated_at") or r.get("created_at"),
        } for t, r in rows]
        print(json.dumps({"project": want, "total": len(items),
                          "subcategories": picked, "items": items},
                         ensure_ascii=False, indent=1))
        return 0

    print("=== 项目：%s ===" % want)
    print()
    print("active 条目：%d 条" % len(rows))

    # 各层分布
    by_tier = {}
    for tier, _r in rows:
        by_tier[tier] = by_tier.get(tier, 0) + 1
    parts = ["%s %d" % (TIER_CN.get(t, t), n)
             for t, n in sorted(by_tier.items(), key=lambda x: -x[1])]
    print("分布：" + " / ".join(parts))
    print()

    # #13：带子类过滤时，只列那几类的**完整内容**，然后收尾
    if picked:
        SUBCAT_CN = {"decisions": "决策", "quotes": "原话", "todo": "待办"}
        for cat in picked:
            sub = [(t, r) for t, r in rows if (r.get("subcategory") or "") == cat]
            print("--- %s（%d 条）---" % (SUBCAT_CN.get(cat, cat), len(sub)))
            if not sub:
                print("  （没有）")
            for _t, r in sub:
                for line in (r.get("content") or "").split("\n"):
                    print("  " + line)
            print()
        print("结论：%s 的 %s 共 %d 条" % (
            want, "/".join(SUBCAT_CN.get(c, c) for c in picked), len(rows)))
        return 0

    # 最近更新
    def ts(tier_r):
        r = tier_r[1]
        return r.get("updated_at") or r.get("created_at") or 0

    print("最近 %d 条更新：" % recent_n)
    for tier, r in sorted(rows, key=ts, reverse=True)[:recent_n]:
        iid = str(r.get("id") or "")[:12]
        content = (r.get("content") or "").replace("\n", " ")
        if len(content) > 56:
            content = content[:56] + "…"
        print("  [%s] [%s] %s" % (tier, iid, content))
    print()

    # 待办（project 层的 todo 子类）
    todos = [(t, r) for t, r in rows
             if t == "project" and (r.get("subcategory") or "") == "todo"]
    if todos:
        print("待办 %d 条：" % len(todos))
        for _t, r in todos[:8]:
            content = (r.get("content") or "").replace("\n", " ")
            if len(content) > 60:
                content = content[:60] + "…"
            print("  · %s" % content)
        print()

    # 重复嫌疑（粗筛：bigram jaccard > 阈值）
    dups = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            a = (rows[i][1].get("content") or "")[:400]
            b = (rows[j][1].get("content") or "")[:400]
            if not a or not b:
                continue
            sim = jaccard(bigrams(a), bigrams(b))
            if sim >= DUP_TH:
                dups.append((sim, rows[i], rows[j]))
    if dups:
        dups.sort(key=lambda x: -x[0])
        print("重复嫌疑 %d 组（粗筛，阈值 %.2f）：" % (len(dups), DUP_TH))
        for sim, (t1, r1), (t2, r2) in dups[:5]:
            print("  %.2f  [%s] %s" % (sim, t1, str(r1.get("id") or "")[:12]))
            print("        [%s] %s" % (t2, str(r2.get("id") or "")[:12]))
        print("  （要处理跑 mem.py maint conflict，别照这个直接删）")
        print()

    print("结论：%s 有 %d 条 active%s%s" % (
        want, len(rows),
        "，%d 条待办" % len(todos) if todos else "",
        "，%d 组重复嫌疑" % len(dups) if dups else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
