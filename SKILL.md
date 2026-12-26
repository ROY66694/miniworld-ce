---
name: miniworld-ce
description: 用命令行远程操控 Windows 上的《迷你世界》PC 版（1.61 / 开发 3.0）并自动生成模组：通过 mwrc + miniworld-mcp 的 Lua 注入通道直接读写 UGC 3.0 编辑器（不靠鼠标点击）——建/更新/删除脚本组件、试玩并读调试日志自诊断（modgen run/heal）、导入贴图建自定义方块 prefab、建道具 prefab（道具/食物/装备/枪械…）、建模组包(.mod)、放官方蓝图、触发器、自定义 UI 工程（modgen ui：建工程/套模板/加节点/改属性/挪节点/保存/删除）、用 minidive 读写世界方块；也保留 mwctl.py 的 OCR 读屏点击兜底。当用户要求为迷你世界生成模组/地图/道具/方块/贴图/自定义UI界面、写或改 Lua 脚本、试玩校验、看日志、打包模组（正式发布由用户手工完成）、或直接操控迷你世界时使用。
---

# 迷你造物引擎 MWCE（miniworld-ce）v1.0 — 迷你世界 AI 模组生成工具链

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
| 小工具 | `<PKG>\tools\lua.py` `fgs.py` `fgclick.py` `mwcall.py` `minidive_lua.py` `minidive_mcp_call.py` |
| 日志看板 | `<PKG>\tools\actlog_viewer.ps1`（悬浮窗）· `<PKG>\tools\actlog_report.py`（HTML 时间线） |
| 全量实测档案 | `<PKG>\references\NOTES.md`（~127KB：逆向 + 实测，遇到怪事先去里面搜） |

## 0.5 首次配置（每台机器一次；仓库里不带任何个人路径 / 账号 / 世界 ID）

个人相关的东西一律不进代码，统一由 `modgen/mwce_config.py` 解析：**环境变量 > `<PKG>\config.local.json`（已在 `.gitignore`，不会入库）> 无（报错并给指引）**。

| 值 | 环境变量 | `config.local.json` 字段 | 说明 |
|---|---|---|---|
| 目标世界 owid | `MWCE_OWID` | `owid`（整数） | `run/closed-loop/heal/texture/prefab/modpack create` 的默认世界；**没配会直接报错并提示**；单次可用 `--owid N` 覆盖 |
| 迷你世界启动器目录 | `MWCE_GAME_DIR` | `game_dir` | 里面要有 `MicroMiniNew.exe`（`mwctl launch` / 进 vdesk 起游戏用） |
| minidive 根目录 | `MINIDIVE_ROOT` | `minidive_root` | 里面要有 `server.py`（只有 `modgen world …` 子命令用） |
| minidive 的 python（可选） | `MINIDIVE_PY` | `minidive_py` | 缺省 `<minidive_root>\.venv\Scripts\python.exe` |
| 注入目录 | — | — | `mwrc\start.ps1 -InjectDir <目录>`，默认 `%USERPROFILE%\mwrc_inject` |

```powershell
Copy-Item <PKG>\config.example.json <PKG>\config.local.json
notepad <PKG>\config.local.json      # 填 owid / game_dir / minidive_root（用不到的留空/删掉）
```

（`scripts\mwctl.py` 也会读同一个 `config.local.json` 的 `game_dir`；模板见 `<PKG>\config.example.json`）

## 1. 开工前：确认链路活着（3 步）

```powershell
powershell -ExecutionPolicy Bypass -File <PKG>\mwrc\start.ps1   # 起 mwrc（11455 WS / 11460 MCP），没连上就注入
& <PKG>\mwrc\mw.ps1 ping                                       # 回 pong = 通了
& <PY> <PKG>\modgen\modgen.py state                             # isEditorMode + 世界上的脚本组件
```

- `start.ps1`：0=ready · 2=`-NoInject` 且没连 · 3=游戏没在跑（`minigameapp.exe`） · 4=注入了但 25s 没连上。
- 没连上常见原因：游戏没开 / 没进到一个 3.0 世界（要能进编辑器才行） / 上次注入后游戏重启过 → 重跑 `start.ps1` 再注入一次。
- 注入 = `InjectorAPC.exe + MwrcLoader_mm.dll`（手动映射 PE + QueueUserAPC，绕腾讯 ACE 对 LoadLibrary 的拦截）；每次注入一次性。
- mwrc 服务端跑着就别重启（`third_party\mwrc-main\logs\` 有日志）。

## 2. modgen.py 子命令速查（全部输出 JSON 到 stdout；都可加 `--out FILE` 存盘）

```
state                                   isEditorMode + 脚本组件列表
list                                    列脚本组件（uiid / displayName / runEnv / sourceType）
check   --script F                      只做静态检查 CheckCmpCode（语法 + 必须 return table）
run     --script F --name N [--display-name X] [--expect S ...] [--timeout 20]
        [--keep-playing] [--new] [--owid N] [--out FILE]
                                        建/更新组件 → 挂世界 → 试玩 → 读调试日志 → 诊断 → 回编辑器
heal    --script F --name N [--expect S ...] [--rounds 3] [--fixer "<cmd>"] [--workdir D]
                                        跑失败 → 写 request_roundN.json → 改脚本 → 重试（自修循环）
delete  --name N | --uiid ID            卸挂 + OnSaveEditData + 删资源索引
attach  --name N | --uiid ID            重新挂到世界
cleanup --prefix modgen_                按 displayName 前缀批量删
trigger --spec S.json [--uiid U | --name N] [--expect S] [--wait 3] [--skip-playtest]
                                        触发器 spec → 造块串链 → 保存 → 试玩 → 日志验证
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
world get X Y Z [...]                   读若干方块
world box X0 Y0 Z0 X1 Y1 Z1 [--top 20]  扫长方体区域 → 方块直方图（验证放置/蓝图是否落盘）
world set X Y Z id [--data D]           设一格（自动 journal，可 restore）
world fill X0 Y0 Z0 X1 Y1 Z1 id [--replace] [--dry-run]
world restore --op OP                  按 operation_id 还原
ui list [--include-templates]           自定义 UI：列世界里的 UI 工程（uiid/name/nodecount）
ui templates | types | images [--name-contains S]   内置模板名 / 14 种元素类型 / 官方图库(1279 张)
ui create --name N [--template dialog_panel|hud_status_panel|shop_panel|evaluation_panel|quest_tracker|inventory_panel|skill_bar|scoreboard_panel|status_panel|tutorial_popup|simple]
          [--open-editor] [--keep-open] [--no-bind]      建 UI 工程（默认 bind_to_scene）
ui tree --uiid U [--json]               节点树（自动 open_editor 兜底）
ui add --uiid U --type label|texture|button|progressbar|grid|... [--parent P] [--name N] [--attrs JSON] [--children JSON|@file]
                                        加节点；--children 可一次加整棵子树
ui set --uiid U --node N --props JSON   改节点 x/y/width/height/alpha/visible…
ui setcomp --uiid U --node N --property text|resId|fontSize|color|... --value V     改元件属性
ui move --uiid U --node N --to PARENT [--index I]    挪节点
ui save|open|close --uiid U             保存 / 打开编辑器 / 关闭（改完必须 save）
ui delete --uiid U --confirm            删 UI 工程
ui get --uiid U --node N                 读单节点全量属性（含 relation/sizeRelation/pivotX/posXIsPer…）
ui del-node --uiid U --node N --confirm  删单个节点（delete_asset kind=ui_node）
ui dup --uiid U --node N [--to P] [--name 新名]   复制节点（模型层 PasteNode，自动 save+close+open 重建视图）
ui anchor --uiid U --node N [--relation-h 1|2|3] [--relation-v 1|2|3] [--size-relation 1|2|3]
          [--pivot-x F --pivot-y F] [--pos-x-per on|off] [--pos-y-per on|off] [--w-per on|off] [--h-per on|off]
                                          锚点/百分比/轴心（ui_set 不支持这些，必须走这里；改完要 ui save）
ui opt --uiid U [--open-show-mouse on|off] [--open-other-close-me on|off] [--mask on|off] [--mask-touch on|off] [--level N] [--system-level 0~4]
                                          工程级开关（openShowMouse 默认 false=玩家点不到按钮；level 越大越上层）
ui img-list                             地图图片库（本地导入图 + 官方图）→ id / name / resId(8_<id>)
ui img-import --png F [--name N] [--uiid U --node N] [--no-save]
                                        本地 PNG/GIF → 地图图片资源（= 编辑器「上传图片→本地选图」同一条通道，无弹窗）；给 --uiid/--node 顺手 SetIcon + save
shot                                    截屏（返回 PNG 路径）
```

**退出码**：run / heal / trigger / blueprint / prefab / shot / world / texture / modpack → 0=ok；2=`need_fix`（heal 需要外部修复）；1=失败。`state`/`list`/`check` 恒 0。
**世界 owid 不再写死**：读 `MWCE_OWID` 环境变量或 `<PKG>\config.local.json` 的 `owid`（见 §0.5）；**没配时 `run / closed-loop / heal / texture / prefab / modpack create` 会直接报错并给出提示**；单次可用 `--owid N` 覆盖。（`state/list/check/delete/attach/cleanup/shot/trigger/blueprint/world/ui` 不吃 owid）

### run 的内部状态机（一次 3.4~4.4 s）

1. `CheckCmpCode` 静态检查（不碰世界）
2. `WorldRuleMgr.isEditorMode` 判状态；不在编辑器自动回
3. 按 displayName 找已有组件 → 有则**更新**（`component_code save check=true` → `create_component(uiid, attach_to_world=true)` 重挂）；无则新建（`run_env=only_run`）
4. `read_debug_log clear=true` 清缓存
5. fgui 点 `runModel` → 轮询到 `isEditorMode=false`（最多 30s）
6. 轮询 `read_debug_log(grep=display_name)` 直到 error / `--expect` 全中 / 超时
7. 自动回编辑器（`--keep-playing` 跳过）

### 诊断（结果里的 diagnosis.phase）

| phase | 含义 / 关键字段 |
|---|---|
| `syntax` | CheckCmpCode 失败。message 形如 `[string "CheckCmpCode"]:2: ')' expected near '<eof>'` 或 `脚本返回值不是表` |
| `runtime` | 试玩期 Log Error：`line`（1-based 脚本行号）、`message`、`errors[]`、`hints[]` |
| `no_output` | 超时且没有该组件日志 → 查 OnStart / runEnv / grep tag |
| `expect_missing` | `missing[]` / `got[]` |
| `not_in_editor` / `ui` / `playtest_not_started` | 界面/状态问题 |

### heal 自修循环

- 不带 `--fixer`：跑一轮失败就退出码 2，并写 `heal_<name>/request_roundN.json`（code / diagnosis / log_messages / errors / steps / expects）→ **给 AI 看 → 改脚本 → 再跑**。
- 带 `--fixer "cmd"`：失败后执行 `cmd "<request.json>" "<out.lua>"`，读 out.lua 当下一轮代码，直到通过或 `--rounds` 用完。示例 `modgen/demo_fixer.py`。
- 每轮快照 `heal_<name>/roundN.lua` / `roundN.fixed.lua`，最终 `final.lua`。

## 3. 写迷你世界 Lua 脚本的硬规则（都是踩过坑的）

- 脚本必须 `return Script`（一个 table）。入口 `function Script:OnStart()`；周期 `function Script:OnTick(dt)`。
- **只有 OnStart + OnTick 会触发**；`OnUpdate` 对脚本组件永不触发。`openFnArgs = { OnStart = true, OnTick = true }`。
- 组件 run_env 必须是 `only_run`（modgen 已自动设置）；`RunAndEdit` 在试玩里不会启动。
- 验证一律 `print("纯ASCII大写标记")` + `--expect 标记`（grep 是纯子串；print 里带上 displayName 最稳）。
- 运行期错误 message 里带 `[string "<uiid>"]:<行号>: <原因>`（行号 = 脚本代码 1-based）。
- 模板：`<PKG>\modgen\hello_template.lua`。
- 不确定的 API 先写最小 `return tostring(xxx)` 用 `tools/lua.py -e "..."` 探，**别臆造**（边界见 `references/lua-api.md`）。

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

`trigger --spec spec.json`（spec: event / actions / expect —— 格式见 NOTES 触发器章节）

### E. 兜底 mwctl（OCR + 鼠标，mwrc 不通时）

```powershell
python <PKG>\scripts\mwctl.py ui            # 0 秒：当前界面有什么 + 能达成什么
python <PKG>\scripts\mwctl.py what 看日志    # 目标 → 怎么做
python <PKG>\scripts\mwctl.py see           # OCR 读屏（1~2s）
python <PKG>\scripts\mwctl.py ask "帮我改一下代码 C:\work\x.lua 看到 MYMOD-OK"
```

（依赖 Python + Pillow；界面层级表见 references/ui-tree.md，命令见 references/commands.md）

### E2. 虚拟桌面 vdesk（child session：点击/按键不抢用户焦点）

```powershell
python <PKG>\tools\vdesk\vdesk.py start        # 开：起子会话宿主(-hidden) → 拿 session id → SYSTEM 任务投递常驻 agent（首次等 ~25s）
python <PKG>\tools\vdesk\vdesk.py status|stop  # 看状态 / 关（退 agent → 杀宿主 → 注销子会话）
python <PKG>\tools\vdesk\vdesk.py exec '"<游戏目录>\MicroMiniNew.exe"' --cwd '<游戏目录>'
python <PKG>\tools\vdesk\vdesk.py shot out.png | click X Y | key 0D | fg 迷你世界 | list | state
```

- **开着 vdesk 时 `mwctl.py` 所有命令自动改道进子会话**（`_vdesk_forward`：`%TEMP%\mwce_vdesk\state.json` 在 + 当前不在子会话 → 整条命令交给 vdesk.py 在子会话里跑）→ **照旧调 mwctl 即可**，点击/按键/截图都发生在子会话，用户光标/前台纹丝不动。关改道：`MWCE_NO_VDESK=1`
- **开着 vdesk 时 `modgen.py world …`（minidive 通道）也自动改道进子会话**（`_vdesk_forward_world` → `vdesk.py run`）。原因：minidive 的共享内存/互斥体是 `Local\`（按会话隔离）+ `EnumWindows` 找窗口只枚举本会话 → MCP/keeper 必须和游戏在同一个会话里。**其它 modgen 子命令（state/run/trigger/ui/prefab/…走 11460 MCP 的）不用改道，照旧在 session 1 跑。**
- **整条模组开发进 vdesk 的标准流程**（全部从 session 1 发命令）：
  1. `vdesk.py start` → `vdesk.py exec '"<游戏目录>\MicroMiniNew.exe"' --cwd '<游戏目录>'` → 等 ~50s 到主界面（已自动登录 <uin> <玩家昵称>）
  2. `powershell -File <PKG>\mwrc\start.ps1`（跨会话注入子会话里的 minigameapp：InjectorAPC exit 0 → bridge alive；11460 已在 session 1 听着就复用）
  3. 进测试世界编辑器（design 坐标，`mwctl click`，每步隔 2~4s）：`进入游戏 650 545` → 大厅弹窗（若有，如「百变换装间」）点 X `1205 134` → `开始游戏 795 270` → 世界卡片 `568 320`（modgen_test）→ `编辑模式 715 555` → `mwctl state` 应回 `world_captured`
  4. `modgen.py state` / `list` / `ui list`（11460）→ OK；`modgen.py world info`（自动转投子会话）→ OK
- 子会话进程是**用户环境块**（vdesk_launcher 用 `CreateEnvironmentBlock(hdup)` + `CreateProcessAsUser(..., CREATE_UNICODE_ENVIRONMENT)`）→ APPDATA/USERPROFILE 指向 `%USERPROFILE%`，游戏才会登录、才能看到用户世界。（不传时继承 SYSTEM 环境 → 未登录、点进入游戏弹「注册新迷你号」）
- 需要**管理员**；子会话与用户同账户（文件/注册表共享、窗口互不可见）；同一时刻只允许一个子会话（豆包「虚拟桌面」占着时先 `vdesk.py kill-session`）
- ⚠ 子会话刚出现时 `WTSQueryUserToken` 会 err=1008，要 ~25s 就绪（start 已内置每 4s 重投、75s 超时）；子会话里跑 mwctl 要用带 Pillow 的 python（PATH 上的 `python` 有，venv 没有）→ vdesk.py 自动挑
- 细节：`references/NOTES.md` §20（20.5 自制子会话、20.6 正式入口、20.7 模组开发全链路进 vdesk）

### F. 自定义 UI（界面工程，`modgen ui`）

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
   - 锚点/百分比：`ui anchor --uiid <U> --node <N> --relation-h 3 --relation-v 1 --size-relation 2 --pivot-x 0 --pivot-y 0 --w-per on`（relation 水平 1居中/2左/3右；垂直 1居中/2上/3下；sizeRelation 1双向/2宽/3高）→ **改完记得 `ui save`**
   - 复制节点：`ui dup --uiid <U> --node <N> [--to 新父] [--name 新名]`（内部 CopyNodeInfoToPasteboard→PasteNode→save→close→open，返回 new_id；PasteNode 末尾的 pComponentNode 报错是无害的）
   - 删单节点：`ui del-node --uiid <U> --node <N> --confirm`
   - 读单节点：`ui get --uiid <U> --node <N>`
   - 工程开关：`ui opt --uiid <U> --open-show-mouse on --level 2`
   - 自定义贴图（本地图，不用云上传）：`ui img-import --png 我的图.png --name my_icon --uiid <U> --node <texture节点>` → 返回 `resId`（`8_<id>`）已写进节点并 save；看已有图 `ui img-list`。⚠ 导入后资源表 id 约 1s 才从 logicId 稳定成正式 id，命令内部已轮询等（`idSettled:true` 才算稳）
   - 进模组包：`modpack create --name … --prefab <uiid 或工程名>`（`_resolve_prefab_arg` 已认 UI 工程）
8. 运行期改属性（试玩里 Lua，`CustomUI` 表）：`CustomUI:SetText(uin, UIID, NODE, "…")` / `SetPosition/SetSize/SetColor/SetFontSize/SetTexture/SetAlpha/HideElement/ShowElement/RotateElement/...`，uin=`Player:GetHostUin()`（**没有 `GetSize`**，小写 `getSize` 才在导出表里）。运行时 fgui 节点名会被生成成 `<uiid>_N`，不是编辑器里的 name
9. ⚠ 还差一处**没打通**（别当已可用）：① 按钮点击 → Lua 回调：`AddTriggerEvent(TriggerEvent.UIButtonClick/UIBtnClick/UIButtonTouchBegin)` 注册 ok，但 fgui `emit`/`click`/`hit` 模拟都不触发（UI 在 BACKGROUND 层，被试玩工具条 `miniui.Window` 和 `InMapSetMainAutoGen` 挡住 hit；原生派发未证实）。（② 自定义 UI 贴图导入 ✅ 已通：`ui img-import` 走 `UGCMapResourceImport` 本地导入通道，见上文第 1 条）
- 细节 & 实测：`references/NOTES.md` ⑯ ⑰ 节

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
- 别重启 / 杀 `minigameapp.exe`（会要重新注入）
- 别臆造没验证过的 Lua API
- UI 工程别直接写盘（`customui\userdefault\<uiid>\project.proj` 是 `\xe7MWE` 魔数的加密私有二进制）→ 一律走 `modgen ui`；试玩回编辑器后 `ui list` 可能少工程、`get_ui_tree` 可能报 C++ exception → `ui tree` 内部会自动 `open_editor` 兜底
- `--expect` 用纯 ASCII 大写标记
- 删组件用 `modgen delete / cleanup`，别在游戏里乱点
- exec_lua 用 `mode=global`（mwrc config 已开 `allow_global_exec:true`；换机器要确认）
- `world set/fill` 前先 `world get` 备份（journal 在 `modgen` 里，`world restore --op` 可回滚）

## 7. 文档索引（要细节就读）

| 文件 | 内容 |
|---|---|
| `references/NOTES.md` | **全量实测档案**：CLI、run_env/OnTick/read_debug_log/CheckCmpCode/进出试玩、触发器 VisualCode 逆向、prefab/贴图/模组包/发布链、minidive 世界通道、actlog、⑯ 自定义 UI（工程面/OpenUIView/DeveloperUIRoot/fgui snapshot）、⑰ UI 七缺口（anchor/dup/del-node/opt/模组包/运行期 CustomUI） |
| `references/lua-api.md` | 迷你世界 Lua 脚本 API 边界 + 最小模板 |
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
- 工具脚本跑法：`& <PY> <PKG>\tools\lua.py -e "return 1+1"`（exec_lua 内联）· `tools/fgs.py --screens`（界面列表）· `tools/fgclick.py 4/4/5/0`（按路径点）· `tools/mwcall.py <tool> '<json>'`（任意 MCP 工具）