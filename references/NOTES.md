# modgen 笔记（2026-12-25，v2）

环境：迷你世界 1.61.0 / 开发3.0 / 世界 `modgen_test` (owid <owid>)
链路：mwrc(11455) + miniworld-mcp(11460) → `mwrc/mw.py` CLI / `modgen/modgen.py`
运行：`<mwrc-main>\.venv\Scripts\python.exe modgen\modgen.py <子命令> ...`

## CLI 速查（modgen.py v2）

```
modgen.py state
modgen.py list
modgen.py check    --script F
modgen.py run      --script F --name N [--display-name X] [--expect S ...] [--timeout 20]
                   [--keep-playing] [--new] [--owid N] [--out FILE]
modgen.py heal     --script F --name N [--expect S ...] [--rounds 3]
                   [--fixer "<cmd>"] [--workdir DIR] [--out FILE]
modgen.py delete   --name N | --uiid ID
modgen.py cleanup  --prefix modgen_
```

退出码：run/heal → 0 通过；2 = heal 需要外部修复（看 `request_roundN.json`）；1 失败。

### run 做什么（单次 run 实测 3.4 ~ 4.4 s）

1. `CheckCmpCode` 静态检查（不碰世界）
2. `WorldRuleMgr.isEditorMode` 判状态；不在编辑器就自动回编辑器
3. 按 displayName 找已有组件 → **有则更新**（`component_code action=save check=true` → `create_component(uiid, attach_to_world=true)` 重挂），无则新建（`create_component(run_env=only_run)` + attach）
4. `read_debug_log clear=true` 清缓存
5. fgui 点 `runModel` → 轮询到 isEditorMode=false（最多 30s，8s 没进去会再点一次）
6. 轮询 `read_debug_log(grep=display_name)` 直到：出现 error（立刻停）／expect 全中（再等 0.7s settle）／超时
7. 自动 `ensure_editor` 回编辑器（`--keep-playing` 可跳过）

### 诊断（diagnosis）

| phase | 含义 | 关键字段 |
|---|---|---|
| `syntax` | CheckCmpCode / save check 失败 | message：`[string "CheckCmpCode"]:2: ')' expected near '<eof>'` 或 `脚本返回值不是表` |
| `runtime` | 试玩期 Log Error | line（行号，指脚本代码 1-based）、message（如 `attempt to index local 't' (a nil value)`）、errors[]、hints[] |
| `no_output` | 超时且没有任何该组件日志 | hints 提示检查 OnStart/runEnv/grep tag |
| `expect_missing` | 有输出但 `--expect` 的子串没出现 | missing[]、got[] |
| `not_in_editor` / `ui` / `playtest_not_started` | 界面/状态问题 | message |

### heal（自修循环）

- 不带 `--fixer`：跑一轮失败就退出码 2，并把请求写到 `heal_<name>/request_roundN.json`
  （含 `code` / `diagnosis` / `log_messages` / `errors` / `steps` / `expects`）。
  给 AI 或人看 → 改脚本 → 再跑 heal。
- 带 `--fixer "cmd"`：失败后执行 `cmd "<request.json>" "<out.lua>"`，读 out.lua 当下一轮代码，
  直到通过或 `--rounds` 用完。
  - 内置示例 `demo_fixer.py`：把 diagnosis.line 那一行注释掉（机械式演示）。
  - 每轮快照在 `heal_<name>/roundN.lua`、`roundN.fixed.lua`，最终代码 `final.lua`。

## 关键机制（逆向 + 实测）

1. **script 组件必须 `run_env="only_run"`（OnlyRun=1）**
   - `ComponentRunEnv = { OnlyRun=1, OnlyEdit=2, RunAndEdit=3 }`
   - `CmpIsNeedStart(key, true)`：OnlyRun→true（PreCmpStart/OnStart）；OnlyEdit→试玩里被 RemoveComponent；
     RunAndEdit→false（不启动）。编辑器里反过来 `runEnv ~= OnlyEdit` 才算要启动。
2. **脚本能用的生命周期回调 = OnStart + OnTick**；OnUpdate 只对 19 个原生 WorldRule* 组件注册。
   模板：`openFnArgs = { OnStart = true, OnTick = true }`，实现 `OnStart()` / `OnTick(dt)`。
3. **print / 运行时报错 → read_debug_log（ScriptLog DebugCache）**
   - print 组 `cmp_name="system"`，条目 `level_name="print"`；
   - 报错组 `cmp_name=<displayName>`，条目 `level_name="error"`（level=3），message 形如
     `[(23:32:32.430)][color=#FF0000]Log Error:[/color]  objId:world_1 component:<name>/<uiid> [string "<uiid>"]:10: attempt to index local 't' (a nil value)\nstack traceback:\n`
   - `read_debug_log` 的 `clear:true` → `ScriptLog:ClearRunData()`（每次 run 前清，避免旧错误误判）
   - grep 是纯子串匹配 message（所以 print 里带 displayName 最稳）
4. **CheckCmpCode**（`ComponentsMgr:CheckCmpCode(code)` → ok, res）
   - 语法不行 → ok=false，res=`[string "CheckCmpCode"]:<n>: ...`
   - 语法行但 `return` 的不是表 → ok=false，res=`脚本返回值不是表`
   - **CheckCmpCode 是静态的**（只编译），运行时错误要进试玩才看得到
5. **进/出试玩**
   - 进：fgui `runModel`（编辑器 0/6/2）→ click
   - 出：fgui `m2_EditorBackBtn`（试玩左下角）→ 打开暂停菜单 `InMapSetMain` →
     fgui `m2_btn_editMap`（2/0/39，text=编辑地图）→ 回编辑器；实测有时直接 find/点 `m2_btn_editMap` 就能回
   - 状态最可靠判据：global lua `UGCGetInst("WorldRuleMgr").isEditorMode`（true=编辑器 false=试玩）
   - `fgui act op=click` 走 `InputProcessor:simulateClick`，用节点 ref，不动真鼠标
6. **组件枚举**：global lua `wrm.objects[1].components` 的 key（`^c%d+` 的 uiid）→
   `ComponentsMgr.scriptInfo[uiid]`：`displayName / runEnv / sourceType(101=ScriptDev) / isCanRemove`
7. **卸载组件**（delete / cleanup）：
   `ComponentsMgr:RemoveComponent(uiid)` → `o.components[uiid]=nil` → `wrm:OnSaveEditData()` →
   `delete_asset(kind=resource, uuid=uiid, confirm=true)`（清资源索引，`resource_cleaned/map_cleaned`）
8. **幂等更新（实测）**：按 displayName 撞到已有组件 → `component_code save(check=true)` 写新代码 →
   `create_component(uiid, attach_to_world=true)` 重挂 → 下次试玩**吃到新代码**（v2 输出已验）
9. 其它
   - `create_trigger_component` 要求 `open_editor=true`（触发器资源需要 VisualCode 工程，未验证）
   - `exec_lua mode=global` 需要 config 里 `allow_global_exec:true`（已开，备份 config.json.bak_20261225）
   - 世界目录 `%APPDATA%\miniworddata110\data\w<owid>\`（.uprefab/.script 是加密 zip，别直接改）

## 文件

- `modgen/modgen.py` — v2 CLI（state/list/check/run/heal/delete/cleanup）
- `modgen/hello_template.lua` — 最小可运行模板
- `modgen/hello_v2.lua` — 幂等更新测试用第 2 版
- `modgen/demo_fixme.lua` / `demo_fixme_auto.lua` — 自修 demo（故意埋运行时错误）
- `modgen/demo_fixer.py` — heal 的自动 fixer 示例（注释掉出错行）
- `modgen/heal_<name>/` — heal 的 request / round / final 快照
- `mwrc/mw.py`、`mwrc_inject/mcpq.py`、`fgui_click.py` — 底层/探测小工具

## 触发器 / VisualCode 逆向记录（2026-12-25 晚，实测）

**世界状态**：触发器组件 uiid `s77232693090197083279337`（displayName「世界组件1」），
workspace `c179821377010003`（触发器组 1）；已挂世界（tm.components=20）。

### 打开 / 关闭编辑器

- 打开（重开）：
  ```lua
  GetInst("VisualCodeInterface"):OpenVisualCode({fromId=1, actorType=1003, sourceType=102,
      uiid="s77232693090197083279337", callback=function() end})
  ```
  （参数来自 client.lua 的 OpenVisualCodeIfRequested；create_trigger_component 返回的 actorType=1003 / objType=3 / sourceType=102）
- 关闭并保存：fgui 点 `0/11/6 closeBtn`（之后 tm 会 Close 清空：bValid=false, actorid=0）。
- 重开后 tm 从磁盘 trigger.db 加载（bValid=true）。

### fgui 深快照（关键坑）

- `fgui snapshot` 默认 **max_depth=6** → 0/11 屏只有 310 个节点就"看不到"更深的东西。
  传 `max_depth:14, max_nodes:9000` → 3205 节点完整（0/11/33 对话框内部才看得到）。
- 工具：`%USERPROFILE%\mwrc_inject\tg_snap_deep.py <path前缀>`（深快照+过滤）、
  `tg_act.py <op> <path|name:NAME> [text] [k=v]`（深快照后按 ref 动作）。
- fgui 的按键是**独立 action**：`fgui {action:"key", key:"Return", via:"engine|lua|win_post_message"}`，
  不是 act 的 op（act 传 key 会报 unknown parameter）。

### 数据层（真源）

- `VCBlockMgr`(bm)：`bm:ReadFile(path)` 解密读任意 .db（相对路径 `data/w<owid>/...`）。
  - `.../visualcode/actor/<tid>/workspace/c179821377010003/workspace.db` —— 明文 JSON：`topBlockDB`（画布上所有积木）、`arrange` 等
  - `.../visualcode/actor/<tid>/trigger.db` —— `{triggerBlockDB, triggerReferMap, actorid, owid, uin, createTime, modifyTime}`
  - `.../visualcode/actor/<tid>/actor.db` / `function.db` / `custommsg.db`
  - 上级：`triggers/s772…trigger`（加密 zip：desc.json + <tid>.trigger）、`s772…_translate.db`、`visualcodeInfo.db`、`blockRefs.db`
- `VCTriggerMgr`(tm) 方法（字节码还原签名）：
  - `OnCreateTriggerBlock(self, workspaceId, block, triggerRefer)` → 往 `tm.triggerBlockDB[ws]` 插入一条
    `{id=<新生成 v…>, referId=<workspace 里事件块 id>, type="EVENT", blockType=1, messages={{msg=...}},
      nextStatement="Null", preStatement="Null", output=1038, leftorright=1}`；置 bDirty。**实测可用**
  - `OnArgSetValue(self, workspaceId, blockid, argid, argvalue, value)` → 实测
    `tm:OnArgSetValue(ws, blockId, argId, "文本", "文本")` 写入 `tm.triggerReferMap[ws][blockId][argId].value = 文本`；置 bDirty。
  - `OnEventPlugToTrigger(self, workspaceId, eventBlockId, triggerBlockId, isPlug, referId, parentTriggerId)`（未实调）
  - `Save(self)` → ToTable→Table2Json→UgcFileSystem:SaveFile(GetPath(), json)，实测把 triggerBlockDB+triggerReferMap 写进 trigger.db；
    `SaveAndClose = Save + Close`；`Open` 时 Load。
  - 其他：OnDeleteTriggerBlock(workspaceId, block)、OnDeleteWorkspace(workspaceId)、ConstructTriggerReferCfg、InitFromTable、ToTable
- `VisualCodeInfoManager.m_ActorInfo[tid]`：保存后 `totalBlockCount=2, totalEventCount=1, workSpaces[cid].blockcount=2, eventcount=1`
- `VisualCodeDataManager`(dm)：blockToolList 7 类（事件/条件/动作/取值/控制/变量/自定义），`dm:GetBlockDef(id)`；
  积木 ID：事件 1020001「当游戏创建」、1020007「玩家进入游戏」…；动作 60300001「输出日志」(actionName=Trigger:PrintTag, args: 3114 field_dropdown 日志/聊天…、3115 input_dropdown 文本)、60303011「对玩家显示聊天框」、3010005「发送广播」等（全表 tg_probe28_out.txt 83KB）
- workspace.db 里积木形态（UI 点出来的，含位置/参数）：
  - event: `{ID:1020001, type:"EVENT", blockType:1, name:"EVENT", nextStatement:"Input", preStatement:"Null",
     extraParam:{"1":"当游戏创建1"}, messages:[{msg:"当游戏创建"}], switch:true, x,y, id:"v179821458610004"}`
  - action: `{ID:60300001, type:"ACTION", blockType:2, name:"ACTION", actionName:"Trigger:PrintTag",
     messages:[{msg:"输出%1%2", args:[{paramid:3114,type:"field_dropdown",value:1,enumid:4140001,id:"v…007"},
       {paramid:3115,type:"input_dropdown",checktype:"String",id:"v…008",parentId:"v…006"}]}], id:"v179821462310006"}`

### UI 交互记录（fgui 路径）

- 屏 `0/11` VisualCodeMainViewAutoGen；画布 `0/11/0/3 BlockRootNode`；积木卡 `0/11/0/3/{i}_{j}_v<id>`（GButton）
- 左侧 7 个 tab：`0/11/19/4/{0..6}`；积木面板 `0/11/19/3`（`list_k/1_x_y` 项）；二级分类 `0/11/19/5`
- 点事件 tab `0/11/19/4/0` → `0/11/19/3/1/0` = 当游戏创建 → 画布出现 `0/11/0/3/0`
- 点动作 tab `0/11/19/4/2` → `0/11/19/3/1/0` = 输出日志 → 画布出现 `0/11/0/3/1`
- 点「输出日志」的文本参数 `0/11/0/3/1/4 inputComboBoxIcon` → 弹 `0/11/33 UGCSelectorMainAutoGen`「字符输入」面板：
  - 输入区 `0/11/33/1/2/9/0/1 inputField`（GTextInput, 738,120 375x528）
  - 只有 `0/11/33/1/2/6 btnClose`；无确认按钮（btnSearch/btnClear 均隐藏）
  - `fgui act op=set text=...` → notified=true（text_after 正确），但点 btnClose 后积木参数与 tm 都没写入 → **提交方式未解**
  - fgui action=key Return (via engine) 无效

### 试玩实测（截至本轮）

- 保存（关编辑器）→ 试玩：read_debug_log 出现 1 条 `cmp_name="世界组件1"`、`funcid="raw"`、`script_type="unhandled"`、
  `_raw_keys = [scripttype(string), v179821458610004_1020001(table), name(string)]`、entries=[] —— 运行时**认到了事件块**。
  这条日志在试玩中读不到（6s 后读为 0 条），回到编辑器后才出现。
- 再手调 OnCreateTriggerBlock + OnArgSetValue + tm:Save() 写进 trigger.db 后试玩：日志仍只有上面那条 raw，**没有 "modgen_hello" 文本输出**。
- 待解：动作块(输出日志) 怎么串到事件块上（nextStatement 链？arrange.eventTopBlocks？triggerBlockDB 里再加 blockType=2 的条目？）、
  「输出日志」到底往哪输出（debug log? 触发器调试面板 debugBtn？）、组装完整触发器后试玩验证。

## 下一步

- ② 触发器组件：解「动作块→事件块」串联 + 参数提交 → 试玩看到 输出日志 文本 → 封装 modgen trigger 子命令（生成/挂载/写块/保存/试玩/读结果/删除）
- ③ prefab / `list_editor_catalog` 资源目录探测（建筑、结构）
- ④ 贴图导入（create_asset 没有 image → 最大未知）与发布 UI 探查

## 触发器数据层打通（2026-12-26 凌晨，实测）

**结论：触发器可以 100% 数据层程序化生成**（造块→串链→写值→保存→试玩→日志验证），全程不用点 UI 搭积木。

### 内存模型（真源，比磁盘重要）

- `GetInst("VCWorkSpaceMgr")` —— **大写 S**（`VCWorkspaceMgr` 是 nil！）→ `.MainWorkspace`（简称 mw）。
  - 只在 `OpenVisualCode` 后加载；**关屏后 mw 变空表**（blockDB 也没了）。
  - 字段：`blockDB`（所有块+参数对象，含 metatable=VCBlock）、`topBlockDB`（**只有事件块**，id→块）、
    `arrange{eventTopBlocks={evId}, normalTopBlocks={}, scale, alreadyArrange}`、`blockRootPosX/Y`、`x/y`、`sstype` 等。
  - `wm.curParam.wsPath` = 当前 workspace.db 的相对路径（`data/w<owid>/...`，bm:ReadFile 直接读）。
- **块对象必须是 VCBlock 类实例**（`getmetatable(块).__index` 有 `ToTable/InitFromTable/CopyMember/SetValue...`）。
  裸 table 塞进 blockDB → `SaveMainWorkspace` 报 `VCBlock.lua:487: attempt to call method 'ToTable' (a nil value)`。
- 造块三部曲（实测）：
  ```lua
  local cls = getmetatable(任取一个旧块).__index
  local nb = cls:new(); nb.workspace = mw      -- workspace 必须先设，否则 InitFromTable 报 workspace=nil
  nb:InitFromTable(tbl)                          -- tbl 从 dm:GetBlockDef(id) 拼（见下）
  ```
- `tbl` 组装规则（对比 UI 造出来的块 + def）：
  - 公共：`ID, name(=def.name), type(=def.type), blockType(=def.blockType), Type(=def.Type), LeftRightSign=0,
    switch=true, arrange={}, comments={}, extraParam={}, id=<newId>, x, y, messages=<实例化后的 messages>`
  - EVENT：另加 `eventName=def.eventName, Icon=def.Icon, nextStatement=def.nextStatement("Input"),
    preStatement=def.preStatement("Null"), extraParam={["1"]=def.UISetName}`（UISetName 形如「当游戏创建1」）
  - ACTION：另加 `actionName=def.actionName`
  - 参数（messages[i].args[j]）：`{id=<newId>, parentId=<块id>, type, leftorright=a.leftorright or 1, switch=true,
    messages={}, arrange={}, comments={}, paramid, check[, checktype][, enumid][, valuetype]}`
  - 参数值（**在 InitFromTable 之后**直接写实例字段）：`arg.value = v; arg.valuetype = ?`
    - String → valuetype=1；number → 2；field_dropdown(enum) → 5（value 是**选项序号**，1=第一项，如 4140001→1=日志）
  - InitFromTable 之后：`mw.blockDB[nb.id]=nb`，并把 `nb.messages[1].args` 每个 arg 也 `mw.blockDB[arg.id]=arg`。
- 串联（实测）：`ev.nextBlock = a1; a1.nextBlock = a2; ...`（纯 nextBlock 单链）。
  `mw.topBlockDB` 只放事件块；`mw.arrange.eventTopBlocks={evId}; alreadyArrange=true`。
  不需要 preBlock、不需要改 tm；trigger.db 的 triggerReferMap 留空也行（tm:OnArgSetValue 写的不算数！真正生效的是
  workspace 里 arg 对象的 value/valuetype）。
- 保存：`wm:SaveMainWorkspace()`（内部 ToTable→SaveWorkspace→bm 加密写盘；返回 true）。
  验证：`bm:ReadFile(wm.curParam.wsPath)` 搜 marker。另 `wm:MainWorkspaceGenCode()` **直接返回生成的 Lua 代码字符串**
  （能看到每个 `Trigger:PrintTag(1, [=[...]=])` 是否都在，是快速自检利器）。
- **编译缓存坑**：改完 mw→save→close→第一次试玩可能跑的是旧代码（实测 a2 第一次没跑，日志只 1 条）。
  解法：`OpenVisualCode` 重开一次 → `SaveMainWorkspace()` → 点 `0/11/6 closeBtn` → 再试玩即可（之后都稳定 2 条）。
- 读日志：trigger 的输出在 `read_debug_log` 里 `script_type="trigger"` 组，`entries[]` 是数组
  （多条动作的输出都在同一 funcid 组的 entries 里）；**要回编辑器后**才读得到（试玩中读 0 条）。
  entry 的 `message` 是模板「输出%1%2」，**实际文本在 `param`**（如 [1,"modgen_hello"]）。
- 事件块登记（tm）：`tm.triggerBlockDB[ws]` 那条是 UI 建事件块时 `tm:OnCreateTriggerBlock(ws, block, nil)` 塞的；
  运行时**没它也能跑**（本轮重建事件块换了 id、没动 tm，试玩照常输出）。trigger.db 只管编辑器展示。

### 实测通过的两条链

1. `1020001 当游戏创建` → `60300001 输出日志`（3114 下拉=1 日志；3115 String="modgen_hello"）
   → 试玩日志 entries: `message=输出%1%2, param=[1,"modgen_hello"]` ✓
2. 同事件 → print1 → `nextBlock` → **新造的** print2（def 60300001 → cls:new→InitFromTable，值为 "second_shot"）
   → 日志 entries 两条：`[1,"modgen_hello"]`、`[1,"second_shot"]` ✓（MainWorkspaceGenCode 也验过两行都在）

### 本轮用的探测脚本（mwrc_inject/）

`tg_dumpmem.lua`（看 mw 加载状态）、`tg_chain.lua`（内存串链）、`tg_setarg.lua`（写 arg value）、
`tg_addblock2.lua`（def→InitFromTable 造块+串链）、`tg_gencode.lua`（生成代码自检）、
`tg_switch_test.lua`/`tg_switch_restore.lua`、`tg_cleanup_junk.lua`、`tg_probe37..55*.lua`。

### modgen.py trigger 子命令（已封装，实测 exit 0）

```
python modgen.py trigger --spec specs/example_two_prints.json [--uiid s... | --name 世界组件1] [--expect 子串] [--wait 3] [--skip-playtest] [--out result.json]
```

- spec JSON：`{"event": {"id": 1020001, "args": {"paramid": 值}}, "actions": [{"id": 60300001, "args": {"3114": 1, "3115": "文本"}}], "expect": ["文本"]}`
  - `args` 的 key 是**参数 paramid**（从 `dm:GetBlockDef(id).messages[1].args[j].paramid` 看），value 原样赋给 arg.value。
  - 值类型：string → valuetype 1；number → 2（若 def 自带 valuetype 如枚举 5 则沿用）。
- 流程（cmd_trigger）：关旧界面 → OpenVisualCode → **清空并重建全部块**（blockDB/topBlockDB/arrange）→ SaveMainWorkspace
  → 关 → 重开 → `mw.modifyTime=os.time()` 再保存 → 关（冲刷编译缓存）→ 清日志 → 点 runModel → 等 isEditorMode=false
  → sleep wait → ensure_editor → read_debug_log → 用 `entry_text`（message+param）匹配 expect。
- 返回 JSON：`ok / uiid / build（event=… actions=… fileLen=… hasEventId=…）/ entered_playtest / log_count / log_texts / expects_missing / steps`。
  退出码：0=ok，1=失败。
- 实测：`build: OK event=v179822108752001 actions=v179822108752002,v179822108752005 fileLen=2211`，log_texts 两条命中。
- 注意：重建后事件块 id 是新的（tm.triggerBlockDB 里旧 referId 不动也照跑）；`main` 里的 `modifyTime` 只是为了强制写一次不同内容。

## ③ 蓝图 / prefab / 资源目录探测（2026-12-26 凌晨）

### 新子命令（modgen.py）

```
modgen.py blueprint list [--filter 亭]           # list_blueprints → name/key/dim/type/dim_loaded
modgen.py blueprint place --name 狗屋 --x 8 --y 80 --z 8 [--rotate N] [--mirror] [--replace-all] [--type official]
modgen.py prefab [--action list|tree --uuid U] [--owid N]
modgen.py shot                                    # fgui shot（inline=false）→ 返回 1280x720 PNG 路径
```

- `blueprint place` 内部自动轮询：**第一次调用通常 pending=true / placed=false**（该蓝图维度是占位符 dim 1×1×1，
  这次调用的副作用是触发加载），加载后 dim 变真实尺寸（dim_loaded=true）→ **再调一次 → placed=true**。
  CLI 里最多重试 12 次 × 1.5s。返回 `{ok, placed, tries[], name, key, dim, position}`。
- 实测：`狗屋` dim 6×6×6 at (8,80,8) → placed；`银白路灯` dim 4×8×4 at (8,88,8) → 第 1 次 pending、第 2 次 placed ✓

### 官方蓝图目录（list_blueprints）

- 共 **106 个官方蓝图**（全部是 `blueprint_type=official`，key 形如 `bp6666_1683791921_0_`），
  分类：中式（楼/塔/亭/围墙/拱桥/长廊/门楼/院落…）、水墨（山体/亭/廊/桥/楼/阁/墙…）、
  欧式（别墅/教堂/殿堂/高塔/大门/围墙）、现代/童话（咖啡厅/灯塔/甜品店/科技大楼/信号塔/太空基地门…）、
  花坛喷泉路灯等功能件、以及「滑动机械」「螺旋机械」。
- 全量名单快照：`%USERPROFILE%\mwrc_inject\pb2\blueprints_all.json`（含 uuid/index/key/name/dim）。
- 其它类型 `custom` / `varlib` / `res` 目前都是 0 条（没有自定义蓝图库）。
- ⚠ 这个世界的区域文件只有 `data/w<owid>/m0/x-1z-1.r … x0z1.r` 5 个（小地图）；
  (300,70,300) 的放置调用照样返回 placed=true，但**可能越界没落盘** → 建议用界内坐标（0 附近）。
- dim 占位符 `{1,1,1}` + `dim_placeholder:true` = 还没加载真实尺寸；加载一次后变真实 dim 并保留（同会话内）。

### 验证手段的坑（记下来别再踩）

- **global exec_lua 里没有 `Block` 全局**（nil）；`World:GetBlockId(x,y,z)` 在 global 上下文调用**没有返回值**（不是报错）。
- **脚本组件（试玩）上下文里 `Block` 表存在**（44 个方法）：
  `GetBlockID / IsAirBlock / IsSolidBlock / GetBlockData / GetBlockDefName / GetBlockDir / GetBlockSwitchStatus /
   PlaceBlock / SetBlockAll / DestroyBlock / ReplaceBlock / PlaceBluePrint / LoadObsBluePrint / UnloadObsBluePrint /
   CreateObsBluePrint / SaveBluePrintRegionData / GetBluePrintBlockInfo / BluePrintSaveAsNewId / ReplaceBluePrint …`
  —— 这就是后面程序化造地形/放建筑的 API 基础。
  但实测：`Block:GetBlockID` 恒返回 **4095**（`GetBlockDefName(4095)` 返回调侃串「游戏版本过低」= 哨兵值），
  `Block:IsAirBlock` 恒 **false**（连 (300,70,300) 也是 false）→ **这俩 API 在 1.61 上不能拿来判空/验证**。
  `Block:GetBlockData(8,80,8)=0`、`IsSolidBlock=true`（同样全场一致，没区分度）。
- 所以「蓝图到底有没有落到世界里」目前**没有程序化硬证据**（响应 placed=true + 放置时存档 a0_1.a 有增长，
  但区域文件尺寸没变）。留待后续用「进试玩走到坐标看画面」或 `World:GetRayBlock` 再确认。
- `World` 表在 global 上下文有 461 个方法（GetBlockId/GetBlock/GetPlayerPosition/GetRayBlock/GetHostWorldId/
  GetBiomeDef/GetChunk/AddChunk/… 以及 `World[".get"] / World[".set"]` 沙箱内部表），但多数调用没返回值。
  `World:GetPlayerPosition()` 在编辑器里返回 nil（正常，编辑器没有玩家）。
- `WorldRuleMgr` 简单字段只有 6 个：autoSaveTime / isEditorMode / isSafeMode / isSaveRunData /
  isSkipMapCityConfig / resourceType —— **没有地图尺寸字段**。
- `fgui {action:"shot", inline:false}` → 返回 `{path, width:1280, height:720, via:"snapshot_with_ui"}`，
  图为 PNG，落在 `%APPDATA%\miniworddata110\data\http\fgui_<ts>_<n>.png`，可以直接 Read 看编辑器画面。
  `modgen.py shot` 已封装。
- `status` 工具需要 `detail` 参数（不传报 INVALID_PARAMS: detail required）。

### prefab 库（与蓝图是两套东西）

- `list_prefabs {owid}` → 世界 prefab 库 `data/w<owid>/scenetree/prefab`：modgen_test 里只有 1 个
  `modgen_demo`（uuid `r7_7723223649222384551_9328`，nodecount 1，classType 0，source project）。
- prefab 相关工具：`create_prefab`（source=empty|template|block|item|object|official|preset —— 从空/模板/
  方块/道具/物体/官方拷贝/preset 新建 prefab）、`prefab_node` action=add|update|list|get、
  `get_prefab_tree {uuid}`（正常序列化整棵树 JSON）、`get_prefab_dependencies {uuid}`、
  `prefab_session` action=open|save|close|refresh|sync|open_editor。
- 本轮只做了只读探测（list_prefabs / list_blueprints / place_blueprint），**没动 prefab 创建**——
  所以 prefab 创建链路 = 未验证。

### 本轮探测脚本（mwrc_inject/）

`pb1.py`~`pb18_place.json`：蓝图/资源探测全过程；`modgen/probe_block.lua`：试玩读方块探针（已随组件删除）。
探针组件 `modgen_probe_block` 已用 `modgen.py delete --name modgen_probe_block` 清掉，世界只剩触发器组件。

## ④ 贴图导入 / 发布 UI（2026-12-26 凌晨，刚开始，未完成）

已探到的（只读）：

- `create_asset` 的 kind 只有 **skybox | filter | emitter | material | effect** —— **没有贴图/图片类**。
  official_catalog 里 123 个工具**没有** create_texture / create_image / upload_image 之类。
- 相关资源类工具：`list_resources`（世界资源列表）、`get_resource_info`、`delete_resource_asset`、
  `accept_resources_by_prefix`、`list_map_resources`、`list_ui_images`（UI 图片目录）、`preset action=asset`、
  `create_asset_from_preset`、`list_prefabs`… `create_asset_from_preset` 可能能造非 prefab 资源（未试）。
- `list_resources {owid}` → modgen_test 世界共 **211 条**资源，条目字段：uuid / name / assetType（PREFAB、TRIGGER…）/
  resType（16、21、60…）/ assetTypeId / firstClassify(Int) + firstClassifyString（实体、世界组件…）/
  secondClassifyString / fileName / aliasIds / sourceIds / sources（ResourceDataMgr,UGCMapResource）/
  resourceStatus / isOwner …。可作「这个世界里现在有什么资源」的总账。
- 待做：贴图到底怎么进资源库（试 `preset list` / 编辑器 UI 的导入资源入口 / 直接写 world 目录的 custompic|ugcres + 索引）、
  发布 UI 探查（编辑器菜单里 发布/上传 入口 + 需要的字段）。
- 注意：本轮 probe 时在 (8,80,8) 放了 狗屋、(8,88,8) 放了 银白路灯（若真落地）→ 之后可考虑清掉或不管（测试世界）。

### ④-A 贴图导入——**已打通**（2026-12-26 02:40，实测成功）

**一句话：官方 MCP 没有贴图 API；唯一能走通的是「预制体编辑器 UI → 材质 → 自定义 → 新建 → 原生文件框 → 128/256 PNG → 命名 → 上传成功」。**

实测步骤（世界 modgen_test，prefab `r0_7723310789813853095_9345`「自定义方块」）：
1. 资源库 → 新增(`2/0/1/5`) → 创建资源(`4/5/5/0`) → 创建预制资源模板窗 `4/5 ResourceItemListWindowAutoGen`
   （`8/m2_itemList`，item 0 = 自定义方块；`10 m2_confirmBtn` 确认=4/5/10；模板项 ref 会 STALE_REF，用 `fgui find text=` 现查）。
   确认后 → 新建 prefab（classType 5, opened_in_ui=true）+ 自动打开**预制体编辑器**。
2. 预制体编辑器属于 **FGUI_STRATA_PERMANENT** 的 `3/1 ComponentParamAutoGen`（不是 BACKGROUND！）：
   - `3/1/5/3 level1`（5/3/9 content → 5/3/9/0 com_Model → 5/3/9/0/10 param_Model_model「立方体(1贴图)」、5/3/9/0/11 param_Model_materialGroup）
   - 材质行可点按钮 `3/1/5/3/9/0/11/9/7`（GButton n14）→ 打开 `5/4 level2`（材质1）
3. level2：`3/1/5/4/3/0/3 param_Model_materialGroup`（显示「默认材质」）→ 点 `3/1/5/4/3/0/3/4`(iconBtn) →
   打开 **`3/2 UGCSelectorMainAutoGen`「方块材质」选择器**（3/2/1/2 main）。
4. 选择器右侧分类 `3/2/1/2/11 typeList`：全部/地形/自然/建材/装饰/**自定义**(index 5, path 3/2/1/2/11/5)。
   点「自定义」→ itemList `3/2/1/2/9/0/1` 里出现「**新建**」格子（`3/2/1/2/9/0/1/0`）。
5. 点「新建」→ **弹 Windows 原生「打开」文件框**（#32770，属于 minigameapp，主窗标题变「打开」）。
   ⚠ 原生模态框会把游戏主线程卡住 → MCP `fgui` 调用 10s 超时（TIMEOUT），随后 `CLIENT_DISCONNECTED: No game client connected`；
   对话框关闭后 ~4s 桥接自动恢复（不用重启）。
   → 用 **`%USERPROFILE%\mwrc_inject\pb79_dialog.ps1 -Mode fill -Text <png路径>`** 驱动：EnumWindows 找 pid 的 #32770 →
   EnumChildWindows 找 `Edit`(文件名框) 与 `Button 打开(&O)` → `WM_SETTEXT` + `BM_CLICK`（不抢鼠标键盘）。
   `-Mode dump` 可打印对话框控件树（pb79_dump.txt）。
6. **格式校验**：只接受 **128×128 或 256×256** 的贴图。否则弹 `4/5 ResourceCommonBoxAutoGen`：
   「上传失败,该文件格式不符合上传规则 请上传尺寸为128*128或256*256的贴图」，确认按钮 `4/5/1/9`。
7. 合规 → 弹「导入图片」命名框（默认名「图片1」，可不动）→ 点 `text=确认` → toast「上传成功」→
   自定义分类出现 tile「**图片1_1 审核中**」（tile 子节点 `picstatus_txt='审核中'`，`btnGear` 是管理入口）。
8. 点该 tile → **材质立刻应用到材质1**（3D 预览方块变贴图）。
   `get_prefab_tree` 回读：Model.materialGroup[0].value.material 从内置 `mat_79000203` → **`8_s_598885879341424641`**（__type__ Material）。
   审核中也能在编辑器里用。
9. `prefab_session {"action":"save","uuid":"..."}` → saved（last_saved_at 更新；bytes 5038）。

**落盘线索**（上传时观察到的文件变化）：
- `%APPDATA%\miniworddata110\sandbox\asset\upload\<sha256>`（3 个文件）
- `data\w<owid>\resourceList.data` (+ .old)、`string\39_0.t` / `39_1.t`
- `asset_cache\CloudAssets\a8\3008...`
- prefab 缩略图 `ugc\scene\prefabs\block\<uuid>.png_`；prefab 本体 `…\<uuid>.uprefab` 是**加密 zip**（读不了）
- 世界 `mods\…\behavior|resource` 包与用户 modpkg 的 manifest/behavior json **都是加密的**（读不了也写不了）→ 直接写文件不可行

**不可行/未走通的路**（省得再试）：
- 官方 MCP 118 工具：无 create_texture/upload_image；`create_asset` kind 只有 skybox|filter|emitter|material|effect。
- `UgcAssetMgr:ImportTexture(path)`（userdata metatable 上有 ImportTexture/UploadTexture/SavePrefabIcon 等）返回 `true 0 0`，
  但不产生任何文件 / 不进资源库 → 空壳，别用。
- 全局 `CustomPicMgr`（userdata）只有 SetTextureFromPath/GenCustomThumbnail 等加载类函数，不是导入。
- `GetUGCResourceDataMgrInst()` 返回的 ResourceDataMgr 是 Lua table（字段 uninst/datas/type 等），没细挖。

**MCP 创建的 block prefab 结构（供程序化改材质参考）**：
- `create_prefab {"source":"block","block_kind":"basic","name":"...","owid":<owid>,"save":true,"validate":true}` →
  uuid 形如 `r0_7723309230740724647_9340`，classType 5，1 节点 3 组件：
  - `BlockEdit`（57 props：name/hardness/lightsrc…）
  - `Model`：`model = newModel_11000122`；`materialGroup` = Array(itemtype 28) of CustomData{alpha, matTemplate, pureColor, material:"mat_79000203", color}
  - `ItemEdit`（33 props：`icon`/`qualityIcon` 是 `Picture` 类型，空字符串）
- 「自定义方块」模板 prefab（r0_7723310789813853095_9345）与 MCP 建的基本一致。

**自动化提示**：整个贴图导入 = fgui 点击序列 + 1 次 Win32 文件框填路径。**点「新建」那一次 MCP 调用必然超时**（10s），
要按「发 click → 等 2s → pb79 fill → 等 4~5s → 继续 fgui」的节奏来。游戏主窗标题可从「迷你世界」变「打开」再变回来，可作判断。

### ④-B 发布 UI 探查——**地图发布表单已摸清**（2026-12-26 凌晨，未提交）

**入口链路（大厅层 FGUI_STRATA_OUTMAP）**：
1. 大厅 `1/0 NewArchiveLobbyMainAutoGen` → 「发布作品」`1/0/14 m2_uploadBtn`（guarded，confirm=true）
2. → `1/0 CreationCenterMainAutoGen` 创作中心（左栏 tablist `1/0/6`：创作服务/数据中心/地图发布/模组发布/资源包发布）
   作品列表 `5/2 CreationCenterWorksV2AutoGen`：tab `5/2/1 m2_tabList`（本地地图/游戏作品/地图作品）、`5/2/5 m2_mapList`。
   本地地图卡片 `1/0/5/2/5/0` = modgen_test（owid <owid>）。卡片内：`.../0/12/0` GButton button1 **'发布'**（guarded）、
   `.../0/11 btn_edit` 调试、`.../0/10 ctrl_group`。
3. 点卡片发布 → **`1/1 ReleaseMapFirstTimeAutoGen`「选择发布类型」**：
   `1/1/7 btn_game` 发布为游戏（联机大厅）；**`1/1/13 btn_archive` 发布为地图（沙盒工坊）**；`1/1/15 btn_close`。
4. 地图含「重置和不可破坏的逻辑」时点 btn_archive → 弹 MessageBox（dialog stratum `4/2`）：
   「检测到您的地图使用了重置和不可破坏的逻辑，建议您以游戏方式发布。」→ 右按钮 **`4/2/7 MessageBoxFrameRightBtn`「仍发布地图」**（confirm=true）。
5. → **`1/1 ReleaseMapMainAutoGen`「地图发布」表单**（27 子节点）。

**表单控件表**：

| 字段 | path | 备注 |
|---|---|---|
| 地图名称 | `1/1/4/0/2` GTextInput input_mapname | 默认=地图名 modgen_test |
| 地图类型 | `1/1/4/1/1` GButton combox_maptype（显示 创造模式）| 点开 → `1/1/24 comboComp` → `1/1/24/1` GList 3 项：`1/1/24/1/0` 玩法模式、`1/1/24/1/1` 冒险模式、`1/1/24/1/2` 创造模式（点 GButton 选中）|
| 地图标签 | `1/1/4/2/1` btn_addmaptag「添加标签」 | → 弹 `1/2 ShareMapSelectTagAutoGen`「添加标签(0/7)」 |
| 地图介绍 | `1/1/4/4/2` GRichTextField preview_mapdesc（显示）；`1/1/4/4/4` GGraph input_mapDescTouchObj（点击区）；`1/1/4/4/3` textlimit `0/1000` | 点击区 → 弹 `1/2 DescHtml5EditorAutoGen`「编辑描述」（`1/2/6` GWebView t_webView 1002x520）→ **本机一直空白**（webview 没加载）；`fgui act set` 改 preview 文本只改显示，textlimit 不变 0/1000 → **描述暂不可用**（可能非必填）|
| 封面 | `1/1/3` compSetPics：`3/5 btn_changePic`（38x38 角标）、`3/3/0` 封面图、`3/3/1` 添加截图0/9 | 点 `1/1/3/5` → **原生「打开」文件框** → pb79 填 1280x640 png → 立刻替换封面（缩略图右上出现删除叉）。界面提示：*封面和截图尺寸1280x640，加载页尺寸1280x720 |
| 添加截图 | `1/1/3/3/1` GButton「添加截图0/9」 | 未点（预计同原生文件框）|
| 协议勾选 | `1/1/8 btn_agree` | 默认已勾（绿色勾）|
| 发布 | `1/1/12 btn_release`「发布」 | guarded 需 confirm；**没点**（真实外发+审核）|
| 关闭 | `1/1/18 btn_close` | 点了→直接回创作中心，无确认弹窗 |
| 隐藏（首次）| `4/3` 参与赛事 maprace、`4/5` 地图话题 maptopic、`4/6` 更新设置 mapforce、`4/7` 价格 mapprice、`19` 发布官方模板、`20` 发布整合包、`21` btn_modpackTest | 二次发布/有资格才出现 |

**标签弹窗 `1/2 ShareMapSelectTagAutoGen`**：
- 标题 `m2_title` 格式「添加标签(n/7)」（**最多 7 个**）；`1/2/5` m2_selectedList = 已选列表
- 自定义：`1/2/5/0` GButton text='自定义' → 显示 `1/2/6 m2_input`（默认 hidden；`6/1` GTextInput edit + `6/2 addBtn 添加`）
- 标签池 `1/2/7 m2_tagPoolList`：分组 `7/0` 玩法、`7/1` IP题材、`7/2` 风格、`7/3` 知识；每组 `list`（如 `7/0/2`）一行一个 GComponent(text=标签名)；
  **行内 `GGraph intemTouchObj`（path 末 /3）才是接收点击的节点**；GComponent 本身点不动
- 实测：fgui find text=树屋 → `1/2/7/0/2/1/5` → 点 `1/2/7/0/2/1/5/3` → 标题变「添加标签(1/7)」→ 点 `1/2/4 m2_sureBtn` 确定 → 表单出现「树屋」按钮
- 关闭 `1/2/1/3` m2_btn_close

**本轮实测（未提交）**：名称 modgen_test、标签=树屋、封面=cover_test_1280x640.png（pb121_mkcover.py 从截图裁）、描述 set 无效、点关闭回创作中心。**没点发布**。

**坑**：
- 点 `1/1/3/5 btn_changePic` 弹原生「打开」框 → MCP 超时 + CLIENT_DISCONNECTED；关框后 ~4–9s 恢复，继续 pb30/pb_tree 即可。
- 标签项 GComponent 直接点没反应 → 必须点内部 `intemTouchObj`。
- 「地图介绍」= GWebView HTML5 编辑器，本机空白。待解：webview JS 桥 or 非必填。
- 发布按钮 `1/1/12` 是 guarded action（'发布'），要 confirm=true；且是真外发，**用户拍板前不点**。

**待探查（未走）**：`ModPackageMgrMainFrameAutoGen` 模组发布（`0/5 project_btn`、`0/9 my_create_mod_btn`、`0/12 publishBtn`）、左栏「模组发布」「资源包发布」两个 tab。

## ⑤ minidive3.0mcp 原生桥接接入（2026-12-26 下午，实测）

**minidive3.0mcp**：`<minidive 目录>`
（venv 已重建 = Py3.13；44 个 MCP 工具；stdio；原生注入、不走 LoadLibrary，和 mwrc 是两条独立通道）
接入方式：**不动旧的 mwrc 链路**，新增一条并行通道 `modgen/minidive_link.py` + `modgen.py world ...` 子命令组。

### 用法（用 mwrc-main 的 venv python 跑）

```
python modgen\modgen.py world info                       # 玩家坐标 + world_token + 世界信息
python modgen\modgen.py world get 212 73 800             # 读一格（可多组 x y z）
python modgen\modgen.py world box 210 71 798 214 75 802  # 扫区域直方图（≤ --max 4096 格）
python modgen\modgen.py world set 212 74 800 104         # 放一格（自动 journal，返回 op）
python modgen\modgen.py world fill 212 74 800 213 74 801 104 [--replace] [--dry-run]
python modgen\modgen.py world restore --op OP            # 还原
```

**world 通道不依赖 mwrc(11455)/miniworld-mcp(11460)**，只要 minidive keeper 已 attach 到游戏进程就能用。
（本机 11455/11460 目前没在监听 → 旧的 state/run/trigger 等命令要先把 mwrc 起起来才能用）

### 实测（modgen_test，owid <owid>，player (212,72,800)，world_token af1c2810…c4a2）

- `world info`：player=[212,72,800]，world_info=`OWID=<owid> map=0 mode=god:true creative:false...`
- `world box 210 71 798 214 75 802`（5×5×5=125 格）：air 107 / 224 小草 11 / 100 泥土 6 / 150069 ×1
- 写入闭环（`tools\minidive_write_test.py` 与 `modgen.py world set` 都验过）：
  读 (212,73,800)=0 → `apply_block_batch` 写 104 岩石 → 读回 104 → `restore_block_batch` → 读回 0；
  journal 状态 `verified` → `restored`（文件 `<minidive>\runtime\operations\<op_id>.json`）
- `world fill` 4 格 → verified 4 → restore ok
- 另外做过一次 --keep 视觉检查（`shot_wtest_kept.png`，当时游戏开着暂停菜单没看到方块；状态读回 104 是硬证据）

### 边界 / 坑

- **get_block_states 只对已加载区块有效**：未加载区块返回 `id=4095`（哨兵）。
  实测玩家在 (212,72,800) 时读 (8,80,8) 的狗屋蓝图区 → 343/343 全是 4095 → **站远处无法验证**之前 `blueprint place` 是否落盘。
  要验证得玩家走近（加载区块），或用 minidive 的 exec_lua 把玩家挪过去。
- `apply_block_batch` 只保「基础形状」方块（`PRIMITIVE_TYPES` 里的 Type 且 `GravityEffect` 为空/0）；实体/容器/重力方块会被拒。
- operation_id 规则 `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`；同一 op_id 还原后不能复用，要换新的。
- world_token 绑定 游戏 pid + create_time + CurWorld 指针 + owid + map；换图/重启会变（当前 `af1c2810525ec143a74c38f8aa8ea84067cfd46ec2866719d7565e8a0164c4a2`）。
- `get_player_pos` 返回**纯文本**「玩家坐标: (212, 72, 800)」（不是 JSON），`minidive_link.py` 里已用正则解析。
- 同一游戏进程同一时间只允许一个 bridge 客户端（`runtime/bridge.lock`）；每次 CLI 调用是短命 server 进程，跑完即释放。
  若同时开着 Codex 等 MCP 客户端会话可能冲突。

### 目录 / 语义 / 图标工具（试玩结论）

- 工具：`tools\minidive_mcp_call.py list|schema|call <tool> '<json>' [--save-images DIR] [--out FILE]`
- `search_block_catalog keyword=石头` → 2 条（804 奇怪石头 / 390031 水墨白石头围栏）—— 目录按名称模糊查；基础石头是 104 岩石。
- `get_block_spec 104`：`engine_metadata` 全量（Type=basic / GravityEffect / Directionable …）+ 几何证据状态。
- `get_native_block_semantics 749`（铜薄板 slab）：state "5" → thickness_quarters=3 / attachment=bottom / nominal_y_extent=[0,0.75] / slab_contact。
- `resolve_native_block_color #fce0e3` → id=681 data=10（concrete 家族，lua_batch_eligible）。
- `resolve_native_block_state` 的 intent 必须恰好匹配一个基础状态（乱传 `axis_side` 会报 `Need exactly one nominal foundation state`）。
- `get_visual_semantic_coverage`：provider_icons 3568 / definitions 3577 / mcp_catalog_ids 3450；
  `get_native_semantic_coverage`：catalog_ids 3449、state_pairs 18683、primitive_batch_ids 1431、decorative_add_only_ids 80。
- `get_block_icons queries=[104,749,1623,224]` → 4 张 PNG（64/64/128/64）落盘到 `tools\icons\`；
  童话沙发 1623 的 `image_content_index=6`（对应 content 第 6 项）。单图标 64×64 起、包里的是 128×128。
- 注意 `get_block_icon` 返回的图片是 **ID 级**图标，不区分 data 态，也不代表可写/朝向。

### 本轮新增文件

- `modgen/minidive_link.py` — minidive MCP stdio 连接层（`open_minidive()` / `MiniDive.read/apply/restore/player_pos/status`）
- `tools/minidive_mcp_call.py` — 通用 CLI：list / schema / call（支持 --save-images / --out）
- `tools/minidive_write_test.py` — 写入闭环验收脚本（--keep 可保留现场）
- `tools/minidive_schemas.txt`、`tools/icons\`、`tools/minidive_write_test_report.json`

## ⑥ 瞬移验证：blueprint place 到底落没落盘（2026-12-26 下午，实测）

新工具 `tools\minidive_lua.py --code "..."`（可多条 `--code`，同一 attach 会话顺序执行）：走原生桥接直接 exec_lua，不写 bridge.lock → 是「MCP 里没有的能力」的逃生口。

### 瞬移 API（实测）
- `_G.CurMainPlayer:setPosition(x*100, y*100, z*100)`（cm，1 格 = 100）
- `_G.CurMainPlayer:getPosition(0,0,0)` → cm 字符串
- 当前 `UGCGetInst('WorldRuleMgr').isEditorMode` = **true**（现在在编辑器里，不是试玩）；编辑器里 get_player_pos 也有值。

### 结论：凌晨 `blueprint place` 的 placed=true **没有落盘**
- 把玩家瞬移到 (11,90,12)（cm 1100,9000,1200）→ 区块加载，读出来不再是 4095：
  - `world box 8 79 8 14 96 14`（882 格）→ **全 air**
  - `world box 0 68 0 20 100 20`（14553 格）→ **全 air**
  - 锚点 (8,80,8) / (8,88,8) 读 0/0
  - 该处地面在 y≈63 以下（(10,*,10) 柱：104 岩石 / 3 / 1 / 101 等 63 格非空气）
- 瞬移把玩家挪回来 (21169,7279,80131) 后，原位置 (212,72,800) 仍是 224 小草 ✓；(8,80,8) 又变回 4095（区块卸载了）。
- 瞬移时 `m0\*.r` / `*.chu` 被重写（13:28）→ 瞬移会触发区块加载/保存。
- 解读：要么 place_blueprint 只是编辑器内存里的「假落盘」，要么那次会话的改动被 13:03 的重启丢了 —— 无法回溯区分。
  → **以后判定蓝图/放置是否成功，以 `world box` 读数为准，不能信 placed=true。**
- 备注：编辑器里站在 212,800 区域，m0 下只有原点附近 5 个 .r 文件；瞬移后仍只有这 5 个（说明 212,800 那片是模板基础地形，未修改就不单独存文件）。

## ⑦ 复测：mwrc 重启后，`blueprint place` 是真落盘的（2026-12-26 13:32~13:34）

### 重启 mwrc 踩的坑（已修）
- `mwrc\start.ps1` 用 `Start-Process -WindowStyle Hidden -RedirectStandardOutput/Error` 起服务端 → 崩：
  `prompt_toolkit.output.win32.NoConsoleScreenBufferError: No Windows console found`。
  原因：stdout 被重定向但 stdin 还是控制台 → `Console.run()` 里 `sys.stdin.isatty()` 为 true → 去建 PromptSession。
- 修复：**stdin 也重定向到空文件**（`-RedirectStandardInput $env:TEMP\mwrc_stdin_empty.txt`）→ isatty=false →
  走 `stdin is not a terminal; console commands are disabled` 分支，服务端常驻。已改 `mwrc/start.ps1`（保持 UTF-8 BOM）。
- 起服务端后 `mw.ps1 ping` 报 No game client connected → `%USERPROFILE%\mwrc_inject\InjectorAPC.exe 5336 MwrcLoader_mm.dll --alert`
  → 日志 `payload ok` → ping 返回 `{"pong":"ok"}`。**和 minidive 共存正常**（minidive 是 lua_getfield detour，mwrc 是 lua_pcall IAT hook + 一次性 payload）。
- 当前：mwrc server pid 10148（11455/11460 在线）；`state` → editor=true，组件只有「世界组件1」(trigger)。
  11460 在线时 `world` 通道照旧可用（两条路同时通）。

### 复测结果
1. `modgen.py blueprint place --name 狗屋 --x 8 --y 80 --z 8` → 一次就 `placed=true`（dim 6×6×6），结果存 `tools\bp_place_retest.json`。
2. 瞬移玩家到 (11,90,12) → `world box 8 79 8 14 96 14`（882 格）：
   **non_air 84**（之前是 0）→ 671/5 ×24、667/13 ×20、671/3 ×16、672/0 ×14、667/0 ×10。
3. 瞬移走（卸载区块）→ 再瞬移回来 → 重读：**还是 84 格**（区块卸载重载后仍在，说明至少本会话内已写进 region）。
4. 截图 `tools\shot_doghouse.png`：玩家视角在 (10,90,12) 附近、视角朝上/水中，只拍到一个大绿方块，没拍到狗屋全景（视角问题，非证据）。
5. 玩家已瞬移回原位 (21169,7279,80131)，确认坐标一致。

### 结论
- **`place_blueprint` 在 mwrc/11460 在线时是真的落盘**；凌晨那次 placed=true 却没落盘，最可能是那次会话没存盘/被 13:03 的重启丢了（无法回溯确认）。
- 以后判定放置：`blueprint place` 完 → 瞬移玩家（`CurMainPlayer:setPosition`）到附近 → `world box` 读数为准。
- 狗屋 (8,80,8) 现在还留在世界里（84 格）；银白路灯 (8,88,8) 之前没落盘，这次没重放。

## ⑧ 贴图导入封装 teximport.py —— 端到端实测通过（2026-12-26 14:40，run7）

`modgen.py texture import --png <128/256 PNG> --owid <owid>` → **ok=true / applied=true / saved=true，12.5s**
新 prefab `r0_7723497625186196391_9403`，回读 `materials=['8_s_599066279808376833']`。

### 全流程（一条命令自动跑完）
1. 探针 `GetInst("SceneProjectMgr"):GetCurProject()` + `GetInst("SceneTreeInterface"):IsScenePrefab(p)`；若在 prefab 编辑态 → `GetInst("UGCCommon"):ExitPrefabEditScene(true)`（否则点「创建资源」会被 GetS(307282)「不可重复打开预制编辑界面」拦掉）。
2. `m2_addResBtn` → 新增窗(m2_btnList) → 创建资源 → 模板窗(m2_itemList) → 自定义方块 → 确认 → 预制体编辑器(com_Model)。
   - 新增窗 8s 不出 → `UGCCommon:OpenUI("ResourceButtonListWindow", "miniui/miniworld/ugc_resource", "ResourceButtonListWindowAutoGen", {createSource="top_add", windowType=1})` 兜底（联机 mp!=0 时「新增」被「联机时无法新增资源」拦）。
   - 模板窗 15s 不出 → `ExitPrefabEditScene(true)` 后整段重试一次。
3. param_Model_materialGroup 里最大可点按钮（9/7 行）→ level2 → **材质行 iconBtn** → UGCSelectorMain。
4. typeList「自定义」→ 点父 GButton（find 命中的是 title 子文本 …/5/4，要 rsplit 拿 3/2/1/2/11/5）。
5. 记 pre_tiles → 点「新建」格：click 用 `asyncio.create_task` 后台发（fgui 调用会被原生框阻塞），主协程 `asyncio.to_thread(_run_windialog)` 立刻填 PNG 路径。
6. 命名框 ResourceCommonBox「导入图片」→ 点 `comfirm`。
7. 等**新** tile 出现（名字不在 pre_tiles 里）→ 点它 → 关选择器 → `prefab_session save` → `get_prefab_tree` 回读 material（须 `8_s_` 开头）。

### 本轮踩的坑 & 修法（都在 modgen/teximport.py）
- **同分 iconBtn**：level1「模型」行(3/1/5/3/9/0/10/4) 和 level2「材质」行(3/1/5/4/3/0/3/4) 都有 iconBtn → `_pick_button` 打平选错（开成模型选择器）。修：按 name_path 含 `materialGroup` 过滤。
- **「自定义」命中 title 非 GButton**：点它不稳 → cls 不是 GButton 就 rsplit 点父 GButton。
- **python subprocess 里 "powershell" 解析成 pwsh 7**（报 usage）→ 固定绝对路径 `%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`（teximport.PS_EXE）。
- **点「新建」阻塞 180s**（Bridge 的 asyncio.wait_for(180) 要等超时）→ create_task + to_thread 后整条 12.5s。
- **uuid 认错**：刚点完「确认」`list_prefabs` 还没注册新 prefab → newp 空 → 旧 fallback cand[0] 拿到最老的「自定义方块」9345（还把它 save/回读了）→ 改成轮询最多 10s 等新 uuid；再不行用 `opened_in_ui=true` 兜底；最后才同名 fallback。
- **tile 认错**：`rows>=2` 早成立（有旧图）→ 没等新 tile 就点了旧的第一张（9378 拿到 9353 的材质）→ 记 pre_tiles，等“不在 pre_tiles 里的名字”出现再点（run7 选中 图片4 → 新 id）。
- 「上传失败」检测用的 `_snap(b,"4",…)` 拿到别屏文本（屏编号 4 动态不唯一）→ 仅日志噪音；要修就用全局 `find text 上传失败`。
- `ExitPrefabEditScene` 后 fgui 里 3/1 ComponentParam / com_Model 节点仍在 → 不能拿它们当“是否 prefab 态”判据（要用上面 Lua 探针）。
- `_pick_button(want=...)` 前缀坑（继承）：text 以 want 开头但更长 -4（「创建资源」vs「创建资源包」）。

### 实测 UI 结构（1280x811）
- 新增窗 ResourceButtonListWindowAutoGen：m2_btnList(GList)、m2_closeBtn；项 5/0「创建资源」、5/1「从其它地图导入」。
- 导入图片命名框 ResourceCommonBoxAutoGen：1/6 input_editor（默认名 图片N）、1/9 comfirm、1/8 cancel、1/7 close。
- 自定义 tile 列表：3/2/1/2/9/0/1（0=新建，1..n=已导入图片，新的在前）；tile 文本在 /title。
- 回读：Model.materialGroup[0].value.material = "8_s_…"（每导入一张新图分配新 id）。
- 残留：资源库「自定义方块」现有 9353/9378/9403/9328/9304 等多个测试 prefab（未清理）。

### 新增工具
- tools/mwcall.py：通用调 11460/mcp 任意工具，例 `python tools/mwcall.py prefab_session '{"action":"save","uuid":"r0_xxx"}' --out x.json`。

## ⑨ MCP 直建 prefab 链路实测通过（2026-12-26 下午）

结论：**建带材质的自定义方块 prefab 可以完全不走 UI**（秒级，11460/mcp）。

1. `create_prefab {"source":"block","block_kind":"model","name":"mcp_texblock","owid":<owid>,"save":true}`
   → uuid `r0_7723498608733707175_9408`，template_id=templateModelBlock，3 组件 = BlockEdit / Model / ItemEdit，
   saved=true bytes=4963，validation ok；返回的 save_status 里 ready=false/cfgId=0（要再 save 一次）。
2. `array_op {"action":"list","prefab_uuid":…,"node_path":"0","component_name":"Model","property_name":"materialGroup"}`
   → items[1].value.material = "mat_79000203"（占位材质）；CustomData 成员：alpha / color / matTemplate / pureColor / material。
3. `array_op {"action":"set_member",…,"index":1,"member_name":"material","value":"8_s_599066279808376833"}` → applied=true。
4. `prefab_session {"action":"save","uuid":…}` → saved=true bytes=5009；save_status: ready=true / cfgId=400008 /
   mod_def_ready=true / resource_data_ready=true / memory_ready=true。
5. `get_prefab_tree` 回读 → 含 `8_s_599066279808376833` ✓。

### 坑
- array_op 必须带 node 定位（node_path:"0" = 根节点），否则 INVALID_PARAMS「Missing node_uuid (or node_path/node_index/node_name)」。
- create_prefab 之后一定要 `prefab_session save` 一次（status 才 ready、cfgId 才分配）。

### 资源名 ↔ 材质 id（list_resources）
- 导入的图片资源：`name:"图片4"`（assetType 5 / firstClassifyString 图片 / secondClassify 自定义）→ `uuid: s_599066279808376833`；
  **材质 id = `"8_" + uuid`** = `8_s_599066279808376833`。
- `list_resources {owid}` 默认 returned=100（total=173，deduped=true）→ 要按过滤查（别以为只有 100 条）。

### 分工
- PNG → 新的图片资源（s_xxx）：**目前只有 UI 那条路**（材质选择器→自定义→新建→原生 #32770 文件框，见 ⑧）。
- 「已有图片 → 新 prefab + 材质」：纯 MCP 秒级（create_prefab → array_op set_member → save → get_prefab_tree 验证）。
- 本轮测试 prefab：`r0_7723498608733707175_9408`（mcp_texblock，材质=图片4）。

## ⑩ modgen 接入 MCP 快路径：`prefab materials` / `prefab create`（2026-12-26 下午）

新增（全在 modgen.py）：
- `modgen.py prefab --action materials [--filter 图片]`
  list_resources {assetType:5, limit:500} → 只留 uuid 以 s_ 开头的 → 每条 {name, uuid, material:"8_"+uuid}。
- `modgen.py prefab --action create --name <N> --material <图片名|s_xxx|8_s_xxx> [--kind model|basic] [--no-material] [--no-save]`
  _resolve_material → create_block_prefab：
    create_prefab(source=block, block_kind, name, owid, save=true, validate=true) → uuid
    → array_op(set_member, node_path=0, Model.materialGroup, index=1, member_name=material, value=材质)
    → prefab_session save → get_prefab_tree 校验材质串。
  实测：`--name modgen_mcp_block --material 图片4` → ok, uuid r0_7723501348922842023_9413, elapsed 0.35s,
  saved=true 5021B, verified=true。（测完 delete_asset kind=prefab confirm=true 删掉，deleted=true / prefab_deleted=true）

### 关键映射（实测）
- list_resources {name:"图片4"} 返回 2 条：c_599066279808376833（客户端副本）+ s_599066279808376833（firstClassifyString=图片）。
  **材质 id = "8_" + s_ 那份的 uuid**；c_ 那份不能当材质。
- 图片资源 assetType=5 / firstClassify=13。图片1/2 的 s_ 名字带 _1 后缀：图片1_1 → 8_s_598885879341424641；图片2_1 → 8_s_599065516520546306。

### create_asset kind=material 探底（不是贴图那条路）
- create_asset {kind:"material", owid, name, material_kind:"block"} → 异步 pending(request_id)，
  结果是一条 MATERIAL 资源（assetTypeId 21 / resType 29 / firstClassifyString 材质）uuid s_599070002127347715，
  不是 8_s_ 那种图片材质，也没有设贴图文件的参数 → 对贴图导入无帮助。（探针已 delete_asset kind=resource 删掉）
- 41 个工具里没有「从文件导入 PNG」的工具 → PNG→新图片资源仍只能走 UI（texture import 12.5s 那条）。

### 残留清理
- 删了 6 个无名「自定义方块」测试 prefab（9345/9304/9328/9353/9378/9403），delete_asset kind=prefab confirm=true → deleted / prefab_deleted 都 true。
- 世界 modgen_test 现存 prefab：r0_…_9340 modgen_texblock、r0_…_9408 mcp_texblock、r7_…_9328 modgen_demo。
- 顺手删了探针 prefab r0_7723501348922842023_9413 与探针材质 s_599070002127347715。

## ⑪ 模组发布/上传链路探查（2026-12-26 傍晚，未提交）

### 入口（编辑器内，不用去大厅）
- 编辑器工具栏「模组」按钮 → `SceneEditorMainFrameToolNode:OnModMgrBtnClick` →
  `SceneEditorUIInterface:HotFixMvcClass("ModPackageMgrMainFrame"); SceneEditorUIInterface:OpenModManageFrame(1)`
- exec_lua global 可直接调（**SceneEditorUIInterface 是全局表；GetInst("SceneEditorUIInterface") 返回 nil**）：
  `SceneEditorUIInterface:HotFixMvcClass("ModPackageMgrMainFrame") SceneEditorUIInterface:OpenModManageFrame(1)`
  → 屏幕 2/1 ModPackageMgrMainFrame（ModPackageMgrMainFrameAutoGen），FGUI_STRATA_INMAP。
- where 参数：0=创建世界, 1=编辑器工具栏, 2=地图卡片/地图设置, 3=大厅, 4=地图设置
- 误触记录：编辑器 `0/6/15/7/0 btn_back 返回` 只是弹出背包/资源库（ResourceFrame 2/0），人还在编辑器（isEditorMode 仍 true）。

### 模组管理界面（屏幕 2/1，相对路径）
- `0/12 publishBtn`「发布模组」—— guarded（文本含"发布"→ fgui click 报 CONFIRM_REQUIRED，要带 confirm=true）
- `1/9 add_btn`「+ 创建模组」→ `SceneEditorUIInterface:OpenModCreateFrame(2)`（ModCreateFrame）
- `1/10 manage_btn`「管理」；`1/8 close_btn`；`1/11 searchbar`
- `0/5 project_btn`「项目」；`0/8 all_mod_btn` 全部；`0/9 my_create_mod_btn` 我创建的；`0/10 buy_mod_btn` 购买下载
- `1/4 topTabList` 全部/已导入/已下载/未下载/可更新；`1/5 empty_tip`「去导入模组」；`1/7 list` 模组卡列表（空态 hid）

### 发布模组 → 选资源
- 点 `2/1/0/12` → `CreationCenterInterface:OpenUploadResGoodsSelectorView(RTYPE.PLUGINPACKAGE,{framestrata,framelevel})`
  → 屏幕 2/2 UploadResGoodsSelector（tab「模组」）
- 列表 `2/2/21 m2_pluginPackViewList` 列出账号下已有模组包（实测账号里 4 个：未发布的测试包 + 已发布的旧包若干）
- 点 `21/i` 选中 → 点 `2/2/2 m2_btnSure`「确认」 → `OpenCreateResGoodsView` → 打开 `UploadResGoodsPluginPack`（屏幕 2/2 复用）

### 模组发布表单（UploadResGoodsPluginPackAutoGen，屏幕 2/2，相对路径）
| 字段 | 路径 |
| 资源版本 V1.0 | `3/0` m2_comSelRes（`3/0/4` m2_btnUpResVer 可更新、`3/0/3` m2_btnCancelUpResVer 撤销）|
| 名称 | `3/1/2` m2_inputName（默认=模组名）|
| 简介 | `3/2/2` m2_previewDesc 显示 / `3/2/4` m2_descTouchObj 点击区（HTML5 编辑器）/ `3/2/3` m2_limitDesc「19/1000」|
| 标签 | `3/3/2` m2_btnAddTag「添加标签」|
| 价格 | `3/4/1` m2_comboxPrice（默认 免费）|
| 同意协议 | `4` m2_btnAgree（**默认未勾**）|
| 发布 | `6` m2_btnRelease「发布」（guarded，需 confirm）|
| 封面/截图 | `7/0` CompPluginPackSetPicsAutoGen：`7/0/2` m2_btnChangeCover 换封面；`7/0/5` m2_customPicList（封面图 + 截图1/9）|

### 最后一公里（没点）
- `UploadResGoodsPluginPackCtrl:DoUploadLogic()` 校验（协议勾选 → 名称/简介非空 → 敏感词 → 价格 → 标签 → 封面条件）→
  `DoCreateGoodsLogic(viewParam)` → `GetInst("NewResourceDataService"):ReqCreateGoods(callBack, nil, resids, price_type, price, rtype, tags, name, desc_H5, thumb_urls, sale, price_ad, price_before_discount, discount_hours)`
- **真实外发 + 审核，本轮没点。**
- 界面右下角配额：上传 1.4MB/100GB，上传数 29。

### 相关 Lua 入口（写自动化时用）
- `SceneEditorUIInterface:OpenModManageFrame(where)` / `OpenModCreateFrame(where)`
- `CreationCenterInterface:OpenUploadResGoodsSelectorView(PLUGINPACKAGE)`
- `NewResourceDataService:ReqCreateGoods(...)`（最终提交）
- `UGCMapResourceUpload:UpdateResouceListV3(...)`（地图资源上传队列，另一条线）
- 关界面：`GetInst("MiniUIManager"):CloseUI("UploadResGoodsPluginPackAutoGen")` / `"UploadResGoodsSelectorAutoGen"` / `"ModPackageMgrMainFrameAutoGen"`
- 资源上传状态：list_resources 里已导入图片 `uploadVersion 10 / resourceStatus 91` → 导入时已上传（toast 上传成功）

## ⑫ 模组包创建/管理链路：`modgen.py modpack`（2026-12-26 晚，实测通过）

一句话：**不点向导，直调 `modEditorToolInterface:createModForPlayer` 一步出 `.mod` 包**，已封装 4 个子命令。

### 向导（ModCreateFrame）是什么样
- 入口：`SceneEditorUIInterface:OpenModCreateFrame(2)` → 屏幕 2/1 `ModCreateFrameAutoGen`（5 步）
  1. 模组信息 `4/0 ModInfo`：Cover / NameInput 4/0/19 / DescInput 4/0/21 / CanEditSwitchBtn 4/0/22 / OpenSourceSwitchBtn 4/0/25 / OpenResourceSwitchBtn 4/0/28
  2. 玩法规则 `4/1 WorldRule`
  3. 预制资源 `4/2 PrefabManage`：AddResBtn 4/2/0「去新增资源」、ItemList 4/2/2、TypeList 4/2/3
  4. 广播/变量 `4/3 VarLib`
  5. 完成 → `GetInst("modEditorToolInterface"):createModForPlayer(assetList, varsList, worldRuleInfo, descInfo)`
- 第 5 步完成还会发 `SceneEditorMsgHandler:dispatcher(Package_Mod_Finish, uuid, 1, true)`；编辑态保存用 `saveMapModForPlayer(modId, assetList, varsList, worldRuleInfo, descInfo, assetsRemovedList, isVerifiedOwner)`。
- `ModCreateFrameCtrl._childNode.modInfoNode:GetData()` 给的就是 descInfo 模板：`{uin, clientVer=81408, authorName, createTime, modDesc, iconUrl, openEdit, openMapPublish, openResource, modName}`（默认 openEdit=true, openMapPublish=true, openResource=false）
- varsList 默认 `{ {},{},{} }`；worldRule 默认 `{}`。

### 直调配方（实测有效）
- `assetList` = 按 firstClassify 分组：`{ [i] = { firstClassifyID = rd.firstClassify, classifyStr = rd.firstClassifyString, [1..n] = rd } }`
  rd 来自 `UGCGetInst("ResourceDataMgr"):GetResDataByuuid(uuid)`（prefab 的 firstClassify=1、assetType=7）。
- descInfo：`{ uin=AccountManager:getUin(), clientVer=GetClientInfo():GetClientVersion(), authorName=AccountManager:getNickName(), createTime=os.time(), modDesc, iconUrl="", openEdit, openMapPublish, openResource, modName }`
- 返回 uuid；之后 `GetInst("ModPacksDataManager"):ReloadModPackData()` → ALLLIB（modPacksData[2]）里就能看到。

### ⚠ 最大的坑：本版本 `gFunc_copyWritePathFileOrDir` 拷文件只建空目录
- 第一次 create 出来的 .mod 里 `prefabs/block/<id>.uprefab/` 是**空目录**（正常应是文件 ~2KB）。世界里的 prefab 存储 `data/w.../ugc/scene/prefabs/block/<id>.uprefab` 是加密 zip（正常旁边带 `<id>.uprefab_temp/` 解包目录；MCP 建的没有 _temp）。
- create 内部 `CopyPrefabAndResource2Mod → CopyOnePrefabOrResource2Mod → CopyResourcePackagePath → gFunc_copyWritePathFileOrDir(src, dst)` 对**任何文件**都只建空目录返回 false（换绝对路径也一样）；对目录源才正常。
- 试过无效：`gFunc_copyFileFromPkgToStdio/2`、`gFunc_copyPkgFileToWritePath`、`gFunc_ToPkgFullPath` 都没用。
- **唯一能用的是 `gFunc_copyPkgFile(src, dst)`**（返回 true，自动建父目录，真的复制出文件）。
- 解法：调 `createModForPlayer` 前临时替换全局（modgen.py 的 MODPACK_CREATE_LUA 已内置）：
  ```lua
  local orig = gFunc_copyWritePathFileOrDir
  gFunc_copyWritePathFileOrDir = function(src, dst)
    local ok, r = pcall(gFunc_copyPkgFile, src, dst)
    if ok and r then return true end
    return orig(src, dst)
  end
  local uuid = GetInst("modEditorToolInterface"):createModForPlayer(assetList, {{},{},{}}, {}, desc)
  gFunc_copyWritePathFileOrDir = orig
  ```

### .mod 包结构（zip，加密；只能列目录与大小）
```
prefabs/block/<r0_xxx>.uprefab      2185   ← 加补丁后才有内容
logic/cfg/custommsg/custommsg.db     146
logic/cfg/tag/tag.DB                  18
mod_mainfest.json                    693
```
- 位置 `data/ugc/mods/<uuid>.mod`；同时残留工作目录 `data/ugc/mods/<uuid>/`（不自动删）；uploadInfo `<uuid>_text.json`（48B 加密）。
- 列表 `modPacksData[1]`=MAPLIB、`[2]`=ALLLIB、`[3]`=资源包。

### 删除
- `ModPacksDataManager:DeleteMods` 无效；用 `ModPackEditorMgr:GetInstancePtr():DeleteModPack(0, uuid)` + `ModPackMgr:SaveModPackList(0)` + `ModPackMgr:LoadTotalMods()` + `GetInst("ModPacksDataManager"):ReloadModPackData()`。
- **坑：`gFunc_deleteStdioFile` / `gFunc_deleteFileByFullPath` 对 .mod 都静默失败**（返回 nil、文件仍在）。
- 所以 `modpack delete` 让 Lua 只删列表 + 用 `gFunc_ToPkgFullPath` 回读绝对路径，**文件/目录由 Python 端 os.remove / shutil.rmtree 清**（重试 5 次×0.3s）。返回含 `list_deleted` / `disk_removed` / `disk_left`。

### CLI 用法（modgen.py）
```
modgen.py modpack list [--lib all|map]
modgen.py modpack create --name NAME --prefab <uuid|名字> [--prefab ...] [--desc S] [--owid N]
                         [--open-resource] [--no-open-edit] [--no-open-publish]
modgen.py modpack show --uuid U
modgen.py modpack delete --uuid U
```
实测：
- `create --name modgen_cli_test --prefab modgen_texblock` → uuid 19e54d67-… mod_size 4234，zip 里 `prefabs/block/r0_..._9340.uprefab` = 2185B ✅
- `show` → res_list 正确；`delete` → list_deleted=true、disk_removed 全 true、list count 回到 9 ✅
- `create --name modgen_cli_test2 --prefab r0_7723309230740724647_9340`（uuid 形式）→ mod_size 4225 → delete → ok=true，left=0 ✅
- prefab 参数：以 `r` 开头且含 `_` 当 uuid 直接过；否则 `list_prefabs` 按名字找（唯一才收）。

### 现存
- ALLLIB 共 9 个模组包；含 `modgen_ai_pack3`（uuid `8b9f61f8-36c2-4cbe-bd9a-a9d0ad55486c`，4249B，里面带 2185B prefab）；CLI 测试包已删净。
- 源码：`decrypted\pc_game_script_src\luascript\ugc\utils\modeditortool\modeditortoolinterface.lua`（189KB，含 3 个 NUL 字节，Read 前需剥离 → `%TEMP%\met_clean.lua`）；decrypted 版与运行版行号不一致。

## ⑬ 操作日志：让「AI 干了什么」变成人话（终端摘要 / 置顶悬浮窗 / HTML 时间线，2026-12-26 15:39~15:45 实测）

### 一览
- 记录点：`modgen/actlog.py` → `log(tool, argv, summary, ok, ms, cmd, detail)` → 追加一行 JSON 到 `modgen/logs/actions.jsonl`
- 埋点范围：`modgen.py` 全部子命令 + `tools/{lua,fgs,fgclick,mwcall,minidive_lua,minidive_mcp_call}.py`
- 三种看板：
  1. 终端：交互终端（stderr 是 tty）自动打一行摘要；管道/重定向时静默（不弄脏 stdout 的 JSON）
  2. 悬浮窗：`tools\actlog_viewer.cmd` → `actlog_viewer.ps1`（PowerShell + WinForms，置顶不抢焦点）
  3. 时间线：`python tools/actlog_report.py [--open] [--refresh 5] [--last 200]` → `modgen/logs/timeline.html`

### actions.jsonl 一行结构
```json
{"ts": 1798270780.5, "time": "2026-12-26 15:39:40", "tool": "modgen", "cmd": "state",
 "argv": ["state"], "summary": "编辑器=是 · 组件 1 个", "ok": true, "ms": 247, "detail": "{...json...}"}
```
- ok：true / false / null（命令没 ok 字段的按 true 记）；detail = 结果 JSON 前 4000 字符
- 环境变量：`ACTLOG_OFF=1` 关记录；`ACTLOG_CONSOLE=1` 强制打摘要；`ACTLOG_FILE=...` 改文件

### 摘要长什么样（`_modgen_summary` in modgen.py，各工具自己的 summary 在各脚本里）
- state → `编辑器=是 · 组件 1 个`；list → `组件 1 个`
- modpack list → `模组库(all) 9 个`；create → `建模组包「x」→ uuid（4249B，含 1 项资源）`；delete → `删模组包 uuid：列表=True 磁盘=...`
- texture import → `贴图 xx.png → prefab r0_xxx, 材质 8_s_xxx`
- prefab create → `建 prefab「x」→ uuid（xxxB）`；materials → `可用图片材质 N 个`
- world info/get/box/set/fill/restore · blueprint place → `放蓝图 x @ (8,80,8) placed=True` · trigger · run/heal …
- 失败 → `失败 @stage: 错误信息`
- lua.py → `exec_lua 内联 return 1+1 (30B) → 2 {...}`；文件 → `exec_lua demo.lua (xxxB) → ...`
- fgs.py → `界面列表: 22 个屏` / `find text 确认 → N 命中` / `快照 5/0 → count=40 trunc=False`
- fgclick.py → `fgui click 4/4/5/0`（+ error 或「需要 confirm」提示）
- mwcall.py → `调 MCP exec_lua({...}) → ok · { "returns": [ 4 ] }`
- minidive_lua.py → `exec_lua 1 段 --code → code[0]→2`；minidive_mcp_call.py → `列 minidive 工具 含 bedrock`

### 悬浮窗（tools/actlog_viewer.ps1）
- PowerShell + WinForms 单进程；**已存为 UTF-8 BOM**（Windows PowerShell 5.1 读中文必须）
- 无边框 `FormBorderStyle=None` · `TopMost=$true` · `ShowInTaskbar=$false` · `Opacity=0.92`
- 不抢焦点：Shown 后 P/Invoke `SetWindowLong(hwnd, -20 /*GWL_EXSTYLE*/, ex -bor 0x08000000 /*WS_EX_NOACTIVATE*/)`
  → 实测 `exstyle=0x08090008`、NOACTIVATE=True：用户点它也不会把前台焦点抢走，拖拽/右键照常
- 拖动：标题栏或正文按住左键拖；双击标题栏 切换大小（560x330 ↔ 380x210）
- 右键菜单：回到右下角 / 缩小·放大 / 清空显示（只清屏，不动文件）/ 退出
- 轮询：Timer 700ms（FileShare.ReadWrite 读），内容签名变了才重绘；最多显示最后 16 条（`-MaxLines` 可调）
- 颜色：OK 绿 · FAIL 红 · tool 蓝 · cmd 黄 · 时间/耗时灰
- 单实例：`Local\Doubao_ActLogViewer` Mutex（第二次启动直接 exit 0）
- 启动：`tools\actlog_viewer.cmd` 或 `powershell -NoProfile -ExecutionPolicy Bypass -File tools\actlog_viewer.ps1`
- 注意：本机 `powershell.exe` 实际被 PowerShellRedirect 转成了 pwsh 7（进程名是 pwsh.exe / pwsh-redirect.exe，找进程别只搜 powershell.exe）

### HTML 时间线（tools/actlog_report.py，纯标准库）
- `--last 500`（默认）· `--refresh N` 加 `<meta refresh>` · `--open` 默认浏览器打开 · `--out` 自定义
- 深色主题 · 顶部统计 chips（条目 / OK / FAIL / 总耗时 / 时间范围）· 按日期分隔 · 每卡可展开 argv/detail · 右上搜索框纯前端过滤
- 产物：`modgen/logs/timeline.html`

### 实测记录
- modgen state / list → jsonl 有行、summary 正确
- tools/lua.py -e "return 1+1" → `exec_lua 内联 return 1+1 (30B) → 2 { "returns": [ 2 ] }`（246ms）
- tools/fgs.py --screens → `界面列表: 22 个屏`（168ms）
- tools/mwcall.py exec_lua … → ok（223ms）
- tools/minidive_mcp_call.py list bedrock → `列 minidive 工具 含 bedrock`（5.8s：起 stdio server 慢）
- tools/minidive_lua.py --code "return 1+1" → attached pid=13324 → code[0]→'2'（1ms）
- 悬浮窗：截图确认显示在屏幕右下角；跑 `modgen.py list` 后 1.5s 内自动刷出 `15:44:46 [OK] modgen list 组件 1 个 (209ms)`，标题变「7 条」
- timeline.html：7 条卡片、11KB、0 个未替换占位符

### 坑
- 终端摘要靠 `sys.stderr.isatty()`：AI 的 PowerShell 工具里 stdout/stderr 都被管道接走 → 不打；用户自己开终端跑才看得到
- PowerShell 5.1 的 Get-Content / Select-String 默认按 ANSI 读无 BOM 文件 → 查 actions.jsonl 必须 `-Encoding utf8`
- 含中文的 .ps1 必须 UTF-8 BOM，否则 5.1 乱码
- `actlog.log()` 内部全 try/except 吞掉：日志模块坏了也不影响主流程
- mwcall.py 起初把 json.loads 放在 try 外面，坏 JSON 不入日志 → 已把参数解析挪进 try

## ⑭ 悬浮窗 v2：托盘图标 + 设置窗口（actlog_viewer.ps1，2026-12-26 15:50~15:57 实测）

### 托盘图标（任务栏小图标，类似微信）
- `System.Windows.Forms.NotifyIcon`，图标为脚本自绘 32x32 位图（深色圆 + 三条彩色日志线，`$script:TrayBmp` 保引用防 GC）
- Tooltip：`AI 操作记录（左键显示/隐藏 · 右键菜单）`
- 左键单击 → 切换悬浮窗显示/隐藏（`$ni.Add_MouseClick` 判断 `MouseButtons::Left`）
- 右键菜单：`隐藏悬浮窗/显示悬浮窗`（文字随状态变）· `设置…` · `回到右下角` · 分隔 · `退出`
- 显示/隐藏：P/Invoke `ShowWindow(hwnd, 0 /*SW_HIDE*/)` / `ShowWindow(hwnd, 4 /*SW_SHOWNOACTIVATE*/)`，脚本自维护 `$script:OverlayVisible`
- 悬浮窗自己的右键菜单也扩充为：设置… / 隐藏到托盘 / 回到右下角 / 缩小·放大 / 清空显示 / 分隔 / 退出
- Win11 默认把它折进「显示隐藏的图标」溢出面板里（要拖出来固定才会常驻任务栏）

### 设置窗口（Open-Settings）
- 单实例 `$script:SettingsForm`；无边框 FixedDialog，ClientSize 388x246，TopMost，浅灰底
- 控件：轮询间隔(ms) 200~5000 步进 100（默认 700）· 最多显示条数 3~60（默认 16）· 不透明度 % 30~100（默认 92）· ☑悬浮窗始终置顶（默认开）
- 按钮：应用 · 恢复默认 · 清空显示（只清屏不动文件）· 回到右下角 · 隐藏悬浮窗 · 关闭
- 持久化 `modgen/logs/viewer_settings.json`：`{"intervalMs":700,"maxLines":16,"opacity":0.92,"topMost":true}`
  - 启动顺序：内置默认 → 命令行参数（`-IntervalMs -MaxLines -Opacity -TopMost`）→ 文件覆盖 → clamp
- 命令行 `-Settings`：启动就弹设置窗
- 「应用」→ 写 `$script:Cfg` → Apply-Cfg（timer.Interval / form.Opacity / form.TopMost）→ Save-Cfg 写文件

### ⚠ 大坑：PowerShell WinForms 事件处理器拿不到「函数局部变量」
- 第一版把 `$numInterval/$numLines/$numOpacity/$chkTop/$sf` 定义在 `Open-Settings` 函数里，`$btn.Add_Click({...})` 引用它们
- 实测点「应用」后 `$numInterval` 等全是 `$null` → `[int]$null`=0 → 写出 `{"intervalMs":0,"maxLines":0,"opacity":0.0,"topMost":false}`；`$sf.Close()` 变成对 $null 调用 → 「关闭」没反应
- 修法：控件存 `$script:SCtl = @{Interval=..;Lines=..;Opacity=..;Top=..;ShowHide=..}`，处理器里 `$script:SCtl.Interval.Value`；关窗用 `$script:SettingsForm.Close()`
- 脚本顶层（脚本作用域）的 handler 引用 `$form/$rtb/$ni/$timer` 等没问题——只有函数局部作用域会丢
- 曾经写出坏的全 0 settings 文件要删掉，否则下次启动按 clamp 变成 200/3/0.3/false

### 实测（UIA 自动化）
- 托盘图标存在：Win11 溢出面板（`TopLevelWindowForOverflowXamlIsland`）UIA 后代里有 `AI 操作记录（左键显示/隐藏 · 右键菜单）` ✓
- 设置窗：点「应用」→ 文件 `700/16/0.92/true` ✓；改「最多显示条数」=10 → 应用 → maxLines=10 ✓；「恢复默认」+应用 → 16 ✓；「关闭」→ 窗消失、悬浮窗还在 ✓
- 托盘左键点击切换：UIA Invoke 连点 4 次 → visible `False→True→False→True→False` 全部按预期 ✓（一次首轮点击在面板刚开时被吞，之后稳定）
- 最终状态：悬浮窗显示在右下角（8 条），设置窗已关，viewer 进程存活（2 个：pwsh-redirect + pwsh）

### UIA 自动化坑（测托盘用）
- `[UIA]::RootElement` 的后代里同一个名字会有 3 个元素：ToolTip / Text(TextBlock) / Button(SystemTray.NormalButton)
  → **必须按 `ControlType -eq Button` 过滤**再 `GetCurrentPattern(InvokePattern)`，否则抛 `Unsupported Pattern`
- P/Invoke 的 `FindWindow($null, '标题')` 在 PowerShell 里 `$null` 会变空串导致找不到 → 用 `EnumWindows` + `GetWindowText` 找 hwnd
- 外部直接 `ShowWindow(hwnd,4)` 能把窗显示出来，但不会改脚本里的 `$script:OverlayVisible`（测试自己搞出来的状态错位，正常用托盘/菜单不会）

## ⑮ 道具 prefab（ItemEdit）—— MCP 直建打通 + modgen 封装（2026-12-26 晚，实测）

**结论：道具 prefab 可以完全不走 UI、纯 MCP 秒级创建**：`create_prefab(source=item, item_kind=…)` → `node_component set ItemEdit` → `prefab_session save` → 回读；还能直接 `modpack create` 拉进 `.mod`。整条 CLI 一次 0.47s。

### 1. create_prefab source=item 的 7 种 item_kind（都试过，全部 ok）

| item_kind | template_id | 组件（get_prefab_tree 回读） |
|---|---|---|
| `mess` | templateMess | （本轮没细记组件；创建/删除都 ok） |
| `tool` | templateTool | ItemEdit / Model / ToolEdit / DurabilityEdit |
| `bow` | templateBow | （本轮没细记组件；创建/删除都 ok） |
| `projectile_item` | templateProjectileItem | （本轮没细记组件；创建/删除都 ok） |
| `food` | templateFood | ItemEdit / Model / FoodEdit |
| `equipment` | templateEquipment | ItemEdit / Model / EquipEdit / DurabilityEdit |
| `gun` | templateGun | ItemEdit / Model / GunEdit（上百个属性：rpm/baseDamage/bulletId/动画…） |

- 不传 `item_kind` → 报错 `item_kind required`；合法值在上表。
- `create_prefab` 的 `source` 枚举（文档）：`empty|template|block|item|object|official|preset`；`source=item` 必带 `item_kind`。
- 默认 `classType=7`，`nodecount=1`，`node.instanceparam.meshtype=-1/objtype=7`。
- gun 模板自带 `customicon=true, icon="1_15000"`（**说明 Picture 也可以是「数字_数字」串**）；equipment 模板默认 `icon={icon:"",itemid:10114}`、`desc="增加些许防御"`、`copyid=10114`、`stackMax=1`。

### 2. ItemEdit 属性怎么改：`node_component action=set`

```
node_component {"action":"set","owid":…,"prefab_uuid":"r2_…","node_uuid":"s_…",
                "component_name":"ItemEdit","property_name":"<name>","value":<v>}
```
- `node_uuid` = `get_prefab_tree` → `tree.root.uuid`（`s_…`，不是 prefab 的 r2_…）。
- 实测可写并回读一致：`name`(String) / `desc`(String) / `stackMax`(Number) / `usable`(Bool) / `customicon`(Bool) / `icon`(Picture 传字符串)。
- 其它常用（ItemEdit 属性表，取自 decrypted `…\framework\mod\item\itemedit.lua` `Item.propertys`）：
  `name, desc, customicon, icon, stackMax, wieldScale, thirdPersonScale, qualityLevel, qualityIcon, useType,
   usable, dropItemSize, showFPSHand, useType, triggerType, copyid, productType, newOperation, addSkills, effects…`
- ⚠ 顺序：先 `customicon=true` 再 `icon=s_xxx`；都要在 `prefab_session save` 之前设。save 后再 set 不生效（要再 save）。

### 3. 道具图标（贴图）= `customicon=true` + `icon="s_<uuid>"`（图片资源 uuid 字符串）

- 实测写入：`icon` 原文 `{"__type__":"Picture","value":"s_599066279808376833"}`，`customicon=true` → **回读一致**，保存 ready。`s_599066279808376833` 就是之前 `texture import` 传的「图片4」的 `s_` 资源 uuid。
- 依据（decrypted `miniui\module\ugc\sidebar\componentlist\params\paramobjtype.lua` ~L98）：Picture 值是字符串时走 `ResourceDataMgr:GetResDataByuuid(value)`（→ 资源 uuid），是 table 时走 `{icon, itemid}`（原版道具图标）。所以「自定义图片图标 = 图片资源的 s_ 串」格式对得上。
- ⚠ **未做 UI 目视验证**：没在编辑器里点开道具预制体肉眼看图标是否渲染成图片（回读/保存是硬证据，渲染效果待人工确认）。
- `get_prefab_dependencies` 只有 `["item_11012"]`（模型），不含图标资源 s_xxx（和方块材质的依赖表一样不列/或素材依赖不入 dependIds，别拿它判有没有挂上）。

### 4. modgen 封装（已加）

```
modgen.py prefab --action create --kind item --item-kind <mess|tool|bow|projectile_item|food|equipment|gun>
         --name <N> [--icon 图片名|s_xxx|8_s_xxx] [--desc S] [--stack N] [--props '{"usable":true}'] [--no-save]
```
- 也接受 `--material` 当图标（同 `--icon`）；不传 `--kind` 但传了 `--item-kind` 自动按 item 走；道具默认名 `modgen_item`。
- 内部 `create_item_prefab()`（modgen.py）：create_prefab(source=item, item_kind, save=true, validate=true) → get_prefab_tree 取 root.uuid → node_component set（name + desc + stackMax + props + customicon/icon）→ prefab_session save → get_prefab_tree 回读校验（icon/desc 串在树里）。返回 `{ok,uuid,kind:"item",item_kind,icon,props[],verified,saved,elapsed,steps[],icon_info}`。
- 实测（run1）：`--kind item --item-kind food --name modgen_item_test --icon 图片4 --desc "AI 造的道具：吃了回血" --stack 32 --props '{"usable":true}'`
  → ok=true，uuid `r2_7723538182562372519_9347`，templateFood，icon `s_599066279808376833`，save bytes 2699，ready=true，cfgId=10000009，**0.47s**。
  回读：组件 `[ItemEdit, Model, FoodEdit]`，`name=modgen_item_test / desc=… / stackMax=32 / customicon=True / icon=s_599066279808376833 / usable=True` ✓
- 接 modpack：`modpack create --name "AI道具测试包" --prefab r2_7723538182562372519_9347` → ok，uuid `46ebcf3f-…`，mod_size 3691B ✓（测完已删）。
- 清理：`delete_asset {kind:"prefab", uuid, confirm:true}` → deleted/prefab_deleted=true；`prefab --action list` 不再显示。
  ⚠ 盘上 `ugc\scene\prefabs\item\<uuid>.uprefab` / `.uprefab_temp` 文件在 delete 后可能仍留在目录里（list 不显示，同 block）；不影响使用，但不齐整。
- 本轮清掉了全部探针：`modgen_item_probe*`（7 个 kind 探针 + 最初 tool 探针 `r2_7723535936294476711_9304`）与 `modgen_item_test`、测试模组包。现在世界 prefab 列表回到 `[modgen_texblock, mcp_texblock, modgen_demo]`。

### 5. 本轮新增/改动的文件
- `modgen/modgen.py`：+ `ITEM_KINDS` / `create_item_prefab()` / cmd_prefab create 的 item 分支 / prefab argparse 新参数（--item-kind --icon --desc --stack --props；--kind 加 item）
- 同步到 `miniworld-ce\modgen\modgen.py`、`miniworld-ce\references\NOTES.md`、两份 SKILL.md
---

## ⑯ 自定义 UI（CustomUI / 界面工程）—— MCP 直建 + `modgen ui` 封装（2026-12-26 夜，实测）

**结论：UI 工程三层面全部打通 —— 工程面 ✅（MCP 建工程/套模板/加节点/改属性/挪节点/save）· 运行面 ✅（exec_lua 调 `Player:OpenUIView(uin, uiid)`）· 展示面 ✅（试玩截图里真的画出来了 + fgui 运行时节点树可断言）。**

### 1. 三层面 & 存储

| 层 | 通道 | 状态 |
|---|---|---|
| 工程面（建 / 改 / 存 UI 工程） | miniworld-mcp：`ui_project` / `ui_node` / `ui_set` / `get_ui_tree` | ✅ 实测 |
| 运行面（脚本开 / 关 UI） | exec_lua(ugc)：`Player.OpenUIView(uin, uiid)` / `Player.HideUIView(uin, uiid)` | ✅ 实测 |
| 展示面（真的画到屏幕上） | 试玩 `modgen shot` 截图 + `fgui snapshot`（via=snapshot_with_ui） | ✅ 截图证实 |

- 落盘：`%APPDATA%\miniworddata110\data\w<owid>\customui\userdefault\<uiid>\project.proj`（+ `showPic.png`）。
- **`project.proj` 是加密私有二进制，魔数 `\xe7MWE`**（空工程 648B → 加节点后 2123B）→ **别直接写盘**，只能走 MCP。
- uiid 形如 `7723546609288207271-9363`（`<uid>-<自增号>`）；节点 id 形如 `<uiid>_<n>`（`…-9363_9`）；root 的 id == uiid、name=null、1280x720。
- UI 工程默认 `bind_to_scene=true`（BindUIProjectToScene → UIObjectMgr:AddNewUIProject）→ 它就是这个世界的 UI 工程。

### 2. 实操硬规则（踩过的坑）

1. **空白工程不能 `ui_node add`**：root 下没有 children 时 add 会失败 → 要么 `ui create --template` 先套内置模板，要么 `open_editor=true` + `keep_open=true` 把编辑器开起来再 add（`keep_open` 必须配 `open_editor=true`，无头 keep_open 被拒）。
2. `ui_node add` 的 `children` 参数一次可以加**整棵子树**（texture 父 + 若干 label/button 子），nodecount 9→13 一次到位 ✅。
3. `ui_node move` 能把先建的孤儿节点挪进面板（`--to <父id> --index 0` 排第一）✅。
4. `ui_set` 两种：`target=node`（x/y/width/height/alpha/visible…）和 `target=component`（property=text/resId/fontSize/color…）都 applied ✅。
5. 改完必须 `ui_project action=save`（内部 UIEditorModelManager.saveEditorProject）→ `saved:true` 才落盘 ✅。
6. 删工程：`delete_asset {kind:"ui_project", uuid, confirm:true}` → `ui_project_cleaned:true, resource_cleaned:true, resource_rows_deleted:N` ✅。
7. ⚠ **进出试玩会让 `ui_project` 索引错乱**：从试玩回编辑器后 `ui_project list` 少了一批工程（9358~9361 消失）、9356 的 nodecount 显示 1，但磁盘目录还在；`get_ui_tree` 报 `UPSTREAM_ERROR: UI project sync failed: C++ exception` → **调一次 `ui_project action=open_editor` 后 get_ui_tree 就恢复**（`cmd_ui` 的 `_ui_open_tree` 已做自动兜底）。从 list 消失的工程照样能按 uuid 用 `delete_asset` 删掉。

### 3. 内置模板（实测 dump 了 6 套自带模板的布局）

| 模板名 | 内容 | 节点数 |
|---|---|---|
| dialog_panel | 对话面板：底板 + 标题 + 正文 + 确认按钮 | 8 |
| hud_status_panel | 左上状态 HUD：底板 + 标题 + 血条 bg/bar + 数值 + 能量条… | 9 |
| shop_panel | 商店 | 53 |
| evaluation_panel | 评价面板 | 50 |
| quest_tracker | 任务追踪 | 7 |
| inventory_panel | 背包 | 34 |

（`UI_TEMPLATES` 共 11 个：上面 6 个 + skill_bar / scoreboard_panel / status_panel / tutorial_popup / simple，后 5 个未逐一 dump）
- dump 文件：`%TEMP%\ui_tpl_all.json`（6 套模板树）、`ui_tree_tpl_dialog.json`、`ui_tree_tpl_hud.json`。

### 4. UI 元素类型（14 种）+ 官方图库

- `UI_TYPES`（`list_editor_catalog section=ui_type`）：texture / label / button / input / richtext / progressbar / scrollpane / grid / gloader3d / spine / beacon / component / minigold / touch。
  每类属性数量不同：beacon 16 / button 4 / component 1 / gloader3d 9 / grid 12 / input 7 / label 3 / minigold 8 / progressbar 11 / richtext 13 / scrollpane 10 / spine 14 / texture 2 / touch 15。
- 官方 UI 图库（`list_editor_catalog ui_image`）：**1279 张**，resId 是裸数字字符串（如 `"10001"` `"10211"` `"23002"` `"10242"`）→ 写进 texture 节点的 `resId`。
- 工具 schema 快照：`%TEMP%\ui_tool_schemas.json`。

### 5. 运行期显示：两条路

**路 1：脚本 `OpenUIView`**（`modgen/probe_ui_open.lua`，实测）

```lua
local Script = {}
Script.openFnArgs = { OnStart = true }        -- 只有 OnStart/OnTick 会触发
function Script:OnStart()
  local Player = Player                        -- ugc 环境里的全局 Player 表
  local uin = Player:GetHostUin()              -- = <uin>（房主/自己 uin）
  local ok, r = Player:OpenUIView(uin, "7723543065940188071-9356")   -- ok=true r=true
  print("UIPROBE OPEN ok=" .. tostring(ok) .. " r=" .. tostring(r))
end
return Script
```

- ✅ `Player:GetHostUin()` 存在（=<uin>）；❌ `Player:GetMainPlayerUin` **不存在（nil）**，别用。
- ⚠ `Player:HideUIView(uin, uiid)` **不校验 uiid**——传错 uiid 也返回 true；必须传对 uiid 才真的隐藏（实测：传对 `7723543443897310119-9359` 后截图里 evaluation 面板消失）。
- 所以验证不能看返回值，**必须看截图 / fgui snapshot**。
- 官方 wiki：`dev-wiki.mini1.cn/ugc-wiki/apis/player.html` → `OpenUIView(objid, uiname, effectid, time)`、`HideUIView(objid, uiname)`，示例 `Player:OpenUIView(playerId, "7482986899365911542-22886")`；`customui.html` 列了 58 个 CustomUI 方法（**没有 CreateScreen**）。

**路 2：`bind_to_scene` 自动显示（实测对照）**

- 对照实验：脚本换成不调 OpenUIView 的 noop 版 → 试玩截图里 dialog + hud **仍然显示**。
- 原因：`bind_to_scene=true` 的 UI 工程在试玩时挂在 `DeveloperUIRoot` 下自动显示。框架组件 `UIProjectSet`（`decrypted\pc_game_script_src\luascript\ugc\framework\components\ui\uiprojectset.lua`）属性：`enterGameShow`（进游戏显示）/ `openShowMouse` / `openOtherCloseMe` / `level` / `systemLevel`。
- 结论：**试玩要看到 UI 不一定要脚本** —— 绑场景 + enterGameShow 就会显示。

### 6. fgui 运行时节点树（UI 自动化断言）

- `fgui snapshot`（scope=ui，via=`snapshot_with_ui`）能直接读到**自定义 UI 的运行时节点树**：
  - groot 下 `DeveloperUIRoot`：ref 对象**必须**写成 `{"ref":"2551","path":"groot/0/4"}`（只传字符串 ref 会报 INVALID_PARAMS）
  - 其子树里按 uiid 挂了一排 GComponent（当时 9352/9355/9356 dialog/9357 hud，均 visible=true）
  - 每个节点有 `name` / `rect` / `text` / `visible` → 可做 UI 断言。
- 截图产物：`%APPDATA%\miniworddata110\data\http\fgui_*.png`（本轮：1798277912_1=OpenUIView 后 · 1798277996_2=HideUIView(eval) 后 · 1798278052_3=noop 试玩 · 1798278372_4=回编辑器）。

### 7. `modgen ui` 子命令（已封装，全部实测）

```
modgen.py ui list [--include-templates]                      列 UI 工程（uiid/name/nodecount）
modgen.py ui templates                                       内置模板名（UI_TEMPLATES）
modgen.py ui types                                           14 种元素类型
modgen.py ui images [--category C] [--name-contains S] [--limit N] [--offset N]   官方 UI 图库
modgen.py ui img-list                                       地图图片库（本地导入图 + 官方图）→ id / name / resId(8_<id>)
modgen.py ui img-import --png F [--name N] [--uiid U --node N] [--no-save]   本地 PNG/GIF → 地图图片资源（无弹窗，可顺手挂节点）
modgen.py ui create --name N [--template T] [--open-editor] [--keep-open] [--no-bind]
modgen.py ui tree   --uiid U [--json]                        打印节点树（自动 open_editor 兜底）
modgen.py ui add    --uiid U --type T [--parent P] [--name N] [--attrs JSON] [--children JSON|@file]
modgen.py ui set    --uiid U --node N --props JSON           改节点通用属性（x/y/width/height/alpha/visible…）
modgen.py ui setcomp --uiid U --node N --property P --value V   改元件属性（text/resId/fontSize/color…）
modgen.py ui move   --uiid U --node N --to PARENT [--index I]   把节点挪到新父下
modgen.py ui save|open|close --uiid U
modgen.py ui delete --uiid U --confirm                       删工程（delete_asset）
```

- ⚠ PowerShell 里 `"$u_9"` 会被当成变量 `$u_9`（空串）→ 用 `${u}_9` 或直接字面量。
- 实测链路 1（9356 dialog 模板）：`tree` → `add label …_7` → `setcomp text="MCP_TEST_LABEL2"` → `save` → `tree` 回读一致。
- 实测链路 2（9363 hud 模板，CLI 全程）：`add --children`（texture c_panel + label c_title/c_body + button c_ok，nodecount 9→13）→ `add label c_orphan`（14）→ `move c_orphan → c_panel` → `set {x,y,width,height}` → `setcomp text` → `add label c_cli`（15）→ `setcomp text="CLI 改文本"` → `set {x:20,y:320,w:240}` → `move c_cli → c_panel index 0` → `save` ✅ → `tree` 15 节点全部到位。

### 8. 本轮清理

- 全部探针已删：UI 工程 9352/9355/9356/9357/9358/9359/9360/9361/9363 → `ui list` total=0；脚本组件 `ui_probe_d` 已 `modgen delete` → `state` 只剩 世界组件1(trigger)，`count=1`。
- 探针临时文件：`modgen/probe_ui_open.lua`、`modgen/probe_ui_noop.lua`（可删，或留作 OpenUIView 用法样例）。

### 9. 本轮新增/改动的文件

- `modgen/modgen.py`：+ `cmd_ui` / `_ui_tree_lines` / `_ui_open_tree` / `UI_TEMPLATES` / `UI_TYPES` / `ui` argparse 子命令组 / dispatch / `_modgen_cmd`·`_modgen_summary` 分支
- 同步到 `miniworld-ce\modgen\modgen.py`、`miniworld-ce\references\NOTES.md`、两份 SKILL.md、`miniworld-ce\README.md`

## ⑰ UI 七缺口补全（自定义 UI 全链路：改节点 / 运行期 / 模组包 / 持久化）

> 2026-12-26 第二轮「先不急着收尾，把那 7 个能力都补上」的实机结论。
> 测试工程：`mcp_probe_g5`（uiid `7723553000199543719-9366`，模板 hud_status_panel）；世界 `<owid>`。

### 0. 七缺口结论总表

| # | 缺口 | 状态 | 结论 |
|---|------|------|------|
| 1 | UI 工程 → 模组包/发布 | ✅ | `modgen modpack create --prefab <uiid>` 直接认 UI 工程（uiid 或工程名）→ 产出 `.mod`（`res_list=[uiid]`），`modpack show/delete` 正常 |
| 2 | 按钮点击 → Lua 回调 | ⚠️ 半通 | 注册通（`AddTriggerEvent(TriggerEvent.UIButtonClick/UIBtnClick/UIButtonTouchBegin)` 均 ok）；第二轮已能把 hit 打到我们按钮上（隐掉 10 个挡路 BG frame），但 fgui `simulateClick` / `dispatchEvent(13)` 仍不触发 → 原生 C++ 派发未证实；详见 §2 |
| 3 | 运行时动态改 UI 属性 | ✅ | `CustomUI:SetText/SetFontSize/SetColor/SetTexture/SetPosition/SetSize/SetAlpha/RotateElement/HideElement/ShowElement` 全部 true（fgui snapshot 核验 `_2` rect 变 240x32 text='RUNTIME-TEXT-OK'）；**`CustomUI:GetSize` 不存在**（脚本导出表里是 `getSize`） |
| 4 | 自定义 UI 贴图导入 | ✅ | 本地导入通道走 `UGCMapResourceImport`（PrepareImportTask → PNG 放到 task.pngFilePath → PickPicTaskFileOk → PickPicTaskSetNameOk），已封装 `ui img-import` / `ui img-list`；resId = `8_` + 稳定后的 info.id；见 §4 |
| 5 | 节点删除/复制/改名 | ✅ | 改名 `ui set props{name}`；删节点 `ui del-node --confirm`（`delete_asset kind=ui_node` → `{removed:true,nodecount}`）；复制 `ui dup`（`UIEditorModel:CopyNodeInfoToPasteboard` + `PasteNode`，见 §5） |
| 6 | 锚点/对齐/多分辨率 | ✅ | `ui_set` **不支持** relation/IsPer；走 global-Lua 直调 `UIEditorNodeData:SetRelation(i,idx)/SetSizeRelation(n)/SetNodePivot(x,y)/Set{PosX,PosY,Width,Height}IsPer(bool)`，已封装 `ui anchor` |
| 7 | 持久化回读 | ✅ | save → close → 重开 → 读树：改名/relation [2,2]/pivot/sizeRelation/angle/IsPer 全部保留，删掉的节点不再出现 |

### 1. 缺口1：UI 工程 → 模组包（实测）

```
modgen.py modpack create --name mcp_probe_ui_mod2 --prefab 7723553000199543719-9366 --no-open-edit --no-open-publish
→ ok=true uuid=31b8896f-73c8-4f06-a2fe-9a60ff830ba5 mod_size=15149 res_list=["7723553000199543719-9366"]
modgen.py modpack show --uuid <uuid> → res_list=[uiid] ✅
modgen.py modpack delete --uuid <uuid> → ok（已清掉两个测试包）
```
- `_resolve_prefab_arg` 现在认三种：prefab uuid（`r..._...`）、UI 工程 uiid（`^\d{8,}-\d+$`）、UI 工程名（回退查 `ui_project list`）。
- 底层仍是 `MODPACK_CREATE_LUA`（`createModForPlayer(assetList,{{},{},{}},{},desc)`），UI 工程的 `ResourceDataMgr` rd：`firstClassify=5 「界面」/secondClassify=150/folderIdx=150/uniqueID=RES_10122_<uiid>`。

### 2. 缺口2：按钮点击回调（⚠️ 只做到「注册通」，触发未证实）

- 运行时脚本（`modgen/probe_ui_rt.lua`，组件 `ui_rt2` uiid `c77235550918486168719369`）：
  - `TriggerEvent.UIButtonClick = "UI.Button.NewClick"`、`TriggerEvent.UIBtnClick = "UI.Button.Click"`、`UIButtonTouchBegin = "UI.Button.TouchBegin"`
  - `self:AddTriggerEvent(TriggerEvent.UIButtonClick, fn, "<nodeid>")` 与不传第三参都返回 ok（nil 错误）；
  - `CustomUI` 表存在；`Player:OpenUIView(uin, uiid)` 返回 true。
- 试过但**没有**触发 `CLICK_*` 日志的四条路：
  1. `fgui act op=emit event=UIEventType_Click`（`dispatchEvent(13)`，返回 ok）→ 无回调；ClickItem/TouchBegin/TouchEnd 同样无
  2. `fgui act op=click target=<btn>`（`InputProcessor:simulateClick`）→ 无回调
  3. `fgui hit x y` → 命中被挡：先被 `groot/6` 的 `miniui.Window`（试玩工具条「开始试玩/重置地图」，全屏 touchable，invoke `hide` 可隐）挡住；隐掉后又被 `2/0 InMapSetMainAutoGen`（GComponent，没有 `hide` 方法）挡住 → **我们 UI 在 `FGUI_STRATA_BACKGROUND` 层（groot/0/4），游戏 HUD/InMapSet 都在它上面**
  4. 关掉 openShowMouse 的问题：工程 `openShowMouse` 默认 **false** → `modgen ui opt --open-show-mouse on` 置 true（`UIEditorModel:setOpenShowMouse`）+ save；再试仍未触发
- **第二轮再试（仍未通，但把「hit 被挡」这个障碍清掉了）**：
  1. `ui opt --uiid <U> --system-level 4 --level 4 --open-show-mouse on` → 全 true、saved=true（`UIEditorModel:setSystemUILayerDefine(4)`，0=无/1=小地图下/2=小地图上/3=背包下/4=背包上；运行时 UI 仍在 `FGUI_STRATA_BACKGROUND/DeveloperUIRoot` 下，没换层）。
  2. 重跑 `probe_ui_rt.lua`（START / RT1 / RT2-READY 全中，进试玩）→ `fgui find cls=GButton limit=900` 找到我们的两个按钮：`…_10` ref 71891 rect(336,124,142,61)、`…_11` ref 71894 rect(356,144,142,61)。`fgui hit 407 154` 命中 `MainInterfaceAutoGen/chatBtn`（全屏假按钮）。
  3. **global Lua 隐藏挡路层**：`GRoot:getInstance()`（注意是冒号调用；`GRoot.getInstance` 无参 pcall 会报 wrong number of arguments）→ `getChildAt(0)`（=FGUI_STRATA_BACKGROUND）→ `numChildren()/getChildAt(i)`；把除 `DeveloperUIRoot` 和 `PlayMainFrameAutoGen` 之外的 10 个 frame 全部 `setVisible(false)`（MainInterfaceOperate / GameWaterMarkAutoGen / StoreInGameCastAutoGen / miniMap / SceneEditorMainframeAutoGen / SceneTreeMainAutoGen / ObjOperateFrameAutoGen / MainInterfaceAutoGen / ResourceBagMainAutoGen / RankAutoGen）。⚠ 千万别隐 PlayMainFrameAutoGen（`ensure_editor` 要点它的 `m2_EditorBackBtn` 回编辑器）。
  4. 再 `fgui hit 407 154` → **命中我们自己的按钮 `7723553000199543719-9366_11`**（GButton，ref 71894）。
  5. 对它 `fgui act op=click target={"ref":"71894"}`（`InputProcessor:simulateClick`，返回 ok=true）→ **仍无 CLICK 日志**；对 `…_10` 本体 `fgui act op=emit event=UIEventType_Click target={"ref":"71891"}` → 也无（read_debug_log grep UIRT2 total 仍=3）。注：`act` 的 `target` 必须传对象 `{"ref":"…"}`，传字符串会 INVALID_PARAMS；action 用 `{"action":"act","op":"click"}`。
  6. 回编辑器：`ensure_editor` 正常（before="false" → after="true"），隐层不影响返回。
- 结论（两轮合并）：**挡路问题已解决（能命中到我们的按钮），但 fgui 的 simulateClick / dispatchEvent 都不会产生 ScriptSupport 触发** → `UI.Button.Click/NewClick` 的派发应在原生 C++ CustomUI 运行时（真点击时），Lua 层模拟不了。要最终定论只能：真鼠标点（游戏窗口可见时）或发布后真机点。**发布前请保守：按钮回调按「已注册，待真机确认」写。**

- **第三轮（真 SendInput 真光标，2026-12-26 晚）—— 同一套输入通路下：原生按钮能收 touch_begin，我们的按钮不能**
  1. 试玩里默认是「准星/捕获」态：SendInput 绝对坐标移到 (727,345) 后光标被立刻吸回屏幕中心 (960,551) → 直接点根本点不到别处。
  2. `python mwctl.py do '发键 `'`（PostMessage 反引号）→ 光标释放：SendInput 移到 (727,345) 停住不弹回。
  3. 试玩里先 `fgui act op=invoke method=hide target={"ref":"<miniui.Window ref>"}`（groot/6，每次进试玩 ref 都变，例 117636 / 112005），再 global-Lua 跑 `%TEMP%\g20_hide_all.lua` 隐 18 个挡路层（保留 DeveloperUIRoot + PlayMainFrameAutoGen）。
  4. 隐完：`fgui hit 407 154` → 命中我们按钮（GLoader `icon` → click_target GButton `…_11`）；global Lua `GRoot:getInstance():getObjByPos({x=407,y=154})` **引擎自己的命中测试也返回 `icon`**；从 icon 往上 `getParent` 走：icon→_11→_1→<uiid>→匿名→DeveloperUIRoot→FGUI_STRATA_BACKGROUND→GRoot，isTouchable/isVisible 全 true。
  5. **对照组（同一状态）**：SendInput 点左下 ⏸（`PlayMainFrameAutoGen/m2_EditorBackBtn`，屏幕 (416,828)）→ `fgui events poll` 立刻抓到 `touch_begin`（seq 33）✅，也证明 events 订阅在试玩里是活的。
  6. **实验组（清空 events 后）**：SendInput 点我们按钮屏幕 (727,345) → `next_seq` 不动、0 条 touch_begin（连空 target 的 entry 都没有 ⇒ 根本没冒泡到 GRoot）。`发键 \`` 前后各试一次，结果一样。
  7. 工程状态：`ui opt --system-level 4 --level 4 --open-show-mouse on` 已 saved；运行时 UI 仍挂 `FGUI_STRATA_BACKGROUND/DeveloperUIRoot`（没换层）；openShowMouse=true 并不会让试玩自动放光标（仍要按 `）。
  8. 进出：UI 编辑器开着时 `modgen run` 点 runModel **30s 进不去试玩**（playtest_not_started）。要「保存退出」(fGUI click QuickBtns/n1) → 回「背包·界面」屏 → 点右上 ✕（约屏幕 1562,235）→ 回世界编辑视图 → 再 run 正常（4s 进试玩）。
  9. 源码发现：官方 UI 工程的「界面组件触发器」本来就有 UI 按钮事件：`scriptsupporttriggerfactor.lua` 1120001="UI.Button.Click"、1120004="UI.Button.TouchBegin"、1120006="UI.Button.Click<1>"（带 uielement 参数）、1120007="UI.Button.TouchBegin<1>"；`developeredittriggerctrl.lua:AddCustomUIBtnTrigger(btnid)` → `AddItemData(1,1120006)` + `libraryParam1={factor=14,param=btnid}`；`componentdef.lua`：UIButtonClick="UI.Button.NewClick"、UIBtnClick="UI.Button.Click"。
  10. UI 编辑器路径（试到一半卡住、**没保存**）：顶栏「触发器」(QuickBtns/n4) → 「添加触发器」(VisualCodeMainViewAutoGen/topTouchNode) → 事件选「当前界面的 按钮 被点按」→ 生成块 `当前界面的 [❗元件 ▾] 被 [点击 ▾]` → 点「元件 ▾」→「选择元件 → 未选择 → 选择 >」→ 进「层级设置」面板（GTree mailList，根行 `mcp_hud_root`）→ **点根行树不展开**（simulateClick 无效或树要别的展开手势）→ 卡住。另有不需要选元件的事件「当前界面任意按钮被 点击」(1120001) 可绕开选元件这一步（未试到）。
  - 第三轮结论：**问题不在「挡路/命中」也不在「光标没释放」** —— 同一状态同一次真点击，原生按钮能收 touch_begin、我们的 CustomUI 按钮不能（尽管引擎 hit 返回我们）。卡在「命中节点 → MiniUIEventDispatcher 派发 touch 冒泡」这一步（疑似 DeveloperUIRoot 子树不参与 GRoot touch 冒泡，或要 UI 工程的界面组件触发器/交互开关注册后才接）。**下一步候选**：① UI 编辑器加「当前界面任意按钮被 点击」事件 → 保存 → 同一套真点击测 events 有没有 touch_begin；② 查 UI 工程有没有「交互」开关字段。

### 3. 缺口3：运行期改 UI 属性（已封装成可用写法）

```lua
-- 试玩里的 UGC 脚本
local uin = Player:GetHostUin()
local ok = CustomUI:SetText(uin, UIID, NODE, "RUNTIME-TEXT-OK")
CustomUI:SetPosition(uin, UIID, NODE, 30, 14)
CustomUI:SetSize(uin, UIID, NODE, 240, 32)
```
- 全套：`SetText/SetFontSize/SetColor/SetTexture/SetPosition/SetSize/SetAlpha/RotateElement/HideElement/ShowElement/SetRelationPosition/SetRelationSize/SetLoaderModel*/SetProgressBar*/Smooth*/PlayElementAnim/CreateElement/CloneElement/ChangeParent`（`luascript/ugc/logic/api/customui.lua`，注意都是**小写开头**的字段名）。
- 注意：`Player:GetHostUin()`（=<uin>）与 `OpenUIView` 的 objid 一致，不是 `GetLocalPlayerUin` 之类；`CustomUI:GetSize` 不存在。
- 视觉核验：`fgui snapshot` 里节点名是生成的（`<uiid>_10` 之类），**不是**编辑器里起的 `btn_tap`；`name_path` 里有原 id 路径可对：`FGUI_STRATA_BACKGROUND/DeveloperUIRoot//<uiid>/<uiid>_1/<uiid>_10`。

### 4. 缺口4：自定义 UI 贴图导入（✅ 已打通并封装 `ui img-import` / `ui img-list`）

**结论（推翻上一轮「只有云上传」的判断）**：UI 编辑器「上传图片 → 本地选图」在开发3.0 世界走的是**地图图片资源本地导入**通道（不是云上传），入口 `UGCMapResourceImport`（`luascript/ugc/resource/ugcmapresourceimport.lua` L21-38）。

- 编辑器路径：图片选择器首格「+」→ `PicSelectorNode:OnClickItem` → `ResourceCenterCustomPicMgrInterface:OnUploadPicForPicSelector(resClass, folderIndex)` → `CurWorldIsTool3()` 为真 → `UGCMapResourceImport:ImportNewResource(transData)` → `StartPickUpPicTask` = `PrepareImportTask(UgcAssetType.TEXTURE)` → 原生 `showImagePicker` 弹 Windows 选图框 → `ON_IMAGE_PICKED` → `PickPicTaskFileOk()` → 输入名 → `PickPicTaskSetNameOk(name)`。
- 关键：**唯一要人工的只是 Windows 选图弹窗**。跳过办法 = Python 直接把 PNG 拷到 `task.filePath .. ".png"`，再依次调 `PickPicTaskFileOk()` / `PickPicTaskSetNameOk(name)`，全程无弹窗。
  - 数据根：`%APPDATA%\miniworddata110\data` 的**上一级** `%APPDATA%\miniworddata110\`（`task.filePath` 形如 `data/ugc/resource/assets/pic/temp/s_xxx.uasset`，相对这层）。`task.pngFilePath = task.filePath .. ".png"`。
- 三步细节（global Lua，task 挂 `_G` 跨 exec_lua 调用保留）：
  1. `imp = UGCGetInst("UGCMapResourceImport"); task = imp:PrepareImportTask(UgcAssetType.TEXTURE)` → `task.filePath` / `task.logicId`
  2. 填 `task.folderIndex=0; task.pngFilePath=task.filePath..".png"; task.gifFilePath=task.filePath..".gif"; task.fromPicSelector=true; task.callBack=function(status,t) _G.__mg_img_cb=status end`；`imp._pickUpPicTask=task`；`imp:PickPicTaskFileOk()` → 回调 `status=1(NeedName)`，同时 `task.width/height` 已填好
  3. `imp:PickPicTaskSetNameOk(name)` → 回调 `status=0(Succ)`；`UGCMapResourceMgr:EncryptFile` 落盘 `<pic>\<id>.uasset` + `curMap:AddNewResource(logicId, TEXTURE, task)`
- `PickUpPicStatus` 常量（实测 dump）：Succ=0, NeedName=1, Complete=2, PickNothing=3, FileMd5Exist=4, FileLoadFail=5, FileSizeError=6, FileWidthHeightError=7 …
- ⚠ **id 不稳定窗口**：入库后 `curMap:GetInfosByAssetType(TEXTURE)` 里新条目的 `id` 一开始**等于 logicId**（`s_<uin>_<counter>`），约 0.5~1s 后才变成正式 `s_<uin>_<serverId>`（= 落盘文件名）。节点 resId 必须用稳定后的：`resId = "8_" .. info.id`（`DEVUI_ICONRES_TYPE_CUSTOMPIC=8`，与 prefab 材质 `8_` 同规则）。封装里轮询等 `id != logicId`（最多 10s，~1s 时催一次 `mgr:SaveCurMap()`）；写早了编辑器画布不刷新。
- 实测（世界 <owid> / 工程 `7723553000199543719-9366` / 节点 `_1`）：连续导入三张 `g18_ui_pic`(`s_<uin>_599132844939583491`)、`g18_ui_pic2`(`s_<uin>_599133985883258880`)、`g18_ui_pic3`(`s_<uin>_599134481317928969`) 全部成功；`ui set --props '{"resId":"8_<id>"}'`（`UIEditorResolver.ScalarSetters.resId="SetIcon"`）→ `ui save` → `shot` 截屏确认编辑器画布 HUD 底图换成了导入的图（紫黄 → 橙黑）。
- 地图图片库条目字段：`resType=13 / firstClassId=0 / folderIdx=0 / isLocal=true / Status=91`；新导入的 `serverId=<数字>`、`filePath=data/ugc/resource/assets/pic/<id>.uasset`、`desc=大小：… 尺寸：128x128`（老的手工图 `serverId=AssetId://<n>&v=10`）。
- 已封装：
  ```
  modgen.py ui img-list
  modgen.py ui img-import --png <本地PNG/GIF> [--name 资源名] [--uiid U --node N] [--no-save]
  ```
  `img-import` 返回 `{id, resId, name, size, logicId, idSettled, settleIters}`；给了 `--uiid/--node` 会顺手 `SetIcon` + `ui save`。默认资源名 `ui_<文件名>`。失败时按 `status` 给出 `PickUpPicStatus` 含义（如 `4 = 图片内容已存在(md5 重复)`）。
- 其它同族 API（备查）：`UGCMapResourceMgr` 77 方法（`ImportPicTo / ImportFileTo / ImportZipFileTo / CheckExistMd5 / GenNewLogicId / EncryptFile / GetInfosByAssetType / DeleteAsset / GetResourceInfo`…）；`GetUGCResourceDataMgrInst():GetMapResTypeListByType(13)` 在该上下文返回空表（不可靠，没用）；`gFunc_copyPkgFile(绝对Windows路径, "data/...")` 不工作（返回 false）→ 文件拷贝只能由 Python 侧做。

### 5. 缺口5：`ui get / ui del-node / ui dup`（都实测过）

```
modgen.py ui get      --uiid U --node N                  # ui_node get：attrs 全量（含 relation/sizeRelation/pivotX/posXIsPer…）
modgen.py ui del-node --uiid U --node N --confirm        # delete_asset kind=ui_node → {removed:true,nodecount}
modgen.py ui dup      --uiid U --node N [--to P] [--name 新名]
```
- `ui dup` 实现：global-Lua → `model:CopyNodeInfoToPasteboard(nodeId)` → `pb = model.pasteboardInfo` → 取 `pb.nodeStates` 里唯一 state → `model:PasteNode(state, parentId)`（parentId 省略用 `pb.parentId`）。
  - PasteNode 会在结尾抛一个 `attempt to index field 'pComponentNode' (a nil value)`（UIEditorModel.lua:2510）——**节点已经建出来了**（模型树里 id+1、坐标为原节点 +20,+20），只是视图节点没建；所以 `ui dup` 随后自动 `save → close → open_editor`，重开时从磁盘态重建视图 → 树里能看到（实测 `_12 btn_tap_dup` 在，nodecount 10→11→12）。
  - `--name` 用 `ui_set {name:...}` 改；删掉复制出来的节点后 nodecount 回落、树里消失。
  - 注意 PasteNode 会**先**在 `pasteboardInfo.parentId` 填原父节点（复制的是原父），所以 `--to` 改父时直接传新父 id 即可（PasteNode 第二个参数）。
- 坑：`ui_node add` 前必须 `ui open`（否则 `SESSION_UNAVAILABLE`）；`add` 会被 `WithNodeDefaults` 把 relation/sizeRelation/IsPer 强制回默认 → 这些只能事后 `ui anchor`。

### 6. 缺口6：`ui anchor`（global-Lua 直调，已封装）

```
modgen.py ui anchor --uiid U --node N \
   [--relation-h 1|2|3] [--relation-v 1|2|3] [--size-relation 1|2|3] \
   [--pivot-x 0.5 --pivot-y 0.5] [--pos-x-per on|off] [--pos-y-per on|off] [--w-per on|off] [--h-per on|off]
```
- 值域（源码 `miniui/module/ugc/uieditor/base/uieditorfunction.lua:369-410`）：relation[1] 水平 1=Center_Center,2=Left_Left,3=Right_Right；relation[2] 垂直 1=Middle_Middle,2=Top_Top,3=Bottom_Bottom；sizeRelation 1=Size(双向),2=Width,3=Height。
- 实测：`--relation-h 3 --relation-v 1 --size-relation 2 --pivot-x 0 --pivot-y 0 --pos-x-per on --w-per on` → 回读 `relation [3,1] / sizeRelation 2 / pivot 0,0 / posXIsPer true / widthIsPer true` ✅
- 方法名：`node:SetRelation(i, idx)`、`node:SetSizeRelation(n)`、`node:SetNodePivot(x,y)`、`node:SetPosXIsPer(b)`、`node:SetPosYIsPer(b)`、`node:SetWidthIsPer(b)`、`node:SetHeightIsPer(b)`；入口 `local R=require("luascript.ugc.mcp.tools.UIEditorResolver"); local m=R.ResolveModelFresh(uiid); local node=R.FindNode(m, nodeid)`。

### 7. 缺口7：持久化回读（实测）

`ui save` → `ui close` → `ui tree`（自动 open_editor 兜底）→ nodecount/改名/删节点/relation/pivot/sizeRelation/angle 全部与 save 前一致 → 再 `ui save` 落盘。

### 8. `ui opt`（工程级开关，实测）

```
modgen.py ui opt --uiid U [--open-show-mouse on|off] [--open-other-close-me on|off] [--mask on|off] [--mask-touch on|off] [--level N] [--system-level 0~4]
```
- `UIEditorModel` setter：`setOpenShowMouse / setOpenOherCloseMe(注意拼写) / setMaskSwitch / setMaskTouchSwitch / setLayerLevel`，对应 getter `getOpenShowMouse / getOpenOtherCloseMe / getMaskSwitch / getMaskTouchSwitch / getLayerLevel`。
- 实测：`--open-show-mouse on --level 2` → `setOpenShowMouse(True)=true | setLayerLevel(2)=true | getOpenShowMouse=true | getLayerLevel=2`，saved=true。
- `openShowMouse` 默认 false（玩家点不到 UI 按钮）；`systemLevel`（相对系统层级 0~4）不在 model 上，要走 `UgcMsgHandler:GetUIEditor():dispatcher(UIEditorMsg.UIEDITOR_MSG.set_ui_select_system_ui_layer_define, v)`，未封装。

### 9. 本轮新增/改动

- 2026-12-26 晚补：+ `ui img-import / ui img-list`（缺口4 打通；`UI_IMG_*_LUA`、`_parse_img_list / _game_home_dir / IMG_STATUS_HINT`）。
- `modgen/modgen.py`：`cmd_ui` + `get / del-node / dup / anchor / opt` 五个子命令 + `UI_ANCHOR_LUA / UI_OPT_LUA / UI_DUP_LUA`；`_resolve_prefab_arg` 认 UI 工程 uiid/名字；`_modgen_summary` 补 5 个分支；`ui` 子命令 help 更新。
- 探针脚本：`modgen/probe_ui_rt.lua`（运行期读/写 CustomUI + 四种触发器注册；print 必须带 display_name `ui_rt2` 才被 `modgen run` grep 到）。
- 测试残留（没删，等收尾统一清）：UI 工程 `7723553000199543719-9366`（12→11 节点，含 `_11` 重复按钮、`_5` anchor 改过、openShowMouse=true、level=2）；脚本组件 `ui_rt2`（`c77235550918486168719369`）；试玩状态可能仍开着（`modgen state` 看）。
---

## 20. 豆包虚拟桌面解剖 = Windows 子会话(child session)，已在其中把迷你世界跑起来（2026-12-26 晚）

**结论：豆包的「虚拟桌面」就是 Windows 8+ 的 child session（子会话）。** 独立的桌面/光标/前台窗口/输入队列，但同一用户、同一份文件系统与注册表、窗口互不可见；系统同一时刻只允许一个活动子会话，随父会话一起走。

### 20.1 实锤

- `qwinsta`：`<会话ID>#0  <用户名>  7  Active`；session 7 内 csrss/winlogon/dwm/explorer/sihost/rdpclip/rdpinput + `pip_main.exe --type=helper` 共 27 个进程（20:34 起）。
- 事件日志 TerminalServices-LocalSessionManager：id 41/42 会话仲裁 + id 21 登录成功 + id 22 Shell 启动通知；id 59 来源 `pip_main.exe --channel=10255 --type=main --auto_destroy_shadow_session`。
- `WTSIsChildSessionsEnabled()`=True；从 session 1 调 `WTSGetChildSessionId()` 得 7 → session 7 是 session 1 的子会话。
- pip_main.exe 字符串：`CreateShadowSession / DestroyShadowSession / SetShadowSessionVisible / SetShadowSessionRect / SetShadowSessionDisplaySettings / ConnectToShadowSession / TryRemoteInjectionShadowSession / WTSGetChildSessionId / WTSEnumerateProcessesW`。
- 微软文档 child-sessions：WTSEnableChildSessions 打开；客户端要用 RDP ActiveX（mstscax.dll）设 `IMsRdpExtendedSettings.ConnectToChildSession = TRUE` 再 Connect，自动无凭据登录。

### 20.2 往子会话里起进程（已打通）

- 死路：拿 session 7 各进程 token 走 CreateProcessAsUser（除 CrossDeviceResume 全 err=5；且它的 token 起的进程秒退 0x8007045A）。
- 可行：**SYSTEM 计划任务** `g24_syslaunch` → `%TEMP%\g24_syslaunch.exe`：读 `%TEMP%\g24_sysjob.txt`（行1=sessionId，行2=命令行，行3=可选 cwd）→ `WTSQueryUserToken(7)` → `DuplicateTokenEx(TokenPrimary)` → `CreateProcessAsUser`。
  **三个必踩的坑**：① lpEnvironment 必须 IntPtr.Zero（传 CreateEnvironmentBlock 的 env → err=87）；② lpDesktop 必须 null（设 "winsta0\default" 进程秒退）；③ launcher 不能 WaitForSingleObject（等待版子进程不活）。
- 验证：WinForms 探针 `g24_probe_exe.exe` 在 session 7 存活，GetCursorPos / SetCursorPos / 截图(1920x1080) / 窗体正常；`g24_shot.exe` 截 session 7 全屏 = 与用户桌面同壁纸同图标、无任何用户窗口。

### 20.3 把迷你世界整个搬进子会话（实测 OK）

1. sysjob 起 `<游戏目录>\MicroMiniNew.exe`（cwd 同目录）→ ~15s 后 `minigameapp.exe` 也在 session 7 起来，窗口类 `WinPlayer` 标题「迷你世界」。
2. 首次启动自动下资源（462MB/1GB @24MB/s）→ 合并 core_res → 到 1.62.0.0 主界面（FPS 78.3）。
3. session 7 里前台切换：单独 `SetForegroundWindow` 返回 False；`AttachThreadInput(当前线程, 前台线程)` + ShowWindow(9) + SetForegroundWindow + BringWindowToTop + SetFocus → 前台变成「迷你世界」。**同时间 session 1（用户）光标 (466,1064) 和前台窗口（豆包）纹丝不动。**
4. session 7 里 `SetCursorPos(1490,298)` + `mouse_event(LEFTDOWN/UP)` 点掉「系统公告」弹窗的 X → 再截图：弹窗真的关了，回到「进入游戏」。**session 1 光标仍 (466,1064)、前台仍是豆包 —— 一点都不抢。**

### 20.4 对 MWCE 的意义 / 下一步

- 把游戏放进子会话后，模拟点击/键盘/光标全部消费在 session 7 自己的输入队列里，用户那边完全无感 → 「不抢焦点」可以靠这个同款机制彻底解决。
- 待做：**自己创建子会话**（RDP ActiveX `ConnectToChildSession`，豆包是 pip_main 的 CreateShadowSession 自带画面窗口，我们得自己写 WinForms + mstscax AxMsRdpClient9 宿主）、子会话生命周期管理（豆包退出子会话销毁）、在 session 7 里常驻一个 agent（截图/点击/按键，文件或 socket 通信），再把 mwctl 的 fgclick 等改道。
- 同用户 → 文件系统/注册表/游戏数据目录共享：session 7 读的就是 <游戏目录> 同一份资源（实测更新资源成功）。
- 临时工具都在 `%TEMP%\g24_*`（syslaunch/sysjob/shot/input/pair/run_s7）；SYSTEM 任务 `g24_syslaunch` 还在；session 7 是豆包建的，豆包关了它就没了。
### 20.5 自己创建子会话：成功（同日 21:39 起）

原型：`tools/child_session/child_session_host.cs`（= `%TEMP%\g25_host.cs` 原样入库；`csc /target:winexe /r:System.Windows.Forms.dll /r:System.Drawing.dll` 编译）。
WinForms `AxHost` 承载 `MsRdpClient`，CLSID `A0C63C30-F08D-4AB4-907C-34905D770C7D`（MaaFramework 用的同一个）。

**成功序列（照 MaaFramework `ChildDesktop.cpp` 抄的）**

1. `AxHost.GetOcx()` 拿 control（`object ocx = ax.Oc`）→ `QueryInterface` 成 `IMsRdpExtendedSettings`
   （GUID `302D8188-0052-4807-806A-362B628F9AC5`，纯 IUnknown vtable：`[0]=put_Property(BSTR,VARIANT*)`、`[1]=get_Property(BSTR,VARIANT*)`，不是 IDispatch）。
2. `put_Property("ConnectToChildSession", true)` → get 回读 True；`put_Property("IgnoreServerGeneratedMouseMoves", true)`。
3. 设属性：Server=localhost、DesktopWidth=1920、DesktopHeight=1080、ColorDepth=32；
   取 `AdvancedSettings8` → EnableCredSspSupport=true、EnableAutoReconnect=false、RedirectClipboard=false、RedirectDrives=false。
4. 等窗体 Shown（~1.5s）后调 `Connect`。

**坑**

- 缺上面那套 AdvancedSettings/分辨率配置时，`Connect` 直接抛 **E_INVALIDARG (0x80070057)**（参数校验不过，不是连不上）；补齐配置后 Connect 立刻成功。
- **单实例**：若已有活动子会话（当时豆包的 7），`Connected` 卡在 `2`（connecting）永远不成立。先 `WTSLogoffSession(7)` 腾槽（管理员即可，返回 True）→ 再 Connect → `Connected=1` → `WTSGetChildSessionId()=8`，`qwinsta` 出现 `<会话ID>#0 <用户名> 8 Active`。
- **-hidden（Opacity=0 + ShowInTaskbar=false）也能连**：Connected=1，childSessionId=9，用户桌面无感。
- 杀宿主进程 → 子会话变 Disc（进程还在，占槽）；重开 host 再 Connect 会**复用同一个 id**（9）恢复 Active。
  真要清干净：`WTSLogoffSession(id)`（管理员）→ 变 Down → 消失。
- 会话 8 内完整复测通过：syslaunch job 写 8 → `MicroMiniNew.exe` → ~15s `minigameapp.exe` → 主界面 1.62.0.0（FPS 78.5）→ fg2 切前台成功 → click (1490,298) 关掉「系统公告」→ 回到「进入游戏」；全程 session 1 光标 (771,837)、前台豆包不变。
- 杂项：s8 第一次起游戏时 explorer 冒出过一个 `taskmgr.exe /4`（ppid=explorer），我们杀掉了，不影响；来源不明（可能 launcher 自己弹的）。
- 本次把豆包原来的子会话 7 注销了；收尾已 logoff 9，系统现在没有活动子会话（console 1 + listener 而已）。豆包下次开「虚拟桌面」需自己重建。

**还差的（接下来要做）**：把 host + syslaunch 这俩拼成 MWCE 的正式入口（一条命令开/关虚拟桌面、自动拿 session id、自动在子会话里起 agent），再改道 mwctl/modgen 的点击类操作。

### 20.6 正式入口 tools/vdesk/：一条命令开/关虚拟桌面 + 子会话 agent + mwctl 自动改道（2026-12-26 22:00–22:25 实测通过）

**文件（`tools/vdesk/`）**

- `vdesk.py` — CLI（管理员 python 跑；ctypes 操作 wtsapi32；`start/status/stop/kill-session/shot/click/move/drag/wheel/key/keydown/keyup/fg/list/state/exec/mwctl`）。
- `vdesk_launcher.cs` — SYSTEM 投递器（g24_syslaunch 正式版：读 `<base>\launcher_job.txt` 行1=sid 行2=cmd 行3=可选cwd，日志 `<base>\launcher.log`；`<base>` = 自身 bin 的上级 = `%TEMP%\mwce_vdesk`，无需传参 → 计划任务 /TR 只需 exe 路径）。
- `vdesk_agent.cs` — 子会话内常驻 agent（参数 `<base>`；轮询 `<base>\cmd.txt` → 执行 → 写 `<base>\res.txt`：「ok|payload」/「err|msg」；启动写 `agent.json` {pid,session,ts}）。命令：`shot|png路径`、`click|x|y|l/r`、`move`、`drag|x1|y1|x2|y2|ms`、`wheel|n`、`key|VKHEX`、`keydown/keyup`、`fg|标题子串`、`list`、`state`、`quit`。
- 宿主复用 `tools/child_session/child_session_host.cs`。三个 exe 首次运行自动 `csc` 编译到 `%TEMP%\mwce_vdesk\bin\`（src mtime 新于 exe 才重编）。
- 运行态全在 `%TEMP%\mwce_vdesk\`：`state.json`{host_pid,session_id}、`agent.json`、`launcher_job.txt`、`launcher.log`、`cmd.txt`、`res.txt`、`run_mwctl.cmd`、`mwctl_out.txt`、`mwctl_rc.txt`。
- SYSTEM 计划任务 `mwce_vdesk_launch`：`schtasks /Create /F /TN mwce_vdesk_launch /SC ONCE /ST 23:59 /RU SYSTEM /RL HIGHEST /TR "\"<bin>\vdesk_launcher.exe\""`（vdesk.py 自动建）。

**命令**
```
python tools/vdesk/vdesk.py start [--visible]     # 起 host(-hidden) → 轮询 WTSGetChildSessionId 拿 id → 写 state.json → SYSTEM 投递 agent
python tools/vdesk/vdesk.py status | stop | kill-session [sid]
python tools/vdesk/vdesk.py shot [out.png] | click X Y [--button r] [--double] | move X Y | drag ... | wheel N | key VK [--hold s] | keydown/keyup VK | fg [标题子串] | list | state
python tools/vdesk/vdesk.py exec "<命令行>" [--cwd DIR]     # 在子会话里起任意进程
python tools/vdesk/vdesk.py mwctl --timeout 120 <mwctl 参数…>   # 在子会话里跑 mwctl.py，带回 stdout 与退出码（--timeout 写在参数前）
```

**实测（session 10）**

- `start`：host → `Connected=1` → session 10 → agent pid 17924（agent.json session=10）。
- `shot` = 1920×1080 与用户桌面同壁纸同图标、无任何窗口；`list` 只有 Progman / 输入体验。
- `exec '"<游戏目录>\MicroMiniNew.exe"' --cwd <同目录>` → 30s 后 `list` 见 `WinPlayer`「迷你世界」pid=15256 → `shot` 看到 1.62.0.0 主界面（进入游戏）。
- `click 1000 500`：session 10 光标 960,540→1000,500、fg 迷你世界；**session 1 光标 905,527、前台窗口纹丝不动**（前后各测一次）。
- `vdesk.py mwctl state/info`：子会话里 mwctl 看到 hwnd=262950 rect=(312,160) 1296×759、前台=迷你世界、光标在窗口相对 (688,340)。
- `stop`：quit agent → taskkill host → `WTSLogoffSession(10)=True` → 2s 后 qwinsta 只剩 console 1 + listener，无残留 miniworld/host/agent 进程。

**两个新坑**

1. **子会话刚出现时 `WTSQueryUserToken` 返回 False err=1008（ERROR_NO_TOKEN）**：22:00:49 第一次投递失败，22:01:15 重跑才 `ok=True`（~25s 后 token 才就绪；旧实验是手动重跑才成功，纯属运气）。→ `vdesk.py start` 每 4s 重投、最多 75s。
2. **mwctl 依赖 PIL**：venv python（`third_party\mwrc-main\.venv`）没装 Pillow（只有 pywin32，`from PIL import ...` 直接 ModuleNotFoundError）；**PATH 上的 `python`（豆包 sandbox python）有 PIL**。`vdesk.py` 的 `_child_python()` 按「MWCE_PY → venv → sys.executable」逐个试 `import PIL`，选第一个能用的 → 在子会话里跑 mwctl 用 sandbox python（实测 OK；ctypes 也可用）。

**mwctl 自动改道（已实现）**

- `scripts/mwctl.py` 的 `main()` 最前加 `_vdesk_forward(argv)`：若 `%TEMP%\mwce_vdesk\state.json` 存在 **且** 当前进程 sessionId（`ProcessIdToSessionId`）≠ `state.session_id` → `subprocess.run([sys.executable, "-X", "utf8", <tools/vdesk/vdesk.py>, "mwctl", *argv])` → `sys.exit(rc)`。
- 子会话内再跑 mwctl：sessionId == target（且 run.cmd 里 `set MWCE_VDESK_INNER=1`）→ 不转发，正常本机执行。
- 开关：`MWCE_NO_VDESK=1` 禁改道；`MWCE_VDESK_PY` 指定 vdesk.py 路径（默认找 `mwctl 同目录/tools/vdesk/vdesk.py` 或 `../tools/vdesk/vdesk.py`）。
- 实测（session 1 里直接 `python scripts\mwctl.py …`）：`info` 直接打印子会话里的游戏窗口；`click 661 577` 点开「注册新迷你号」弹窗；`click 936 231` 把它叉掉；session 1 光标全程 905,527 未动。**→ AI 照旧用 mwctl（含 modgen 里调 mwctl 的路径），开着 vdesk 就自动落在子会话。**
- 限制：需要管理员；系统同一时刻只允许一个子会话（豆包「虚拟桌面」占着会提示 `kill-session`）；`stop` 后 WTSGetChildSessionId 会短暂还返回旧 id（等 ~1–2s 才消失）。

**收尾**：实验用的 session 10 已注销；`%TEMP%\g24_*` / `g25_*` 旧探针还在（不在仓库）；工作副本 `<工作副本>\` 已同步（mwctl.py + tools\vdesk + tools\child_session）；GitHub `ROY66694/miniworld-ce` 已提交推送。

---

## 20.7 模组开发全链路搬进 vdesk（2026-12-26 夜，实测通车）

**目标**：以后模组开发（游戏进程 / mwrc 注入 / mwctl 点击 / modgen 全链路）都跑在 vdesk 子会话里；actlog 置顶悬浮窗留在 session 1。

### 改了哪几处（已修）

1. **`vdesk_launcher.cs`：子进程环境块必须用用户环境**。原来 `CreateProcessAsUser(..., lpEnvironment = null)` → 子会话进程继承 SYSTEM 的环境（`APPDATA=C:\WINDOWS\system32\config\systemprofile\AppData\Roaming`、`TEMP=C:\WINDOWS\TEMP`、`USERNAME=DESKTOP-O7U3MPI$`）→ 迷你世界读不到 `%APPDATA%\miniworddata110` → 主界面右上角「账号登录」、点「进入游戏」弹「注册新迷你号」。
   修法：`CreateEnvironmentBlock(out env, hdup, false)` → `CreateProcessAsUser(hdup, ..., flags=0x400 CREATE_UNICODE_ENVIRONMENT, env, ...)` → `DestroyEnvironmentBlock(env)`。
   坑：不带 `CREATE_UNICODE_ENVIRONMENT(0x400)` 会 `err=87 ERROR_INVALID_PARAMETER`。
   修后：子会话 `cmd /c set` → `USERPROFILE=%USERPROFILE%`、`APPDATA=%APPDATA%`、`USERNAME=<用户名>`；游戏主界面显示「<uin>(<玩家昵称>)」，右上角变「账号管理」。
2. **`tools/vdesk/vdesk.py` 新增 `run` 子命令**：`vdesk.py run [--timeout N] [--cwd D] -- <exe> [args...]`，机制同 mwctl（写 mbcs 的 `%TEMP%\mwce_vdesk\run_child.cmd` → 计划任务 `run_in_session` 投递 → 轮询 `run_rc.txt` → 回传 `run_out.txt` 原文 + 退出码）；脚本里 `set MWCE_VDESK_INNER=1`、`set PYTHONUTF8=1`。
3. **`modgen/modgen.py` 的 `world` 子命令自动转投子会话**（`_vdesk_forward_world`，放在 `main()` 最前）：
   **原因**：minidive 原生桥接的共享内存/互斥体是 `Local\mwb-<guid>-<pid>`（Local = 按会话命名空间隔离），`_main_window_tid()` 用 `EnumWindows`（只枚举本会话窗口）→ MCP/keeper 在 session 1 attach 子会话里的游戏永远超时（实测 `state=waiting`，20s 后 `AttachTimeout`）。
   做法：`%TEMP%\mwce_vdesk\state.json` 在且当前 session ≠ `state.session_id` → `subprocess.run([sys.executable, "-X", "utf8", vdesk.py, "run", "--timeout", "300", "--", sys.executable, "-X", "utf8", modgen.py, "world", ...])`，原样返回退出码。`MWCE_VDESK_INNER=1` / `MWCE_NO_VDESK=1` 关闭。
   **只有 `world` 需要转投**：其它 modgen 子命令走 11460 MCP（streamable HTTP，session 1 的 mwrc 服务端提供）→ 不受会话隔离影响。

### 通车实测记录（2026-12-26 22:28~22:52，session 13 / 游戏 pid 20548）

| 步骤 | 命令（都在 session 1 发） | 结果 |
|---|---|---|
| ① 开虚拟桌面 | `vdesk.py stop`（旧 s12）→ `vdesk.py start --verbose` | 重编 vdesk_launcher.exe；host session=13 → agent pid 21212（首次 err=87 → 加 0x400 后 ok env=user） |
| ② 验证 env | `vdesk.py exec "cmd /c set > %TEMP%\g27_env_s13.txt"` | APPDATA=%APPDATA%、USERNAME=<用户名> ✓ |
| ③ 起游戏 | `vdesk.py exec '"<游戏目录>\MicroMiniNew.exe"' --cwd <同目录>` → 等 ~50s | `list` 见 WinPlayer「迷你世界」pid 20548；主界面已登录 <uin>(<玩家昵称>) |
| ④ 注入 mwrc | `powershell -File <PKG>\mwrc\start.ps1`（11460 复用 session 1 已有 pid） | InjectorAPC exit 0 → attached to pid 20548 → payload ok → **bridge alive（跨会话注入 OK）** |
| ⑤ 进编辑器 | `mwctl click 650 545` → 弹窗 X `click 1205 134` → `click 795 270` → `click 568 320` → `click 715 555` → 等 15s | `mwctl state` → **world_captured**（window 1296×759，k=1.0；窗口左上 (312,160)，screen = design + (312,160)） |
| ⑥ modgen 11460 | `modgen.py state` / `list` / `ui list` | editor=true，count=2（ui_rt2 脚本 + 世界组件1 触发器）✓；ui list 10 个工程 ✓ |
| ⑦ modgen world | `modgen.py world info`（session 1 发，自动转投） | 10s 返回 player [211,71,801]、world_token c26944…、OWID=<owid> mode=god ✓；actions.jsonl 记 `world info` ok:true |

### 导航坐标（本次实测，design，1296×759）

主界面「进入游戏」 650,545 → 大厅可能弹活动弹窗（这次是「百变换装间上线」），右上 X design 1205,134 → 「开始游戏」卡 795,270 → 地图列表「modgen_test」卡 568,320（旧 ui-tree 写的 470,300 会点到「创建新世界」）→ 卡片详情「编辑模式」715,555。
旧配方（ui-tree 行 25）的「世界卡片 470,300」按实际列表位置为准；活动弹窗每次标题不同，先截图确认，design = 屏幕坐标 − (312,160)。

### 注意

- actlog 置顶悬浮窗（`tools/actlog_viewer.cmd`）留在 session 1 手起；它读的 `<PKG>\modgen\logs\actions.jsonl` 是同一用户共享文件 → 子会话里 modgen 写入的也照常显示。
- minidive 的 keeper 在子会话里是「游戏启动后才 attach」（`_adopt(initial=True)`）——本次成功；若以后遇到 ACE `protected`，按 minidive 的提示：先在子会话里跑一次 `modgen world info`（把 MCP/keeper 起在子会话里）再起游戏。
- `vdesk.py run` 默认 `--timeout 180`；modgen world 转发用 300s。
- 子会话 `stop` 会注销 session（游戏一起没）；下次开发重新走 ①→⑤。

---

## ⑲ actlog 人话化：中文摘要 zh + 三档详细度 + 只看失败（2026-12-26 深夜，实测）

**起因**：用户反馈旧 `summary` 全是英文/缩写（`exec_lua ... → ...`、`fgui click 4/4/5/0`），看不懂；要求多塞中文、更详细，并且能在设置里调详细度。

**默认取舍（`interaction_ask` 120s 未回，按推荐默认做）**：三档（精简 / 标准 / 详细，默认标准）· 详细档 = 全部要点 + 日志摘录(≤3) + 参数 + 原始 · 悬浮窗与 HTML 时间线都改 · 加「只看失败」。

### 记录层：`zh` 字段（旧记录不受影响，无 zh 时回退旧 summary）

- 新文件 **`modgen/actlog_zh.py`**（~47KB）：
  - `zh_make(title, cat, bullets, why, hint, logs)` → 标准 zh dict；
  - `err_zh(text)`：英文报错 → 「中文原因 + 建议」（`ERR_RULES` 映射表：No game client connected / native bridge attach timed out / connection refused / timeout / INVALID_PARAMS / JSONDecodeError / component not found / not in editor / runModel click failed …；未命中就裁短原文当原因，中文报错原样返回）；
  - `step_zh(s)` / `_step_item_zh(dict)`：翻 modgen steps 英文；
  - `zh_for_modgen(args, out)`：按 `cmd` + 子命令（`ui_cmd/world_cmd/mp_cmd/bp_cmd/tex_cmd/action`）分派，覆盖 state / list / check / run / closed-loop / heal / trigger / ui(全部子命令) / prefab / texture / modpack / blueprint / world + 通用失败分支（`_kv_bullets` 兜底）；
  - `zh_for_exception(args, exc)`：`_leaf_msgs` 递归拆 ExceptionGroup/TaskGroup 取最内层真报错 → `err_zh`。
- `modgen/actlog.py`：`log(..., zh=None)` 新增 zh 参数 → `_clean_zh()` 裁剪（title≤100、cat≤12、bullets≤10 条×≤160 且丢弃以「：」结尾的空要点、why/hint≤200、logs≤3 条×≤140）→ 写进 entry["zh"]；**终端摘要行优先打 `zh.title`**（回退 summary）。
- `modgen/modgen.py` `main()`：正常路径传 `zh=zh_for_modgen(args, out)`，异常路径 summary 也用 `zh.title` 并传 zh（均 try 包裹，翻译层坏了不影响主流程）。
- `tools/{mwcall,fgs,fgclick,lua,minidive_mcp_call,minidive_lua}.py`：各加 `_zh` / `_errzh` 别名与 `zh=` 埋点；`minidive_mcp_call.py` 的 `cmd_call` 改为 return 结果 dict（name/isError/first/images/ms），main 据此判 ok 与 zh。

### 悬浮窗 `tools/actlog_viewer.ps1`

- Config 增 `Level='std'`、`OnlyFail=$false`；`viewer_settings.json` 新增键 `level` / `onlyFail`（旧文件缺键 → 用默认）。
- 逐条渲染：第 1 行不变但正文用 `zh.title`→`summary`；**精简**只一行；**标准**再出 `原因：`(红) / `建议：`(绿) / `· 要点`（最多 3 条 + 「…还有 N 条（设置里切「详细」可看）」）；**详细**全显要点 + `日志：`(≤3) + `参数：`(argv join 截 180) + `原始：`(detail 截 220)。
- 只看失败：过滤非 fail 记录并在标题栏显示 `N 条失败 / 共 M 条`；标题栏追加 `详细度:精简/标准/详细`。
- 设置窗（ClientSize 388x312）：新增 `lbl4「日志详细度」` + `ComboBox $cmbLevel`（精简（一行标题）/ 标准（标题+要点+原因）/ 详细（要点+日志+参数））+ `$chkFail「只看失败（隐藏成功的记录）」`；`$script:SCtl` 加 `Level/Fail`；Apply 里 `@('min','std','detail')[$c.Level.SelectedIndex]`、`$c.Fail.Checked`；恢复默认 → SelectedIndex=1、Fail=false；Save-Cfg 写 level/onlyFail。

### HTML 时间线 `tools/actlog_report.py`

- header 加三档分段按钮 `.seg button[data-lv=min|std|detail]` + `#onlyfail` 复选框；`body[data-level]` CSS：min 隐藏 `.lvl-std/.lvl-detail`，std 隐藏 `.lvl-detail` 与 `li.b-more`（第 4 条及以后要点），detail 全显。
- 卡片：`.row1`(时间/徽章/`.cat` 类别/tool/cmd/ms) + `.title`（zh.title 或旧 summary）+ `.why/.hint`（任何档都显）+ `ul.bullets.lvl-std` + `.logs.lvl-detail` + `<details class="lvl-detail">` 参数/原始详情。
- JS：`localStorage` key `mwce_actlog_ui` 记住 lv/fail；搜索键 `data-k` 含 zh title/bullets/why。CLI 参数不变。

### 验证（2026-12-26 23:5x）

- `py_compile` 仓库 9 个 py 全过；`%TEMP%\mwce_zh_test.py` 39 个命令样例调 `zh_for_modgen` / `zh_for_exception` 全过。
- 实机冒烟（真 `actions.jsonl`，共 150 行）：`modgen.py state` → zh.title「看当前状态：在编辑器里，世界组件 2 个」+3 要点；`tools\lua.py -e "return 1+1"` → zh.title「往游戏里丢一段 Lua（内联代码）→ 执行成功」+2 要点 + logs。
- HTML 重生成：150 卡片，`bullets lvl-std` / `lvl-detail` / toolbar / onlyfail 均在，无残留占位符，旧记录中文标题照常显示。
- 悬浮窗实机截图三态：**标准**（`详细度:标准`，标题 + 要点 + 旧记录英文行）、**详细**（`详细度:详细`，要点 + `参数：` + `原始：` + `日志：`）、**只看失败**（`1 条失败 / 共 150 条`，只留 FAIL 那条）；设置窗截图确认新控件「日志详细度」下拉 + 「只看失败」复选框 + 文字没被裁掉。最后已恢复默认设置（std / onlyFail=false）并重启 viewer（pid 6312，session 1 右下角）。

### 坑

- **无边框 ToolWindow 用 `Process.MainWindowHandle` 查不到（返回 0）**：`actlog_viewer.ps1` 的窗 `ShowInTaskbar=$false`+`WS_EX_NOACTIVATE` → 必须 `EnumWindows` + `IsWindowVisible` + `GetWindowText` 找 hwnd（`%TEMP%\capture_viewer.ps1` 已改 EnumWindows 版）。
- 本机 `Start-Process powershell.exe` 实际起的是 `pwsh.exe`（PowerShellRedirect），看 `CommandLine` 别按进程名猜；ps1 仍保持 UTF-8 BOM 兼容 5.1。
- 下拉框宽度 190px：选项文案别超 ~14 个汉字，第一版「标准：标题 + 要点 + 失败原因/建议」被截断 → 改成「标准（标题+要点+原因）」。
- 启动 viewer 时旧 `pwsh-redirect` 包装进程不影响；重启前按 CommandLine 含 `actlog_viewer.ps1` 全 kill 再起。

---

## ⑳ 外部反馈清单修复（18 条 P0/P1/P2）+ vdesk 登录失败诊断（2026-12-27）

> 来源：另一 AI 用 MWCE 工具链开发模组时提的 18 条问题（P0-1~5 / P1-6~12 / P2-13~18）+「vdesk 起不来」。本轮**全部一起修**：
> `tools/vdesk/vdesk.py`、`modgen/modgen.py`、`scripts/mwctl.py`、`modgen/actlog_zh.py`、`references/lua-api.md`。

### vdesk 起不来：诊断结论（先看这里）

- 现象：`vdesk.py start` 卡在等子会话的 agent；`%TEMP%\mwce_vdesk\launcher.log` 反复
  `WTSQueryUserToken ok=False err=1008`（ERROR_NO_TOKEN）→ 之后 `err=2`；`g25_host.log` 的 `Connected` 一直是 0。
- 根因（Security 日志实锤）：子会话 host 用 `LogonUser`/loopback 自动登录该 Windows 账户时被拒 ——
  事件 **4625**：`WORKGROUP\<用户> status=0xc000006d sub=0xc000006a logontype=2 proc=User32 ip=127.0.0.1 auth=Negotiate`
  （`0xc000006a` = 用户名或密码错误）。前一天 12/26 12:21 之后有 13 条同型 `4624` 成功（含子会话 10/12/13），
  说明「账户有密码且用**密码**登录 console」时子会话自动登录是通的。
- 判断：这台机器原来没密码（空密码），后来用户手动设了密码；**若 console 是用 PIN / 其它方式登录的**，
  子会话走 loopback 登录复用不了凭据 → 4625 → host 起不来。
  处理建议：**注销 console → 用「密码」方式重新登录 → 再 `vdesk.py start`**（PIN 不行就输密码）。
- 本轮在 `vdesk.py` 里能做的（都做了，见 P0-1/2/3/5/14）：
  登录失败时不再傻等到超时 —— 立刻读 4625 给中文诊断（「用户名或密码错误（凭据不可用）」）、打印 launcher.log 尾巴、
  提示「若用 PIN 登录请改用密码」，并**清理** state/agent.json、host 进程和残留子会话（都是可重复执行的）。
- 环境备注：当时游戏 `MicroMiniNew.exe` 跑在 **Console 会话 (session 1)** 里（`qwinsta` 只有 0/1/65536/65537），
  `WTSGetChildSessionId` 却返回旧的 id=2（子会话昨晚 0:13 关机已死）→ 就是 P0-1 的「stale child_session_id」。

### 18 条修复对照

| # | 问题 | 修法（落点） |
|---|---|---|
| P0-1 | `child_session_id()` 返回已死的旧子会话 id | `vdesk.py`：`WTSEnumerateSessionsW` 枚举校验；stale 视为 0；`cmd_status` 标「stale」并列出 WTS 所有会话 |
| P0-2 | 登录失败没诊断 | `vdesk.py`：`_diag_logon_fail()` 读 Security 4625（wevtutil + 解析），映射成中文原因 + 建议；附带 launcher.log 尾巴 |
| P0-3 | 失败后 host/state 残留 | `vdesk.py`：`_start_fail_cleanup()` 杀新起的 host 进程、删 state.json/agent.json/cmd/res、关子会话 |
| P0-4 | 没走 vdesk 也能静默操作（抢键鼠） | `modgen.py` / `mwctl.py`：检测到「游戏与当前命令都在 Console 会话」→ **stderr 警告** + 结果 JSON 带 `session` / `vdesk` / `session_warning`；设 `MWCE_REQUIRE_VDESK=1` 直接拒绝执行 |
| P0-5 | 等子会话时不检查会话是否已死 | `vdesk.py` `cmd_start` 等待循环：每轮看 WTS 会话状态 + 宿主进程是否还活着，死了立刻失败走诊断 |
| P1-6 | UI 工程的「界面脚本」（ScriptDev 组件）读不到/改不了 | `modgen.py`：`modgen ui-script get/save`（= `modgen ui ui-script ...`）—— 自动找组件（`--script-id` → id 前缀 `c<uiid>` → 读候选源码里含 uiid → 唯一候选）；`ui list` 每个工程带 `script_components` + 全局 `ui_script_components` |
| P1-7 | `Script:PushCustomEvent(...)` 静默失败（踩坑） | `modgen.py`：`static_check_lua()` 静态检查（error：对 `Script` 调未定义方法；warning：用自定义事件却没 `live = self`），`check` / `run` / `ui-script save` 全接；`references/lua-api.md` §2.1 红字 + `live = self` + pcall helper |
| P1-8 | `openShowMouse=true` 对脚本 `Player:OpenUIView` 打开的 UI 不生效 | `mwctl.py`：`mwctl cursor release`（按 ` 切光标态）；`modgen run` 进试玩后自动 release（`--no-release-cursor` 可关） |
| P1-9 | 捕获态下 `mwctl click` 静默失效 | `mwctl.py`：`cmd_click` 检测 captured → 默认**拒绝点击**（exit 2，教先 release）；`--ensure-cursor` 自动 release 再点；`--allow-captured` 才放行 |
| P1-10 | `--expect print` 必须带 displayName 才抓得到 | `modgen.py`：`poll_logs` 改拉**全量**日志后按 组件 id / displayName / 消息含 displayName 过滤 → print 不用再带名字；诊断提示也改写了 |
| P1-11 | 试玩里没法开 UI / 发聊天触发 OnChat | `modgen.py`：`run --open-ui <uiid>`（exec_lua ugc → `Player:OpenUIView`）、`run --send-chat <text>`（mwctl 真按键 Enter→type→Enter）、`ui test-open --uiid [--close]` |
| P1-12 | 只能看到自己组件的日志；看不到别的脚本（含界面脚本）报错；nil 尾巴噪声 | `modgen.py`：`clean_log_msg` 去尾部 `,nil`；`run` 结果新增 `all_errors` / `other_component_errors` / `recent_logs`（最后 N 条，默认 15）/ `total_log_entries`；其他组件有错且主诊断空 → `diagnosis.phase="other_component_error"`（`--ignore-other-errors` 可关） |
| P2-13 | 窗口被莫名缩小，设计坐标全歪 | `mwctl.py`：`mwctl fixwin`（SetWindowPos 恢复 1296×759、拉回屏内）；`mwctl info` 标「标准 / ≠标准」；`modgen run` 进试玩前自动 fixwin |
| P2-14 | `vdesk.py status` 显示旧子会话 | 同 P0-1（status 带 stale 标注 + WTS 会话列表 + 诊断提示） |
| P2-15 | `ui opt` 看不出改没改、何时生效 | `modgen.py`：`ui opt` 返回 `before/after/changed/saved`；新增 `ui getopt --uiid` 只读全部开关；文案写明「重进试玩或重新 OpenUIView 才生效」 |
| P2-16 | MCP facade 工具名对不上 | 文档写明：组件代码读写 = **`component_code`**（`action: "get" / "save"`，save 可带 `check: true`）；没有 `get_component_code` 这个工具（会报 Unknown tool） |
| P2-17 | 调试命令规范（主控脚本里塞 `ice open` 聊天命令） | 规范：**别在主控脚本里写 `ice open` 之类调试聊天命令**；调试用 `modgen run --open-ui <uiid>` / `--send-chat <text>` / `ui test-open --uiid`；非要用聊天命令就 `--send-chat`，别改主控脚本 |
| P2-18 | 走 session 1 的操作没标注 | 同 P0-4：所有 modgen / mwctl 结果 JSON 带 `session` / `vdesk`（mwctl `info` 另有 `会话:` 行） |

### 新/改命令速查

```text
# UI 界面脚本（ScriptDev 组件）
modgen ui-script get  --uiid <UI工程uiid> [--script-id c...] [--file out.lua]
modgen ui-script save --uiid <UI工程uiid> --file in.lua [--no-check] [--allow-static]
modgen ui list         # 每个工程多了 script_components；顶层 ui_script_components
modgen ui getopt --uiid <uiid>
modgen ui opt    --uiid <uiid> --open-show-mouse true|false --mask-touch ... --level N
                              # 返回 before/after/changed/saved
modgen ui test-open --uiid <uiid> [--close] [--no-shot]     # 试玩里直接开/关 UI

# 试玩
modgen run --script x.lua --name N --display-name DN --expect "OK" \
           [--open-ui <uiid>] [--send-chat "ice"] [--recent-logs 15] \
           [--no-release-cursor] [--allow-static] [--ignore-other-errors] [--keep-playing]

# 窗口 / 光标
mwctl info                 # 窗口尺寸是否标准 + 缩放系数 k + captured + 会话
mwctl fixwin               # 恢复 1296x759（越界也拉回来）
mwctl cursor [status|release]
mwctl click x y [--ensure-cursor] [--allow-captured]
mwctl key `                # 手动切光标态（同 cursor release 的效果）
```

### 实测记录（2026-12-27，活游戏 = Console session 1，编辑器/试玩都跑过）

- `vdesk.py status`：WTS 会话 0=Disconnected / 1=Active / 65536,65537=Listen；raw=2 标 stale、occupied=0。
- `vdesk.py start --verbose`：stale 提示 → 起 host → 新 session 出现 → agent 等不到 → 立刻 4625 诊断 + launcher.log 尾巴 → 清理干净（`%TEMP%\mwce_vdesk` 无残留、无 child_session_host 进程、qwinsta 无 session 2）。
- `mwctl cursor status` → `captured=False`；`mwctl info` → 1296x759 标准 k=1.0、会话行 `session=1 vdesk=False game_sessions=[1] ⚠`；stderr 打「会话降级」警告。
- 离线单测 `cmd_click`（monkeypatch `is_captured→True`）：默认 exit 2 拒绝；`--ensure-cursor` → 先 `_to_cursor_mode()` 再点。
- `modgen list` → 4 个组件（世界组件/世界组件1 attached=true；界面组件1/界面组件2 attached=false, scope=ui）。
- `modgen ui list` → 3 个工程 + `ui_script_components=[界面组件1 c<界面脚本组件id>]`。
- `modgen ui-script get --uiid <UI工程uiid> --file %TEMP%\uis_get.lua` → matched_by=code-ref，320 行 / 11574 B，static_issues=[]。
- `modgen ui-script save`：坏样例（`Script:PushCustomEvent`）被静态检查拦下（ok=false，error+warning）；同内容 save 回真组件 → `saved=true checked=true`。
- `modgen ui getopt` → `getOpenShowMouse=true getOpenOtherCloseMe=false getMaskSwitch=false getMaskTouchSwitch=true getLayerLevel=1 GetSystemLayerDefine=0`。
- `modgen ui opt --open-show-mouse true` → before/after/changed={} / saved=true（同值不误报）。
- `modgen ui test-open --uiid ... --no-shot` → `OPEN ok=true r=nil uin=…`（试玩中）。
- `modgen check`：坏脚本 ok=false 且 message 拼上静态错误；真实 61 KB 世界脚本 0 issue。
- `modgen run`（真世界脚本、同内容幂等保存）：steps 里 `fixwin -> 本来就是标准尺寸`、`cursor release: captured=True -> False`、`open-ui ok=True`、`send-chat 'ice' ok=True type=ok | typed 3 chars`；`log_messages` 只含该组件日志，`recent_logs` 5 条（含界面脚本的 3 条 `[我的界面/组件]…`），`all_errors/other_component_errors=[]`。
- `actlog_zh` 新映射单测：ui-script get/save、opt、getopt、test-open、run(other_component_error)、5 条新 step 译文全出中文。

### 坑（本轮踩到的）

- **`Bridge.call` 会拆 `structuredContent["result"]`**：`component_code` get 返回的 result 是**代码字符串**本身 → `b.call(...)` 拿到的就是 `str`，不是 dict（别写 `r.get("result")`，会 AttributeError）。`component_code save` 的 result 是 JSON 字符串。
- **`_mwctl_path()` 要兼容两种布局**：仓库 `scripts/mwctl.py`、开发机工作副本 `mwctl.py`（和 `modgen/` 同级）→ 6 个候选位置都试。
- **`ui-script` 同时有顶层别名和 `ui ui-script` 子命令**（共用 `_add_ui_script_parsers`）。
- **`_parse_opt_txt` 要跳过 setter 回显**（`setOpenShowMouse(True)=true` 这种带 `(` 的键不是选项值）。
- **mwctl 的 stderr 有会话降级警告**：`_mwctl()` 在 rc==0 时只取 stdout，否则步骤说明里全是警告噪声。
- **`modgen ui list` 里「新建UI2」有 36 节点**：说明 ui_project 索引在 playtest 后恢复正常；但 `ui list` 的 `script_components` 按 id 前缀配（`c<uiid 数字段>`）配不上时走 `ui-script get` 的 code-ref 匹配兜底。
- **vdesk 子会话登录失败后 4625 只有 `proc=User32 logontype=2 ip=127.0.0.1`**：读事件要 namespace-agnostic（`tag.rsplit("}",1)[-1]`），不同系统 Event XML 带不带 ns 不一样。


---

## ㉑ Windows 安装/卸载向导 + vdesk 显式密码（DPAPI）+ 新配置字段（2026-12-27）

### 目标与定稿口径（用户逐条确认）

- 交付 **Inno Setup 向导 exe**（`dist\MWCE-Setup-1.0.0.exe`）：下载 → 向导 → 一次配好基础环境 → 可卸载且「我们产出的本地文件」全删 / 由用户勾选保留哪些。
- 向导页要点：迷你世界目录（自动探测预填）；是否走虚拟桌面（vdesk）；是否自动弹置顶日志（showlog）；Windows 密码（可选、**本地 DPAPI 当前用户加密保存、不联网不上传**，无密码电脑尽量免设）；Python 二选一（用本机已有 / 安装程序自动装）+ 跳过。
- 默认装到 `%LOCALAPPDATA%\Programs\MWCE`（per-user 可写：`modgen` 运行时会写 `config.local.json`、`modgen\logs\`）；`PrivilegesRequired=admin`（SYSTEM 计划任务 / 装 Python / 改 `LimitBlankPasswordUse`）。
- Inno 官方安装目录 `Languages\` **不带 ChineseSimplified.isl**；raw.githubusercontent / jsdelivr / ghfast 在本机都连不上（SSL 失败或 DNS 解析失败），最终走 **GitHub API contents 端点**（base64）从社区翻译仓库 `kira-96/Inno-Setup-Chinese-Simplified-Translation` 下载（`; *** Inno Setup version 6.5.0+ Chinese Simplified messages ***`，21 KB）放进 `installer\ChineseSimplified.isl`。

### vdesk 显式密码链路（已实测）

- 根因：子会话靠 RDP ActiveX `ConnectToChildSession=true` → Windows 官方机制「自动用当前 console 登录会话凭据回环登录」；主桌面 PIN / Windows Hello 登录时密码不缓存 → 4625 `0xc000006a`。
- `child_session_host.cs`：dump `mstscax.dll` typelib 确认 `IMsTscNonScriptable`（IID `C1E6743A-41C1-4A74-832A-0DD06C1C7A0E`，10 个 vtable slot，slot0=`put_ClearTextPassword(BSTR)`）→ 新增 `[ComImport]` 接口 + 10 个占位方法；读环境变量 `MWCE_VDESK_USER` / `MWCE_VDESK_PASSWORD`，设置 `UserName`/`Domain`（按 `\` 拆）并 `put_ClearTextPassword`；日志只记 `hr` 与长度不记密码；`=== start ... cred=explicit|sso`。
- 坑：`ClearTextPassword` **不在 IDispatch 上** → `InvokeMember("ClearTextPassword")` 报 `DISP_E_UNKNOWNNAME 0x80020006`；`SetProperty|PutDispProperty` 混用报 `0x80070057`。只能 ComImport vtable 直调。
- `tools/vdesk/vdesk.py`：ctypes `CryptProtectData/CryptUnprotectData`（DPAPI CurrentUser）封装；`_load_cfg()/​_save_cfg()`；`verify_logon()`（`LogonUserW`，错密码 err=1326）；`saved_credentials()` 优先级 **env `MWCE_VDESK_PASSWORD` > `vdesk_password_dpapi`（base64 解密）> `vdesk_blank_password`**；`cmd_start` 用 `Popen(..., env=env)` 传凭据；`status` 输出「凭据」行；新增 `set-password [--user] [--stdin] [--force] [--clear]`。
- 实测结果：`MWCE_VDESK_PASSWORD=wrong-...` → `put_ClearTextPassword hr=0` 但子会话 4625（证明显式密码确实被用）；正确密码 → `vdesk ready`；`set-password --stdin` → LogonUser 校验 → DPAPI 写 `config.local.json`；**去掉环境变量、只靠 DPAPI 字段** `vdesk.py start` → `凭据：DPAPI 加密保存的密码(...)` → `vdesk ready: session=5 host_pid=... agent_pid=...`，host 日志 `cred=explicit` + `put_ClearTextPassword hr=0x00000000 len=4`。
- 「免密码电脑」口径（诚实）：空密码账户同样会被 Windows 策略 `LimitBlankPasswordUse=1` 挡（**2027-01-01 真机实测空密码路径可用**：`HKLM\SYSTEM\CurrentControlSet\Control\Lsa\LimitBlankPasswordUse=0` + `config.local.json` 的 `vdesk_blank_password=true`，`start`/`restart` 都成功起子会话，见 ㉖⑧；仍标实验性）；安装器提供 `blankpwd` 任务（设 `LimitBlankPasswordUse=0`，需管理员，有风险提示），否则建议给 Windows 设密码 + `vdesk.py set-password`。

### 新配置字段（`modgen/mwce_config.py`）

- `vdesk`：是否必须走虚拟桌面 —— `require_vdesk()`：env `MWCE_REQUIRE_VDESK` 优先，其次 config `vdesk`，默认 False。`modgen.py` / `scripts/mwctl.py` 的 `_require_vdesk()` 都改走它。
- `show_actlog`：modgen 运行时是否自动拉起置顶日志窗 —— `show_actlog()`：env `MWCE_SHOW_ACTLOG` 优先；`modgen.py` 新增 `_ensure_actlog_viewer()`：`OpenMutexW("Local\\Doubao_ActLogViewer")` 判单实例 → `subprocess.Popen([powershell.exe, -NoProfile, -ExecutionPolicy Bypass, -WindowStyle Hidden, -File tools\actlog_viewer.ps1])`。
- `config.example.json` 同步新增：`vdesk` / `show_actlog` / `vdesk_user` / `vdesk_password_dpapi` / `vdesk_blank_password` 及 `_说明`。

### 安装器文件

- `installer\mwce.iss`：`AppId={{6C1F7D2A-9B54-4E0F-A3E1-2D7C8B9A6F10}`；`DefaultDirName={localappdata}\Programs\MWCE`；`OutputDir=..\dist`；`OutputBaseFilename=MWCE-Setup-{#MyAppVersion}`；`lzma2/max` + `SolidCompression`；语言 `ChineseSimplified.isl`；`[Files]` = `build\stage\*` + `install_config.ps1`/`detect_gamedir.ps1` 到 `{tmp}` `dontcopy` + `uninstall_cleanup.ps1` 到 `{app}\installer`（**卸载阶段不能用 `ExtractTemporaryFile`**，会抛「Cannot call ExtractTemporaryFile function during Uninstall」→ 只能安装时随 [Files] 装进去）；任务：`vdesk`/`showlog`（checkedonce）、`blankpwd`（unchecked）、`desktopicon`（checkedonce）、`startupicon`（unchecked）。
- 向导 `[Code]`：`GameDirPage`（`TInputDirWizardPage`，默认值来自 `detect_gamedir.ps1` 写 UTF-8 BOM 文件 → Inno 用 `LoadStringsFromFile` 读：**`LoadStringFromFile` 到 `AnsiString` 会把中文路径读成乱码**）；`OwidPage`（`TInputQueryPage`，列出 `%APPDATA%\miniworddata*\data\w<数字>`；注意 `TInputQueryPage` 没有 `SubCaption` 属性，副标题要在 `CreateInputQueryPage` 构造时传）；`PythonPage`（`CreateInputOptionPage(..., True, False)` 6 参）；`PwdPage`（两个密码框）。`NextButtonClick` 校验（目录存在 / 含 exe 否则询问；owid 纯数字；两次密码一致；`WizardSilent()` 时直接放行）；`CurStepChanged(ssPostInstall)`：把密码写 `{tmp}\mwce_setup_pwd.txt`（**不走环境变量**）→ 调 `powershell -File install_config.ps1 -AppDir {...} -GameDir ... -Owid ... -Vdesk -ShowLog -PythonMode auto|install|skip -PasswordMode user|blank|skip -AllowBlank -PasswordFile ... -ResultFile {app}\install_result.txt` → 读结果弹窗。**静默安装时 `MsgBox` 会阻塞**（`/SUPPRESSMSGBOXES` 不压普通 `MsgBox`）→ 全部换 `SuppressibleMsgBox(..., 默认按钮)`。
- `installer\install_config.ps1`：写/合并 `config.local.json`；token 占位符 → 随机 32hex 写 `third_party\mwrc-main\config.json` 并同步 `inject\mwrc_connect.json` + `%USERPROFILE%\mwrc_inject\mwrc_connect.json`（`script` 写绝对路径）；拷 `inject\{InjectorAPC.exe,MwrcLoader_mm.dll,inject.lua}` 到 `%USERPROFILE%\mwrc_inject`；密码 `LogonUserW` 校验 + `ProtectedData.Protect(CurrentUser)` → `vdesk_password_dpapi`；`blank` 模式可选改 `LimitBlankPasswordUse=0`；Python 探测（`MWCE_SETUP_PYTHON` → 注册表 PythonCore → `py -0p` → PATH，限 3.11~3.13 排除 WindowsApps）→ 缺则 `Install-Python313`（winget machine scope → 华为云镜像 / python.org 静默 `InstallAllUsers=1 PrependPath=1`）；建 `.venv` + `pip install -e mwrc-main -e miniworld-mcp-main pillow`；验证用 `importlib.metadata.version('miniworld-mcp')`（**miniworld-mcp 是 mwrc 的 Lua 插件包（`src/lua/*.lua`），Python 里没有 `miniworld_mcp` 模块**，`import miniworld_mcp` 必失败）。
- `installer\uninstall_cleanup.ps1`：WinForms 勾选窗 4 项（默认全勾）① 配置与日志 ② 注入文件/临时/计划任务 ③ 豆包 Skill 目录（`.user_skills\{miniworld-ce,mini-world-console}` + `.skills\`）④ 快捷方式/开机自启（`MWCE*.lnk`、`AI 操作日志*.lnk`）；参数 `-Silent`（不弹窗全删，卸载器 `UninstallSilent()` 时传）/ `-Keep config,inject,skills,shortcuts`（调试）；**总是先删** `.venv` 与 `__pycache__`；② **只删 `%USERPROFILE%\mwrc_inject` 里 MWCE 写入的 4 个文件（目录空了才删目录，里面其它文件不动）**；退出码 0=全删 / 3=有保留 / 2=取消。卸载器 `InitializeUninstall()` 传 `-Silent`（静默时）；`CurUninstallStepChanged(usPostUninstall)`：没保留项就 `DelTree({app})` 整棵删。
- `installer\detect_gamedir.ps1`：探测迷你世界目录（运行中进程 `MiniGameApp/MicroMiniNew/miniworldLauncher` → 卸载注册表）写 UTF-8 BOM。
- `installer\build.ps1`：`*.ps1`/`mwce.iss` 转 UTF-8 BOM → PS 5.1 语法解析器自检 → `robocopy` stage 到 `installer\build\stage`（排除 `.git/dist/installer/build/decrypted/venv/.venv/__pycache__/logs/node_modules`、`config.local.json/*.pyc/*.log`）→ 安全检查（stage 里有 `config.local.json` 或 `vdesk_password_dpapi` 密文就拒绝打包）→ `ISCC /DMyAppVersion=... /O<repo>\dist` → 打印大小/SHA256。`.gitignore` 加 `dist/`、`installer/build/`。

### 实测（2026-12-27）

- 构建：ISCC 6.7.3 编译成功，`dist\MWCE-Setup-1.0.0.exe` ≈ 2.96 MB（425 个 stage 文件）。
- 静默安装到临时目录：`MWCE-Setup-1.0.0.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=<temp> /NOICONS /TASKS="vdesk,showlog"` → exit 0（首次 70 s，含 venv+pip；二次覆盖安装 18.5–30 s 复用 venv）；`install_result.txt`：`game_dir`（中文路径正确无乱码）OK、`vdesk=True`、`show_actlog=True`、token 随机生成并同步三处、注入目录就绪、pip 成功、`venv 依赖验证通过（ok 3.2.0 2.0.1）`。空密码 LogonUser 1326 → 只 WARN 不失败。
- 静默卸载：`unins000.exe /VERYSILENT` → exit 0（4.6 s）：安装目录整棵没了、`%USERPROFILE%\mwrc_inject` 4 文件删掉（其它文件保留）、两个 Skill 目录删掉、`%TEMP%\mwce_vdesk` 删掉。测试后已把备份的 4 个注入文件与原 Skill 目录恢复回原状态。
- 坑记录：① Inno「PrivilegesRequired=admin 但用了 localappdata/userstartup」只是 Warning；② Inno Pascal 无 `faDirectory` 常量（`TFindRec.Attributes` 判目录用 `and $10`）；③ `FindFirst(FileName, FindRec)` 只有 2 参；④ `CreateInputOptionPage` 必须 6 参；⑤ 静默安装 `NextButtonClick` 仍会被调用 → 用 `WizardSilent()` 放行 + `SuppressibleMsgBox`；⑥ 中文 `-GameDir` 传给 `install_config.ps1` 经 `Exec` 的 Unicode 命令行无问题。

---

## ㉔ 2026-12-27 · MWCE 1.1.0：《冰封末日》工具反馈全修（P0×3 / P1×6 / P2×5）

> 反馈原文：`…\chats\2026-12-19\new-chat\冰封末日\docs\MWCE工具反馈_2026-12-27.md`。反馈里的测试环境：世界 83478407011239（冰封末日mod）、主控脚本 c77208337060805907599349、UI 脚本 c77208761747172136079801、热量工作台 UI `7720876136062507943-9800`、玩家 UIN 1422646183、游戏 1.62.0.0(176625)、vdesk session 6、窗口 1296×759（客户区 1280×720，左上 312,160）。

### 改了什么

**P0-1 会话语义（`modgen\modgen.py` `session_info()`、`scripts\mwctl.py` `session_status()`）**
- 旧逻辑：`vdesk = (cur == vsid)` → 从主桌面（session 1）调时游戏在 vdesk（session 6），`cur != vsid` → 误报 `vdesk:false, downgraded:true` + 「会话降级」警告。**实际 git 里 `vdesk` 该看的是「游戏在不在子会话」**。
- 新：`in_vdesk_session = vsid and cur == vsid`；`game_in_vdesk = vsid in gs`；`vdesk = in_vdesk_session or game_in_vdesk`；`downgraded = (not vdesk) and bool(gs)`；`session` 报 runner 会话：`_port_owner_session(11460) or vsid`（netstat -ano 找 11460 监听 PID → `_proc_session_id`（psutil 拿不到就用 `NtQueryInformationProcess` 的 `ProcessSessionInformation`）），另给 `caller_session`（自己当前会话）。`main()` 的 out 里 `out.setdefault("caller_session", …)`。
- `mwctl.session_status()` 加 `game_in_vdesk`，`downgraded = not in_vdesk and not game_in_vdesk and bool(gs)`。
- 实测（session 1 调、游戏在 vdesk 6）：`{'session': 1, 'caller_session': 1, 'vdesk': True, 'vdesk_session': 6, 'game_sessions': [6], 'downgraded': False}`。

**P0-2 mwrc 端口占用（`mwrc\start.ps1`）**
- 新增 `-KeepForeign`；新增读 `third_party\mwrc-main\mwrc\__init__.py` 的 `__version__`（2.0.1）；新增 `Get-PortOwner`（`Get-NetTCPConnection -State Listen -LocalPort 11460` → `Get-CimInstance Win32_Process` 取 Name/ExecutablePath/CommandLine）与 `Test-IsOurMwrc`（路径或命令行以 `$mwrcMain` 开头）。
- 11460 被占：属于本安装目录 → 打印 `already listening on 11460 (pid=...; 属于本安装目录)`；非本目录 → 打印占用者（pid / 进程名 / 路径）→ 默认 `Stop-Process -Force` 等端口释放后用本目录的 mwrc 重启（`-KeepForeign` 则不杀不复用）。根除「旧 mwrc 占着 11460 → 注入后 minigameapp 闪退」。

**P0-3 vdesk 环境变量透传（`tools\vdesk\vdesk.py`）**
- 新 `_ENV_SKIP={"MWCE_VDESK_PASSWORD"}`、`_passthrough_env_lines()`（收 `MWCE_*` / `MINIDIVE*` / `MODGEN_OP`；值含换行的跳过；`set "K=V"`）；`cmd_mwctl` 与 `cmd_run` 生成的 `.cmd` 在 `set MWCE_VDESK_INNER=1` 后写入（`cmd_run` 另保留 `PYTHONUTF8=1`）。原因：计划任务（SYSTEM→`WTSQueryUserToken`→`CreateProcessAsUser`）用用户默认 env block，不继承父进程环境。

**P1-1 viewer 不再弹在子会话 + 无黑框**
- `modgen.py` `_ensure_actlog_viewer()`：`MWCE_VDESK_INNER=1` 或 `_vdesk_state_session()` == 当前会话 → return；`main()` 在 `world` 转发前先调一次（主桌面 session 1 拉起）。
- `tools\vdesk\vdesk_launcher.cs`：`STARTUPINFO` `dwFlags=0x1`(STARTF_USESHOWWINDOW) + `wShowWindow=0`；`flags = (env!=0 ? 0x400:0) | 0x08000000 (CREATE_NO_WINDOW)`。csc.exe 编译通过。

**P1-2 `mwctl logs` 语义分裂 + OCR MemoryError（`scripts\mwctl.py`）**
- `_safe_resize(img, scale)`：面积 ≤16MP、边长 ≤8192，MemoryError/OSError 时逐级降倍回退原图；`_ocr_lines`/`_ocr_boxes` 改用它（`_ocr_boxes` 坐标除以实际倍率 `used_scale`）。
- `logs` → 真实调试日志：`--grep/--component/--level/--tail/--clear`（`fn=cmd_logs_real`；内部 `_mwce_root_and_modgen()` 找 `modgen.py`，`_mwce_python()` 依次 MWCE_PY → `<here>\..\third_party\mwrc-main\.venv\Scripts\python.exe` → `sys.executable`，执行 `modgen.py logs …`）。**坑：argparse 的 `REMAINDER` 在选项开头会报 unrecognized arguments**，所以 logs 用显式选项而不是透传。
- 旧 OCR 语义改名 `ocr-logs`（`fn=cmd_logs`，`--expect/--timeout/--up ...`）。顶部 docstring、`STATE_ELEMENTS`（“用 ocr-logs 读”）、goal 表同步。短语 `读日志`/`等日志` 仍是 OCR，未改。
- 实测 parser：`logs --grep abc --tail 5 --clear` → `cmd_logs_real`；`ocr-logs --expect OK` → `cmd_logs`。

**P1-3/4 `modgen logs` 子命令 + 时间排序（`modgen\modgen.py`）**
- `_MSG_TS_RE` + `msg_ts_seconds(raw)` 解析消息里 `[(HH:MM:SS.mmm)]`；`flatten_log(lg)` 加 `ts`/`group_timestamp`，稳定排序：有时间戳的按 `ts` 升序在前，无时间戳保持原序垫后。
- `cmd_logs(b,args)`：`read_debug_log {"limit":500}`（ToolError → `{"ok":False,"error":…,"hint":"游戏内调试日志没开…"}`）；`--component` 匹配 cmp_name/cmpid 子串；`--grep` 匹配 message 或 `entry_text(e)`（含 param）；`--level` print=1/warn=2/error=3 及以上；`--tail` 默认 50、`0`=全部取最后 N；`--clear` 读完再调 `read_debug_log {"limit":1,"clear":True}`；输出 `{ok,debug_enabled,total_groups,total_messages,matched,returned,tail,cleared,entries:[{time,level,cmp_name,cmpid,script_type,message,param}]}`。
- parser 加 `logs` 子命令；`main()` `elif args.cmd == "logs": out = await cmd_logs(b,args)`；`_modgen_summary` 加 `logs` 分支。单测排序：`['B1 12:00:01.500','A2 12:00:02.000','A3 12:00:03.000','boom']`。

**P1-5 `mwctl` help / `click --interact` / key 别名**
- `mwctl.py main()`：argv 里有 `-h/--help` → 本地 `build_parser().parse_args(argv)` 打印后 return（不转发 vdesk）。实测 `mwctl --help` rc=0 输出完整子命令（含 logs/ocr-logs）。
- `click` parser 加 `--interact`；`cmd_click` 开头 `if args.interact: args.right=True; args.allow_captured=True`；捕获态拒绝文案改为教 `cursor release` / `--ensure-cursor` / `--interact`。`--interact` = `--right --allow-captured`。
- `mwctl.py`：`VK.update({"backquote":0xC0,"backtick":0xC0,"grave":0xC0,"tilde":0xC0})`；`vk_of` 支持 `0x..` 十六进制与纯数字。
- `vdesk.py` `VK_NAMES` 加 `"` / backquote / backtick / grave / tilde / backspace / capslock / pageup / pagedown / pause / `-` `=` `,` `.` `/` `;` `'` `[` `]` `\` 等；`_vk` 增加 `s.isdigit()` 十进制。实测 `_vk("backquote")/_vk("`")/_vk("0xC0")` 均 `0xC0`。

**P1-6 `modgen world aim X Y Z`（`modgen\modgen.py`）**
- 非 mwctl 子命令。
- `_read_player_pos_md()`（minidive `player_pos()`，`asyncio.wait_for` 8s）→ `target_yaw=atan2(-dx,dz)`、`target_pitch=atan2(dy,horiz)`（MC 约定 yaw=0 朝 +Z、+90 朝 -X；pitch 正=抬头）→ 相对 `--cur-yaw/--cur-pitch` 求 delta → `mvx=round(dyaw/k)`、`mvy=round(-dpitch/k)`（k=`--deg-per-px`，默认 0.15）→ 非 dry-run 时 `_mwctl("relmove", str(mvx), str(mvy), "--steps", …)`。
- 参数：`--eye 1.62 --cur-yaw 0 --cur-pitch 0 --deg-per-px 0.15 --steps 8 --dry-run`。输出 `{ok,player,eye,target,dist,target_yaw,target_pitch,delta_yaw,delta_pitch,relmove,deg_per_px,applied,mwctl,note}`。读不到当前视角（无相机 API，`Actor:GetRotation` 不存在）→ 只能传参或 dry-run。
- **未在真游戏验证**。

**P2**
- ① **`run --keep-pos`**：`_read_player_pos_md(timeout=8.0)` + `_set_ugc_player_pos(b,pos)`（`b.ugc(code, name="modgen_keep_pos")`，Lua：`local P=Player; local u=P:GetHostUin(); Actor:SetPosition(u,x,y,z)`）。`do_run(keep_pos=False)`：点 `runModel` 前（fixwin 后）存坐标 → 进试玩后（4.5 节 `release_cursor` 前）写回，结果记 `rep["keep_pos"]`。`add_run_args` 加 `--keep-pos`；`cmd_run` 透传。
- ② **`tools\lua_ugc.py`（新建）**：仿 `tools\lua.py`，`exec_lua {"mode":"ugc","code":code,"name":name}`（**ugc 不要 confirm，带 name**；global 版才要 confirm）；`-e/-e code`、`--name`、`--out`；actlog 埋点 `lua_ugc`/`exec_lua_ugc`；`URL=os.environ.get("MW_MCP_URL") or "http://127.0.0.1:11460/mcp"`。py_compile 通过。
- ③ **`references\lua-api.md` §8**：见该节（`Actor:GetPosition(u)` 返回 3 个数字不是表；`World:GetAllPlayers` global nil；`Actor:GetRotation` 不存在；`Player:GetHostUin()`/`Actor:SetPosition`/`Backpack:AddItem` 在 ugc 可用；脚本日志 `[(HH:MM:SS.mmm)]`；触发器 message 是模板、实际值在 param）。
- ④ **`world box` 自动分块**：去掉 `> --max` 直接报错；`chunk=max(512,args.max)`，`--chunk-limit` 默认 65536，超出返回 `{ok:False,error:"区域太大…",size,hint}`；逐块 `md.read` 汇总直方图，输出多 `chunks`。
- ⑤ **`cmd_state` 玩家坐标**：加 `--owid`（默认 DEFAULT_OWID，`0`→None）；仅当 `--with-world` 或 `_proc_session_id() in _game_process_sessions()` 时 `_world_brief()`（minidive player_pos/status/world_info，8s），否则 `player=None` + `player_note`；失败给 `player_error`。
- ⑥ 文档：`SKILL.md`（E 节 mwctl 命令块 + 两套 click 坐标对照表 + start.ps1 端口占用 + vdesk 环境透传/无黑框 + lua_ugc.py）、`references\mwctl-readme.md`「v1.1 变更」节、本 NOTES ㉔、README ㉔、`mwrc\README.md` 补升级说明。

### 验证（2026-12-27）

- 语法：`py_compile` modgen.py / mwctl.py / vdesk.py / lua_ugc.py 全 rc=0（曾有一条 `Local\ ` 的 SyntaxWarning，已改 `Local\\ `）；PowerShell AST 解析 `start.ps1` 0 errors、BOM EF BB BF；`csc.exe` 编 `vdesk_launcher.cs` rc=0（临时产物 `%TEMP%\mwce_launcher_check`）。
- 冒烟：排序用例、argparse（`logs --grep/--tail/--clear`、`ocr-logs --expect`、`click --interact`）、`vk_of/_vk`、`_passthrough_env_lines`、`session_info` 均过。
- **未做**：真游戏 / 真 mwrc / vdesk 端到端（打包时游戏与 mwrc 未运行）→ `world aim`、`--keep-pos`、`modgen logs`、`start.ps1` 新端口逻辑只过了静态/单元验证。
- Python 路径备忘：仓库里没有 `.venv`，验证用的是已安装目录的 `C:\Users\Roy\AppData\Local\Programs\MWCE\third_party\mwrc-main\.venv\Scripts\python.exe`（有 mcp）；PATH 上的 `python` 没 mcp 但有 PIL（mwctl 用）。
- **安装器 1.1.0 覆盖安装 + start.ps1 实测**（当日 15:27）：
  - 构建 `dist\MWCE-Setup-1.1.0.exe`（2.98 MB，427 stage 文件，SHA256 04CD60F1…0F8）；自动向导覆盖安装（复用 venv，20 s）→ 卸载注册表 `DisplayVersion = 1.1.0`；装上 `tools\lua_ugc.py`、`SKILL.md` v1.1、`modgen.py` 含 `cmd_logs`（行 1216）。
  - `start.ps1` 两条路径真机实测：① 11460 是本安装目录 mwrc 占着 → `already listening on 11460 (pid=12048 ...; 属于本安装目录)` 复用；② 用 `C:\Program Files\Python313\python.exe -m http.server 11460` 冒充外部占用 → 打印 `! 11460 被【不是本安装目录】的进程占着：pid=16784 python.exe C:\Program Files\Python313\python.exe` → `killed pid 16784` → `started (pid 8028, mwrc 2.0.1)`，端口新主人 = 本安装目录 .venv 的 `mwrc.exe --no-hotreload`。**P0-2 端到端通过**。小瑕疵：`started (pid ...)` 那行 `+` 是 PS 拼接数组的显示小毛病（无功能影响）。
  - 坑（安装器 1.1.0 发现）：**升级时若 mwrc 正在运行**（`mwrc.exe --no-hotreload` 从安装目录 `.venv` 起的，pid 14764/14264），`install_config.ps1` 的 `pip install -e` 在卸载旧 `mwrc-console` 时被 `WinError 32 mwrc.exe 占用` 打断 → `mwrc-console` 只剩 `~wrc_console-2.0.1.dist-info`（metadata 丢失，`importlib.metadata.version('mwrc-console')` 抛 `PackageNotFoundError`，`[WARN] venv 依赖验证失败`）。修复：`Stop-Process` 掉旧 mwrc → 删 `site-packages\~*` 残留 → `.venv\Scripts\python.exe -m pip install -e third_party\mwrc-main -e third_party\miniworld-mcp-main` → 重新验证 `mwrc-console 2.0.1 / miniworld-mcp 3.2.0 / pillow 13.0.0` 正常 → `start.ps1` 重启。**升级前先停 mwrc**（`Get-NetTCPConnection -State Listen -LocalPort 11460` 找 pid 杀之）就能避开；安装器本身未改（不属反馈范围）。
  - 已把 1.1.0 的 `SKILL.md`、`references\*`、`scripts\*` 同步到豆包 `.user_skills\miniworld-ce` 与 `.user_skills\mini-world-console`（后者 SKILL.md 的 frontmatter `name:` 保持 `mini-world-console`）。

---

## ㉕ 2026-12-27 · MWCE 1.2.0：少看图 —— `mwctl ocr-roi` / `snap` + UGC 闭环瞄准（`world aim` 重写）+ `world click-block` + 测试规范

**起因**：《冰封末日》开发 AI 的复盘（见 `冰封末日/docs/MWCE工具反馈_2026-12-27.md` 追加段）—— 开发中几十次 `vdesk.py shot` 截图 + 裁剪放大识图，真正必须看图的只有「UI 长什么样、Toast 写了什么、是否被遮挡」；其余（准星相对机器位置、是否进入试玩、Toast 文案、进度百分比、HUD 数值）都应该用结构化信号。三项全做（用户勾选）：① `mwctl ocr-roi` / `snap`；② 瞄准做实（真机实测 API → 重写 `world aim` → 新增 `world click-block`）；③ 测试规范写进 SKILL/文档。

### ① `mwctl ocr-roi` + `snap`（`scripts\mwctl.py`）

- `_design_roi_to_img(g, roi)`：设计坐标（1296×759 参考系）→ 窗口图像素：`k = g["w"]/1296`，`px = ( (roi[0]+bx)*k, (roi[1]+by)*k, (roi[2]+bx)*k, (roi[3]+by)*k )` 取整（bx=8,by=31 为窗口边框）。`_roi_crop_from_snapshot(roi)` 调 `snapshot()` 截当前窗口 → 裁剪；`_roi_eval(lines, expects, greps)` 做 expect AND 判定 + grep 过滤。
- `cmd_ocr_roi(args)`：`ocr-roi X1 Y1 X2 Y2 [--expect S ...] [--grep S ...] [--timeout 8] [--poll 0.4] [--up 2] [--json] [--save F]`；有 `--expect` 时轮询到 `--timeout`；输出 `{ok, roi, px_roi, expect, missing, matched, lines, elapsed, saved, up}`；`--json` 单行 JSON；`--save` 存 ROI 裁剪图；**退出码 0=ok / 1=expect 没等到**。
- `cmd_snap(args)`：`snap 标签 [--roi X1 Y1 X2 Y2] [--dir D] [--json]` → `<PKG>\modgen\logs\snaps\<YYYYmmdd_HHMMSS>_<标签>.png`（标签清洗 `[^0-9A-Za-z_\-\u4e00-\u9fff]→_`、≤60 字；重名加 `_2`）；`--json` → `{ok,path,w,h,roi,px_roi}`。
- parser：`ocr-roi` 放在 `ocr` 后、`snap` 放在它后面（约 2843–2859 行）。
- 单测 `工作文件\脚本\test_mwctl_ocr_roi.py`（mock `snapshot`/`_ocr_lines`）：ROI 换算 k=1 → (108,81,508,231)、k=0.5 → (58,56,258,131)；`--expect` 第 1 次缺词第 2 次命中（轮询生效）`ok=true, matched=["材料不足：积雪×3 → 冰块×1 需要3，你有0"]`；expect 失败退出码 1。全过。

### ② 瞄准做实：UGC API 真机探测（试玩态，`exec_lua mode=ugc`）

探测脚本：`工作文件\脚本\`（`lua_ugc.py -e` 内联 / `probe_*.lua`），输出在 `工作文件\探针输出\`（`probe_cam_keys.txt` = Player 99 / Actor 91 / World 86 个方法名全表；`bfwc_world_script.lua` = 世界组件源码 63292 字节）。

| API | 结果 |
|---|---|
| `Player:GetHostUin()` | ✅ 1422646183 |
| `Actor:GetPosition(u)` | ✅ 3 数字多返回值（脚位，如 -687.25,65,664.25） |
| `Actor:GetEyeHeight(u)` | ✅ 1.42 |
| `Player:GetRayOriginPos(u)` | ✅ 3 数字（≈脚+1.5，±0.03 浮动） |
| `Player:GetAimDir(u)` | ✅ 表 {x,y,z} |
| `Player:GetAimPos(u)` | ✅ **3 个整数 = 准星命中的方块坐标**（编辑器态为空/nil，仅试玩态有） |
| `Actor:GetFaceYaw(u)` / `Actor:GetFacePitch(u)` | ✅ 度。约定：forward.x=-sin(yaw)、forward.z=-cos(yaw)、forward.y=-sin(pitch)；yaw=-180→+Z、yaw=-90→+X；**pitch 正=低头** |
| `Actor:SetFaceYaw/SetFacePitch` | ⚠ 返回 true 并即时改值，**下一帧被相机覆盖**（对玩家无效）→ 不能用来瞄准 |
| `Player:RotateCamera/ResetCameraAttr/ChangeViewMode` | ❌ 返回 true 无实际效果 |
| `Player:SetCameraRotTransformTo(u,{x=0,y=60,z=0})` | ❌ false |
| `Player:SetCameraPosTransformBy(u, …)` | ❌ 报错（内部 Lua wrapper `.../luascript/ugc/framework/services/Player.lua:2639`） |
| `World:GetRayBlock / GetRayLength / GetDirRayDetection / CalcDirectionByYawAngle` | ❌ 各种参数组合都 nil/空；`World.CalcDirectionByCoord` 返回向量表（未深入） |
| `Block:GetBlockID(x,y,z)` | ✅ 任意方块；自定义方块是字符串 `r0_...` |

- 机器坐标（UGC `Block:GetBlockID` 扫 ±8 找到）：CONVERT（热量工作台）`r0_7720874452435327911_9729` @ (-687,64,664)；RESTORE（加热台）`r0_7720872644254096295_9658` @ (-688,64,663)。
- 原型 `工作文件\脚本\aim_probe.py`（venv python）：读状态 → `target_yaw=deg(atan2(-dx,-dz))`、`target_pitch=deg(atan2(-dy,hypot(dx,dz)))`（目标点=方块中心+0.5，眼位=`GetRayOriginPos`）→ `mwctl relmove px py --steps 8` → 读回实测 Δ角/px 更新增益 → 直到 `GetAimPos == 目标`。实测 yaw -93.288/pitch 23.167 一轮 relmove(-98,+120)/steps 8 → aim 命中 [-687,64,664]（yaw -122.76、pitch 55.79，角度误差 13° 仍命中）。
- **灵敏度非恒定**（Windows 鼠标加速）：50px→0.162–0.168°/px；-98px→0.30°/px；+120px→0.27°/px；单步 100px/steps 1 无效（必须 `--steps 8`）。→ 必须闭环自适应（初值 0.165/0.168，每轮 `gx=Δyaw/px`，clamp 0.05–0.8，限幅 160px/轮）。

### ③ `modgen.py` 正式实现（v1.2.0）

- `LUA_AIM_STATE`：一条 ugc Lua 读 uin / 脚位 / 眼位 / yaw / pitch / `Player:GetAimPos` / `Block:GetBlockID(aim)` → `|` 拼接（`NOUIN` / `ERRPOS:` / `ERRYAW:` / `ERRPITCH:` 错误前缀；aim 为空时写 `nil`）。
- `ugc_aim_state(b)`：`b.ugc(LUA_AIM_STATE, name="modgen_aim_state")` → 解析 returns[0] → `{uin,pos,eye,yaw,pitch,aim,aim_block_id}`。
- `aim_to_block(b, tx,ty,tz, rounds=8, deg_per_px=0.165, steps=8, max_step=160, settle=0.35, dry_run=False)`：每轮算 `_aim_errors`（t_yaw/t_pitch/e_yaw/e_pitch/dist）→ **`st["aim"] == target` 立即 ok/hit=true 返回** → `px=round(e_yaw/gx)`、`py=round(e_pitch/gy)` → 限幅 → `_mwctl("relmove", px, py, "--steps", steps)` → sleep settle → 重读 → `dyaw=wrap180(new-old)`、`dpitch`；`|px|≥6 且 dyaw·px>0` 才更新 `gx=clamp(dyaw/px,0.05,0.8)`（pitch 同理）→ 记录 history[round]: `{round,yaw,pitch,err_yaw,err_pitch,aim,px,py,dyaw,dpitch,after_aim,gain,result}`。轮次用完：aim 为空 → 「不在试玩态」hint；否则「转了 N 轮没命中」hint（遮挡/超距/增益漂移）。`dry_run` 只读状态 + 算第一轮像素不动鼠标。
- `cmd_world_aim(b,args)`：`world aim X Y Z [--rounds 8] [--deg-per-px 0.165] [--steps 8] [--max-step 160] [--settle 0.35] [--dry-run]`；**1.1 旧参数 `--eye/--cur-yaw/--cur-pitch` 仍接受但忽略（help=SUPPRESS）**；`out["via"]="ugc"`。
- `cmd_world_click_block(b,args)`：`world click-block X Y Z [--button left|right] [--rounds 8] [--deg-per-px 0.165] [--steps 8] [--max-step 160] [--settle 0.35] [--wait 0.8] [--expect-log S ...] [--no-aim] [--dry-run]`：
  1. 先 `aim_to_block`；没命中 → `{ok:false, stage:"aim", error, hint}`；`--dry-run` 到此返回 ok=true。
  2. 有 `--expect-log` 时先 `read_debug_log {"limit":1,"clear":true}`（清缓存，避免旧日志误判；`logs_cleared`）。
  3. `_mwctl("click","648","391","--allow-captured"[, "--right"])`（`CENTER_DESIGN=(648,391)` = 1296×759 设计坐标客户区中心）。
  4. sleep `--wait` → 再读 UGC 状态 → `after:{aim_pos,aim_block_id,yaw,pitch}`。
  5. 有 `--expect-log`：`read_debug_log(limit=500)` → `flatten_log` → `entry_text`（message+param）逐个 expect 子串 AND → `matched_logs[{expect,hit,count,sample}]` / `missing_logs` / `logs_tail`(最后 12 条)；缺失 → `{ok:false, stage:"expect-log", error, hint, logs_tail}`。
- `main()`：`args.cmd=="world"` 且 `world_cmd in ("aim","click-block")` → 走 `streamablehttp_client(URL)` MCP 会话建 `Bridge` 调 cmd_world_aim / cmd_world_click_block（不再走 minidive）；其余 world 子命令仍走 `open_minidive()`。`_vdesk_forward_world` 不变（整条 world 命令照旧投进子会话）。旧 `cmd_world` 里的 `wc=="aim"`（minidive 算角 + 手传 cur_yaw）整段删除。
- `actlog_zh._zh_world` 加 `aim` / `click-block` 中文摘要分支。
- `modgen.py` 顶部 `import math`。

### 真机验证（2026-12-27，vdesk session 7，冰封末日世界 83478407011239 试玩态，minigameapp pid 15100，mwrc 8028）

- `modgen world aim -687 64 664`（`工作文件\探针输出\aim_test_1.json`）：round 1 即 `aim=[-687,64,664]`、`aim_block_id=r0_7720874452435327911_9729` → `ok=true, hit=true, rounds=1`（上一轮探针已把准星留在目标上）。
- `modgen world click-block -687 64 664 --expect-log 点击机器 --wait 1.0`（`clickblock_test_1.json`）：`logs_cleared=true`、`clicked=true`（click 648,391 → 屏幕 960,551）、`after.aim_pos=[-687,64,664]`、`matched_logs[0].sample="[(16:22:24.494)]Log:  [冰封] 点击机器 kind=convert OpenUIView=true"`、`ok=true`。
- 转偏后多轮收敛（`aim_test_2.json`）：先关 UI（点 X）→ 自动回到 captured `play` → `mwctl relmove 240 40 --steps 8`（yaw -122.76→-18.537）→ `world aim`：
  - round 1：yaw -18.537 pitch 71.406，err(-91.136,-3.241)，瞄准 [-688,64,663]（加热台）→ px=-160,py=-20 → dyaw -57.238 → 增益 [0.3577,0.2316]；转完 aim 已是 [-687,64,664]。
  - round 2：yaw -75.775 pitch 66.774 → 命中（`ok=true, hit=true, rounds=2`）。
- 经验：**关掉带 `openShowMouse` 的 UI（点 X）后游戏自动回到光标捕获态（captured=True, state=play）**，不用再按 `` ` ``；`play_cursor`（UI 开着）时 relmove 不会转视角，aim 前先确认 `mwctl info` 的 state=play。

### 文档 / 版本 / 测试规范

- `SKILL.md`：标题 v1.2、安装包名 1.2.0；§2 world 段改写 aim + 新增 click-block；§E mwctl 命令块加 `ocr-roi` / `snap`；**新增 §G「自动化测试规范（v1.2.0）：少看图——先日志断言，再固定 ROI OCR，最后才看整屏截图」**（① 关键分支自己 print → `modgen logs --grep` / `click-block --expect-log` / `lua_ugc.py` 查状态；② 固定 ROI OCR 断言 `ocr-roi` + 关键节点 `snap`；③ 瞄准/点击走坐标；④ 验收口径 0～2 张回归截图 + 全程日志断言）；文档索引 NOTES 行加 ㉕；frontmatter description 补 ocr-roi/snap、world aim/click-block、测试。
- `references\mwctl-readme.md`：新增「v1.2 变更」节（ocr-roi / snap 参数、输出 JSON、退出码、实测例子 + aim/click-block 要点）。
- `references\lua-api.md`：§8 `Actor:GetRotation` 行改指 §8.1；新增 **§8.1 相机/朝向/准星射线 API**（上面那张表 + 瞄准实操要点）。
- `installer\build.ps1` 默认 `-Version 1.2.0`、`installer\mwce.iss` 默认 `MyAppVersion "1.2.0"`；README 标题/exe 名/㉕ 更新日志。
- 同步：`.user_skills\miniworld-ce` 与 `.user_skills\mini-world-console`（SKILL.md 用各自的 frontmatter name；references\* 与 scripts\mwctl.py 直接覆盖）。
- 已知未查：第一次进试玩时 `minigameapp.exe` 曾崩溃消失一次（重启 + 重新注入后正常；怀疑与编辑器态多次调 `Actor:SetFaceYaw/SetFacePitch` 或加载时序有关，未定论）。

---

## ㉖ 2027-01-01 · MWCE 1.3.0：运行档案 runlog + 虚拟桌面监视窗（能看能点）+ vdesk 队列通道 + P0 修复

> 施工环境：**云主机 Linux（没有迷你世界、没有 Windows）** → 只做了编码 + Linux 可跑的 `tests/test_runlog.py`（8 项全过）；`vdesk_agent.cs` / `vdesk_viewer.ps1` / `mwctl.py`（ctypes.windll）/ `mwrc/start.ps1` **没在 Windows 上跑过**，周末必须按下面「周末验收清单」逐项过一遍再宣布 1.3.0 可用。设计稿见仓库外 `MWCE-1.3.0-运行档案与虚拟桌面监视窗-设计.md`（§4 验收口径、§7 为 1.4.0 候选，未动工）。
>
> **2027-01-01 更新：已在本机 Windows 真机按 ⑦ 清单 1–7 逐项跑完（全过）；真机暴露并修掉 8 处问题（Windows 文件句柄、队列 resp 残留、接管联锁回声误拦、断连不立刻判卡等），详见 ⑧。**下文 ①–⑥ 保留施工时的原始描述，凡与 ⑧ 冲突处以 ⑧ 为准（残留的「未在 Windows 跑过 / 待周末」字样即历史记录）。

### ① `tools/runlog.py`（新建，纯标准库）

- 根：`%LOCALAPPDATA%\MWCE\logs\rounds\`（env `MWCE_RUNLOG_ROOT` 覆盖；`MWCE_ROUND_ID` 强制轮次）。
- 结构：`rounds/<round_id>/{round.json, events.jsonl, run.log, timeline.html, shots/}` + `index.tsv` + `current.txt` + `.runlog.lock`。**长期保留，不自动清理**。
- API：`new_round(meta, round_id=None)` / `close_round(status, reason, round_id=None, note=None)` / `emit(src, cat, msg, level="info", detail=None, dur_ms=None, round_id=None)` / `set_phase(phase, msg=None)` / `heartbeat(phase=None)` / `add_user_hint(text)` / `status_info(round_id=None)` / `format_status(info)` / `render_timeline(round_id=None)` / `read_events(rid, limit=None)` / `rebuild_index()` / `user_hint_file()`。
- 并发：`_Lock()` 短文件锁（msvcrt/fcntl）+ 单次追加写；坏行容错；`emit` 无进行中轮次返回 `{}` 不抛。
- CLI：`new-round [--id --meta --note]` / `emit --src --cat --msg [--level info|warn|error|phase --detail --dur-ms --round]` / `set-phase <phase> [--msg --src]` / `heartbeat [phase]` / `close-round [--status closed|aborted|failed --reason --note --round]` / `status [--json]` / `render [--round]` / `rebuild-index` / `tail [-n 20]` / `hint <text|->`（`-` = 从 stdin 读）。
- **心跳语义（重要）**：`status_info` 里 `last_any` **跳过 `cat=heartbeat`**，心跳单独算 `heartbeat_age_s`；`judge` 只看「最后一条非心跳事件」距现在多久（>30s warn、>60s stuck，running 时）。→ 监视窗每 5s heartbeat 只证明 watchdog 活着，**不会掩盖真正的卡点**。`timeline.html` 也不渲染 heartbeat。`recent` 只取非心跳最后 5 条。
- 单测 `tests/test_runlog.py`（unittest，`python -m unittest tests.test_runlog`）：新轮次/事件/并发 emit（4 进程×100 条 seq 连续）、坏行容错、warn/stuck 判定 + 心跳不掩盖卡点、close_round 清 current + timeline 生成、CLI。**8 项全过**（Linux）；⑧ 新增 `test_agent_dead_marker_judges_stuck` 后 **9 项全过**（Linux + 2027-01-01 Windows 本机）。

### ② `tools/vdesk/vdesk.py`（v1.3.0 改动）

- 顶部新增 `REQ_DIR / RESP_DIR / LIVE_ON / LIVE_JPG / LIVE_JSON`；`send()` 前置 `agent.json` 的 `proto>=2` → `_send_queue`（`req/<19位ticks>_<6hex>.txt` → 等 `resp/<同id>.txt`，超时/异常 `finally` 撤回未处理的 req，避免延后误触发）；老 agent 回退 `_send_legacy`（`cmd.txt/res.txt`）。`_parse_res` 抽出共用。（⑧ 真机补：读完 `resp/<id>.txt` 后立刻删掉，原来只删 req 不删 resp，跑几十条命令 resp\ 就堆几十个文件；`vdesk_viewer.ps1` 的 `Send-AgentCmd` 同样补了删 resp。`cmd_viewer` 拉进程加 `creationflags=CREATE_NO_WINDOW` + `-WindowStyle Hidden`，否则从工具调用 `vdesk.py viewer` 时父 shell 会被挂住直到监视窗关闭。）
- `cmd_start`：stale 识别（ours+Active=已在跑；ours 非 Active / 别人的 Disconnected·Idle·Init → 自动 kill host+logoff+等消失后重建；别人 Active/Connected → 拒绝并提示 `kill-session`）；runlog `new_round`（已有 running 复用；stale running 标 aborted）；`_phase("starting"/"waiting_agent"/"idle")`；host 提前退出/无会话/agent 没起来 → `close_round("failed", …)`；就绪后再核 WTS；`_maybe_start_viewer()`（config `vdesk_viewer` 默认开，`MWCE_VDESK_VIEWER=0` 关，`tools/vdesk_viewer.ps1` 存在才拉，按进程命令行防重复）。
- `cmd_status`：agent alive 旁标 Disconnected/stale 警告；末尾打运行档案一行。
- `cmd_stop`：`_phase("stopping")` → logoff → `_wait_gone(10s)` 轮询 → `close_round("closed","normal")`。`cmd_kill_session`：等消失 + 清 state/agent/cmd/res。
- `cmd_restart`（新）：stop → start。`cmd_viewer`（新）：手动拉起监视窗。
- `cmd_shot`：先删旧图，send 后查 mtime/size，旧帧 → warn + RuntimeError。
- `cmd_mwctl/cmd_run/cmd_exec` 用 `_require_active()`（非 Active 中文 SystemExit + error 事件）。
- `send()` 前置校验子会话 WTS 状态非 Active → 中文 RuntimeError + error 事件（P0-2）。

### ③ `tools/vdesk/vdesk_agent.cs`（重写，v1.3.0；**未编译未实测**）

- `agent.json` 写 `{"pid","session","proto":2,"ts"}`；`ping` → `ok|pong proto=2`。
- **请求队列** `req/*.txt`（按文件名排序）→ 执行 `Do(p)` → `resp/<id>.txt`（原子写：`WriteAtomic` 先 `.tmp` 再替换）→ 删 req；已有 resp 的 req 直接清掉；`quit` 写 resp 后置 `quitFlag`。旧 `cmd.txt→res.txt` 仍保留（兼容老 vdesk.py）。
- `ExecOne`：`Interlocked` 维护 `busy` 与 `lastOpMs`（给监视窗判断「AI 正在操作」）。
- **实时预览线程 `LiveLoop`**：`live.on` 存在且 25s 内被 touch 过 → 每 ≥800ms 抓全屏 → 缩到宽 960（双线性）→ JPEG 质量 55 → `live.jpg.tmp`→`live.jpg` + 原子写 `live.json`（`ts,epoch,sw,sh,w,h,fg,fgpid,cursor[2],busy,last_op,seq,ok`）；live.on 超 25s 没人刷新 → 自动停采。
- 未做（待周末）：在 Windows 用 `csc.exe` 编译（`vdesk.py` 的 `ensure_built()` 会编）、真实子会话里验证 `CopyFromScreen` + 队列 + 预览。

### ④ `tools/vdesk_viewer.ps1`（新建，WinForms，UTF-8 BOM + CRLF；2027-01-01 已在 Windows 真机实测，见 ⑧）

- 单实例互斥 `Local\MWCE_vdesk_viewer`；`TopMost`；1000×830；TableLayout 5 行（状态条 3 行 / 模式条 / 画面 / 按钮+提示 / 最近事件）。
- 状态条：轮次（`current.txt`）｜阶段（events 里最后 `cat=phase` 的 `detail.phase`）｜会话（`state.json.session_id`，没有再退 `agent.json.session`——原稿写成 `state.json.session` 实测显示 `-`，见 ⑧）｜agent（`agent.json.pid` + Get-Process）｜画面帧 `#seq`；bridge（最后 `src=mwrc` 事件 msg 截 42 字）｜心跳（最后 heartbeat 的 age）｜最后事件（age + `[src/cat] msg`）；判定 `[ok|warn|stuck|closed]`（非心跳事件 age，>30/>60s；颜色绿/橙/红/灰）｜手动提示。**agent 不在（子会话断开/被杀）时**：在轮次目录写 `agent_dead` 标记 + emit 一条 `[vdesk/agent][warn]`，判定立刻变红「卡住：agent… 不在了」，不等 30s/60s 阈值（⑧）。
- 画面：`live.json` + `live.jpg`，PictureBox Zoom；**坐标换算** = 显示矩形（按图 w/h 等比居中）→ live 图坐标 → 乘 `sw/w`、`sh/h` 回屏幕像素。
- 模式条：只读（灰蓝）/ 接管（**红底**：`接管中 ● …`；AI busy 或 `last_op<1.5s` → 「AI 正在操作——已拦截」；带「上次: cmd → ok…」）/ 暂停（橙）/ 帧 >4s 未更新警告。**联锁的回声豁免（⑧ 真机补）**：接管发出的每条命令会让 agent 顶 busy/last_op → 之后 1.7s（`OwnEchoUntil`）内 `Test-AiBusy` 直接返回 false，自己连点/连打不会被自己的回声误拦、模式条也不会误闪「已被拦截」；真 AI 在跑时（不是自己刚发的）照拦。
- 接管：`btnTakeover` 进入（agent 不在则拒绝）→ 鼠标左键点击 = `click|x|y|l`、右键 = `click|x|y|r`、按住移动超 6px = `drag|x1|y1|x2|y2|ms(120–1500)`、滚轮（窗体级 MouseWheel；PictureBox 不可获焦）= `wheel|±n`、键盘（KeyPreview，跳过 txtHint.Focused 与 Alt）= `keydown|0xVV` / `keyup|0xVV`（`Keys` 枚举值即 VK）；Esc / **窗口失焦** / **10 分钟无操作** → 退出接管并自动 `keyup` 松开还按着的键。**只读模式不发任何命令**。
- 发送：`Send-AgentCmd` 与 `vdesk.py _send_queue` 同一格式（`[DateTime]::Now.Ticks D19 + '_' + 6hex`），25ms 轮询 resp，2.5s 超时撤回 req。
- 「已手动处理」：`python tools/runlog.py hint -`（stdin 写 UTF-8，`PYTHONIOENCODING=utf-8`）→ `add_user_hint`（events `src=user cat=hint` + `user_hint.txt`）；runlog 不可用则退化为只写 `user_hint.txt`；文本框为空用默认话术。
- 「打开本轮回放」：`timeline.html` 不存在先 `runlog.py render --round` 再 `Start-Process`。
- watchdog：窗体存续期间每 1s touch `live.on`（25s 窗口内保活，agent 才会持续抓帧）；每 5s `runlog.py heartbeat`（不等待、不堆积）；关闭时删 `live.on`。
- 入口：`vdesk.py start` 自动拉起（`_maybe_start_viewer`）；`vdesk.py viewer`；`tools/mwce_home.ps1` 底部新按钮「虚拟桌面监视窗」（原 5 按钮宽度收窄：150/140/104/86/86 + 新 134）；安装包开始菜单也加了快捷方式。
- 已知小坑（周末留意）：PS5 无 `pwsh` 语法校验，靠人工复核；如窗体控件错位/滚轮不触发，优先看 TableLayout 行高与 MouseWheel 焦点。

### ⑤ 命令埋点（`mwctl.py` / `modgen/actlog.py` / `mwrc/start.ps1`）

- `mwctl.py`：`main()` 包装器 — `_load_runlog()` + `_emit_runlog()`（候选路径 `../tools`、`./tools`、`../../tools`）；每条子命令结束（含 `SystemExit`/异常/KeyboardInterrupt）`emit("mwctl","cmd", "mwctl <cmd> 完成|→ 退出码 N[：err]", detail={argv[:20], rc, err}, dur_ms)`；rc 2/3/4 → warn，其余非 0 → error。**不含** `-h/--help`；走 `_vdesk_forward` 的外层不记（内层子会话的 mwctl 会记，避免双份）。
- `mwctl.py` 其它：`cmd_info` 末尾读 `%TEMP%\mwce_vdesk\user_hint.txt` → 打「用户手动提示(user_hint)」行 + 运行档案一行；`classify()` 深藏青底时先看主菜单/大厅亮按钮横条（(650,545)±50 或 (795,270)±50 三点均值≥150）→ `main_menu`（**2027-01-01 真机复核通过**：主菜单 1.62.12.0 实测返回 `main_menu` 不再误报 debug；截图存 `modgen\logs\snaps\20270101_111112_mainmenu_check.png`。像素：mid(600,500)=(31,56,92) 命中深蓝；行 (795,270)=(81,186,241)/(201,112,247)/(170,67,240) 三点均值 169/186/159 全≥150 通过；行 (650,545)=(240,213,111)/(252,231,121)/(189,131,69) 第三点均值 130 没过线——即主菜单现在实际靠 (795,270) 那条探针兜住，游戏换主题时先看这里）；`cmd_info` MemoryError → 中文提示不再裸抛；`launch` 新增 `--timeout`（默认 env `MWCTL_LAUNCH_TIMEOUT` 或 120）/`--no-wait`。
- `modgen/actlog.py`：`log()` 末尾加 `_runlog_emit(tool, entry)` → 双写进 events（`src=ai cat=act`，msg=`"<tool> <cmd>：<zh.title>"`，level 由 ok 决定，dur_ms=ms，detail={tool,cmd,argv[:20],ok}）；`ROOT/tools` 进 sys.path 后 import runlog，任何异常吞掉。
- `mwrc/start.ps1`：`Write-Rl`（找 `modgen\.venv\Scripts\python.exe` 或 PATH python → `runlog.py emit --src mwrc ...`）；埋点：开始、11460 外来占用 warn、仍占用 error、服务已启动/启动失败、bridge already alive、-NoInject warn、找不到 MiniGameApp error、InjectorAPC 退出码（非 0 error）、loader log 尾 3 行（含 fail/error/失败 → warn）、bridge alive、25s 超时 error。

### ⑥ 配置 / 版本 / 文档

- `config.example.json` 新增 `"vdesk_viewer": true`；`_说明` 加 `MWCE_VDESK_VIEWER`。
- 版本：README 标题 v1.3.0（+ 1.3.0 更新节 + 「上游项目与致谢」节：mwrc 链接已核实 `github.com/ReYueY1ng/mwrc`；miniworld-mcp 写「同作者 mwrc-plugins」未给链接；minidive3.0mcp **链接待补**）；SKILL.md 标题 v1.3、§E2 v1.3.0 段、新增 §H「1.3.0 排查顺序」、§6 红线 4 条、§7 NOTES 索引加 ㉖；`installer/build.ps1` 默认 1.3.0；`installer/mwce.iss` MyAppVersion 1.3.0 + 开始菜单快捷方式；`references/mwctl-readme.md` 「v1.3 变更」节。
- **不包含**：1.4.0 候选（测试工位/测试模组/无数字指令协议）只记录在设计稿 §7，一行代码没写。

### ⑦ 周末验收清单（1.3.0，Windows 真机）——2027-01-01 全部通过 ✅（逐项证据见 ⑧）

1. `csc` 编 `vdesk_agent.exe` 成功（`vdesk.py start` 的 `ensure_built()`），`vdesk.py restart` 能重建；`agent.json` 有 `"proto":2`；`vdesk.py state` / `shot` 走队列正常。
2. `vdesk.py start` 后 `%LOCALAPPDATA%\MWCE\logs\rounds\<rid>\` 有 round.json/events.jsonl/run.log；`python tools\runlog.py status` 正常；`vdesk.py stop` 后 `timeline.html` 生成、`current.txt` 清空。
3. 人为把子会话断开（或关游戏窗口）→ 10s 内 `runlog.py status` 与监视窗出现中文「卡在哪」（stuck/warn + 最后事件）。
4. 监视窗自动弹出：1s 内出画面；状态条字段对；`live.jpg` 宽 960；关闭监视窗后 25s 内 agent 停采。
5. 接管模式：变红；点击/拖动/滚轮/按键在子会话生效且换算位置正确（和 `vdesk.py click X Y` 对拍）；失焦/Esc/10min 退出；AI 连续跑 mwctl 时接管输入被拦截并提示「AI 正在操作」；连续运行命令时画面仍刷新。
6. 点「已手动处理」写一句话 → `runlog.py status` 的 `user_hint` 与 `mwctl info` 的「用户手动提示」行都能看到；`timeline.html` 有该事件。
7. `mwctl launch` 正常时等到窗口；`mwctl info` 在大厅不再误报 debug（用真实截图复核 `main_menu` 启发式，误判就把截图存下来重标像素）。
8. 1.4.0 的 8 项验证（设计稿 §7.8：UGC 全量扫描、耗时打点、编辑器态 exec_lua、聊天框数字拦截、测试模组、高空平台/视角/UI 回调、联动契约种子、天气/刷怪锁定）—— 与 1.3.0 无关，另开一轮。

### ⑧ 2027-01-01 Windows 真机验收记录（1.3.0，清单 1–7 全过）

环境：本机 Win11，安装目录 `C:\Users\Roy\AppData\Local\Programs\MWCE`（1.3.0 覆盖安装）；Python 3.13.16、csc v4.0.30319、ISCC 6；子会话为自动登录的子会话（session 2→3→4→5）；本机 Roy 账户为空密码（`HKLM\SYSTEM\CurrentControlSet\Control\Lsa\LimitBlankPasswordUse=0` + `vdesk.py set-password --stdin` 写 `vdesk_blank_password`，旧 DPAPI 密码已清；注意路径在 Lsa 下，Inno 静默安装不勾 blankpwd 任务时不会动它）。

- 静态：`python -m unittest tests.test_runlog` **9/9 过**（含新增 agent_dead 用例）；py_compile 全过；PS 语法解析 0 错；`ensure_built()` 用 csc 编出 `vdesk_agent.exe`（15360B）。
- 清单 1 ✅：start 后 `agent.json={"pid","session","proto":2}`；`vdesk.py state` / `shot` 走 req/resp 队列正常（resp 读完即删，跑完 req/resp 目录 0 残留）；`restart` 两次都成功（session 3→4→5，旧会话 logoff 消失、新 host+agent 起来），从「agent 被杀」状态 restart 也能恢复；已有监视窗时 restart 不重复开窗。
- 清单 2 ✅：start 生成 `rounds/<rid>/{round.json,events.jsonl,run.log,shots}`，`runlog.py status` 正常；stop → logoff 子会话（WTS 枚举消失）→ round.json `status=closed, close_reason=normal`、`timeline.html` 生成（4.7KB，含 user_hint 事件）、`current.txt` 被删。**修**：Windows 上 close_round 在 `with open(current.txt)` 读句柄内 `os.remove` 会 PermissionError 被 `except: pass` 吞掉 → current.txt 永远不清；改成先读字符串、关句柄后再删。
- 清单 3 ✅（模拟「子会话断开」= 杀 agent 进程）：3–4s 内监视窗状态条「agent pid=…@s4 已不在」、模式条警告「画面超过 4s 没更新」、判定红字「卡住：agent pid=…@s4 不在了 @ 11:04:42 —— 看最后一条事件停在哪」；轮次目录写 `agent_dead` 标记 + emit `[vdesk/agent][warn] agent 不在：子会话可能已断开或被杀（…）—— 卡点看最后事件 [vdesk/phase] idle（15s 前）`；`runlog.py status` 同刻 判定 `[stuck] 卡住：agent 不在（子会话可能已断开/被杀；…）`。正常 stop 的 `stopping` 阶段不写标记（不误报）。**口径说明**：原清单写「10s 内 stuck/warn」与阈值（>30s warn / >60s stuck）矛盾——现实现为「agent 断连 → 立刻写 agent_dead 判 stuck；纯粹无事件才按 30s/60s」。
- 清单 4 ✅：start 后监视窗 1–2s 内自动弹出（`_maybe_start_viewer`，按进程命令行防重复）；`live.jpg` 960×540；状态条 轮次/阶段/会话/agent/画面 #seq 全对（修 state.json 键名）；关闭监视窗 FormClosing 删 `live.on` → `live.json` 立刻停更（seq 停在 535，+8s / +26s 都不动），agent 进程仍在。
- 清单 5 ✅（Win32 消息 + 真实鼠标自动化实测）：
  - 进接管：按钮变「退出接管 (Esc)」+ 模式条红底；只读模式下点画面不发命令。
  - 换算对拍：真实点 (760,356)→`click|461|269|l`、再点 (860,420)→`click|711|429|l`、drag (700,330)→(820,400)→`drag|312|205|611|379|459`；与手算期望差 ≤2px（取整），live.json cursor 同步变化。
  - 滚轮：PostMessage `WM_MOUSEWHEEL` +120 / −240 → `wheel|1` / `wheel|-2` 正常返回。
  - 键盘：PostMessage 键 A → 队列顺序执行，上次 `keyup|0x41 → ok|keyup`。
  - AI 忙拦截：后台 `vdesk.py drag … --ms 1500`，期间真实点击 → 模式条「接管中 ● AI 正在操作 —— 你的点击已被拦截…」、「上次」不变、最终 cursor 为 AI drag 终点 (500,500) 而非点击点 → 点击确实没下发。
  - 退出：PostMessage Esc → 回只读条 + 按钮复原；点「打开本轮回放」拉起 Edge 抢焦点 → 失焦自动退接管；10 分钟无操作退出未真等（同一退出函数）。
  - 画面持续刷新：接管期间 seq 一路涨（#372→#471）。
  - **修**：接管自己发出的命令也会顶起 `last_op/busy` → 1.5s 内第二下连点被误拦「AI 正在操作」+ 模式条误闪拦截红字；加 `OwnEchoUntil`（1.7s 回声窗口）后连点两下均通过、模式条正常。
- 清单 6 ✅：WM_SETTEXT 填「游戏窗口已手动切到前台，请重新点击方块」→ 点「已手动处理」→ 文本框清空、提示 `user_hint 已写入 (11:00:53)：…`、事件 `[user/hint]` 落盘（判定由 stuck 恢复 ok）、`user_hint.txt` 更新；`runlog.py status` 的 `user_hint:` 行、`mwctl info` 的「用户手动提示(user_hint):」行、`timeline.html` 里该事件三处都能看到。
- 清单 7 ✅：`vdesk.py mwctl launch --timeout 170`（外层 `vdesk.py mwctl --timeout 200 launch …`，两层 `--timeout` 都得写在 `mwctl` 之后、`launch` 之前）：首跑 75s 超时（启动器还在解压）按 P1-1 给中文提示并清理残留 MicroMiniNew；二跑 72.1s 等到窗口「迷你世界 hwnd=458896」。进主菜单后 `mwctl info`：1296×759 k=1、会话 session=5 vdesk=True、界面状态 `main_menu`（不再误报 debug）、user_hint 行、运行档案行都在。像素复核见 ⑤ 与 `modgen\logs\snaps\20270101_111112_mainmenu_check.png`。
- 安装包：2027-01-01 含 8 处修复重建 `dist\MWCE-Setup-1.3.0.exe`（3.03 MB，SHA256 见该次提交说明）并 `/VERYSILENT` 覆盖安装：`install_result.txt` 全部 [OK]（静默没勾 blankpwd 任务只给空密码 WARN，不动机器已有 Lsa 策略），装后 8 个改动/带修复文件与仓库哈希一致、`config.local.json` 保留（vdesk=true / vdesk_blank_password=true / owid / game_dir / minidive_root / show_actlog / vdesk_user）；用新装文件 `vdesk.py restart → status → stop` 冒烟过（session 6 host_pid=13836 agent_pid=1172 proto 2 → 注销、轮次 20270101-111640 closed/normal 含 timeline.html、current.txt 已删、游戏与监视窗进程无残留）。
- 已知小尾巴（不影响验收）：① 空密码回环依赖 Lsa 下 `LimitBlankPasswordUse=0`（实验性），改回密码要 `vdesk.py set-password` 并建议把策略改回 1。② 监视窗的输入框 / user_hint 提示标签宽度撑到 1744px 超出窗体（Anchor 拉伸残留，纯外观）。③ 轮次 running 但空闲 >60s 无事件判定也会变红 stuck（设计如此，靠 `agent_dead` 区分「断了」还是「只是空了」）。④ 首次启动器更新/解压较久（~1–2 分钟），launch 超时别给太小。⑤ （已修，见 ㉗ 收尾 #90）游戏加载画面（进度条 8%…）当时被 `mwctl state` 也判成 `main_menu`；1.4.0 已新增 `loading` 状态并标定。
- **真机修复 8 处（均已并入本提交）**：① `tools/runlog.py` close_round Windows 句柄坑；② `tools/vdesk_viewer.ps1` 会话读 `state.json.session_id`（回退 `agent.json.session`）；③ `tools/vdesk/vdesk.py` `_send_queue` 读完删 resp；④ `tools/vdesk_viewer.ps1` `Send-AgentCmd` 读完删 resp；⑤ `tools/vdesk_viewer.ps1` `Test-AiBusy` 回声窗口 `OwnEchoUntil`（1.7s，`Invoke-AgentInput` 发送后打点）；⑥ `tools/vdesk_viewer.ps1` `Update-Status`：agent 不在 → 写 `agent_dead` + emit `[vdesk/agent][warn]` + 判定卡住；⑦ `tools/runlog.py` `status_info`：读 `agent_dead` 立刻判 stuck（带卡点最后事件；judge_text 不重复贴告警本身）；⑧ `tools/vdesk/vdesk.py` `cmd_viewer` 用 `CREATE_NO_WINDOW` + `-WindowStyle Hidden` 拉起，不再挂住父 shell。另 `tests/test_runlog.py` 新增 `test_agent_dead_marker_judges_stuck`（9 项）。

---

## ㉗ 2027-01-01 · 1.4.0 候选八项：真机验证（本机 Win11 · 迷你世界 1.62.12.0(179166)）

> 来源：㉖ 设计稿 §7.8 的 8 项「1.4.0 候选」。环境：vdesk session 7、`minigameapp.exe` pid 5588、mwrc bridge alive、世界 `modgen_test`、`isEditorMode=false` 试玩态。
> **本轮只做验证 + 3 个种子文件（`modgen/testmod.lua`、`tools/chat_contract.py`、`tests/test_chat_contract.py`），没有升版本号、没改 modgen CLI。** 全为真机实测；没证实的都标了「未证实」。

### ① UGC 全量扫描（沙箱 API 面）✅

- 脚本 `scripts\probe_ugc_surface.py`（仓库已有）：编辑器态 / 试玩态各扫一遍，逐命名空间列方法名。
- 结果：**21 个命名空间两份输出逐字节相同（diff=[]）**；试玩态扫一遍 **2.37 s**。
- 方法数：`_G` 1 · `Player` 99 · `Actor` 91 · `World` 86 · `Block` 44 · `Backpack` 44 · `CustomUI` 68 · `GameObject` 9 · `Mini` 52 · `ObjType` 21 · `RoleAttr` 31 · `TriggerEvent` 262 · `KeyCode` 47 · `Item` 46；`Event / Scene / Camera / UI / Math / Vec3 / Vec2` 全是 nil（0）。
- 完整方法名表在开发机 `%TEMP%\v14_probe\surface_editor_compact.txt`（另一份 `surface_editor.json` / `surface_play.json`）。

### ② 耗时打点 ✅（actlog `actions.jsonl` 历史统计）

| 操作 | n | 中位 ms | 最大 ms |
|---|---|---|---|
| `modgen/world box` | 2 | 21038 | 36253 |
| `modgen/run` | 4 | 6234 | 14330 |
| `modgen/world info` | 5 | 6007 | 9452 |
| `modgen/world get` | 2 | 4936 | 7230 |
| `modgen/world click-block` | 1 | 2240 | 2240 |
| `modgen/world aim` | 2 | 845 | 1258 |
| `modgen/check` | 5 | 315 | 349 |
| `modgen/state` | 8 | 216 | 370 |
| `lua/exec_lua`（global） | 3 | 200 | 260 |
| `lua_ugc/exec_lua_ugc` | 21 | 163 | 321 |
| `mwcall/read_debug_log` | 14 | 152 | 183 |

本轮冷启动 / 环境耗时：启动游戏→窗口 56.3 s；主菜单更新 ~70 s；进编辑器 ~40–50 s；`lua_ugc` 单次 ~1.5 s（首调 4.4 s）；`vdesk.py mwctl <子命令>` 每次 5–10 s（每次要起一个计划任务 → 慢；**多步用 `vdesk.py mwctl batch <文本>`** 把「按 enter / 等 0.5 / 打字 … / 按 enter」合成一次调用，短语表见 `mwctl.py PHRASES：按、打字、发键、等、截图`）。
→ 结论：**慢的是「进试玩 / 切世界 / 走 UI 流程」这种重操作（秒~几十秒级）；单条 lua / 日志查询是百毫秒级** → 测试多用 lua_ugc + logs 断言，少走整轮 run。

### ③ 编辑器态 exec_lua ✅

- `isEditorMode=true` 时 `exec_lua(mode=ugc)` 能跑：`Player / Actor / World / CustomUI / Block / Backpack` 都是 table，`Player:GetHostUin()`=1422646183，`Actor:GetPosition(u)`=211.69,71,801.31。
- 与试玩态差异：`Player:GetAimPos(u)` = **nil**（编辑器没准星）、`World:GetGameMode()` = **4**（试玩态 5）；其余同。
- `mode=global`：只有 `World`、`UGCGetInst`、`GetInst`；`Player` / `Actor` = nil。

### ④ 聊天框数字拦截 ⚠ 本机单机没拦

- 试玩本地单机，`mwctl key enter` → `type` → `enter` 依次发 `hello` / `abc` / `abc123` / `12345` / `一二三` / `abc一二三def`：**6 条全部原样抵达脚本**（`event.content` 是原文）。
- 同一条聊天会**同时**发 `PlayerNewInputContent` + `PlayerInputContent` 两个事件（内容一样）。
- 与用户先前「数字基本都被拦」的经验不一致 → 可能拦在联机 / 云端链路（本轮**没测联机**）；契约照样按「字母代数字」设计（不依赖拦截是否发生）。

### ⑤ 测试模组 `modgen/testmod.lua`（组件名 `mwtest`）✅ 部署 + 聊天通道实测通

- 新文件：`modgen\testmod.lua`（仓库 + 安装目录已同步）。部署：`modgen run --script <PKG>\modgen\testmod.lua --name mwtest --keep-playing --timeout 8`。
- 已实测：BOOT 行、`REGCHAT input=true newinput=true`、`ping` / `sky` 往返（见 ⑦）。
- 注册了 10 个事件：PlayerClickBlock / PlayerUseItem / BlockPlaceBy / UIButtonClick / UIButtonTouchBegin / UIButtonTouchEnd / UIBtnClick / UIButtonLongPress / UIGridClick / WeatherChanged → **只有 `PlayerClickBlock` 拿到实机回执**（见 ⑥）。
- ⚠ **工具坑（本轮发现，未修）**：脚本 `print` 的日志在 `read_debug_log` 里分组是 `cmp_name=cmpid="system"`，`modgen run` 按组件 id 过滤 `log_messages` → 抓不到 mwtest 日志，误报 `no_output`（ok=false）；但脚本其实在跑，用 `modgen logs --grep MWTEST --tail N --out x.json` 能读到（`entries[].message` 形如 `[(12:36:57.892)]Log:  [MWTEST] …`）。
- 试验期踩的两个坑：① 首次 `modgen run --keep-playing` 进试玩时玩家是死亡态（试玩不保存上次高空位置，从 150 摔下来）→ 聊天发不出去；`mwctl click 773 599`（继续探险）→ 弹「星星不足」点 X (973,235) → `mwctl click 511 597`（重新尝试）复活后才通。② 试玩里残留 UI `mcp_probe_ui_c`（「状态 HUD」，`openShowMouse=true`）会把游戏置成 `play_cursor`（见 ⑥）。

### ⑥ 高空平台 / 视角 / UI 回调 —— 平台 + 视角 ✅；UI 回调 ❌ 仍未证实

**聊天造平台（sky）✅**：聊天发 `mw c sky f bfa`（= seq 2, sky 5 150）→ `[MWTEST] RSP c OK tp=true pos=~cbc,bfa,iaa placed=~cf skipped=~a size=~f block=~baa` → 解码 `tp=true pos=212,150,800 placed=25 skipped=0 size=5 block=100`（在 (212,800) 上空用 5×5 草方块造平台并传送）。截图 `modgen\logs\snaps\20270101_122410_v14_sky_via_chat.png`。
- 用 `Block:PlaceBlock(101, 212, 150, 802)` 放目标方块 101 ✅（读回 101）。
- 第一次高空平台（lua_ugc 直接造）：截图 `20270101_120505_v14_sky_platform.png`。

**视角（aim）✅**：转回准星态后 `modgen world click-block 212 150 802 --expect-log PlayerClickBlock`：
- aim 收敛：yaw -169.534 / pitch 21.287（目标 -168.668 / 21.791，误差 0.87° / 0.50°），`aim_pos=[212,150,802]`、`aim_block_id=101`、`dist=2.696` → `clicked=true` → `matched_logs: PlayerClickBlock hit=true count=1`：

  `[(12:36:57.892)]Log:  [MWTEST] EV PlayerClickBlock blockid=~bab eventType=Player.ClickBlock eventobjid=~beccgegbid eventworldid=~a msgStr=Player.ClickBlock x=~cbc y=~bfa z=~iac`

  → 解码 blockid=101、eventobjid=1422646183、x=212 y=150 z=802。**脚本侧确实收到 PlayerClickBlock**（1.2.0 验的是工具侧 aim/click 收敛；这次是模组侧事件回执）。

**⚠ 光标态陷阱（本轮新发现）**：
- 试玩里只要有 `openShowMouse` 的 UI 开着，`mwctl info` 就是 `play_cursor (试玩中·光标模式)`、`captured=False` → `Player:GetAimPos` = nil，`world aim` 8 轮 dyaw 全 0（relmove 不转视角）→ aim 失败。
- 本轮那个 UI 是旧探针 `mcp_probe_ui_c`（uiid `7723546609288207271-9363`，画面左上「状态 HUD / HP 80/100 / TAP ME」）。`Player:HideUIView(u, "7723546609288207271-9363")` 返回 **true 但屏幕没变**（前后截图像素差均值 0.86），光标模式没退出。
- PostMessage / SendInput 发反引号（`` ` ``）都没反应（早前纪录里 PostMessage 反引号是有效的；本机 1.62.12 无效）。
- **行得通的是 `mwctl key esc`**：`captured` 立刻 True、`clip=(320,191,1600,911)`、state=`play`（试玩·准星模式）。→ 以后从 play_cursor 回准星态：**先 `mwctl key esc`**。
- 反过来在 `play_cursor` 里用 `mwctl click 757 443`（屏幕上方块 101 的位置）→ **不触发 PlayerClickBlock**（光标点击只走 UI，不进世界）。

**UI 回调 ❌（原始记录）**：`mwtest` 注册了 UIButtonClick / UIBtnClick / UIButtonTouchBegin / UIButtonTouchEnd / UIButtonLongPress / UIGridClick，本轮**没做新的触发实验**（前三轮结论见 §2 缺口2：真 SendInput 点原生按钮能抓 touch_begin、点我们的 CustomUI 按钮不能；fgui 模拟不派发）。要定论还得走「UI 工程脚本 ScriptDev 里 `AddTriggerEvent(UIButtonClick)` + 真鼠标点」或「界面组件触发器 1120001『当前界面任意按钮被点击』」。

**UI 回调补测 ✅（2027-01-01 下午 · 修复轮 · 缺口2 打通）**：

- **错误路线（记录）**：`create_component(kind=script, component_scope="ui")` 能建 ScriptDev（`mwtest_ui_script` c77257040400804648079308，scope=ui），但没绑到 UI 工程 → `modgen run --open-ui` 后只有 mwtest 日志、没有 UIBOOT/UIREG（`modgen logs --grep UIBOOT` 也无）；lua 探 `ComponentsMgr.scriptInfo` 字段与普通组件完全相同，`UIEditorModel` 上也没有 script/bind 方法。
- **官方绑定路径（成功）**：`modgen ui open --uiid 7725703915526413223-9307` → `fgui find text=脚本` 命中 `FGUI_STRATA_PERMANENT/UIEditorNode/QuickBtns/n5`（UI 编辑器顶栏的「脚本」按钮，rect x=220 y=32 104x72）→ `fgui act op=click` 点它 → 自动新建 ScriptDev **「界面组件2」`c77257079871554098319315`**（scope=ui；UI 工程 project.proj 同时更新，mtime 13:32:45）并打开 VisualCode 窗口（`VisualCodeMainViewAutoGen`，自带模板 2864 B）。
- **⚠ 大坑**：VisualCode 窗口开着时会「自动保存完成」，把它的 buffer（模板）**覆盖** MCP 写入 —— `ui-script save` 返回 saved=true、`ui-script get` 也回读到 1024 B 自己的代码，但一进试玩/关窗就被写回 2864 B 模板，表现是 UI 脚本不 boot。
  - 解法：先关 VisualCode —— `fgui find name=VisualCodeMainViewAutoGen` 拿 ref（当次 24057）→ `fgui snapshot ref=... filter=interactive` 找 `closeBtn`（当次 24082）→ `fgui act op=click` 点掉（再 find 为空即已关）→ 再 `modgen ui-script save --uiid ... --script-id c77257079871554098319315 --file <含 UIBOOT 的 lua>`；get 回读 1024 B 确认。
- **代码**（`%TEMP%\mwtest_ui_bound.lua`，已保存进 界面组件2）：`OnStart` 里 `print("[MWTEST] UIBOOT bound")` + `self:AddTriggerEvent(TriggerEvent.UIButtonClick, self.OnUIButtonClick)` + `print("[MWTEST] UIREG click=... err=...")`；`OnUIButtonClick(event)` 把标量字段排序打 `[MWTEST] EV UIButtonClick k=v ...`。
- **真机验证**：`modgen run --script testmod.lua --name mwtest --keep-playing --open-ui 7725703915526413223-9307 --timeout 9 --log-tag MWTEST` → `ok=true`；日志同时出现 `[MWTEST] UIBOOT bound`、`UIREG click=true err=nil`（与 mwtest BOOT/READY 同毫秒 13:37:34.702）→ **UI 打开即启动官方界面脚本**。
- **点按钮**：`fgui find text=确认` → 按钮 `7725703915526413223-9307_4` ref 30128（rect x=680 y=418 w=108 h=42，设计坐标=屏幕内容坐标；窗口内容偏移约 (8,31)）→ `fgui act op=click target={"ref":"30128"}`（simulateClick）→ 日志立刻出现：

  `[MWTEST] EV UIButtonClick CoustomUI=7725703915526413223-9307 CustomUI=7725703915526413223-9307 btnelenemt=7725703915526413223-9307_4 eventType=UI.Button.NewClick eventobjid=1422646183 eventworldid=0 msgStr=UI.Button.NewClick selectuiid=7725703915526413223-9307 uielement=7725703915526413223-9307_4`

  → **fgui simulateClick 能触发官方 UI 脚本的 UIButtonClick**（不需要真鼠标；之前三轮不触发是因为没有绑定 UI 脚本 / 用的是普通世界脚本注册）。字段拼写 `CoustomUI` / `btnelenemt` 是游戏原样输出。
- 结论：**缺口2 已证实可闭环**：官方 UI 脚本（UI 编辑器「脚本」按钮创建并绑定） + `AddTriggerEvent(TriggerEvent.UIButtonClick, fn)` + `fgui act op=click`；UI 工程数据落盘 `%APPDATA%\miniworddata110\data\w83491291913127\customui\userdefault\7725703915526413223-9307\project.proj`。

### ⑦ 联动契约种子 ✅

- 契约三处一致：`modgen\testmod.lua` 头注释、`tools\chat_contract.py` docstring 与单测 `tests\test_chat_contract.py`。
  - 请求（聊天框）：`mw <seq> <cmd> [args...]`；seq 与数字参数 alpha 编码 `0=a 1=b 2=c 3=d 4=e 5=f 6=g 7=h 8=i 9=j -=k .=l`
  - 应答（调试日志）：`[MWTEST] RSP <seq> OK k=~v …` / `[MWTEST] RSP <seq> ERR <msg>`（只有 `~` 前缀的值解码）
  - 事件：`[MWTEST] EV <EventName> k=~<number>|<k>=<string>`
- 工具：`python tools\chat_contract.py encode 2 sky 5 150` → `mw c sky f bfa`；`encode 1 time 23` → `mw b time cd`；`decode "mw b time ce"` → `{"seq":1,"cmd":"time","args":["23"]}`；`parse <日志文本>` 解所有 `[MWTEST]` 行（`parse_kv` 支持 `~` 前缀逗号多段）。
- 单测：`python -m unittest tests.test_chat_contract` → **8 项全过**（首跑挂：argparse `errors=` 参数 + 两处手写期望编码算错，已修）。
- 真机往返：聊天 `mw b ping` → `[MWTEST] RSP b OK pos=~cbclf,hclag,iaalf hours=~i daytime=true biomegroup=~b weather=~b aim=none`；`mw c sky f bfa` 见 ⑥。
- 已复制：`modgen\testmod.lua` → `…\Programs\MWCE\modgen\testmod.lua`；`tools\chat_contract.py` → `…\MWCE\tools\chat_contract.py`。

### ⑧ 天气 / 时间 / 刷怪锁定 ✅（API 层面）

- 时间：`World:GetHours()=8`；`SetHours(12)`→true 读回 12；`SetHours(20)` → `IsDaytime()`=false；`GetDay()=40`。`SetTimeVanishingSpeed(0)` → true，设 12 后等 5 s 仍是 12（**时间冻住 ✅**）；`SetTimeVanishingSpeed(100)` 5 s 内小时整数没变 → 加速未证实（只证实 0=停）。
- 天气：`GetGroupWeather(0..120)` 共 **121 组**（无 nil），默认全 =1；`SetGroupWeather(g, id)`：id=0 → **false**；id 1..6 → true 且读回 = id（1..6 都合法）；已恢复成 1。
- 群系：`World:GetBiomeGroup(x, z)` **两个参数**（传 xyz 三参 / noarg / block 都 nil）；(212,800) 一带返回 1，换位置能出 2。`GetBiomeType` 各种传参都 nil。
- 刷怪规则：`GetWorldCreateMobRule()` → 90 个组的表（组 0 有 31 条、权重和 8036；全表 1208 个 weight 项）。
  - `SetWorldCreateMobRule({})` → true 但**不生效**（读回仍 90 组）。
  - 深拷贝把每条 `weight` 置 0 → `SetWorldCreateMobRule(mod)` → true，读回组 0 权重和 = 0；把备份表传回 → true，读回 8036 **恢复成功** → **锁刷怪 = 全 90 组权重清零**（`testmod.lua` 的 `moblock on/off` 就这么写，内存里留一份 `mobBackup`）。
  - `SetMobSpawnDensity(a)` 单参 → false；`(a,b)` 两参 → true（没 getter，语义未证实）。
- `debug` 表在 UGC 沙箱不可用（nil）。

### 本轮改动 / 遗留

- 新增（未进 1.3.0 包，随本提交进 main）：`modgen/testmod.lua`、`tools/chat_contract.py`、`tests/test_chat_contract.py`；`references/NOTES.md` 本节；`references/lua-api.md` §8.2 / §8.3；`SKILL.md` §I + 文档索引 ㉗。
- 没做的（下一步）：
  - ~~① `modgen run` 的日志过滤（cmpid=system 坑）未修~~ → ✅ 修复轮已修（见下）
  - ~~② 聊天契约还没接进 modgen CLI~~ → ✅ 修复轮已接（`modgen chat`，见下）
  - ~~③ UI 回调仍未证实~~ → ✅ 修复轮已证实（见 ⑥ 补测）
  - ④ 联机链路的数字拦截：仍未测（本机只有单机环境，留作已知未测）
- 世界残留：`modgen_test` 里现挂着 `mwtest`（script，世界挂载）、`世界组件1`（trigger）、`界面组件1`（trigger，attached=false）；已删 `ui_rt2`、`mwtest_probe`。玩家在 (212,150,800) 高空平台（平台/方块不跨试玩保存，下次进试玩前注意复活位）。

### 修复轮（2027-01-01 下午）：收 ㉗ 尾巴（#82 / #83 / #84）

**① `modgen run` 日志过滤坑（#82）✅**
- `modgen.py`：把日志挑选逻辑抽成纯函数 `pick_component_entries(all_entries, display_name, cmp_ids=(), log_tags=())`：
  ① 组件 id / `cmp_name==display_name` 命中；② 没有则从 `is_system_script_entry` 的 system 组条目里按 `log_tags` 做大小写不敏感子串匹配；③ 最后退回 message 含 display_name。`poll_logs(..., log_tags=None)` / `do_run(..., log_tags=None)`；CLI 新增 `--log-tag TAG`（可多次）。
- 真机：`modgen run --script <PKG>\modgen\testmod.lua --name mwtest --keep-playing --timeout 8 --log-tag MWTEST --out %TEMP%\v141_run.json` → `ok=true diagnosis=null log_messages` 3 条（REGCHAT / BOOT / READY）。
- 单测：`tests/test_modgen_logfilter.py` 6 项（stub `mcp` 后 import modgen；覆盖 `is_system_script_entry`、tag 命中/大小写、显式 tag、trigger cmpid 优先、空匹配、`flatten_log` 带 script_type）。

**② `modgen chat` 一条命令发 `mw` 指令并拿 RSP（#83）✅**
- `modgen chat <cmd> [args...] [--seq N] [--timeout 8.0] [--dry-run]`（`async cmd_chat`）：`build_chat` 编码 → `seq` 不给就自动生成 → `mwctl send-chat`（等价 Enter→type→Enter）→ 轮询日志等 `[MWTEST] RSP <seq>` → `decode_chat`；返回 `ok/seq/cmd/args/chat/send/waited_s/status/data/raw/rsp_line/error(/dry_run)`。
- 真机实测：`modgen chat ping` → ok seq=780373 `mw hiadhd ping` sent 0.52s status OK `data={pos=212.5,72.06,800.5, hours=8, daytime=true, biomegroup=1, weather=1, aim=none}`；`modgen chat echo hi` → `data={text=hi}`；`modgen chat --dry-run sky 5 150` → 未发送 `chat=mw hiaeaf sky f bfa`；`modgen chat time 23` → status OK `raw="ok=true hours=~cd daytime=false"` `data={ok=true, hours=23, daytime=false}`。
- `tools/chat_contract.py`：`build_chat` 只对数字参数 alpha 编码、非数字词原样、含空白 raise ValueError；`tests/test_chat_contract.py` +2 项（共 9 项）。
- 单测合计：`python -m unittest tests.test_runlog tests.test_chat_contract tests.test_modgen_logfilter` → **Ran 24 tests OK**；`py_compile` OK。四个改动文件均已同步到安装目录 `%LOCALAPPDATA%\Programs\MWCE\`。

**③ UI 回调再验证（#84）✅** → 见 ⑥「UI 回调补测」。

**本机环境注意（2027-01-01）**：`mwctl ocr-roi` / `scripts\ocr.ps1` 在这台 Win11 上坏了（WinRT 类型加载失败：`Unable to find type [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]`，pwsh 7 与 Windows PowerShell 5.1 都一样）；Read 图片工具当时也间歇性失败 → 改用 `fgui find text=…` / `fgui snapshot` 读节点文字+rect、`fgui act op=click` 点按钮，不依赖截图。

**残留**：`modgen_test` 世界里除旧残留外，新增 UI 工程 `mwtest_ui`（uiid `7725703915526413223-9307`，simple 模板 5 节点，openShowMouse=true）和两个 UI 脚本组件：`mwtest_ui_script` c77257040400804648079308（MCP 直建，**未绑定 UI、不运行**）、`界面组件2` c77257079871554098319315（UI 编辑器「脚本」按钮建，官方绑定，已验证；源码 = `%TEMP%\mwtest_ui_bound.lua` 内容）。（#84 结束时游戏停在试玩态、UI 开着；收尾会退出并停 vdesk。）

---

## ㉗ 收尾 · 2027-01-01 · 1.4.0 七项收尾（#86–#93）

### #86 OCR 修复（WinRT 类型加载失败）✅

- **根因**：本机 `powershell.exe` 被 IFEO（`C:\ProgramData\PowerShellRedirect\pwsh-redirect.exe`）重定向到 PowerShell 7.7.0；PS7 下 `[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]` 类型字面量报 `Unable to find type`，导致 `ocr.ps1` / `mwctl ocr-roi` 全挂。另外 python `subprocess` 直接写 `"powershell"` 可能解析到 pwsh 7（参数集不同 rc=64）。
- **修复**：
  - 新增 `scripts\ocr_winrt.cs`（.NET Framework 4.x 的 WinRT OCR 小助手）；`scripts\ocr.ps1` 检测到 PS7/WinRT 类型不可用时，用系统 `csc.exe` 现场编译到 `%TEMP%\mwce_ocr\ocr_winrt_<hash>.exe` 再识别（输出格式不变，`-Boxes` 一致）。顺手修了 csc 参数拼接的逗号优先级坑。
  - `scripts\mwctl.py` 新增 `_PS_EXE`，固定走 `%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`（不存在才回退 `powershell.exe`），`_ocr_lines` / `_ocr_boxes` 都用它。
- **验证**：主菜单底片 plain 13 行、`-Boxes` 159 行；`mwctl ocr-roi` 真机可用；`ocr_winrt.cs` 同步安装目录（hash `F0C060569C9F`，与仓库一致）。

### #87 README 补 1.4.0 + 致谢 ✅

- `README.md` 升 v1.4.0：补测试模组/契约/`modgen chat`/`run --log-tag`/UI 回调/OCR/收尾修复/安装包条目；致谢补 `https://github.com/ReYueY1ng/mwrc-plugins`（miniworld-mcp 上游），minidive3.0mcp 为本地发布包、无公开链接，按事实注明。
- `SKILL.md` 升 v1.4：安装包名 `MWCE-Setup-1.4.0.exe`；补 `mwctl state` 的 `loading` 与监视窗 `MWCE_TAKEOVER_IDLE_MIN` 说明。

### #88 版本号 + 构建 + 覆盖安装 ✅

- 版本号：`installer\build.ps1` 默认 `-Version 1.4.0`、`installer\mwce.iss` `#define MyAppVersion "1.4.0"`、`tools\runlog.py` `MWCE_VER="1.4.0"`、`SKILL.md` / `README.md` v1.4.0。
- 构建：`powershell -NoProfile -ExecutionPolicy Bypass -File installer\build.ps1 -Version 1.4.0` → `dist\MWCE-Setup-1.4.0.exe`（3.06 MB；SHA256 记在对应 git 提交说明里，避免文档自指）。
- 静默覆盖安装：`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=%TEMP%\install_140.log` → **exit 0 / Installation process succeeded**；装后核对 10 个关键文件（`scripts\mwctl.py`、`scripts\ocr.ps1`、`scripts\ocr_winrt.cs`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`、`modgen\modgen.py`、`modgen\testmod.lua`、`tools\chat_contract.py`、`SKILL.md`、`README.md`）哈希与仓库**全部一致**；`config.local.json` 保留（`vdesk=true` / `show_actlog=true` / `vdesk_blank_password=true` / `vdesk_user` / `owid=83478407011239` 等键均在）。
- 冒烟：新装文件 `vdesk.py restart` → session 10、host_pid 15828、agent_pid 17476；`status` 显示 `Active`、agent alive、轮次 `20270101-144338`；`vdesk.py stop` 注销 session 10 成功；stop 后自动拉起的监视窗进程仍驻留（pid 18092），已手动结束，无游戏/mwrc/host/监视窗残留。

### #89 监视窗小尾巴（宽度 + 10 分钟退接管）✅

- `tools\vdesk_viewer.ps1`：输入框与 `user_hint` 标签去掉会撑爆的 `Anchor Left|Right`，改为 `PnlBottom.Resize` 时 `Set-HintLayout` 显式算宽度（`w-16`）；真机 1000 宽窗体下宽度 968，不再撑到 1744px。
- 接管无操作阈值改为 `$TakeoverIdleMin`：默认 10 分钟；环境变量 `MWCE_TAKEOVER_IDLE_MIN`（分钟，>0）可改，测试用 `0.05`；`TmrStatus` 到期自动 `Exit-Takeover` 并写明分钟数；标题升 v1.4.0。
- 验证：带 `MWCE_TAKEOVER_IDLE_MIN=0.05` 实测约 3 秒自动退出接管；收尾重启的新监视窗不再带该环境变量。

### #90 加载画面标定（`mwctl state` 不再误判 main_menu）✅

- `scripts\mwctl.py`：`STATE_DESC` / `STATE_ALIASES` 新增 `loading`（加载/加载中/加载画面/载入）；`classify()` 新增：
  - 白屏过渡：四点接近纯白 → `loading`；
  - `_warm_yellow_btn()`：主菜单「进入游戏」黄色按钮三点暖黄，是主菜单特异性特征；
  - `_loading_art()`：无黄色按钮 + 左上/右上深蓝夜空 + 中部亮蓝水面（或加载画面插画特征）→ `loading`；
  - 深蓝底分支中主菜单条件收紧为「暖黄按钮」或「行2亮块且右上顶栏亮」，否则 `debug`；末尾兜底也先判 `_loading_art()`。
- 离线回归：`cal_01` / `v14_start` / `v141_resume` 由旧误判变为 `loading`，`cal_02` 等仍为 `main_menu`，其余状态不受影响。
- 真机：冷启动 14:35:08 `mwctl state` 返回 `loading`（截图 `snaps\20270101_143508_after_relaunch.png` 为「检查配置中」加载画面，1.62.12.0）；14:35:33 起轮询返回 `main_menu`；导航主菜单 → hub → 世界列表 → `modgen_test` 编辑模式正常。
- 备注：`vdesk.py mwctl launch` 与外部并发 `mwctl state` 会撞 `%TEMP%\mwce_vdesk\mwctl_out.txt`（WinError 32），launch 完成后单线程轮询。

### #91 测试世界 `modgen_test` 清理 + 持久化 ✅

- 清理内容：5 个脚本/触发器组件、`mwtest_ui` UI 工程、10 个旧探针工程；其中 2 个幽灵 UI（`7723543443897310119-9360/9361`）MCP `delete_asset` 报 NOT_FOUND（meta/data 缺失被判定非 UI 工程），用 `tools\lua.py` global `exec_lua` 调 `UIEditorModelManager:delModOrMapModel(id)`、`:delTotalModel(id)`、`UIProjectLibMgr:DeleteProject(1,id)`、`UgcFileSystem:DeleteDir(...)` 清空记录桶，全部 pcall ok。
- 复查：`modgen state` → `count=0, components=[]`；`modgen ui list` → `total=0, projects=[]`。
- 持久化：用 global Lua `WorldManager:save()` / `:saveToFile()` / `:saveGlobal()` / `:saveGlobalAndPlayers()`（pcall 全 ok）保存后 `taskkill` 旧游戏并冷启动重进 `modgen_test`，再次复查 `count=0` / `total=0`，确认非仅内存态。
- 残留说明：`%APPDATA%\miniworddata110\data\w83491291913127\ugc\scene\prefabs\ui\` 下仍有 `7723543443897310119-9359/9360/9361.uprefab` 与 `.uprefab_temp`（旧探针模板 prefab）；按红线未直接改盘，已不被 `ui list` 引用。
- `%TEMP%` 本轮证据/临时脚本在 #93 收尾时清理（保留 `mwce_ocr`、`mwce_config.local.backup*.json`、运行目录白名单与 `%LOCALAPPDATA%\MWCE\logs\rounds` 长期日志）。

### #92 联机链路聊天数字拦截 ⛔ 未验证（受阻）

- 本机只有单账号 `1422646183`，没有第二账号/第二客户端/联机房，无法验证「另一客户端收到含数字聊天是否被云端过滤」。
- 已知：单机聊天含数字 6 条（`abc123` / `12345` / `一二三` 等）全部原样到达；工具侧契约仍保留字母代数字编码（`0=a…9=j`），`modgen chat` 自动编解码，不依赖联机链路是否放行。

### #93 收尾（文档 + 单测 + 提交推送 + 清理）✅

- 单测：仓库根 `python -m unittest discover -s tests -v` → **Ran 24 tests in 1.109s OK**（`test_runlog.py` 9 + `test_chat_contract.py` 9 + `test_modgen_logfilter.py` 6）。
- 文档：本节 + ㉖⑧ 已知小尾巴⑤修正；README/SKILL 同步；`git commit` + 推送 `origin main`（提交说明含 `MWCE-Setup-1.4.0.exe` 的 SHA256）。
- 收尾状态：vdesk 已停（session 10 注销）、游戏/mwrc/监视窗无残留进程；`%TEMP%` 临时证据已清理。


---

## ㉘ 1.5.0 · 2027-01-01 · 实际使用反馈修复轮（UI 卡死红线 + 13 项痛点/增强）

> 来源：另一对话在《冰封末日》开发中实际使用 MWCE 1.4.0 的反馈。**本轮只做了代码修改 + 离线单测（31 项 OK）**；下表标「待真机」的项目尚未在游戏里实测，下次实机时优先复核。

### P0（已处理，文档红线）
- **UI 编辑器顶栏「脚本」按钮一点就卡死**：拉起 VisualCode → minigameapp 未响应、mwrc 断开。已在 `SKILL.md` 顶部/§2/§F/§I.7/§6 红线用 ⛔ 写死「不要点，界面脚本只走 `ui-script get/save` CLI」。没有去改游戏 UI 入口本身（风险高）→ 待后续确认是否能从编辑器侧禁用。

### P1（已实现，待真机复核）
1. **`ui setcomp --property autoSizeType --value N`**：MCP `ui_set` 不认该属性 → 改走 global Lua `node:SetAutoSizeType(N)`（`UI_ANCHOR_LUA` 模板）；同时支持 `--property textAlign --value '[h,v]'` 调 `node:SetTextAlign(h,v)`；返回 `applied` + `readback`（`_hasAutoSizeType`/对齐等）。其他属性报错时给出 `ui raw-lua` 提示。
2. **`ui get` 警告**：`_hasAutoSizeType:false` 时返回 `warnings[]`（说明对齐可能贴左上角 + 给修复命令）。
3. **短节点 ID 通用**：`ui get/set/setcomp/move/del-node/dup/anchor/style/raw-lua` 的 node/parent/to 参数统一经 `_resolve_ui_node_id`：读 `get_ui_tree` 把 `_12`（或 `12`）补成完整 `<uiid>_12`；完整 ID 直接跳过树查询；找不到/歧义给明确错误。（`img-import --node` 尚未接短 ID）
4. **`modgen run --fresh-ui`**：进试玩后、`--open-ui`/`--send-chat` 之前，对该世界所有 UI 工程调 `Player:HideUIView(u, uiid)`（`hide_all_ui_views`），清掉「试玩自动恢复上次打开的 UI」。结果写 `fresh_ui{ok,uiids,detail}`。
5. **`mwctl ensure-play`**：自动 focus → 关闭可关闭覆盖层（`pause`/`debug` 用 Esc、`confirm` 点确认、`menu` 关菜单）→ 最多 `--retries` 轮 `tap("`")` + `post_key` 直到 `captured=True`。退出码 0=成功 / 2=当前不在试玩（editor/world/...） / 3=在试玩但进不了捕获态（提示自定义 UI 残留走 `--fresh-ui`/`ui test-open --close`）。该命令在 `restore_user_env` 里保持游戏前台。
6. **`world click-block` 遮挡诊断 + 自动站位**：`aim_to_block` 连续 3 轮被同一非目标方块挡住就早停，返回 `blocked_by{coords,block_id}`、`error` 明确写「被方块 <id> 遮挡在坐标 [...]，到不了目标 [...]」；`world aim` / `click-block` 新增 `--move-to X Y Z` / `--stand-offset DX DY DZ`（用 UGC `Actor:SetPosition` 先换站位）；新增 `world stand X Y Z` 单独传送（走 11460 MCP 分支，不是 minidive）。`click-block` 顶层也带 `blocked_by`。
7. **截图/日志旧帧**：`mwctl snap` 截前 `ensure_foreground()`；结果新增 `window_foreground`、`frame_age_ms`、`captured_at`（`--json` 与普通输出都带）；`mwctl logs` 调 modgen 前也先 focus 唤醒（避免失焦暂停/日志不刷新）。
8. **`run --expect` 语义拆分**：结果新增 `deployed` / `deployment_stage` / `phase` / `error_kind`；`expect_missing` 的 message 改为「组件已部署并进入试玩，但 --expect 期望的子串没有出现在该组件的 print 日志里（注意：Chat:SendSystemMsg 聊天栏消息不会进调试日志）」；`_modgen_summary` 明确显示「已部署并进入试玩，但 --expect 断言失败」。
9. **`ui add` 百分比默认值**：数值型 `x/y/width/height` 且没显式写对应 `*IsPer` 时，自动补 `posXIsPer/posYIsPer/widthIsPer/heightIsPer=false`（递归 children）；显式 `*IsPer:true` 不覆盖；返回 `auto_percent_flags`。

### 增强项（已实现，待真机复核）
- **`modgen ui inspect --uiid U`**：遍历树里所有 label，逐个 `ui_node get`，汇总 `labels[]`（hasAutoSizeType/autoSizeType/horizontalAlign/verticalAlign/outlineSize）+ `issues[]`（`autoSizeType_disabled` 带 fix 命令）。
- **`modgen ui style --uiid U --node N [--auto-size] [--align-h] [--align-v] [--font-size] [--outline-size] [--save]`**：autoSize/对齐走 Lua setter，fontSize/outlineSize 走 ui_set，失败写入 `component_errors`。
- **`modgen ui raw-lua --uiid U --node N (--code|--file) [--save]`**：自动 `ResolveModelFresh` + `FindNode`，snippet 里可直接用 `model`/`node`/`R`，返回 `OK\t<ret>` 或 `ERR\t...`。
- **`modgen logs --wait-new / --follow [--interval] [--timeout]`**：先记当前匹配日志签名基线，轮询 `read_debug_log` 只返回新条目；`--wait-new` 超时 `ok:false`/退出码 1；`mwctl logs` 已透传。
- **`modgen state` 区分界面脚本**：每个组件加 `role`（`world_script`/`trigger`/`ui_script`/`unattached_script`），顶层加 `world_component_count` / `ui_script_count` / `ui_scripts` / `component_notes`（说明 attached=false 的 script 是 ScriptDev 界面脚本，正常）。
- **未做**：`modgen play` 组合冒烟命令（进入试玩→隐藏 UI→切准星→走站位→点方块→断言日志→截图）暂未封装，本轮先把组成它的单步命令补齐；`ui inspect` 目前只用 MCP 树+逐节点 get，若 label 数量很大可后续改单次 Lua。

### 验证记录
- `python -m py_compile modgen\modgen.py scripts\mwctl.py` → OK。
- `python -m unittest discover -s tests -v` → **Ran 31 tests in 0.835s OK**（原 24 + 新增 `tests\test_feedback_15.py` 7 项：短节点 ID 解析、add 百分比修正、attrs 兼容+autoSizeType warning、日志新增判定、expect_missing 文案、--move-to/--stand-offset 解析、summary 已部署断言失败）。
- 用安装版 venv Python 核对 `modgen ui/world/logs/run --help` 新子命令/参数均能正常解析；`mwctl.py ensure-play --help` 正常。
- **待真机**：autoSizeType/textAlign Lua 写法（依赖 1.4.0 已证实的 `UIEditorNodeData` metatable 方法）、短节点 ID 树匹配（依赖 `get_ui_tree` 的 id 格式为 `<uiid>_<n>`）、fresh-ui HideUIView、ensure-play 的覆盖层关闭顺序、click-block blocked_by 早停、world stand、logs wait-new、snap 新字段。

### 1.5.0 收尾（2027-01-01）
- 版本号：`installer\build.ps1` 默认 `-Version 1.5.0`、`installer\mwce.iss` `MyAppVersion "1.5.0"`、`tools\runlog.py` `MWCE_VER="1.5.0"`、`tools\vdesk_viewer.ps1` 标题 v1.5.0、`SKILL.md` v1.5、`README.md` v1.5.0。
- 构建：`installer\build.ps1 -Version 1.5.0` → `dist\MWCE-Setup-1.5.0.exe`（3.07 MB；SHA256 记在该次 git 提交说明里，避免文档自指）。
- 首次静默覆盖安装时旧 `mwrc`（PID 2984，运行中）锁住 `.venv\Scripts\mwrc.exe` → pip 报 WinError 32、`venv 依赖验证失败` WARN；停掉旧 mwrc 后重跑 `pip install -e mwrc-main -e miniworld-mcp-main pillow` 成功，清掉残留 `~wrc_console-2.0.1.dist-info`，验证 `import mwrc, mcp, PIL + metadata ok 3.2.0 2.0.1`。
- 修正 `logs --follow` help 文案为「到 timeout 后统一返回（非流式逐条打印）」后重建安装包并二次静默安装（先确认无 mwrc/game 进程）：exit 0、`venv 依赖验证通过（ok 3.2.0 2.0.1）`；9 个关键文件（SKILL/README/modgen/testmod/mwctl/runlog/vdesk_viewer/NOTES/test_feedback_15）哈希与仓库全部一致；`config.local.json` 保留（脚本提示未勾选空密码回环属既有配置，沿用 `vdesk_blank_password=true`）。
- 安装后 CLI 冒烟：用安装目录 venv Python 跑 `modgen ui/world/logs/run --help`、`mwctl ensure-play --help`、`mwctl snap --help` 均 exit 0；新子命令/参数都在。`vdesk.py status` 显示无残留会话（vdesk 未启动）。`user_skills\miniworld-ce` 的 SKILL/NOTES/mwctl 已同步为本轮版本。


---

## ㉙ 1.6.0 · 2027-01-01 · 1.5.0 反馈收尾（剩余 3 项 + logs 真流式）

> 本轮把 1.5.0「未做」清掉：`modgen play` 组合冒烟、`ui add` 默认沿用模板 label 的 autoSizeType、`img-import --node` 短 ID、`logs --follow` 真流式。离线单测 37 项 + **2027-01-01 真机全程验证**（vdesk 子会话 + 迷你世界 1.62.12 + mwrc；测完已清理测试组件/UI 工程并停 vdesk/mwrc）。

### 新增/修改
1. **`modgen play` 组合冒烟**（`cmd_play`）：
   - 状态机：编辑器态（isEditorMode=true）→ fixwin + 清日志 + 点 runModel（8s 未进重试一次，最多 `--enter-timeout` 30s）→ 已在试玩态（false）自动跳过进入；其他状态直接报 stage=state。
   - 进试玩后：默认 `fresh_ui` 调 `hide_all_ui_views`（`--no-fresh-ui` 关）→ 默认 capture 调 `mwctl ensure-play --timeout/--retries`（`--no-capture` 关）→ 有 `--target X Y Z` 时复用 `cmd_world_click_block`（支持 `--button/--rounds/--steps/--max-step/--settle/--wait/--move-to/--stand-offset/--expect-log`）→ 无 target 时可单独 `--move-to` 传送 + `--expect-log` 清缓存等 `--wait` 后断言。
   - 结束：`--shot [TAG]`（默认 TAG=play_smoke）调 `mwctl snap --json`；默认留在试玩，`--back-to-editor` 才 `ensure_editor` 退出。返回 steps[]/entered_playtest/fresh_ui/ensure_play/click_block/shot，失败带 stage/error/hint。
   - 新纯函数 `_match_log_expects`（也在无 target 的 expect 断言里用）。
2. **`ui add` 默认 label 样式**：新增 `--no-default-label-style`（默认启用）。当 `--type label` 或 `--children` 子树含 label 时：
   - add 前读 `get_ui_tree`（`_ui_open_tree` 兜底 open_editor），收集已有 label 的 `ui_node get` attrs，`_ui_pick_label_style(rows, fallback=3)` 选第一个 `_hasAutoSizeType=true` 的 `autoSizeType`；没有就回退 3（`source=template|fallback`）。
   - add 后重新读树，对比 add 前 id 集合找出新增 label；逐个读 attrs，已启用则 skipped，否则走 `UI_ANCHOR_LUA` 的 `node:SetAutoSizeType(N)`，结果写 `default_label_style{autoSizeType,source,from_node_id,from_name,applied_to,skipped,errors}` 并加 note。**注意：改完仍需 `ui save`。**
   - 纯函数：`_ui_type_name`、`_ui_spec_has_label`、`_ui_pick_label_style`。
3. **`img-import --node` 短 ID**：在导入图片前先 `_resolve_ui_node_id` 解析；解析失败直接 `{ok:false,stage:"node",error}`，不浪费图片入库；成功则 `ui_set` 用完整 id，返回 `node`（完整）+ `node_input`（原输入）。
4. **`logs --follow` 真流式**：`_cmd_logs_watch` 每轮发现新条目就 `print(json.dumps({"event":"log","seq":N,"waited":s,..._log_entry_public(e)}, ensure_ascii=False), flush=True)`；结束后主流程仍输出汇总 JSON（新增 `streamed`/`stream_format:"ndjson"`/`stream_note`）。`--wait-new` 非 follow 语义不变。新纯函数 `_log_entry_public`（汇总 entries 与流式事件共用）。
5. 文档：SKILL §2 顶部新增 v1.6.0 提要、`play` 速查、`ui add`/`img-import`/`logs` 说明；README 新增 ㉙ 段落；版本号升 1.6.0。

### 验证
- `python -m py_compile modgen\modgen.py scripts\mwctl.py` OK；`python -m unittest discover -s tests` → **Ran 37 tests OK**（新增 `tests\test_followup_16.py` 6 项：spec 含 label、模板优先/fallback 选择、日志断言匹配、日志公共结构、play 摘要）。
- 安装版 venv Python 跑 `modgen play --help`、`logs --help` 均可解析。

### 1.6.0 真机验证（2027-01-01，vdesk session 16 + modgen_test 世界）
真机跑下来发现并修掉 2 个离线单测没覆盖的问题：
- **`ui_node add` 不认 attrs 里的 `*IsPer` flag**：1.5.0 的「ui add 自动关百分比」只把 flag 塞进 attrs，真机 `ui get` 仍是 true。1.6.0 改为 add 后重读树对比新增节点，再用 `UI_ANCHOR_LUA` 调 `node:SetPosXIsPer/SetPosYIsPer/SetWidthIsPer/SetHeightIsPer(false)`，输出 `auto_percent_applied`。修后实测新 label `_10` 四个 flag 全为 False。
- **`cmd_world_click_block` 只认 `args.coords`**：`modgen play --target` 调它时报 AttributeError；改成 `getattr(args,"coords",None) or getattr(args,"target",None)`。
- 另：`ui add` 的 `ui_node` 调用加 ToolError 捕获（未 `ui open` 时返回 `{ok:false,error,hint}` 不再抛整段 traceback）。

真机结果：
1. `ui create --name mwce_t160 --template hud_status_panel`（uiid `7725770242706365351-9303`）→ `ui inspect` 3 个模板 label 都 `_hasAutoSizeType:false`。
2. `ui add --type label --parent _1`（短父 ID）→ `default_label_style.source=fallback autoSizeType=3`，`applied_to` 新节点 `_9`，`autoSizeType(3)=true`；`ui get _9` 回读 `_hasAutoSizeType:true, autoSizeType:3, horizontalAlign:1, verticalAlign:1, warnings:[]`；`ui save saved:true`。
3. 再 add label `_10` → `default_label_style.source=template`（取到 `_9` 的 3）；`auto_percent_applied` 四项 flags 写入；`ui get _10` 回读四个 `*IsPer=false` + `autoSizeType:3`。
4. `ui img-import --png temp.png --name mwce_t160_icon --uiid <U> --node _3` → 成功；`node` 返回完整 `7725770242706365351-9303_3`、`node_input:"_3"`、`resId:"8_s_1422646183_601286166885576713"`、`idSettled:true`、`applied:["resId"]`、`saved:true`。
5. `modgen play --shot play_smoke`（编辑器态）→ 自动点 runModel（18.49s 内进入，8s 后按原逻辑重试点击一次）→ fresh-ui `HideUIView -> True` → ensure-play `captured=True (0.17s)` → snap 成功；截图确认为试玩/准星态且测试 UI 已隐藏。
6. `modgen play --target 212 71 800 --stand-offset 0 2 2 --shot play_click --wait 0.5`（已在试玩态自动跳过进入）→ 5 轮瞄准命中方块 100 → click 成功 → snap；从编辑器进入的步骤也验证了。
7. 临时部署周期 print 脚本（`MWCE_T160_FOLLOW_TICK` 每 0.8s）→ `modgen logs --follow --grep MWCE_T160_FOLLOW_TICK --interval 0.3 --timeout 3` 真流出 3 行 NDJSON（waited 0.74/1.78/2.47s，seq 1/2/3）+ 汇总 JSON（streamed:3, stream_format:"ndjson"）。
8. `modgen play --target 212 71 800 --stand-offset 0 2 2 --expect-log MWCE_T160_FOLLOW_TICK --wait 0.8 --shot play_expect` → click-block matched_logs count=2，missing=[]，ok:true。
9. 退出：`modgen play --no-fresh-ui --no-capture --back-to-editor` → clicked m2_EditorBackBtn，1.09s 回编辑器；`modgen delete --uiid <c...>` 删测试脚本组件、`modgen ui delete --uiid <U> --confirm` 删测试 UI 工程；`list` count=0、`ui list` total=0；目标方块 (212,71,800) 复核仍为 id=100；vdesk stop 注销 session 16，残留 mwrc/bridge 进程已停，11460 无监听。
- 真机遗留：导入的测试图 `mwce_t160_icon` 可能仍在 modgen_test 地图图片库（UI 工程已删；未单独删图库条目）；`%TEMP%\mwce_t160_*` 已清理。
- 待实机：无（本轮四项主要功能均真机验证）。

---

## ㉚ 1.7.0 · 2027-01-01 · 第二轮使用反馈 10 项（连接失败 / 导航 / 坐标 / play / logs / move-to / ui brief / start.ps1）

> 用户确认 1.6.0 的 `modgen play`、`--fresh-ui`、`state` 角色标注、`ui inspect`、短节点 ID、`world click-block --move-to`、`snap` 自动 focus 已解决上一轮痛点，全部不回退。本轮 10 项均已改入代码；离线 52 项单测通过；真机验证与遗留见下。

### 代码改动
1. **连接失败结构化**：`modgen\modgen.py` 新增 `_exc_leaves / _is_connect_failure / _not_connected_result`；`main()` 的 `except Exception` 命中连接失败时输出 `{ok:false, error_kind:"not_connected", error, hint, url, detail}` 并 exit 1，不再 raise traceback。**真机补坑**：mwrc 在监听、HTTP 已通但游戏未注入/已退出时，不是 `httpx.ConnectError`，而是 `ToolError: exec_lua [TOOL_ERROR] No game client connected` → `_is_connect_failure` 补判 `no game client connected` / `game client not connected`。真机实测 `modgen state`（mwrc 监听、游戏已杀）输出结构化 JSON（`detail: "ToolError: exec_lua [TOOL_ERROR] No game client connected"`），exit 1，无 traceback。
2. **mwctl 界面识别**：`scripts\mwctl.py` 新增 `_warm_yellow_btn`（主菜单黄色按钮）、`_world_list_art`（开始游戏顶栏 4 个采样点设计 x=1020/1040/1160/1180,y=74 anchor rt，`r<=120,g>=165,b>=120,g-r>=70,g-b>=5`）→ `classify` 返回 `world_list`；新增 `_lobby_art`（非暖黄、非暗夜空角、中部亮青蓝 `b>=220,g>=140,r<=120` 且右上有亮色）→ 冬季亮色大厅返回 `main_menu`（原先掉 unknown，会卡死导航）。`STATE_DESC` / `STATE_ALIASES` / parser help 同步。
3. **mwctl 坐标修正**：根因是 `_hit_from_line` / `describe_screen` 里 `design = cx/k + 8, cy/k + 31`，而设计→窗口像素是 `cx = bx + (x-8)*k`，旧算法多加了 8/31（对应 `click X Y` 与 `see/find` 差约 8/32px）。新增 `_design_from_img(cx,cy,g,k)` = `round((cx-bx)/k+8), round((cy-by)/k+31)`，`_hit_from_line` 与 `describe_screen` 统一调用；离线 roundtrip 通过；**真机**：主菜单 `see` 显示「进入游戏」设计(652,550)/屏幕(964,709)，直接 `mwctl click 652 550`→ 打印 screen(964,710) 且 3s 后已进大厅（`find 开始游戏` 设计(774,276) 命中）。另修 `mwctl.py` 末尾 `main()` → `sys.exit(main() or 0)`（此前 `cmd_enter_world` return 1 但进程 exit 0）。
4. **`mwctl enter-world` 冷启动一条龙**：`cmd_enter_world` + `_click_text_targets`；`state=main_menu` 暖黄主菜单 OCR/fallback design(650,545) 点「进入游戏」→ 等离开首屏；亮色大厅 OCR/fallback design(795,300) 点「开始游戏」→ 等 `world_list`；`world_list` 宽匹配找世界卡片 → 轮询详情弹窗按钮「编辑模式」(edit，fallback design(697,555) cc) /「打开地图」(默认，fallback design(895,555) cc) → `_wait_target` 等进入世界（edit 目标含 world/world_captured/menu/editor；play 目标含 play/play_cursor/pause/debug）。parser 新增 `enter-world <name...> [--edit] [--timeout 90]`；`PHRASES` 新增「进入游戏/进游戏」「开始游戏」；`plan_request` 新增对应分支；`phrase_start_game` 移除“或开始游戏”。
   - **OCR 世界名宽松匹配（真机补坑）**：OCR 把 `modgen_test` 读成 `modgen test`（`norm_text` 只去掉空格、`_`→`-`，原 fuzzy 要求行长 ≥ 目标长，漏命中）→ 新增 `_compact_text`（只留字母数字汉字）并在 `find_text_all` 精确扫描后做紧凑串相等匹配；又遇到 `冰封末日mod` 被读成 `冰封末日m`（漏字）→ 加 `difflib.SequenceMatcher` 紧凑串相似度 ≥0.75 兜底（返回 `loose:true, loose_ratio`）。用历史 nav2 快照离线验证：`modgen_test`→设计(924,391)，`冰封末日mod`→设计(576,390)（ratio 0.83）；不存在的世界无命中。
5. **`modgen play --script` / 结构化 shot / back-to-editor**：`modgen.py` 新增 `_mwctl_full`（不截断 stdout/stderr）、`_parse_json_output`（容忍噪声行，取最后 JSON dict）、`_play_shot_payload`、`_mwctl_snap_json`；`cmd_play.take_shot()` 改用结构化字段 `path/tag/width/height/foreground/frame_age_ms/captured_at`，不再存截断的 `shot.detail`。新增 `--script F --name N [--deploy-timeout 2.0]`：读脚本（utf-8-sig）→ `do_run(... expects=[], timeout=deploy_timeout, keep_playing=True, release_cursor=False, recent_logs=8, fresh_ui=False)` → 记 `deploy`/`deploy_wall_s`；`not deployed` 或 `diagnosis.phase` 不在 `(None,no_output,no_logs,no_log)` → `deploy_fatal:true, stage:"deploy"` 返回失败；成功后 `mwctl fixwin` 继续原流程（已处于试玩态时自动跳过进入试玩）。**真机**：临时标准模板脚本 `local Script = {}; Script.openFnArgs={OnStart=true}; function Script:OnStart() print("MWCE_T170_PLAY_READY") end; return Script`，`modgen play --script ... --name mwce_t170_play --shot play_t170 --back-to-editor ...` → deploy created/deployed ok、fresh-ui HideUIView 4 个用户 UI、ensure-play ok、snap 结构化字段完整（path 未截断、foreground:true、frame_age_ms:33）。
   - **真机事故与修复**：该次 `--back-to-editor` 搭配默认 `fresh_ui`+`ensure-play`（准星捕获态）时，`ensure_editor` 的 `click_node(m2_btn_editMap/m2_EditorBackBtn)` 在光标锁定时点不到，反复尝试 60s，`back_to_editor:false`，游戏 `Responding=False`（截图停在试玩 HUD）。已强杀恢复；`cmd_play` 的 `--back-to-editor` 分支补 `_mwctl("cursor","release", quiet=True)` 再 `ensure_editor`（**该修复尚未真机复测**；1.6 成功案例本来就是 `--no-capture --back-to-editor`）。教训：play 用默认 capture 时，回编辑器前必须先释放准星捕获。
6. **`logs --grep` 0 匹配 hint**：新增 `_LOGS_GREP_ZERO_HINT`，`cmd_logs` 在 `grep and matched==0` 写 `out["hint"]`（`_cmd_logs_watch` 空结果也追加），真机 `modgen logs --grep MWCE_NEVER_MATCH_17 --tail 3` 验证 matched=0 + hint。
7. **`--move-to` 字段拆分**：`aim_to_block` 的 `move_to` 改含 `target/requested/ok/detail/note`；SetPosition 成功后立即 `ugc_aim_state` 写 `out["player_after_setpos"]`（失败写 `player_after_setpos_error`），每轮更新 `player` 时写 `move_to.landed_player/landed_delta/landing_note`；顶层 `player` 保持物理落地坐标；`cmd_world_stand` 额外返回 `player_after_setpos` 与 `landed_delta`。**待真机用 `world click-block --move-to` 复核输出字段**。
8. **`ui get --brief`**：新增纯函数 `_ui_brief_node`，只回 `id/text/x/y/width/height/autoSizeType/horizontalAlign/verticalAlign/warnings`；parser 加 `--brief`；真机在 `mwce_t170` 临时 UI 工程 `ui get --node _2 --brief` 验证返回精简字段 + `_hasAutoSizeType:false` warning（临时 UI 已删）。
9. **`mwrc\start.ps1`**：param 增加 `[switch]$WaitForGame, [int]$WaitForGameSec = 120`；找不到 `MiniGameApp` 时若带 `-WaitForGame` 每秒轮询至多 `WaitForGameSec`（每 10s 打剩余秒数），超时后与未带参数时一样打印 `MiniGameApp.exe not running` + 「mwrc 服务已经启动（11460 正在监听）；请启动游戏并进入世界后再运行一次本脚本完成注入。」+ `-WaitForGame` 提示并 actlog/exit 3。**待安装版真机测试**。
10. **测试**：新建 `tests\test_feedback_17.py` 15 项（含新增真实 ToolError `No game client connected` 结构化用例、历史 nav2 快照 OCR 宽松世界名命中用例）；`python -m unittest discover -s tests -v` → **Ran 52 tests OK**；`py_compile` modgen.py/mwctl.py 通过。

### 真机过程记录（vdesk session 17）
- 启动/注入：`vdesk.py start`（session 17 host 6480/agent 6740）；`MicroMiniNew.exe` 启动约 80s 到主菜单；注入用 `mwrc\start.ps1`（1.6.0 安装版脚本；repo 版 start.ps1 因仓库无 `third_party\mwrc-main\.venv\mwrc.exe` 不能直接跑，需要安装后测试）。
- 世界身份：`modgen_test` 卡片对应 `w83491291913127`（详情弹窗可见地图ID 83491291913127，modgen_test 自身 count=0）；`冰封末日mod` 是 `w83478407011239`（含用户 5 个组件 + 本次测试组件）。README ㉙/前轮记录里把在 冰封末日mod 的测试称为 modgen_test，实际世界是 冰封末日mod。
- 真实 ToolError 验证：杀游戏/保留 mwrc（pid 14796）→ `modgen state` 最初抛 traceback（`_is_connect_failure` 漏判 No game client connected）→ 补判后输出结构化 JSON、exit 1。
- `mwctl enter-world modgen_test --edit`：首次因 OCR 读成 `modgen test` 找不到卡片（exit 0 暴露 `main()` 没 sys.exit）；补 `_compact_text` + `sys.exit` 后，世界列表→卡片→回退坐标(697,555 cc)点「编辑模式」→ `world_captured` 成功（耗时 47.6s，加载中 PrintWindow 多次超时自动改屏幕截图）。
- `mwctl enter-world 冰封末日mod --edit`（从亮色大厅开始）：OCR 点「开始游戏」→ world_list → 宽松匹配点中「冰封末日mod」卡片（screen 1237,549）→ OCR 点「编辑模式」（screen 1006,716）→ 等 40.1s 进入 `world_captured` 成功（加载阶段 PrintWindow 超时改屏幕截图 7 次）。进入后 `modgen state` count=6（5 用户组件 + mwce_t170_play），ui_script_count=2，role 标注正常。
- 清理：`modgen delete --uiid c77257835828747867279316` → `RemoveComponent=true nil | save=true`，remaining=5 个用户组件（世界组件、世界组件1、界面组件1、界面组件3、界面组件2）；`delete_asset_error: resource not found` 无害（脚本组件不是 UI 资源）。**待重新进 冰封末日mod 复核删除已持久化**。
- 局限：`world click-block --move-to` 新字段/`start.ps1` 新参数/play `--back-to-editor` cursor release 修复尚未真机复测；1.7.0 安装包构建与安装版复核见下（构建后补记）。

### 1.7.0 构建与安装（2027-01-01 已完成）
- 构建：`installer\build.ps1 -Version 1.7.0`（stage 安全检查通过、439 文件 9.6MB）→ `dist\MWCE-Setup-1.7.0.exe`，3.09 MB（最终 SHA256 见交付消息）。
- 安装：静默覆盖 `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="C:\Users\Roy\AppData\Local\Programs\MWCE"` → exit 0；`modgen.py / mwctl.py / start.ps1 / SKILL.md` 仓库与安装版 SHA256 一致；`config.local.json` 保留；venv Python 存在。
- `mwrc\start.ps1`（安装版）：PS 5.1 语法检查 SYNTAX-OK。无游戏时 `-WaitForGame -WaitForGameSec 12` → 等约 12s 后打印「MiniGameApp.exe not running / mwrc 服务已经启动（11460 正在监听）；请启动游戏并进入世界后再运行一次本脚本完成注入。 / 也可以加 -WaitForGame…」exit 3（耗时 18s 含服务检查）。**`-WaitForGame` 成功路径真机验证**：启动 `MicroMiniNew.exe` 并立即运行 `start.ps1 -WaitForGame -WaitForGameSec 120` → 等约 10s 发现 target pid 8408 → InjectorAPC exit 0 → 25s 内 `bridge alive`，exit 0，总耗时 51.8s（游戏仍在加载中就注入成功，说明注入器会等 Lua 环境消费 payload）。
- 安装版 `mwctl enter-world 冰封末日mod --edit` 全程真机：`main_menu` → OCR点「进入游戏」(964,709) → 大厅 OCR 未命中按 fallback (795,300→屏幕1107,460) 点「开始游戏」→ `world_list` → 宽松 OCR 点卡片「冰封末日mod」屏幕(887,549) → 详情弹窗 OCR 点「编辑模式」屏幕(1006,716) → 等加载 59.8s 进入 `world_captured`，exit 0。
- 清理复核：重新进入 `冰封末日mod` 后安装版 `modgen state` → count=5（世界组件/世界组件1/界面组件1/界面组件3/界面组件2 全部保留），`owid=83478407011239`，`mwce_t170_play` 已不在列表 → 删除已持久化。随后停游戏、mwrc、`vdesk stop` 注销 session 17，11460 空闲；临时文件清理。
- 未真机复测项（如实记录）：`play --back-to-editor` 的 `cursor release` 修复、`world click-block --move-to` 新字段输出（代码/离线检查通过）。

---

## ㉛ 1.8.0 · 2027-01-01 · 第三轮实测反馈（正确性 / 自定义方块 / vdesk 左键防护 / 日志缓冲 / 测试环境）

> 来源：`《MWCE工具反馈_1.7.0实测_2027-01-01.md》`。本轮改动以离线单测 + 只读真机探测为主；**未在用户存档世界做写入/点方块真机验证**（避免改动 `冰封末日mod` 现场），装机后仅做 CLI 冒烟；真机复核项见末尾「待实机」。

### 代码改动
1. **P0 NameError / 异常结构化**：`modgen/modgen.py` 的 `new_op_id()` 改为本地时间戳 + uuid（不再 `from minidive_link import ...`，离线单测与 `world set/fill` 都能调用）；`main()` 的 `except Exception` 对所有非连接异常返回 `{ok:false, error_kind:"internal_error", stage:"<命令>", error:"<Type>: <msg>", hint}`，退出码 1；`MWCE_DEBUG=1` 才 `traceback.print_exc()`（stderr）。
2. **world 自定义方块映射/写入/还原**（`modgen/modgen.py`）：
   - 新 helper：`_with_bridge`、`world_block_probe`、`_parse_world_block_probe`、`_world_prefab_id_map`、`resolve_world_block_id`、`resolve_world_arg_id`、`_world_prefab_id_map` 使用 `list_prefabs` + global Lua `ModPackEditorMgr:GetInstancePtr():GetAllocatedId(uuid)`；**owid 默认优先 `UGCGetInst("UGCMgr"):GetCurOwid()`**，取不到才回退 config 默认（修复 config 指向旧世界导致映射错 prefab 的坑）；名字先精确后唯一子串，多候选返回 `ambiguous_prefab` + candidates。
   - 新命令 `world id-map [--owid]`；`world get --with-uuid`（每块附加 `uuid/prefab_name/is_custom_prefab` 与 `id_map`）。
   - `world set/fill` 的 `id` 从 `type=int` 改为 `str`，先 `resolve_world_arg_id`；minidive `md.apply` 抛 `Unknown block ID` 时自动走受控自定义写入 `_world_custom_lua_write`（global Lua 逐格校验 expected_id/data → `CurWorld:setBlockAll(x,y,z,id,data)`，写入后 `world_block_probe` / `md.read` 回读验证，返回 `via:"mwce_custom_lua"`、`status:"storage_verified"`）。
   - 自定义 journal 存 `%LOCALAPPDATA%\MWCE\world_ops\<op>.json`（`MWCE_WORLD_OPS_DIR` 可覆盖），`engine:"mwce_custom"`；`world restore --op` 优先识别自定义 journal → `_world_custom_restore`（逐格比对当前值：符合 target 或 before 则写回 before，被第三方改动返回 `status:"conflict"` + `conflicts[]`，不覆盖）。
   - 就绪探测（只读）：`冰封末日mod` OWID `83478407011239` 中 `getBlockID(-688,64,663)=400003`（加热台 `r0_7720872644254096295_9658`）、`(-687,64,664)=0`；`GetAllocatedId("r0_7720874452435327911_9729")=400004`（热量工作台）。**未执行写入/恢复**。
3. **vdesk 捕获态左键防护**（`cmd_world_click_block` / `cmd_play`）：
   - `--button` 默认改为 `None`（auto）：`session_info()["vdesk"]` 为真 → 默认 right；Console → left；输出 `button_defaulted/button_safe/vdesk/game_session`。
   - vdesk + 显式 `--button left` 且未 `--allow-vdesk-left` → `stage:"vdesk-left-refused"`, `clicked:false`, `vdesk_left_click_unreliable:true` + hint；`--allow-vdesk-left` 放行并写 `warning`；`--safe` + left → `stage:"safe-left-refused"`。
   - 点击前 `world_block_probe` 记 `target_before`；点击后等待补足 ≥1s 再 probe 记 `target_after`，pre_id 非 0 且 post_id==0 → `ok:false, stage:"block_broken", block_broken:true` + 恢复 hint；`--shot [TAG]` 各出口嵌入 `shot`（`_mwctl_snap_json` → `_play_shot_payload`）。
   - `aim_to_block --move-to` 落点脚下方块探测写入 `landing_foot_block_id/landing_foot_block_coords` 及 `move_to.landed_foot_block_id/landed_foot_block_coords`。
4. **日志 200 条满缓冲**：`_LOG_BUFFER_LIMIT=200`，`_log_buffer_state` 统计 `total_groups/total_messages/buffer_full/truncated`；`cmd_logs` 返回 buffer 字段，满时 `_append_hint` 提示 `modgen logs --clear`；`--clear` 额外返回 `cleared_count/cleared_groups/entries_are_before_clear/clear_note`；`_cmd_logs_watch` 初始/等待中满缓冲无新日志 → `{ok:false, error_kind:"log_buffer_full"}` + hint。parser `--tail` 增加 `--limit` 别名。
5. **play 字段语义**：开始前 `get_state` 记 `state_initial/was_playing_before_deploy/already_playing`；`deploy_entered_playtest`、`entered_playtest`（部署或点击 runModel 触发进试玩）、`state_before_play_phase`、`already_playing_after_deploy`；`--fresh-ui` 加入 parser 作为默认 no-op 别名；`--button` 默认 None、新增 `--safe/--allow-vdesk-left`；`cmd_play` 中 `--shot` 仍走 `_play_shot_payload` 结构化。
6. **testenv 新命令 + testmod.lua 1.8.0**：`cmd_testenv` 按 `ping` 基线备份 → `sky/time/weather/moblock` → 复核 `ping` 执行；未部署 `mwtest` 返回 `error_kind:"mwtest_not_deployed"` + 部署 hint（不自动添加组件）；`--restore` 按备份还原（`moblock off` 若曾锁、`tp`、`time`、`weather`）；`--dry-run` 只输出计划聊天文本；备份 `%LOCALAPPDATA%\MWCE\logs\testenv_last.json`（`MWCE_TESTENV_BACKUP` 覆盖），`original` 保留首次基线直到 restore。`modgen/testmod.lua` 的 `build_sky(size,alt,blocktok)` 支持 `auto/grass=100/brown=101/数字 id`，返回 `block_src=`，BOOT 版本升 `1.8.0`。
7. **其他**：`cmd_shot` 支持 `--tag/--name`（`_mwctl_snap_json` + `_play_shot_payload`，via `mwctl_snap`）；`hide_all_ui_views` 返回 `scope/items[{uiid,name,record,source:"current_map"}]/leftover_test_uiids/source_note`；`session_info` 增加 `game_session` 且顶层输出注入；`scripts/mwctl.py` 的 `session_status` 返回 `game_session`，`info` 用 `runlog.status_info` 的 hint 元数据（只认当前轮，带 `hint_round_id/hint_ts`）；`tools/runlog.py` `new_round` 归档上一轮 `user_hint.txt` 到 `user_hint.last.txt` 并清理，`status_info` 增加 `hint_round_id/hint_ts/hint_source/hint_current/hint_stale_ignored`，兜底文件仅当 mtime ≥ 本轮开始才认；`format_status` 输出 `user_hint (round=..., ts=...)`。
8. **文档**：`SKILL.md` 标题升 v1.8、v1.8.0 变更块、§0.5 安装包名 1.8.0、命令速查补 `--limit`/`--fresh-ui`/`--safe`/`--allow-vdesk-left`/`--with-uuid`/`world id-map`/`shot --tag`/`testenv`/play 字段语义/自定义方块写入与 journal、`game_session`、user_hint 轮次语义；**§6 红线、§G、§I 开头加入强制高空测试环境条款**；§7 索引补 ㉚/㉛。`README.md` 升 1.8.0 并加 ㉛ 记录；版本号同步 `installer/build.ps1`、`installer/mwce.iss`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`。
9. **离线单测**：新增 `tests/test_feedback_18.py`（21 项，mock Bridge/md/mwctl/chat）：`new_op_id`、world probe、prefab 映射（当前世界 owid 优先/UUID/名字/子串/歧义）、自定义 journal 写/还原/冲突、`world set` Unknown 回退自定义写入 + 按名字解析、`world get --with-uuid`、`world restore` custom journal、click-block（vdesk 默认 right/左键拒绝/--safe/--allow + block_broken/--shot 嵌入）、logs 满缓冲/--clear 计数/grep hint/watch 满缓冲、hide_all_ui_views 来源、play 字段语义（已试玩 + --script 部署触发）、`shot --tag`、`testenv`（dry-run/缺少 mwtest/正常执行+restore）、testmod.lua、parser 新参数、runlog 跨轮 hint 清理、mwctl `game_session`、非连接异常结构化、SKILL/README/NOTES 条款。连同旧单测 `test_chat_contract`/`test_feedback_15`/`test_followup_16`/`test_modgen_logfilter`/`test_runlog`/`test_feedback_17` 全过。

### 待实机复核（本轮未做，勿当成已验证）
- `world id-map` / `world get --with-uuid` 在 `冰封末日mod` 现场只读复核（本轮只做过单独 Lua/list_prefabs 探测，未走完整 CLI）。
- `world set (-687,64,664) 热量工作台` + `world restore` 真实写入（用户现场世界有风险，未擅自执行；建议先在 `modgen_test` 或新测试高空平台验证，再决定是否恢复该格）。
- `world click-block` vdesk 自动右键 / `block_broken` 检测 / `--shot`，以及 `testenv` 真实 ping/sky/restore 链路运行。
- 装包与安装（已完成）：`installer\build.ps1 -Version 1.8.0` 编译成功 → `dist\MWCE-Setup-1.8.0.exe`（3,261,609 字节，SHA256 `03274AE5D0FD84D14DB236571D405BC89B79911DD013227715C53DAE26A648E2`）；静默覆盖安装 exit 0；`SKILL.md / README.md / references\NOTES.md / modgen\modgen.py / modgen\testmod.lua / scripts\mwctl.py / tools\runlog.py / tools\vdesk_viewer.ps1` 仓库与安装版 SHA256 全部一致；`config.local.json` 保留；用户 skill 副本（`SKILL.md / references\NOTES.md / scripts\mwctl.py`）已同步并哈希一致。安装版 `modgen testenv --dry-run` / `mwctl --help` 冒烟通过。git 提交 `006973c` 已推 `origin/main`。

---

## ㉜ 1.9.0 · 2027-01-01 · 工作日 backlog 落地（声明式测试工位 / TEST_PARAMS 条件降级 / testmod 调试控制台 / UGC 全量 API 归档）

> 来源：2026-12-29~30 工作日夜间讨论的 1.4.0 设计主体（原待办清单：环境预设 + TEST_PARAMS 降级/报告 + testmod 从种子扩成调试控制台 + 12/29 全量 UGC API 扫描归档）。本轮只做 MWCE 工作日 backlog，不碰《冰封末日》世界与周末项。实施以离线单测 mock 为主 + 一次只读真机 API 扫描；**未部署 mwtest、未写入任何世界、未真机跑 workbench/testparams 链路**。

### 代码改动
1. **声明式测试工位预设 `tools/env_presets.py` + `tools/env_presets/*.json`**：
   - `tools/env_presets/click_block.json`：`kind=click`、`target_offset=[0,-1,2]`、`suggested_expect_log=["[MWTEST] EV PlayerClickBlock"]`；参数 `block`(int, 默认100) / `fill`(0~16, 默认0) / `ground`(str, 默认 grass) / `size`(3~15, 默认7) / `alt`(20~250, 默认150，目标平台**绝对 y**，即 `center=[floor(x), alt, floor(z)]` 的 top) / `time`(optional_int) / `weather`(optional_int 1~6) / `moblock`(bool 默认 true) / `ui`(str 默认空)。
   - `tools/env_presets/empty_sky.json`：`kind=sky`，无 target/block/ui/fill；含 ground/size/alt/time/weather/moblock。
   - API：`list_presets()`、`get_preset(name)`、`parse_param_pairs(pairs)`、`parse_test_params(pairs)`、`resolve_preset(name, overrides)` → `(preset, resolved_params)`、`build_plan(preset, params, center=None, test_params=None)` → `{steps:[{op,cmd,args,note}], layout:{...}, relaxed_params:[...]}`、`plan_preview(...)`、`default_view(preset)`；`PresetError` 校验未知参数/类型/范围/非法预设名/未知 TEST_PARAM。
   - 步骤顺序：`sky` → 每个 `place`（fill 时目标 x+1…）→ `time?` → `weather?` → `moblock?` → `ui_open?` → 非零 `stand_offset` 时 `tp` → 每个 `test_param`（`cmd:"param", args:["set",k,v]`）。`dry-run` 坐标用 `<cx+0>/<top-1>/<cz+2>` 占位，占位步骤不含 `chat` 字段。
2. **`modgen workbench`（`modgen/modgen.py`，插在 `cmd_testenv` 之后、`cmd_delete` 之前）**：
   - CLI：`workbench list | show <preset> | up <preset> | run <preset> | down`；参数 `--param K=V`（可多次）、`--test-param KEY=VALUE`（可多次）、`--timeout 8`、`--dry-run`、`--keep`、`--expect-log SUBSTR`（可多次）、`--button left|right`、`--safe`、`--allow-vdesk-left`、`--shot [TAG]`（const `workbench_run`）、`--rounds 8`、`--deg-per-px 0.165`、`--steps 8`、`--max-step 160`、`--settle 0.35`、`--wait 0.8`、`--no-ensure-play`。
   - `list/show/dry-run` 在 `main()` 的离线分支直接跑（不连 mwrc）；其余走 11460 bridge。退出码列表末尾加入 `"workbench", "testparams"`。
   - 备份：`%LOCALAPPDATA%\MWCE\logs\workbench_last.json`（`MWCE_WORKBENCH_BACKUP` 覆盖），与 testenv 备份独立。
   - `up`：先 `list_components` 检查 `mwtest`（缺则 `error_kind:"mwtest_not_deployed"` + 部署 hint，不自动添加）→ `_chat_send_words ping` 记基线 → `center x=floor(pos.x), z=floor(pos.z), top=params.alt` → 逐步执行（`ui_open` 走 `open_ui_view`；`sky` 检查 `placed!=0`；`place` 回读 `data.now == block`）→ 末尾 `ping`；备份含 `original/baseline/preset/params/layout/placed/moblock_locked/test_params/changed/ui_opened`；上一轮未 restore 时保留旧 `original` 并合并旧 test_params。
   - `down`：撤 `moblock off`（若曾锁）→ 原位置 `tp` → `time` → `weather` → `param clear`（总是）→ `ping`；写 `restored_at`、`moblock_locked=false`、`last_restore`；二次 `down` 返回 `already_restored`；`leftover_platform` 记录会留下的高空平台/目标方块。
   - `run`：`up` 成功后，有 target 且未设 ui 且未 `--no-ensure-play` 先 `mwctl ensure-play --quiet` → 构造 `argparse.Namespace` 调 `cmd_world_click_block`（复用瞄准/点方块/`--expect-log`/左键防护/`block_broken`/`--shot`）→ 合并 `shot`；无 target 且 `--shot` 时走 `_mwctl_snap_json` + `_play_shot_payload`；默认调 `down` 还原（`--keep` 跳过并返回 `down:{"skipped":True}`）；`ok = up.ok and core_ok and down_ok`，失败从 click/down 取 `error_kind/error/hint`。
3. **`TEST_PARAMS` 条件降级（`modgen testparams` + `modgen/test_params.lua`）**：
   - `modgen testparams set <key> <value> | list | clear [key]`，`--timeout 8`、`--dry-run`（离线）；`dry-run` 发聊天编码 `mwp <alpha_seq> set key n<alpha_value>`（数值前缀 `n`，如 `15→nbf`、`1.5→nblf`；clear/list 无值；键/值不能含空白）。
   - 实际执行 `send_chat_text(chat)` 后轮询 `read_debug_log(limit=500)` 等 marker `[TEST] RSP <enc_seq> `，解析 `OK` 后 `k=v` 入 `data`；无回执 → `testparams_no_response` + hint（提示内嵌 test_params.lua / `TP:attach`）；`ERR` → `testparams_err`。`--seq` 代码支持（测试用 Namespace 传），parser 未单独暴露。
   - `modgen/test_params.lua`：`MWCE_TestParams(defaults)` 返回 TP；`TP:get(key)`（defaults 覆盖）、`TP:set(key,value)`（未知 key 返回 `nil,"unknown_key"`）、`TP:clear(key?)`、`TP:overrides_text()`、`TP:handle_chat(raw)`（解析 `mwp` set/list/clear，打印 `[TEST] 放宽: k old->new` / `[TEST] 恢复默认:` / `[TEST] RSP <seq> OK ...`）、`TP:attach(script)`（注册 `PlayerInputContent`，打印 `[TEST] READY test_params attached`）；数值 token `^n[a-l]+$` 解码，`true/false` 转 bool，普通数字也接受。
4. **`modgen/testmod.lua` 升 1.9.0（完整调试控制台）**：保留原 `ping/time/weather/moblock/tp/sky/echo`；新增 `block x y z`（`id=~.. pos=~x,y,z`）、`place bid x y z`（pcall `Block:PlaceBlock(bid,x,y,z)` 后回读，返回 `ok=.. was=~.. now=~.. pos=~.. [err=..]`）、`fill bid x1 y1 z1 x2 y2 z2`（闭区间，体积上限 512，超限 ERR `too_large_<n>_max_512`，返回 placed/failed/total）、`param set k v | get k | list | clear`（`testParams` 表，数值 `~` 编码，list 返回 count + keys，clear 返回 cleared）；BOOT `version=1.9.0`，header/meta 同步。
5. **UGC 全量 API 只读扫描归档**：用带 mcp 的 venv 跑 `scripts\probe_ugc_surface.py --out references\ugc_surface_20270101`（游戏/mwrc 当时在线，`exec_lua(mode=ugc)` 只读枚举 21 个命名空间），归档 `references\ugc_surface_20270101.txt` / `.json`（json 含 `ts/url/namespaces` 21 个文本块，`Player` 含 `#COUNT\tPlayer\t99`，`TriggerEvent` 含 `#COUNT\tTriggerEvent\t262`）。计数与 2026-12-29 原结果完全一致：`_G 1 / Player 99 / Actor 91 / World 86 / Block 44 / Backpack 44 / CustomUI 68 / GameObject 9 / Mini 52 / ObjType 21 / RoleAttr 31 / TriggerEvent 262 / KeyCode 47 / Item 46`；`Event/Scene/Camera/UI/Math/Vec3/Vec2` 为 nil。`references\lua-api.md` 追加 `## 9. 全量 UGC API 沙箱扫描`（计数表 + nil 列表 + 复现命令 + 归档指针）。
6. **离线单测**：新增 `tests\test_workday_19.py`（15 项：env_presets 校验/解析/计划、workbench list/show/dry-run/up/down/run mock 闭环、TEST_PARAMS 编解码与无回执错误、testmod.lua 新命令/版本、UGC 归档与 lua-api §9、文档条款）；旧 `tests\test_feedback_18.py` 版本断言升 1.9.0。调试中修：`_chat_send_words` 返回 dict 而非 tuple（4 处解包改 `r = await ...; ok = bool(r.get("ok"))`）；`test_workbench_up_ui_open` 用例改 `test_param=None` 以匹配 `steps[-1]` 为 `ui_open` 的断言。
7. **文档与版本**：`SKILL.md` 升 v1.9.0（顶部 v1.9.0 块、命令速查 `workbench`/`testparams`/testmod 新命令、§G/§I 测试体系说明、§7 索引补 ㉜ 与 lua-api §9）；`README.md` 升 1.9.0 并加 ㉜ 记录；`installer/build.ps1` 默认 `-Version 1.9.0`、`installer/mwce.iss` `MyAppVersion "1.9.0"`、`tools/runlog.py` `MWCE_VER="1.9.0"`、`tools/vdesk_viewer.ps1` v1.9.0。

### 待实机复核（本轮未做，勿当成已验证）
- `modgen workbench up/run/down` 真实链路（依赖 `mwtest` 1.9.0 已部署；会在当前世界按预设造高空平台/目标方块并 `down` 还原/记录 `leftover_platform`）——未部署、未执行。
- `modgen testparams set/list/clear` 真实聊天+日志往返（`test_params.lua` 尚未嵌入任何脚本，`TP:attach(script)` 真机未测）。
- `testmod.lua` 1.9.0 的 `block/place/fill/param` 真实执行（离线 mock 只验代码与哈希/版本）。
- 1.8.0 遗留真机项（`world id-map/get --with-uuid` CLI、`world set/restore` 自定义方块、`world click-block` vdesk 自动右键/`block_broken`/`--shot`、`testenv` 真实链路）本轮照旧未做。

### 1.9.0 构建与安装（2027-01-01 已完成）
- 构建：`installer\build.ps1 -Version 1.9.0` → `dist\MWCE-Setup-1.9.0.exe`（3,292,788 字节，SHA256 `3CD7D8124C2544DDA3155966CF75B9D78E4D6055F99F1966B515427C35D78593`）；stage 中包含新增 `tools\env_presets.py`、`tools\env_presets\click_block.json`、`tools\env_presets\empty_sky.json`、`modgen\test_params.lua`、`references\ugc_surface_20270101.txt/.json`。
- 安装前发现 1.8.0 覆盖安装时旧 mwrc.exe 占用 venv 导致 pip `WinError 32` 半卸载（`mwrc-console` 缺失、`~wrc_console-2.0.1.dist-info` 残留、`install_result.txt` 有 venv 依赖验证失败 WARN）→ 结束旧 `mwrc.exe`(pid 1556)/`python.exe`(pid 980) 释放文件锁后静默安装 1.9.0（`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="C:\Users\Roy\AppData\Local\Programs\MWCE"`）exit 0；安装日志 `pip` 成功重装 `miniworld-mcp-3.2.0` + `mwrc-console-2.0.1`、`venv 依赖验证通过（ok 3.2.0 2.0.1）`，并删除残留 `~wrc_console-2.0.1.dist-info`。
- 安装后核对：`SKILL.md / README.md / references\NOTES.md / references\lua-api.md / references\ugc_surface_20270101.txt/.json / modgen\modgen.py / modgen\testmod.lua / modgen\test_params.lua / tools\env_presets.py / tools\env_presets\*.json / tools\runlog.py / tools\vdesk_viewer.ps1 / scripts\mwctl.py` 共 15 个文件仓库与安装版 SHA256 全部一致；`config.local.json` 保留（owid 沿用 `83478407011239`）。
- 安装版离线冒烟：`modgen workbench list` / `show click_block` / `run click_block --dry-run` / `testparams set fuelNeed 1 --dry-run` 均正常输出 JSON（dry-run 5 步、`relaxed_notice`、聊天编码 `mwp ibcbc set fuelNeed nb`）。
- 现场：升级前 minigameapp PID 15380 在线；停旧 mwrc 装机后游戏进程已退出（新 mwrc 未保持运行），后续真机测试需重新启动游戏并跑 `mwrc\start.ps1` 注入。
- 用户 skill 副本（`.user_skills\miniworld-ce`）已同步 `SKILL.md / references\NOTES.md / references\lua-api.md / references\ugc_surface_20270101.txt/.json / scripts\mwctl.py` 并校验哈希。
- git：功能提交 `0f243d2`（v1.9.0 工作日测试体系落地）已推 `origin/main`（推送时本机 DNS 把 github.com 解析到不可达 IP，临时用 `git -c http.curloptResolve="github.com:443:140.82.114.4" push origin main` 成功；未改系统 hosts/配置）。

---

## ㉞ 1.9.2 · 2027-01-01 · 首次真机实测（`modgen_test` 世界部署 mwtest/tp_probe，暴露并修复 5 类缺陷）

> 触发：1.9.1 交付后用户质疑「吭哧吭哧写代码，一点测试都没做」，随后明确权限未受限、不要束手束脚。本轮在 vdesk session 18 启动 `E:\游戏\迷你世界\miniworldLauncher\MicroMiniNew.exe` + mwrc，`mwctl enter-world modgen_test --edit` 进入 owid `83478407011239`（编辑器初始 0 组件），真实部署组件 + 试玩 + 聊天/日志/截图验证。

### 真机验证做了什么
1. 部署 `mwtest`：`modgen run --script <installed>\modgen\testmod.lua --name mwtest --keep-playing --timeout 8 --log-tag MWTEST` → 真实日志 `[MWTEST] BOOT ... pos=206,71,803 hours=8 ... version=1.9.1`。
2. 部署探针 `tp_probe`（临时 `%TEMP%\mwce_tp_probe.lua` = `test_params.lua` 全文 + `TP = MWCE_TestParams({fuelNeed=10, freezeChance=1})`；`OnStart` 调 `TP:attach(self)` + print `[TPCHK] READY ok=...`）→ 日志 `[TEST] READY test_params attached`、`[TPCHK] READY ok=true err=nil fuelNeed=10`。
3. 试玩内真机验证聊天/调试控制台：`modgen chat ping/echo/param set/param list/block`；`modgen chat fill 100 206 150 805 206 150 805` → `placed=1 failed=0 total=1`；`testmod sky/place` 经 workbench 验证；`chat block 206 149 804` → `id=100 pos=206,149,804`。
4. 真实 `workbench run` 闭环：`run9`～`run12` 连续 4/4 全绿；`up/down` 真实执行（down 还原 moblock/tp/time/weather/param clear/mwp clear），截图结构化字段 `foreground=true`、`frame_age_ms≈33–55`、`shot.path` 完整；夜间 `--param time=23 --param weather=1` 全绿，down 后玩家回到地面 `pos=206,71,803 hours=8`。
5. 真机过程中踩坑记录：`mwctl click X Y` 在 vdesk 下输出 `screen=design+(312,160)`，与实际 client 偏移还差约 `(+18,+37)`，精确按钮用 `mwctl find ... --click` 或 `vdesk.py click`；死亡界面「重新尝试/继续探险」都要消耗星星/迷你币（当时 0 星），按 Esc 或点「退出房间」（design≈1249,86 → 确认退出≈822,507）退出；角色若死在 150 高空，重进试玩会从高空坠落，进试玩前先在编辑器 `modgen world stand 206 72 803`（实落 206,71,803）拉回地面；`mwctl state` 偶有误判，以 `mwctl info` 的 `captured/state` + 截图为准。

### 真机暴露并修复的缺陷（均先热修安装版同名文件完成复测，现已并入仓库 1.9.2）
1. **P0 `workbench run` 必然 `internal_error: ExceptionGroup`**（`modgen\modgen.py`）：`cmd_workbench` 构造 `click_args = argparse.Namespace(cmd="world", coordinates=target, ...)`，但 `cmd_world_click_block` 解包 `getattr(args,"coords",None) or getattr(args,"target",None)` 得到 None → `TypeError: cannot unpack non-iterable NoneType object`，被顶层包成 ExceptionGroup（离线 mock 没走真实 click-block 入口）。修复：`cmd_world_click_block` 依次兼容 `coords/coordinates/target`；`click_args` 三字段都填 `coords=coordinates=target=target`。
2. **P0 `test_params.lua` 的 `TP:set` 永远回 `ERR 1`**：`TP:set` 成功 `return old, value`，被 `handle_chat` 当成 `local old, err = self:set(...)`，新值被当错误 → 真机 `[TEST] RSP iffbh ERR 1`。修复：成功 `return old, nil`。修复后真机 `testparams set fuelNeed 1` → `OK key=fuelNeed old=10 new=1 overridden=true`；`list` → `OK count=1 overrides=fuelNeed=1`；`clear fuelNeed` → `OK cleared=1`。
3. **P1 `click_block` 目标与平台同层被邻格挡**（`tools\env_presets\click_block.json`）：`target_offset` 原 `[0,-1,2]`（目标 y=149 与平台同层），第二次跑时准星被前方平台草方块 `[206,149,804]` 遮挡：`瞄准被挡：准星连续 3 轮被方块 100 遮挡在坐标 [206, 149, 804]`。修复：`target_offset` 改 `[0,0,2]`（目标放平台顶面 y=150，视线越过平台面），layout target 变 `[100,150,202]`。
4. **P1 夜间刷怪窗口**（`tools\env_presets.py`）：原顺序 `sky→place×3→time→weather→moblock`，设成夜晚后锁刷怪前蝙蝠把玩家杀在 150 高空平台（死亡界面导致后续 down/聊天失败）。修复：`moblock` 移到 `time/weather` 之前（plan 顺序 `sky→place×3→moblock→time→weather→test_param×2`）。修复后夜间完整 run 通过（up 顺序 `sky > place > moblock > time > weather > test_param`）。
5. **P1 捕获态聊天丢消息 + `cursor release` 是切换键**（`modgen\modgen.py`）：真机多次出现 `workbench down` 的 ping/tp 或连续聊天步骤无 RSP（日志完全没收到），无条件 `_mwctl("cursor","release")` 会把已 released 的光标重新捕获。修复：新增 `_release_cursor_if_captured(b=None)`，先 `mwctl info`，仅当输出含 `捕获(captured): True` 才 `cursor release`（同时兼容 `captured: True`；fake bridge `mwce_fake=True` 跳过）；新增 `_workbench_chat`：发送前释放，首次超时无 `rsp_line/status` 时等 0.6s 用同 seq 重发一次；`_workbench_up/_workbench_down` 的 ping/命令全部改走它，开头也释放一次；`_tp_rpc` 增加一次发送重试；`cmd_world_click_block` 在 vdesk 捕获态右键无 expects、方块未破坏且 `total_messages==0` 时补点一次（最多 1 次，输出 `click_retry`）。
6. 备注：修复后的探针脚本 `tp_probe` 及 `mwtest`（1.9.1 内容）保留在 `modgen_test` 世界；最后一次夜间 run 已 down 还原（`workbench_last.json` 有 `restored_at`），玩家 206,71,803，世界残留高空平台（约 206,149,803 中心 size5 草方块 + 目标 206,150,805）。

### 版本 / 测试 / 构建（1.9.2 落版）
- 版本同步 1.9.2：`SKILL.md`、`README.md`、`references\NOTES.md`、`references\lua-api.md`、`modgen\testmod.lua`（BOOT `version=1.9.2`）、`modgen\test_params.lua`、`installer\build.ps1`、`installer\mwce.iss`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`。
- 单测：`tests\test_workday_19.py` 更新 workbench 顺序/target y=150/坐标断言并新增 `test_v192_click_block_accepts_coordinates_namespace`、`test_v192_test_params_lua_set_returns_old_nil`、`test_v192_workbench_chat_release_and_retry`；`tests\test_feedback_18.py` 版本断言升 1.9.2。单测还额外抓出 `_release_cursor_if_captured` 对真机实际输出 `捕获(captured): True` 匹配不上的问题（原只查 `captured: True`），已一并修正。
- 全套单测：`python -W ignore -m unittest discover -s tests` **93 tests OK**（24.0s；1.9.1 基线 90 + 新增 3 项 1.9.2 回归）。
- 构建：`installer\build.ps1 -Version 1.9.2` → `dist\MWCE-Setup-1.9.2.exe`；静默覆盖安装 `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="C:\Users\Roy\AppData\Local\Programs\MWCE"` 退出码 0，pip 重装 `miniworld-mcp 3.2.0` + `mwrc-console 2.0.1` 且 venv 依赖验证通过，`config.local.json` 保留（owid `83478407011239`、vdesk/show_actlog 保持）。
- 哈希核对：仓库 vs 安装版 15 个关键文件（SKILL/README/NOTES/lua-api/ugc_surface×2/modgen.py/testmod.lua/test_params.lua/env_presets.py+2json/runlog.py/vdesk_viewer.ps1/mwctl.py）SHA256 全部一致（diff_count=0）；user_skills 同步 6 文件一致。
- 安装版离线冒烟：`workbench list` 2 个预设、`click_block` `target_offset=[0,0,2]` 且描述同步；`workbench run click_block --dry-run --test-param fuelNeed=1` 的 op 顺序 `sky>place>moblock>test_param`、place 目标 `<cx+0>,<top+0>,<cz+2>`、test_param 走 `mwp e set fuelNeed nb`；`testparams set fuelNeed 1 --dry-run` / `list --seq 1234 --dry-run` 正常。
- 构建/安装校验与 git 推送结果：见交付消息与 git 提交说明（文档本身进包，不把最终 exe 的自指 SHA 写进文档）。

---

## ㉝ 1.9.1 · 2027-01-01 · 1.9.0 交付后自查修补（TEST_PARAMS 真下发 / down 关 UI 可重试 / sky 复用平台 / 参数校验）

> 触发：用户追问「再检查检查还有没有漏什么东西？」。复查工作日 backlog 与 1.9.0 实现，发现 5 处实现缺口/不一致并修复；不新增范围，真机仍未部署验证。

### 发现的缺口与修复
1. **`workbench --test-param` 没真到被测脚本（最关键）**：1.9.0 `build_plan` 生成 `op=test_param, cmd=param` → `_workbench_up` 通过 `_chat_send_words` 发 `mw <seq> param set k v`，只写进 mwtest 自己的 `testParams` 表；而 `modgen/test_params.lua` 只认 `mwp` 聊天，被测脚本 `TP:get()` 根本收不到。修复（`modgen\modgen.py`）：`build_plan` 改 `cmd:"mwp"`，`_workbench_up` 对 `op=="test_param"` 走新公共 `_tp_rpc(b, seq, chat, timeout)` 发 `mwp <seq> set k v` 并轮询 `[TEST] RSP`，成功后记 `steps[].data/rsp`、`changed`；失败按 `testparams_no_response`/`testparams_err` 等原样报出 + hint（不静默假装已放宽），前序步骤仍可 `down`。`cmd_testparams` 也重构为调用同一 `_tp_rpc`（行为/字段保持）。`_wb_preview_steps` dry-run 预览对 `mwp` 用 `_tp_build_chat` 生成聊天文本。
2. **`down` 只清了 mwtest 的 param，没清被测脚本 TP**：修复为 `acts` 增 `mwp clear`（仅当备份 `test_params` 非空），走 `_tp_rpc` 等回执；同时保留原 `param clear` 清 mwtest 调试表。
3. **`test_params.lua` 事件原文取值不完整**：原只读 `event.content`/`event.EventString`，缺 `testmod.lua` 已有的 `event.CurEventParam.EventString` 兜底；真机若走该封装会收不到 `mwp`。已按 testmod 三层顺序补齐；删未用 `TP_DIG`。
4. **`workbench down` 不关预开的 UI**：1.9.0 记录 `ui_opened` 却从未使用，preset `ui=` 打开后 down 不关，下次试玩自动恢复 UI 易误判。修复：新增 `_hide_ui_view(b, uiid)`（同 `ui test-open --close` 的 `Player:HideUIView(u, uiid)`），`_workbench_down` 当 `ui_opened` 时先加 `ui_close` 步骤（dry-run plan 也有 `{"cmd":"ui_close","uiid":..}`），全部成功才把 `ui_opened` 清 None。
5. **`workbench down` 部分失败仍写 `restored_at`**：旧逻辑无条件写 `restored_at`/`moblock_locked=false`，哪怕 tp/param/moblock 步骤失败，后续重试一直返回 `already_restored`，无法补还原。修复：逐步骤判 `all_ok`；全部成功才写 `restored_at` 并 `restored:true`；失败则 `pop("restored_at")`、`last_restore.ok=false`、`restored:false`，只按实际成功清理 `moblock_locked`/`ui_opened`，备份保持可重试；输出 warnings。
6. **`sky` 复用上次 down 留下的高空平台会误报失败**：`down` 故意保留高空平台，但 1.9.0 `_workbench_up` 见 `placed==0` 就报错，同一位置第二次 `run` 必失败（格已非空气被 skipped）。修复：`testmod.lua` `build_sky` 统计已有同类平台 `reused` 并返回 `reused=~N`；modgen 只有 `placed==0 且 reused==0` 才判失败，`reused>0` 则 success + warning `sky 复用已有平台方块 reused=N`。
7. **`size` 偶数校验缺失**：JSON 文案写「奇数 3~15」但 `_coerce` 只查 min/max；传 `size=6` 时 layout 记 6×6 而 testmod `build_sky` 自动 +1 变 7×7。修复：`_coerce` 支持 `odd:true`，两个预设 `size` 标记 `"odd": true`，偶数报 `PresetError` → workbench `invalid_param`。
8. **小修**：`testparams` parser 补 `--seq N`（代码原已支持 getattr(args,"seq")，只是未暴露）；`workbench run` 无目标预设却传 `--expect-log` 时写 warning（原先静默忽略）；`references\lua-api.md` §8.3 标题/命令列表升级到 1.9.1 并补 `mwp`/TEST_PARAMS 协议段。
9. **文档/版本**：`SKILL.md` v1.9.1（顶部 1.9.1 修复块、命令速查、§G/§I 第 7/9 条、标题与安装包名）；`README.md` 1.9.1 新章节；`modgen/testmod.lua` BOOT `version=1.9.1`；`modgen/test_params.lua` 注释 1.9.1；`installer/build.ps1`、`installer/mwce.iss`、`tools/runlog.py`、`tools/vdesk_viewer.ps1` 版本 1.9.1。
10. **测试**：`tests\test_workday_19.py` 增至 17 项——新增 `test_workbench_up_test_param_no_response_and_reused_sky`、`test_workbench_down_closes_ui_and_retries_after_partial_failure`，更新 up/down/run 断言（`--test-param` 走 `_tp_rpc` 的 `mwp ... set fuelNeed nb`，down 含 `mwp ... clear`），`test_testmod_lua_v19_commands` 断言 1.9.1/`reused=~/CurEventParam`；`tests\test_feedback_18.py` 版本断言升 1.9.1；全套 8 个测试文件预期 90 项全过。

### 构建 / 安装 / 校验（2027-01-01 晚）
- 单测：`tests\test_workday_19.py` 17 项 OK；全套 `python -W ignore -m unittest discover -s tests` **90 tests OK**（16.1s）。
- 构建：`installer\build.ps1 -Version 1.9.1` → `dist\MWCE-Setup-1.9.1.exe`，**3,299,070 字节**，SHA256 `3B235A0074D053D3693017F90B773835477A4E80866F869A8F464431D2785313`。
- 静默覆盖安装：`MWCE-Setup-1.9.1.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="C:\Users\Roy\AppData\Local\Programs\MWCE"` 退出码 0；pip 重装 `miniworld-mcp 3.2.0` + `mwrc-console 2.0.1`、venv 依赖验证通过；`config.local.json` 保留（owid 沿用、vdesk=True、show_actlog=True）；`install_result.txt` 无旧 exe 锁冲突。
- 哈希核对：仓库 vs 安装版 15 个关键文件（SKILL/README/NOTES/lua-api/ugc_surface×2/modgen.py/testmod.lua/test_params.lua/env_presets.py+2json/runlog.py/vdesk_viewer.ps1/mwctl.py）SHA256 全部一致（diff_count=0）；user_skills 副本同步 6 文件（SKILL.md / NOTES.md / lua-api.md / ugc_surface txt+json / mwctl.py）哈希一致。
- 安装版离线冒烟：`workbench list` 正常；`workbench run click_block --dry-run --test-param fuelNeed=1` 输出 `steps` 含 `op:test_param, cmd:mwp, chat:"mwp e set fuelNeed nb"` 与 `relaxed_notice`；`testparams set fuelNeed 1 --dry-run` → `mwp fhgij set fuelNeed nb`；`testparams list --seq 1234 --dry-run` 接受 `--seq` 并输出 `mwp bcde list`。

- git：功能提交 `c405a32`（v1.9.1 审计修补）已推 `origin/main`（本机直连超时，临时 `git -c http.curloptResolve="github.com:443:140.82.114.4" push origin main` 成功）；本 NOTES 补记提交见后续 docs 提交。

### 未做的真机项（照旧，需游戏注入后单独验证）
- `workbench up/run/down` 真实链路（mwtest 1.9.1 未部署；涉及向当前世界写高空平台/方块，未获授权）；
- `modgen testparams` 与被测脚本内嵌 `test_params.lua` 的真实聊天往返（`TP:attach` 真机未测）；
- 1.8.0 遗留真机四项（`world id-map/get --with-uuid` CLI、`world set/restore` 自定义方块、`world click-block` vdesk 自动右键/`block_broken`/`--shot`、`testenv` 真实链路）未做。

---

## ㊳ 1.12.0 测试环境动作层扩展：actions[] 多步流水线（2027-01-02）

1. **声明 schema（`modgen/mwce_testenv/spec.py`）**：`TOP_LEVEL_KEYS` 新增 `actions`；`ACTION_TYPES = click | ui_click | spawn_egg | use_item | wait | expect_log | shot | none`；`ACTION_KEYS` 新增 `item, count, confirm`。`EnvActionSpec.from_any(value, where="action")` 支持 `where` 错误路径；`click` / `ui_click` 必填非空 `target`；`expect_log` 类型必填模式字符串或数组；`shot` 类型必填非空标签；`use_item` 的 `item` 支持 int 或非空字符串、`count` 为 1..64 默认 1；`confirm` 仅 `ui_click`；`item/count` 仅 `use_item`；`spawn_egg_pad` 仅 `spawn_egg`。`SpawnEggPadSpec.from_any(..., where=...)` 同步支持错误前缀。`EnvSpec` 新增 `actions: list[EnvActionSpec] | None`、`effective_actions()`；`action` 与 `actions` 同时非空报 `conflict`；`actions` 必须为 1..64 个对象；`to_dict()` 显式 actions 时输出 `actions` 并保留 `"action": null`。校验 `unknown_object` 路径按 `action.target`（旧）或 `actions[i].target` 报，并按步检查 `spawn_egg` 的基岩/垫块规则。
2. **规划（`modgen/mwce_testenv/planner.py`）**：生物蛋垫块从单 `spec.action` 扩展为遍历 `spec.effective_actions()` 的 `egg_pad_entries` + `egg_pad_by_local` + `egg_pad_by_step`，每个 `spawn_egg` 步骤独立垫块；同一地板格不同材质报 `conflict`，相同材质可共用一格；构建 ops 仍 role=`spawn_egg_pad`。动作计划逐步骤生成：`state_plan["action"]` 保留旧单步结构，显式 actions 时 `state_plan["action"]=None` 且 `state_plan["actions"]=[...]`；每步按类型补齐 click 的 `status/click_local/click_world/object_status`、spawn_egg 的 `floor_spawn_egg_placeable/base_floor_spawn_egg_placeable/spawn_egg_pad/spawn_egg_target_world/spawn_egg_target_source`、wait 的 `sleep`、expect_log 的 `patterns`、shot 的 `tag`、ui_click 的 `selector`，none 为 noop。
3. **运行时流水线（`modgen/mwce_testenv/runtime.py`）**：新增 `_action_plans_for(rec, spec_obj)`（优先 `state_plan.actions`，否则 `[state_plan.action]`，再回退 spec）；`_action_context` 返回 `action`（当前步/首步）、`actions`（全部步）；`_execute_action` 逐步调用注入的 `action_executor(ctx)`，每步 ctx 带当前 `action`、全部 `actions`、`action_index`（1-based）、`action_total`、`pipeline`；`none` 不调用执行器；任一步 `not ok` 即停；每步结果加 `index`；聚合 `warnings`、`spawned_objids`。失败时顶层复制失败步字段（`stage/error_kind/error/hint/diagnostics` 等）并写 `steps/total_steps/completed_steps/failed_step_index/failed_step/pipeline`；成功后单步保持旧结果形状（加 `total_steps/completed_steps`），多步返回 `{ok:true, executed:true, type:"pipeline", pipeline:true, steps:[...], total_steps, completed_steps, spawned_objids?, warnings?}`。旧单 `action` 兼容；`run_action` 仍累积 `action_spawned_objids` 并写 `last_action`。
4. **执行器（`modgen/modgen.py`）**：`env act` help 改为动作流水线。新增 `_env_debug_log_snapshot`、`_env_match_log_patterns`、`_env_poll_logs`、`_env_clear_debug_logs`、`_env_capture_shot`、`_env_ui_find_matches`（`name:`/`text:`/`cls:`/`id:`/`path:`，含 `/` 或 `path:` 走 fgui snapshot root=all）、`_env_ui_pick_target`、`_env_ui_match_score`（优先真实 GButton/可点击目标，修复父容器聚合文本误选）、`_env_after_input`（等待 + 日志断言轮询 + 可选 shot）、`_env_ui_click`（fgui find + act op=click，声明 expect_log 时点击前清日志，`confirm` 透传）、`_env_use_item`（可选 `Backpack:AddItem(u,item,count)`，等 0.4s，声明 expect_log 时清日志，屏幕中心 `mwctl click 648 391 --allow-captured --right`，之后 `_env_after_input`）、`_env_expect_log`（独立轮询当前缓冲，失败 `action_expect_log`）。`_env_action_executor` 直接处理 wait（`asyncio.sleep`）、shot（mwctl snap）、ui_click、use_item、expect_log、click/spawn_egg（保持原 world click-block + 生物差集逻辑）；不支持的 type 返回 `action_unsupported`，通道异常返回 `action_channel_failed`。
5. **真机验收（`modgen_test`，owid=83491291913127，vdesk/game session 2）**：
   - `v112_pipeline@v1`（3×3×3 岩石封边封顶，`actions=[wait 0.2, shot v112_wait_shot, expect_log MWTEST timeout 1.0]`）：`env new` 返回 `type:"pipeline", pipeline:true, total_steps:3, completed_steps:3`，shot 存 `modgen/logs/snaps/20270102_144058_v112_wait_shot.png`，expect_log 命中 `MWTEST` 4 条；`env end` 清场 98 格（27 格已空气）、还原光照/时间/天气/刷怪锁、玩家回 `[212.5,72,800.5]`。
   - `v112_use_item@v1`（5×3×5 岩石房，`actions=[use_item item=13400 count=1 wait=1.0 shot=v112_use_item, wait 0.2]`）：`Backpack:AddItem` 返回 `ADD ok=true ret=1`，快捷栏蛋被右键消耗，截图可见生物近景；UGC 查询外包盒 `Area:GetAllCreaturesInAreaRange` `N=1`（objid 4296496372）；`env end` `entity_cleanup` 自动清掉该未登记生物（`discovered_objids=[4296496372]`, `area_scan.after.count=0`），清场 170 格。
   - `v112_ui_click@v1`（临时 dialog_panel UI 由 `ui create` 建、`ui test-open` 打开，测后关闭并 `ui delete --confirm`）：首轮 `fgui find text=看看商品` 返回 3 个候选，旧 `_match_score` 误选对话框父容器 `GComponent ref=69692`；新增 `_env_ui_match_score` 后 `env act` 选中真实 `GButton ref=69699 path=0/4/0/0/0/4`，`fgui act op=click` 返回 `via:"InputProcessor:simulateClick", epoch:1`，shot 正常。
   - `v112_fail_pipe@v1`（`actions=[wait 0.1, ui_click name:no_such_v112_node, shot v112_should_not_run]`）：`env new` 退出码 1，`error.kind=action_ui_not_found`、`stage:"action"`，`error.detail.action` 显示 `completed_steps=1, total_steps=3, failed_step_index=2, failed_step.type="ui_click"`、`steps` 仅前两步（wait ok / ui_click fail），第 3 步未执行；实例仍 `state:"active"`；`env delete` 清场 25 格成功。
   - 真机清理后 `env list` 为空、`ui list` 为空。
6. **测试/文档/版本**：`tests/test_testenv_core.py` 新增 actions 解析/校验/规划与多 pad 冲突测试；`tests/test_testenv_runtime.py` 新增 ActionPipelineTests（顺序/聚合、失败即停保持 active、none 跳过）与 CLI 失败信封/`env act` 重跑测试；`tests/test_testenv_cli.py` 新增 `ui_click` 评分 + 清日志先后顺序测试；`test_testenv*.py` **129 项**、全量 `discover` **264 项通过**。`SKILL.md`/`README.md`/`NOTES.md`/`lua-api.md` 更新；`installer`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.12.0；`dist\MWCE-Setup-1.12.0.exe` 构建并静默覆盖安装。
7. **已知边界**：`use_item` 不校验快捷栏是否成功消耗或目标脚本是否收到使用事件，需配 `expect_log` 断言；`ui_click` 依赖 fgui simulateClick，不需要真实鼠标/捕获态，受保护节点仍需 `confirm:true`；独立 `expect_log` 只读当前 200 条缓冲不主动清空，长流水线应避免中间日志溢出。

---

## ㊲ 1.11.1 测试环境生物生命周期收口（2027-01-02）

1. **`env use` 同步声明生物**：`backend.py` 新增 `list_creatures_in_area(outer_world)`（UGC `mwce_env_list_creatures_in_area`，调用 `Area:GetAllCreaturesInAreaRange`）与 `creature_status(objids)`（UGC `mwce_env_creature_status`，调用 `Actor:IsExist`）。`runtime.py` 新增 `_query_area_creatures`、`_creature_alive_map`、`_sync_record_entities_for_use`；`use()` 在 `_repair_record` 后调用。缺失的 `entities` 按原 `mob_id`/数量/坐标补生成并更新 item `objids`/`positions`/`rebuilt`；重建抛 `use_entity_rebuild_failed`（会回滚已新生成 objid），kept 快照失败时尝试 `freeze_instance` 回退 kept，active 环境失败保持 active 并上抛。动作层 `spawn_egg` 生物存活保留，缺失返还 `missing_action_objids` + warning，并把 `runtime.action_spawned_objids` 收敛为仍存活列表。
2. **清场前全外包盒清生物**：`_despawn_record_entities` 收集 `runtime.entities.spawned_objids`、`entities.items[].objids`、`runtime.action_spawned_objids`、`runtime.action.spawned_objids`，再扫外包盒取补集 `discovered_objids`，合并后 `despawn_creatures`，随后二次扫描外包盒并补杀残留；仍有残留或 despawn 失败抛 `entity_cleanup_failed`，`env end` 非 keep / `env delete` 在 `_apply_clear_ops` 前失败并保留方块供重试。返回含 `status/requested/items/warnings/tracked_objids/discovered_objids/area_scan`。`env end --keep` 不走清理保留生物；后端扫描失败/不支持时退化为按 tracked objid 清理并追加 warning。
3. **真机暴露并修复的 `confine` 缺陷**：
   - 顶玻璃原来放在实体格 `y+1`（生物头部所在格），真机 `嘟嘟鸟`（3400）生成后当场消失；改为 `y+2`（头顶之上，planner `_plan_entity_at`）。`inner` 高度不足时 `y+2` 超出外包盒会按原校验报 `entity_placement_failed`。
   - 生成坐标原来直接用实体格整数角点 `[x,y,z]`，在 1×1 玻璃围笼/贴墙格中碰撞体积压进相邻实心块同样当场消失；改为 `_creature_spawn_pos` 取方块中心 `(x+0.5,y,z+0.5)`，`_spawn_entities` 与 `env use` 重建共用。真机修复后围笼内生物 2 秒后仍 `Actor:IsExist=true`、`Area` 扫描可见。
4. **真机验收（`modgen_test`，owid=83491291913127，vdesk/game session 2）**：
   - 环境 `mobUseReal2@v1`（无围笼，嘟嘟鸟 `at=center`）：`env new` 生成 `objid=4296494966`；`env end --keep` 后 `Actor:IsExist=true`、`area=1`；`env use` 返回 `entities.status=verified, rebuilt=0` 不重复生成；UGC `DespawnActor(4296494966)` 后在 active 上 `env use` 返回 `status=already_active, entities.status=rebuilt, new_objids=[4296494992]`；随后手动生成未登记额外生物 `4296494993`，`env end` 返回 `entity_cleanup={status:"applied", requested:2, tracked_objids:[4296494992], discovered_objids:[4296494993], area_scan:{before:{count:2}, after:{count:0}}}`，UGC 复查 `area=0`、地板/玻璃全 0、玩家回原位 `[212.5,72,800.5]`。
   - 环境 `mobUseReal@v1`（围笼，嘟嘟鸟）：修复后顶玻璃在 `[236,153,800]`（头部格 `[236,152,800]` 空气），生成 `objid=4296495071` 位于 `[236.5,151,800.5]`，2 秒后存活；`end --keep` 后存活；强制 `DespawnActor(4296495071)` 后 `env use` 重建 `4296495097` 并稳定存活；`env delete` 清扫并 `area=0`、方块全 0。
   - 修复前真机曾分别观察到 `confine=true` 生物在 `env new` 后立即 `Actor:IsExist=false`/`area=0`；10 秒内定位为顶玻璃+整数角点碰撞。
5. **测试/文档/版本**：`tests/test_testenv_backend.py` 新增 `list_creatures_in_area` / `creature_status`；`tests/test_testenv_runtime.py` 扩展 `FakeBackend`（`creatures`/`extra_creatures`/`fail_area_scan`）并新增 use 重建/存活保留/失败回滚/active 补建、delete/end 外包盒清扫、清扫失败保留方块、动作生物保留/缺失 warning 等用例；`tests/test_testenv_core.py` 补围笼顶玻璃位置断言；全量 `discover` **257 项通过**。`SKILL.md`/`README.md`/`NOTES.md`/`lua-api.md` 更新；`installer`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.11.1；`dist\MWCE-Setup-1.11.1.exe` 构建并静默覆盖安装。

---

## ㊱ 1.11.0 测试环境动作层接通（2027-01-02）

1. **动作层执行器**：`modgen/modgen.py` 新增 `_env_action_executor(ctx)`，复用 `world click-block` 的 `cmd_world_click_block`；`planner.plan_env` 为 `spawn_egg` 新增 `spawn_egg_target_world`（有 `spawn_egg_pad` 取垫块世界坐标，否则玩家站位脚下地板格的**世界**坐标）与 `spawn_egg_target_source`（`spawn_egg_pad` / `player_station_foot`），修掉了无垫块时误用局部坐标 `[1,0,1]` 的坑。`click` 用 `action.click_world`、按钮取声明值（默认走 vdesk 自动右键）；`spawn_egg` 用上列目标世界坐标、默认右键；`wait` / `expect_log` / `shot` 复用 click-block 的现有链路。
2. **运行时与 CLI**：`EnvRuntime` 新增可注入 `action_executor`，`new` 在建壳/状态/生物/传送/姿态之后执行声明动作，失败只写入 `runtime.action` 并保留 active，不抛异常、不自动清场；新增 `run_action(ref=None)` 供 active 环境重跑并写 `runtime.last_action`；`modgen env act [ref]` 接入。`new/act` 动作失败返回 `mwce.result.v1` 失败信封：`error.kind` 取动作 `error_kind`、`stage:"action"`，`detail.instance_id` + `detail.action` 带完整动作明细，退出码 1。
3. **`spawn_egg` 前后生物差集与清理**：动作执行前/后各调一次 UGC `Area:GetAllCreaturesInAreaRange({x=minx,y=miny,z=minz},{x=maxx,y=maxy,z=maxz})`（注意 `Area` 命名空间不在 2027-01-01 全量扫描归档里，但真机可用；`World:FindNearActorListByObjType` 多种参数组合均返回 false，不采用；`World:getActorsByBox` 为 nil）。新增生物 objid 写入动作结果 `spawned_objids` 与实例 `runtime.action_spawned_objids`（`env act` 多次重跑会累积去重）；`_despawn_record_entities` 把 `runtime.entities.spawned_objids`、`runtime.action_spawned_objids`、`runtime.action.spawned_objids` 合并后统一 `World:DespawnActor`，`env end/delete` 自动移除蛋生成的生物。若右键点击成功但前后无新生物，动作返回 `ok:false`、`stage:"verify"`、`error_kind:"action_spawn_egg_no_creature"`，提示检查快捷栏手持生物蛋、落点可达、`action.wait` 是否足够（空手不再假成功）；环境保持 active，可用 `env act` 重跑。若范围读取失败则只追加 warning `未能读取环境内生物快照…`，仍按点击结果返回。
4. **真机验证（`modgen_test`，owid=83491291913127，vdesk/game session 2）**：
   - `act_click_test@v1`：`env new` 自动点击石头目标成功（`clicked=true`、`aim.hit=true`、`target_after.id=104`、`block_broken=false`），`env end` 清场 125 格并还原玩家 `[212.5,72,800.5]`。
   - `act_fail_test@v1`：动作声明不存在的日志断言，`env new` 退出码 1、`error.kind=action_expect_log`、`stage=action`，环境仍 active；`env act` 重跑同样失败；`env end` 正常清场。
   - `act_egg_track@v1`：先用 UGC `Backpack:AddItem(u, 13400, 1)` 给快捷栏放入「生物蛋-嘟嘟鸟」（itemdef id 13400），`env new` 的 `spawn_egg` 自动化 `wait` 1.0s + `shot`：`spawned_objids=[4296494294]`、`area_creatures_before=0`、`area_creatures_after=1`；随后空手 `env act` 退出码 1、`error.kind=action_spawn_egg_no_creature`，环境仍 active；`env end` 自动清理 `entity_cleanup={status:"applied", requested:1, items:[{objid:4296494294,status:"despawned"}]}`、清场 98 格、玩家回原位、`env list` 为空；UGC 复查环境范围生物 0、快捷栏为空。
   - 教训：上一轮 `act_egg_test@v1` 的蛋生成生物最初不在受控 `entities` 列表，需要手动 `World:DespawnActor(4296494195)` 后 `env end`；本轮差分跟踪正是为补这个缺口。
5. **测试/文档/版本**：`tests/test_testenv_runtime.py` 新增 `ActionExecutionTests`（click/spawn_egg 目标解析、动作失败保持 active 与 `env act` 重跑、`spawn_egg` 生成 objid 登记与 `env end` 清理、重跑累积）及 CLI 动作失败测试；`tests/test_testenv_core.py` 补 `spawn_egg_target_*` 断言；全量 `discover` **247 项通过**。`SKILL.md`/`README.md` 增 v1.11.0 说明与 `env act` 速查；`installer`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.11.0；`dist\MWCE-Setup-1.11.0.exe` 构建并覆盖安装。验收记录同步到 `ROY66694/docs` 的 `notes/2027-01-02-*.md` 与 `releases/v1.11.0-*.md`。
6. **已知边界**：`env use` 仍只补方块/重应用状态，不重建 `entities` 与动作生成的生物；`spawn_egg` 判定依赖外包盒范围查询，若未来 UGC 范围 API 失效会降级为 warning 而非硬失败。

---

## ㉟ 1.10.0 测试环境主线起步（2027-01-02）

1. **底座与测试环境**：新增 `modgen/mwce_base` 与 `modgen/mwce_testenv`，`modgen env` 接入 `validate / plan / new / end / delete / use / list / show / save-preset / preset list|save|show|delete|instantiate`。声明支持 `inner / enclosure / materials / protection / lighting / moblock / time / weather / player / objects / entities / action / cleanup`；`env new` 后保持 active，`env end` 默认回原位、还原状态并清空外包盒（`--keep` 存不可变快照），`delete` 强制清场删记录，`use` 原地补块并重新应用状态。
2. **光照**：`lighting.mode=auto|fixed` 逐格 `GetLightByPos/SetLightByPos`，0.8s 延迟回读 + 最多 2 轮重试，结束/删除按 `_G.__MWCE_ENV_LIGHT_BACKUP` 还原；真机验证 auto（默认 12）、fixed（7）与还原。
3. **批量读写**：`LuaWorldChannel.read_blocks/write_blocks` 走单次 `mode=global` Lua（`_G.CurWorld`、`BATCH_SIZE=512`），运行时建环境/清场/回滚/补修优先批量并保留单格回退；真机 3×3×3 `new` 2.26s、`end` 0.94s、`delete` 0.31s。
4. **基岩垫块与生物生成**：基岩默认不可放生物蛋，`action.spawn_egg_pad` 只替换地板一格；顶层 `entities` 支持生物别名/数字 id、`count`、`at`、`confine`，`confine:true` 默认四周+头顶透明玻璃块（方块 id 632），`World:SpawnCreature` 生成、`World:DespawnActor` 清理，默认玩家 center 冲突时自动避让；真机验证鸡 3400 落在 `[208,151,805]`、objid `4296493343`、`env end` `despawned`、`env new --preset` 重跑成功。
5. **预设短命令**：`env new --preset <名> [--overrides JSON]`，`validate/plan` 同样支持；`env preset instantiate` 的 CLI 信封自动解包；`env save-preset --include/--exclude` 稀疏字段可自由选择。
6. **文档/版本/测试**：`SKILL.md` 增 `modgen env` 速查与 v1.10.0 说明，`README.md` 增 1.10.0 章节，`testmod.lua`/`test_params.lua`/`runlog.py`/`vdesk_viewer.ps1`/`installer` 默认版本升 1.10.0；离线单测 **238 项通过**。
7. **发布**：`dist\MWCE-Setup-1.10.0.exe` 构建并静默覆盖安装；验收记录同步到 `ROY66694/docs` 的 `notes/2027-01-02-*.md` 与 `releases/v1.10.0-*.md`。

---

## ㊴ 1.13.0 测试环境内置预设与边界矩阵验收（2027-01-02）

1. **内置预设**：新增 `modgen/mwce_testenv/builtin_presets.py`，提供 `empty_room` / `click_block` / `mob_cage` / `action_pipeline` 四套稀疏模板（`source="builtin"`、`title`、`description`、`saved_fields`/`unspecified`/`spec`），每次 `builtin_presets()` 返回深拷贝，不写入用户 `presets.json`。`click_block` 生成命名 `target_block` 并自动 `action.click`；`mob_cage` 生成鸡 `chick`（`at=[2,1,2]`、`confine:true`）并让玩家站在角落 `look_at:"chick"`；`action_pipeline` 跑 `wait 0.3 → click → wait 0.2 → shot action_pipeline` 四步。
2. **store/CLI 接入**：`PRESET_FIELDS` 补 `actions`（`save-preset` 与内置模板可保留多步流水线）；`list_presets` 透传 `title/description`；`cli.py` 在 `_spec_from_args`、`preset list/show/instantiate` 传 `include_builtin=builtin_presets()`；`modgen.py` 的 `env validate/plan/new --preset` 与 `preset list` help 覆盖内置名。同名用户预设优先展示/实例化，内置不可删，删除同名用户预设后内置重新可见。
3. **离线测试**：新增 `tests/test_testenv_builtin_presets.py`，更新 `tests/test_testenv_cli.py`（列表含内置、用户覆盖、不可删、删除后恢复）；`test_testenv*.py` **132 项**、全量 `discover` **267 项通过**（约 24.1s）。
4. **真机内置预设（`modgen_test`，owid=83491291913127）**：`empty_room`（origin `236,150,800`、5×4×5、build 194/194、lighting 12、end 清 194/294）；`click_block`（3×3×3、build 99/99、目标 `[236,151,800]` 方块 104、click 命中 3 轮）；`action_pipeline`（3×3×3、4/4 步成功，截图 `modgen/logs/snaps/20270102_152136_action_pipeline.png`）；`mob_cage`（5×4×5、鸡 objid `4296497410` 位于 `[238.5,151,802.5]`、四壁/顶玻璃 632、底石 104、end 清 199/294 并 despawn）。
5. **边界矩阵真机**：`b_count3` 同格 `count=3` 限制笼生成 3 只均存活、`env use` 校验 `checked=3, rebuilt=0`、end 全 despawn；`b_top_open` `confine.top=false` 顶部保持空气并给未封顶 warning；`b_bottom_air` 实体悬空 `[2,2,2]` 自动补玻璃底（`entity_cage=6`）；`b_no_at_confine` 未写 `at/anchor` 自动落中心 `[2,1,2]`；`b_at_noconfine_multi_free` `at=[3,1,3], count=2, confine:false` 不建笼、生成 2 只并全清理；`b_conflict_cage_entity` 生物落点与限制笼重叠返回 `entity_placement_failed`（`stage=new`），无方块残留、`env list` 无新增。
6. **`use_item` 真机复核**：`b_use_item` 给 2 个嘟嘟鸟蛋（itemdef 13400）后右键；准星对墙时 `ok=true/clicked=true` 但不消耗不生成（既有口径：不校验手持/触发结果）；瞄准地面后重跑，蛋数 4→5、生成 1 只生物，`env end` 由 `discovered_objids` 清扫（area 1→0）。真机过程中一次角色死亡界面（原因未查明，`player_returned=true`）由 UI「继续尝试」免费复活后恢复；随后复跑 `empty_room` 建/清场后 100 血、`state=play`，未复现。
7. **未验证/后续**：`ui_click` 绑定 ScriptDev 的 Lua 回调端到端仍未实测（当前世界 `ui_script_count=0`）；后续路线为 experimental 字段、长时/性能测试等。

---

## ㊵ 1.14.0 UI 界面脚本数据绑定打通 + `ui_click` 回调端到端真机验收（2027-01-02）

1. **背景**：v1.12.0 的 `ui_click` 只验证了点击真实 GButton，未验证「点击 → 界面 ScriptDev Lua 回调」；历史创建界面脚本只能点 UI 编辑器顶栏「脚本」按钮（P0 红线，会拉起 VisualCode 卡死 `minigameapp`）。MCP `create_component(component_scope="ui")` 建的 ScriptDev 不绑定 UI 工程，`--open-ui` 不 boot。
2. **官方数据绑定路径（解密源码 + 运行时确认）**：
   - 组件资源：`GetInst("UGCCommon"):CreateTriggerScriptID()` → `UGCGetInst("ComponentsMgr"):AddMapScriptInfo(sid, ComponentSourceType.ScriptDev, {ObjType.UI}, displayName)` → `CreateScriptDefalutFile(sid, {ObjType.UI}, displayName)`；`ObjType.UI` 的默认模板是 `TemplateUI`（`GetScriptDefalutCode({ObjType.UI})` 约 2.8KB）。`UGCGetInst("UGCCommon")` 为 nil（要 `GetInst`），`UGCGetInst("UIProjectLibMgr")` 为 nil。
   - 场景树绑定：`UGCGetInst("UIObjectMgr")._uiProjects[uiid]` 是 UI 工程对应的场景树节点（table，非 userdata）。`node:SerializeTo(t, SceneTreeDefine.SerializeType.NormalSerialize)` 能看到 `components` 列表（原有 `UIProjectSet` + ScriptDev）；`node:CreateComponent(sid)` 直接把 ScriptDev 挂进该节点，`uo:SetUICmpRef(sid, uiid, true)` 维护 cmpRef。
   - 落盘：`uo:OnSaveEditData(uiid)` + `uo:OnSaveEditData()` + 当前打开模型 `GetInst("UIEditorModelManager"):getCurOpenModel().data.pUIProject:Save()`；观察 `customui\userdefault\<uiid>\project.proj`（1857→1858 B）与 `ugc\scene\prefabs\ui\<uiid>.uprefab`（941 B）同步更新；`uo:ReadData(uid).treeData.components` 回读包含 sid。`ui-script create` 返回 `save:"tree=true,scene=true,proj=true"`。
   - 必须先用 `ui_project open_editor` 打开工程（`_uiProjects[uiid]` 才在内存里）。
3. **新增 CLI（`modgen/modgen.py`）**：
   - `ui-script create --uiid <U> [--display-name N] [--file x.lua] [--force]`：打开编辑器 → 绑定 Lua 检查已有 c* 组件（默认复用返回 `existing:true`，`--force` 才新建）→ 新建/绑定/落盘 → 可选 `component_code save check:true`。`--file` 有静态检查 error 会在打开编辑器前直接拦截。
   - `ui-script bind --uiid <U> --script-id c... [--file x.lua]`：已有 ScriptDev 绑定到 UI 工程。
   - `ui list`：新增 `bound_script_components` / `ui_script_components[].bound_uiids`，`script_components` 优先实际绑定再补 id 前缀。
   - `ui-script get/save --uiid <U>`：先查实际绑定（`matched_by:"bound"`），不再依赖 id 前缀/源码含 uiid。
   - 离线测试：新增 `tests/test_ui_script_bind.py` 10 项（bound map 解析、bound 优先、前缀回退、create 成功/幂等/写文件/静态拦截、bind 缺参/传 sid、ui list 绑定展示）；全量 `discover` **277 tests OK**（约 28.7s）。
4. **真机验收 A（手工数据路径，`modgen_test` owid=83491291913127）**：
   - 用此前已落盘的临时 UI 工程 `mwce_uicallback_tmp`（uiid `7726115059860757415-9305`，重启进世界后 `modgen ui list` 自动重新索引并 `modgen ui open` 成功）做绑定；新建 ScriptDev `c77261199002889000079306`（`MWCE界面回调`），`CreateComponent` 后 `SerializeTo` 看到 components=[UIProjectSet, c7726...79306]；`ui list` 显示 `script_components=[c7726...]`、`bound_uiids=[7726...-9305]`。回调代码 `OnStart` print `[MWCEUICB] ONSTART` + `AddTriggerEvent(TriggerEvent.UIButtonClick, self.OnUIButtonClick, "7726115059860757415-9305_4")`；`modgen run --script testmod.lua --name mwtest --keep-playing --open-ui <uiid> --timeout 12 --log-tag MWTEST` 日志出 `[MWCEUICB] ONSTART` 与 `REG ok=true err=nil`；`fgui` 点「确认」后日志出 `[MWCEUICB] HIT CoustomUI=7726...-9305 CurEventParam=table: ... btnelenemt=7726...-9305_4 eventType=UI.Button.NewClick eventobjid=1422`。说明脚本随 UI 打开自动 boot，且 `UIButtonClick` 事件确实能到达 Lua。
5. **真机验收 B（新命令全链路，临时 UI + 回调 + testenv `ui_click`）**：
   - `modgen ui create --name mwce_bindtest --template dialog_panel` → uiid `7726121704175164327-9308`（6 节点，button `mcp_dialog_choice_buy` id `7726121704175164327-9308_5`，text `看看商品`）。
   - `modgen ui-script create --uiid 7726121704175164327-9308 --display-name MWCE绑定测试 --file mwce_bindtest_cb.lua` → `ok=true, component_id=c77261217814845756559310, created=true, bound=true, listed=true, save="tree=true,scene=true,proj=true", saved=true, bytes=663`；再次 create 返回 `existing=true, created=false, already_bound=true, bound_scripts=[...]`（幂等）；`bind --script-id 同` 返回 `already_bound=true`；`ui-script get --uiid` 返回 `matched_by:"bound"`。
   - `modgen run --script testmod.lua --name mwtest --keep-playing --open-ui 7726121704175164327-9308 --timeout 12 --log-tag MWTEST` → `phase=passed`、`other_component_errors=[]`，日志见 `[MWCEB2] ONSTART` / `[MWCEB2] REG ok=true err=nil`。
   - `modgen env new --preset empty_room --overrides '{"actions":[{"type":"ui_click","target":"name:7726121704175164327-9308_5","expect_log":["[MWCEB2] HIT"],"wait":0.3},{"type":"shot","shot":"uicb_cli_e2e"}]}'` → `ok=true, total=4511ms, steps 2/2`；`ui_click` 命中 GButton（`name_path=.../7726121704175164327-9308_5 text=看看商品`、`via=InputProcessor:simulateClick`），`matched_logs[0]={expect:"[MWCEB2] HIT", hit:true, count:1, sample:"... [MWCEB2] HIT CoustomUI=7726121704175164327-9308 ... CustomUI=7726121704175164327-9308 btnelenemt=7726121704175164327-9308_5 eventType=UI.Button.NewClick eventobjid=142264"}`；截图 `20270102_161912_uicb_cli_e2e.png`。
   - 清场：`env delete env@v1` → `cleanup.cleared=194, verified=true, player_returned=true`（仓库版 env store 也清理）；`ui delete --uiid` 两个临时 UI 均 ok（`ui list total=0`），再 `modgen delete --uiid c77261217814845756559310` 与 `c77261199002889000079306` 删除草稿 ScriptDev，`modgen list` 只剩 `mwtest`/`tp_probe`。
6. **踩坑 / 注意**：
   - `UGCGetInst("UIProjectLibMgr")` 是全局 userdata 而非 `UGCGetInst`；不要对其方法循环枚举未确认参数（历史上 `GetProjectCount(0..7)` 直接把 `minigameapp.exe` 打崩）。
   - 重启后 `modgen ui list` 初期曾 `total=0`，重新进世界后从磁盘自动重新索引；`modgen ui open` 前先确认工程在列表中。
   - 进入试玩后 `modgen state` 的 `isEditorMode` 变为 false；用 `ensure_editor(b)` 点 `m2_EditorBackBtn` 可返回编辑器（约 1 次 click）。
   - `modgen run --open-ui` 试玩时，之前绑定过且 `bound_to_scene=true` 的其它 UI 脚本也可能同时 OnStart（验收 A 的旧工程脚本与验收 B 新脚本同秒打印 ONSTART），不影响断言，但用 `--expect_log` 时要用脚本独有标记。
   - 验收后临时 UI 工程已删，但 UI 脚本资源条目需另行 `modgen delete --uiid <scriptId>`；`ui delete` 不会自动删 ScriptDev 组件。
7. **版本与交付**：版本升 **1.14.0**（`installer\build.ps1`/`installer\mwce.iss`/`tools\runlog.py`/`tools\vdesk_viewer.ps1`/`modgen\testmod.lua`/`modgen\test_params.lua`/`SKILL.md`/`README.md` 同步，测试断言改 1.14.0）；重建安装包 `dist\MWCE-Setup-1.14.0.exe`：3,428,268 字节（约 3.27 MB），SHA256 `66A3B6C7791730964E0600AD640BF66C67889570034D1276ED78DE81202F99B2`，ProductVersion/FileVersion=1.14.0。
8. **未验证/下一步**：`use_item` 对墙无消耗/无生成但返回 ok=true 的行为仍按既有口径不校验；experimental 字段、长时/性能测试、ui_click `confirm:true` 受保护节点场景未在本轮复测。

## ㊶ 1.14.1 `use_item` 结果校验 + 真机对墙/对地验收（2027-01-02）

1. **目标**：补掉 `use_item`「对墙右键也返回 ok=true」的假阳性。声明 `modgen/mwce_testenv/spec.py` 的 `use_item` 新增 `verify: bool = True`（仅 `use_item` 可带；非布尔 `invalid_type`；其它动作带 `verify` 报 `invalid_param`；`to_dict()` 对 `use_item` 输出 `verify`）。
2. **执行器**（`modgen/modgen.py`）：
   - `_env_item_count(b, item)`：UGC `Backpack:GetItemNum(u, item, false)` → `CNT ok=true num=N`，读不到返回错误。
   - `_env_shortcut_place_item(b, item, count)`：扫描 `BackpackBeginIndex.Shortcut + 0..7`（1000..1007），`GetGridItemID` 为 0/nil 时 `Backpack:SetGridItem(u, slot, item, count)` 兜底，返回 `PLACE ok=true ret=true slot=N`。
   - `_env_use_item(b, action, outer_world=None)`：有 `item` 时记录 `item_count_baseline` → `AddItem` → `ret<=0`/`ERR`/`ok=false` 判 `action_use_item_give_failed` → 等 0.4s 读 `item_count_before`；若未高于基线走快捷栏兜底（写 `give_fallback={"mode":"set_grid_item","slot":N}`）后再等 0.4s 复查，仍不增判 `action_use_item_give_failed`。右键前记录 `area_creatures_before`；点击后读 `item_count_after`、`consumed=max(0,before-after)`、`area_creatures_after`、`spawned`、`spawned_objids` 并写 `verified`（`consumed>0` 或 `spawned>0` 为 true；任一信号可读且全 0 为 false；都不可读为 None）。`verify=true` 时 False 报 `action_use_item_no_effect`（`stage:"verify"`）、None 报 `action_use_item_unverifiable`；`verify=false` 保留旧行为。`spawned_objids` 继续由 runtime 收集到 `action_spawned_objids`，`env end/delete` 自动 despawn。
3. **真机过程（`modgen_test`，2027-01-02）**：
   - 初次 `env new p0_floor` 失败：`action_use_item_no_effect`（baseline=0, before=1, after=1, consumed=0, spawned=0, clicked=true, fallback slot=1000），截图视角仍正对石墙且快捷栏仍显示原方块；`modgen state` 为 `editor:true`、`mwctl info` 为 `world (世界编辑视图·光标模式)` / `captured=False`。`modgen world aim 232 150 806` 在该态返回 `hit:false`。
   - 结束当前环境后执行 `modgen play --shot p0_play_ready` → `mwctl info` 变 `play (试玩中·准星模式)` / `captured=True`、`modgen state` `editor:false`。新建 `p0_floor`（5×4×5 石室，origin `[230,150,803]`，玩家 `[232,151,805]`）首次自动动作仍因朝向未对准失败（同样 `action_use_item_no_effect`，环境保持 active）。
   - `modgen world aim 232 150 806` 闭环 3 轮 `hit:true`（`aim_block_id=104`、`yaw=-158.001`、`pitch=54.424`）→ `modgen env act p0_floor` 成功：`ok=true, verified=true, consumed=1, spawned=1, spawned_objids=[4296692419], item_count_baseline=1, before=2, after=1, area_creatures_before=0, area_creatures_after=1`；截图 `modgen/logs/snaps/20270102_170214_p0_floor_ok.png`（石室内可见生成的生物、快捷栏第 1 格余 1 个蛋）。
   - 之前对墙 `p0_wall` 复测结果：`error_kind=action_use_item_no_effect`、`consumed=0/spawned=0/verified=false`、`baseline=1/before=2/after=2`、`clicked=true`、`give_fallback={"mode":"set_grid_item","slot":1000}`（说明 AddItem 返回 1 但未实际入包，兜底成功把蛋写入快捷栏 1000）。
   - `env end p0_floor`：`cleanup.cleared=195, already_air=99, total=294, verified=true, player_returned=true`；`entity_cleanup.status=applied, requested=1, objid 4296692419 despawned, tracked_objids=[4296692419]`，`area_scan before=1 / after=0`。
   - 收尾：用 `tools/lua_ugc.py` 恢复快捷栏槽 1000 为原物品 `104`×1（原测试蛋 13400 已被第 1 次消耗，剩 1 个未用）；执行后 `after1000=104, after0=0, egg=0`（SetGridItem 槽 0 空槽返回 false，读回仍 0），仓库版 `env list` 无 active 实例。
4. **真机探测接口事实**：
   - `Backpack:GetItemNum(u, item, false)` 可读指定物品总数；快捷栏查询正确签名为 `Backpack:GetItemNumByBackpackBar(u, BackpackType.Shortcut, itemid)`（漏第三参返回 nil）。
   - `BackpackBeginIndex.Shortcut=1000`（Inventory=0, Equip=8000, ExtBackpack=58000）；`BackpackType.Shortcut=1`（Inventory=2, Equip=3, Extend=4）。
   - `Backpack:SetGridItem(u, slot, item, count)` 可写快捷栏并返回 true；`GetGridItemID(u, slot)` 空槽返回 0；`RemoveGridItem(u, slot, count)` 可清槽；`GetBackpackBarEmptyGridList` 探测不稳定（nil/非 table/长度 0），未采用。
   - `AddItem` 在当前游戏状态多次返回 1/ret=1 却未实际增加背包数量，故 `SetGridItem` 兜底是实测必要项；`give_detail` 保留 `ADD ok=true ret=1`。
   - 实测确认 `use_item` 依赖试玩捕获态：编辑器光标态下 `editor:true`、`captured=False`，`world aim` 不转视角、中心右键不会真正使用道具；`modgen play` 进入试玩并捕获后正常。`player.look_at/yaw/pitch` 仍只在 `apply_player_pose` 记录 `pending_real_game`，未自动落实。
5. **离线测试**：`tests/test_testenv_core.py` 增加 `verify` 默认/序列化/`verify:false`/非法类型/非 `use_item` 限制用例（40 tests OK）；新增 `tests/test_testenv_use_item_verify.py` 8 项（消耗+生成、仅消耗、AddItem 静默失败后 SetGridItem 兜底、无空槽提前失败、ret=0 提前失败、无信号 `action_use_item_unverifiable`、`verify:false` 保留旧行为、对墙无效果默认失败）全部通过；全量 `discover` **285 tests OK**（约 28s）。
6. **版本与交付**：版本升 **1.14.1**（`installer\build.ps1`、`installer\mwce.iss`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`、`modgen\testmod.lua`、`modgen\test_params.lua`、`SKILL.md`、`README.md`、测试断言同步）。安装包 `dist\MWCE-Setup-1.14.1.exe` 重建，大小与 SHA256 记在本次 release 提交说明。
7. **未接通 / 下一步**：`env new` 不自动进试玩、不落实 `look_at/yaw/pitch`；调用方需先 `modgen play`/`mwctl ensure-play`，必要时 `world aim`，再 `env act` 重跑。后续 P1：测试环境长时/边界真机收口（`lighting.auto` 目标 12 刷怪观测、跨会话光照备份恢复、`>512` 格分块、`ui_click confirm:true` 受保护节点）。

## ㊷ 1.14.2 `ui_click` 受保护节点 confirm 门禁修复 + P1 测试环境长时/边界真机收口（2027-01-02）

1. **修复**（`modgen/modgen.py` `_env_ui_click`）：UI 节点点击结果 `CONFIRM_REQUIRED` 映射为结构化错误 `error.kind="action_ui_confirm_required"`（`stage:"action"`，保留 `ui_result` 原始 `code/raw`），hint 提示动作加 `"confirm": true` 后重试；环境保持 active。`tests/test_testenv_cli.py` 新增 `test_ui_click_confirm_required_error_and_confirm_true`，全量 `discover` **286 tests OK**（约 28s）。真机验证：无 confirm 点击「购买」受保护节点 → exit=1 / `action_ui_confirm_required` / raw 含 `guarded action ('购买')`；`confirm:true` 两步流水线 `ui_click(wait:0.5)+shot` 通过（`via=InputProcessor:simulateClick`、target 文本「购买」、path `0/4/0/0/0/4`），截图 `20270102_175009_p1_confirm_pass.png`；随后 `env end` / `env delete` 清场 verified=true。临时 UI 与 ScriptDev 已删除，`ui list total=0`。
2. **P1 ① 光照目标 12 刷怪观测**：小石室（7×5×7）lit/dark 均 60s 0 怪，判定 `lighting.auto` 在该规模观测不充分，已弃用；改用大草皮暗室 `p1_light_spawn_dark2`（23×5×23、grass 地板、stone 墙顶、`lighting.off`、hour0 freeze、moblock false、origin `[234,150,809]`、outer `[233,150,808]..[257,156,832]`）：15s 刷出 1 只野萌宝 `4296693976`（位置 `[252.9,151.0,831.5]`，Lfar=0）；`env end` 清 1730、already_air 2645、total 4375、verified=true，despawn 该生物并复扫 before=1/after=0。同规格光照房 `p1_light_spawn_lit3`（origin `[236,150,800]`、outer `[235,150,799]..[259,156,823]`，lighting applied target12 cells=2645 set=2645 failed=0 readback n=2645 min=12 max=12 verified=true）：首次 `env new` 返回后立刻存在 1 只「野人战士」`4296694089`（def 3101、`[244,151,810.36]`、maxhp120），t=0 玩家 HP 已降到 25 随后被击杀——这是 `moblock:false` 下“先铺方块→后补光”的构造期黑暗窗口生成。用 `World:DespawnActor` 移除（`Actor:ClearActorWithId` 返回 true 但残留）、复活后临时锁刷怪并 `Actor:SetPosition` 送回房间中心 `[244.5,151,810.5]`，再恢复刷怪规则；玩家 HP100 下每 10s 采样 60s 均 N=0（L=12、hour=0），末帧截图 `20270102_181005_p1_l3_after60_unlocked.png`。`env end p1_light_spawn_lit3`：cleared=1730/already_air=2645/total=4375/verified=true，lighting restored=2645，time restored=8，moblock restored=true，玩家回 `[212.5,72.06,800.5]`。结论：稳态目标 12 抑制刷怪成立；构造期 caveat 未拍板是否改为先锁刷怪→补光→解锁。
3. **P1 ② 跨进程光照备份恢复**：`p1_light_cross` 跨 CLI 进程读 `_G.__MWCE_ENV_LIGHT_BACKUP`（bak=64/center=12/corner=12），另一进程 `env end` 还原 restored=64。
4. **P1 ③ `>512` 格分块**：`p1_big_chunks` 12×6×12 石室 build_ops=704、clear_ops=1568；`world box --max 512` total=1568/chunks=4；`env end` cleared=704/already_air=864/total=1568/verified=true/teleport_ok=true。
5. **P1 ④ `ui_click confirm:true`**：见本条第 1 项；另记录未解异常：新 UI ScriptDev 经 `ui-script create` 绑定成功（bound=true/saved=true/static_issues=[]、`ui-script get` 可回读），但当前会话打开 UI（`modgen run --open-ui` 或真实 play 态 `modgen ui test-open`）无 ONSTART/HIT 日志；旧 v1.14.0 路径曾成功，疑似需重进世界/重启游戏才注册新 ScriptDev，原因未证实，不影响 confirm 门禁。
6. **实体接口补充**：`Actor:ClearActorWithId` 返回 true 但实测残留；清生物用 `World:DespawnActor`。`Actor:SetPosition` 接受引擎精确坐标（不是方块坐标）。死亡复活回海岸初始出生点 `[212.5,72,800.5]`，之后需 `Actor:SetPosition` 回房间。
7. **现场清理**：`modgen env list` → `instances: []`；`modgen ui list total=0`；旧游离 `mwtest` 组件 `c77258519158044660879303`（attached=False）已删除；世界组件仅剩 `tp_probe` 与 `mwtest`（均 attached=True）。游戏最终 play 捕获态、HP100、time 8、位置 `[212.5,72,800.5]`；测试世界残留「商店老板」底部对话条（重进世界/重启游戏可清，不影响命令）。证据目录 `%TEMP%\mwce_p1`。
8. **版本与交付**：版本升 **1.14.2**（`installer\build.ps1`、`installer\mwce.iss`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`、`modgen\testmod.lua`、`modgen\test_params.lua`、`SKILL.md`、`README.md`、测试断言同步）；安装包 `dist\MWCE-Setup-1.14.2.exe` 重建，大小与 SHA256 记在本次 release 提交说明。
9. **范围调整（2027-01-02 用户决定）**：**暂停「启动游戏→进入世界」自动化链路开发**（问题多、暂无力维护；现有命令保留不删，不再继续投入）；之后转向其它开发线，测试环境继续作为验证底座。

## ㊸ 触发器编写底座：目录 / 校验 / 自动建组件（2027-01-02）

1. **目标**：补齐触发器线「能稳定编写」的四项基础能力，不改写旧 spec 格式（仍是单事件 + 线性 `actions[]` + `expect`）。
2. **新增模块**：`modgen/mwce_trigger.py`（纯标准库，不碰游戏）：
   - 目录加载/保存（`mwce.trigger_catalog.v1`）、查询 `list_blocks(category/search/limit)`、详情 `get_block_detail(id)`。
   - `validate_spec(spec, catalog)`：校验 `event`/`actions[]` 积木 id 存在且类别对；`args` 必须是对象、键为数字 paramid、值只能是标量；未知 paramid 报错并附 `known_paramids`；未知积木给 `--search` 提示；`expect` 必须是字符串数组。警告：`args_empty`（带参数积木未写 args）、`no_actions`、`duplicate_paramid`（同一积木模板里 paramid 重复）、`arg_type_hint`（String 参数传了数字等，不阻断）。
   - `read_spec_file`：兼容 UTF-8 BOM，缺失/坏 JSON 返回结构化 `TriggerSpecError`。
   - `refresh_catalog_from_game(bridge)`：分块 120 个 id 从 `VisualCodeDataManager:GetBlockDef` dump 全量定义并写 `trigger_blocks.json`。
3. **目录数据**：`modgen/trigger_blocks.json`（498,963 B，2027-01-02 19:07:34 抓取）：**1362** 条 = 事件 232 / 条件 126 / 动作 526 / 取值 478。每条含 id/name/category/type/block_type/config_type/messages[{msg,args}]/function（有则存）；args 保留 paramid/type/valuetype/enumid/check/checktype/input/leftorright。`GetEnumDef` 返回超大无关表，本版不做枚举值合法性校验。
4. **CLI**（`modgen/modgen.py`）：
   - `trigger blocks [--type ...] [--search S] [--id ID] [--limit 50] [--catalog P]` 离线 → 查目录；`trigger validate --spec S` 离线 → 校验；二者在 main 网络分支之前早退，不要求 mwrc 在线。
   - `trigger refresh [--no-create] [--create-name N]` 在线 → 找/建触发器组件并挂世界，关闭已开界面→打开 VisualCode→dump→关闭。
   - `trigger apply --spec S [--uiid U | --name N | --create-name N] [--no-create] ...` 在线 → 先离线校验（失败直接退出，不动游戏）→ 找/自动建挂组件 → 造块串链保存 → 关重开冲刷重存 → 试玩 → 日志断言；旧 `trigger --spec` 省略子命令等价 apply。
   - 组件选择：`--uiid` 精确 → `--name` display_name 精确（找不到报错不建）→ 默认取 **uiid 最大的已挂世界触发器**（避免多组件时写到旧的）；一个都没有时走 `create_component(kind=trigger, name=--create-name, component_scope=world, open_editor=true)`，再用官方 `create_script_component` upvalue 里的 `AttachScriptToWorld` 挂世界（`--no-create` 禁止自动建）。
5. **修复的两处真机坑**：
   - `LUA_ATTACH` 原代码 `local okc, _upname, cc = pcall(debug.getupvalue, run, 1)` 把第一个返回值（upvalue 名）当函数，导致 `ERR no CreateComponent upvalue`；改为取第三个返回值后，任意 trigger 组件可经 `modgen attach --uiid` 挂世界。
   - 自动创建的空触发器 workspace `blockDB` 为空，旧 `LUA_TRIGGER_BUILD` 找不到 `VCBlock` 类；改为 `mw:NewBlock()` 取实例再 `getmetatable(probe).__index` 拿类，`cls:new()+InitFromTable` 在空 workspace 上可正常造块。
6. **真机验证（`modgen_test`，2027-01-02）**：
   - `trigger refresh` 在无触发器组件时自动创建并挂接 `s77261648814813910159324`（attach `attached=true saved=true tree_attached=true world_id=world_1`），打开 VisualCode 后成功 dump **1362** 条到本地目录，0 错误；多次刷新均全量成功。
   - 从 0 触发器的状态执行 `trigger apply --spec specs/example_two_prints.json --wait 2`：自动创建挂接 `s77261662343960892559326` → `closed already-open screen` → `opened VisualCode` → `built + saved` → 关重开重存 → 进试玩 → 日志命中 `cli_hello`、`cli_second`（`ok=true`，无缺失断言），事件/动作链在空 workspace 上验证可用。
   - 故意传错 spec（事件位置放动作块 + 未知参数 9999）：`trigger apply` 返回 `error_kind=spec_invalid`，列出 `wrong_category` 与 `unknown_arg(known_paramids=[3114,3115])`，退出码 1，未进入游戏操作。
   - 自动创建组件的 displayName 实测被游戏重置为「世界组件1」：尝试在打开/关闭 VisualCode 前后用 Lua 改 `ComponentsMgr.scriptInfo[uiid].displayName` + `def.displayName` 并 `OnSaveEditData`，关闭编辑器时看似生效，但下次打开 VisualCode 即被项目内旧名覆盖；`--create-name` 仅是 create 请求名，不保证持久显示名。多触发器时用 `--uiid` 锁定，默认取最大 uiid。
7. **离线单测**：新增 `tests/test_trigger_foundation.py` 26 项（目录 schema/统计 1362/详情/搜索/分页、validate 错误与警告、BOM/缺失/坏 JSON、自动建/复用/重挂/多触发器取最新、CLI parser 与 main 离线早退）；全量 `python -m unittest discover -s tests` **312 tests OK**（约 29.7s）。
8. **状态**：基础底座已落地并真机验证；未升版本、未重建安装包（安装目录仍 v1.14.2）。条件/取值积木、多事件、分支/变量、多触发器组、非破坏性编辑尚未实现；自动建组件显示名不持久的问题待后续处理。

