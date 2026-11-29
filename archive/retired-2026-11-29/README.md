# 退役脚本（2026-11-29）

这 8 个脚本**没有任何地方引用**（在全部 .py / .js / module.json 里搜文件名和 stem，一处都没有）。

它们是被替代或合并后留下的残骸：

| 脚本 | 原来干什么 | 现在用什么 |
|---|---|---|
| `memory-help.py` | 列动作清单 | `mem.py list` |
| `memory-changelog.py` | 生成变更日志 | 已并入 `recall` |
| `memory-global-dream.py` | 全局 dream | 已废弃 |
| `memory-timeline.py` | 时间线 | 已并入 `recall` |
| `memory-dump-active.py` | 导出 active | 已并入 `export` |
| `memory-history.py` | 历史 | 已并入 `recall` |
| `memory-hotfiles.py` | 热点文件 | 已废弃 |
| `memory-people.py` | 人物索引 | 已废弃 |

**为什么是"移"不是"删"**：删了捡不回来，移到 `archive/` 随时能翻。

**为什么不进安装包**：`package.json` 的 `files` 是白名单（`lib/` `modules/` `py-core/` + 若干文档），
`archive/` 不在里面 —— 所以 `npm pack` 不会把它打进去，装到别人机器上不会有这些文件。

（`memory-diag.py` 同期已并入 `status --diag` 并删除，不在这里。）
