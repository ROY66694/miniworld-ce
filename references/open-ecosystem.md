# 迷你世界开源生态普查（open-ecosystem）

> 2026-12-25 用 GitHub 搜索 + 网页检索盘点。结论：**2026 年 11~12 月冒出一波迷你世界 UGC 3.0 / AI 工具，而且有几家直接打中了我们 modgen 流水线缺的层。**
> 标注：★ = 对 mwctl/modgen 直接有用；⚠️ = 涉及注入/逆向，注意账号与合规风险；年份都很新、star 很少，采信前先读源码。

---

## A. AI 直接操控迷你世界（最相关）

### A1. ReYueY1ng 生态（2026-11-29 ~ 12-22 持续更新）★

| 仓库 | 是什么 | 对我们的意义 |
|---|---|---|
| `ReYueY1ng/mwrc` | 迷你世界远程控制台：Python WebSocket 服务端（默认 `127.0.0.1:11455`，token 鉴权）+ **C++ 注入器 `Injector.exe` + `MwrcLoader.dll`**，把 Lua 客户端注入运行中的 `minigameapp.exe`，借用游戏自己的 Lua 状态。终端命令 `/loadstring`、`/dump`、`/say`、`/showmsg`、`/pm`、`/cpm`、`/status`。**已适配 1.61 的 `loadstring` 策略层**（`MWRC.loadstring` 绕过）。有插件系统（服务端插件 + 客户端插件，热重载）。 | 这就是「像调试器一样直接操纵游戏」的现成实现：不用 OCR 点界面，直接在游戏里跑 Lua、dump 任意对象。⚠️ 进程注入属第三方 hack 手段，别拿主号做实验；需要 Windows 上 cmake + mingw 构建注入器。 |
| `ReYueY1ng/miniworld-mcp` | MWRC 的插件，把 **UGC 编辑器**通过 **MCP（HTTP `127.0.0.1:11460/mcp`）** 暴露给外部 AI。README 自述：41 个工具门面 / 66 native + **68 个桥接自「官方 Mini World MCP 目录」**；覆盖 prefab 创建（`create_prefab`）、节点/组件（`prefab_node`、`node_component`）、资源/UI 项目/`ai_tree`/`timeline`/`skill`、`validate`/`accept`、`exec_lua`、`read_debug_log`、以及 **`fgui` 实时 UI 控制**（snapshot / find / hit / act / probe / wait / shot / key）。 | **直接命中我们的六层流水线**：结构、贴图资源、UI、AI 行为树、试玩调试日志、界面层级全是结构化工具，不用截图 OCR。还暗示游戏客户端 1.61+ 自带「官方 MCP 模块」——minidive 那类 harness 大概率建在这上面。需装 `mwrc` + `uv` + Python 3.11+。 |
| `ReYueY1ng/miniworld-code-3.0` | UGC 3.0 Lua 的 **LuaLS 类型定义库 + 25 条组件诊断**（propertys/openFnArgs/生命周期/禁用标准库…）+ 两个 OpenCode skill。 | 给 AI 写脚本的「编译期校验器」，能挡掉 `lua-api.md` 里没写的臆造 API。 |
| `ReYueY1ng/MNPkgTools` | Rust 写的 `.pkg` 资源工具链：解包 / 回包 / 从零建新包（`pack --create`），纹理解码 PNG（Alpha8/RGBA32/BC7/ASTC…），远程资源按 hash 从 `https://engine.mini1.cn/assets` 下载，支持 1.42~当前版本。 | 想批量替换/新增贴图模型资源时用；也能喂给资源授权/贴图导入实验。 |
| `ReYueY1ng/MN2MC` | 迷你世界 → Minecraft Java 1.21.11 协议翻译代理（14 star）。 | 参考协议理解。 |
| `ReYueY1ng/MnChat` / `miniworld-scripts` | 外部聊天客户端 / 脚本集。 | 参考。 |

> mwrc README 提到的 `mwrc-plugins` 仓库（插件集）在用户公开仓库列表里没找到，可能未公开——先看 `miniworld-mcp` 自带说明。
> 另：README 还提到「旧版往 `hotfiles` 丢加密脚本等游戏扫描」的路子在新版被校验删掉，所以别再走文件投放，注入/官方 MCP 才是现行通道。

### A2. `zihaoplay/MiniWorld-AI-DevKit-OpenSource` ★（离线二进制 SDK）

2026-12-09 创建，MIT，Python 3.10+。自述能力：
- `MiniBinV2` 内联编解码 + ZipCrypto 读写器 + 8 份实机 `.uprefab` 模板 → **自定义 3D 枪械（含动骨弹匣、瞄镜）、4 类自定义道具、自定义 3D 生物**、**`.script` 挂载闭环**；
- **离线 UI（`project.proj`）** 与 **原生 `m0` 地形施工 / 事务回读**（`terrain_*.py`、`mw_terrain.py`、`mw_build_review.py`、`mw_game_window.py`、`player_pos_sdk.py`）；
- 资产 QA 管线：`mw_assets.py`、`mw_items.py`、`audit_fbx.py`、`surface_finish.py`、`pack_collection.py`；
- 六大离线向量知识库：`api_kb`（889 块：579 API+94 枚举+169 事件）、`exp_kb`（47 条踩坑经验）、`lite_kb`（2609 条粒子 ID）、`asset_kbs`（567 生物 / 3909 道具 / 2063 UI 图 / 3414 方块）；
- 跨宿主 Agent Skill：`SKILL.md` + `install_skills.py`（可装进 `.codex/.agents/.claude/.gemini`），CLI `tools/mw_cli.py`。

→ 它把「**资源格式层**」（.uprefab / .script / project.proj / m0）摸得很透，和我们的「工程装配 + 发布」正好互补；也是 `.script` 能不能离线写的关键参考。star 0、创建才两周，先用 `verify-env` 自检 + 读代码再信。

### A3. `wyxh114523/miniworld-terrain-workbench` ★（AI 3D 建模 → 体素 → Lua）

2026-12-11 创建。给外部 AI 直接操作 **888 种官方方块 ID + 667 自定义颜色方块**：
- 4 种接入：Node `ai/builder.js`、Python `ai/builder.py`（纯标准库）、CLI `node ai/cli.js`（build plan / obj 体素化 / inspect）、本地 HTTP API `127.0.0.1:7788`；
- 3D 原语：box / cylinder / cone / sphere / dome / gableRoof / hipRoof / arch / stairs / spiralStairs / crenellations / bezier / polygonExtrude / voxelizeObj / voxelizeSDF / weather 风化 / mirror 镜像；
- 工程 `*.sandbox.json`（v3，16×16 区块长方体数组），**一键导出迷你世界 2.0 Lua 建图脚本**：官方方块走 `Block:setBlockAll`、667 色块走 `Block:replaceBlock(667, …, "0xRRGGBB")`。

→ 正好补上 modgen 的「⑤ 地形/建筑层」与「方块放置 API 怎么调用」；它是 2.0 Lua 语法，3.0 里对应 API 要按 dev-wiki 核对。

### A4. `minidive harness`（安弯杰）

- 12-22 预览视频（`BV1vuUyzRE2X`）自述：读得懂原生方块 ID 与状态（楼梯朝向、薄板贴面、檐托、墙挂）；建完自己出俯视图 / 等轴测图 / 原生模型渲染换角度图回传给模型逐项核对。
- 12-24 发布视频 `BV1haUDzPEyN`「接入 api 直接开造」。
- **没找到对应公开仓库**。GitHub 上唯一的 `itschrisalt-sketch/minidive`（12-23 创建）是一个通用截图驱动桌面 agent（Gemini/Ollama/Claude/OpenAI，屏幕录制+鼠标，无迷你世界字样），大概率同名不同物或只是脚手架。

---

## B. 文档 / 知识库 / 写码辅助

| 仓库 | 内容 |
|---|---|
| `zero-boundary-studio/miniworld-realg-server-docs` | **realG 环境**（游戏真实 `_G`）写 UGC 3.0 服务端/主机端脚本的文档：`ServiceEnv`/`Service`/`GameVM`/`require`/`UGCGetInst`、**触发器 VM 37 模块 869 方法索引**、事件注册对照、组件 `propertys`、PlanetMgr 等；来源 `_G_dump.lua`（2026-12-18）+ 游戏进程实测。 |
| `UU-cmyk/MiniWorld-API-Desc` | MiniWorld API Description：Lua 类型声明、API 搜索，UGC 2.0 & 3.0，配 VS Code 扩展（16 star）。 |
| `feeby-dev/MiniWorldUgcWiki` | 离线版 UGC 3.0 开发文档 + VS Code 扩展。 |
| `8848-009/MiniWorld_Compiler_Functions` | 1.58.2 编译器函数大全（含隐藏函数/权限）。 |
| `8848-009/Mini-World-AI-Assisted-Development-Documentation` | AI 辅助开发文档 v1.2（接口/权限/枚举，被 mini-block-lua 引用）。 |
| `northye/mini-block-lua` | Blockly 积木式 Lua 生成器（Electron）：897 接口/47 模块、172 个 TriggerEvent、184 枚举、27,466 个官方 ID 库、54 个变量接口；导出 `Script.lua`。 |
| `ballbomb/MiniWorld-Lua-Toolkit` | 国际版 1.7.15 `script_res.pkg` 解包 + **Lua 5.1 字节码反编译**（含游戏改过的 opcode 重映射表），产出 6092 个可读 Lua 文件；pkg 格式（LZ4 块、path 排序配对）文档很细。 |
| `ReYueY1ng/miniworld-code-3.0` | 见 A1。 |
| `Mini-World-Dev-Org/Mini-World-Wiki`、`GothsRome/MiniStudio-WIKI` | 杂项 wiki。 |
| 官方 | `https://dev-wiki.mini1.cn/ugc-wiki/`（UGC 3.0 脚本 Wiki，2026-12-22 还在更新）、`https://developers.mini1.cn/wiki/API.html`（旧 2.0 API，2023）。 |

---

## C. 资源 / 存档 / 地图工具

| 仓库 | 内容 |
|---|---|
| `functy23/MiniWorldPkgUnpacker`、`RM-feng/MiniWorld-Pkg-Unpacker` | `.pkg` 解包 + 纹理解码（和 MNPkgTools 同类）。 |
| `huiyuegexiaojie/minic2glb` | 迷你世界存档 → GLB 离线 3D 导出（闭源，免费）。 |
| `FeiCat-Henry/Mini2Mc-Legend` | 迷你世界地图 → Minecraft Java 转换。 |
| `ReYueY1ng/MNPkgTools` | 见 A1（最全：解包/回包/新建）。 |
| `OWALabuy/MiniWorldMusicTool`、`ShiguangMeng/MiniCircuitMusic-Skill` | 音乐/电路类小工具。 |

---

## D. 逆向 / 底层 SDK（⚠️ 多含外挂性质，不建议用来做开发）

| 仓库 | 内容 |
|---|---|
| `DFMZ1337/MiniWorld_cn-DumpSDK` | 迷你世界 C++ DumpSDK（14 star，函数名 AI 还原）。 |
| `Silver-Wolf-CE/MiniWorld_x64_Studio` | 1.60.1 / 1.61.0 x64 Studio（含探头/透视类功能）。 |
| `DFMZ1337/miniworld_esp`、`infycat/MiniWorldEsp` | ESP 透视覆盖层。 |
| `Caullo/miniworld-item-panel` | Android 1.61 的 Xposed + Lua hook 物品面板（逆向参考）。 |

---

## 结论：先看这四个

1. **`ReYueY1ng/mwrc` + `ReYueY1ng/miniworld-mcp`** —— 官方 MCP 目录的桥 + Lua 注入 + 结构化编辑器工具（prefab/组件/UI/截图/日志/exec_lua）。如果周末能跑通，**它可以直接替换掉 mwctl 的 OCR 点击层**，正是「AI 真正操作游戏」的形态。
2. **`zihaoplay/MiniWorld-AI-DevKit-OpenSource`** —— `.uprefab`/`.script`/`project.proj`/`m0` 地形二进制 SDK + 资产向量库 + Agent Skill。补「资源层与装配层」。
3. **`wyxh114523/miniworld-terrain-workbench`** —— AI 造建筑/地形 → 方块 ID → Lua 建图脚本。补「建筑/地形层」。
4. **`zero-boundary-studio/miniworld-realg-server-docs` + `ReYueY1ng/miniworld-code-3.0`** —— 写脚本/触发器时的知识库与静态校验。

⚠️ 共同风险：这些项目几乎都是 2026-11~12 月才冒出来的个人项目（star 0~14），可能有 AI 生成成分；`mwrc` 属于进程注入，**先用小号/离线世界验证**，别拿主账号直接试；`mwrc-plugins` 等个别仓库未公开。