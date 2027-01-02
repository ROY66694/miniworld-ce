# AI 全自动生成模组 · 流水线设计（modgen）

> 愿景：一句话 → AI 产出一份能进游戏试玩、能发布的 UGC 3.0 工程（结构 + 贴图 + 完整触发器 + 完整脚本 + 可选地形/建筑）。
> 状态标注：✅ 现有工具已打通　⚠️ 有路但待 probe 验证　❌ 走不通（换道）
> 关联文档：`save-generation.md`（§5 UGC 工程→云同步→发布；§6 世界ID/ex/作者UIN 硬事实）、`lua-api.md`（API 边界）、`direct-channels.md`（CDP 等加速通道）、`workflows.md`（mwctl 配方）。

---

## 0. 六层总览

| 层 | 产出物 | 落到哪 | 现状 |
|---|---|---|---|
| ① 规格层 | `mod.json`（元数据 + 触发器规则表 + 脚本清单 + 资产清单 + 建筑/地形清单） | 本地文件，AI 生成 | ✅ 纯生成 |
| ② 脚本层 | `.lua`（`Script.propertys` / `OnStart` / 事件回调 / 定时器 / `CreatePrefab`…） | 编辑器脚本组件 | ✅ mwctl 从磁盘灌入编辑器（`跑脚本`/`改代码` 工作流）→ 试玩 → OCR 日志 → 断言 |
| ③ 触发器层 | 「当…就…」规则 | ✅ 数据层直写：`modgen trigger blocks/validate/refresh/apply`，单事件 + 线性动作链，自动建/挂触发器组件，随包 1362 条积木目录；条件/取值积木、多事件、分支/变量尚未支持。路线 B 等效成 Lua（`AddTriggerEvent` 等）仍可用 | ⚠️→✅ 单事件线性链已打通（2027-01-02 基础底座） |
| ④ 贴图 / 模型层 | 贴图 png；模型 `.cm` | 贴图：AI 生图 → 编辑器 UI 导入（mwctl 点击+OCR）或 `ugc` 资源目录直写（待探）；模型：`.cm` 私有二进制 ❌ 不自造 → 走官方预制体 `CreatePrefab` / 蓝图 / 原版材质变化 | ⚠️ |
| ⑤ 地图 / 地形层 | 地形、特殊建筑 | 地形区块 `m0` 私有 ❌ 不硬造 → 路线 1 克隆模板地形（区块字节可复用，见 save-generation §6）；路线 2 Lua 运行时生成建筑（方块放置 API 待验证）；特殊建筑 = 坐标清单 → 生成 Lua | ⚠️ |
| ⑥ 装配 / 发布层 | `data\w<id>\` 工程 + `wdesc.fb` 新 ID + 本地版 `wdesc.ex` 模板 | `worldgen.py`（新 ID 公式、三件套、备份 ZIP）→ 启动游戏 → 云同步 → 试玩 → 游戏内发布 | ⚠️ 待 1.61.0 实测 |

---

## 1. 真正稀有的不是「生成」，是「闭环」

别人也能让 AI 写一段 Lua。这条流水线真正难复刻的是：

```
自然语言
  → AI 写 mod.json（规格）
  → AI 写 Lua / 生成贴图 / 排建筑坐标
  → mwctl 驱动编辑器（灌脚本、点按钮、跑试玩）
  → 读调试日志（OCR）断言 → 不通过把日志喂回 AI 改
  → worldgen 装配工程 / 克隆世界ID → 进游戏 → 发布
```

mwctl 已经给了「手」（UI 自动化 + 不抢鼠标 + OCR）和「眼」（`see`/`find`/日志断言/界面层级 `ui`）；probe 系列负责把「工程格式」摸清。缺的只是把各层串起来的 `modgen.py`。

---

## 2. 分阶段里程碑（先最小闭环，一口一口吃）

| 阶段 | 交付 | 验收（游戏里能看到的） |
|---|---|---|
| **M0 身份** | `worldgen.py`：`wdesc` 规则（新ID=(maxHigh+1)<<32\|UIN、目录名+`wdesc.fb` 同改、本地版 ex 模板）克隆一个自建空白世界 | 游戏世界列表里出现新世界，可进、可编辑 |
| **M1 脚本闭环** | 自然语言 → `mod.json` → `.lua` → `mwctl 跑脚本 x.lua MARKER` 命中 | 试玩日志里出现断言标记；故意写错时 AI 能按日志自修 |
| **M2 触发器** | 先做「触发器 → Lua 等效」编译器（条件/动作表 → `AddTriggerEvent` 等）；再 `probe_world.py ugc` 看触发器组件存哪，能直写就升级成直写 | 进游戏「点方块 → 生成精英怪 → 掉装备」全链路自动生成 |
| **M3 贴图** | AI 生图 → 导入编辑器（UI 自动化或 `ugc` 资源目录直写） | 生成的自定义贴图在游戏内物品/界面显示 |
| **M4 建筑 / 地形** | 建筑坐标清单 → Lua 放置脚本（先写最小脚本 `print(tostring(World))` 一类探 API 是否存在）；地形走模板克隆 | 生成的建筑在地图上出现；地形不靠手摆 |
| **M5 一键** | `python modgen.py "一句话需求"` → 出工程包 + 自动试玩报告 | 一句话到可试玩工程 |

---

## 3. 红线 / 已证死路（别踩）

- ❌ 不自造 `wdesc.ex`（真加密）；不用 76B 工坊版当模板（只读）；不单改目录名（被忽略）。
- ❌ 不把工坊图的模型/资源拷进新工程指望显示（资源授权认来源，文件在也无用）。
- ❌ 不直接写 `.script`（加密 ZIP）；脚本一律走编辑器灌入。
- ❌ 不臆造 Lua API：新 API 先写最小 `print(tostring(xxx))` 脚本实测（`lua-api.md` 边界）。
- ⚠️ 正式发布走游戏内「发布」+ 审核；云同步 ≠ 发布。
- ⚠️ 动手改 `data\` / `data\worlds\` 前先备份（`.bak` 是标准 ZIP，可回滚）。

---

## 4. 素材生成备注（贴图 / 模型 / 地形）

- **贴图**：AI 生图可直出 png；要按编辑器导入要求裁成对应尺寸/通道；导入通道未验证前，先用 mwctl UI 自动化走编辑器按钮。
- **模型**：`.cm` 自定义模型是私有二进制，AI 不能凭空合成；可行替代 = 官方预制体（`ObjType` / `CreatePrefab` 的 prefab id 表要探）+ 贴图 + 原版模型缩放/发光等属性。
- **地形**：`m0` 区块直接造不现实；三种替代：克隆模板地形（区块字节可复用）、Lua 运行时建建筑、克隆地形后替换/叠加。
- **触发器的边界**：能用 Lua 等效实现就别等格式破解；触发器组件更适合把「可读规则表」给玩家看，纯功能用 Lua 等效没有差别。

---

## 5. 触发器层当前实现（2027-01-02）

- **命令**：`modgen trigger blocks`（离线查积木目录）、`modgen trigger validate --spec`（离线校验 spec）、`modgen trigger refresh`（在线重 dump 1362 条积木定义）、`modgen trigger apply --spec`（校验→自动建/挂触发器组件→造块串链→保存→试玩→日志断言）。旧 `modgen trigger --spec` 等价 apply。
- **目录**：`modgen/trigger_blocks.json`（`mwce.trigger_catalog.v1`，事件 232 / 条件 126 / 动作 526 / 取值 478）。
- **spec 当前范围**：单 `event` + 线性 `actions[]` + `expect`；`args` 键为 paramid 字符串，值为标量。条件/取值积木、多事件、分支、变量、多触发器组、非破坏性编辑尚未实现。
- **组件**：默认取 uiid 最大的已挂世界触发器；不存在时自动 `create_component(kind=trigger)` + `AttachScriptToWorld` 挂世界。空 workspace 用 `mw:NewBlock()` 取 VCBlock 类。自动创建组件的 displayName 会被游戏重置为「世界组件1」，多组件场景用 `--uiid` 锁定。
- **设计/实测**：docs 仓库 `projects/miniworld-ce/design/2027-01-02-触发器编写底座.md`。