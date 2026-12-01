# dsh-memory-maint

给 **DSH 记忆库**做维护的一套工具：**体检、去重、衰减、检索、备份**。

> 40 个 Python 脚本 · **4 个工具 / 17 个动作** · 带可视化设置页
> 逻辑全在 Python，Node 层只做工具注册与转发。

---

## 为什么做这个

记忆库就是一个 SQLite 文件，跑久了会积出这些问题：

- 同样的内容被记了好几遍
- 该褪色的旧条目还占着检索位
- 记忆里引用的文件路径早就没了
- 重要性标得不对（该 4 的标成 1，或者反过来）
- 有约定带了期限，到点了没人提醒

一条条手动查太慢。所以做成一套**跑一条命令就出结论**的工具。

## 一眼看效果

**发现问题时**（🔗 两个文件引用失效）：

![mem_day 发现问题](docs/mem-check-found.png)

**一切正常时**：

![mem_day 全绿](docs/mem-check.png)

## 设置页（可视化配置）

插件自带一个设置页，在 **DSH 设置 → 记忆维护**：

- **七个配置段分三组**：平时怎么用 / 备份存放位置（改错会丢备份）/ 项目资料
- **每个字段旁边一个问号**，鼠标悬浮或点击出说明
- **路径字段带「浏览…」**，直接弹系统目录选择框
- **数组字段带「浏览添加…」**（追加不覆盖，自动去重）
- **「开工清单（四问五思）」折叠区**，直接在页面里改 `start-checklist.md`，
  保存后下次 `mem.py start` 生效（**不用重启**）

> 实现上不走宿主的 `settings.describe()` —— 这个宿主的 settings 服务不认第三方插件的
> `Config` 声明（试了 10 种写法）。改成插件自己起一个只监听 `127.0.0.1:19527` 的
> 本地 HTTP 接口，前端 `fetch` 它。
> **端口固定 19527**：前端是 classic script，拿不到后端配置，所以没有提供「改端口」的开关
> （给了也只能改一半——改了后端、前端就连不上）。

---

`mem_day`（不传参数就是日常体检）：

```
=== 日常体检（memory.db）===

今天该做的（1 件，按优先级）：
  🔗 2 个文件引用失效
     → 跑 `mem.py integrity` 看是哪些记忆指向了不存在的文件

不用管的：
  · audit 建议修 28 条 —— 都是「偏长」这类，不影响检索
  · 告警里的降级 60 条 —— 缺列补 None，是正常现象
  · signal 26 条 —— 长文没命中信号词表，多数是语义重要但措辞不同

其他：插件自检 模块 4 / 本次无新异常

结论：⚠ 1 件事要做
```

**刻意分成三区**：该做的 / 不用管的 / 其他。
把"提醒"和"问题"分开，避免报警疲劳——**修不好的东西不进日报，否则人会对警告脱敏**。

## 四个工具，一句话各管什么

| 工具 | 一句话 | 动作数 |
|---|---|---|
| `mem_day` | **日常**：开工提醒（`start` 支持 `--full`）/ 今天该做什么 / 到期约定 | 3 |
| `mem_maint` | **整理**：冲突查重、僵尸筛查、引用完整性、写作质量、**归档**（唯一能改库的） | 5 |
| `mem_query` | **查**：项目全景、1 跳关联、时间回溯、文件检索、项目资产 | 6 |
| `mem_backup` | **备份 / 恢复 / 自检 / 告警**：导纯文本、重建库、模块与契约层自检、诊断包 | 3 |

**`mem.py <动作名>` 可以直接写**（`mem.py daily` == `mem.py day daily`）——不用记它在哪个工具下。

> **`conflict` 的边界（写死在预期里）**：它做的是**基于字面信号**（共享稀有词 + 否定/转折词）的
> 确定性轻量排查，**不调用 LLM，也不覆盖「无否定词的纯数值冲突」**。
> 两条陈述只是取值不同（比如同一个配置写了两个不同路径）而没有任何否定/转折措辞时，它不会报——
> 那种要靠人读。记住这条，就不会把「0 冲突」当成「一定没矛盾」。

**忘了动作名**：跑 `mem.py list`——按分组列出全部动作与脚本路径。

**AI 看到的不是 17 个名字，是 4 个工具**——每个工具的 `action` 参数有 `enum`，动作名在里面选，不用背。

## 配置（七段，改完即时生效）

配置在 **`config.json`**，默认位置是**你工作区的** `tools/dsh-memory-maint/config.json`
（**不放在插件包里**——那样升级会把你的配置覆盖掉）。

```
agent.name       AI 的名字（默认 DeepSeek）
tools.<工具名>   开关（配 false = 关掉，1 秒内生效）
assets.<项目>    项目资产要扫哪些目录
backup.targets   备份放哪几处
backup.exportDir 导出到哪
start.checklist  开工清单（可换成你自己的规则）
paths.*          本机设施路径（没配就跳过）
```

⚠ **`mem_backup` 默认是关的**：它是救生工具（导出/恢复），但**备份到哪只有你知道**——
默认 `targets` 为空时它跑起来什么也不做，反而像坏了。要用就配 `tools.mem_backup: true`。

细节见 [`docs/CONFIG.md`](docs/CONFIG.md)。

## 和 meow-memory 的分工

本插件**不重复造记忆的读写**——那是 [`meow-memory`](https://github.com/Phant0Meow/dsh-meow-memory) 的事。我们管的是**「记忆健不健康」**：

| 功能 | `meow-memory`（本体） | 本插件 |
|---|---|---|
| **存 / 改 / 归档** | ✅ `memory_remember` / `memory_update` | ❌ 不重复造 |
| **检索** | ✅ `memory_search`（BM25 + 自动注入） | ✅ **增强**：`why`（为什么命中）/ `expand`（关联展开）/ `recall`（时间回溯）/ `file`（文件式检索）/ `assets`（项目资产） |
| **项目视角** | ✅ `memory_project`（注入给模型的格式） | ✅ `project`（**统计视角**：条数 / 分布 / 最近更新 / 待办 / 重复嫌疑） |
| **体检** | ❌ | ✅ `mem_day` **3 个动作** |
| **维护** | ✅ `memory_dream`（只整理**当前窗口**） | ✅ `mem_maint` **5 个**（含 `archive`，是唯一能改库的） |
| **备份** | ❌ | ✅ `mem_backup`（**自包含救生圈**，插件坏了也能跑） |
| **告警 / 自检** | ❌ | ✅ `mem_backup`（status / diag） |

**一句话**：本体管「记忆怎么活」，本插件管「记忆健不健康」。

### 关于七层结构（血统说明）

**七层 `soul / user / project / fact / lesson / topic / rules` 及其全部列，是 `meow-memory`
原版自带的 schema —— 本插件没有改动过任何表结构，一次都没有。**

（核实方式：本地 `meow-memory/lib/index.js` 的 `SCHEMAS` 里就定义了这七张表；
那些看起来像扩展的列 `project` / `subcategory` / `corrected` / `goal` /
`editHistory_infoFrom` 全在里面；同一文件的 `ALTER TABLE ... ADD COLUMN` 是它自己升级时跑的。
本仓库里搜 `ALTER TABLE` / `ADD COLUMN`，各 0 处。）

**本插件原创的是「怎么用它」**：

| 我们加的 | 在哪 |
|---|---|
| **分层使用规则**（11 条：选层、字数上限、关键词数量、原话必须保留措辞……） | `docs/memory-writing-rules.md` |
| **治理层**（写作质量审计 / 信号词 / 引用校验 / 冲突查重 / 长期未访问 / 归档闭环） | `mem_maint` 的 5 个动作 |
| **开工仪式与资产盘点** | `mem_day` 的 `start` / `assets` |
| **自包含救生圈**（不依赖插件和宿主，也能导出与重建） | `mem_backup` |
| **检索增强**（`why` 为什么命中 / `expand` 关联展开 / `recall` 时间回溯 / `file` 文件式检索） | `mem_query` |

**对外表述建议**：
> 兼容 `meow-memory` 的七层 SQLite 结构，在其上扩展了自研的写作规则、治理体系与检索协议。

**这样写不是谦虚，是别把上游的能力算成自己的。**

**「查」这一类**是 `mem_query` 的 6 个：`project`（项目全景）/ `expand`（1 跳关联）/ `recall`（时间回溯）/ `file`（**文件式检索**）/ `assets`（项目资产）/ `why`（为什么命中）/ `dump`（导出）/ `people`（人物）/ `assets`（项目资产）/ **`why`（为什么命中）** / **`project`（项目全景）** / **`hotfiles`（哪些文件改得最勤）**。

忘了动作名就跑 `mem.py list`——按组列出全部 17 个动作。

## 遇到问题怎么办

### 先看一眼自检输出

```bash
mem.py status
```

它会打包 **版本 / 环境 / 最近错误 / 运行流水 / 配置（已脱敏）**——
**脱敏**：token / 密码 / 密钥 → `***`；**本机路径只保留最后两段**（看不到你的用户名）。

它打印模块 / 脚本 / 契约层 / 记忆库四层状态和最近告警。**本机路径都在你屏幕上，贴之前自己扫一眼**。

### 往哪发

| 方式 | 适合 |
|---|---|
| **[提 Issue](https://github.com/scrapfox149/dsh-memory-maint/issues/new/choose)** | 行为不对、报错、跟文档不符——**模板会提示你贴 `diag`** |
| **邮件 `scrapfox149@foxmail.com`** | 不方便公开的（涉及你自己的数据） |

提 Issue 时**把 `mem.py status` 的输出贴上去**就行（记得先扫一眼有没有不想公开的路径）。

### 想直接看错误

```bash
mem.py status   # 模块 / 脚本 / 契约层 / 库，连不连得上 + 最近的告警
```

## 架构

```
lib/index.js          控制层：发现模块 + 注册工具，不含任何业务逻辑
modules/
  feature/            逻辑层
    check/              mem_day    3 动作
    maint/              mem_maint    5 动作
    query/              mem_query    6 动作
  observe/            观察层
  backup/             救生层（有意自包含）
    rescue/             mem_backup   3 动作
py-core/              基础层
  mem.py                统一入口（按 module.json 分发，`mem.py <动作名>`）
  mem_db.py             连库 / 探列 / 缺列补 NULL / 状态计数 / 写日志
  decay.py              衰减公式（max(0) 写死，以后不可能漏）
  text.py               分词 / Jaccard / 关键词集合
  out.py                输出格式（title / section / item / action）
  paths.py              路径解析（工作区 / 插件根 / state 目录）
```

**层间规矩**

- 控制层只认 `module.json`，**不知道任何业务逻辑**
- 逻辑层不许依赖观察层
- 基础层谁都能用，它不依赖任何人
- **救生层有意自包含**：不依赖契约层，插件整个坏掉也能跑

## 设计原则

1. **一个职责只有一份实现** —— 衰减公式曾经散落在三个脚本里、三种写法，一天内出过两次不一致；现在收在 `py-core/decay.py`，改一处就够
2. **调用单行道**：Node → Python，Python 不回调
3. **数据通路唯一**：所有库访问走 `py-core/mem_db.py`（`export`/`restore` 例外，见下条）
4. **保命工具不依赖被保对象**：`memory-export` / `memory-restore` 自包含，随备份归档一起存，插件坏了也能从导出重建整个库
5. **检查不能「永久红」**：修不好的问题（比如已归档条目里的旧路径）不进日报

## 状态

- **49 个 Python 文件 / 8015 行**（modules 43 + py-core 6）
- **4 个工具 / 17 个动作**（2026-11-28 从 6 个 42 动作精简）
- 测试在 `tests/` 里另有 18 个脚本
- 已装进 desktop profile，当前 **0.5.0**

## 开发

改代码前先读 [`docs/DEVELOPING.md`](docs/DEVELOPING.md) —— 里面有架构细节、加东西的流程、测试清单，**和十三个踩过的坑**。

版本历史见 [`CHANGELOG.md`](./CHANGELOG.md)。

## 可配置项

七段配置全在 `config.json`（默认放工作区的 `tools/dsh-memory-maint/`，**升级不丢**）（AI 名字 / 开工清单 / 工具开关 / 备份路径 / 本机设施 / 导出去向），
**改配置不用改代码**。每一项的说明、默认值、常见问法见 **[docs/CONFIG.md](docs/CONFIG.md)**。

跑 `mem.py list` 也能看到全部动作——**AI 第一次运行就能知道有这些可配置**。

## 安装

**前置**：先装 [`meow-memory`](https://github.com/Phant0Meow/dsh-meow-memory)——本插件维护的是它的库。

### 推荐：用宿主自带的「+ 添加插件」

> **⚠ 本插件还没上内置插件市场。** 在「插件市场」标签页里**搜不到**它，
> 要走下面这个「自己填地址」的入口。

**不用命令行，也不用手改任何文件。**

1. DSH 里打开「**插件**」页 → 右上角「**+ 添加插件**」
2. 在输入框里填**下面任一形式**：
   - **本地 `.tgz` 路径** —— 从 [Release](https://github.com/scrapfox149/dsh-memory-maint/releases) 下的那个文件
   - `github:scrapfox149/dsh-memory-maint`
   - 仓库地址 `https://github.com/scrapfox149/dsh-memory-maint`
3. 点「安装」→ **重启宿主**

**为什么这样最省事**：宿主自带 `@deepseek-ai/dsh-plugin-manager`，
它会读包里的 `dsh.bundle` 字段，**自动把包名写进 `dsh.profile.bundles`**。

**手改 `package.json` 容易漏** —— 漏了就是 `unbundled`：装了但没装配，
**日志里连一行记录都没有**，看起来像插件根本没加载。

**卸载也走这里**：点进插件详情页 → 右上角红字「卸载」。
（实测比手改干净：`dependencies`、`bundles`、插件目录三处一起清，顺序不乱。）

---

### 兜底：手动装（离线 / 老版本宿主 / 要脚本化）

**什么时候才走这条**：

- 宿主版本老，没有「+ 添加插件」入口
- **管理页装到一半失败**（它内部跑 `pnpm add`，会重新解析整个 profile 的依赖 ——
  **profile 里别的插件需要墙外网络时，两个源都连不上就失败**；而且 `pnpm` **不读系统代理**）
- 你要脚本化 / 批量装

**① 把包装进去**

| 你的环境 | 怎么装 |
|---|---|
| 有 pnpm / npm | `pnpm add <路径>/dsh-memory-maint-0.5.1.tgz` |
| 没有包管理器 | 解压 → `package/` 里整个放进 `~/.dsh/profiles/desktop/node_modules/dsh-memory-maint/` |

**包不含你的 `config.json`**（只有 `config.example.json`）—— 升级不会覆盖你的配置。

**② 改 profile 的 `package.json`**（`~/.dsh/profiles/desktop/package.json`）

```json
{
  "dependencies": {
    "dsh-memory-maint": "file:./node_modules/dsh-memory-maint"
  },
  "dsh": {
    "profile": {
      "bundles": ["@deepseek-ai/dsh-base", "...其它", "dsh-memory-maint"]
    }
  }
}
```

三条注意：

> ⚠️ **`bundles` 是有序数组，不要打乱顺序**（`@deepseek-ai/dsh-base` 必须在第一个）。
> 缺失时**只追加到末尾**。

> ⚠️ **必须用 `file:` 协议**。写版本号（如 `"0.2.0"`）会被当成 registry 包，
> pnpm 去 npm 上找、找不到，**整个 `pnpm install` 失败** —— 而且症状看起来像"新插件有问题"，
> 实际是这条埋的雷。

> ⚠️ **别把 `file:` 指回 `node_modules` 内部**。`node_modules` 是 pnpm 的托管目录，
> 后续装删其它插件时可能被清掉。更稳的是在 profile 下建 `local-plugins/dsh-memory-maint/`
> 存解压包，写 `"file:./local-plugins/dsh-memory-maint"`。

> ⚠️ **宿主跑着 `dshm`（插件管理器）时会 2 分钟内重写 `bundles`**（按 `userDisabled` 状态）。
> 手改完如果没生效，用插件管理器启用一次，别反复手改。

---

### 装完之后：让改动生效

| 改了什么 | 怎么生效 |
|---|---|
| Python 脚本（`py-core/`、`modules/`） | **下次调用即生效**（每次都是新进程） |
| `lib/index.js` | **必须重启宿主**（desktop 版只能人工重启） |
| `package.json`（版本号 / exports / dsh 字段） | **必须重启宿主** |

### 验证装好了没有

调 `mem_day status`，应该看到：

```
=== dsh-memory-maint 自检 ===

模块 4 个 / 脚本 40 个
  ✅ backup   rescue   mem_backup   命令 3 / 脚本 2
  ✅ feature  check    mem_day      命令 3 / 脚本 16
  ✅ feature  maint    mem_maint    命令 5 / 脚本 9
  ✅ feature  query    mem_query    命令 6 / 脚本 13

契约层: ✅ py-core/mem_db.py
维护规范: ✅ docs/DEVELOPING.md
记忆库: ✅ memory.db（...）
```

看不到这行就是没装好——**别用"没报错"当装好了**。

## 依赖

- **`meow-memory`**（记忆库本体）—— 本插件的全部工具都读写它管理的那份 SQLite；
  没有它，这套维护工具**没有对象可维护**。两者是「库」与「维护工具」的关系，不是替代关系
- Python 3.10+（默认取宿主运行时自带，可用 `DSH_MEMORY_PYTHON` 覆盖）

## 许可

**GNU Affero 通用公共许可证 v3.0（AGPL-3.0）**，Copyright (C) 2026 scrapfox149。

| 允许 | 要求 |
|---|---|
| 使用、修改、分发、**商业使用** | **改了就要开源**；**部署成网络服务也要开源** |
| | **必须保留版权声明与作者署名** |

选这个是为了**防止被闭源垄断**——谁想改头换面据为己有，就得公开源代码。
详见 `LICENSE`。
