# 变更日志

本插件自 2026-11-23 起纳入 Git 版本管理。此前的改动只记在记忆库与 AGENTS.md 里，
下面按时间顺序补录，**不保证完整**——只列有据可查的部分。

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。

## [未发布] - 2026-11-29

> 0.5.1 之后攒的 7 个提交。**有 2 个新增能力，按语义化版本应是 minor**（→ 0.6.0），
> 但版本号等收口时拍板。这一批的共同点：都是「装上去的人会觉得别扭」的地方，不是内部重构。

### 新增

- **宿主加载状态检测（#22）**——「命令行能用，工具里说没有」不再靠猜
  - **现象**：装完新版不重启，`mem.py` 用的是磁盘最新 `module.json`，宿主用的还是启动时加载的那份
  - **根因**：两边读的是不同时刻的快照，且以前没有任何地方记录「宿主到底加载了什么」
  - **修法**：注册工具时把 `loadModules()` 的**全量动作**（不是热开关过滤后的 live）原子写进
    `.local/state/loaded-actions.json`；`status` 四档对比 ——
    `✅ 已同步` / `· 尚无记录`（中性，不进 problems）/ `⚠ 不一致`（三类精确 diff：磁盘新增 / 磁盘已删 / 路径变更）/ `⚠ 另一份副本`
  - 两个防误报闸：`hostPid` 已死当无记录；`pluginRoot` 不同单独报
  - **证据**：23 项（三档 + 两闸 + 坏 JSON 不崩）+ daily 5 项全过
- **无记忆库时给出能照做的提示（#20）**
  - **现象**：21 个动作直接抛 `FileNotFoundError: 记忆库不存在: <路径>`，用户不知道「为什么需要库」「哪些命令还能用」
  - **修法**：`MemoryDbMissing` 异常**单行 65 字**说完（缺什么 + 责任在谁 + 三个排查方向 + 仍可用的动作）
  - 踩的坑：第一版多行 → 被 `mem.py`（取 stderr 末行）和 `quality`（再截 80 字）两层裁成半句；
    第二版 153 字仍被砍一半
- **daily / quality 说清「为什么不用管」（#28）**
  - **现象**：`不用管的：audit 建议修 258 条` + 硬编码的「都是「偏长」这类」
  - **根因**：那句话是猜的。实测 258 条里 **208 是「关键词偏少」**、39 才是「正文偏长」
  - **修法**：`memory-audit.py --summary` 输出分类计数；daily 变成
    `audit 建议修 258 条（关键词偏少 208 条 / 正文偏长 39 条）` + 一句「不修不影响检索」；
    **真正会污染检索的三类（关键词为空 / 含项目名 / 太泛）从「不用管」升级成「该做」**

### 修复

- **注销改挂 `ctx.effect`，不靠 `ctx.on('dispose')`（#116）**
  - **现象**：宿主走 disable→enable 时 **19527 撞 EADDRINUSE**，1 秒轮询定时器泄漏
  - **根因**：DSH 0.2.x 的 plugin_manager 路径上 `ctx.on('dispose')` 不保证触发；
    而且 `ctx.on?.` 是可选调用，宿主没有 `ctx.on` 时清理逻辑根本不跑
  - **修法**：两处改挂 `ctx.effect`（fiber 卸载必然调用），`dispose` 保留作双保险（close/stop 幂等）；
    `installToolSwitches` 移进 effect 内，生命周期跟着走
- **other-copy 是常态，不是故障（#22）**
  - **现象**：每次重启 `status` 都报「⚠ 宿主加载的是另一份副本」
  - **根因**：工作区=开发版、profile=运行版，本来就是两份，被当异常报了
  - **修法**：改成中性信息、不进 problems；daily 不再提示（只认 stale）
- **从 profile 副本跑时 `workspace_root()` 找不到（#22）**
  - **根因**：从 `__file__` 往上找，profile 副本不在工作区里 → 永远失败
  - **修法**：失败时按 `cwd` 兜底（从工作区调 profile 那份时的常见情形）
  - **实测**：从 profile 跑，一致性对比真的通了（4 个工具 / 17 个动作）
- **来源检查假阳性**——正则加「读源码」「鱼自己写的」两种合法前缀，排除 `user`/`rules`/`soul` 层
- **3 个 .py 带 BOM**（`memory-daily.py` / `out.py` / `tests/test-units.py`）——
  用 PowerShell `Set-Content -Encoding UTF8` 改文件造成的，PS 5.1 的 UTF8 带 BOM
- `memory-quality.py` 里旧命令名 `mem.py check audit` → `mem.py maint quality`

### 文档

- **安装改成「优先用宿主插件管理页」**，手改 `package.json` 降为兜底
- **说清本插件还没上市场**，要走「+ 添加插件」自己填地址；补兜底的触发条件

### 已知遗留

- **从 profile 副本跑 `mem.py` 时 `import mem_db` 就崩**（#22 之前就有）：
  `DB` 定义里调 `workspace_root()`，于是 `check_db` 报「记忆库不存在：None」。
  用户从工作区正常跑没这问题。

---

### 测试（收口时补的）

- **测试和 17 动作对不上，长期是红的** —— 这是这一批里最该先修的东西
  - **现象**：`test-newfeat` 20 项里 7 项失败、`test-full` 42 项里 1 项、`test-numbers` 7 项里 3 项、
    `test-design` 14 项里 2 项、`switch-test` 14 项里 4 项
  - **根因**：11-28 把 42 个动作精简到 17 个（`audit` → `quality`、`help` → `list`、
    `people`/`dump` 删除、`clear` 删除、6 个工具减到 4 个），**测试没跟着改**
  - **修法**：逐项映射到现存动作——`audit --all` → `quality --summary`、
    `clear` → `status --diag --out`、`help` → `list`、`people/dump --json` → `assets/status --json`、
    工具数从硬编码 6 改成常量 `TOOL_COUNT = 4`
- **`mem.py` 的无库提示把路径吞掉了**（真 bug）
  - **现象**：提示显示成「找的是：mem.py list / start / file / status」——问它缺哪个文件，它答可用动作
  - **根因**：按冒号切分异常文本，但新文案是 `记忆库不存在: <路径> —— 建议…`（半角冒号 + 长尾巴），
    切完拿到的是一整段建议
  - **修法**：先按「记忆库不存在」切出剩余，再按「——」取路径
- **`memory-weight-check2` 的指引指向已删动作**
  - 快照不存在时提示「先跑 `mem.py maint mapexport`」，而 `mapexport` 在精简时就删了
  - 改成说明「由 memory-map-export.py 生成，没有单独命令入口」
- **`memory-archive.py` 缺 `--selftest`**（B 方案：白名单外的脚本必须自带）
  - 补 6 项纯函数自测（参数解析 / 去重 / 未知开关 / 空输入），不碰真库

### 收口补的（2026-11-30，发版六步跑到 ②③④ 时）

- **升级链测试 `tests/test-upgrade-chain.py`（8 项）** —— 装旧版 → 改配置 → 升新版 → 配置还在吗
  - 用 `git archive <上个 tag>` 解出旧版，在独立工作区写改过的配置，再用当前源码整目录替换
  - **抓到一个真 bug**：`paths.agent_name()` 只读插件根，用户按 0.5.0 的新规矩把
    `config.json` 放到工作区后，**升级替换插件目录 → 名字丢了**（测试实测从「升级链测试」变回默认值）
  - 修法：新增 `paths.config_path()`，**工作区优先、插件根兜底**，
    与 `lib/index.js` 的 `configPath()`、`memory-start` / `memory-assets` 的候选顺序一致
- **安装包验证 `tests/verify-package.py`（27 项）** —— 包内容 5 条 + 干净环境 16 个入口 + 3 个 `--json`
- ** `__pycache__` 被打进包**（0.5.1 实测 67 个文件里有 10 个 `.pyc`、约 150 KB）
  - **试过 `.npmignore`：在 `files` 白名单下不生效**（这是 npm 的规则），删掉免得误导后人
  - 改用 `scripts/clean-pycache.mjs`，打包前手动跑（`prepack` 钩子在「用绝对路径调 pnpm」时
    找不到 `node` 会失败，不适合我们的打包方式）
  - 修后：**57 个文件，0 个 `.pyc`**

### 复审采纳（2026-11-30，妹妹复审后改的）

- **`agent_name()` 的 docstring 与实现对齐**：注释写「默认「鱼」/ > "鱼"」，实际 return "DeepSeek"
- **升级链第 8 项断言改掉未来误报**：原来用 `expect <= set(after.keys())`，一旦
  `config.example.json` 以后新增顶层段，老用户旧配置必然报红 →
  改成「拿这份可能缺新段的旧配置跑新版 start，不崩就算兼容」
- **补一个场景**：双份配置共存（插件根和工作区都有、`agent.name` 不同）→ 断言**工作区优先**
- **安装包验证加垃圾黑名单**：`*.db` / `*.sqlite*` / `*.log` / `*.tgz` / `*.env` /
  `.DS_Store` / `Thumbs.db` / `*.swp` / `*.bak` / `*.pytest_cache`

> **复审明确不做的事**：插件根配置丢失不写测试——整目录替换覆盖插件目录是包管理器的固有行为，
> 测「rmtree 之后插件根 config 确实没了」没有意义。**改成升级说明里一句迁移提示**（见下）。

### ⚠ 升级提示（老用户）

**旧版把 `config.json` 放在插件根的，升级前先迁到工作区**：

```
<工作区>/tools/dsh-memory-maint/config.json
```

整包安装会替换插件目录，插件根那份配置会丢；工作区那份不动。
0.5.0 起就是「工作区优先」，但 `agent_name()` 到 2026-11-30 才跟上这个顺序。

### 收口测试结果（2026-11-30 15:3x）

| 层 | 结果 |
|---|---|
| 冒烟 `test-mem-plugin` | **39 / 39** |
| 单元 `test-units` | **30 / 30** |
| 新功能 `test-newfeat` | **21 / 21** |
| 全量 `test-full` | **42 / 42** |
| 开关 `switch-test` | **14 / 14** |
| 只读 `verify-readonly` | **16 / 16**（库 sha 不变） |
| 数字 `verify-numbers` | **4 / 4** |
| 设计 `verify-design` | **13 / 13** |
| 升级链 `test-upgrade-chain` | **9 / 9** |
| 安装包 `verify-package` | **28 / 28** |
| **合计** | **216 项 0 失败** |

---

## [0.5.1] - 2026-11-29

> 补丁版。**0.5.0 带三个安全缺陷**，这个版本全部修掉。
> 起因：0.5.0 发出去之后逐条审，发现「能被任意网页写任意文件」这类问题，不该留在线上。

### 安全（三个，都是 0.5.0 引入的）

- **CORS 从 `*` 收紧成窄白名单**
  - 原来 `Access-Control-Allow-Origin: *` + checklist 允许任意绝对路径 + 自动建目录
    = **打开任意恶意网页就能往本机任意位置写文件**
  - 修的过程中又错了两版：第一版白名单把宿主的 `dsh-app://app` 挡了；
    第二版只拦 `http(s)` 远程，**放行 `Origin: null`**（sandboxed iframe 打进来就是这个）
  - 现在只放行：本机 `http(s)://(127.0.0.1|localhost|[::1])(:端口)?` 和 `(dsh-)?app://`
  - 不带 Origin 头的（CLI / Python 脚本）照常放行
- **`config.json` 坏了不再被 `{}` 覆写**
  - 原来读配置遇到坏 JSON 返回 `{}`，写函数复用它 → 手改漏一个逗号，整份配置被清空
  - 现在 `readConfigStrict()` 区分「文件不存在（ENOENT）」和「读不了（拒绝写）」
- **自定义清单路径限 `.md` / `.txt`**
  - 原来允许任意绝对路径写任意后缀 → 配一个启动目录的 `.cmd` 就是任意代码执行

### 救生圈加固

- **`memory-export.py` 四道闸**：库不存在 / 不是 SQLite / 缺表 / **全空** → 任一情况不写任何文件
  （原来任一层读失败就跳过，最后拿空数据覆盖好备份）
- **`memory-restore.py` 活库保护改成三层判定**：`samefile` → 父目录 samefile + 同名 → `realpath`
  （原来字符串比路径，Windows 小写盘符能绕过 → 直接删活库）
- `memory-all.json` 保留**全部列**（原来按硬编码列过滤，上游加新列会静默丢）

### 修复

- `paths.py` 的 `export_dir` 补读 `DSH_MEMORY_EXPORT_DIR`（原来只认旧名）
- `memory-start.py` / `memory-assets.py` 的配置读取改「工作区优先、插件根兜底」
  （原来只读插件根 → 设置页改了不生效）
- `memory-status.py` 补捕 `RuntimeError`，并把 `db["error"]` 纳入问题列表
  （原来坏库会报「一切正常」）
- `mem_db.py`：`__main__` 移到末尾、`Path.as_uri()`、**修 import 顺序**
  （原来直接 `python py-core/mem_db.py` 跑自检会 `ModuleNotFoundError: paths`）
- `memory-archive.py` 入参 ID 去重；`--json` 不再混人话
- `memory-daily.py`：audit 崩溃时兜底从 `999` 改成 `-1` + 明确报错
- `client.js`：气泡加透明垫片（鼠标从问号移到气泡不再闪退）

### 变更

- **`status` 从 `mem_backup` 搬到 `mem_day`**
  原来挂在默认关闭的组下 → **新用户看不见**。现在 `day` 4 个 / `backup` 2 个，总数仍 17
- **`status` 新增 `--diag` / `--diag --json` / `--diag --out`**（吸收原 `memory-diag.py`）
  - 倒金字塔：前 10 行置顶结论头
  - `--json` 用 8 个英文稳定键
  - 补：8 个 `DSH_MEMORY_*` 环境变量快照、`-wal`/`-shm` 大小、双配置分裂检测、
    HTTP 探活（300ms）、备份文件检查
  - 脱敏修 4 个漏口（`C:/` 不认 / 双反斜杠切空串 / `keyword` 被 `key` 误杀 / `_comment` 噪音）
- **设置页 `assets` 段可以新增项目了**（原来只能改已有键）
- **端口固定 19527**，去掉 `DSH_MEMORY_CONFIG_PORT`
  - 前端是 classic script，拿不到后端配置 → 那个环境变量只能改一半，改了设置页就断
- **8 个无人引用的脚本移到 `archive/retired-2026-11-29/`**

### 文档

- README 加「七层结构血统说明」：七层表名列名全部来自 `meow-memory`，本插件**没有改动过 schema**；
  原创的是写作规则、治理体系与检索协议
- `backup status` 说清脚本计数口径（模块 40 + 共享 2 = 42）

### 验证

- 177 项测试 / 13 个脚本（安全与救生加固阶段）
- 四道高危撞墙：防清空配置 15 / 防小写盘符 17 / 防坏库误报 12 / 防归档重入 6
- CORS 窄白名单：21 项（`Origin: null` / `chrome-extension://` / `file://` / 远程 / 局域网 全部 403）
- `test-http-endpoints.py` 23/23（含「生产 config.json 测试前后 SHA-256 一致」）
- `restore --verify` 810 条校验通过
- 真机：设置页能正常读写（用户实测）

---

## [0.5.0] - 2026-11-28

> 2026-11-28 23:52 发版（commit `61dd385`，tag `v0.5.0`）。

### 新增

- **设置页（`lib/client.js`，988 行）** —— 第一次有可视化配置界面
  - 七个配置段分三组：平时怎么用 / 备份存放位置（高危）/ 项目资料
  - **每个字段旁边一个问号**，悬浮或点击出气泡说明（`FieldLabel` 组件）
  - **路径字段带「浏览…」按钮**，直接弹系统目录选择框（`uiWorkspace.pickDirectory()`
    或桌面端的 `globalThis.__DSH_DIRECTORY_PICKER__.pick()`）
  - **数组字段带「浏览添加…」**（追加不覆盖、自动去重）
  - **「开工清单（四问五思）」折叠区**，直接在页面里编辑 `start-checklist.md`，
    保存后下次 `mem.py start` 生效（不用重启）
- **服务端本地接口（`lib/index.js`）** —— 只监听 `127.0.0.1:19527`
  - `GET /config` 读合并后的配置（默认值 + 磁盘，保留 `_comment`）
  - `POST /config` 写回（拒绝 `__proto__`/`prototype`/`constructor`）
  - `GET /checklist` / `POST /checklist` 读写开工清单（文件不存在时返回内置默认，永不 404）
  - 端口可用 `DSH_MEMORY_CONFIG_PORT` 环境变量覆盖

### 修复

- **写入失败时界面显示与磁盘不一致** —— `handleCommit` 改成返回 `Promise<boolean>`，
  四处写入口（浏览按钮、失焦提交，string 与 array 各两个）失败时回滚草稿态
- **串行写队列可能被单次失败卡死** —— `queueRef.current = task.then(() => undefined)`
- **保存开工清单后「还没有自己的清单文件」提示不消失** —— 补 `setIsDefault(false)`
- **端口被别的程序占用时错误信息误导人** —— 加 `safeJson()`，
  content-type 不是 JSON 时报「可能是 19527 端口被其他程序占用」
- **鼠标从问号移向气泡时气泡立刻收起** —— `onMouseLeave` 移到外层容器
- **`selftest` 段（37 个历史脚本名）不该给用户看** —— 分组里过滤掉

### 重大设计变更

- **配置数据不走宿主的 `settings.describe()` 了**，改成插件自己起本地 HTTP 服务。
  原因：这个宿主（dsh 0.1.7）不认第三方插件的 `Config` 声明，
  试了 10 种写法（`settings.register` / `installSection` / `export const Config` × zod
  与 schemastery / `export const name` / patch 补节点 / 最小 schema …）**全部进不了
  `describe()` 的命名空间列表**。而本插件本来就自己读写 `config.json`，
  前端直接 `fetch` 这份文件即可，零宿主耦合。

### 文档

- **`README.md` 与实际数据对齐**（一处一处核出来的，改了 15 处）
  - `六个工具` → **四个**；`mem_maint 7` / `mem_query 9` / `mem_backup 2` → **5 / 6 / 3**
  - 工具表里 **`mem_backup` 曾出现两行**（2 动作 + 3 动作）→ 删重复
  - `mem_day 16 个动作` / `mem_maint 7 个` → **3 / 5**
  - `mem_day(action="help")` → **`mem.py list`**（`help` 已在精简时删掉）
  - `mem.py alert` / `mem.py status` → **`mem.py backup status`**
  - 架构图里 `maint 7` / `query 9` / `backup 2` → **5 / 6 / 3**
  - `py-core` 列表补 `mem.py`（统一入口）和 `paths.py`（路径解析）
  - 状态：`41 个脚本 / 4264 行`、`测试 5 个` → **49 个 Python 文件 / 8015 行**、测试 **18 个**
  - 安装验证的示例输出 `模块 6 个 / 脚本 35 个` → **模块 4 / 脚本 40**
  - 示例里 `mem_day refs` → `mem.py integrity`（`refs` 早并入 `integrity`）
- **新增「拿到包」一节** —— 三种装法（`pnpm add <tgz>` / 手动解压 / `git clone`），
  并注明**包里不含用户的 `config.json`**
- **生效方式表补一行**：`package.json`（版本号 / exports / dsh 字段）改动**必须重启宿主**

> 为什么单独列：这版之前 README 里的数字全是 0.4.x 时代的，
> **装上 0.5.0 的人会看到「六个工具」「41 个脚本」——和实际对不上**。

### 发布物

- **[`dsh-memory-maint-0.5.0.tgz`](https://github.com/scrapfox149/dsh-memory-maint/releases/download/v0.5.0/dsh-memory-maint-0.5.0.tgz)**
  —— 标准 npm 包，64 个文件 / 151.5 KB，挂在本 Release 的资产里
  - 所有条目以 `package/` 开头，含 `package.json` / `lib/` / `modules/` / `py-core/` / 三份 docs
  - **不含用户的 `config.json`**（只有 `config.example.json`），升级不会覆盖配置
  - 不含 `__pycache__` / `.git` / `node_modules`
- **三种安装方式**：`pnpm add <tgz>` / 手动解压到 `node_modules/dsh-memory-maint/` / `git clone`

### 测试

**HTTP 端点：23 项全过**（`tmp/fulltest/test-http-endpoints.py`）
- 起独立 Node 实例（`DSH_MEMORY_WORKSPACE` = 临时目录 + 随机端口）
- **生产 `config.json` 测试前后 SHA-256 完全一致**
- 覆盖：正常读写、3 个危险键拒绝、参数校验、深层路径创建、1MB 超长请求、坏 JSON、
  非字符串 text、404、CORS 预检、并发写

**升级链 + 回滚：8 项全过**（`tmp/fulltest/test-upgrade-chain.py`）
- 旧版 config 的段 / `_comment` / 用户配置项在新版里都在
- 3 个有意改名单独标注：`mem_check→mem_day`、`mem_status`/`mem_alert`→并入 `mem_backup`

### ⚠ 未测项（发版后需要持续观察）

- **长时间运行的内存泄漏**（[#23](https://github.com/scrapfox149/dsh-memory-maint/issues/23)）：
  设置页反复开关、`ChecklistSection` 反复展开保存、气泡反复开关 —— **今晚没测**
  （需要连续跑几小时观察进程占用）。已知的监听器都有 `useEffect` 清理函数，但**未实测验证**。
- **真实浏览器 UI 的边界情况**：长标签、极窄窗口下气泡位置；折叠面板在
  「保存后重渲染」时是否保持展开态 —— 靠手动试过，**没有自动化覆盖**。
- **`assets` 段不能新增项目键**（[#24](https://github.com/scrapfox149/dsh-memory-maint/issues/24)）：
  每个已存在的项目能改它对应的文件夹列表，但**没法新增一个项目**。
- **桌面端 `globalThis.__DSH_DIRECTORY_PICKER__`**：用户实测能弹窗，
  但那是运行时行为，**脚本碰不到**。

---

### 已知限制

- **前端端口写死 19527**（[#25](https://github.com/scrapfox149/dsh-memory-maint/issues/25)）：
  后端支持 `DSH_MEMORY_CONFIG_PORT` 覆盖，但 `lib/client.js` 里是常量 ——
  改了环境变量，设置页会找不到接口。**要么做到，要么明确不支持。**

## [0.4.5] - 2026-11-26

### 新增

- **`mem_query hotfiles`** —— 哪些文件改得最勤（`git log` 统计）
  - `--days N`（默认 30）/ `--top N`（默认 10）/ `--json`
  - **工作区本身不是 git 仓库时，会往下找子仓库**（实测：本仓在 `tools/` 下）
  - 没有 git → 明说「统计不了」并指向 `assets`（不猜、不崩）
- **`mem_check start --full`** —— 强制展开完整四问五思

### 修复

- **库损坏 / 库不存在时不再报假绿**（这是本版最重要的一条）
  - **现象**：库文件坏了或根本没装记忆库时，`quality` 输出「✅ 内容质量没有必须处理的项」，
    `audit` 输出「审计范围：0 条」+「✅ 没有要修的」——**用户以为库好好的，实际读不到**
  - **根因**：`audit` / `health` / `people` 的 `except Exception: continue`
    把「读不到」当成「这层是空的」；`quality` 又只看 `returncode not in (0,1)`
    （**子脚本崩了退出码也是 1**），且拿不到栈（`mem_db.connect` 抛的是一句人话）
  - **修**：`except (RuntimeError, FileNotFoundError): raise`；
    `quality` 的 `err_like()` 三条都认（Traceback / `[stderr]` + Error / 任意位置的异常名）；
    **结论和退出码也认 `broken` 列表** → 「⚠ 1 项检查没跑成（audit）—— 数字不可信，先修库/脚本」
- **`check-agents` 加 `tools/*.ps1` 的 BOM + 语法校验**（issue #19）：32 项 → **38 项**
- **README 的 `DEVELOPING.md` 链接指向根目录**（文件在 `docs/` 里，点了 404）

### 改进

- **`start` 的「今天在不在动东西」判据从「git」换成三级判断**
  ```
  ① 有 last-start → 看「上次开工以来」改过的（最准）
  ② 首次（无记录） → 回落最近 24 小时
  ③ 有 git 时再叠 git status（未提交的也算"正在改"）
  ```
  **为什么换**：用户提「别人不一定是跟我们一样通过 git 来控制项目，
  就例如我们自己的激光靶解析项目就没有」。
  原来的 24h 固定窗口会漏判（昨天下午改的、今天上午看就超了）。
  **没 git 的项目（激光靶那种）只靠 mtime 也能正确判断。**
- **`since` 减 1 秒容差** —— 防止「和上次 start 同一秒改的文件」被漏掉
- **14 个检查类动作补「结论：」行**（`audit` / `signal` / `source` / `refs` / `health` /
  `agents` / `agentsmem` / `archive` / `promises` / `sample` / `weight2` / `dedup` /
  `decay` / `dream`）
  - **为什么补**：从用户角度走查时发现 29 个动作没有「结论：」行——
    **用户读完不知道是"跑完了"还是"断了"**
  - 现在每条都带真实数字，例如：
    - `health` → 「共 710 条（active 535 / stale 27 / archived 148）」
    - `dedup` → 「⚠ 20 对候选，其中 2 对关键词也重叠」
    - `dream` → 「扫了 710 条，发现 111 个值得看一眼的」

### 测试

**14 层，全绿**：

| 层 | 数量 |
|---|---|
| 冒烟 / 单元 / 新功能 / 全量 / 开关 | 41 / 30 / 20 / 42 / 14 |
| 只读性 / 数字 / 设计 / 组合 | 35 / 7 / 14 / 20 |
| 坏输入 / 输出质量 / `--json` | 19+7 / 33 / 8 |
| **极限边界**（空库·坏库·锁·1MB·5000条·emoji·注入） | **40** |
| **真实用户场景**（升级·换工作区·空格中文·没库） | **20** |
| **检查类结论行** | **14** |

### 已知问题（未修）

- **`file` 的检索偏「概念中心」**（#21）：搜「备份怎么恢复」，第一条命中的是「多跳局限」
  - 原因：bigram 重叠 × IDF 会偏向被很多条目共享的词
  - 不恶性：能搜到，只是排序不够准
- **`start` 只有文档改动时走轻路**（`expandOnDocsOnly` 默认 False）—— 设计如此，可配

---

## [0.4.4] - 2026-11-26

### 新增

- **`mem_query file` 补上查询入口**（issue #12 完成）：`mem.py file <词> [--top N] [--json]`
  - 之前它的 `__main__` 只有硬编码自测，`mem.py file README` **会忽略 README**——用户跑一次会以为插件坏了
  - 自测挪到 `--selftest`；没有 `memory-export/` 时只搜 `docs/` 并提示（`--json` 下不打印，避免污染）
- **`mem_query diag`** —— 出 BUG 时打一份**脱敏**诊断包（版本/环境/最近错误/配置），
  拖进 GitHub issue 当附件即可。token/密码 → `***`，本机路径只留最后两段
- **`.github/ISSUE_TEMPLATE/`** —— bug / feature 模板，bug 模板第一段就要求跑 `diag`
- **测试从 6 层加到 12 层**：只读性 35 / 数字正确性 7 / 设计一致性 14 / 组合 20 /
  不规范输入 26 / 输出质量 35 / bug 修复复现 13 / json 覆盖 8

### 修复（今晚抓到并修好的 5 个真 bug，全是"新装用户才会遇到"的）

1. **`dump` 在新装环境直接崩** —— `workspace/tmp/` 不存在时 `FileNotFoundError`，现在先建目录
2. **`people --json` 的 counts 少一组** —— 写死 4 个组名，和 `groups` 的实际 key 对不上（差 1），改成按实际 key 生成
3. **首次配置提醒在「轻路」永远看不到** —— 提醒写在 `heavy=True` 分支里，轻路提前 return，移到两条路都经过的位置
4. **`git status` 失败被当成「没有改动」** —— 只捕异常不查退出码，不在 git 仓库里时误走轻路；现在读不到就保守走重路
5. **`file` 在新装环境崩** —— `os.listdir(memory-export)` 没检查目录存在

### 改进

- **`backup.targets` 加三道保护**：去重 / 拒绝把工作区当备份目标（会自己同步自己）/ 只配一个时恢复文档写「未配置第二副本」
- **`--limit` 越界会说明**：「（--limit -3 超出范围 1-200，按 1 算）」，不再静默夹
- **`DSH_MEMORY_DB` 指向目录时给可读提示**，不再是 `sqlite3.OperationalError: unable to open database file`
- **`help` 加了 `file` 的意图**（「文档里提到过某个说法」）
- **`assets` 不再把 `.tgz`/`.log` 这类构建产物当"项目资产"**
- **README 去重去旧**（「六个工具」重复出现两次、架构里的动作数 13/8/5 → 16/7/8）

---

## 已知问题（未修，记着）

### 1. `file` 的检索质量偏「概念中心」

**现象**：`mem.py file 备份怎么恢复` 第一条命中的是「多跳局限」，最相关的 `memory-restore` 不在前列。

**原因**：`file` 用 bigram 重叠 × IDF × 长度归一（BM25 风格），会偏向**被很多条目共享的词**（概念中心）。
和 `hipporag` 同一个毛病（那条教训：PPR 偏向概念中心，具体操作类问题该用 `memory_search`）。

**可能的方向**（未定）：对"操作类"查询加权、或提高 `docs/` 文档的权重（用户想找的往往是文档不是记忆条目）。

### 2. `start` 在本机会永远走「重路」

**现象**：`=== 开工前 ===` 永远显示「🔧 读不到 git 状态，保守处理」，每天都展开完整四问五思。

**原因**：本机工作区**不是 git 仓库** → `git status` 失败 → 保守走重路（**这是正确行为**），
但对"想每天只看一句话"的人来说偏啰嗦。**设计上没毛病，是使用体验问题。**

---

## [0.4.3] - 2026-11-25

> 首次强提醒过时了——它还在说「工具开关改了要重启宿主」，而这版早就即时生效了。

### 修复

- **`check-agents` 加 `tools/*.ps1` 的 BOM + 语法校验**（issue #19）：
  前 3 字节必须是 `EF BB BF`、`Parser::ParseFile()` 零错误，任一不满足就报红并指名。
  平台分支（只在 Windows 跑）。现 **38 项**。
- （上面那 5 个：dump / people / 提醒位置 / git status / file）

### 改进

- **首次 `start` 的强提醒**（只提一次的那段）：
  - 「六段配置」→ **七段**（补 `assets.<项目>`）
  - 去掉「⚠ 要重启宿主」，改成「**改完即时生效，不用重启**」
  - 补一句「`mem_backup` 默认关闭 + 备份到哪只有你知道 + **要不要现在设置**」
  - 补一句「`assets` 没配就只列记忆」
- **`start` 里的项目资产段**：读配置原来只看插件根那个 `config.json`，
  而 0.4.1 起配置在**工作区** → 改成**工作区优先、插件根兜底**（和 `lib/index.js` 一致）。
  不修的话：配了 `assets` 也不显示项目资产。

### 给别人用的三条保证（这次专门核过）

| 项 | 做法 |
|---|---|
| **不污染别人的记忆系统** | 读写都走 `DSH_MEMORY_WORKSPACE`（宿主传的值）；`backup.targets` 默认**空**；`config.json` 不进包 |
| **名字是通用默认** | `config.example.json` 和代码默认都是 `DeepSeek`；只有我们自己的 `config.json` 才写「鱼」 |
| **备份默认关** | 不配 `tools.mem_backup: true` 就不注册；首次提醒里明说并询问 |

### 回归
冒烟 37 / 单元 30 / 新功能 20 / `memory-start` 自测 8 —— 全绿。仍是 **prerelease**（还有功能没补全）。

---

## [0.4.2] - 2026-11-25

> 安装后行为验收里抓出来的一个真 bug。

### 修复

- **轮询盯错了配置文件**：`configPath()` 原来只在启动时算一次。如果启动时工作区还没有
  `config.json`（新装就是这样），它盯的是插件根那个**不存在**的路径——
  用户后来在工作区建了配置，**轮询根本不认**，改了不生效、日志也不响。
  现在**每次轮询重新算路径**，路径本身变了也算一次变化。

### 新增（验收）

- `tests/` 外补了一份「安装后行为验收」：干净环境装包 → 验 14 条
  （工具数 / 默认配置 / 配置即时生效 / `mem.py` 各命令 / `--json` / `start` 的分段）。
  **干净环境 + 复制一份真库**，验完 **14/14**。

### 这一版为什么还是测试版

还有功能没补全：`#12` 差 `file` 的 `--json`、`#8`–`#11` 四个新查询、`reuse`（经验复用）。
按 2026-11-25 决定：**没补全前一律 prerelease**。

---

## [0.4.1] - 2026-11-25

> **修复一个发版级问题：升级会覆盖用户配置。**
> 0.4.0 已撤回（Release 和 tag 都删了），本版是它的修复版。

### ⚠ 升级前必做（0.3.0 / 0.4.0 用户）

**如果你改过插件目录里的 `config.json`（`agent.name` / `backup.targets` / `paths`），
升级前先把它复制到**：

```
<工作区>/tools/dsh-memory-maint/config.json
```

**为什么**：老版本把 `config.json` 打在包里，升级 = 删旧目录 + 装新包 → **你的配置会被包里的默认值覆盖**（实测：改过的名字变回打包者机器上的名字，备份路径变成别人机器上的路径）。

**从 0.4.1 起不用再手动搬**：配置固定读工作区那份，升级不会碰它。

### 修复

- **`config.json` 不再打进安装包**（`package.json` 的 `files` 去掉它，改放 `config.example.json`）
- **`loadPluginConfig()` 改成「工作区优先」**：
  1. `<工作区>/tools/dsh-memory-maint/config.json`
  2. 插件根 `config.json`（兼容老用户；**并会把它复制到工作区**，只做一次）
  3. 都没有 → 用内置默认值
- **轮询路径同步改动**，否则会出现"改了工作区那份却不生效"这种更迷惑的情况

### 新增

- **`mem_backup` 默认关闭** —— 它是救生工具（导出/恢复），但**别人的备份路径我们不知道**
  （默认 `backup.targets` 为空，跑起来什么也不做）。所以这一版起：**不配 `tools.mem_backup: true` 就不注册它**。
  其他五个工具仍是「不配 = 开」。
  判据：**这个工具默认开，会不会让新用户对着一个"什么都没配"的功能困惑？** 会 → 默认关。
- **`config.example.json`** —— 配置样例（通用默认值，**不含任何本机路径**）。复制成 `config.json` 再改。

### 验证（这次实测了升级链）

```
① pnpm add dsh-memory-maint-0.3.0.tgz
② 把 config.json 的 agent.name 改成「测试用户」，放在工作区
③ pnpm add dsh-memory-maint-0.4.1.tgz
④ 调 apply → 工作区配置还在，agent.name = 测试用户 ✅，注册 6 个工具 ✅
```

三项回归：全量 **42** / 冒烟 **37** / 单元 **30** / 新功能 **20** / 开关 **11** —— 全绿。

---

## [0.4.0] - 2026-11-25

> 这一版的主线是 **「能改的立刻生效」** 和 **「知道项目现在有什么」**。

### 新增

- **`mem_query assets <项目>`** —— 项目资产清单：扫 config.json 里 `assets.<项目>` 配的目录
  + 列库里 `project` 字段指向该项目的记忆。`--json` / `--limit` / `--selftest`。
- **`mem_check start` 里列「项目资产」**（`start.showAssets` 控制）：
  ```
  项目资产：
    dsh：126 个文件 / 239 条记忆
    某某某项目：14 个文件 / 30 条记忆
  ```
  实现上调 `assets --json` 拿数字——**扫描逻辑只有一份**（合并入口，不合并脚本）。

### 改进

- **`mem_query` 的 6 个动作支持 `--json`**（`project` / `people` / `dump` / `expand` / `hipporag` / `why`），
  接别的工具不用再解析文本。**文本模式的输出一个字都没变**，`--json` 是凭空多出来的一条路。
- **所有配置项即时生效**：`PLUGIN_CONFIG` 原来是模块加载时读一次，现在每次 `runPython` 重新读——
  `backup.exportDir` 之类改了不用重启宿主。

### 修复

- **`tools` 段改了不用重启宿主**（issue #16）。
  - `ctx.tools.register()` 返回的 **disposer** 之前一直被忽略，现在用它做真开关
  - 1 秒轮询 `config.json` 的 `mtime`（**`fs.watch` 在 Windows 上实测只触发一次**）
  - **自己写一份流水** `$DSH_MEMORY_LOG_DIR/tool-sync.log`——宿主 logger 会对内容相同的日志去重
    （`log.repeated`），"改回 true"那条会被吞掉
  - `tests/switch-test.mjs`（mock ctx，11 项）+ 加进 CI
- **`check-memory-refs` 加了负向后视**：不再把「插件内部的 `docs/CONFIG.md`」误报成工作区的
- **`project` 支持 `--decisions` / `--quotes` / `--todo`** 按子类过滤（可组合）。

### 文档

- `docs/CONFIG.md`：六段 → **七段速查**，新增 `assets` 段，**修正「`tools` 要重启」的过时说明**
- `README`：`mem_query` 7 → 8 个动作
- `mem_check help`：意图清单里加「这个项目已有什么」
- 新增 `docs/design-experience-reuse.md`（经验复用的设计笔记，还没实现）

### 测试

冒烟 **37**（+2）/ 单元 30 / 新功能 **20**（+6）/ 开关 11 —— 全绿。

---

## [0.3.0] - 2026-11-24

> 今天共 58 个提交。这一版的核心变化是**从「补功能」转向「足够好用、需要时想得起来」**。

### 新增

**体检类**
- **`mem_check start`**：开工前把清单摆到眼前，**按需展开**。
  - 有未提交的 `.py` 改动 → 完整清单 + 正在改的脚本
  - 工作区干净 → 一句话「四问可省」
- **`mem_check quality`**：把 `audit` / `signal` / `source` 压成一份可读结果
- **`mem_check integrity`**：把 `refs` / `agents` / `agentsmem` / `archive` 压成一份

**查询类**
- **`mem_query why`**：看查询里哪些词撞上了记忆的关键词（**词面重叠，不是 BM25 分数**）；
  关键词命中不足 3 条时自动补扫正文，`--full` 可强制
- **`mem_query project`**：一个项目的记忆全景（条数 / 各层分布 / 最近更新 / 待办 / 重复嫌疑）

**高级模式**
- **`mem_check daily --advanced`**：把低频动作（`health` / `weight2` / `sample`）的排障信息
  并成一个开关——平时 4 行，排障时加参数
- **有问题时自动提示** `--advanced`（没问题不提——提示本身也是噪音）

### 改进

- **`mem.py` 从 `module.json` 读分组**：原来 `GROUPS` 是手抄的、已经落后
  （13 个 `mem_check` 命令只抄了 8 个，`backup` 组整个没有）
- **支持直接用动作名**：`mem.py daily` == `mem.py check daily`
- **`mem_check` 的体检顺序**挪进 `module.json` 的 `order` 字段
- **`memory-daily` 输出从 7 段压到 4 行**：结论前置，解释挪进 `--verbose`
- **`check-agents` 按平台分流**：非 Windows 上跳过本机设施检查（标「跳过」不标「问题」）
- **`mem.py list --json`**：结构化清单，路径用**相对插件根**（不带 `C:\Users\...`）
- **`help` 分组**：常用动作列全，低频动作单独一行（`health` / `agentsmem` / `source` / `archive` / `sample` / `weight2`）
- **删掉 `mapexport` 命令**：它被 `map` 取代了（`map` 现在快照不存在时自己先导出）

### 可配置

**六段全在插件根的 `config.json`，改配置不用改代码**；每一项的说明见 `docs/CONFIG.md`。

- **`agent.name`** —— AI 的名字。默认 `DeepSeek`（通用），本机覆盖成「鱼」。
  优先级：`DSH_AGENT_NAME` 环境变量 > `config.json` > `DeepSeek`
- **`start`** —— 开工清单：`expandOnPyChanges` / `expandOnDocsOnly` / `timeoutSeconds` / `showTodoCount` / `checklist`
- **`start-checklist.md`** —— 四问/五思写在文件里（`##` 是分组、`>` 是不打印的说明），可换成自己的规则
- **`selftest.legacy`** —— 35 个老脚本的白名单（它们不需要 `--selftest`）
- **`backup.targets`** —— 备份目标：配 1 个就备一份，配 N 个备 N 份，空则回落默认两个
- **`backup.exportDir`** —— 导出去向，默认 `workspace/memory-export`
- **`paths`** —— 本机设施（归档 / 快照 / 历史 / 日志）。**没配就跳过，不算故障**
- **`tools`** —— 6 个工具逐个开关，不配=全开
- **`skipIf`** —— `module.json` 的 `commands` 可声明「什么环境下不该跑」（目前 `ci`）

**生效方式**：Python 脚本**立即生效**（每次子进程重读）；
`lib/index.js` **要重启宿主**——这是已知缺陷，见 issue #16。

### 工具链

- **B 方案：白名单外的脚本必须自带 `--selftest`**
  - `config.json` 的 `selftest.legacy` 登记 35 个老脚本
  - 冒烟会跑 `--selftest` 并验**输出里有没有「自测」字样**
    （只看退出码会让不认参数的脚本蒙混过关）

### 修复

- **`memory-daily` 漏了「结论：」行** —— 压缩输出时删掉的，有 todo 时冒烟会判失败
- **冒烟结果行的总数** —— 改用 `passed + failed`；原来用 `len(CHECKS)`，白名单外脚本执行两次时账对不上
- **`mem.py` 缺 `import os`** —— 算相对路径时 `NameError` 被 `except Exception` 吞掉，静默退回绝对路径
- **`paths.py` 的 workspace 标志物撞全局目录** —— `.dsh-meow` 命中 `~/.dsh-meow`（meow-memory 的状态目录）、
  `AGENTS.md` 命中 `~/.dsh/AGENTS.md`（全局约定）。**改成只认「装着库的」 `.dsh-meow/memory.db`**
- **`lib/index.js` 没传 `DSH_MEMORY_WORKSPACE`** —— Python 侧从 `__file__` 往上找，算出错误的根
- **`lib` 的 `findWorkspace()` 往上找是死路** —— 插件在 profile、工作区在别处，没有上下级关系。
  改成 `cwd` → 往上找 → `~/.dsh-meow/window-index.json` 三级兜底
- **`mem.py` 丢掉 `module.json` 的 `args`** —— `mem.py clear` 跑成了不带 `--clear-errors` 的脚本，
  **只打印告警、根本没清**
- **测试污染生产日志** —— 「损坏库」那组把 342 条假异常写进了 `state/errors.jsonl`；
  改成写自己的临时目录
- **「有警告」被记 FAIL** —— `daily` / `quality` / `integrity` 有 todo 时故意返回 1，
  但 `lib` 只看退出码。改成**只要 stdout 里有「结论：」就算跑完了**
- **`audit` 只看前 40 条** —— 74 条建议里后面的看不见，加 `--all`

### 文档

- **新增 `docs/CONFIG.md`**（写给 AI 的可配置项说明）：六段的默认值、生效方式、用户会怎么问。
  `mem_check help` 里也加了摘要 —— **AI 第一次运行就能知道有这些可配置**，不用读源码、不用猜。
- **新增 `docs/ROADMAP.md`**：施工图；**权威入口是 GitHub issue #8~#16**（状态可查、可关闭）。
- **新增 `tests/README.md`**：四个测试脚本各管什么、怎么跑、三条约定（结论行 / 自己的日志目录 / 不写死数量）。
- **README 写清与 `meow-memory` 的分工**：它管「记忆怎么活」，本插件管「记忆健不健康」。
- **`AGENTS.md` 加 §6.0 日常入口**：`mem.py daily` 这一层，不用记脚本路径。
- **文档归位**：`CONFIG.md` / `DEVELOPING.md` / `ROADMAP.md` 移进 `docs/`（插件根 12 文件 → 9）。


## [0.2.0] - 2026-11-23

### 修复

- **`check-memory-refs` 的永久假红**：原来把记忆正文里的**模板占位符**当成真引用
  （`tools/xxx.py`、`docs/<名字>.md` 这类），报了永远修不好。现在跳过 `xxx` / `*` / `<` 的项。
  修完：46 个引用、**0 个失效**。
- **三条记忆里的 `proxy-control.py` 路径写错**（记成了 `tools/` 下，实际在工作区根目录）：
  已改正措辞。其中一条本身就是在讲"别写成 tools 下的路径"，改成了不出现完整路径的描述。

### 说明

- 「归档条目的旧路径不再报警」这条其实 **2026-11-19 就改好了**（`load(status="active")`），
  只是 CHANGELOG 待办忘了勾——本次一并确认。

---

## [0.1.0] - 2026-11-23

首次纳入版本管理（Git）。功能与架构是此前陆续建成的，此次作为一个基线版本。

### 功能

**记忆库维护**
- 去重（`memory-dedup`）、衰减（`memory-decay`）、变更日志（`memory-changelog`）
- 体检（`memory-health`）、审计（`memory-audit`）、日报（`memory-daily`）

**救生圈（不依赖插件即可运行）**
- `memory-export`：把整个记忆库导出为格式无关的 Markdown + JSON
- `memory-restore`：从导出重建库（`--verify` 演练，拒绝覆盖活库）
- 两者自包含，插件坏掉时从归档拷出来照样能跑

**索引与图谱**
- `memory-index`（按 project/层分组，一条一行）
- `memory-timeline`（按天）、`memory-map`（topic 为枢纽）、`memory-map-export`（全量快照）

**检查类**
- `check-agents`（28 项：本文件声明的任务/路径是否真实存在）
- `check-memory-refs`（扫记忆里引用的 `tools/ docs/ art/` 路径是否存在）
- `check-agents-memory`（AGENTS 规则 ↔ 记忆库对照）
- `memory-signal-check`（importance 越级）、`memory-source-check`（提到他人但没标来源）
- `memory-weight-check2`、`memory-promises`（带期限的约定）、`memory-archive-check`

**检索类**
- `memory-expand`（1 跳关系展开）、`memory-hipporag`（多跳 PageRank）
- `memory-file-search`（直接检索源文件）

### 架构

- **Python 自包含**在 `py-core/` + `modules/`；`lib/index.js` 只做工具注册与转发
- **契约层** `py-core/mem_db.py` 统一库访问，其他脚本不得直连 SQLite（`export`/`restore` 除外，见「救生圈」）
- `py-core/decay.py`、`py-core/text.py` 收拢此前散落多处的重复逻辑（衰减公式曾 3 处不一致）
- `modules/` 分 **feature**（check/maint/query）/**observe**（status/alert）/**backup**（rescue）三层

### 工程约定

- 脚本路径不写死相对层数，**向上找标志物**（`py-core/` 存在即项目根）
- 计划任务用 `pythonw.exe` 启动，避免每次弹窗
- 改工具后必须**全量测试**：正常 + 异常 + 边界，缺数据的自己造

---

## 待办（下次动这个插件时）

- [x] ~~检查类工具「会不会一直红」的自检~~ ✅ 2026-11-23（见 0.2.0）
- [ ] **注入相关度门槛**：在 `meow-memory` 那边（不是本插件）的 `keywordHitScore` 只判 `raw > 0`，
      一个泛词命中就注入。本插件帮不上，记在这里以免混淆。
- [ ] **关键词质量**：本插件不生成关键词（`memory_remember` 走宿主侧），质量取决于调用者怎么写。
- [ ] **两条「本机环境」记忆内容重复**：`0mwta8rgx` 与 `0mwta90vs` 都是"五条环境要点"，
      择一保留、另一条归档。
