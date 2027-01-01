# 迷你世界控制台 mwctl (v5)

一个 Python 命令行小工具：用脚本直接操控迷你世界 PC 版的窗口——找窗口、截屏、点击、按键、打字、拖动、滚轮、填文件对话框、PostMessage 送按键。
AI（我）或你本人都可以用**一句话短语**完成一整套操作，用来批量、可复现地操作游戏。

**v5 新增（2026-12-20）：不抢鼠标 + 做成标准 Skill + 文档管饱**
- **不抢鼠标（鼠标礼让）**：点击/拖动/滚轮 = 借光标 → 操作 → **立刻放回原位**；每步前若检测到用户在动鼠标，会等光标停稳（0.35s 不动，最多等 6s）再干；命令结束时把前台窗口还给用户原来的窗口（`focus`/`launch` 除外）。`move`/`relmove`（视角）故意不还，捕获态不还。
  环境变量：`MWCTL_YIELD=0` 关闭礼让；`MWCTL_YIELD_IDLE`（默认 0.35）停稳秒数；`MWCTL_YIELD_MAX`（默认 6）最多礼让秒数。
- **标准 Skill**：`…\agent_mode\workspace\.user_skills\mini-world-console\`
  - `SKILL.md`（frontmatter 只有 name/description；黄金法则 + 决策表 + 红线 + 文档索引）
  - `scripts\mwctl.py`、`scripts\ocr.ps1`、`scripts\examples\*.lua`（自我完整，拷走就能用）
  - `references\commands.md`（全命令/全短语/ask 意图表/env/退出码/源码地图）
  - `references\ui-map.md`（坐标系/状态探针/两种布局/CEF/磁盘位置/重启导航）
  - `references\lua-api.md`（迷你世界 Lua 脚本 API：属性/开放函数/事件/定时器/GameObject/Actor/print + 最小模板）
  - `references\workflows.md`（12 个配方 + 报错对照）
  - `references\pitfalls.md`（5 条死路 + 16 条坑 + 礼让注意 + 实测表）
- 「两条路都要」：工具懂人话（`ask` / `see` / `find` / `做` 短语）+ AI 懂工具（SKILL.md + 5 份 references）。
- 实测：`click` 后光标从 (150,120) 出发 → 点击 → 回到 (150,120) ✅；用户动鼠标时 `click_screen` 等 2.36s 等用户停手再点 ✅；skill 目录里跑 `see`（OCR 86 行）/`do "状态；保存"` ✅。

**v5.1 新增（2026-12-20）：界面层级理解（不读屏也知道哪里有什么）**
- `ui [状态]`：**界面层级地图**——每个界面有哪些区域/元素（设计坐标+锚点+`hit` 名+作用）+ 此界面能达成的目标。纯本地知识 0 秒，不截屏不 OCR。短语 `界面地图 [状态]` / `地图` / `界面层级`。
- `what <目标>`：**目标地图**——「想做 X → 用哪条短语 / 点哪个地标 / 路径 / 从哪些状态起作用 / 到哪」。短语 `怎么 <目标>`。无参数列出全部目标（26 条）。
- `see` 末尾自动列出「此界面能达成的目标」。
- 数据在 `mwctl.py` 的 `UI_TREE` / `GOAL_MAP`（`describe_screen` 之前）；人读版在 Skill 的 `references/ui-tree.md`；SKILL.md 黄金法则改为「先查地图(0 秒) → 再动手 → 有验证」。

**v4 新增（2026-12-20）：看懂屏幕 + 听懂人话**
- **`see`（短语 `读屏`）**：读屏——界面状态 + OCR 画面文字（每行带设计坐标/屏幕坐标）+ 当前界面可点的已知地标（带人话说明）；
- **`find <文字> [--click]`（短语 `找 <文字>`）**：OCR 模糊找字并点击（忽略空格/全半角/大小写；4x→2x 多尺度 → 二值化 → 字符覆盖率兜底）；
- **`ask "<自然语言>"`（短语 `做 <一句话>`）**：模糊需求 → 拆句 → 映射成短语序列 → 执行。
  能听懂：改代码(带 lua 路径就全自动导入/保存/试玩/校验日志)、打开代码界面、跑一下、看日志、退出试玩、保存、关面板、返回、切光标、试玩、状态、读屏；
- **`改代码 [lua] [期待文本]`** 短语：给了 lua = `跑脚本` 那套全自动；不给 = 打开脚本编辑器。

**v3 升级（2026-12-20）**：
- **界面状态自动识别** `state`：10 种界面（confirm / debug / pause / menu / editor / world / world_captured / play / play_cursor / unknown），不再盲猜自己在哪；
- **条件等待** `wait <状态>`：所有短语内部都改成「轮询到条件立刻走」，不再盲等固定秒数（保存盯着磁盘 `.script` mtime）；
- **OCR 读日志**：`ocr.ps1`（WinRT Windows.Media.Ocr）把调试面板日志读成文字；`跑脚本 <lua> [期待文本]` 自动校验 print 是否出现；
- **智能一键 `跑脚本`**：自动判断当前界面 → 试玩中就退 → 编辑器没开就开 → 导入 → 保存 → 返回 → 试玩 → 看日志 → [等日志]；`重跑` 用于「改一行 → 重跑看效果」；
- **更多短语**：`重跑`、`看日志`（自动开全量监控）、`关面板`、`按/发键/长按/打字/点击/移动/拖动/视角/滚轮/截图/等`；
- **批次 `batch`**：一个文本文件每行一句短语，一个进程 / 一次唤醒跑完；
- **更抗造**：PrintWindow 看门狗（游戏加载卡 UI 时不陪它卡几十秒，超时改屏幕抓）、工具箱下拉开着也能自愈、`退出试玩` 兼容 Esc 语义不同的世界、支持两种编辑器布局（完整工具栏 / 简易三图标）。

> v2 能力（保留）：窗口任意变形自适应坐标（k 等比 + 锚点）、PrintWindow 截图（被遮挡也能截）、最小化也能跑（`do` 自动唤醒→干完→缩回）。

## 文件

| 文件 | 作用 |
|---|---|
| `mwctl.py` | 主程序，全部功能都在这个文件里（不需要改它，直接运行） |
| `ocr.ps1` | v3 新增：Windows OCR 辅助脚本（**必须和 mwctl.py 放同一目录**）；v4 加 `-Boxes` 带坐标输出（LINE/WORD<TAB>x<TAB>y<TAB>w<TAB>h<TAB>文字） |
| `README.md` | 本说明 |
| `examples\template.lua` | 游戏默认脚本模板（回调/API 样例） |
| `examples\phrase_test.lua` | 短语实测用：OnStart 里 print("MWCTL-PHRASE-OK") |
| `examples\test_start.lua` | 早期测试脚本 |
| **Skill** `…\agent_mode\workspace\.user_skills\mini-world-console\` | v5.1：`SKILL.md` + `scripts\{mwctl.py, ocr.ps1, examples\}` + `references\{ui-tree, commands, ui-map, lua-api, workflows, pitfalls}.md`（脚本副本与本目录 mwctl.py 同步；改代码记得两边都更新） |

## 运行环境

- Windows + Python 3.13（本机已装）+ Pillow（本机已装；缺了就跑 `python -m pip install pillow`）
- 迷你世界 PC 版，窗口标题「迷你世界」、窗口类 `WinPlayer`（1.61.0 实测）
- 运行方式：`python mwctl.py <命令>`；或写完整路径 `python "<工作副本>\mwctl.py" <命令>`
- PowerShell 里中文输出：先 `$env:PYTHONUTF8='1'`

## 坐标系（窗口自适应）

所有坐标一律写成「**设计坐标**」= 参考窗口 **1296×759**（客户区 1280×720，边框 左8 上31）时的窗口相对像素。
窗口变成别的尺寸/形状时，mwctl 自动按下面的规则换算（实测多尺寸全部吻合）：

```
k = min(客户区宽/1280, 客户区高/720)          # 等比缩放系数
横向:  左锚 l → X = (x-8)*k
       右锚 r → X = 客户区宽 - (1280-(x-8))*k
       居中 c → X = 客户区宽/2 + ((x-8)-640)*k
纵向:  上锚 t → Y = (y-31)*k
       下锚 b → Y = 客户区高 - (720-(y-31))*k
       居中 c → Y = 客户区高/2 + ((y-31)-360)*k
锚点 "px" = 不缩放固定像素（CEF 脚本编辑器的菜单栏/侧栏是固定像素，不随窗口缩放）
```

- 命令 `click X Y --anchor lt` 可以指定锚点（默认 `lt` 左上锚）；`--norm` 千分比老办法仍保留。
- 短语连招里的地标都绑好了锚点（见下表），**你什么都不用管**：窗口怎么拉都自动对。

### 地标表 P（`hit <名字>` 或短语内部用；设计坐标 + 锚点）

| 地标 | 设计坐标 | 锚点 | 说明 |
|---|---|---|---|
| `toolbox` / `toolbox_script` / `toolbox_shop` | 741,100 / 919,110 / 824,110 | lt | 完整工具栏布局：世界视图·工具箱 / 下拉·脚本 / 下拉·商店设置 |
| `toolbox_simple` / `toolbox_script_simple` / `toolbox_shop_simple` | 287,92 / 462,125 / 372,130 | lt | 简易布局（左上只有 触发器/问号/工具箱 三个圆图标）：工具箱 / 下拉·脚本 / 下拉·商店设置 |
| `file_menu` / `file_open` / `file_save` | 200,52 / 218,72 / 218,108 | px | 脚本编辑器·文件 / 打开 / 保存 |
| `editor_back` | 108,90 | px | 脚本编辑器·返回箭头 |
| `confirm_ok` / `confirm_cancel` | 481,506 / 818,506 | cc | 「未保存文本，继续导入将会覆盖」确定 / 取消 |
| `play` | 101,669 | lb | 世界编辑视图·左下 ▶ 试玩 |
| `monitor_bug` | 1026,75 | rt | 试玩中·右上监控机器人图标 |
| `pause_editmap` / `pause_modmanage` | 918,452 / 1040,452 | rt | 暂停卡片·编辑地图 / 模组管理（面板是右上锚定 + 按 k 缩放，4 种形状实测 917~920,451~453） |
| `debug_close` / `debug_fullmon` | 1246,84 / 1144,84 | rt | 调试面板·关闭✕ / 全量监控开关中心（4 种窗口尺寸实测一致） |

### 界面状态表（`state` / `wait` / 状态短语用）

| 状态 | 含义 | 别名（`wait` 可用） |
|---|---|---|
| `confirm` | 导入覆盖确认框（脚本编辑器里） | 确认 / 确认框 |
| `debug` | 调试面板（试玩中） | 调试 / 调试面板 |
| `pause` | 暂停卡片（试玩中） | 暂停 / 暂停卡片 |
| `menu` | 开发者菜单（世界编辑视图 + 右侧浅蓝面板） | 菜单 / 开发者菜单 |
| `editor` | 脚本编辑器（CEF） | 编辑器 / 脚本编辑器 |
| `world` | 世界编辑视图·光标模式 | 世界 / 编辑视图（含 world_captured） |
| `world_captured` | 世界编辑视图·准星模式 | 准星 |
| `play` | 试玩中·准星模式 | 试玩（含 play_cursor） |
| `play_cursor` | 试玩中·光标模式 | 试玩光标 |
| `unknown` | 未知（转场瞬间等） | — |

识别方式：截一帧 → 按设计坐标取几个像素探针（锚点换算后）判色。**这些探针在 4 种窗口形状（820×1000 / 1000×600 / 1500×520 / 1296×759）实测标定过**，离线回归 40 例全过。
- 面板（pause / menu）探针：右上角 (950,100,rt)/(950,180,rt) 浅蓝大底（mean≥222 且 max−min≤28）
- 世界视图探针：左上角「触发器」黄色图标 (105,92,lt)（r≥150,g≥130,b≤60,r−b≥120）；旧 (741,100,lt) 白色图标只对完整布局有效，作兜底
- 编辑器：菜单栏白条 (300,52,px) + 左侧蓝边栏 (30,400,px) 或右上黑区 (700,300,px)
- 试玩：左上血条红 (100,48,lt)

## 命令速查

| 命令 | 作用 |
|---|---|
| `info` | 窗口位置/大小、客户区、缩放系数 k、是否最小化、前台窗口、光标、captured、**界面状态** |
| `launch` | 未运行时启动迷你世界（`<游戏目录>\MicroMiniNew.exe`） |
| `focus` | 把游戏窗口切到前台 |
| `shot [文件] [--screen] [--full] [--crop X1 Y1 X2 Y2]` | 截游戏窗口 → PNG（默认 PrintWindow；`--screen` 屏幕抓；`--full` 整屏；`--crop` 裁剪）。最小化自动唤醒截完缩回 |
| `click X Y [--anchor lt] [--norm] [--right] [--double] [--atomic]` | 点击（设计坐标，自动换算） |
| `move X Y [--anchor lt]` / `drag X1 Y1 X2 Y2 [--dur 0.35]` / `scroll X Y NOTCHES` | 移动 / 拖动 / 滚轮 |
| `key KEY [--times N]` / `hold KEY 秒数` / `hotkey ctrl s` / `type "文字"` | SendInput 按键 / 长按 / 组合键 / Unicode 打字（中文不用输入法） |
| `relmove DX DY [--steps N]` | 相对移动鼠标 |
| `postkey KEY [--times N] [--hold 0.06]` | PostMessage 送按键（准星/捕获态用） |
| `dlgopen PATH [--timeout 6]` | 给「打开」文件对话框填路径 + 点打开 |
| `sleep 秒数` | 等待 |
| **`do "短语；短语；…"`**（别名 `短语`） | 一句话多步（见下节） |
| **`batch 文件.txt`** | 每行一句短语（`#` 注释），一个进程跑完 |
| **`state`** | 打印当前界面状态 + captured/窗口/k/iconic |
| **`wait 状态 [超时秒]`** | 轮询等到某状态（支持别名，如 `wait 试玩 40` / `wait editor 10`） |
| **`ocr [png] [--up 2.0]`** | Windows OCR 对当前窗口（或 png）逐行输出文字 |
| **`logs [--expect 文本] [--timeout 15]`** | OCR 调试面板日志；带 `--expect` 先轮询等该文本出现 |
| **`hit 地标名 [--wait 秒]`** | 按地标表 P 点击（如 `hit pause_editmap`） |
| **`see`** | 读屏：状态 + OCR 画面文字(设计/屏幕坐标) + 当前界面可点的地标(带说明) |
| **`find <文字> [--click] [--index N]`** | OCR 模糊找字：列出命中(坐标+行内容+模糊分)；`--click` 直接点（`--index` 选第几处） |
| **`ask "<自然语言>"`** | 模糊需求 → 自动匹配短语并执行（见下节） |
| **`ui [状态]`** | v5.1 界面层级地图（当前/指定界面：区域→元素→可达成目标），0 秒本地知识，不截屏不 OCR |
| **`what <目标>`** | v5.1 目标地图：what 看日志 → 怎么做（短语/地标/路径/适用状态） |

> 单个命令在窗口最小化时会先自动唤醒（不会自动缩回去）；`do`/`batch` 才会「唤醒→干完→缩回并把焦点还给原窗口」。
> ⚠ 窗口**超出屏幕**时，游戏直接渲染到屏幕，PrintWindow 只能截到屏内那部分（右边是黑条）。不影响点击（按几何算），把窗口挪回屏内即可。

在别的 Python 脚本里也可以直接 `import mwctl` 调函数（`state_simple()`、`_run_sentences()`、`_click_key("pause_editmap")`、`type_text()`……）。

---

## 短语连招（一句话，多步）

```powershell
python mwctl.py do "跑脚本 C:\work\ice.lua MWCTL-OK"
python mwctl.py do "退出试玩；打开脚本；导入 C:\work\ice.lua；保存；返回；试玩；看日志"
python mwctl.py do "重跑 MWCTL-OK"
python mwctl.py batch steps.txt          # 每行一句，一个进程跑完（最快）
```

- 分隔符：`;` `；` `，` `,` `|` 换行都行；每段开头的「然后 / 再 / 接着 / 并 / 之后 / 最后 / 先」自动忽略。
- 路径含空格用 `"..."` 或 `「...」` 包起来。
- 句子在 PowerShell 里**用双引号包住**（半角 `;` 不包会被 PowerShell 当命令分隔符）。
- 退出码：0=全成功；1=某步失败（打印第几步、错因）；2=不认识的短语（打印全部可用短语）。

| 短语（别名） | 作用 | 前置状态 |
|---|---|---|
| `状态` / `state` | 打印当前界面状态 | 任意 |
| `等到 <状态> [超时]` / `等待状态` | 轮询等到某状态（别名同 `wait`） | 任意 |
| `切光标` / `光标` / `光标模式` | 准星(捕获)模式 → 光标模式（已是则不动） | 任意 |
| `打开脚本` / `打开脚本框` / `脚本` / `脚本编辑器` | 自动判布局（完整/简易）→ 工具箱 → 脚本，进 Lua 编辑器；**下拉已开着也能自愈**（Esc 收拾干净重来一遍） | 世界/试玩/菜单/编辑器（自动处理） |
| `导入 <lua>` / `粘贴 <lua>` / `导入文件 <lua>` | 文件→打开→对话框填路径→[覆盖确认 确定] | 脚本编辑器 |
| `保存` | 文件→保存；盯磁盘 `.script` 的 mtime/size，2.5s 没变 = 内容相同游戏不重写（不视为失败） | 脚本编辑器 |
| `返回` | 返回箭头回世界编辑视图，并切回光标模式 | 脚本编辑器 |
| `试玩` / `开始测试` / `测试` `[超时秒数]` | 点左下 ▶，轮询到 captured=True（默认最多 40s） | 世界/编辑器视图（光标） |
| `看日志` / `日志` / `调试` / `调试面板` `[png]` | 切光标 → 点监控机器人(1026,75 rt) → 调试面板；**自动点开「全量监控」开关**（已开则不点） | 试玩中 |
| `读日志` / `日志内容` / `ocr` | OCR 读当前调试面板日志并打印 | 调试面板开着 |
| `等日志 <文本> [超时秒]` / `等待日志` | 轮询 OCR 直到日志里出现该文本（子串，忽略空格/全半角） | 调试面板开着 |
| `关面板` / `关闭面板` / `关调试` | 点调试面板右上 ✕，轮询到回到试玩态 | 调试面板 |
| `退出试玩` / `编辑地图` | 已不在试玩直接跳过；否则 Esc→暂停卡片→编辑地图→回世界编辑视图(光标)。兼容「Esc 先切光标」「Esc 直接暂停」两种世界；也可从 menu/debug 起手 | 试玩中/暂停/菜单/调试面板 |
| `重跑 [期待文本] [超时秒]` | 编辑器里改完 → 保存 → 返回 → 试玩 → 看日志 → [等日志] | 脚本编辑器 |
| `跑脚本 <lua> [期待文本] [等日志超时]` / `一键` / `run` | 智能一键：`state` → 试玩中就退出 / 确认框点确定 / 编辑器没开就打开 → 导入 → 保存 → 返回 → 试玩 → 看日志 → [等日志] | 任意 |
| `等 <秒>` / `等待` / `sleep` | 等待 | 任意 |
| `截图 <文件>` | 截游戏窗口存 PNG | 任意 |
| `按 <键> [次数]` / `按键` | SendInput 按键（菜单/输入框有效） | 菜单/光标态 |
| `发键 <键> [次数]` | PostMessage 送键（试玩/准星态用） | 准星态 |
| `长按 <键> <秒>` | 按住某键 N 秒（如 `长按 w 2` 前进） | 试玩中 |
| `打字 <文字>` / `输入` | Unicode 注入文字（记事本实测：中文/全角标点/字母数字全 OK） | 有输入框 |
| `点击 <x> <y> [锚点]` / `移动` / `拖动 x1 y1 x2 y2` / `视角 <dx> <dy>` / `滚轮 <n>` | 设计坐标的鼠标动作；`视角`=相对移动（转头）；`滚轮 <n>` 在窗口中心滚，或 `滚轮 x y n [锚点]` | 光标态 / 试玩中的视角 |
| `读屏` / `看懂` / `屏幕` | 读屏（同 `see`：文字+地标） | 任意 |
| `找 <文字>` / `找字` / `点文字` | OCR 在屏幕上找这段文字 → 点它中心（模糊：忽略空格/全半角/大小写） | 任意 |
| `做 <一句话>` / `帮我` / `想要` | 模糊需求 → 自动匹配短语并执行（同 `ask`） | 任意 |
| `改代码 [lua] [期待文本]` / `改脚本` / `修改代码` | 给了 lua = `跑脚本` 全流程；没给 = 打开脚本编辑器 | 任意 |

### v4：屏幕理解 & 模糊需求

```powershell
python mwctl.py see                                                    # 读屏：状态+文字+地标
python mwctl.py find 保存 --click                                       # OCR 找字并点（模糊）
python mwctl.py ask 帮我改一下代码 C:\work\ice.lua 看到 MWCTL-OK         # 一句自然语言全自动
python mwctl.py ask 打开代码界面                                         # 只开脚本编辑器
python mwctl.py ask 看日志                                               # 读日志/开面板按当前状态自动选
python mwctl.py do "做 退出试玩然后关面板"                                # 短语里也能用
```

`ask` / `做` 的意图表（按子句匹配，可用 `然后/接着/最后/，/；` 拆多句）：

| 你说的话（含关键词） | 自动变成 |
|---|---|
| 改代码/改脚本/修改代码/把代码改了 (+ `.lua` 路径) | `跑脚本 <lua> [期待文本]`（导入→保存→返回→试玩→看日志→等日志） |
| 改代码/改脚本（没给路径） | `打开脚本`（只打开脚本编辑器界面） |
| 打开代码界面 / 打开脚本 / 代码框 | `打开脚本`（自动判完整/简易布局） |
| 跑一下 / 运行 / 重跑 / 测试 (+ 路径 → `跑脚本`；在编辑器里 → `重跑`；否则 → `试玩→看日志[→等日志]`) | |
| 看日志 / 日志 / 调试面板 | 面板已开(`debug`) → `读日志`；否则 → `看日志` |
| 退出试玩 / 回地图 / 编辑地图 / 不玩了 | `退出试玩` |
| 保存 / 关面板 / 返回 / 切光标 / 试玩 / 状态 / 读屏 | 对应短语 |
| 出现/看到 XXX（ASCII 词） | 提取为「期待文本」用于等日志校验 |

- 「期待文本」提取：`…看到 MWCTL-V3-OK` / `…打印 OK_1` 里 `看到/出现/包含/打印/输出/有` 后的 ASCII 词。
- 听不懂的句子：`ask` 返回退出码 2 并说明没听懂哪句；`do "做 ..."` 报 PhraseError。

v4 实测记录（2026-12-20，1296×759，真机）：

| 场景 | 结果 |
|---|---|
| `see` @试玩光标态 | ✅ 7 行文字（迷你世界/6 FPS/提示：`或~返回准星模式`…）+ 地标 monitor_bug |
| `see` @调试面板 | ✅ 16 行（触发器/脚本/全量监控/耗时日志/系统日志/`Log: MWCTL—V3—OK`…）+ debug_fullmon/debug_close |
| `see` @脚本编辑器 | ✅ 86 行（文件/帮助/调试 菜单、整屏 Lua 代码）+ file_menu/file_open/file_save/editor_back |
| `ask 看日志` → `see` → `ask 退出试玩` → `ask 打开代码界面` → `see` | ✅ 全对（看日志 0.3s、打开脚本 1.3s） |
| `ask 帮我改一下代码 v3_test.lua 看到 MWCTL-V3-OK`（从编辑器） | ✅ 5.8s：导入 1.6s → 保存 0.8s → 返回 0.4s → 试玩 1.2s → 面板 0.6s → 日志校验 1.1s |
| `do "找 MWCTL-V3-OK"` | ✅ 命中屏幕日志行并点击（设计 614,295） |
| `find 文件 --click` | ✅ 命中菜单「文 件」并点击（之后菜单打开，截图确认 打开/保存/导出/清空 可见） |
| `find 保存`（菜单里 12px 小字） | ⚠ OCR 把「保存」认成「0」/「f早存」/「1早存」→ 模糊兜底 0.5 分有歧义（见坑 15） |

### `跑脚本` 的智能状态机

```
state ──▶ 试玩/暂停/调试面板? ─是─▶ 退出试玩 ─┐
        └─▶ 确认框? ─是─▶ 点确定 ─────────────┤
        └─▶ 已经在 editor? ─是─▶ 跳过打开脚本 ─┴─▶ 导入 → 保存 → 返回 → 试玩 → 看日志 →[等日志 期待文本]
```
实测耗时（同一世界、1296×759，从世界编辑视图起）：**7.3 秒**（v1 的固定等待版约 25 秒）；从试玩中起手约 10~11 秒。

### 实测记录（2026-12-20，v3）

| 场景 | 结果 |
|---|---|
| 世界视图 → `跑脚本 v3_test.lua MWCTL-V3-OK`（简易布局） | ✅ 7.3s，OCR 命中 `MWCTL-V3-OK` |
| 编辑器里 → `重跑 MWCTL-V3-OK` | ✅ 7.6s |
| 试玩中 → `跑脚本`（自动退出→重开→…） | ✅ 10.9s |
| `batch` 10 句（最小化窗口下） | ✅ 20.69s，10/10 |
| 最小化：`state` / `跑脚本` / `关面板, 退出试玩` | ✅ 13.16s（内部 11.6s）/ 正常 |
| 1000×600 跑脚本 | ✅ 9.4s |
| 820×1000 跑脚本 / 退出试玩 | ✅ 10.0s / 0.6s |
| 4 种形状下 world `发键 esc` → menu → `发键 esc` → world | ✅ 全对 |
| 未知短语 `飞天遁地` | rc=2 + 列出全部短语 |
| `跑脚本 C:\nope\x.lua` | rc=1「找不到文件」（不会先去开编辑器） |
| `打字` Unicode（记事本验证） | ✅ 你好abc123！迷你世界 |
| `hit pause_editmap` / `视角` / `滚轮` / `长按` | ✅（menu 里同一按钮位是「试玩」） |
| `关面板, 退出试玩`（简易布局世界，Esc 直接暂停型） | ✅ 成功（耗时 27~45s 全是游戏自己加载世界编辑器慢） |

---

## UGC 3.0 游戏内编辑器·脚本全流程（实测打通）

### 0. 两种鼠标模式（`info` 看 captured）

| 模式 | captured | 特征 | 怎么切 |
|---|---|---|---|
| 准星模式 | True（clip 裁到客户区） | 光标锁在窗口中心；SendInput 键盘无效 | 光标模式下 `发键 esc` / `发键 \`` |
| 光标模式 | False | 能点 UI；顶部出现「提示：ESC或~返回准星模式」 | 准星模式下 `发键 \``（VK 0xC0） |

### 1. 进脚本编辑器（两种布局自动判）

- **完整工具栏布局**：世界视图顶栏 触发器 195,100 ｜ 资源库 282,100 ｜ 界面 370,100 ｜ 玩法 457,100 ｜ 模组 568,100 ｜ 帮助 655,100 ｜ **工具箱 741,100** ｜ 左列 搭建 101,192 ｜ 高级 101,290 ｜ 选择 101,410；工具箱下拉：商店设置 824,110、**脚本 919,110**。
- **简易布局**（同账号新建/简易编辑器）：左上只有 3 个圆图标——触发器黄色 (105,92)、? (202,92)、**工具箱 (287,92)**；下拉：商店设置 372,130、**脚本 462,125**。`打开脚本` 短语会自动判（看 741,100 是不是白色工具箱图标）。

### 2. 脚本文件在磁盘哪里

`%APPDATA%\miniworddata110\data\w<owid>\ugc\scene\logic\components\scripts\`

| 文件 | 说明 |
|---|---|
| `c77212752244236522639402.script` | 正式文件：ZIP（含同名 .script + desc.json），**加密**，不能直接写 |
| `...script_temp\c77212752244236522639402.script` | **明文 Lua 草稿**（参考用；改了它编辑器不认——编辑器读的是 .script） |
| `...script_temp\desc.json` | `{"id":"...","displayName":"世界组件2","type":11,"scriptSrc":3,...}` |

### 3. 把磁盘上的 .lua 灌进编辑器

PowerShell 里一条短语就够：`python mwctl.py do "跑脚本 C:\path\my.lua"`。
手工步骤：`文件 200,52` → `打开 218,72` → 原生「打开」对话框（`dlgopen PATH`）→ 覆盖确认框 `确定 481,506 (cc)` → `文件` → `保存 218,108` → 返回 `108,90`。
- ⚠ CEF 编辑器**吃不到 SendInput 键盘**、没法粘贴：不要往编辑器里打字，一律走「文件→打开」。`打字` 只对游戏原生输入框/记事本类控件有效。

### 4. 试玩 + 看 print 日志

- `试玩`（点左下 ▶ 101,669 lb）→ 轮询 captured。
- `看日志`：切光标 → 点监控机器人 1026,75 (rt) → 调试面板 → **自动打开「全量监控」开关**（1144,84 rt）。
- 脚本 `print()` 显示为 `[07:00:42.741]Log: XXX`；OCR 能认出来（可能带 OCR 噪声，如 `•,ß' [ 07 ： 00 ： 42 ． 741 月 Log ： MWCTL-V3-OK`，子串匹配照样命中）。
- `关面板`（1243,85 rt ✕）→ `退出试玩`。

### 5. 最小验证证据

`OnStart()` 里 `print("MWCTL-V3-OK")` → `跑脚本 xxx.lua MWCTL-V3-OK` → ✅ 日志校验通过。

脚本模板回调：`Script.propertys`、`Script.openFnArgs`、`Script:OnStart()`、`Script:OnPlayerClickBlock(event)`、`Script:OnCustomEvent(event,arg1,arg2,arg3)`、`Script:OnKeyW()`、`Script:OnPeriodicTask()`、`return Script`。

---

## 已知的坑（重要）

1. **鼠标捕获态**：准星模式下 `captured=True`，`click`/`move` 无效。解决：`发键 \`` 切光标，或 `发键 esc` 呼出暂停卡片。
2. **SendInput 键盘在准星/试玩态无效** → 用 `发键`（PostMessage）。菜单/输入框里 `按`/`打字` 有效。
3. **CEF 编辑器吃不到 SendInput 键盘** → 走「文件→打开」把 .lua 灌进去。
4. **Esc 的语义随世界/模式而不同**（实测两种）：
   - 世界 A：试玩准星态 `按 esc` 先切光标(play_cursor)，再 `发键 esc` 出暂停卡片；
   - 世界 B：试玩准星态 `按 esc`/`发键 esc` 都**直接**弹暂停卡片(pause)，再 Esc 回试玩；
   - 世界编辑视图下 `发键 esc` = 开关开发者菜单(menu)；
   - 调试面板开着时 Esc 只关面板。
   → 别硬编码 Esc 次数，用 `状态`/`退出试玩`（内部轮询状态自适应）。
5. **`退出试玩` 偶发很慢（20~45s）不是脚本卡住**：点了「编辑地图」后游戏要加载世界编辑器，UI 线程忙十几到几十秒，那段时间 PrintWindow 也跟着阻塞。v3 已加看门狗（0.9s 超时 → 临时改屏幕抓并打印一行提示），会一直等到 world 出现；**别在它加载时再补点**。
6. **刚开脚本编辑器（CEF）头 0.3s 不吃点击** → `打开脚本` 里有 `time.sleep(0.3)` 稳定；`导入` 里原生对话框/菜单有重试。
7. **工具箱下拉可能本来就开着**（手动点过）→ 第一次点工具箱反而把它关掉。`打开脚本` 已内置自愈：没进 editor → `发键 esc` 收拾干净（关下拉或开关一次菜单）→ 再来一遍。
8. **同内容保存游戏不重写文件**：`保存` 会盯磁盘 mtime 2.5s，没变会提示「内容可能与上次完全相同」，不算失败；`跑脚本`/`重跑` 照常继续。
9. **窗口没在前台时第一下点击只起「激活窗口」作用** → `_click_key` 前先 `ensure_foreground()`；`do`/`batch` 开头也会先切前台。
10. **游戏偶发卡死（未响应）**：`IsHungAppWindow(hwnd)=1`、PrintWindow/WM_NULL 都不返回 → 只能 `Stop-Process minigameapp` 后 `mwctl.py launch`（约 20s 出窗），再手动导航：进入游戏 (650,545) → 大厅活动弹窗 X (1205,134) → 开始游戏 (795,270) → 世界卡片 (568,320) → 编辑模式 (715,555)。导航坐标仅 1296×759 实测。
11. **输入框会重排界面**：点输入框 → `打字` → 点空白提交后按钮移位；输入框不支持 Ctrl+A，用 `按 end` + `按 backspace --times N`。
12. **PowerShell 里中文输出丢失**：先 `$env:PYTHONUTF8='1'`，或重定向到文件再看。
13. **窗口会被挪动/缩放/拉成怪形状** → 设计坐标 + 锚点自动换算；超宽窗口下暂停卡片会被游戏自己裁掉右半（按钮仍按 rt 锚点可点）。
14. **最小化**：`do`/`batch` 自动唤醒（无焦点还原→focus→临时置顶）→ 干完 re-minimize 并把焦点还给原窗口；`state`/`shot` 等单命令最小化时也会自动唤醒采样（缩回）。
15. **OCR 对 12px 中文小字不稳**（WinRT）：编辑器菜单「文件/打开/导出」4x 下能认对，但「保存」常被认成「0」「f早存」；日志/代码/提示条这些基本能认。
    - `find` 做了多尺度(4x→2x)+二值化+字符覆盖率(≥0.5)兜底；模糊命中带 `[模糊0.50]` 标记，可能有多处同分（会按阅读顺序列出来，用 `--index` 选）；
    - 已知的固定按钮（file_save/file_open/pause_editmap…）优先用 **地标 + `hit`**，比 OCR 稳；
    - `find`/`see` 一次要 ~1.2s(2x)~2s(4x) 的 OCR 启动时间，别在循环里高频调。
16. **CEF 下拉菜单在 PrintWindow 截图里能截到**（打开/保存/导出/清空 可见），不用切 `--screen`。
17. **PostMessage 鼠标消息对游戏无效**（v5 实测 3 次：主窗口/CEF 子窗口的 WM_MOUSEMOVE/LBUTTONDOWN/LBUTTONUP 全无反应）→ 游戏 UI 只认 SendInput 真光标 → 所以才做「鼠标礼让」而不是后台点击；别再试后台点击了。
18. **v5 礼让导致的「变慢」**：如果用户一直在晃鼠标，每步最多会等 `MWCTL_YIELD_MAX`(6s)；脚本自己跑时（光标没人动）不增加耗时。每个点击后光标会回到用户位置再来回跳，属预期。`MWCTL_YIELD=0` 可关。

## 给下一个 AI 的交接提示

- **如果是 AI 读这份东西**：优先读 Skill：`<skills 目录>\mini-world-console\SKILL.md`（配套 references 5 份，文档最全）。
- **工作流**：先 `python mwctl.py see`（或 `state`）看懂现在在哪、屏幕上有什么 → 有明确短语的动作直接 `do "..."`；模糊需求丢 `ask "..."`；要动屏幕上的文字用 `find <文字> --click`；固定按钮用 `hit <地标>`。
- 改代码套路：自己把新 lua 写到 `%TEMP%\doubao_cu\xxx.lua` → `python mwctl.py ask 帮我改一下代码 <lua> 看到 <日志标记>`（或 `do "跑脚本 <lua> <标记>"`）→ 看输出「✅ 日志校验通过」。
- 先 `state` 看界面；`do "..."` 前窗口关不关在前台都行（会自动切）。
- 游戏目录：`<游戏目录>\`（启动器 `MicroMiniNew.exe`，实际进程 `minigameapp.exe`）
- 用户数据：`%APPDATA%\miniworddata110\data\`
  - 地图存档：`data\worlds\w<owid>\`；开发工程本体在 `data\w<owid>\`（`ugc\scene\logic\components\scripts\` = 脚本）
  - 结论：只有脚本能走「明文 .lua → 编辑器导入 → 保存」；模型/贴图/触发器还走 UI。
- 改代码：全部在 `mwctl.py`；地标在 `P` 字典(+`STATE_ELEMENTS`/`ELEMENT_DESC`)，状态识别在 `classify()`，短语在 `PHRASES`，自然语言在 `plan_request()`，屏幕理解在 `_ocr_boxes()`/`find_text_all()`/`describe_screen()`；`ocr.ps1` 的 `-Boxes` 输出 LINE/WORD 坐标。
- 调试技巧：改了 `classify()` 后可用离线回归（`offline_classify.py`，40 例）验证不误判；临时截图用 `shot`；卡住先看 `info` 的 hung/前台。
- 还没做：'冰封末日' 实际玩法脚本；触发器可视化编辑；资源（贴图/模型）导入；断点调试。

---

## v1.1 变更（MWCE 1.1.0 · 2026-12-27，《冰封末日》反馈全修）

1. **`logs` 与 `ocr-logs` 分家**：
   - `python mwctl.py logs [--grep S] [--component X] [--level error|warn|info] [--tail 50] [--clear]` → **真实调试日志**（内部调 `modgen.py logs` → MCP `read_debug_log`，按消息里的 `[HH:MM:SS.mmm]` 时间戳排序、可按组件/级别/关键字过滤、`--tail` 默认 50、`--clear` 读完清空）。`--component` 可填组件 id 或 displayName 子串；`--level` 填 `print/1` `warn/2` `error/3` 及以上。
   - `python mwctl.py ocr-logs [--expect S] [--timeout 15] [--up N] ...` → **旧 `logs` 的语义**：OCR 读屏幕上的调试面板（以前叫 `logs`，现已改名）。`--up` 过大会自动夹倍率（面积≤16MP、边长≤8192），不会再 `MemoryError`。
   - 自然语言短语 `读日志` / `等日志` 仍是 OCR 版（屏幕面板），没变。
2. **`click --interact`**：等价于 `--right --allow-captured`（捕获态右键交互方块，如 PlayerClickBlock 的右键路径）。捕获态下默认 `click` 仍被拒（退出码 2），报错文案会教用 `--ensure-cursor` / `--interact`。
3. **按键别名**：`key` 认 `` ` ``（反引号）、`backquote`、`backtick`、`grave`、`tilde`、`0xC0`、`192`，以及 `- = , . / ; ' [ ] \` 等符号键（`vk_of` 支持 `0x..` 十六进制与纯数字）。
4. **`mwctl.py --help` / `子命令 -h` 永远本地打印**（不转发 vdesk，不再被子会话转发吞掉）。
5. **`state` / `info` 的会话字段**：`vdesk` 现在是「游戏在子会话」；新增 `game_in_vdesk` / `caller_session`；`downgraded` 仅在「游戏也不在子会话」时才为真。
6. **坐标系（重要，两套别混用）**：

| | `mwctl.py click X Y` | `tools\vdesk\vdesk.py click X Y` |
|---|---|---|
| 坐标系 | **设计坐标 1296×759 参考系**，按窗口缩放系数 k 自动换算；`--anchor lt/ct/cc/...`（默认 lt）或 `--norm` 千分比 | **绝对屏幕像素**（屏幕左上角 0,0；不换算窗口位置） |
| 按钮 | `--left`(默认)/`--right`/`--double`/`--interact` | `--button l\|r`、`--double` |
| 用途 | 点游戏内按钮/地标（首选） | vdesk_launcher 原始屏幕点击（兜底，少用） |

7. **`world box`（modgen）自动分块**：区域超 32³/单块上限不再报错，自动按 `--max` 分块读；`--chunk-limit` 默认 65536 块，总块数超过才报错并给 hint。

---

## v1.2 变更（MWCE 1.2.0 · 2026-12-27，「少看图」：固定 ROI OCR + 回归截图 + 瞄准做实）

背景：《冰封末日》开发 AI 复盘「几十次截图识图，真正必须看图的只有 UI 长什么样 / Toast 写了什么 / 是否被遮挡」。1.2.0 给 mwctl 补两件轻量视觉校验工具（其余交给日志断言 / UGC 状态 / `modgen world aim` / `click-block`，规范见 SKILL.md §G）。

1. **`ocr-roi X1 Y1 X2 Y2 [--expect 文字 ...] [--grep S] [--timeout 8] [--poll 0.4] [--up 2] [--json] [--save F]`**
   - 只截 **设计坐标 1296×759** 里的 ROI（`_design_roi_to_img(g, roi)` 按窗口缩放系数 k 与边框 8,31 自动换算成窗口图像素 `px_roi`）→ 放大 `--up` 倍 OCR → 关键词断言。
   - `--expect` 可多次 = **全部都要出现（AND）**；会自动轮询到 `--timeout`（秒，默认 8）为止（`--poll` 默认 0.4s）；不给 `--expect` 只读一次文字。
   - `--grep` 只过滤输出行（任一命中即保留），不影响断言；`--json` 打**单行 JSON**：`{ok, roi, px_roi, expect, missing, matched, lines, elapsed, saved, up}`。
   - **退出码 0=断言通过/无断言，1=--expect 没等到**（可直接当测试断言用）；`--save` 把 ROI 裁剪图存盘当回归证据。
   - 用法示例：`python mwctl.py ocr-roi 980 70 1290 130 --expect "材料不足" --json`
2. **`snap 标签 [--roi X1 Y1 X2 Y2] [--dir D] [--json]`**
   - 回归截图：`snapshot()` 截当前窗口 → 按标签存 `<PKG>\modgen\logs\snaps\<YYYYmmdd_HHMMSS>_<标签>.png`（标签只留字母数字下划线中文横线；同秒重名自动加 `_2`）；`--roi` 只截一块设计坐标区域；`--dir` 改目录；`--json` → `{ok, path, w, h, roi, px_roi}`。
   - 只该在关键节点各截一张（打开 UI / 100% / 领取后），**不要每步都截**；布局/裁切/文字/遮挡用图看，判定用日志。
3. 相关（modgen 侧，不属于 mwctl）：
   - `modgen world aim X Y Z`（v1.2.0 重写）：UGC 读 `Actor:GetFaceYaw/GetFacePitch` + `Player:GetRayOriginPos` + `Player:GetAimPos` → 目标角 → `mwctl relmove --steps 8` → 每轮实测 Δ角/px 更新增益（clamp 0.05–0.8）→ 直到 `GetAimPos == 目标方块`。默认灵敏度 0.165°/px（实测 0.16–0.36 漂移，所以必须闭环）。
   - `modgen world click-block X Y Z [--button left|right] [--expect-log S ...]`：对准后对屏幕中心（设计坐标 648,391）`click --allow-captured`，点前清空调试日志、等 `--wait`（默认 0.8s）后读 `read_debug_log` 断言。
   - 实测（2026-12-27 冰封末日试玩态）：`click-block -687 64 664 --expect-log 点击机器` → `[冰封] 点击机器 kind=convert OpenUIView=true`，ok=true；`relmove(240,40)` 转偏后 `aim` 2 轮收敛命中（round1 px=-160 → dyaw=-57.2° → 增益 0.3577；round2 已在目标上）。

---

## v1.3 变更（MWCE 1.3.0 · 2027-01-01，运行档案 + vdesk 监视窗 + P0 修复）

> 云主机（Linux）编码 + 单测；**2027-01-01 已在本机 Windows 真机验收通过**（清单 1–7，见 NOTES ㉖⑧）。

- **每条 mwctl 命令自动进运行档案**：`main()` 包装器 → `tools/runlog.py emit`（`src=mwctl cat=cmd`，带 `dur_ms`/退出码/参数摘要）；退出码 2/3/4=warn、其它非 0=error。走 vdesk 转发的命令由子会话里的内层 mwctl 记录（不重复）。
- **`mwctl info`**：末尾新增「用户手动提示(user_hint): …」（监视窗「已手动处理」写的那句）与「运行档案: <rid> | 阶段 <phase> | 判定 [ok/warn/stuck] …」；`界面状态` 识别失败（MemoryError）改为中文提示；新增 `main_menu`（主菜单/大厅，深蓝底 + 亮按钮横条启发式，**2027-01-01 真机主菜单复核通过**：实际由 (795,270) 探针命中，(650,545) 那条临界未过，详见 NOTES ㉖⑤⑧）；`STATE_ALIASES` 加 `main_menu/主菜单/主界面/大厅`。
- **`mwctl launch`**：新增 `--timeout <秒>`（默认 env `MWCTL_LAUNCH_TIMEOUT` 或 120）、`--no-wait`；必须走 vdesk（游戏已在 vdesk 子会话才能直接 launch）；Popen 后轮询 `game_window()`，每 10s 打印进程，超时给进程状态并清理无窗口残留 `MicroMiniNew.exe` → 退出码 4。
- **`mwctl.py` 配合 vdesk**：`vdesk.py send()` 现在校验子会话 WTS Active（Disconnected → 中文报错）；`shot` 校验本次新帧；`mwctl` 本体改动基本只有上面这些 + 入口/埋点。
- 队列通道说明：`vdesk.py click/move/drag/wheel/key/keydown/keyup/shot/...` 与监视窗接管共用 `%TEMP%\mwce_vdesk\req\<id>.txt → resp\<id>.txt`（agent `proto:2` 时）。

