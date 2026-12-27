# mwctl 命令与短语完全手册（v5）

运行方式（下文 `<MWCTL>` = `<本skill目录>/scripts/mwctl.py` 的绝对路径）：

```powershell
$env:PYTHONUTF8='1'            # PowerShell 里不设这句中文输出可能乱码/丢失
python <MWCTL> <命令> ...
```

`ocr.ps1` 必须和 `mwctl.py` 在同一目录（WinRT OCR 辅助脚本）。依赖：Python 3.13 + Pillow。

---

## 1. 一次命令行调用 = 一个进程

| 命令 | 作用 / 参数 |
|---|---|
| `info` | 窗口位置/大小、客户区、缩放系数 k、iconic、hung、前台窗口、光标、captured、界面状态 |
| `state` | 打印当前界面状态 + captured/窗口/k/iconic（最便宜的状态查询，~0.2s） |
| `wait <状态> [超时秒]` | 轮询等到某状态出现（支持中文别名：`wait 试玩 40`、`wait editor 10`、`wait 调试 10`） |
| `launch` | 游戏没跑时启动迷你世界（`<游戏目录>\MicroMiniNew.exe`） |
| `focus` | 把游戏窗口切到前台（不还原前台窗口） |
| `shot [文件] [--screen] [--full] [--crop X1 Y1 X2 Y2]` | 截游戏窗口存 PNG（默认 PrintWindow，被遮挡也能截；`--screen` 屏幕抓；`--full` 整屏；最小化自动唤醒截完缩回） |
| `click X Y [--anchor lt] [--norm] [--right] [--double] [--atomic] [--ensure-cursor] [--allow-captured]` | 按设计坐标点击（`--anchor` 用 `lt/lc/lb/ct/cc/cb/rt/rc/rb/px`；`--atomic` = 移动+按下+抬起 同一批 SendInput，捕获态用）。**捕获态默认拒绝（exit 2）**：先 `cursor release`、加 `--ensure-cursor` 自动 release，或 `--allow-captured` 硬点 |
| `cursor [status\|release]` | 光标态：`status` 打印 captured；`release` 按 ` 切到「光标态」（同游戏里按 ` 键；脚本 `OpenUIView` 开的 UI 要光标态才点得到按钮），仍捕获则 exit 3 |
| `fixwin [--width 1296 --height 759]` | 窗口被缩小/移出屏 → 用 SetWindowPos 恢复到标准 1296×759 并拉回屏内（设计坐标才不歪） |
| `move X Y [--anchor lt]` | 移动光标（不还原位置，故意的） |
| `drag X1 Y1 X2 Y2 [--dur 0.35] [--anchor lt]` | 按住拖动 |
| `scroll X Y NOTCHES` | 滚轮（正=上） |
| `key KEY [--times N]` | SendInput 按键（enter/esc/tab/space/字母数字/f1…，可 `w`、`ctrl`？不行，组合用 hotkey） |
| `hold KEY 秒数` | 按住某键 N 秒（如 `hold w 2` 前进） |
| `hotkey ctrl s` | 组合键 |
| `type "文字"` | Unicode 注入打字（中文不用输入法；只对原生输入框/记事本类有效，**CEF 编辑器不行**） |
| `relmove DX DY [--steps N]` | 相对移动鼠标（转头/视角，捕获态有效） |
| `postkey KEY [--times N] [--hold 0.06]` | PostMessage 送键（准星/捕获态用；SendInput 键盘在准星态无效时用这个） |
| `dlgopen PATH [--timeout 6]` | 给原生「打开」文件对话框填路径并点「打开」 |
| `sleep 秒数` | 等待 |
| `do "短语；短语；…"`（别名 `短语`） | **一句话多步**，见 §3 |
| `batch 文件.txt` | 每行一句短语（`#` 注释，空行跳过），一个进程/一次唤醒跑完 —— 多步任务首选，最快 |
| `ocr [png] [--up 2.0]` | Windows OCR 逐行输出当前窗口（或 png）文字 |
| `logs [--expect 文本] [--timeout 15]` | OCR 调试面板日志；带 `--expect` 先轮询等该文本出现，出现返回 0，超时返回 1 |
| `hit 地标名 [--wait 秒]` | 按地标表 P 点击固定按钮（`hit pause_editmap` / `hit monitor_bug` / `hit file_save`…） |
| `see` | **读屏**：界面状态 + OCR 画面文字（每行带设计/屏幕坐标）+ 当前界面可点的地标（带人话说明） |
| `find <文字> [--click] [--index N]` | OCR 模糊找字：列出命中（设计/屏幕坐标 + 行内容 + 分数）；`--click` 点它（多命中和歧义用 `--index` 选） |
| `ask "<自然语言>"` | 模糊需求 → 拆句 → 映射成短语序列 → 执行，见 §4 |
| `ui [状态]` | **界面层级地图**：当前（或指定）界面有哪些区域/元素（设计坐标+锚点+hit 名+作用）+ 此界面能达成的目标。**0 秒本地知识，不截屏不 OCR** |
| `what <目标关键词>` | **目标地图**：`what 看日志` → 做法（短语/地标/路径/适用状态/结果）。无参数=列出全部目标；查不到 rc=2 并列出全部目标 |

退出码：`0` 成功；`1` 某步失败（会打印第几步、错因）；`2` 不认识的短语/听不懂的句子（会列出可选项）。

### 单独命令 vs do/batch 的最小化差异
- 单命令（`state`/`shot`/`hit`/`click`…）窗口最小化时会**自动唤醒**采样，但**不会缩回去**。
- `do` / `batch`：最小化 → 无焦点唤醒 → 干活 → 干完**自动缩回去**并把焦点还给原窗口；`finally` 里保证执行。
- v5 鼠标礼让：任何命令结束后光标回到命令开始时用户的位置；被我们切走的前台窗口会还给用户（`focus`/`launch` 除外）。

### 环境变量
| 变量 | 默认 | 含义 |
|---|---|---|
| `MWCTL_YIELD` | `1` | `0/off/false/no` = 关闭鼠标礼让（点击后不还光标、不等用户停手） |
| `MWCTL_YIELD_IDLE` | `0.35` | 检测到用户动鼠标后，光标静止多少秒算「停手」 |
| `MWCTL_YIELD_MAX` | `6` | 最多礼让等多少秒（用户一直动鼠标时不无限等） |

---

## 2. 地标表 P（`hit <名>` 或短语内部）

| 地标 | 设计坐标 | 锚点 | 说明 |
|---|---|---|---|
| `toolbox` / `toolbox_script` / `toolbox_shop` | 741,100 / 919,110 / 824,110 | lt | 完整工具栏布局：工具箱 / 下拉·脚本 / 下拉·商店设置 |
| `toolbox_simple` / `toolbox_script_simple` / `toolbox_shop_simple` | 287,92 / 462,125 / 372,130 | lt | 简易布局（左上 触发器/问号/工具箱）：工具箱 / 下拉·脚本 / 商店设置 |
| `file_menu` / `file_open` / `file_save` | 200,52 / 218,72 / 218,108 | px | 脚本编辑器·文件 / 打开 / 保存 |
| `editor_back` | 108,90 | px | 脚本编辑器·返回箭头 |
| `confirm_ok` / `confirm_cancel` | 481,506 / 818,506 | cc | 「未保存文本，继续导入将会覆盖」确定 / 取消 |
| `play` | 101,669 | lb | 世界编辑视图·左下 ▶ 试玩 |
| `monitor_bug` | 1026,75 | rt | 试玩中·右上监控机器人（开调试面板） |
| `pause_editmap` / `pause_modmanage` | 918,452 / 1040,452 | rt | 暂停卡片·编辑地图 / 模组管理（menu 状态同位置是「试玩」） |
| `debug_close` / `debug_fullmon` | 1246,84 / 1144,84 | rt | 调试面板·关闭 ✕ / 全量监控开关 |

> 固定按钮永远优先用 `hit`/短语（地标坐标是实测标定的），**不要**用 `find` 去找「保存」这种小字菜单（OCR 不稳，见 pitfalls 15）。

## 3. 短语连招（`do "..."` / `batch` 用）

- 分隔符：`;` `；` `,` `，` `|` 和换行。每段开头的「然后 / 再 / 接着 / 并 / 之后 / 最后 / 先」等填充词自动忽略。
- 路径含空格用 `"..."` 或 `「...」` 包住。
- PowerShell 里整句用**双引号**包住（半角分号不包会被 PowerShell 当命令分隔符）。

| 短语（别名） | 作用 | 前置状态 |
|---|---|---|
| `状态` / `state` | 打印当前界面状态 | 任意 |
| `等到 <状态> [超时]` / `等待状态` | 轮询等到某状态（别名同 `wait`） | 任意 |
| `切光标` / `光标` / `光标模式` | 准星(捕获) → 光标模式（已是则不动） | 任意 |
| `打开脚本` / `打开脚本框` / `脚本` / `脚本编辑器` | 自动判布局（完整/简易）→ 工具箱 → 脚本，进 Lua 编辑器；下拉已开着也能自愈 | 世界/试玩/菜单/编辑器 |
| `导入 <lua>` / `粘贴 <lua>` / `导入文件 <lua>` | 文件→打开→对话框填路径→[覆盖确认 确定] | 脚本编辑器 |
| `保存` | 文件→保存；盯磁盘 `.script` mtime/size，2.5s 没变 = 内容相同游戏不重写（不算失败） | 脚本编辑器 |
| `返回` | 返回箭头回世界编辑视图并切回光标模式 | 脚本编辑器 |
| `试玩` / `开始测试` / `测试` `[超时秒]` | 点左下 ▶，轮询到 captured=True（默认最多 40s） | 世界/编辑器视图(光标) |
| `看日志` / `日志` / `调试` / `调试面板` `[png]` | 切光标→点监控机器人→调试面板，**自动点开「全量监控」**（已开不点） | 试玩中 |
| `读日志` / `日志内容` / `ocr` | OCR 读调试面板日志并打印 | 调试面板开着 |
| `等日志 <文本> [超时秒]` / `等待日志` | 轮询 OCR 直到日志出现该文本（忽略空格/全半角） | 调试面板开着 |
| `关面板` / `关闭面板` / `关调试` | 点调试面板右上 ✕，轮询回到试玩态 | 调试面板 |
| `退出试玩` / `编辑地图` | 不在试玩直接跳过；否则 Esc→暂停卡片→编辑地图→世界编辑视图(光标)。兼容两种 Esc 语义；可从 menu/debug 起手 | 试玩/暂停/菜单/调试 |
| `重跑 [期待文本] [超时秒]` | 编辑器里改完 → 保存 → 返回 → 试玩 → 看日志 → [等日志] | 脚本编辑器 |
| `跑脚本 <lua> [期待文本] [等日志超时]` / `一键` / `run` | 智能一键（见 §5 状态机） | 任意 |
| `等 <秒>` / `等待` / `sleep` | 等待 | 任意 |
| `截图 <文件>` | 截游戏窗口存 PNG | 任意 |
| `按 <键> [次数]` / `按键` | SendInput 按键（菜单/输入框有效） | 菜单/光标态 |
| `发键 <键> [次数]` | PostMessage 送键（试玩/准星态用） | 准星态 |
| `长按 <键> <秒>` | 按住某键 N 秒（`长按 w 2` 前进） | 试玩中 |
| `打字 <文字>` / `输入` | Unicode 注入文字 | 原生输入框 |
| `点击 <x> <y> [锚点]` / `移动 x y` / `拖动 x1 y1 x2 y2` / `视角 <dx> <dy>` / `滚轮 <n>` 或 `滚轮 x y n [锚点]` | 设计坐标鼠标动作；`视角`=相对移动（转头） | 光标态 / 试玩视角 |
| `读屏` / `看懂` / `看看屏幕` / `屏幕` | 读屏（同 `see`） | 任意 |
| `找 <文字>` / `找字` / `点文字` | OCR 找这段文字 → 点它中心 | 任意 |
| `做 <一句话>` / `帮我` / `想要` | 模糊需求 → 自动匹配短语并执行（同 `ask`） | 任意 |
| `改代码 [lua] [期待文本]` / `改脚本` / `修改代码` | 给了 lua = `跑脚本` 全流程；没给 = 打开脚本编辑器 | 任意 |
| `界面地图 [状态]` / `地图` / `界面层级` | 同 `ui`：打印界面层级 + 可达成目标（0 秒，不读屏） | 任意 |
| `怎么 <目标>` / `怎么做` / `怎么达成` | 同 `what`：查目标地图（如 `do "怎么 看日志"`） | 任意 |

### 常用组合示例

```powershell
python <MWCTL> do "跑脚本 C:\work\ice.lua MWCTL-OK"
python <MWCTL> do "退出试玩；打开脚本；导入 C:\work\ice.lua；保存；返回；试玩；看日志"
python <MWCTL> do "重跑 MWCTL-OK"
python <MWCTL> do "关面板, 退出试玩"
python <MWCTL> do "看日志"          # 试玩光标态一键开面板+全量监控
python <MWCTL> do "做 退出试玩然后关面板"
python <MWCTL> batch steps.txt
```

## 4. `ask` / `做` 的自然语言意图表

`ask "<自然语言>"` 把一句话拆成子句（`然后/接着/之后/最后/并且/顺便/另外` 及标点），每个子句按关键词匹配成短语：

| 你说的话（含关键词） | 自动变成 |
|---|---|
| 改代码/改脚本/修改代码/把代码改了 (+ `.lua` 路径) | `跑脚本 <lua> [期待文本]`（导入→保存→返回→试玩→看日志→等日志） |
| 改代码/改脚本（没给路径） | `打开脚本`（只打开编辑器） |
| 打开代码界面 / 打开脚本 / 代码框 / 脚本编辑器 | `打开脚本`（自动判完整/简易布局） |
| 跑一下 / 运行 / 重跑 / 测试 (+ 路径 → `跑脚本`；在编辑器里 → `重跑`；否则 → `试玩→看日志[→等日志]`) | |
| 看日志 / 日志 / 调试面板 | 面板已开(`debug`) → `读日志`；否则 → `看日志` |
| 退出试玩 / 回地图 / 编辑地图 / 不玩了 | `退出试玩` |
| 保存 / 关面板 / 返回 / 切光标 / 试玩 / 状态 / 读屏 | 对应短语 |
| 出现/看到 XXX（ASCII 词） | 提取为「期待文本」用于等日志校验（`看到/出现/包含/打印/输出/有` 后的 ASCII 词） |

```powershell
python <MWCTL> ask 帮我改一下代码 C:\work\ice.lua 看到 MWCTL-OK
python <MWCTL> ask 打开代码界面
python <MWCTL> ask 看日志
```
听不懂的句子：`ask` 退出码 2 并说明没听懂哪句；`do "做 ..."` 报 PhraseError。

## 5. `跑脚本` 的智能状态机

```
state ──▶ 试玩/暂停/调试面板? ─是─▶ 退出试玩 ─┐
        └─▶ 确认框? ─是─▶ 点确定 ─────────────┤
        └─▶ 已经在 editor? ─是─▶ 跳过打开脚本 ─┴─▶ 导入 → 保存 → 返回 → 试玩 → 看日志 →[等日志 期待文本]
```
实测：同一世界 1296×759 从世界编辑视图起 **7.3 秒**；从试玩中起手 10~11 秒；编辑器里 `重跑` 7.6 秒。
`跑脚本 C:\nope\x.lua` 会直接报「找不到文件」退出码 1（不会先去开编辑器）。

## 6. 在别的 Python 脚本里 import

```python
import sys; sys.path.insert(0, r"<skill目录>\scripts")
import mwctl
mwctl.state_simple()            # -> 状态字符串
mwctl._run_sentences(["看日志", "读日志"])   # 等价 do，返回 0/1/2
mwctl._click_key("pause_editmap")
mwctl.type_text("hello")
mwctl.click_screen(sx, sy)      # 屏幕绝对坐标；内部有鼠标礼让
mwctl.cursor_pos()              # (x, y)
mwctl._yield_to_user() / mwctl.restore_user_env()   # v5 礼让函数（自己写循环时手动调）
```

## 7. 源码地图（要改 mwctl.py 时看这里）

| 位置 | 内容 |
|---|---|
| 常量区 | `BASE_DIR`、`OCR_PS1`、键鼠结构 `KEYBDINPUT/INPUT/_U/_mouse`、`ME_*` |
| `geom()` / `design_to_screen()` | 窗口几何与设计坐标换算（`px` 锚点：`ox+(x-8), oy+(y-31)`） |
| `focus_window` / `ensure_awake` / `ensure_foreground` / `reminimize` | 窗口前台/最小化 |
| `printwindow_capture` / `_pw_try` / `_grab_window_image` / `snapshot` | 截图 + PrintWindow 看门狗（`_PW_BLOCKED_UNTIL`） |
| `classify(img, captured, g)` | 10 种界面状态识别（像素探针） |
| `_ocr_lines` / `_ocr_boxes` / `norm_text` / `find_text_all` / `_hit_from_line` / `_char_cover` / `_binarize` | OCR 与模糊找字 |
| `describe_screen` | `see` 的实现（末尾附「此界面能达成的目标」） |
| `UI_TREE` / `GOAL_MAP` / `_print_ui_tree` / `_match_goals` / `cmd_ui` / `cmd_what` | v5.1 界面层级树 + 目标地图（`ui` / `what` / `界面地图` / `怎么`） |
| `_ETIQUETTE_ON` / `_yield_to_user` / `_restore_cursor` / `restore_user_env` / `_borrow_cursor` | v5 鼠标礼让 |
| `_run_sentences` / `plan_request` / `PHRASES` | do/batch/ask 与短语表 |
| `P` / `STATE_ELEMENTS` / `ELEMENT_DESC` / `STATE_DESC` / `STATE_ALIASES` | 地标与状态元数据 |
| `build_parser` / `main` | CLI；`main` 的 finally 调 `restore_user_env()` |