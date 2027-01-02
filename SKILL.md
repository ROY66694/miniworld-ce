---
name: miniworld-ce
description: 用命令行远程操控 Windows 上的《迷你世界》PC 版（1.61 / 开发 3.0）并自动生成模组：通过 mwrc + miniworld-mcp 的 Lua 注入通道直接读写 UGC 3.0 编辑器（不靠鼠标点击）——建/更新/删除脚本组件、试玩并读调试日志自诊断（modgen run/heal）、导入贴图建自定义方块 prefab、建道具 prefab（道具/食物/装备/枪械…）、建模组包(.mod)、放官方蓝图、触发器、自定义 UI 工程（modgen ui：建工程/套模板/加节点/改属性/挪节点/保存/删除；界面脚本 ScriptDev 组件 ui-script create/bind/get/save；试玩中 --open-ui / ui test-open 打开）、用 minidive 读写世界方块、UGC 闭环瞄准/点方块（modgen world aim / click-block）；也保留 mwctl.py 的 OCR 读屏点击兜底（cursor release / fixwin / captured 保护；固定 ROI OCR 断言 ocr-roi、回归截图 snap）。当用户要求为迷你世界生成模组/地图/道具/方块/贴图/自定义UI界面、写或改 Lua 脚本、试玩校验、看日志、自动化测试（少截图/日志断言）、打包模组（正式发布由用户手工完成）、或直接操控迷你世界时使用。
---

# 迷你造物引擎 MWCE（miniworld-ce）v1.14.2 — 迷你世界 AI 模组生成工具链

一句话 → Lua 脚本 / 贴图 / 自定义方块 prefab / 模组包（.mod）/ 触发器 / 蓝图建筑 / 世界方块写入 → 进游戏试玩 → 读日志断言 → 自修 → 打包成品（.mod 等）→ **把成品位置告诉用户，由用户在游戏里手工发布**。

**两条控制通道**（默认用第一条；第一条连不上才用第二条）：

| 通道 | 原理 | 何时用 |
|---|---|---|
| **modgen**（主力） | mwrc 注入游戏 Lua → miniworld-mcp 把 UGC 3.0 编辑器暴露成 41 个 MCP 工具 → `modgen/modgen.py` 子命令封装。**不点鼠标、不抢焦点** | 默认，一切都走这个 |
| **mwctl.py**（兜底） | OCR 读屏 + 模拟鼠标点击（自带界面层级地图 `ui` / `what`，0 秒查） | mwrc 连不上 / 没注入 / 只有 UI 能干的事 |

> 下面 `<PKG>` = 本 SKILL.md 所在目录（包根）。PowerShell 里先 `$env:PYTHONUTF8='1'`。
> ⚠ 若本 SKILL.md 被单独装进 skill 目录（那里只有 `SKILL.md + references + scripts`，没有 `modgen/ tools/ mwrc/ third_party/`），`<PKG>` 要指回真正的包根目录（见 README 的安装位置）。

## 0. 路径速记

| 东西 | 路径 |
|---|---|
| 主 CLI | `<PKG>\modgen\modgen.py` |
| python（下称 `<PY>`） | `<PKG>\third_party\mwrc-main\.venv\Scripts\python.exe`（**包内不带 venv**，新机器自建见 README） |
| 链路 | `<PKG>\mwrc\start.ps1`（起服务 + 注入）· `<PKG>\mwrc\mw.ps1`（`& $mw ping` 等） |
| 小工具 | `<PKG>\tools\lua.py`（exec_lua global）`lua_ugc.py`（exec_lua **ugc** 沙箱：Player/Actor/CustomUI/Backpack）`fgs.py` `fgclick.py` `mwcall.py` `minidive_lua.py` `minidive_mcp_call.py` |
| 日志看板 | `<PKG>\tools\actlog_viewer.ps1`（悬浮窗）· `<PKG>\tools\actlog_report.py`（HTML 时间线） |
| 主界面 | `<PKG>\tools\mwce_home.ps1`（给人用的：选 AI → 复制「接入提示词」→ 底部常用入口；AI 自己通常用不到） |
| 全量实测档案 | `<PKG>\references\NOTES.md`（~127KB：逆向 + 实测，遇到怪事先去里面搜） |

## 0.5 首次配置（每台机器一次；仓库里不带任何个人路径 / 账号 / 世界 ID）

个人相关的东西一律不进代码，统一由 `modgen/mwce_config.py` 解析：**环境变量 > `<PKG>\config.local.json`（已在 `.gitignore`，不会入库）> 无（报错并给指引）**。

| 值 | 环境变量 | `config.local.json` 字段 | 说明 |
|---|---|---|---|
| 目标世界 owid | `MWCE_OWID` | `owid`（整数） | `run/closed-loop/heal/texture/prefab/modpack create` 的默认世界；**没配会直接报错并提示**；单次可用 `--owid N` 覆盖 |
| 迷你世界启动器目录 | `MWCE_GAME_DIR` | `game_dir` | 里面要有 `MicroMiniNew.exe`（`mwctl launch` / 进 vdesk 起游戏用） |
| minidive 根目录 | `MINIDIVE_ROOT` | `minidive_root` | 里面要有 `server.py`（只有 `modgen world …` 子命令用） |
| minidive 的 python（可选） | `MINIDIVE_PY` | `minidive_py` | 缺省 `<minidive_root>\.venv\Scripts\python.exe` |
| 必须走虚拟桌面 | `MWCE_REQUIRE_VDESK` | `vdesk`（bool，默认 `false`） | `true` = 游戏不在 vdesk 子会话时 `modgen`/`mwctl` 直接拒绝执行（环境变量优先） |
| modgen 自动弹出置顶日志窗 | `MWCE_SHOW_ACTLOG` | `show_actlog`（bool，默认 `false`） | `true` = `modgen.py` 启动时自动拉起 `tools\actlog_viewer.ps1`（互斥体单实例） |
| 虚拟桌面账户 / 加密密码 | `MWCE_VDESK_USER` / `MWCE_VDESK_PASSWORD`（临时） | `vdesk_user` / `vdesk_password_dpapi` / `vdesk_blank_password` | 一般 **不要手改**：用 `python <PKG>\tools\vdesk\vdesk.py set-password`（DPAPI 当前用户加密，只在本机、不上传）；优先级 环境变量 > DPAPI 字段 > 空密码模式 |
| 注入目录 | — | — | `mwrc\start.ps1 -InjectDir <目录>`，默认 `%USERPROFILE%\mwrc_inject` |

```powershell
Copy-Item <PKG>\config.example.json <PKG>\config.local.json
notepad <PKG>\config.local.json      # 填 owid / game_dir / minidive_root / vdesk / show_actlog（用不到的留空/删掉）
```

（`scripts\mwctl.py` 也会读同一个 `config.local.json` 的 `game_dir`；模板见 `<PKG>\config.example.json`）

> **最省事**：让用户跑 Windows 安装包 `MWCE-Setup-1.14.2.exe`（`installer\mwce.iss` + `installer\build.ps1` 构建）—— 向导会配好 `game_dir` / `owid` / `vdesk` / `show_actlog` / 随机 mwrc token / 注入目录 / venv，并可用 DPAPI 保存 vdesk 密码；卸载时弹窗勾选保留或删除数据。`installer\install_config.ps1` 就是它的后台配置脚本（也可手动带参数跑）。

## 1. 开工前：确认链路活着（3 步）

```powershell
powershell -ExecutionPolicy Bypass -File <PKG>\mwrc\start.ps1   # 起 mwrc（11455 WS / 11460 MCP），没连上就注入
# 游戏还没启动：加 -WaitForGame 自动等 MiniGameApp.exe（-WaitForGameSec 120 可调）；不加则打印下一步提示并 exit 3
& <PKG>\mwrc\mw.ps1 ping                                       # 回 pong = 通了
& <PY> <PKG>\modgen\modgen.py state                             # isEditorMode + 世界上的脚本组件
```

- `start.ps1`：0=ready · 2=`-NoInject` 且没连 · 3=游戏没在跑（`minigameapp.exe`；会打印「mwrc 服务已启动（11460 正在监听）；请启动游戏并进入世界后再运行一次本脚本完成注入」） · 4=注入了但 25s 没连上。
- **v1.7.0**：游戏没开时 `start.ps1` 即使退 3 也保留已启动的 mwrc 服务；加 `-WaitForGame` 会先等服务期内游戏进程出现，再走注入，不用开游戏后再手动跑一次。
- 没连上常见原因：游戏没开 / 没进到一个 3.0 世界（要能进编辑器才行） / 上次注入后游戏重启过 → 重跑 `start.ps1` 再注入一次。
- 注入 = `InjectorAPC.exe + MwrcLoader_mm.dll`（手动映射 PE + QueueUserAPC，绕腾讯 ACE 对 LoadLibrary 的拦截）；每次注入一次性。
- mwrc 服务端跑着就别重启（`third_party\mwrc-main\logs\` 有日志）。
- **v1.1 P0-2**：`start.ps1` 发现 11460 被占时会打印占用者（pid / 进程名 / 路径）并比对是否属于本安装目录；若不是（旧版或别处的 mwrc）→ **默认自动结束它并用本目录的 mwrc 重启**（`-KeepForeign` 可禁用）。换安装目录/升级后旧 mwrc 残留占端口 → 注入后 `minigameapp` 闪退的坑由此避免。

## 2. modgen.py 子命令速查（全部输出 JSON 到 stdout；都可加 `--out FILE` 存盘）

> **v1.14.2 修复（2027-01-02 `ui_click` 受保护节点确认门禁）**
> - `ui_click` 遇到受保护节点（`ui_result.code=CONFIRM_REQUIRED`）时，CLI 返回 `error.kind="action_ui_confirm_required"`（`stage:"action"`，`error.detail.ui_result` 保留原始 `code/raw`），hint 会提示给该动作加 `"confirm": true` 后重跑；环境保持 active，可直接 `modgen env act <id>`。
> - 真机已验证：无 confirm 明确失败；带 `"confirm": true` 的 `ui_click`（可接 `wait`/`shot`）走 `InputProcessor:simulateClick` 成功。新增单测后全量 **286 tests OK**。
> - 范围说明：**「启动游戏→进入世界」自动化链路暂停开发**（2027-01-02 用户决定），保留现有命令，不再继续投入；测试环境主线继续。

> **v1.14.1 修复（2027-01-02 `use_item` 结果校验：不再把“右键没反应”当成功）**
> - `use_item` 新增可选 `verify`（默认 `true`；仅 `use_item` 可带，非布尔 `invalid_type`，其它动作带 `verify` 报 `invalid_param`）。有 `item` 时先记 `Backpack:GetItemNum(u,item,false)` 基线 → `AddItem` 后复核数量；返回 `ret<=0`/`ERR`/数量没增加报 `action_use_item_give_failed`。当前游戏版本 `AddItem` 偶发返回 1 但未入包，执行器会扫描快捷栏 `1000..1007` 空格用 `SetGridItem` 兜底（结果 `give_fallback`）；仍不增加才失败。
> - 右键前后对比物品总数（`item_count_baseline/before/after`、`consumed`）+ 环境外包盒生物 id 差集（`area_creatures_before/after`、`spawned`、`spawned_objids`）；`consumed>0` 或 `spawned>0` 才 `verified=true`，否则报 `action_use_item_no_effect`（`stage:"verify"`）；两个信号都不可读报 `action_use_item_unverifiable`；`verify:false` 保留旧行为（仅当日志/自定义效果断言时用）。生成的生物 objid 照旧进入 `env end/delete` 自动清扫。
> - 真机已验证（`modgen_test`）：试玩捕获态下对墙 `env act` → `action_use_item_no_effect`、`consumed=0/spawned=0/verified=false`；`world aim` 对准地面后 `env act` → `ok=true, verified=true, consumed=1, spawned=1`，`env end` `despawned` 该生物且外包盒 `1→0`、清块 `cleared=195/verified=true`。离线新增 `tests/test_testenv_use_item_verify.py` 8 项，全量 **285 tests OK**。
> - ⚠ `env new` 仍不会自动切试玩或落实 `player.look_at`（`pending_real_game`）：跑 `use_item` 前先 `modgen play` 或 `mwctl ensure-play` 进入试玩捕获态，必要时 `modgen world aim X Y Z` 对准，再用 `env act` 重跑。

> **v1.14.0 新增（2027-01-02 UI 界面脚本数据绑定打通：不点 UI 顶栏「脚本」按钮）**
> - 新命令 `modgen ui-script create --uiid <U> [--display-name 名称] [--file 回调.lua] [--force]`：走官方数据路径新建 ScriptDev → `UIObjectMgr._uiProjects[uiid]:CreateComponent(scriptId)` → `SetUICmpRef` → `OnSaveEditData(uiid)` + `pUIProject:Save()` 落盘；可同时写入回调代码（默认同样做静态检查与 `component_code save check:true`）。工程已有绑定脚本时默认复用返回 `existing:true`（要再加一个才 `--force`）。
> - `modgen ui-script bind --uiid <U> --script-id c... [--file 回调.lua]`：把已有 ScriptDev 组件绑定到 UI 工程并保存。
> - `modgen ui list` 现在优先读场景树节点实际绑定关系：`projects[].bound_script_components` / `script_components`，顶层 `ui_script_components[].bound_uiids`；`ui-script get/save --uiid <U>` 不带 `--script-id` 时若实际已绑定，`matched_by:"bound"`（即使脚本 id 与 uiid 不同前缀、源码没写 uiid 也能找到）。
> - 真机已验证（`modgen_test`）：`ui create --template dialog_panel` → `ui-script create --uiid ... --file ...` → `modgen run --open-ui` 日志出 `ONSTART`/`REG ok=true` → `env new --preset empty_room --overrides '{"actions":[{"type":"ui_click","target":"name:<uiid>_5","expect_log":["...HIT"],"wait":0.3}]}'` 点击后 `matched_logs[].hit=true`、`sample` 含 `eventType=UI.Button.NewClick`；`env delete` 清场验证，临时 UI 与 ScriptDev 已删除。离线新增 `tests/test_ui_script_bind.py` 10 项、全量 **277 tests OK**。
> - ⛔ 仍然不要点 UI 编辑器顶栏「脚本」按钮（会拉起 VisualCode 卡死）；创建/绑定只用 `ui-script create/bind`。

> **v1.13.0 新增（2027-01-02 测试环境内置预设 + 边界矩阵验收）**
> - `modgen env preset list/show/instantiate`、`env validate/plan/new --preset` 现在自动包含 4 套内置预设（随包分发，不写入用户 `presets.json`）：`empty_room`（5×4×5 石房，自动补光 12、锁刷怪）、`click_block`（3×3×3 石房 + 命名 `target_block` 自动点击）、`mob_cage`（5×4×5 石房 + 鸡 `chick` 玻璃限制笼 + 玩家角落看向鸡）、`action_pipeline`（3×3×3 石房 + `wait → click → wait → shot` 四步流水线）。内置预设每次返回深拷贝，`save-preset`/`PRESET_FIELDS` 已补 `actions` 字段可保留流水线；同名用户预设优先展示/实例化，内置预设不可删除，删掉同名用户预设后内置重新可见。
> - 短命令：`modgen env new --preset empty_room` / `--preset mob_cage` 等；`preset list` 每项透传 `title/description`，`source:"builtin"` 可区分来源。
> - 真机已验证（`modgen_test`）：4 套内置预设 `env new --preset → env end` 全套闭环；边界用例 `count=3` 同格围笼、`confine.top=false` 敞顶、悬空实体自动补玻璃底、未写 `at` 自动中心锚点、`at`+`confine:false` 多只自由生成、生物与限制笼重叠时结构化失败 `entity_placement_failed` 且无残留；`use_item` 对可放置地面消耗 1 蛋并生成生物，`env end` 扫描并清理。离线 `test_testenv*.py` **132 项**、全量 **267 项通过**。
>
> **v1.12.0 新增（2027-01-02 测试环境动作层扩展：actions[] 多步流水线）**
> - 环境声明支持 `actions: [...]`（1..64 步，与单步 `action` 互斥；旧 `action` 兼容保留）。步骤类型：`click` / `ui_click` / `spawn_egg` / `use_item` / `wait` / `expect_log` / `shot` / `none`；字段：`target`、`button`、`wait`、`timeout`、`expect_log`（字符串或字符串数组）、`shot`（截图标签）、`spawn_egg_pad`、`item`、`count`（1..64）、`confirm`。`click`/`ui_click` 必填 `target`，`expect_log` 步骤必填 `expect_log`，`shot` 步骤必填 `shot`；`item`/`count` 仅 `use_item`，`confirm` 仅 `ui_click`，`spawn_egg_pad` 仅 `spawn_egg`。
> - 流水线语义：按顺序逐步执行，任一步失败立即停（后续步骤不执行），环境保持 active；返回 `steps` / `total_steps` / `completed_steps` / `failed_step_index` / `failed_step` / `pipeline`；CLI 失败信封 `error.kind` 取失败步 `error_kind`、`stage:"action"`，`error.detail.action` 含同样诊断；环境仍 active，可 `modgen env act [环境ID]` 重跑。单步/旧 `action` 保持旧结果形状；`type:"none"` 跳过执行器。每个 `spawn_egg` 步骤可独立解析 `spawn_egg_pad`，同一地板格不同材质报 `conflict`，相同材质共用。
> - `ui_click`：`target` 选择器默认按节点名，支持 `name:` / `text:` / `cls:` / `id:` / `path:`（含 `/` 或 `path:` 走 fgui snapshot）；优先真实 GButton/可点击目标（避免选中带聚合文本的父容器），走 `fgui act op=click`（simulateClick，不占真实鼠标）；受保护节点需 `confirm:true`；失败 `action_ui_not_found` / `action_ui_click_failed` / `action_ui_confirm_required`。声明 `expect_log` 时点击前清调试日志缓冲。
> - `use_item`：`item` 可给 itemdef 数字 id（如 13400 嘟嘟鸟蛋）或名称字符串，`count` 1..64；有 `item` 时先 UGC `Backpack:AddItem` 放入快捷栏，再在屏幕中心右键使用当前手持物（默认 right）；v1.14.1 起默认校验消耗/新生成生物，见上方 1.14.1 说明；`verify:false` 可退回旧口径并建议配 `expect_log` 断言；声明 `expect_log` 时点击前清日志缓冲。
> - `wait` 独立等待 `wait` 秒（默认 0.5）；`expect_log` 独立轮询当前调试日志缓冲（不预先清空，默认 timeout 8s）；`shot` 独立走 `mwctl snap`；`ui_click`/`use_item` 可内嵌 `wait`/`expect_log`/`shot`。
> - 真机已验证（`modgen_test`）：`wait → shot → expect_log` 三步流水线；`use_item` 发蛋+右键生成 1 只生物并 `env end` 连同生物清理；`ui_click` 命中真实 GButton；失败流水线第 2 步失败即停、第 3 步未执行、保留 active、错误信封含 `failed_step_index=2`/`failed_step`。离线 `test_testenv*.py` 129 项、全量 **264 项通过**。

> **v1.11.1 修复/增强（2027-01-02 测试环境生物生命周期收口）**
> - `env use` 现在会同步声明生物（`entities`）：用 `Actor:IsExist` 回读 objid，缺失的按原数量/坐标补生成并更新 `runtime.entities`（返回 `entities.status=rebuilt|verified`）；动作层 `spawn_egg` 生成的生物存活则保留，丢失则 warning 并提示 `env act` 重跑（`runtime.action_missing_objids`）。
> - `env end`（非 keep）/`env delete` 清场前先按已登记 objid + `Area:GetAllCreaturesInAreaRange` 外包盒补集清生物，清完复核外包盒；仍有残留则抛 `entity_cleanup_failed` 并保留方块供重试，避免漏网生物随高空平台消失坠落。
> - 修复 `entities.confine` 两个真机问题：顶玻璃从生物头部格改为头顶上方 `y+2`；生成坐标取方块中心 `(x+0.5,y,z+0.5)`，避免围笼/贴墙时碰撞体积压进相邻方块导致生物当场消失。
> - 真机已验证（`modgen_test`）`env use` 补生物、存活不重复生成、`env end --keep` 保留生物、`env end/delete` 清扫外包盒未登记生物并清块；离线单测 **257 项通过**。
>
> **v1.11.0 新增（2027-01-02 测试环境动作层接通：click / spawn_egg 真机执行）**
> - `env new <spec.json>` 声明的 `action` 现在真实执行；新增 `modgen env act [环境ID]` 在 active 环境上单独重跑动作。`click` 按规划出的 `click_world` 走 `world click-block`（按钮/等待/日志断言/截图均可串）；`spawn_egg` 右键玩家脚下地板或 `spawn_egg_pad` 垫块（默认右键）。
> - `spawn_egg` 点击前后用 `Area:GetAllCreaturesInAreaRange` 对比外包盒范围内生物：成功把新生物 objid 写入动作结果与实例 `runtime.action_spawned_objids`，`env end/delete` 一并 `World:DespawnActor` 清理；若右键后没检测到新生物（空手/落点不对/等待不足）返回 `action_spawn_egg_no_creature` 失败信封（`stage:"action"`），环境保持 active，换好手持物后可用 `env act` 重跑。
> - 动作失败约定：不自动结束、不清场、不抛异常；CLI 返回 `mwce.result.v1` 失败信封，`error.kind` 取动作 `error_kind`、`stage:"action"`，`detail.instance_id` + `detail.action` 带完整动作明细，环境仍 active。
> - 真机已验证（`modgen_test`）：`env new` 自动 `click` 成功、动作断言失败保持 active、`env act` 重跑、`spawn_egg` 用「生物蛋-嘟嘟鸟」检测 `0→1` 只并登记 objid、空手 `env act` 失败、`env end` 自动 despawn（`requested=1, applied`）并清场/还原玩家。离线单测 **247 项通过**。
>
> **v1.10.0 新增（2027-01-02 测试环境主线起步：mwce_testenv 积木式环境）**
> - **`modgen env`**：`validate` / `plan` / `new` / `end` / `delete` / `use` / `save-preset` / `preset list|save|show|delete|instantiate` / `list` / `show`；环境声明 JSON 支持 `inner`、`enclosure`、`materials`、`protection`、`lighting`、`moblock`、`time`、`weather`、`player`、`objects`、`entities`、`action`、`cleanup`。
> - `env new <spec.json>` 建壳/落对象/生成生物/传送玩家/应用状态后保持 active；`env new --preset <预设名> [--overrides '<JSON>']` 短命令直接套预设（`validate`/`plan` 也支持 `--preset`）；`env preset instantiate` 的输出信封可自动解包喂给 `env new/validate/plan`。`env new --dry-run` 离线看计划。
> - 光照 `lighting.mode=auto|fixed`（`fixed` 按 `level` 控制）、方块批量读写、防爆壳 `action.spawn_egg_pad`、生物生成 `entities`（`mob`/`count`/`at`/`confine`，`confine:true` 默认四周+头顶透明玻璃块）均已落地；`env end` 回原位、还原状态并清空外包盒（`--keep` 保留快照）；`env delete` 强制清场删记录（含 kept 快照）；`env use` 原地补修方块并重新应用状态/站位。
> - 真机已验证：`env new/end/end --keep/use/delete/list/show/save-preset/preset list|show|instantiate`、`lighting auto/fixed` 还原、生物生成 `World:SpawnCreature` 与 `env end` 时 `DespawnActor`、透明玻璃笼 id=632、`env new --preset`。动作层执行（`action.click/spawn_egg/wait/expect_log/shot`）在 v1.11.0 接通；v1.11.1 起 `env use` 会重建缺失生物。
>
> **v1.9.2 真机修复（2027-01-01 首次真实游戏 `modgen_test` 世界部署 `mwtest` + `tp_probe` 实测暴露的 5 类缺陷）**
> - **P0 `workbench run` 崩溃**：`cmd_workbench` 的 `click_args` 只带 `coordinates`，而 `cmd_world_click_block` 只读 `coords/target` → `TypeError` 被顶层包成 `ExceptionGroup/internal_error`；现 `click-block` 依次兼容 `coords/coordinates/target`，`click_args` 三字段都填。`tests` 增加 `coordinates` 命名空间回归。
> - **P0 `test_params.lua` 永远回 `ERR 1`**：`TP:set` 成功返回 `old, value` 被 `handle_chat` 当 err；改返回 `old, nil`。真机探针 `tp_probe` 实测 `mwp set fuelNeed 1` → `OK key=fuelNeed old=10 new=1 overridden=true`，`list`/`clear` OK。
> - **P1 `click_block` 目标被同层平台格挡**：预设 `click_block.json` 的 `target_offset` 由 `[0,-1,2]` 改 `[0,0,2]`（目标放在平台顶面 y=150 同层，视线越过前方平台）；实际布局 target `[100,150,202]`。
> - **P1 夜间刷怪窗口**：`env_presets.py` 将 `moblock` 移到 `time`/`weather` 前（`sky → place×3 → moblock → time → weather → test_param×2`），避免设成夜晚后锁刷怪前被蝙蝠打死导致后续步骤失效；真机 `--param time=23 --param weather=1` 夜间 run 通过。
> - **P1 捕获态聊天丢消息 / 光标切换键**：新增 `_release_cursor_if_captured`，只在 `mwctl info` 出现 `捕获(captured): True` 时才 `cursor release`（该命令是切换键，重复按会重新捕获）；`_workbench_chat` 发送前自动释放，首次无回执 0.6s 同 seq 重发一次；`_tp_rpc` 同样带重试；`world click-block` 在 vdesk 右键无回执且本次 0 条新日志时补点一次（记 `click_retry`）。单测 fake bridge 带 `mwce_fake=True` 不触发真实 mwctl。
> - **真机验证**：`workbench run click_block --param size=5 --param alt=150 --param moblock=true --test-param fuelNeed=1 --expect-log "[MWTEST] EV PlayerClickBlock"` 连续 4/4 全绿（up/click/down 全 ok、`sky reused=25`、`mwp clear cleared=1`、截图 `foreground=true`/`frame_age_ms≈33–55`/完整路径）；夜间 `--param time=23 --param weather=1` 全绿并 down 还原到地面 `206,71,803 hours=8`；`workbench up/down` 真实执行成功。真机验证时 `testmod.lua` 为 1.9.1，探针 `tp_probe` 内嵌 1.9.2 修复后的 `test_params.lua`；本版将 testmod/脚本版本号统一升 1.9.2。
>
> **v1.9.1 修复（2027-01-01 自查补齐；1.9.0 功能不变）**
> - **TEST_PARAMS 真正下发到被测脚本**：`workbench up/run --test-param K=V` 改走 `mwp <seq> set k v` + 等 `[TEST] RSP`（与 `modgen testparams` 同一 `_tp_rpc`），不再误发到 mwtest 自己的 `param` 表；被测脚本未内嵌 `test_params.lua`/未 `TP:attach(self)` 时直接失败 `testparams_no_response`+hint，不静默假装已放宽。`workbench down` 同时 `param clear`（mwtest 调试表）+ `mwp clear`（被测脚本 TP）。
> - **`test_params.lua` 事件取值补全**：与 testmod 一样依次读 `event.content` → `event.CurEventParam.EventString` → `event.EventString`（真机封装下 content 为空也能收到 `mwp`）。
> - **`workbench down` 补全**：预开的 UI（`ui_opened`）会调用 `Player:HideUIView` 关闭（`ui_close` 步骤）；部分还原步骤失败时不再写 `restored_at`，备份保持可重试，已成功的子项（刷怪锁/UI）按实际结果清除。
> - **`sky` 复用已有高空平台**：testmod 返回 `reused=~N`；上次 `down` 留在高空的同类平台再次 `up/run` 时不因 `placed=0` 误报失败（给 warning，仅在平台格被异类方块占用时才失败）。
> - **预设参数校验**：`size` 必须是奇数（3~15）——以前传偶数会被 `testmod sky` 自动 +1，layout 与实际尺寸不符；现在 `env_presets` 直接报 `invalid_param`。`testparams` 增加 `--seq N` 可选参数。
> - **文档补齐**：`references/lua-api.md` §8.3 补 1.9.1 调试控制台命令与 `mwp`/TEST_PARAMS 协议。（真机链路验证见 v1.9.2）
>
> **v1.9.0 新增（2027-01-01 工作日 backlog：声明式测试工位 / TEST_PARAMS / testmod 调试控制台 / UGC 全量 API 归档）**
> - **声明式测试工位 `modgen workbench`**：预设放 `tools\env_presets\*.json`（`click_block`、`empty_sky`）+ 解析器 `tools\env_presets.py`。AI 只声明环境（`--param block=100 --param fill=2 --param ground=grass --param size=7 --param alt=150 --param time=23 --param weather=1 --param moblock=true --param ui=<uiid>`），工具负责造高空平台/目标方块/站到站位/开 UI/复位。子命令 `list | show <preset> | up <preset> | run <preset> | down`；`up` 前检查 `mwtest` 已部署（缺→`mwtest_not_deployed`+部署 hint，不自动加组件），`ping` 记基线并备份到 `%LOCALAPPDATA%\MWCE\logs\workbench_last.json`（`MWCE_WORKBENCH_BACKUP` 覆盖）；`down` 撤刷怪锁/送回原位/恢复时间天气/清 TEST_PARAMS/复核 ping（二次 down 返回 `already_restored`；可能留下的高空平台记在 `leftover_platform`）；`run` = `up` →（有 target 且未设 ui）`ensure-play` → `world click-block`（支持 `--expect-log/--button/--safe/--allow-vdesk-left/--shot/--rounds...`）→ 默认 `down`（`--keep` 跳过）；`--dry-run` 离线出计划（不连 mwrc）。`list/show/dry-run` 离线可跑。
> - **TEST_PARAMS 条件降级**：`modgen workbench ... --test-param KEY=VALUE`（可多次，进 `relaxed_params/relaxed_notice`）经 `mwp <alpha> set k v` 下发到被测脚本的 `test_params.lua` 并等 `[TEST] RSP` 回执（v1.9.1 修正：不再发到 mwtest 自己的 param 表）；`modgen testparams set <key> <value> | list | clear [key] [--timeout 8] [--seq N] [--dry-run]`（dry-run 离线）发同样 `mwp` 并等 `[TEST] RSP <seq>` 回执，无回执给 `testparams_no_response`+hint（内嵌 `test_params.lua` 并 `TP:attach(self)`）。模组侧标准助手 `modgen\test_params.lua`（`MWCE_TestParams(defaults)` → `TP:get/set/clear/overrides_text/handle_chat/attach(script)`；未知 key 返回 `nil,"unknown_key"`；`TP:attach(script)` 注册 `PlayerInputContent` 并打印 `[TEST] READY test_params attached`；事件原文兼容 `content`/`CurEventParam.EventString`/`EventString`）。
> - **`modgen\testmod.lua` 升 1.9.1（完整调试控制台）**：新增 `block x y z`（读方块）、`place bid x y z`（`Block:PlaceBlock` + 回读 `was/now`）、`fill bid x1 y1 z1 x2 y2 z2`（闭区间，体积上限 512）、`param set/get/list/clear`（`testParams` 表）；`sky` 对已有同类平台返回 `reused=~N`（可复用）；原 `ping/time/weather/moblock/tp/sky/echo` 保留；BOOT `version=1.9.1`。
> - **UGC 全量 API 归档**：只读扫描 21 个命名空间与 12-29 一致，归档 `references\ugc_surface_20270101.txt/.json`；`references\lua-api.md` 新增 **§9 全量 UGC API 沙箱扫描**（计数表 + nil 列表 + 复现命令）。⚠ 本轮未部署 `mwtest`、未写入任何世界，`workbench/testparams` 真机链路待后续单独验证。
>
> **v1.8.0 新增（2027-01-01 第三轮真机反馈：正确性/防护/测试环境）**
> - **P0 修复**：`world set/fill` 的 `new_op_id` NameError（不再依赖 minidive_link，离线也能用）；所有命令非连接异常也返回结构化 `{ok:false, error_kind:"internal_error", stage, error, hint}`（退出码 1，不再整屏 Python traceback；`MWCE_DEBUG=1` 才在 stderr 打 traceback）。
> - **自定义方块写入**：`world set/fill` 的 `id` 支持数值 / prefab UUID（`r0_...`）/ prefab 名字（精确或唯一子串），`--owid` 可覆盖（默认读当前世界 `GetCurOwid`）。minidive 报 `Unknown block ID` 时自动切换受控 `CurWorld:setBlockAll` 写入并逐格回读验证，journal 存 `%LOCALAPPDATA%\MWCE\world_ops\<op>.json`（`MWCE_WORLD_OPS_DIR` 可覆盖），`world restore --op` 自动识别还原。新命令 `modgen world id-map` 列 数值 id↔prefab UUID↔名字；`world get --with-uuid` 给读数附带 `uuid/prefab_name/is_custom_prefab`。
> - **vdesk 捕获态左键防护**：`world click-block` / `play --target` 的 `--button` 默认改为自动（vdesk 捕获态→右键，Console→左键）；vdesk 显式 `--button left` 默认拒绝（`stage:"vdesk-left-refused"`），确需加 `--allow-vdesk-left`；`--safe` 一律禁左键。点击前后探测目标方块，方块从非 0 变 0 立即 `stage:"block_broken", block_broken:true`；新 `--shot [TAG]` 点完自动截图。落点脚下方块探测写入 `landing_foot_block_id/coords`。
> - **调试日志 200 条满缓冲告警**：`modgen logs` 返回 `total_groups/total_messages/buffer_full/truncated`（≥200 组即满），满时 hint 提示 `modgen logs --clear`；`--clear` 返回 `cleared_count/cleared_groups/entries_are_before_clear`；`logs --wait-new/follow` 在满缓冲且无新日志时直接 `{ok:false, error_kind:"log_buffer_full"}` 而非干等。`--tail` 别名 `--limit`。
> - **play 语义明确**：`already_playing/was_playing_before_deploy` 固定表示整条命令开始前是否已在试玩；`entered_playtest` 表示本次是否触发进试玩（含 `--script` 部署时自动进试玩，同时给 `deploy_entered_playtest/state_initial/state_before_play_phase/already_playing_after_deploy`）；`--fresh-ui` 作为 `--no-fresh-ui` 的 no-op 别名（默认就清 UI）；`--safe/--allow-vdesk-left` 透传 click-block。顶层输出新增 `game_session`。
> - **testenv 测试环境一条龙**：`modgen testenv`（需已部署 `mwtest`，否则结构化 `mwtest_not_deployed` + 部署 hint）依次 `ping` 记基线备份 → `sky --size 5 --alt 150 --block auto`（auto/grass=100/brown=101/数字 id）→ `--time H` → `--weather ID` → `--moblock on|off` → 复核 `ping`；支持 `--no-sky --dry-run --timeout`，`--restore` 按备份还原（刷怪锁/坐标/时间/天气）。备份在 `%LOCALAPPDATA%\MWCE\logs\testenv_last.json`（`MWCE_TESTENV_BACKUP` 可覆盖）。
> - **其他**：`modgen shot --tag/--name TAG` 走 mwctl snap 返回 `path/foreground/frame_age_ms` 完整结构化字段（路径不截断）；`hide_all_ui_views` 返回 `scope:"current_map"`、`items[{uiid,name,record,source}]`、`leftover_test_uiids`；`runlog` 新一轮会归档并清理上一轮 `user_hint.txt`，输出 `hint_round_id/hint_ts/hint_source/hint_current`，`mwctl info` 只显示当前轮 hint；`mwctl session_status` 与 `mwctl info` 新增 `game_session`；`testmod.lua` 升 1.8.0（`sky [size] [alt] [block]`）。
> - **⛔ 强制条款见 §6 红线与 §I**：玩法模式放方块/摆测试格/放机器/改地形前必须先建高空测试环境（`mwtest` + `modgen testenv` / `chat sky`）。

> **v1.7.0 新增（2027-01-01 第二轮真机反馈 10 项）**
> - 连接失败结构化：mwrc 监听但游戏未注入/已断开（含 `ToolError: No game client connected`）不再抛整屏 traceback，返回 `{ok:false, error_kind:"not_connected", hint}`，退出码 1。
> - `mwctl` 新增 `state` 的 `world_list`（开始游戏·世界卡片网格）与大厅识别；新增 `mwctl enter-world <世界名> [--edit]` 冷启动一条龙（主菜单→大厅→世界卡片→详情「编辑模式/打开地图」→世界），世界名 OCR 支持宽松匹配（`modgen_test` ↔ `modgen test`、`冰封末日mod` ↔ `冰封末日m`）；`do`/`ask` 短语新增「进入游戏」「开始游戏」。
> - mwctl 设计坐标↔窗口像素换算修正（`see`/`find` 的坐标可直接喂给 `mwctl click X Y`，不再偏 8/32px）；`mwctl.py` 现在用 `sys.exit(main())` 正确返回退出码。
> - `modgen play` 新增 `--script F --name N [--deploy-timeout 2.0]`（先部署/更新组件再冒烟，留在试玩态）；`play.shot` 改为结构化字段 `path/tag/width/height/foreground/frame_age_ms/captured_at`（路径不截断）；`--back-to-editor` 前先 `cursor release` 再点编辑地图按钮。
> - `modgen logs --grep` 0 匹配时给出 hint：聊天栏/Toast 不进调试日志，请用 `print` 输出断言标记。
> - `world aim/click-block --move-to` 输出拆分：`move_to.target/requested` 为目标，`player_after_setpos` 为 SetPosition 后立即读回，`move_to.landed_player/landed_delta` 与顶层 `player` 为物理落地坐标。
> - `modgen ui get --brief` 只回 id/text/x/y/width/height/autoSizeType/horizontalAlign/verticalAlign/warnings 十个精简字段。
> - `mwrc\start.ps1` 新增 `-WaitForGame` / `-WaitForGameSec 120` 与游戏未启动时的下一步提示。
> - **⛔ 仍然不要点 UI 编辑器顶栏「脚本」按钮**（v1.5.0 P0 实测会拉起 VisualCode 卡死 minigameapp / 断开 mwrc）；界面脚本只走 `modgen ui-script get/save`。

> **v1.6.0 新增（1.5.0 反馈收尾）**
> - `modgen play` 组合冒烟：编辑器态自动点试玩 → `--fresh-ui` 隐藏残留 UI → `mwctl ensure-play` 切准星 → `--move-to/--stand-offset` 换站位 → `--target X Y Z` 点方块 + `--expect-log` 断言 → `--shot [TAG]` 截图；默认留在试玩，`--back-to-editor` 才退出。
> - `ui add` 新 label 默认沿用工程里模板同类 label 已启用的 `autoSizeType`（找不到就回退 3，可用 `--no-default-label-style` 关掉）；`ui img-import --node` 也支持 `_12` 短 ID。
> - `modgen logs --follow` 现在是真流式：新匹配日志立刻以 NDJSON 行（`{"event":"log",...}`）逐条打印，结束后追加汇总 JSON。
> - **⛔ 仍然不要点 UI 编辑器顶栏「脚本」按钮**（v1.5.0 P0 实测会拉起 VisualCode 卡死 minigameapp / 断开 mwrc）；界面脚本只走 `modgen ui-script get/save`。
```
state [--with-world] [--owid N]          isEditorMode + 脚本组件列表 + OWID + 玩家坐标；v1.5.0 额外返回 world_component_count / ui_script_count / ui_scripts，
                                        并给每个组件标 role（world_script / trigger / ui_script）。attached=false 的 script 是 UI 界面脚本（ScriptDev，正常）
list                                    列脚本组件（uiid / displayName / runEnv / sourceType / attached / scope）
logs [--grep S] [--component X] [--tail 50 | --limit 50] [--level print|warn|error] [--clear]
     [--wait-new] [--follow] [--interval 0.5] [--timeout 15]
                                        读游戏内真实脚本调试日志（read_debug_log）：按消息时间戳排序 + tail/--limit 取最后 N 条（P1-3/4）
                                        v1.5.0：--wait-new 先记下当前日志，等到出现新的匹配日志再返回（超时 ok:false）
                                        v1.6.0：--follow 真流式——新匹配日志立刻打印 NDJSON 行 {"event":"log",seq,time,level,cmp_name,message,param}，
                                        结束后再输出汇总 JSON（含 streamed/stream_format:"ndjson"）；--interval 控制轮询秒
                                        ⚠ 触发器组的 message 是「输出%1%2」模板，实际值在 param；--grep 同时匹配 message 与 param
                                        v1.7.0：--grep 0 匹配时输出 hint——聊天栏/Toast 不进入调试日志，请用 print 输出标记
                                        v1.8.0：输出 total_groups/total_messages/buffer_full/truncated（游戏日志缓冲 200 组封顶）；
                                        满时 hint 提示 `modgen logs --clear`；--clear 返回 cleared_count/cleared_groups/entries_are_before_clear；
                                        --wait-new/--follow 遇满缓冲且无新日志 → ok:false,error_kind:"log_buffer_full"；--limit 为 --tail 别名
check   --script F                      静态检查：CheckCmpCode（语法 + 必须 return table）+ Python 静态检查（Script:xxx 静默陷阱等）
run     --script F --name N [--display-name X] [--expect S ...] [--timeout 20]
        [--keep-playing] [--keep-pos] [--new] [--owid N] [--out FILE]
        [--open-ui UIID] [--send-chat TEXT ...] [--recent-logs 15] [--no-release-cursor] [--fresh-ui]
        [--allow-static] [--ignore-other-errors]
                                        建/更新组件 → 挂世界 → 窗口归位 → 试玩 → 释放光标 → (开UI/发聊天) → 读全量日志按组件过滤 → 诊断 → 回编辑器
                                        --keep-pos（P2-①）：点试玩前用 minidive 记玩家坐标，进试玩后 UGC Lua Actor:SetPosition 放回原位
                                        （否则试玩会把玩家重置到出生点；相机朝向不还原）
                                        --fresh-ui（v1.5.0）：进试玩后先对本世界所有 UI 工程调 HideUIView，清掉「试玩自动恢复上次 UI」再执行 --open-ui/--send-chat
                                        结果 v1.5.0 起带 deployed / phase / error_kind；--expect 没匹配到但已部署时 diagnosis.phase=expect_missing、
                                        error_kind=expect_assertion，并明确提示「聊天栏 Chat:SendSystemMsg 不会进调试日志」

play    [--target X Y Z] [--button auto|left|right] [--safe] [--allow-vdesk-left] [--rounds 8] [--deg-per-px 0.165]
        [--steps 8] [--max-step 160] [--settle 0.35] [--wait 0.8] [--expect-log SUBSTR ...]
        [--move-to X Y Z | --stand-offset DX DY DZ] [--shot [TAG]]
        [--script F --name N [--deploy-timeout 2.0]]
        [--fresh-ui | --no-fresh-ui] [--no-capture] [--ensure-timeout 15] [--retries 4] [--enter-timeout 30]
        [--back-to-editor] [--out FILE]
                                        v1.6.0 组合冒烟（已在试玩态则自动跳过“进入试玩”）：
                                        编辑器点 runModel 进试玩 → fixwin → fresh-ui 隐藏残留 UI → mwctl ensure-play 切准星捕获态
                                        → 有 --target 时走 world click-block（支持 --move-to/--stand-offset、--expect-log、--button）
                                        → 无 --target 时可只 --move-to 传送 / --expect-log 清缓存后等新日志断言
                                        → --shot 调 mwctl snap（默认 TAG=play_smoke）→ 默认留在试玩；--back-to-editor 才退出
                                        输出 steps[] + entered_playtest / fresh_ui / ensure_play / click_block / shot；任一步失败带 stage/error/hint
                                        v1.7.0：--script F --name N 先部署/更新组件并留在试玩态，再继续冒烟（--deploy-timeout 默认 2.0s；
                                        部署失败 stage=deploy、deploy_fatal=true；部署成功但无日志不算失败）；
                                        play.shot 结构化 {ok,tag,path,width,height,foreground,frame_age_ms,captured_at}
                                        （不再存被截断的 shot.detail）；--back-to-editor 前先释放准星捕获再 ensure_editor
                                        v1.8.0：--fresh-ui 为 no-op 别名（默认已清 UI；--no-fresh-ui 关闭）；--button 默认 auto
                                        （vdesk 捕获态→right，Console→left）；--safe/--allow-vdesk-left 透传 click-block；
                                        already_playing/was_playing_before_deploy=整条命令开始前是否已在试玩，
                                        entered_playtest=本次是否触发进试玩（含 --script 部署触发；另给 deploy_entered_playtest /
                                        state_initial / state_before_play_phase / already_playing_after_deploy）；顶层带 game_session
heal    --script F --name N [--expect S ...] [--rounds 3] [--fixer "<cmd>"] [--workdir D]
                                        跑失败 → 写 request_roundN.json → 改脚本 → 重试（自修循环）
delete  --name N | --uiid ID            卸挂 + OnSaveEditData + 删资源索引
attach  --name N | --uiid ID            重新挂到世界
cleanup --prefix modgen_                按 displayName 前缀批量删
trigger blocks [--type event|condition|action|value] [--search S] [--id ID] [--limit 50] [--catalog P]
                                        离线查积木目录（1362 条：事件 232/条件 126/动作 526/取值 478）；--id 看完整模板与参数定义
trigger validate --spec S.json          离线校验 spec：积木 id/类别/paramid 是否存在/参数值为标量/expect 格式
trigger refresh [--no-create] [--create-name N]  在线：打开 VisualCode 重 dump 全量积木定义到本地 trigger_blocks.json
trigger apply --spec S.json [--uiid U | --name N | --create-name N] [--no-create] [--expect S] [--wait 3] [--skip-playtest]
                                        校验 → 找/自动建触发器组件并挂世界 → 造块串链 → 保存 → 试玩 → 日志验证
trigger --spec S.json ...               旧用法，等价 trigger apply（兼容保留）
blueprint list [--filter S]             官方蓝图目录
blueprint place (--name N | --key K) --x X --y Y --z Z [--rotate 90] [--mirror] [--replace-all]
prefab --action list | tree [--uuid U]
prefab --action materials [--filter 图片]           已导入图片 → 材质 id（8_s_xxx）
prefab --action create --name N --material 图片4|8_s_xxx|s_xxx [--kind model|basic] [--no-save]   自定义方块
prefab --action create --kind item --item-kind food --name N [--icon 图片名|s_xxx] [--desc S] [--stack N] [--props JSON]
                                        道具 prefab（item-kind: mess|tool|bow|projectile_item|food|equipment|gun；秒级）
texture import --png F [--no-save] [--keep-open]    128/256 PNG → 图片资源 + 自定义方块 prefab + 保存（~12.5s）
modpack list [--lib all|map]            模组库
modpack create --name N --prefab U|名字 [--prefab ...] [--desc S]   → data/ugc/mods/<uuid>.mod
modpack show --uuid U | delete --uuid U
world info                              玩家坐标 + 世界 token
world aim X Y Z [--rounds 8] [--deg-per-px 0.165] [--steps 8] [--max-step 160] [--settle 0.35] [--dry-run]
          [--move-to X Y Z | --stand-offset DX DY DZ]
                                        v1.2.0 重写（UGC 实况闭环，需在试玩·准星态）：读 Actor:GetFaceYaw/Pitch + Player:GetRayOriginPos + Player:GetAimPos
                                        → 算目标角 → mwctl relmove → 读回按实测 Δ角/px 更新增益 → 直到 Player:GetAimPos == 目标方块 (X,Y,Z)
                                        输出 {ok,hit,rounds,aim_pos,aim_block_id,player,eye,yaw,pitch,target_yaw,target_pitch,err_*,deg_per_px,history}
                                        v1.5.0：连续 3 轮被同一邻格挡住提前停，返回 blocked_by{coords,block_id} + 明确遮挡报错；
                                        --move-to 直接传送到站位，--stand-offset 传送到 目标方块+偏移（如 1 1 0）
                                        v1.7.0：--move-to 输出拆分 move_to.target/requested（请求目标）、player_after_setpos（SetPosition 后立即读回）、
                                        move_to.landed_player/landed_delta（物理落地）与顶层 player（最终落地），不再把 Y=65 请求值误当传送失败
                                        编辑器态没有 GetAimPos → 返回 ok:false + hint「先点试玩」；灵敏度随鼠标加速漂 → 所以必须闭环别手算
world click-block X Y Z [--button auto|left|right] [--safe] [--allow-vdesk-left] [--rounds 8] [--steps 8] [--max-step 160] [--wait 0.8]
          [--expect-log SUBSTR ...] [--no-aim] [--dry-run] [--move-to X Y Z | --stand-offset DX DY DZ] [--shot [TAG]]
                                        v1.2.0 新增：先 world aim 对准 → 对屏幕中心（设计坐标 648,391）`mwctl click --allow-captured` 真点一下
                                        左键=PlayerClickBlock，右键=使用/交互；--expect-log 点击前先清空 read_debug_log 缓存，点完 --wait 秒后断言（可多次=AND）
                                        输出 {ok,aim,clicked,after,matched_logs,missing_logs,logs_tail}；--dry-run 只瞄准不点
                                        v1.5.0：被邻格挡住时顶层带 blocked_by；支持 --move-to/--stand-offset 自动换站位
                                        v1.8.0：--button 默认 auto（vdesk 捕获态→right，Console→left；输出 button_defaulted/button_safe/vdesk/game_session）；
                                        vdesk 显式 --button left 默认拒绝（stage:"vdesk-left-refused", clicked:false, vdesk_left_click_unreliable:true），
                                        确需加 --allow-vdesk-left（带 warning）；--safe 禁左键（stage:"safe-left-refused"）；
                                        点击前后各探测目标方块（target_before/target_after），非 0→0 立即 ok:false, stage:"block_broken", block_broken:true；
                                        --shot [TAG] 点完自动 mwctl snap 嵌入 shot；--move-to 落点脚下方块写 landing_foot_block_id/coords
world stand X Y Z                       v1.5.0：试玩中用 Actor:SetPosition 把玩家传送到指定站位（配合 aim/click-block 绕开邻格遮挡，返回 player 复核；v1.7.0 另给 player_after_setpos / landed_delta）
world get X Y Z [...] [--with-uuid] [--owid N]
                                        读若干方块；v1.8.0 --with-uuid 附加每块 uuid/prefab_name/is_custom_prefab 与 id_map 状态
world id-map [--owid N]                 v1.8.0：列 当前世界 数值 id ↔ prefab UUID ↔ prefab 名（自定义方块可传给 world set/fill）
world box X0 Y0 Z0 X1 Y1 Z1 [--top 20] [--max 4096] [--chunk-limit 65536]
                                        扫长方体区域 → 方块直方图（P2-④：格数 > --max 自动分块读，不再直接报错；> --chunk-limit 才拒绝并提示缩小）
world set X Y Z id [--data D] [--owid N] 设一格（id 可为数值 / prefab UUID / prefab 名字；自动 journal 可 restore；
                                        v1.8.0 遇 minidive Unknown block ID 自动改用 mwrc global CurWorld:setBlockAll 写入并逐格回读验证，
                                        journal 在 %LOCALAPPDATA%\MWCE\world_ops\<op>.json，返回 via:"mwce_custom_lua"）
world fill X0 Y0 Z0 X1 Y1 Z1 id [--replace] [--dry-run] [--owid N]
                                        填区域（id 同 set；每批自动回退自定义写入，journal 记录每批）
world restore --op OP                  按 operation_id 还原（自动识别自定义方块 journal；支持 conflict 检测）
ui list [--include-templates]           自定义 UI：列世界里的 UI 工程（uiid/name/nodecount/script_components/bound_script_components；顶层另有 ui_script_components[].bound_uiids）
ui templates | types | images [--name-contains S]   内置模板名 / 14 种元素类型 / 官方图库(1279 张)
ui create --name N [--template dialog_panel|hud_status_panel|shop_panel|evaluation_panel|quest_tracker|inventory_panel|skill_bar|scoreboard_panel|status_panel|tutorial_popup|simple]
          [--open-editor] [--keep-open] [--no-bind]      建 UI 工程（默认 bind_to_scene）
ui tree --uiid U [--json]               节点树（自动 open_editor 兜底）
ui add --uiid U --type label|texture|button|progressbar|grid|... [--parent P] [--name N] [--attrs JSON] [--children JSON|@file]
                                        [--no-default-label-style]
                                        加节点；--children 可一次加整棵子树。v1.5.0：数值型 x/y/width/height 且没显式写 *IsPer 时
                                        自动补 posXIsPer/posYIsPer/widthIsPer/heightIsPer=false（不再默认百分比）；返回 auto_percent_flags
                                        v1.6.0：新增/子树含 label 时，默认沿用工程里模板同类 label 已启用的 autoSizeType
                                        （读不到就回退 3），add 后用 Lua SetAutoSizeType 应用到新增 label，返回 default_label_style
                                        {autoSizeType,source,from_node_id,applied_to,skipped,errors}；--no-default-label-style 可关
ui set --uiid U --node N --props JSON   改节点 x/y/width/height/alpha/visible…（node 支持 _12 短 ID 自动补全）
ui setcomp --uiid U --node N --property text|resId|fontSize|color|autoSizeType|textAlign|... --value V
                                        改元件属性；v1.5.0：autoSizeType 走 Lua node:SetAutoSizeType(N)（不再报 unsupported property）；
                                        textAlign 接受 [h,v] 或 "h,v" 走 node:SetTextAlign(h,v)；其他不支持属性会给 ui raw-lua 逃生提示
ui move --uiid U --node N --to PARENT [--index I]    挪节点（node/to 支持短 ID）
ui save|open|close --uiid U             保存 / 打开编辑器 / 关闭（改完必须 save）
ui delete --uiid U --confirm            删 UI 工程
ui get --uiid U --node N [--brief]       读单节点属性（含 relation/sizeRelation/pivotX/posXIsPer…；支持短 ID）
                                        v1.5.0：_hasAutoSizeType:false 时返回 warnings[]，提示对齐可能不生效及修复命令
                                        v1.7.0：--brief 只回 id/text/x/y/width/height/autoSizeType/horizontalAlign/verticalAlign/warnings
                                        （单节点全量属性 80+ 行，日常查对齐信息用 --brief）
ui del-node --uiid U --node N --confirm  删单个节点（delete_asset kind=ui_node）
ui dup --uiid U --node N [--to P] [--name 新名]   复制节点（模型层 PasteNode，自动 save+close+open 重建视图）
ui anchor --uiid U --node N [--relation-h 1|2|3] [--relation-v 1|2|3] [--size-relation 1|2|3]
          [--pivot-x F --pivot-y F] [--pos-x-per on|off] [--pos-y-per on|off] [--w-per on|off] [--h-per on|off]
                                          锚点/百分比/轴心（ui_set 不支持这些，必须走这里；改完要 ui save；支持短 ID）
ui inspect --uiid U                      v1.5.0：批量检查所有 label 的 autoSizeType/对齐/outlineSize → label_count/issues/labels
                                        issues 含 autoSizeType_disabled + fix 命令，提前发现「设置成功但渲染不生效」
ui style --uiid U --node N [--auto-size 3] [--align-h 0|1|2] [--align-v 0|1|2] [--font-size N] [--outline-size N] [--save]
                                        v1.5.0：常用 FGUI 样式一次改（autoSize/对齐走 Lua setter；font/outline 走 ui_set；--save 自动保存）
ui raw-lua --uiid U --node N (--code 'Lua' | --file x.lua) [--save]
                                        v1.5.0 逃生口：自动 ResolveModelFresh+FindNode，snippet 里可直接用 model/node/R；返回 OK/ERR 行
ui opt --uiid U [--open-show-mouse on|off] [--open-other-close-me on|off] [--mask on|off] [--mask-touch on|off] [--level N] [--system-level 0~4]
                                          工程级开关（openShowMouse 默认 false=玩家点不到按钮；level 越大越上层）
                                          返回 before / after / changed / saved；⚠ 正在跑的试玩不会立刻变 → 重进试玩或重新 OpenUIView 才生效
ui getopt --uiid U                       只读：把全部工程开关读一遍（getOpenShowMouse/getOpenOtherCloseMe/getMaskSwitch/getMaskTouchSwitch/getLayerLevel/GetSystemLayerDefine）
ui test-open --uiid U [--close] [--no-shot]   试玩中直接 Player:OpenUIView / HideUIView 打开/关掉这个 UI（编辑器态不行，要先 run --keep-playing）
ui-script get --uiid U [--script-id c...] [--file out.lua]    读 UI 工程的「界面脚本」（独立 ScriptDev 组件，不挂世界、list 看不到）
ui-script save --uiid U --file in.lua [--no-check] [--allow-static]   写回界面脚本（默认 check:true + Python 静态检查；error 会拦）
ui-script create --uiid U [--display-name N] [--file in.lua] [--force]   v1.14.0：走官方数据路径新建 ScriptDev + 绑定 UI 工程 + 保存落盘（可同时写代码；已有绑定默认复用）
ui-script bind --uiid U --script-id c... [--file in.lua]                 v1.14.0：把已有 ScriptDev 绑定到 UI 工程并保存
                                          ← 顶层别名，等价于 `ui ui-script get|save|create|bind ...`；组件匹配顺序：--script-id → 实际绑定(bound) → id 前缀 c<uiid> → 源码里含 uiid → 唯一候选
ui img-list                             地图图片库（本地导入图 + 官方图）→ id / name / resId(8_<id>)
ui img-import --png F [--name N] [--uiid U --node N] [--no-save]
                                        本地 PNG/GIF → 地图图片资源（= 编辑器「上传图片→本地选图」同一条通道，无弹窗）；给 --uiid/--node 顺手 SetIcon + save
                                        v1.6.0：--node 支持 _12 短 ID（先解析再导入，找不到直接报错不浪费入库）
shot [--tag TAG | --name TAG]           截屏：带 --tag 走 mwctl snap（结构化 path/foreground/frame_age_ms/width/height，路径不截断）；
                                        不带 tag 保留旧 fgui shot（只返回路径）
testenv [--size 5] [--alt 150] [--block auto|grass|brown|数字id] [--time H] [--weather ID]
        [--moblock on|off] [--restore] [--no-sky] [--timeout 8.0] [--dry-run]
                                        v1.8.0：测试环境一条龙（依赖已部署 mwtest；未部署返回 error_kind:"mwtest_not_deployed"+hint，不自动添加组件）
                                        正常：ping 记基线并备份 → sky → time → weather → moblock → ping 复核；备份 %LOCALAPPDATA%\MWCE\logs\testenv_last.json
                                        --restore：按备份恢复 刷怪锁(若曾锁)/玩家坐标/时间/天气；--dry-run 只输出每条要发的聊天指令
env validate|plan|new <spec.json | -> [--origin X Y Z] [--dry-run] [--bedrock-id N]
env validate|plan|new --preset <预设名> [--overrides '<JSON>']     v1.10.0：积木式测试环境；--preset 为短命令
env act [环境ID]                                                   v1.12.0：在 active 环境上重跑声明动作流水线（actions[] / 旧 action）
env end [环境ID] [--keep] | delete <环境ID> | use <环境ID> | list | show <环境ID>
env save-preset <环境ID> <预设名> [--include a,b | --exclude a,b]
env preset list | show <名> | save <名> <spec.json> [--include a,b | --exclude a,b] | delete <名> | instantiate <名> [--overrides '<JSON>']
                                        v1.13.0：内置 empty_room / click_block / mob_cage / action_pipeline 自动可见；同名用户预设优先，内置不可删除。
                                        env 环境声明含 inner / enclosure / materials / protection / lighting / moblock / time / weather /
                                        player / objects / entities / action / actions / cleanup；new 保持 active，end 默认回原位+还原+清场，
                                        end --keep 存不可变快照，delete 强制清场删记录（含 kept）。new --preset 可直接套预设生成。
                                        v1.12.0：actions[] 多步流水线支持 click/ui_click/spawn_egg/use_item/wait/expect_log/shot/none；
                                        任一步失败即停并保留 active，错误信封带 failed_step_index/failed_step/steps；单步/旧 action 兼容。
                                        new 会自动执行声明的动作；可用 env act 重跑；spawn_egg 生成的新生物会登记进实例并在 end/delete 时自动清理。
                                        v1.14.1：use_item 支持 verify（默认 true）：校验物品消耗数量 + 环境外包盒新生成生物差集，
                                        失败 action_use_item_no_effect / unverifiable / give_failed；AddItem 未入包时快捷栏空格 SetGridItem 兜底。
                                        跑 use_item 前须在试玩捕获态（modgen play / mwctl ensure-play），look_at 仍不会自动落实。
                                        v1.11.1：env use 回读并补建缺失的 entities 生物（spawn_egg 生物存活保留，缺失提示 env act）；
                                        env end（非 keep）/delete 清场前先清外包盒全部生物（含未登记），残留则失败保留方块供重试。
workbench list | show <preset> | up <preset> | run <preset> | down
        [--param K=V ...] [--test-param KEY=VALUE ...] [--timeout 8] [--dry-run] [--keep]
        [--expect-log SUBSTR ...] [--button left|right] [--safe] [--allow-vdesk-left] [--shot [TAG]]
        [--rounds 8] [--deg-per-px 0.165] [--steps 8] [--max-step 160] [--settle 0.35] [--wait 0.8] [--no-ensure-play]
                                        v1.9.1：声明式测试工位（preset: click_block | empty_sky，定义在 tools\env_presets\*.json；size 必须奇数）
                                        list/show/dry-run 离线；up 检查 mwtest 已部署 → ping 基线备份 → sky/place/time/weather/moblock/ui_open/tp/test_param（mwp）
                                        run = up →（有 target 且未设 ui）mwctl ensure-play → world click-block → 默认 down 还原（--keep 跳过）；
                                        无 target 可 --shot [TAG]（--expect-log 会被忽略并给 warning）；ok = up.ok and core_ok and down_ok
                                        down：撤 moblock → 关预开 UI(ui_close) → 原位置 tp → time → weather → param clear → mwp clear → ping；
                                        有步骤失败时不写 restored_at，备份可重试；全部成功二次 down 返回 already_restored
                                        备份 %LOCALAPPDATA%\MWCE\logs\workbench_last.json（MWCE_WORKBENCH_BACKUP 可覆盖）
testparams set <key> <value> | list | clear [key] [--timeout 8] [--seq N] [--dry-run]
                                        v1.9.1：TEST_PARAMS 条件降级（聊天 `mwp <alpha> ...` → 等 [TEST] RSP 回执 → 解析 k=v）；
                                        dry-run 离线出聊天编码；无回执 → error_kind:"testparams_no_response" + hint（内嵌 test_params.lua / TP:attach）
```

**退出码**：run / play / heal / trigger / blueprint / prefab / shot / world / texture / modpack / ui-script / chat / testenv / workbench / testparams → 0=ok；2=`need_fix`（heal 需要外部修复）；1=失败。`state`/`list`/`check` 恒 0。
**v1.7.0 连接失败 / v1.8.0 内部异常**：任意命令遇到 mwrc 未启动、连接拒绝、或 `No game client connected`（mwrc 监听但游戏未注入/已断开）→ 不抛 traceback，stdout 输出 `{ok:false, error_kind:"not_connected", error, hint, url, detail}`，退出码 1；按 hint 重跑 `mwrc\start.ps1` 注入。其他未预期异常 → `{ok:false, error_kind:"internal_error", stage:"<命令>", error, hint}`，退出码 1；设置 `MWCE_DEBUG=1` 才在 stderr 打印 traceback。
**v1.5.0 run 结果口径**：顶层新增 `deployed`（组件已建/已更新并尝试挂世界）、`phase`（passed / expect_missing / runtime / no_output / ...）、`error_kind`；`--expect` 不匹配但组件已部署时退出码仍为 1，但 stdout/summary 明确写「已部署并进入试玩，但 --expect 断言失败（聊天栏消息不会进调试日志）」，不再和「部署失败」混为一谈。
**会话保护（P0-4 / P2-18 / P0-1 修正）**：只有「游戏在 Console 会话（session 1）里跑 + 本命令也在 session 1」才算会话降级 → stderr 打「会话降级」警告（会抢鼠标/键盘/焦点），结果 JSON 多出 `session` / `vdesk` / `session_warning` 字段；`MWCE_REQUIRE_VDESK=1` 则直接拒绝执行（ok:false，退出码 1）。
**P0-1 起**：vdesk 开着时，只要**游戏进程在 vdesk 子会话里**（或本进程就在子会话里），`state/list/check/…`（走 11460 MCP 的）都算 `vdesk=true`、不再误报降级；`session` = 真正执行侧会话（走 11460 时 = mwrc 服务进程所在会话；`world` 转发后 = 子会话），`caller_session` 才是本命令进程所在会话。`modgen world …` 仍自动转投子会话（minidive 共享内存按会话隔离）。v1.8.0 起顶层与 `mwctl session_status` 另给 `game_session`（游戏进程实际所在会话：vdesk 在跑游戏→vdesk 子会话 id，否则游戏会话或当前会话）。
**世界 owid 不再写死**：读 `MWCE_OWID` 环境变量或 `<PKG>\config.local.json` 的 `owid`（见 §0.5）；**没配时 `run / closed-loop / heal / texture / prefab / modpack create` 会直接报错并给出提示**；单次可用 `--owid N` 覆盖。（`state/list/check/delete/attach/cleanup/shot/trigger/blueprint/world/ui` 不吃 owid）

### run 的内部状态机（一次 ~4.9 s）

1. **Python 静态检查**（`static_check_lua`，不碰世界）：`Script:某方法(...)` 但该方法不是本文件定义 → error 直接返回 `diagnosis.phase="static"`（`--allow-static` 可放行）；只给 warning 不拦
2. `CheckCmpCode` 游戏侧检查（语法 + 必须 return table）
3. `WorldRuleMgr.isEditorMode` 判状态；不在编辑器自动回
4. 按 displayName 找已有组件（只认 `attached=true`，不误改 UI 脚本）→ 有则**更新**（`component_code save check=true` → `create_component(uiid, attach_to_world=true)` 重挂）；无则新建（`run_env=only_run`）
5. `mwctl fixwin` 窗口归位（1296×759）+ `read_debug_log clear=true` 清缓存
6. fgui 点 `runModel` → 轮询到 `isEditorMode=false`（最多 30s）
7. 进试玩后：`--fresh-ui` 时先对世界所有 UI 工程调 HideUIView（清掉自动恢复的上次 UI）→ `mwctl cursor release`（`--no-release-cursor` 跳过）→ `--open-ui <uiid>`（exec_lua ugc `Player:OpenUIView`）→ 每条 `--send-chat <text>`（mwctl 真按键 Enter→type→Enter）
8. 拉**全量** `read_debug_log(limit=500)` → 按「组件 id / 组件 displayName / 消息含 displayName」过滤得到本组件日志；再取全量里的错误（`all_errors` / `other_component_errors`）与最后 N 条（`recent_logs`，`--recent-logs`，默认 15，`total_log_entries`）
9. 诊断：错误 / `--expect` 全中 / 超时；**其他组件有错而主诊断为空** → `diagnosis.phase="other_component_error"`、`ok=false`（`--ignore-other-errors` 跳过）
10. 自动回编辑器（`--keep-playing` 跳过）

### 诊断（结果里的 diagnosis.phase）

| phase | 含义 / 关键字段 |
|---|---|
| `static` | Python 静态检查没过（`issues[]` + `hints[]`）。典型：`Script:PushCustomEvent(...)` 静默陷阱 → 改 `live = self` + `live:PushCustomEvent(...)` |
| `syntax` | CheckCmpCode 失败。message 形如 `[string "CheckCmpCode"]:2: ')' expected near '<eof>'` 或 `脚本返回值不是表` |
| `runtime` | 试玩期 Log Error：`line`（1-based 脚本行号）、`message`、`errors[]`、`hints[]` |
| `no_output` | 超时且没有该组件日志 → 查 OnStart / runEnv / attached；`recent_logs` 看全量最后几条 |
| `expect_missing` | `missing[]` / `got[]`；v1.5.0 带 `error_kind="expect_assertion"`，明确提示组件已部署但断言失败、`Chat:SendSystemMsg` 不会进调试日志 |
| `other_component_error` | 本组件没事，但别的脚本组件（如界面脚本）有报错：看 `other_component_errors[].cmp_name/cmpid` 或 `all_errors` |
| `not_in_editor` / `ui` / `playtest_not_started` | 界面/状态问题 |

### heal 自修循环

- 不带 `--fixer`：跑一轮失败就退出码 2，并写 `heal_<name>/request_roundN.json`（code / diagnosis / log_messages / errors / steps / expects）→ **给 AI 看 → 改脚本 → 再跑**。
- 带 `--fixer "cmd"`：失败后执行 `cmd "<request.json>" "<out.lua>"`，读 out.lua 当下一轮代码，直到通过或 `--rounds` 用完。示例 `modgen/demo_fixer.py`。
- 每轮快照 `heal_<name>/roundN.lua` / `roundN.fixed.lua`，最终 `final.lua`。

## 3. 写迷你世界 Lua 脚本的硬规则（都是踩过坑的）

- 脚本必须 `return Script`（一个 table）。入口 `function Script:OnStart()`；周期 `function Script:OnTick(dt)`。
- **只有 OnStart + OnTick 会触发**；`OnUpdate` 对脚本组件永不触发。`openFnArgs = { OnStart = true, OnTick = true }`。
- 组件 run_env 必须是 `only_run`（modgen 已自动设置）；`RunAndEdit` 在试玩里不会启动。
- 验证一律 `print("纯ASCII大写标记")` + `--expect 标记`（纯子串匹配；`run` 的日志已按组件 id/displayName 过滤，**不用**再把组件名塞进 print；建议还是带个短前缀如 `print("[我的界面] …")` 方便人看）
- **`Script:xxx(...)` 静默失败（P1-7）**：`Script` 只是定义表，不是实例 —— `Script:PushCustomEvent(...)` / `Script:AddCustomEvent(...)` 不会报错也不会生效（pcall 都抓不到）。跨组件发/收事件：`local live = nil` → `function Script:OnStart() live = self ... end` → 之后一律 `live:PushCustomEvent(...)`（发包时套 `pcall` + print 错误）。`check`/`run`/`ui-script save` 已会静态拦截。详见 `references/lua-api.md` §2.1
- 运行期错误 message 里带 `[string "<uiid>"]:<行号>: <原因>`（行号 = 脚本代码 1-based）。
- 模板：`<PKG>\modgen\hello_template.lua`。
- 不确定的 API 先写最小 `return tostring(xxx)` 用 `tools/lua.py -e "..."` 探，**别臆造**（边界见 `references/lua-api.md`）。
- MCP 工具名别猜：组件代码读写是 **`component_code`**（`action:"get"|"save"`，save 可带 `check:true`）；**没有** `get_component_code` 这个名字（会报 Unknown tool）。`read_debug_log` 只有 limit/grep/level/script_type，**没有**按组件过滤的参数（过滤在 modgen 客户端做）。

## 4. 典型工作流

### A. 一句话 → 可试玩的脚本组件（最常用）

```powershell
$env:PYTHONUTF8='1'
$py = '<PKG>\third_party\mwrc-main\.venv\Scripts\python.exe'
$mg = '<PKG>\modgen\modgen.py'
& $py $mg run --script C:\work\mod.lua --name my_mod --expect MYMOD-OK
```

1. 写 `<work>\mod.lua`（`local Script = {}` … `return Script`）
2. `run … --expect 标记` → 看 stdout JSON 的 `ok` / `diagnosis`
3. 失败 → 按 diagnosis 改脚本 → 再 run（或 `heal --rounds 3` 让 AI 循环修）
4. 成功后组件已在世界（已挂）。改代码 = 再 run 同名（幂等更新）。

### B. 贴图 → 自定义方块 prefab → 模组包

1. `texture import --png <128x128.png>` → 返回 prefab uuid（建 图片资源 → 自定义方块 → 材质 → 保存）
2. `prefab --action materials` 看可用材质（`8_s_xxx`）→ `prefab --action create --name my_block --material 图片4`
3. 道具：`prefab --action create --kind item --item-kind food --name my_item --icon 图片4 --desc "回复生命" --stack 32 [--props '{"usable":true}']`
   → 0.5s 出道具 prefab（ItemEdit：name/desc/stackMax/icon…；image 图标 = customicon=true + icon=s_xxx）
4. `modpack create --name MyMod --prefab <uuid 或名字> --desc "..."` → `data/ugc/mods/<uuid>.mod`（方块/道具 prefab 都能进包）
5. **发布交给用户**：AI 到这里就停——把成品位置整理清楚告诉用户（`.mod` 路径 / prefab uuid / UI 工程名 / 模组名），由用户自己在游戏里走「发布」UI + 审核（步骤见 NOTES ⑪）。**AI 不自动发布、不代点「发布」按钮**（云同步 ≠ 发布）

### C. 世界方块（minidive 通道，不依赖 11460）

`world info` → `world get / box` → `world set / fill`（带 journal）→ `world restore --op <id>`

### D. 触发器

`trigger blocks` / `trigger validate` 离线可用；`trigger refresh` / `trigger apply` 需要编辑器态与 mwrc 在线。

```json
{"event":{"id":1020001},"actions":[{"id":60300001,"args":{"3114":1,"3115":"hello"}}],"expect":["hello"]}
```

- 当前 spec 仅支持：1 个事件 + 线性 `actions[]`（条件/取值积木、多事件、分支/变量尚未支持）；`args` 键为 paramid 字符串，值只能是字符串/数字/布尔。
- 积木目录随包 `modgen/trigger_blocks.json`（2027-01-02 全量 1362 条）；文档更新/换版本后用 `trigger refresh` 从游戏内 `VisualCodeDataManager` 重 dump。
- 组件选择顺序：`--uiid` → `--name`（display_name 精确匹配，找不到报错不建）→ 默认取 uiid 最大的已挂世界触发器；一个触发器都没有时自动 `create_component(kind=trigger)` 并挂世界（`--no-create` 可禁止）。
- 自动创建组件的 displayName 会被游戏重置为「世界组件1」（`--create-name` 只是请求名，不保证显示名持久）；有多个触发器时用 `--uiid` 锁定目标。
- 详细设计与实测记录：docs 仓库 `projects/miniworld-ce/design/2027-01-02-触发器编写底座.md`。

### E. 兜底 mwctl（OCR + 鼠标，mwrc 不通时）

```powershell
python <PKG>\scripts\mwctl.py ui            # 0 秒：当前界面有什么 + 能达成什么
python <PKG>\scripts\mwctl.py what 看日志    # 目标 → 怎么做
python <PKG>\scripts\mwctl.py see           # OCR 读屏（1~2s）
python <PKG>\scripts\mwctl.py ask "帮我改一下代码 C:\work\x.lua 看到 MYMOD-OK"
```

（依赖 Python + Pillow；界面层级表见 references/ui-tree.md，命令见 references/commands.md）

**2026-12-27 新增的 mwctl 命令 / 行为（P1-8/9、P2-13；v1.1 再补 P1-2/5）**：

```powershell
python <PKG>\scripts\mwctl.py info             # 窗口 rect/尺寸/缩放系数 k + 是否标准 1296x759 + captured + 会话行
python <PKG>\scripts\mwctl.py ensure-play [--timeout 15] [--retries 4]   # v1.5.0：自动 focus → 关 pause/debug/confirm/menu → 循环按 ` 直到 captured=True；退出码 0=成功 / 2=不在试玩 / 3=进不了捕获态
python <PKG>\scripts\mwctl.py fixwin           # 窗口被缩小/移出屏 → 恢复到 1296x759 并拉回屏内
python <PKG>\scripts\mwctl.py cursor status    # captured=False/True（捕获态=准星，点击会变视角/攻击，点不到 UI）
python <PKG>\scripts\mwctl.py cursor release   # 按 ` 切到「光标态」（= 游戏里手动按 ` 键）；仍捕获则退出码 3
python <PKG>\scripts\mwctl.py click X Y --ensure-cursor   # 捕获态时先自动 release 再点
python <PKG>\scripts\mwctl.py click X Y --allow-captured  # 确实要在捕获态点（游戏内操作）才加
python <PKG>\scripts\mwctl.py click X Y --interact        # 捕获态右键交互 = --right --allow-captured（v1.1；左键=攻击/交互，右键=使用/交互）
python <PKG>\scripts\mwctl.py logs [--grep S] [--component X] [--tail 50] [--level error] [--clear] [--wait-new|--follow] [--interval 0.5] [--timeout 15]   # v1.1 真实脚本日志；v1.5.0 读前自动 focus；v1.6.0 --follow 实时流式 NDJSON（转发 modgen）
python <PKG>\scripts\mwctl.py ocr-logs [--expect S] [--timeout 15] [--up 2]                          # v1.1：OCR 读屏上调试面板（旧 logs 的语义改名；--up 过大会自动夹倍率，不再 MemoryError）
python <PKG>\scripts\mwctl.py ocr-roi X1 Y1 X2 Y2 [--expect 字幕 ...] [--grep S] [--timeout 8] [--poll 0.4] [--up 2] [--json] [--save F]   # v1.2.0：只对固定 ROI（设计坐标 1296x759）OCR + 关键词断言；--expect 可多次=AND，轮询到超时；退出码 0=ok/1=没等到；--json 给脚本解析
python <PKG>\scripts\mwctl.py snap 标签 [--roi X1 Y1 X2 Y2] [--dir D] [--json]                       # v1.2.0：回归截图；v1.5.0 截前自动 focus，--json 带 window_foreground / frame_age_ms / captured_at
python <PKG>\scripts\mwctl.py state                                                                     # v1.4.0：界面状态含 loading（启动/更新/进世界加载中/白屏过渡），不再误判 main_menu；v1.7.0 新增 world_list（开始游戏·世界卡片网格），大厅亮色版识别为 main_menu
python <PKG>\scripts\mwctl.py enter-world <世界名> [--edit] [--timeout 90]                              # v1.7.0 冷启动一条龙：主菜单「进入游戏」→大厅「开始游戏」→世界列表（OCR 宽松匹配世界名）→详情「编辑模式」(edit) /「打开地图」(默认)→等进入世界；已在目标态直接返回
python <PKG>\scripts\mwctl.py click X Y                                                                # v1.7.0 坐标修正：X/Y 就是 see/find 输出的「设计坐标」，可直接喂给 click（旧版偏 8/32px 已修）
```

- v1.7.0 `mwctl do/ask` 短语新增「进入游戏」「开始游戏」；`enter-world` 失败返回非 0（`mwctl.py` 末尾改为 `sys.exit(main())`，修复此前函数 return 1 但进程 exit 0）。

- 捕获态下直接 `click` 会被**拒绝**（退出码 2，stderr 教先 `cursor release`）——以前是静默把视角拖歪。
- ⚠ 脚本 `Player:OpenUIView` 打开的 UI，`openShowMouse=true` **对它不生效**：要 `mwctl cursor release` 才点得到按钮（`modgen run` 进试玩后已自动 release）。
- `mwctl.py --help` / `子命令 -h` 永远在本机打（不再被 vdesk 转发吞掉子命令帮助）。
- 按键名：`mwctl key` 与 `vdesk.py key` 现在都认 `` ` `` / `backquote` / `0xC0` / `192`（反引号=切光标/捕获态）。
- ⚠ **两套坐标别搞混**（v1.1 补对照表）：

| | `mwctl.py click X Y` | `vdesk.py click X Y` |
|---|---|---|
| 坐标系 | **设计坐标 1296×759 参考系**（窗口被缩放时按 k 自动换算；`--anchor lt/ct/cc/...` 定锚点，默认 lt；`--norm` 千分比） | **绝对屏幕像素**（左上角 0,0 = 屏幕原点，不随游戏窗口位置换算；`--button l|r`，`--double`） |
| 典型用途 | 点游戏内的 UI 按钮/地标（`click 648 379 --anchor lt`） | 给 `vdesk_launcher`/agent 发原始屏幕坐标点击（一般不用，优先 mwctl） |
| 旋钮 | `--ensure-cursor` / `--allow-captured` / `--right` / `--interact` / `--double` / `--atomic` | `--button l|r` / `--double` |

### E2. 虚拟桌面 vdesk（child session：点击/按键不抢用户焦点）

```powershell
python <PKG>\tools\vdesk\vdesk.py start        # 开：起子会话宿主(-hidden) → 拿 session id → SYSTEM 任务投递常驻 agent（首次等 ~25s）
python <PKG>\tools\vdesk\vdesk.py status|stop  # 看状态 / 关（退 agent → 杀宿主 → 注销子会话）；status 会显示「凭据」来源
python <PKG>\tools\vdesk\vdesk.py exec '"<游戏目录>\MicroMiniNew.exe"' --cwd '<游戏目录>'
python <PKG>\tools\vdesk\vdesk.py shot out.png | click X Y | key 0D | fg 迷你世界 | list | state
python <PKG>\tools\vdesk\vdesk.py set-password # [--stdin|--user X|--force|--clear] 交互输入 → LogonUserW 校验 → DPAPI 当前用户加密写 config.local.json
python <PKG>\tools\vdesk\vdesk.py restart      # v1.3.0：stop（等子会话注销完）→ start；子会话 Disconnected / stale 时一键恢复
python <PKG>\tools\vdesk\vdesk.py viewer       # v1.3.0：打开虚拟桌面监视窗（能看能点；start 成功也会自动拉起）
```

**v1.3.0 新增（运行档案 / 监视窗 / 队列通道）**：
- **运行档案 runlog**：`vdesk.py start` 成功即开一轮 `%LOCALAPPDATA%\MWCE\logs\rounds\<round_id>\`（`round.json` / `events.jsonl` / `run.log` / `timeline.html` / `shots\`）；`vdesk` / `mwctl` 每条命令 / `modgen` actlog / `mwrc\start.ps1` 自动埋点（`src` = vdesk/mwctl/ai/mwrc）。查看：`python <PKG>\tools\runlog.py status [--json] | tail [-n 20] | render`。**卡点判定：最后一条非心跳事件 >30s=warn、>60s=stuck**（心跳只证明监视窗/agent 活着）。日志长期保留不清理。`runlog.py hint "…"` 可写一条 user_hint。
- **监视窗 `tools\vdesk_viewer.ps1`**：看 agent 每 ~0.8s 抓的子会话画面（`live.jpg`，`live.on` 开关）+ 状态条（轮次/阶段/会话/agent/bridge/心跳/最后事件/卡点）+ 最近事件。默认只读；用户点「进入接管模式」后画面变红，点击/拖动/滚轮/按键经 `req\<id>.txt → resp\<id>.txt` 队列发给子会话 agent（与 `vdesk.py send()` 同一条队列，先到先做）；失焦/Esc/10 分钟无操作自动退出（`MWCE_TAKEOVER_IDLE_MIN` 可调阈值，默认 10，>0；自测可设 0.05）。AI 正在操作（`live.json` `busy=1` 或 `last_op` <1.5s）时接管输入会被拦截。配置 `vdesk_viewer`（默认开），`MWCE_VDESK_VIEWER=0` 关。
- **user_hint（用户手动处理）**：用户在监视窗写一句提示 → `events.jsonl`（`src=user cat=hint`）+ `%TEMP%\mwce_vdesk\user_hint.txt`。AI 在**等待/重试循环里先看 `runlog.py status`（或 `mwctl info` 的「用户手动提示」行）**——有 hint 说明用户手动动过，先重新 `mwctl info`/`snap` 确认现状再继续，别当没发生过。**v1.8.0**：`vdesk.py start` 开新一轮时会把上一轮 `user_hint.txt` 归档到上一轮目录 `user_hint.last.txt` 并清理；`runlog status`/`mwctl info` 的 hint 只认当前轮事件（或 mtime≥轮次开始的文件），输出 `hint_round_id/hint_ts/hint_source/hint_current`，上一轮残留会标 `hint_stale_ignored` 不显示。
- **队列通道**：新 `vdesk_agent.cs` 写 `agent.json {proto:2}` + 处理 `req\`；`vdesk.py send()` 见 proto≥2 自动走队列（超时会撤回自己那条 req，不会延后误触发），老 agent 回退 `cmd.txt/res.txt`。别手工往 `req\` 里塞文件。
- **vdesk P0 修复**：`send()` 前校验子会话是 Active（Disconnected 直接中文报错）；`start` 自动识别并清理 stale（host 已死/别人的 Disconnected/Idle 会话），失败给中文诊断+清理；`shot` 会检查图确实是本次新帧（旧帧→报错）；`status` 标 stale；`stop/kill-session` 等注销完成才返回。

- **虚拟桌面要 Windows 密码（2026-12-27 ㉑ 节）**：主桌面用 **PIN / Windows Hello** 登录时，子会话 loopback 自动登录会 4625（`0xc000006a`）——`child_session_host.cs` 通过 `IMsTscNonScriptable::put_ClearTextPassword` 显式传密码即可解决。密码用 **DPAPI（CurrentUser）** 加密存 `config.local.json` 的 `vdesk_password_dpapi`（只在本机、不上传、别的用户/电脑解不开）。让用户跑 `vdesk.py set-password`（或安装向导的密码页）填一次即可；`status` 的「凭据」行显示：`DPAPI 加密保存的密码` / `空密码模式` / `未保存`。优先级：`MWCE_VDESK_PASSWORD`（临时）> DPAPI 字段 > `vdesk_blank_password`。
- **空密码电脑**：Windows 默认 `LimitBlankPasswordUse=1` 会挡空密码回环登录（2027-01-01 真机实测：Lsa 下置 0 + `vdesk_blank_password=true` 后 start/restart 可用；仍标实验性）→ 安装向导任务 `blankpwd` 可改 `0`，或建议设 Windows 密码再 `set-password`。

- **开着 vdesk 时 `mwctl.py` 所有命令自动改道进子会话**（`_vdesk_forward`：`%TEMP%\mwce_vdesk\state.json` 在 + 当前不在子会话 → 整条命令交给 vdesk.py 在子会话里跑）→ **照旧调 mwctl 即可**，点击/按键/截图都发生在子会话，用户光标/前台纹丝不动。关改道：`MWCE_NO_VDESK=1`
- **开着 vdesk 时 `modgen.py world …`（minidive 通道）也自动改道进子会话**（`_vdesk_forward_world` → `vdesk.py run`）。原因：minidive 的共享内存/互斥体是 `Local\`（按会话隔离）+ `EnumWindows` 找窗口只枚举本会话 → MCP/keeper 必须和游戏在同一个会话里。**其它 modgen 子命令（state/run/trigger/ui/prefab/…走 11460 MCP 的）不用改道，照旧在 session 1 跑**（v1.1 起这些命令的 `vdesk` 字段看「游戏是否在子会话」，不再误报降级）。
- **v1.1 P0-3**：`vdesk.py run` / `vdesk.py mwctl` 生成的 .cmd 会把调用方的 `MINIDIVE_ROOT` / `MINIDIVE_PY` / `MWCE_*`（不含密码）显式 `set` 进去 —— 计划任务投递（SYSTEM→WTSQueryUserToken→CreateProcessAsUser）用用户默认环境块、不继承父进程 env，以前子会话里 `modgen world` 会丢 `MINIDIVE_ROOT`。
- **v1.1 P1-1**：`vdesk_launcher.cs` 投递加了 `CREATE_NO_WINDOW` + `SW_HIDE`（子会话里不再有 cmd 黑框/终端窗盖住游戏）；操作日志悬浮窗只在主桌面（外层进程）拉起，`MWCE_VDESK_INNER=1` 或已在子会话时跳过（不再弹到虚拟桌面盖游戏）。
- **整条模组开发进 vdesk 的标准流程**（全部从 session 1 发命令）：
  1. `vdesk.py start` → `vdesk.py exec '"<游戏目录>\MicroMiniNew.exe"' --cwd '<游戏目录>'` → 等 ~50s 到主界面（已自动登录 <uin> <玩家昵称>）
  2. `powershell -File <PKG>\mwrc\start.ps1`（跨会话注入子会话里的 minigameapp：InjectorAPC exit 0 → bridge alive；11460 已在 session 1 听着就复用）
  3. 进测试世界编辑器（design 坐标，`mwctl click`，每步隔 2~4s）：`进入游戏 650 545` → 大厅弹窗（若有，如「百变换装间」）点 X `1205 134` → `开始游戏 795 270` → 世界卡片 `568 320`（modgen_test）→ `编辑模式 715 555` → `mwctl state` 应回 `world_captured`
  4. `modgen.py state` / `list` / `ui list`（11460）→ OK；`modgen.py world info`（自动转投子会话）→ OK
- 子会话进程是**用户环境块**（vdesk_launcher 用 `CreateEnvironmentBlock(hdup)` + `CreateProcessAsUser(..., CREATE_UNICODE_ENVIRONMENT)`）→ APPDATA/USERPROFILE 指向 `%USERPROFILE%`，游戏才会登录、才能看到用户世界。（不传时继承 SYSTEM 环境 → 未登录、点进入游戏弹「注册新迷你号」）
- 需要**管理员**；子会话与用户同账户（文件/注册表共享、窗口互不可见）；同一时刻只允许一个子会话（豆包「虚拟桌面」占着时先 `vdesk.py kill-session`）
- ⚠ 子会话刚出现时 `WTSQueryUserToken` 会 err=1008，要 ~25s 就绪（start 已内置每 4s 重投、75s 超时）；子会话里跑 mwctl 要用带 Pillow 的 python（PATH 上的 `python` 有，venv 没有）→ vdesk.py 自动挑
- 细节：`references/NOTES.md` §20（20.5 自制子会话、20.6 正式入口、20.7 模组开发全链路进 vdesk）
- **vdesk 起不来怎么查（2026-12-27 ⑳ 节）**：
  - `vdesk.py status` 会列出 WTS 所有会话（0=Disconnected / 1=Active / 65536+ = Listen）；`raw=<id>` 标 `stale` = 那个子会话早就没了（`WTSGetChildSessionId` 的返回值不作数，以枚举为准）。
  - `vdesk.py start` 失败不再傻等：等的同时盯 WTS 状态 + 宿主进程；失败会读 **Security 4625** 给中文原因（`0xc000006a` = 用户名或密码错误 → 子会话 loopback 自动登录失败），附带 `launcher.log` 尾巴，并**自动清理** state/agent.json、host 进程、残留子会话。
  - 实锤过的坑：Windows 账户用 **PIN** 登录 console 时，子会话自动登录可能 4625 失败 → **注销 console，改用「密码」方式重新登录**，再 `vdesk.py start`。
  - 没走 vdesk 直接跑时（游戏在 Console 会话 1）：modgen/mwctl 会打「会话降级」警告并写 `vdesk:false`；要硬性禁止就直接 `MWCE_REQUIRE_VDESK=1`。

### F. 自定义 UI（界面工程，`modgen ui`）

> **⛔ P0 红线（v1.5.0 实测）：不要点 UI 编辑器顶栏「脚本」按钮！**
> 一点会拉起 VisualCode，`minigameapp` 直接未响应、`mwrc` 断开，只能强杀游戏重进世界重新注入。**界面脚本只用 CLI**：`modgen ui-script create/bind/get/save`（稳定）；`ui-script create/bind` 走 `UIObjectMgr._uiProjects[uiid]:CreateComponent(scriptId)` + `OnSaveEditData(uiid)` 官方数据路径并落盘（v1.14.0 真机验证），完全不需要点顶栏按钮。

1. 建：`ui create --name my_hud --template hud_status_panel` → 记下 uiid（**空白工程不能直接 add，一定先套模板**）
2. 看：`ui tree --uiid <U>`（缩进树：类型 / name / id / x y 宽 高 / text / resId）
3. 改：
   - `ui add --uiid <U> --type label --parent <父id> --name my_title --attrs '{"x":20,"y":16,"width":160,"height":28,"text":"标题"}'`
   - `ui add … --children '{"ui_type":"texture",...}|@tree.json'` 一次加整棵子树
   - `ui setcomp --uiid <U> --node <N> --property text --value "新文本"`（resId / fontSize / color 同理）
   - `ui set --uiid <U> --node <N> --props '{"x":30,"y":40,"width":260,"height":36}'`
   - `ui move --uiid <U> --node <N> --to <新父id> --index 0`
4. 存：`ui save --uiid <U>` → `saved:true`
5. 显示（试玩里）：`create` 默认 `bind_to_scene=true` → 试玩时 UI 自动挂在 `DeveloperUIRoot` 下显示（`UIProjectSet.enterGameShow`）；脚本里也能 `Player:OpenUIView(Player:GetHostUin(), "<uiid>")` / `Player:HideUIView(uin, "<uiid>")`
   - ⚠ `HideUIView` 返回 true **不校验 uiid**；核验要看 `shot` 截图或 fgui snapshot 的 DeveloperUIRoot 子树（ref 要写 `{"ref":"2551","path":"groot/0/4"}`）
6. 删：`ui delete --uiid <U> --confirm`
7. 进阶（2026-12-26 ⑰ 节，全部实测）：
   - **v1.5.0 UI 反馈修复**：`ui add` 数值 x/y/width/height 自动关百分比；`ui get/set/setcomp/move/anchor` 全部支持 `_12` 短节点 ID；`ui setcomp --property autoSizeType --value 3` / `textAlign` 走 Lua setter；`ui get` 对 `_hasAutoSizeType:false` 返回 warnings；`ui inspect` 批量预检所有 label；`ui style` 一次改 autoSizeType/对齐/fontSize/outlineSize；`ui raw-lua` 对单节点执行任意 Lua（自动 ResolveModelFresh+FindNode）。**改完都要 `ui save`，试玩里要重进/重新 OpenUIView 才生效。**
   - 锚点/百分比：`ui anchor --uiid <U> --node <N> --relation-h 3 --relation-v 1 --size-relation 2 --pivot-x 0 --pivot-y 0 --w-per on`（relation 水平 1居中/2左/3右；垂直 1居中/2上/3下；sizeRelation 1双向/2宽/3高）→ **改完记得 `ui save`**
   - 复制节点：`ui dup --uiid <U> --node <N> [--to 新父] [--name 新名]`（内部 CopyNodeInfoToPasteboard→PasteNode→save→close→open，返回 new_id；PasteNode 末尾的 pComponentNode 报错是无害的）
   - 删单节点：`ui del-node --uiid <U> --node <N> --confirm`
   - 读单节点：`ui get --uiid <U> --node <N>`
   - 工程开关：`ui opt --uiid <U> --open-show-mouse on --level 2`
   - 自定义贴图（本地图，不用云上传）：`ui img-import --png 我的图.png --name my_icon --uiid <U> --node <texture节点>` → 返回 `resId`（`8_<id>`）已写进节点并 save；看已有图 `ui img-list`。⚠ 导入后资源表 id 约 1s 才从 logicId 稳定成正式 id，命令内部已轮询等（`idSettled:true` 才算稳）
   - 进模组包：`modpack create --name … --prefab <uiid 或工程名>`（`_resolve_prefab_arg` 已认 UI 工程）
8. 界面脚本（UI 的「ScriptDev 组件」，不挂世界、世界 `list` 看不到；2026-12-27 ⑳ 节，P1-6；v1.14.0 数据绑定打通）：
   - 新建并绑定：`modgen ui-script create --uiid <U> [--display-name 名称] [--file 回调.lua]`（自动打开 UI 编辑器 → 生成 ScriptDev 默认模板 → `CreateComponent` 绑定到 `UIObjectMgr._uiProjects[uiid]` → 保存 `project.proj`/场景 prefab；已有绑定默认复用返回 `existing:true`，`--force` 才新建第二个）→ 成功返回 `component_id`/`created`/`already_bound`/`save:"tree=true,scene=true,proj=true"`。
   - 绑定已有组件：`modgen ui-script bind --uiid <U> --script-id c... [--file 回调.lua]`。
   - 读：`modgen ui-script get --uiid <U> [--script-id c...] [--file out.lua]` → `component_id` / `matched_by`(script-id|bound|id-prefix|code-ref|only-one) / `lines` / `static_issues`
   - 写：`modgen ui-script save --uiid <U> --file in.lua`（默认带 `check:true`；Python 静态检查 error 会拦下，`--allow-static` 放行，`--no-check` 不传 check）
   - 找组件：`ui list` 的 `projects[].script_components` 优先取实际绑定（另有 `bound_script_components`），顶层 `ui_script_components[].bound_uiids`；`ui-script get/save --uiid` 也会先查实际绑定（`matched_by:"bound"`），不再依赖 id 前缀或源码含 uiid
   - 试玩中看效果：`modgen run ... --keep-playing --open-ui <U>`，或已在试玩里直接 `modgen ui test-open --uiid <U> [--close] [--no-shot]`
   - 事件回调：官方模式 `OnStart` 里 `self:AddTriggerEvent(TriggerEvent.UIButtonClick, self.OnUIButtonClick, "<uiid>_节点序号")`，试玩打开该 UI 后自动 `OnStart` → `ui_click`/fgui 点击按钮 → 回调事件表字段 `CoustomUI`/`CustomUI`/`btnelenemt`/`eventType=UI.Button.NewClick`/`eventobjid`；用 `expect_log` 断言回调里的 `print` 标记即可端到端验收。
   - 界面脚本发事件→世界脚本也守同一条：`live = self` + `live:PushCustomEvent(...)`（`Script:...` 静默失败）；`run` 会把界面脚本的报错放进 `other_component_errors` / `all_errors`
9. 运行期改属性（试玩里 Lua，`CustomUI` 表）：`CustomUI:SetText(uin, UIID, NODE, "…")` / `SetPosition/SetSize/SetColor/SetFontSize/SetTexture/SetAlpha/HideElement/ShowElement/RotateElement/...`，uin=`Player:GetHostUin()`（**没有 `GetSize`**，小写 `getSize` 才在导出表里）。运行时 fgui 节点名会被生成成 `<uiid>_N`，不是编辑器里的 name
10. ✅ 缺口已收口（v1.14.0）：① 按钮点击 → Lua 回调已通过 `ui-script create/bind` 官方数据绑定打通，并由 `env new ... actions:[ui_click + expect_log]` 真机验证；② 自定义 UI 贴图导入 ✅ 已通：`ui img-import` 走 `UGCMapResourceImport` 本地导入通道，见上文第 1 条。
- 细节 & 实测：`references/NOTES.md` ⑯ ⑰ ⑳ 节

### G. 自动化测试规范（v1.2.0）：少看图 —— 先日志断言，再固定 ROI OCR，最后才看整屏截图

> **⚠ v1.8.0 强制条款（高空测试环境）**：凡在玩法模式中涉及**放方块、摆测试格、放置机器/自定义方块、修改地形**的测试，进试玩后必须先在**高空测试环境**（`mwtest` + `modgen testenv` / `modgen chat sky`）里搭建，严禁在玩家地面基地/现有建筑旁直接摆方块（上一轮 1.7.0 真机测试曾把 `(-687,64,664)` 的热量工作台误挖/覆盖）。仅「点击已有机器/打开已有 UI 且不摆方块」除外；测试结束用 `modgen testenv --restore` 还原天气/刷怪锁并尽量复位玩家。
>
> **v1.9.0 声明式测试工位**：常用「高空平台 + 目标方块 + 站位 + 时间/天气/刷怪锁 + 开 UI + TEST_PARAMS」组合优先用 `modgen workbench run <preset> --param K=V ...`（预设 `click_block` / `empty_sky`，见 §I 第 9 条），它仍遵守上面的强制高空条款、默认结束后自动 `down` 还原；底层还是 `mwtest` + `testenv` 同套聊天契约。

《冰封末日》开发 AI 复盘：几十次截图识图里，真正必须看图的只有「UI 长什么样、Toast 写了什么、是否被遮挡」，其余都能用结构化信号替代。按这个优先级写测试：

1. **能用结构化信号就别看图（首选）**
   - 在界面/主控脚本的关键分支自己 `print`（如 `print("[冰封界面] toast 材料不足…")`、`print("[冰封界面] state 制作中 40%")`），测试脚本用 `modgen logs --grep "冰封界面"` 或 `modgen run --expect` 断言；按钮/状态切换、Toast、进度百分比都各留一条
   - 点方块/按钮后确认事件到了：`modgen world click-block X Y Z --expect-log 点击机器`（点前自动清日志 → 点 → 读 `read_debug_log` 断言，`--expect-log` 可多次=AND）
   - 背包/坐标/朝向/准星命中：`tools\lua_ugc.py -e "…"` 直接查（`Player:GetAimPos(u)`=准星命中的方块坐标、`Actor:GetPosition(u)`、`Player:GetRayOriginPos(u)`、`Backpack`…）
2. **需要看 UI 时：固定 ROI + OCR 断言，不整屏识图**
   - `python <PKG>\scripts\mwctl.py ocr-roi X1 Y1 X2 Y2 --expect "材料不足" --json`：设计坐标 1296×759 的 ROI；`--expect` 多个=都要出现，自动轮询到 `--timeout`（默认 8s）；退出码 0/1 直接当断言；`--save` 可留 ROI 裁剪证据图
   - `python <PKG>\scripts\mwctl.py snap ui_open` / `snap bench100 --roi X1 Y1 X2 Y2`：只在关键节点（打开 UI、100%、领取后）各截一张回归图，放 `modgen\logs\snaps\`；用来看布局/裁切/文字/遮挡，不用于每步判定
3. **瞄准/点击方块走坐标，不靠识图**：`modgen world aim X Y Z`（UGC 闭环，读得到真实朝向与 `Player:GetAimPos`，每轮 relmove 自动校正灵敏度）→ `modgen world click-block X Y Z`
4. **验收口径**：一个闭环用例 = **0～2 张回归截图 + 全程日志/状态断言**；别再用「截图 → 裁剪放大几十倍 → 盯像素」当主判定手段
5. 菜单/世界卡片这类大厅导航仍可用 `mwctl find <文字> --click` / `mwctl do <短语>`（OCR 找字，已经脚本化）

### H. 1.3.0 排查顺序：先看运行档案，再看监视窗（用户也能帮点一下）

出问题/等很久时，按这个顺序排查，别一上来就反复截图：

1. `python <PKG>\tools\runlog.py status` —— 看 轮次 / 阶段 / 最后一条非心跳事件（多久以前）/ 判定（ok/warn/stuck）/ user_hint；`tail -n 20` 看最近事件；`render` 出 `timeline.html` 回放
2. `python <PKG>\tools\vdesk\vdesk.py status` —— 看子会话 WTS 状态、agent alive、stale 警告、凭据
3. 需要人帮忙时：让用户开监视窗（`vdesk.py viewer` / 主界面「虚拟桌面监视窗」）→ 用户在画面上点不了/想手动点时进「接管模式」（AI 操作期间会被拦），处理完点「已手动处理」写一句 hint
4. AI 自己在长等待循环里：每轮先 `runlog.py status --json` 查 `user_hint`，有变化就重新 `mwctl info`/目标探测再继续

### I. 1.4.0 测试环境种子：测试模组 `mwtest` + 聊天契约（聊天框当遥控器）；v1.8.0 起强制高空测试环境

> **⛔ 强制条款（v1.8.0）**：凡在玩法模式中涉及放方块、摆测试格、放置机器/自定义方块、修改地形的测试，**进试玩后必须先确认/部署 `mwtest` 测试模组**（没有就部署，不自动添加组件）**并用 `modgen testenv`（或 `modgen chat sky <size> <alt>`）升到高空测试环境**再布置测试格；仅点击已有机器/打开已有 UI 且不摆方块的操作可豁免。测试结束务必 `modgen testenv --restore`（还原时间/天气/刷怪锁/玩家坐标，若曾锁刷怪）。在玩家地面世界直接放方块/挖方块属于红线（见 §6）。

试玩里要改时间/天气/锁刷怪/传送到高空平台、或要脚本侧的事件回执时，用测试模组 `modgen/testmod.lua`（组件 `mwtest`）：

1. **部署**：`modgen run --script <PKG>\modgen\testmod.lua --name mwtest --keep-playing --timeout 8 --log-tag MWTEST`
2. **一条龙测试环境（v1.8.0，推荐）**：`modgen testenv --size 5 --alt 150 --block auto --time 23 --weather 1 --moblock on`（自动 ping 记基线并备份 → sky → time → weather → moblock → 复核 ping；组件未部署时返回 `error_kind:"mwtest_not_deployed"` 并给出部署命令；`--no-sky` 只改时间/天气/刷怪锁；`--dry-run` 只生成聊天指令）；结束用 `modgen testenv --restore` 还原。备份在 `%LOCALAPPDATA%\MWCE\logs\testenv_last.json`。
   - `--block`：`auto`（默认，沿用脚下方块，空则 100）| `grass`（100）| `brown`（101）| 数字方块 id；`sky` 第三参数同义：`modgen chat sky 5 150 grass`
3. **发指令**（一条命令搞定）：`modgen chat ping` / `modgen chat time 23` / `modgen chat weather 1` / `modgen chat moblock on|off` / `modgen chat tp X Y Z` / `modgen chat sky 5 150 [block]` / `modgen chat echo hi`（`[--seq N] [--timeout 8.0] [--dry-run]`）—— 内部 `chat_contract.build_chat` 编码 → `mwctl send-chat` 打字 → 轮询日志等 `[MWTEST] RSP <seq>` → `decode_chat` 解码，返回 `ok/seq/chat/send/waited_s/status/data/raw`；`--dry-run` 只编码不发。也可手工：`python tools\chat_contract.py encode 2 sky 5 150` → `mw c sky f bfa` → `mwctl` 打字发送（多步用 `vdesk.py mwctl batch <短语文件>`）。数字全部 alpha 编码（`0=a…9=j  -=k  .=l`），非数字词原样；工具端自动编解码，AI 不用自己算
4. **拿回执**：`modgen chat ...` 已直接返回解码后的 `data`/`raw`；要翻历史/看事件：`modgen logs --grep MWTEST --tail 30 --out x.json`（`--tail`/`--limit` 等价）→ `python tools\chat_contract.py parse <文本>`。`[MWTEST] RSP <seq> OK …` = 命令回执，`[MWTEST] EV <Event> …` = 事件（已证实 `PlayerClickBlock`、`UIButtonClick`）
5. ⚠ 脚本 print 的日志分组是 `cmp_name=cmpid="system"` → `modgen run` 按组件 id 过滤抓不到；**加 `--log-tag MWTEST`** 让它回退到 system 组按标签匹配（`pick_component_entries`），不加会误报 `no_output`；跨组件日志仍用 `modgen logs --grep`
6. ⚠ 光标态（`mwctl info` state=`play_cursor` / captured=False）：`Player:GetAimPos` 是 nil、`world aim` 转不动视角、光标态点方块不触发 `PlayerClickBlock` → **`mwctl key esc` 回准星态**（captured=True / state=play），再 aim / click-block
7. 模组命令（**1.10.0 调试控制台**）：`ping` / `time <h>` / `weather <id>` / `moblock on|off` / `tp <x> <y> <z>` / `sky [size] [alt] [block]`（已有同类平台返回 `reused=~N` 可复用）/ `echo <token>` / `block x y z`（读方块）/ `place <blockid> x y z`（放方块并回读 `was/now`）/ `fill <blockid> x1 y1 z1 x2 y2 z2`（闭区间，体积上限 512）/ `param set <k> <v> | get <k> | list | clear`（mwtest 自己的调试参数表，数值 `~` 编码）；改完世界状态记得改回（weather 1、moblock off，或直接 `testenv --restore` / `workbench down`）
8. **UI 按钮回调**（v1.14.0 已打通；仍守 P0 红线）：要让按钮点击进 Lua，用 **官方绑定的界面脚本**。**⛔ 不要点 UI 编辑器顶栏「脚本」按钮**（会拉起 VisualCode → `minigameapp` 未响应 / `mwrc` 断开，只能强杀重启）。新工程直接 `modgen ui create --name ... --template dialog_panel` → `modgen ui tree --uiid <U> --json` 找按钮节点 id（形如 `<uiid>_5`）→ 写回调 `OnStart` 里 `self:AddTriggerEvent(TriggerEvent.UIButtonClick, self.OnUIButtonClick, "<uiid>_5")` → `modgen ui-script create --uiid <U> --display-name 名称 --file 回调.lua` 一步完成新建 ScriptDev + 绑定 + 写代码；已有脚本改代码用 `modgen ui-script save --uiid <U> --file x.lua`。验证：`modgen run --script testmod.lua --name mwtest --keep-playing --open-ui <U> --timeout 12 --log-tag MWTEST` 日志应见 `ONSTART`/`REG ok=true`；再用 `modgen env new --preset empty_room --overrides '{"actions":[{"type":"ui_click","target":"name:<uiid>_5","expect_log":["...HIT"],"wait":0.3}]}'` 得到 `matched_logs[].hit=true`、`sample` 含 `eventType=UI.Button.NewClick`。MCP `create_component(component_scope="ui")` 建的 ScriptDev **不绑定 UI、打开不运行**；绑定只走 `ui-script create/bind`。
9. **v1.9.2 声明式测试工位 + TEST_PARAMS（工作日 backlog 落地，已在真实游戏 `modgen_test` 世界跑通）**：
   - `modgen workbench list` / `show click_block` / `run click_block --dry-run`（离线）；实际执行 `modgen workbench run click_block --param block=100 --param fill=2 --param alt=150 --param time=23 --param moblock=true [--test-param fuelNeed=1] [--expect-log "[MWTEST] EV PlayerClickBlock"] [--shot workbench_run]`：`up` 自动在当前位置正上方 `alt` 造 `size×size` 高空平台 + 目标方块（`target_offset [0,0,2]`，v1.9.2 起放在平台顶面同层，避免被前方平台格挡）+ 先锁刷怪再设定时间/天气/开 UI/传站位/写 TEST_PARAMS → `ensure-play` → 复用 `world click-block` 点目标并断言日志/截图 → 默认 `down` 撤回原位、关预开 UI、清参数；`--keep` 可保留现场，之后手动 `modgen workbench down`；失败输出带 `error_kind/error/hint`。预设参数定义见 `tools\env_presets\click_block.json`（`block/fill/ground/size/alt/time/weather/moblock/ui`；`size` 必须奇数）与 `empty_sky.json`（仅空中平台，无 target）。
   - `TEST_PARAMS`：脚本侧用 `modgen\test_params.lua` 的 `local TP = MWCE_TestParams({ fuelNeed = 3 })`，在 `OnStart` 里 `TP:attach(self)`（可复制进主控脚本，或按同样契约自己实现 `mwp` 聊天解析并在 `[TEST]` 标签下拉 `param`）；AI 侧 `modgen workbench ... --test-param fuelNeed=1` 或单独 `modgen testparams set fuelNeed 1` / `list` / `clear fuelNeed` / `--seq N`（`--dry-run` 离线看聊天编码）。**v1.9.1 起 `--test-param` 发 `mwp <seq> set k v` 并等 `[TEST] RSP`：被测脚本必须已内嵌 `test_params.lua` 且 `TP:attach(self)`，否则 `workbench up/run` 明确失败 `testparams_no_response`+hint，不会假装已放宽**；`workbench down` 同时 `param clear`（mwtest 调试表）和 `mwp clear`（被测脚本 TP）。`testmod.lua` 自带 `param set/get/list/clear` 仅作 mwtest 自己的全局调试表，业务脚本的 TEST_PARAMS 用 `test_params.lua`。v1.9.2 真机修复 `TP:set` 成功返回 `old, nil`（之前返回新值被当成错误，永远 `ERR 1`）。
   - UGC API 全量扫描归档：`references\ugc_surface_20270101.txt/.json`（21 个命名空间计数：Player 99 / Actor 91 / World 86 / Block 44 / Backpack 44 / CustomUI 68 / TriggerEvent 262 / KeyCode 47 / Item 46 …），`references\lua-api.md` §9 有表与复现命令；查冷门 API 先 grep 归档再写最小 print 脚本实测。

## 5. AI 干了什么（actlog 操作日志）

- 每个 modgen / tools 命令结束自动往 `modgen/logs/actions.jsonl` 追加一条（tool / cmd / summary / ok / ms）+ **人话中文字段 `zh`**
  - `zh = {title, cat, bullets[], why, hint, logs[]}`：中文一句话标题 / 类别 / 要点（≤10 条）/ 失败原因 / 建议 / 脚本或游戏日志摘录（≤3 条），由 `modgen/actlog_zh.py` 按 cmd 生成；英文报错经 `err_zh()` 翻成「中文原因 + 建议」。终端摘要优先打 `zh.title`
- 悬浮窗：`<PKG>\tools\actlog_viewer.cmd`（置顶不抢焦点；托盘图标左键切显示/隐藏；右键菜单：设置…/隐藏/回到右下角/退出；设置窗可调 轮询间隔 / 条数 / 不透明度 / 置顶 / **日志详细度** / **只看失败**）
  - 三档详细度：**精简** = 一行中文标题；**标准**（默认）= 标题 + 要点(≤3 条) + 原因/建议；**详细** = 全部要点 + 脚本/游戏日志摘录 + 参数 + 原始详情
- HTML 时间线：`<PY> <PKG>\tools\actlog_report.py [--open] [--refresh 5] [--last 200]` → `modgen/logs/timeline.html`（右上同样可切 精简/标准/详细 + 只看失败，选择记在浏览器 localStorage）
- 环境变量：`ACTLOG_OFF=1` 不记录；`ACTLOG_CONSOLE=1` 强制终端摘要

## 6. 红线（别做）

- 别直接改 `%APPDATA%\miniworddata110\data\w<owid>\ugc\**` 的 `.script / .uprefab`（加密 ZIP；内存里的世界才是真源）→ 改脚本一律走 `modgen run`
- **发布交给用户**：AI 完成后只交付成品与位置说明（`.mod` 路径 / prefab uuid / UI 工程名 / 模组名），**不自动发布、不代点「发布」按钮**；正式发布必须由用户在游戏内走「发布」UI + 审核（云同步 ≠ 发布）
- 别并发多个 modgen / mwctl（串行调用）
- **别在 AI 正在操作时抢着点监视窗**（接管输入会被拦截）；反过来 AI 看到 `user_hint` 变了要先重新确认现场再继续
- **别删 `%LOCALAPPDATA%\MWCE\logs\rounds`**（运行档案长期保留；用户要清理自己删）
- **别手工往 `%TEMP%\mwce_vdesk\req` 塞命令**（队列只给 `vdesk.py` 和监视窗用）
- 别重启 / 杀 `minigameapp.exe`（会要重新注入）
- **⛔ 别点 UI 编辑器顶栏「脚本」按钮**（v1.5.0 P0 实测）：会拉起 VisualCode 导致 minigameapp 未响应/mwrc 断开；界面脚本只用 `modgen ui-script create/bind/get/save` CLI
- 别臆造没验证过的 Lua API
- UI 工程别直接写盘（`customui\userdefault\<uiid>\project.proj` 是 `\xe7MWE` 魔数的加密私有二进制）→ 一律走 `modgen ui`；试玩回编辑器后 `ui list` 可能少工程、`get_ui_tree` 可能报 C++ exception → `ui tree` 内部会自动 `open_editor` 兜底
- `--expect` 用纯 ASCII 大写标记
- **调试命令别写进主控脚本（P2-17）**：不要为了调试往世界脚本里塞 `ice open` 之类的聊天命令分支；要开 UI 用 `run --open-ui <uiid>`，要发聊天触发 OnChat 用 `run --send-chat "<text>"`，已有试玩里用 `modgen ui test-open --uiid <U>`
- **UI 开关/光标类坑**：`ui opt` 改完要重进试玩（或重新 `OpenUIView`）才生效；脚本 `OpenUIView` 开的 UI 不受 `openShowMouse` 管 → `mwctl cursor release`（`modgen run` 已自动做）
- 删组件用 `modgen delete / cleanup`，别在游戏里乱点
- exec_lua 用 `mode=global`（mwrc config 已开 `allow_global_exec:true`；换机器要确认）
- `world set/fill` 前先 `world get` 备份（journal 在 `modgen` 里，自定义方块 journal 在 `%LOCALAPPDATA%\MWCE\world_ops`，`world restore --op` 可回滚）
- **⛔ 强制：玩法模式放方块/摆测试格/放机器/改地形前必须先建高空测试环境（v1.8.0）**：确认/部署 `mwtest` 后 `modgen testenv`（或 `modgen chat sky <size> <alt>`）升空再布置；仅点击已有机器/打开已有 UI 且不摆方块可豁免；结束 `modgen testenv --restore` 还原天气/刷怪锁并复位玩家（详见 §I / §G）
- **⛔ vdesk 捕获态别用左键点方块（v1.8.0）**：`world click-block` / `play --target` 的 `--button` 自动在 vdesk 下走右键，显式 `--button left` 默认拒绝（`vdesk-left-refused`）；别随手加 `--allow-vdesk-left`，它可能把目标方块挖掉（命令会检测 `block_broken` 并失败）

## 7. 文档索引（要细节就读）

| 文件 | 内容 |
|---|---|
| `references/NOTES.md` | **全量实测档案**：CLI、run_env/OnTick/read_debug_log/CheckCmpCode/进出试玩、触发器 VisualCode 逆向、prefab/贴图/模组包/发布链、minidive 世界通道、actlog、⑯ 自定义 UI（工程面/OpenUIView/DeveloperUIRoot/fgui snapshot）、⑰ UI 七缺口（anchor/dup/del-node/opt/模组包/运行期 CustomUI）、⑳ 外部反馈 18 条修复 + vdesk 登录失败(4625)诊断、㉔ 1.1.0、㉕ 1.2.0（ocr-roi/snap、UGC 相机/射线 API 实测、world aim 闭环、click-block、测试规范）、㉖ 1.3.0（runlog 运行档案、监视窗/接管队列/user_hint、vdesk P0 修复；2027-01-01 Windows 真机清单 1–7 全过 + 真机修 8 处，见 ㉖⑧）、㉗ 1.4.0 候选八项（UGC 全量扫描 21 命名空间、耗时打点、编辑器态 exec_lua、聊天框数字拦截本机没拦、测试模组 mwtest、高空平台/视角通 + UI 回调未证实 + 光标态用 Esc 退出、聊天契约 chat_contract、天气/时间/刷怪锁定 API）、㉘ 1.5.0 使用反馈修复（UI 顶栏脚本卡死红线、autoSizeType/短 ID/fresh-ui/ensure-play/click-block 遮挡与站位/日志等待/state 界面脚本等）、㉙ 1.6.0 反馈收尾（`modgen play` 组合冒烟、`ui add` 默认沿用模板 label autoSizeType、`img-import --node` 短 ID、`logs --follow` 真流式 NDJSON）、㉚ 1.7.0 第二轮反馈 10 项、㉛ 1.8.0 第三轮反馈（world set NameError/自定义方块 prefab 映射与写入、vdesk 左键防护与 block_broken、日志 200 条缓冲告警、play 字段语义、`testenv` 高空测试环境、shot --tag、user_hint 跨轮清理、文档对齐）、㉜ 1.9.0 工作日 backlog（声明式测试工位 `modgen workbench` + `tools\env_presets\`、`TEST_PARAMS` / `modgen testparams` + `test_params.lua`、`testmod.lua` 1.9.0 `block/place/fill/param`、UGC 全量 API 扫描归档 `ugc_surface_20270101.*`）、㉝ 1.9.1 自查修补（`--test-param` 改走 `mwp` + `[TEST] RSP` 真下发、`down` 关预开 UI 且部分失败可重试、`sky` 复用高空平台 `reused=~N`、`size` 奇数校验、`testparams --seq`）、㉞ 1.9.2 真机实测修复（`workbench run` click_args 坐标字段崩溃、`test_params.lua` `TP:set` 返回契约、`click_block` 目标同层防遮挡、夜间先 `moblock` 后 `time/weather`、捕获态聊天释放/重试/右键补点） |
| `references/lua-api.md` | 迷你世界 Lua 脚本 API 边界 + 最小模板（§8.1 相机/准星、§8.2 1.4.0 天气/刷怪/方块、§8.3 聊天事件与 mwtest/TEST_PARAMS 契约（1.9.2）、**§9 全量 UGC API 沙箱扫描**） |
| `references/ugc_surface_20270101.txt/.json` | 1.9.0 全量 UGC API 只读扫描归档（21 命名空间逐项函数/常量 + `#COUNT`；Player 99、TriggerEvent 262 等） |
| `references/modgen-pipeline.md` | 六层流水线总览（规格/脚本/触发器/贴图模型/地形建筑/装配发布） |
| `references/save-generation.md` | 存档/世界 ID/wdesc/云同步/发布 硬事实 |
| `references/ui-tree.md` | mwctl 界面层级 + 目标地图 |
| `references/commands.md` | mwctl 全部命令 / 短语 / 退出码 |
| `references/ui-map.md` | mwctl 坐标系 / 状态探针 / CEF 细节 |
| `references/workflows.md` | mwctl 12 个配方 + 报错对照 |
| `references/pitfalls.md` | 5 条死路 + 16 条坑 |
| `references/direct-channels.md` | 更直接的控制通道（CDP/UIA/日志落盘…） |
| `references/open-ecosystem.md` | 迷你世界开源生态普查 |
| `references/mwctl-readme.md` | mwctl v5.1 README |

## 8. 环境事实速记

- 游戏：`<游戏目录>\MicroMiniNew.exe` → 进程 `minigameapp.exe`
- 世界目录：`%APPDATA%\miniworddata110\data\w<owid>\`（`ugc\` 下是 UGC 3.0 工程）
- mwrc：11455（WS）· miniworld-mcp：11460（MCP，`http://127.0.0.1:11460/mcp`）
- 世界 owid / 玩家 uin / 昵称 都属于本机信息，**不在仓库里写**：配在 `config.local.json`（或 `MWCE_OWID`，见 §0.5）；文档里出现的 `modgen_test` 只是作者自测世界名，换机器时是你自己的世界
- 注入文件：`<PKG>\inject\`（InjectorAPC.exe / MwrcLoader_mm.dll / inject.lua / mwrc_connect.json）；`start.ps1` 默认找 `%USERPROFILE%\mwrc_inject`（`-InjectDir` 可改）
- 工具脚本跑法：`& <PY> <PKG>\tools\lua.py -e "return 1+1"`（exec_lua **global** 内联）· `& <PY> <PKG>\tools\lua_ugc.py -e "return tostring(Player:GetHostUin())"`（exec_lua **ugc** 沙箱：Player/Actor/CustomUI/Backpack 在这一层）· `tools/fgs.py --screens`（界面列表）· `tools/fgclick.py 4/4/5/0`（按路径点）· `tools/mwcall.py <tool> '<json>'`（任意 MCP 工具）