# 配方集（workflows）—— 拿到需求照着做

黄金流程：**先查地图(0 秒) → 再动手 → 有验证**。

```powershell
$env:PYTHONUTF8='1'
python <MWCTL> ui           # 0 秒、不截屏：当前界面有什么区域/元素 + 能达成什么目标
python <MWCTL> what 看日志   # 0 秒、不截屏：目标 → 做法（短语/地标/路径/适用状态）
python <MWCTL> state        # 0.2s：现在在哪个界面
python <MWCTL> see          # ~1-2s：OCR 读屏 状态 + 屏幕文字(带坐标) + 可点地标 + 可达成目标
```

> 别一上来瞎点，也别一上来就 `see`：**先 `ui` / `what` 查界面层级/目标地图**（`references/ui-tree.md` 是同一份知识的人读版）——图里有就直接 `do`/`hit`/`ask`；图里标「未标定」或对不上，才 `see` 读屏 / `find <字> --click`。

---

## 配方 1：改脚本并验证（最常用 ⭐）

1. 用你（AI）自己的文件工具写出新的 `.lua`，存到 `%TEMP%\doubao_cu\xxx.lua`（或用户给的路径）。
2. 在 `OnStart()` 第一行放 `print("某标记")`（纯 ASCII 大写，如 `MYMOD-OK`）。
3. 一条命令全自动（导入→保存→返回→试玩→看日志→等日志）：

```powershell
python <MWCTL> ask 帮我改一下代码 C:\Users\Roy\AppData\Local\Temp\doubao_cu\xxx.lua 看到 MYMOD-OK
# 等价：python <MWCTL> do "跑脚本 C:\...\xxx.lua MYMOD-OK"
```
4. 看输出最后有没有 `✅ 日志校验通过`；退出码 0 = 成功。

实测（从编辑器里起手 5.8s）：导入 1.6 → 保存 0.8 → 返回 0.4 → 试玩 1.2 → 开面板 0.6 → 等日志 1.1。

**改一行再跑**（编辑器还开着时）：`python <MWCTL> do "重跑 MYMOD-OK"`（保存→返回→试玩→看日志→等日志，7.6s）。
**已在试玩里**：`跑脚本`/`ask 改代码` 会自动先退出试玩再重来（10~11s）。

## 配方 2：只打开脚本编辑器（不改代码）

```powershell
python <MWCTL> ask 打开代码界面     # 或 do "打开脚本"
```
内部：判布局（完整/简易）→ 点工具箱 → 点「脚本」→ 等 `editor`；下拉本来就开着会自愈。

## 配方 3：新建/换一份脚本

编辑器里不能打字粘贴！所以永远是：写好 `.lua` 文件 → `do "导入 C:\...\new.lua"` → `do "保存"`（覆盖旧内容；弹 `confirm` 会自动点确定）→ `do "返回"`。
从零开始（世界编辑视图）就直接 `do "跑脚本 C:\...\new.lua 期待标记"`。

## 配方 4：看 print 日志

```powershell
python <MWCTL> do "看日志"          # 试玩中：切光标→点右上机器人→面板→自动开全量监控
python <MWCTL> logs                 # OCR 读面板日志文本
python <MWCTL> logs --expect MYMOD-OK --timeout 15   # 轮询等某条日志
python <MWCTL> do "关面板"          # 点 ✕ 回试玩
```
日志长这样：`[07:00:42.741]Log: MYMOD-OK`（OCR 有噪声也能子串命中）。

## 配方 5：退出试玩 / 回地图

```powershell
python <MWCTL> do "退出试玩"        # 或 ask 回地图 / do "关面板, 退出试玩"
```
- 如果开过调试面板：`关面板` 先，或直接 `退出试玩`（内部从 debug/menu 也能起手）。
- ⚠ **退出试玩可能 20~47 秒**：点「编辑地图」后游戏加载世界编辑器，UI 线程忙，PrintWindow 会阻塞并被看门狗切到屏幕抓。**别在这期间补点任何东西**，等命令自己返回（命令会一直等到 `world` 出现）。

## 配方 6：游戏卡死 / 没启动

```powershell
python <MWCTL> info                 # hung=1 或 IsHungAppWindow
Stop-Process -Name minigameapp -Force
python <MWCTL> launch               # ~20s 出窗；没跑才启动
```
启动后手动导航（仅 1296×759 实测）：`进入游戏 (650,545)` → 大厅活动弹窗右上 X `1205,134`（有弹窗才点）→ `开始游戏 (795,270)` → `世界卡片 (568,320)`（modgen_test）→ `编辑模式 (715,555)`，用 `click X Y` 或 `see` 确认每步，然后再 `state`。（旧坐标 470,300 会点到「创建新世界」）

## 配方 7：批量一步到位（多步任务的正确姿势）

`do` 一个进程跑一串；真正多段任务写批次文件，一次唤醒跑完（实测 10 句最小化下 20.69s）：

```
# steps.txt   （# 注释，每行一句短语）
退出试玩
打开脚本
导入 C:\work\ice.lua
保存
返回
试玩
看日志
等日志 MYMOD-OK 15
关面板
退出试玩
```
`python <MWCTL> batch C:\work\steps.txt`（任一句失败→停→退出码 1）。

## 配方 8：窗口最小化 / 被遮挡 / 怪形状

- 什么都不用改：坐标走设计坐标 + 锚点自动换算；`do`/`batch` 最小化时自动唤醒→干完缩回→还焦点。
- `shot`/`see`/`state` 在最小化时也会唤醒采样（单命令不会缩回，`do` 才缩回）。
- 窗口**超出屏幕**：PrintWindow 只能截到屏内部分（右边黑条），点击仍按几何算；别依赖截图。
- 如果强行不要礼让（比如做成定时后台任务）：`$env:MWCTL_YIELD='0'`。

## 配方 9：不抢用户鼠标（v5 默认行为，记住别破坏它）

- 点击/拖动/滚轮：**借光标 → 点 → 立刻还回原位**；每步前如果检测到你（用户）正在动鼠标，会等你停手（光标 0.35s 不动）再干，最多等 6s。
- 一条命令结束：光标还回命令开始时位置；前台窗口还给原来的窗口（`focus`/`launch` 除外）。
- `move x y` / `relmove`（视角、移动）是故意的，**不还**。
- 自己写 python 直接调 `mwctl` 函数时：可以用 `mwctl._borrow_cursor()`/`mwctl.restore_user_env()`，或直接调 `click_screen()`（内部已礼让）。
- 用户想更快、不在乎鼠标：设 `MWCTL_YIELD=0` 可关闭（点击后不还光标、不等停手）。

## 配方 10：找不到按钮 / 屏幕文字

```powershell
python <MWCTL> see                              # 列出当前状态可点的地标 + 全屏 OCR 行（带设计/屏幕坐标）
python <MWCTL> find 脚本                         # 列出所有命中：坐标、行内容、分数
python <MWCTL> find 全量监控 --click             # 直接点它中心
python <MWCTL> find 日志 --click --index 1      # 多命中选第 2 个
python <MWCTL> hit pause_editmap                # 已知地标直接点（最稳）
```
- `find` 忽略空格/全半角/大小写；4x→2x 多尺度 + 二值化 + 字符覆盖率(≥0.5) 兜底；模糊命中带 `[模糊0.xx]` 标记，可能同分多处 → 看 `see` 的输出自己挑 `--index`。
- 12px 中文小字 OCR 不稳（「保存」常认成 `0`/`f早存`）→ 固定按钮用 `hit`（例：`hit file_save`）。
- OCR 启动慢（一次 1.2~2s）：别在循环里频繁 `find`/`see`。

## 配方 11：试玩里动一动（走路/转头/按键）

```powershell
python <MWCTL> do "发键 w 3"         # PostMessage 送键（准星/试玩态有效）
python <MWCTL> do "长按 w 2"          # 按住 2 秒（SendInput hold）
python <MWCTL> do "视角 300 0"        # 相对移动鼠标转头（relmove）
python <MWCTL> do "按 esc"            # 注意 Esc 语义随世界不同（见 ui-map §6）
```
- 准星态 SendInput 键盘无效 → 用 `发键`（PostMessage）或 `长按`？——`长按` 是 SendInput `hold`，试玩里优先 `发键`；`按`/`打字` 只在光标态/输入框有效。
- 切光标：`do "切光标"`；切回准星：`do "发键 \`"`（反引号 = `~` 键）。

## 配方 12：在 Python 里编排（追求极致速度）

一个 python 进程里反复调，省去每次启动 ~0.3s：

```python
import sys; sys.path.insert(0, r"<skill目录>\scripts")
import mwctl
print(mwctl.state_simple())
mwctl._run_sentences(["看日志", "读日志"])
```
单独调函数前记得 `mwctl.ensure_foreground()`（`do`/`batch` 会自动做）。

---

## 常见报错对照

| 现象 / 输出 | 原因 → 处理 |
|---|---|
| `[do] 不认识的短语: 'xxx'`（rc=2） | 短语拼错 → 看 `references/commands.md` §3，或先 `see` |
| `找不到文件: ...`（rc=1） | lua 路径写错/不存在（注意 PowerShell 引号与空格） |
| `没有窗口` / `找不到窗口` | 游戏没开 → `mwctl.py launch`；卡死 → 配方 6 |
| `日志校验超时` / 等日志失败 | 脚本没 print 该文本 / 打印拼写不一致 / 面板没开；先 `do "看日志"` + `logs` 看真实日志 |
| 点了没反应 | 看 `info` 的 `captured`：准星态点不到 UI → `do "切光标"`；或前台对不对（`ensure_foreground` 已自动） |
| 保存提示「内容可能与上次完全相同」 | 同内容游戏不重写文件，不算失败 |
| PrintWindow 超时提示 | 游戏正忙（加载世界/编辑器），脚本已自动改屏幕抓，不要补点 |
| 中文输出乱码 | 先 `$env:PYTHONUTF8='1'` |