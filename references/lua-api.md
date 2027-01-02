# 迷你世界 UGC 3.0 · Lua 脚本 API 资料（lua-api）

> 来源说明：迷你世界官方几乎不放脚本文档。本文件内容来自**游戏自带的默认脚本模板**（`scripts/examples/template.lua`，新建脚本时游戏自动填充的那份）逐行整理 + 真机实测验证（`print` → 调试面板日志）。
> 凡标注「模板」的都是官方模板原文里的写法；标注「实测」的是本工具真机跑通过的；其它没写的 API **不要臆造**——写之前先查模板/游戏内代码补全，拿不准就先用最小 print 脚本验证。

---

## 1. 一个脚本长什么样（框架）

```lua
local Script = {}

-- 属性定义（会显示在编辑器的组件属性面板里）
Script.propertys = {
    varNum = {
        type = Mini.Number,     -- 类型
        default = 0,            -- 默认值
        displayName = "数值",    -- 面板上显示的名字
    },
}

-- 开放给别的组件调用的函数（组件事件/函数列表里可见）
Script.openFnArgs = {
    --[[ 函数开放配置示例
    Add = {
        returnType = Mini.Number,             -- 返回值类型（不填则为无返回值）
        displayName = "函数别名",              -- 代码块上显示的别名（不填缺省显示函数名）
        params = {Mini.Number, Mini.Number},  -- 参数类型列表（不填 = 无参数）
    },
    ]]
}

-- 组件启动时调用（入口）
function Script:OnStart()
    self.varNum = 100        -- 改属性
    print(self.varNum)       -- 输出到调试窗口日志
end

return Script                -- 文件最后必须 return Script
```

要点：
- `Script:OnStart()` 里 `self` 是脚本实例；属性用 `self.varNum` 读写。
- 方法定义用冒号 `function Script:Name(...)`（自带 self）。
- 语言就是标准 Lua（`--` 注释，`--[[ ]]` 块注释）。
- 文件编码 UTF-8；本工具从磁盘 `.lua` 灌进游戏编辑器（不走打字）。

---

## 2. 事件 / 回调

| 写法（模板原文） | 说明 |
|---|---|
| `self:AddTriggerEvent(TriggerEvent.PlayerClickBlock, self.OnPlayerClickBlock)` | 监听「玩家点击方块」 |
| `self:AddTriggerEvent(TriggerEvent.PlayerInputKeyDown, self.OnKeyW, KeyCode.W)` | 监听键盘按下快捷键 W；**不传第三个参数 = 同时监听其他所有键**（回调里自己判是哪个键） |
| `self:AddCustomEvent("msg123", self.OnCustomEvent)` | 监听自定义事件 `"msg123"` |
| `self:PushCustomEvent("msg123", 1, 2, 3)` | 发送自定义事件（可带最多若干参数） |

回调签名（模板原文）：

```lua
function Script:OnPlayerClickBlock(event)
    -- event.eventobjid  点击方块的玩家对象 id
    -- event.blockid     点击的方块类型
    -- event.x / event.y / event.z  被点方块坐标
end

function Script:OnCustomEvent(event, arg1, arg2, arg3)
    print("收到msg123广播 ", arg1, arg2, arg3)
end

function Script:OnKeyW()
    print("按下快捷键w")
end
```

已确认存在的枚举/全局名（来自模板）：`TriggerEvent.PlayerClickBlock`、`TriggerEvent.PlayerInputKeyDown`、`KeyCode.W`、`Mini.Number`、`ObjType.Mob`、`RoleAttr.CurHp`、`GameObject`、`Actor`。

### 2.1 ⚠ 跨组件自定义事件：`Script:PushCustomEvent(...)` 是**静默失败**

真机上踩过的坑（P1-7）：

- `Script` 只是本文件里 `local Script = {}` 定义出来的**表**，不是运行时实例。对 `Script` 调实例方法
  （`Script:PushCustomEvent(...)`、`Script:AddCustomEvent(...)`、`Script:DoTaskInTime(...)` 等）**不会报错、也不会生效**，
  外面套 `pcall` 同样抓不到（失败是静默的，连错误信息都没有）。
- 只有 `OnStart` / 各回调里拿到的 **`self`** 才是运行实例。

正确写法：

```lua
local Script = {}
local live = nil                       -- 把运行实例存下来

function Script:OnStart()
    live = self                        -- ← 关键
    self:AddCustomEvent("my_event", self.OnMyEvent)   -- 监听用 self（此刻就有）
end

function Script:OnMyEvent(event, a, b)
    print("收到 my_event", a, b)
end

-- 在别的函数 / 回调 / 延迟任务里发事件：一律 live:PushCustomEvent(...)
function Script:FireSomething(v)
    local ok, err = pcall(function() live:PushCustomEvent("my_event", v, 0) end)
    if not ok then print("[事件发送失败]", tostring(err)) end   -- 别把错吞了
end

return Script
```

- **静态拦截**：`modgen check`、`modgen run`、`modgen ui-script save` 都在 Python 侧做静态检查（`static_check_lua`），
  遇到 `Script:某方法(...)` 且该方法不是本文件用 `function Script:某方法` / `Script.某方法 =` 定义的 → 直接报 error 拦下
  （`modgen run` 甚至不碰游戏就返回 `diagnosis.phase="static"`）；只是用了自定义事件却没存 `live = self` → 给 warning。
- **运行时 helper**：写事件发送一律包一层 `pcall` + `print("[事件发送失败]", tostring(err))`，别让错误沉底。
- 从**界面脚本**（UI 的 ScriptDev 组件）发事件给世界脚本、或反过来，都遵守同一条：`live = self` + `live:PushCustomEvent(...)`。

---

## 3. 定时器

```lua
-- 5 秒后执行 1 次
self:DoTaskInTime(function()
    print("定时器执行")
end, 5)

-- 5 秒后开始，每 3 秒执行 1 次，共 10 次（次数不填 = 无限次）
local task = self:DoPeriodicTask(self.OnPeriodicTask, 3, 5, 10)
-- task:Pause()    暂停
-- task:Resume()   恢复
-- task:Cancel()   取消

function Script:OnPeriodicTask()
    print("定时器执行")
end
```

参数顺序：`DoPeriodicTask(回调, 间隔秒, 延迟秒, 次数)`；`DoTaskInTime(回调, 延迟秒)`。

---

## 4. 世界对象（创建 / 改属性）

```lua
local objs = GameObject:CreatePrefab(ObjType.Mob, 3400, event.x, event.y + 1, event.z)
if objs and objs[1] then
    -- 方式 A：取官方组件直接改字段
    local hpCmp = objs[1]:GetComponent("HP")     -- 取血量组件
    if hpCmp then
        hpCmp.hp = 120
    end
    -- 方式 B：Actor 接口改属性
    Actor:SetAttr(objs[1]:GetId(), RoleAttr.CurHp, 120)
end
```

- `GameObject:CreatePrefab(ObjType.Mob, 3400, x, y, z)` 返回对象数组；`3400` 是「嘟嘟鸟」的预制体 id（模板示例）。
- `objs[1]:GetId()` 取对象 id；`objs[1]:GetComponent("HP")` 取组件。
- 模板示例是「点方块 → 在上方生成一只嘟嘟鸟 → 血量设 120 → 发自定义事件」。

---

## 5. 日志输出

- `print(...)` 直接进试玩调试面板（面板里显示为 `[时:分:秒.毫秒]Log: 内容`）。
- 多个参数用逗号/空格分隔，日志里拼成一行。
- **实测**：`OnStart()` 里 `print("MWCTL-PHRASE-OK")` 或 `print("MWCTL-V3-OK")`，用 `跑脚本 xxx.lua MWCTL-OK` 就能在面板日志里 OCR 命中并校验通过。
- 建议调试标记用**纯 ASCII 大写+连字符**（如 `MYMOD-OK`、`STEP1-OK`），OCR 抗噪最好；中文日志也能认但有噪声。
- **`modgen run` 的日志过滤（P1-10/12 之后）**：工具改成先拉全量 `read_debug_log`，再按「组件 id / 组件 displayName / 消息里含 displayName」过滤，
  所以 `print("OK")` 不用再硬塞组件名；不过日志面板里每条都是 `Log: 内容`，**建议还是带上简短前缀**（如 `print("[我的界面/组件] 状态事件注册", ok)`）方便人看。
- **⚠ 脚本 `print` 的日志在 `read_debug_log` 里其实归在 `cmp_name=cmpid="system"` 组**（不是脚本组件自己的 id；官方界面脚本的 print 也一样）：
  组件 id 命中不到时，`modgen run` 会回退到 system 组条目里按 `--log-tag TAG`（可多次给，大小写不敏感的子串）挑日志（`pick_component_entries`）。
  → 跑测试模组/任何只靠 print 的脚本，**`modgen run` 要带 `--log-tag <前缀>`**（如 `--log-tag MWTEST`），否则会误报 `no_output`；看跨组件日志仍用 `modgen logs --grep X --tail N`。
- 日志里的 `nil` 尾巴（`print("A", a)` 里 a 是 nil → 末尾多出 `,nil`）会被工具自动清掉；`run` 结果里另有 `all_errors` / `recent_logs`（最后 N 条）给出其他组件（含界面脚本）的报错。

---

## 6. 最小可验证脚本模板（照着改最快）

```lua
local Script = {}

function Script:OnStart()
    print("MYMOD-OK")
    self:AddTriggerEvent(TriggerEvent.PlayerClickBlock, self.OnPlayerClickBlock)
end

function Script:OnPlayerClickBlock(event)
    print("CLICK", event.x, event.y, event.z, event.blockid)
end

return Script
```

验证：保存到 `C:\Users\<你>\AppData\Local\Temp\doubao_cu\xxx.lua` → `python mwctl.py ask 帮我改一下代码 <路径> 看到 MYMOD-OK`。

---

## 7. 编辑器里有的其它入口（没有测过，仅供参考）

- 编辑器顶部菜单：文件（打开/保存/导出/清空）、帮助、调试；左侧是脚本列表/组件栏（`see` 在 editor 态实测能 OCR 出 ~86 行：菜单文字 + 整屏 Lua 代码）。
- 调试面板（试玩中右上机器人打开）里有「全量监控 / 耗时日志 / 系统日志」分类 —— 本工具 `看日志` 会顺手把「全量监控」打开。
- 想确认某个 API 存不存在：在编辑器里手打几个字母看有没有补全（本工具没法替你读补全列表）；或者写个只 `print(tostring(SomeName))` 的脚本跑一遍，报错/日志会说话。
- 其它组件（模型/贴图/触发器/界面）目前**只能走游戏内 UI 手动**，脚本侧无对应的文件导入通道（`.script` 是加密 ZIP）。

---

## 8. 2026-12-27 真机补测（《冰封末日》反馈 · P2-③）

> 全部在 **`exec_lua(mode=ugc)`** 沙箱里测（`tools/lua_ugc.py` 或 `modgen run --open-ui` 同层）；`mode=global`（`tools/lua.py`）只能碰全局 `World` 之类编辑器层对象。

| API | 实测结果 | 正确写法 / 备注 |
|---|---|---|
| `Player:GetHostUin()` | ✅ 可用 | `local u = Player:GetHostUin()` → 玩家 uin（数字）。`Player:OpenUIView(u, "<uiid>")` / `HideUIView(u, "<uiid>")` 的第一个参数就是它 |
| `Actor:GetPosition(u)` | ✅ 可用，**返回 3 个数字的多返回值，不是表** | `local x, y, z = Actor:GetPosition(u)`；写 `local p = Actor:GetPosition(u); p[1]` 会错（p 只是第一个数字） |
| `Actor:SetPosition(u, x, y, z)` | ✅ 可用 | 四参：uin + 整数坐标。`modgen run --keep-pos` 就是靠它把玩家放回试玩前的位置（`modgen.py _set_ugc_player_pos`） |
| `Actor:GetRotation` | ❌ 不存在 / 不可用 | 读不到玩家朝向角。**v1.2.0 起改用 `Actor:GetFaceYaw(u)` / `Actor:GetFacePitch(u)`**（见 §8.1），配合 `Player:GetAimPos(u)` 用 `modgen world aim` 闭环对准，或自己 `relmove` |
| `World:GetAllPlayers` | ❌ `mode=global` 里是 nil | 全局 `World` 没有这个方法；别在 `tools/lua.py`（global）里调 UGC 的 Player/Actor/CustomUI/Backpack，一律换 `mode=ugc` |
| `Backpack:AddItem(u, item, num)` | ✅ 可用 | 三参：uin、物品 id/描述、数量 |

**配套备忘（日志侧）**：
- 脚本组件 `print(...)` 的日志消息前缀带 `[(HH:MM:SS.mmm)]`；`read_debug_log` 返回的脚本条目本身**没有** `timestamp` 字段（游戏按 `timestamp or 0` 排 → 组间乱序），要看时间顺序就用 `modgen logs`（客户端按消息里的时间戳排好再 `--tail N`）。
- 触发器日志的 `message` 是模板（如 `输出%1%2`），实际值在 `param` 里；`--grep` 同时匹配 message 与 param。
- `exec_lua` 两种模式参数不同：`global` 要带 `confirm: true`（`tools/lua.py` 已带）；**`ugc` 不带 confirm，带 `name`**（`tools/lua_ugc.py` 已封好）。

### 8.1 相机 / 朝向 / 准星射线 API（2026-12-27 真机实测 · MWCE 1.2.0）

> 环境：试玩态（`isEditorMode=false`）的 `exec_lua(mode=ugc)`；完整方法表快照见开发机的 `probe_cam_keys.txt`（Player 99 / Actor 91 / World 86 个方法）。`modgen world aim` / `click-block` 就建在这组 API 上。

| API | 实测结果 | 说明 / 约定 |
|---|---|---|
| `Actor:GetFaceYaw(u)` | ✅ 度（float） | 玩家水平朝向角。实测约定：**forward.x = -sin(yaw)、forward.z = -cos(yaw)** → yaw = -180 朝 +Z，yaw = -90 朝 +X；`target_yaw = deg(atan2(-dx, -dz))`（d = 目标 − 眼位） |
| `Actor:GetFacePitch(u)` | ✅ 度（float） | **pitch 正 = 低头**；forward.y = -sin(pitch)；`target_pitch = deg(atan2(-dy, hypot(dx, dz)))` |
| `Actor:SetFaceYaw(u, deg)` / `Actor:SetFacePitch(u, deg)` | ⚠ 返回 true 且当场能读到新值，**但下一帧被相机覆盖回原值**（对玩家无效） | 别拿它瞄准 → 用 `mwctl relmove`（`modgen world aim` 已封装闭环） |
| `Player:GetRayOriginPos(u)` | ✅ 返回 3 个数字（多返回值） | 射线起点≈眼位（脚位 +约1.42~1.5，实测有 ±0.03 浮动） |
| `Player:GetAimDir(u)` | ✅ 返回表 `{x, y, z}` | 视线单位方向向量 |
| `Player:GetAimPos(u)` | ✅ 返回 3 个**整数**（多返回值）= 准星命中的方块坐标；**仅试玩态有**，编辑器态返回空（nil） | 判定「准星是否对准目标方块」最可靠：`ax == tx and ay == ty and az == tz`。注意它给的是方块坐标，不是命中点浮点 |
| `Block:GetBlockID(x, y, z)` | ✅ | 读任意方块 id；自定义方块返回字符串（如 `r0_7720874452435327911_9729`） |
| `Player:RotateCamera(u)` / `Player:ResetCameraAttr(u)` / `Player:ChangeViewMode(u)` | ❌ 返回 true 但无实际效果 | 改不了玩家相机朝向 |
| `Player:SetCameraRotTransformTo(u, {x=0,y=60,z=0})` | ❌ 返回 false | — |
| `Player:SetCameraPosTransformBy(u, …)` | ❌ 报错（内部 Lua wrapper：`.../luascript/ugc/framework/services/Player.lua:2639`） | — |
| `World:GetRayBlock` / `World:GetRayLength` / `World:GetDirRayDetection` / `World:CalcDirectionByYawAngle` | ❌ 各种参数组合都返回 nil/空 | 射线检测走 `Player:GetAimPos`；`World.CalcDirectionByCoord` 返回向量表（未深入） |

**瞄准实操要点**（`modgen world aim` 的 `aim_to_block` 就是这么写的）：
- 目标点取方块中心 `(x+0.5, y+0.5, z+0.5)`；用 `Player:GetRayOriginPos` 当眼位。
- 鼠标灵敏度**不是常数**（Windows 鼠标加速：实测 0.16–0.36°/px 都有）→ 每轮 `relmove(px,py,--steps 8)` 后重读 yaw/pitch，用 `gx = Δyaw/px`、`gy = Δpitch/py` 更新增益（同号且 |px|≥6 才更新，clamp 0.05–0.8），并限幅 ~120–160px/轮。不要手算一次性转到位。
- `mwctl relmove` 要用 `--steps 8`（实测 `--steps 1` 的大位移可能无效）。
- 命中判据用 `Player:GetAimPos == 目标方块坐标`；命中时角度误差可以还很大（实测偏 13° 仍命中，因为方块有体积/视锥容差）。
- 点击：准星捕获态（`mwctl info` 的 `captured=True`、state=`play`）下对屏幕中心设计坐标 **(648,391)**（= 客户区 1280×720 中心 + 边框 8,31）发 `mwctl click 648 391 --allow-captured` → 触发方块脚本的 `PlayerClickBlock`（`event.blockid / event.x,y,z / event.eventobjid`）。

### 8.2 1.4.0 真机补测（2027-01-01 · 1.62.12.0 · 试玩态）

> 与 §8.1 同一层：`exec_lua(mode=ugc)`。环境 `modgen_test` 世界试玩态。未写「✅」的都是没证实或没测。

| API | 实测结果 | 说明 / 正确写法 |
|---|---|---|
| `Block:PlaceBlock(blockid, x, y, z)` | ✅ 4 参 → `true` | **blockid 在前**：`Block:PlaceBlock(101, 212, 150, 802)`；先 `Block:IsAirBlock(x,y,z)` 判空，放完 `Block:GetBlockID(x,y,z)` 读回一致（100=平台用草方块，101=棕色方块） |
| `World:GetHours()` / `World:SetHours(h)` | ✅ | 设 20 后 `IsDaytime()`=false；`GetDay()`=40 |
| `World:SetTimeVanishingSpeed(n)` | ✅（只证实 n=0 冻结） | `SetTimeVanishingSpeed(0)` → 设 12 后等 5 s 仍是 12；n=100 五秒内小时整数看不出变化（加速未证实） |
| `World:GetGroupWeather(g)` | ✅ | 共 **121 组**（g=0..120），默认全 =1，取不到 nil |
| `World:SetGroupWeather(g, id)` | ✅ id 1..6；id 0 → `false` | 读回 = id；改完记得改回 1 |
| `World:GetBiomeGroup(x, z)` | ✅ **两参** | 传 `(x,y,z)` 三参返回 nil；返回 1 / 2（随位置变）。`World:GetBiomeType(...)` 各种传参全是 nil |
| `World:GetWorldCreateMobRule()` | ✅ 返回大表 | **90 个组**；组 0 有 31 条、权重和 8036；全表 1208 个带 `weight` 的条目 |
| `World:SetWorldCreateMobRule(t)` | ✅ 整表写；`{}` 无效 | `SetWorldCreateMobRule({})` → true 但读回仍 90 组 → **要深拷贝原表、把每条 `weight` 置 0 再传回**；恢复时把备份表传回（实测权重和 8036 → 0 → 8036） |
| `World:SetMobSpawnDensity(a)` / `(a,b)` | 单参 `false`；两参 `true` | 没有 getter，语义未证实 |
| `debug` 表 | ❌ nil | UGC 沙箱里没有 |
| 编辑器态 `exec_lua(mode=ugc)` | ✅ 能跑 | `Player/Actor/World/CustomUI/Block/Backpack` 都在，`Player:GetHostUin()` 有值；**差异**：`Player:GetAimPos` = nil、`World:GetGameMode()` = 4（试玩态 = 5） |
| 编辑器态 `exec_lua(mode=global)` | 只有 `World` / `UGCGetInst` / `GetInst` | `Player` / `Actor` = nil |
| `Player:GetAimPos(u)` 的坑 | 光标态（`play_cursor`）下 = **nil** | 有 `openShowMouse` 的 UI 开着时 `world aim` 会 8 轮 dyaw=0 失败；**先 `mwctl key esc` 回准星态**（captured=True / state=play），别按反引号（本机 1.62.12 上 PostMessage / SendInput 发 `` ` `` 都没反应） |
| `Player:HideUIView(u, uiid)` | 返回 true 但**屏幕没变** | 隐藏 HUD（`mcp_probe_ui_c`）后前后截图像素差均值 0.86 → 别指望它退光标模式 |
| 光标态下 `mwctl click <xz>` 点方块 | ❌ 不触发 `PlayerClickBlock` | 光标点击只走 UI；方块点击必须准星态 + 屏幕中心 (648,391) |

### 8.3 聊天输入事件 & 测试模组契约（1.4.0 种子 → 1.9.2 调试控制台）

- **一条聊天同时发两个事件**：`PlayerNewInputContent` + `PlayerInputContent`；`event.content` 是原文（若某些封装下 `content` 为空，再兜底读 `event.CurEventParam.EventString` / `event.EventString`，`testmod.lua` 与 `test_params.lua` 都按这三层取）→ 只监听一个来执行（`modgen/testmod.lua` 只在 `PlayerInputContent` 里跑命令，`PlayerNewInputContent` 仅打印一行 dup 留痕）。
- 本机单机试玩实测 `hello` / `abc` / `abc123` / `12345` / `一二三` / `abc一二三def` **全部原样抵达脚本**（没看到数字拦截；联机链路未测）。
- 契约（与 `modgen/testmod.lua`、`tools/chat_contract.py` 一致）：
  - 请求：`mw <seq> <cmd> [args...]`；seq 和数字参数 alpha 编码 `0=a…9=j  -=k  .=l`
  - 应答：`[MWTEST] RSP <seq> OK k=~v …` / `[MWTEST] RSP <seq> ERR <msg>`（只有 `~` 前缀的值是数字）
  - 事件：`[MWTEST] EV <EventName> k=~<number>|<k>=<string>`
- 模组命令（1.9.2）：`ping` / `time <h>` / `weather <id>` / `moblock on|off` / `tp <x> <y> <z>` / `sky [size] [alt] [block]`（已有同种平台返回 `reused=~N` 可复用）/ `echo <token>` / `block <x> <y> <z>`（读方块）/ `place <block> <x> <y> <z>`（放方块并回读 `was/now`）/ `fill <block> <x1> <y1> <z1> <x2> <y2> <z2>`（闭区间，体积上限 512）/ `param set <k> <v> | get <k> | list | clear`（mwtest 自己的调试参数表）。部署：`modgen run --script <PKG>\modgen\testmod.lua --name mwtest --keep-playing --timeout 8 --log-tag MWTEST`。
- **TEST_PARAMS 协议（1.9.2，`modgen/test_params.lua`）**：请求 `mwp <seq> set <key> <value> | list | clear [key]`（seq 与数值 value 用同一 alpha 编码，数值前缀 `n`，如 `nbf`=15）；应答 print `[TEST] RSP <seq> OK ...` / `[TEST] RSP <seq> ERR <msg>`（测试脚本内嵌 `TP = MWCE_TestParams({...})`，`TP:attach(self)` 注册 `PlayerInputContent`，业务读 `TP:get(key)`）。**v1.9.2 真机修复：`TP:set(key,value)` 成功返回 `old, nil`（此前返回 `old, value` 被 `handle_chat` 误当错误，永远回 `ERR 1`）**。响应日志为 `[TEST] 放宽: k old->new` / `[TEST] 恢复默认: k = v`。`modgen workbench up/run --test-param K=V` 与 `modgen workbench down` 都走这条协议（失败无回执 → `testparams_no_response`，不会静默假装已放宽）；`modgen testparams set/list/clear [--seq N]` 可单独发。
- 日志：脚本 print 被归到 `cmp_name=cmpid="system"` 组，`modgen run` 不带 `--log-tag` 时抓不到（会误报 no_output）→ **`--log-tag MWTEST`** 直接进 `log_messages`；要跨组件/翻历史用 `modgen logs --grep MWTEST --tail 30 --out x.json` + `python tools\chat_contract.py parse <文本>`。
- **一条命令发指令并等回执（1.4.1 修复轮）**：`modgen chat <cmd> [args...] [--seq N] [--timeout 8.0] [--dry-run]` —— 内部 `chat_contract.build_chat`（数字参数才 alpha 编码、非数字词原样、含空白报 ValueError）→ `mwctl` 打字发送 → 轮询日志等 `[MWTEST] RSP <seq>` → `decode_chat`；返回值 `ok/seq/chat/send/waited_s/status/data/raw(/error/dry_run)`。实测 `modgen chat ping` → `data.pos=212.5,72.06,800.5, hours=8, daytime=true, weather=1, aim=none`；`modgen chat echo hi` → `data.text=hi`；`modgen chat time 23` → `raw="ok=true hours=~cd daytime=false"`、`data={ok=true,hours=23,daytime=false}`；`modgen chat --dry-run sky 5 150` → `chat="mw hiaeaf sky f bfa"`。
- **UI 按钮点击事件（缺口2 已证实）**：`TriggerEvent.UIButtonClick`（= `UI.Button.NewClick`）在**官方绑定的界面脚本**（UI 编辑器顶栏「脚本」按钮创建的 ScriptDev）里注册后，`OnUIButtonClick(event)` 能收到：`event.uielement = "<uiid>_4"`、`event.CoustomUI/CustomUI/selectuiid = uiid`、`event.eventType/msgStr = "UI.Button.NewClick"`、`event.btnelenemt`（原样拼写）、`event.eventobjid = 玩家 uin`、`event.eventworldid = 0`。`fgui act op=click target={"ref":"<按钮ref>"}` 的 simulateClick 就能触发（不用真鼠标）。注意：MCP `create_component(component_scope="ui")` 建的 ScriptDev 不绑定 UI（打开 UI 不跑）；且 UI 编辑器「脚本」按钮会自动打开 VisualCode 并自动保存模板，**会覆盖 MCP 写入的代码** → 先关 VisualCode（closeBtn）再 `modgen ui-script save --script-id ...`，详见 NOTES ㉗。
- `weather` / `moblock` / `sky` 都会改世界状态：`weather` 改完要改回 1；`moblock on` 后记得 `moblock off`（`mobBackup` 只在同一脚本实例内存里，重进试玩就没了）。

---

> 补充（2027-01-02，v1.11.0）：`Area:GetAllCreaturesInAreaRange({x=..,y=..,z=..},{x=..,y=..,z=..})` 真机可用，返回该闭区间内生物 objid table（之前扫描归档未收录 `Area` 命名空间）；`World:DespawnActor(objid)` 可移除这些生物。`Area` 查询用于测试环境 `spawn_egg` 动作前后差集检测与清理登记。
> 补充（2027-01-02，v1.11.1）：`Actor:IsExist(objid)` 可回读生物是否存活（用于 `env use` 判断是否需要补建声明生物）；`Area:GetAllCreaturesInAreaRange` + `World:DespawnActor` 同时用于 `env end`/`env delete` 清场前的外包盒生物全量清扫与复核（包含未登记的残留生物）。
> 补充（2027-01-02，v1.14.2）：`Actor:ClearActorWithId(objid)` 实测可能返回 true 但生物仍残留，清生物统一用 `World:DespawnActor(objid)`；`Actor:SetPosition(u, x, y, z)` 接受引擎精确坐标（非方块坐标）。
> 补充（2027-01-02，v1.12.0）：`Backpack:AddItem(u, itemid, count)` 可向玩家快捷栏发测试物品（真机 `Backpack:AddItem(u, 13400, 1)` 返回 `1`，快捷栏首格出现嘟嘟鸟蛋并手持），配合屏幕中心右键可触发使用道具，用于测试环境 `use_item` 动作；`ui_click` 走 `fgui act op=click` 的 `InputProcessor:simulateClick`（不需真实鼠标/捕获态）触发 UI 节点点击，真实 GButton 会优先于带聚合文本的父容器被选中。
> 补充（2027-01-02，v1.14.1）：`Backpack:GetItemNum(u, itemid, false)` 真机可读指定物品背包总数；快捷栏查询正确签名为 `Backpack:GetItemNumByBackpackBar(u, BackpackType.Shortcut, itemid)`（漏第三参返回 nil）。`BackpackBeginIndex.Shortcut=1000`（Inventory=0/Equip=8000/ExtBackpack=58000），`BackpackType.Shortcut=1`（Inventory=2/Equip=3/Extend=4）。`Backpack:SetGridItem(u, slot, itemid, count)` 可写快捷栏空槽并返回 `true`；`GetGridItemID(u, slot)` 空槽返回 0；`RemoveGridItem(u, slot, count)` 可清槽。`AddItem` 偶发返回 `ret=1` 但未实际入包，需用 `GetItemNum` 复核数量并在空快捷栏槽用 `SetGridItem` 兜底（`use_item` 已这样实现）。

## 9. 全量 UGC API 沙箱扫描

> 真机只读扫描（`exec_lua(mode=ugc)` 枚举命名空间里的函数/常量/表）。2026-12-29 首扫、2027-01-01 用 `scripts/probe_ugc_surface.py` 在《冰封末日》试玩态复扫，两次计数完全一致。
> 原始归档：`references/ugc_surface_20270101.txt`（完整逐项清单）· `references/ugc_surface_20270101.json`（同内容 JSON，含 ts/url/namespaces）。扫描只读、不写世界、不发聊天。

| 命名空间 | 数量 | 说明 |
|---|---|---|
| _G | 1 | 只有全局表自身（编辑器 global 层才有 `World` 等） |
| Player | 99 | 相机/商店/好友/视图/输入等；已实测 `GetHostUin/GetAimPos/GetRayOriginPos/GetAimDir/OpenUIView/HideUIView` |
| Actor | 91 | 位置/朝向/属性/音效动画/标签等；已实测 `GetPosition/SetPosition/GetFaceYaw/GetFacePitch` |
| World | 86 | 时间/天气/刷怪规则/天空盒/粒子/射线等 |
| Block | 44 | 方块读写/蓝图/开关/特效等；已实测 `PlaceBlock/GetBlockID/IsAirBlock`（`PlaceBlock` 实测 `blockid` 在前） |
| Backpack | 44 | 背包格/物品增删/装备/快捷栏 |
| CustomUI | 68 | 运行期 UI 节点文本/位置/尺寸/颜色/进度条/平滑动画 |
| GameObject | 9 | `CreatePrefab/FindObject/Destroy/FindUIObject` 等 |
| Mini | 52 | 类型与枚举表（`Number/String/Vec3/Mob/Block/...`） |
| ObjType | 21 | 对象类型常量（`Block/Actor/Player/Mob/UI/...`） |
| RoleAttr | 31 | 属性键（`CurHp/MaxHp/Atk/RunSpeed/CurHunger/...`） |
| TriggerEvent | 262 | 全部可监听事件（`PlayerClickBlock/UIButtonClick/FurnaceBegin/FurnaceEnd/...`） |
| KeyCode | 47 | 键位常量（`W/A/S/D/Number0..9/Space/Shift/...`） |
| Item | 46 | 物品/枪械/自定义数据读写 |

扫描时以下命名在 `exec_lua(mode=ugc)` 下为 `nil`（不要臆造）：`Event`、`Scene`、`Camera`、`UI`、`Math`、`Vec3`、`Vec2`。

复现：`python scripts\probe_ugc_surface.py --out references\ugc_surface_YYYYMMDD`（需游戏已注入 mwrc 且处于可执行 `exec_lua` 的状态；只读）。扫描脚本会把每个命名空间的 `函数名/类型` 逐行 + `#COUNT` 写进归档；需要查某个不常见的 API 是否真实存在时先 grep 归档，再写最小 print 脚本实测，别直接假设它可用。
