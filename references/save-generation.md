# 直接生成存档（save-generation）—— 可行性分析 & 路线图

> 问题：能不能不走游戏内编辑器，直接用程序**生成一份「包含所有需要的东西」的存档**？
> 例如：新世界 = 地形/建筑 + 触发器 + 脚本组件（Lua）+ 各种配置，一次写盘、游戏里直接能打开玩。
>
> 结论先说：**能，但要分层看**。最现实的是「**克隆现有世界当模板 → 换填空件**」；
> 能不能「纯文本生成」取决于存档到底是什么格式——用 `scripts/probe_world.py` 一跑就知道。

---

## 0. 我们知道的事实（已确认）

- 用户数据根：`%APPDATA%\miniworddata110\`
  - `data\worlds\w<owid>\` —— 地图存档本体（结构未细看）
  - `data\w<owid>\ugc\scene\logic\components\scripts\` —— 开发工程里的脚本组件：
    - `*.script` = ZIP（含同名 .script + desc.json），**带加密标志**（之前判断「不能直接写」，但没细查是 ZipCrypto 还是假标志）
    - `*_temp\*.script` = 明文 Lua 草稿（编辑器不读它）
    - `desc.json` = `{"id":"...","displayName":"世界组件2","type":11,"scriptSrc":3,...}`
  - `data\` 顶层还有 `account / arcamera / backups / cachetrunk / customai_offical / custommodel / custommodel_equip / custommotion / custompic / customui / http / mmkv?` 等
- 世界在游戏里显示的名字、列表顺序、缩略图等信息存哪——**未知**（这就是 probe 要查的「世界注册表」）。
- 官方没有存档格式文档（整个游戏都没文档）。

---

## 1. 四档路线（从最现实到最不现实）

### 档 A：克隆/模板法（现实可行，工作量最小）
把现有的一个世界（连同 `data\w<id>\` 开发工程）**整份复制** → 生成新 id → 改世界名 → 注册进世界列表 → 改里面的脚本 `.lua`。
- 需要的答案：世界注册表在哪（probe_world.py registry）；id 规则（`w` + 数字串=用户 id？还是世界 id？）；世界名/缩略图存哪个文件。
- 得到的效果：一个「改改名字就是新存档」的**存档模板机制**；配合 mwctl 的 `跑脚本` 把 `.lua` 自动灌进新世界 → 就是「生成存档」。
- 失败点：如果世界注册表是加密/MMKV 二进制且无法伪造 → 可以不注册：直接覆盖一个已有「占坑世界」的内容（换掉 worlds 目录里的文件），绕过注册。

### 档 B：SQLite / JSON / 明文直写（中等，看运气）
若 probe 发现 `worlds\<id>\` 里是世界数据库（SQLite）或 JSON/明文：
- SQLite：用 Python `sqlite3` 直接读表结构 → 生成/插入行（方块、实体、出生点、玩家数据、脚本组件记录……）→ 直接得到一份新存档。
- JSON/明文：改字段同理。
- 这是「**真正的程序化生成存档**」：可以写 `worldgen.py`，由一份描述文件（比如 JSON）生成世界。
- 难点：得看懂 schema 的语义（字段名往往缩写/私有），需要对照「改前/改后」做差分。

### 档 C：游戏内程序化生成（现在就能做，但吃 API）
先有存档（档 A/B），再在 Lua `OnStart()` 里用已知 API 批量生成内容：
`GameObject:CreatePrefab(ObjType.Mob, 3400, x, y+1, z)`、`Actor:SetAttr`、`GetComponent("HP")`、`PushCustomEvent`、`DoTaskInTime`/`DoPeriodicTask`……
- 优点：零逆向，马上能写。
- 缺点：只能生成 Lua API 暴露的东西（目前确认的就上面这些）；地形/方块改动 API 还没探到。

### 档 D：从零造私有二进制（不推荐）
如果存档是私有二进制 + 校验/加密且没有明文层：完整逆向成本 ≈ 逆向半个游戏 → 放弃这条，退回档 A（克隆法总能走）。

---

## 2. 用 probe_world.py 先摸清 3 件事

```powershell
python probe_world.py               # = tree + registry + sqlite + scripts 全跑
python probe_world.py tree          # 存档目录树 + 每个文件的 magic（SQLite/ZIP/JSON/hex…）
python probe_world.py registry      # 世界列表/注册表候选 + 世界 id 被谁引用
python probe_world.py sqlite        # 所有 SQLite 文件的表结构（表名、行数、列名、前几行）
python probe_world.py scripts       # 脚本组件目录 + .script 的加密标志/空密码测试
```

### 输出怎么读

| probe 输出 | 含义 | 对应档 |
|---|---|---|
| `worlds\w…\` 里出现 `SQLite` magic 文件（*.db / *.dat 开头 `SQLite format 3`） | 存档就是 SQLite → 可直读直写 | **B** |
| `worlds\` 里是 `JSON?` 文本文件 | 存档是明文 → 最好 | **B** |
| `worlds\` 里全是 `hex:…` 私有二进制 | 只能克隆不能造 | **A**（模板法） |
| `registry` 搜到某个 json / sqlite / mmkv 文件引用了世界 id | 那就是世界注册表（改它/复制条目即可新增世界） | **A** |
| `registry` 什么都没搜到 | 游戏靠扫描 `worlds\` 目录列出世界（那最简单：复制目录即可） | **A** 更简单 |
| `scripts`: `.script` 的 entry 是 `ENCRYPTED(flag=1)` 且空密码读失败 | 脚本文件不能直接造 → 新世界脚本仍用 mwctl「导入 .lua」自动灌（已有） | A + mwctl |
| `scripts`: 空密码能读 / 未加密 | 可以直接写 `.script`（ZIP 重打包）→ 脚本也免导入 | **A+** |

---

## 3. 落地步骤（探明后我要写的 `worldgen.py`）

1. **存档模板**：挑一个干净的「底图世界」——把 `data\worlds\w<id>\` 与 `data\w<id>\` 打包成模板（或直接原地复制成新 id）。
2. **改名**：修改世界名（找注册表/名字字段）；缩略图随意或复用。
3. **脚本注入**：
   - `.script` 可写 → `worldgen.py` 直接把 `*.lua` 打成 `.script` 写入；
   - 否则 → 用 `mwctl.py` 在该世界里 `跑脚本 <lua>` 自动导入保存（已实现）。
4. **内容生成**：如果存档是 SQLite / JSON → 按 schema 生成/修改数据；否则用 Lua `OnStart()` 的 `CreatePrefab` 等 API 生成。
5. **打包分发**：把生成好的 `worlds\w<new>\` (+ `data\w<new>\`) 压成 zip = 一份可分享的存档包；写个导入脚本解压回 `%APPDATA%` 即可。

---

## 4. 周末检查清单（5 分钟）

1. 游戏先开着（任意世界加载过即可）→ `python probe_world.py`
2. 把输出整段贴回给 AI（特别是 `registry` 和 `sqlite` 两段 + `scripts` 段）
3. 想清楚"我需要的东西"具体清单（地形？建筑？触发器？Lua？模型？），AI 按这份 probe 结果分类到 档 A/B/C，给 `worldgen.py` 的设计稿。

> 提醒：probe_world.py 是纯只读（用 `mode=ro` 打开 sqlite），不会动存档；但**动手做克隆/改存档前先备份** `%APPDATA%\miniworddata110\data\worlds\`。

---

## 5. UGC 3.0 工程路线：「本地造工程 → 进游戏云同步 → 调试 → 发布」

思路（用户提出）：不走游戏内编辑器，直接生成一份本地 UGC 3.0 工程（参数、资源文件全齐）→ 进游戏被识别/云同步 → 在游戏里试玩调试 → 直接发布。这条路的本质 = 档 A（克隆模板）+ 云同步。

**工程的物理位置（已知）**
- 开发工程：`%APPDATA%\miniworddata110\data\w<id>\`（下称 dev project；`ugc\scene\...`、`ugc\logic\...` 都在里面）
- 世界存档：`%APPDATA%\miniworddata110\data\worlds\w<id>\`
- 资源缓存（全局）：`data\custommodel\`、`custommodel_equip\`、`custommotion\`、`custompic\`、`customui\`、`customai_offical\` —— 是全局的还是随工程走的，要实测。

**拆解成 4 个要验证的点**
1. **结构**：`ugc\` 里到底有哪些目录（scene / logic / 触发器 / 模型贴图引用 / 参数配置 json…）
   → `python probe_world.py ugc --name <世界显示名>`（列出 ugc 完整结构、所有小 json/cfg 的内容、sqlite、以及 id/名字被谁引用）
2. **被游戏认出来**：世界列表/注册表 = 哪个文件（json/sqlite/mmkv），克隆一个工程后能不能出现在游戏「我的世界/本地世界」里
   → `snapshot` → 游戏里改世界名 / 新建一个世界 / 进一次世界 → `diff`，命中的文件就是注册表/名字字段
3. **云同步**：进游戏后游戏是否自动把本地新世界当「本地存档」上传/合并；云端与本地冲突怎么算；同步队列/缓存文件是哪些
   → 同样 `snapshot` → 在游戏里切到云端世界列表/退出重进 → `diff`
   → ⚠ 云同步 ≠ 发布：发布一般还有游戏内的「发布」按钮 + 官方审核，这一步不必绕（工程能在游戏里打开调试就达到目的）
4. **资源**：模型/贴图/UI 是跟着工程走还是在全局 `custom*` 里 → `ugc` 里若没有，就把全局资源目录也一起复制；复制后进游戏实测能否识别

**周末实验顺序（全部先备份 `data\` 与 `data\worlds\`）**
```powershell
python probe_world.py ugc --name <测试世界名>
python probe_world.py snapshot
# → 在游戏里：改一下世界名；新建一个世界；进一次世界再退出（触发同步）；切一下云端/本地列表
python probe_world.py diff
```
- diff 命中 `*.json` / `*.db` / `*.cfg` → 世界注册表 / 名字字段就在那里；
- 命中的是缓存/队列文件 → 云同步机制的落点；
- 之后做**克隆实验**：把 `data\worlds\w<id>\` 与 `data\w<id>\` 各复制一份、改成新 id（或覆盖一个占坑世界），进游戏看能不能打开 → 能打开就说明「档 A 模板法」成立，`worldgen.py` 只要负责：复制模板 + 改字段 + 塞 `.lua`（或直接用 mwctl 灌脚本）+ 改资源引用。
---

## 6. 硬事实：来自《海贼王生存》迁移研究（2026-12-13~22，客户端 1.53.1）

> 另一位 AI 与用户做的六轮克隆实验，把「存档身份层」摸清了。以下直接改写上面的路线（尤其是档 A 克隆模板）。

**① 世界 ID = 高 32 位计数器 + 低 32 位账号 UIN**
- `wdesc.fb` 的 `[00]` 字段是 8 字节世界 ID；目录名 `w<十进制>` 必须**等于**这个值。
  - 例：`0x4BE7_<UIN 的十六进制低32位>` → `w<owid>`（一份 1.53 时代的原档，高 32 位 `0x4BE7`）
  - 低 32 位 = 当前账号 UIN 的十六进制（把十进制 uin 转 16 进制就能对上）；高 32 位是自增计数器（0x4BE7→0x4BE8→0x4BE9→0x4BEB…）
- **只改目录名不改 `wdesc.fb[00]` → 游戏直接忽略该目录**（副本"压根不出现"的根因）；两个目录 ID 撞车 → 只显示一个。
- → 新世界 ID 算法：`((已用最大高32 + 1) << 32) | 账号UIN`。`python probe_world.py wdesc` 会自动扫出来并给出「下一个可用世界ID + 要写进 fb 的 8 字节小端」。

**② `wdesc.ex` 是身份凭证，真加密（AES 级），无密钥不能伪造或改字节**
- Base64 文本外壳，解码后 56 / 76 / 372 / 400 / 496 / 536 字节高熵密文。
- **76 B = 工坊下载版凭证 → 只读**；**372 / 400 / 496 / 536 B = 本地自建版凭证 → 可编辑**；种子也藏在里面。
- → 想造一个"可编辑"的新世界，ex 不能自己编：**要么游戏里新建一个本地世界拿到一份本地版 ex 当模板，要么拿现成的本地版 ex 复制过去**（实验里的 `1111 版` 496B 就是这条路）。克隆三件套 = 目录名 `w<newid>` + `wdesc.fb` 8 字节 ID 改 newid + `wdesc.ex` 用本地自建版模板。**切勿用 76B 工坊版当模板，那是只读。**

**③ 作者 UIN 一条链同时决定：编辑权 / 资源授权 / 地形种子**（死结所在）
- 作者 = 原作者（387538036）→ 模型在、地形全，但**只读**；
- 作者 = 自己（<uin>）→ **可编辑**，但工坊资源授权失效 → 模型不显示（`custommodel\` 229 个 `.cm`、`mods\` 281 个文件其实都在存档里，是"授权不认"不是缺文件）；出生点附近 8/52 个区块按新种子重算（其余 44 个字节一致）。
- → 对我们「直接生成开发 3.0 本地工程」的含义：
  - 新工程作者本来就是自己 → 走"可编辑"分支，正合目的，**不会**有这个死结（死结只坑"搬别人的工坊图"）。
  - 但**别把工坊地图的模型/资源塞进新存档指望显示** —— 资源授权认来源，文件在也白搭；资源要用自己账号在编辑器内导入/生成的。
  - 反过来：如果你只是想让新工程"长得像某张工坊图"，地形区块数据可以搬（44/52 字节一致），模型和触发器只能重建。

**④ 其他已验证事实**
- 备份 `.bak` = 标准 ZIP，内容完整（mods / custommodel / ss / m0 齐全）→ 生成器动手前先让游戏/自己打一份 ZIP 快照，坏了直接回滚。
- 全局资源目录：`data\asset_cache`（~98 MB）、`pkg_assets`（~1.5 GB）、`data\ugc`（~78 MB）、`data\ugcres`（~12 MB）。
- 游戏内「复制」按钮（`CopyMyWorldDataEx`）走云项目流程，1.53.1 上提示"项目创建失败"；把创建时间改 2022 年不影响种子（`[03]` 低 32 位只影响显示/排序）。
- 客户端纯 C++（无 Lua），符号：`GetIsStartEdit`、`OnLoadWDescEx` / `OnSaveWDescEx`、`CopyMyWorldDataEx`、`checkOWAuthorUin`。唯一可能突破只读/ex 明文的路 = Frida hook（周末可选，先装 `frida frida-tools`）。

**⑤ 待核对（1.53.1 → 1.61.0 可能变了）**
- 迁移总结说存档目录是 `data\w<数字>`；1.61.0 这台机器上我们见到的是 `data\worlds\w<id>`（`data\w<id>` 下是 `ugc\` 开发工程）。`probe_world.py wdesc` 会**同时扫这两处**，看 fb 在哪个位置。
- 开发 3.0 工程（`data\w<id>\ugc\...`）是否也有 `wdesc.fb/ex`、是不是同一套身份校验，未知 → `wdesc` 输出里留意有没有 `data\w<id>` 带 ex 的条目。
- 云同步 / 发布在 1.61.0 上的表现（1.53.1 的"复制按钮失败"不代表现在）。

**周末命令（在 §5 那组之前先跑这条）**
```powershell
python probe_world.py wdesc
```
它会列出每个世界的：世界ID 高/低32、wdesc.fb 大小、ex 解码长度与类别（76B 工坊只读 / 本地自建版）、目录名是否与 fb 内 ID 一致、低 32 位 UIN 在 fb 里出现的位置，并给出下一个可用世界 ID。
