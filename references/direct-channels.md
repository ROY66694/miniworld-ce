# 更直接的控制通道（direct-channels）—— 像调试器一样操纵迷你世界？

> 现状：mwctl 走的是「截图 + OCR + 真光标点击」（受限于游戏只认 SendInput）。
> 下面 6 条是**更直接**的候选通道：要么绕开屏幕/鼠标，要么绕开 UI。
> 每条都给了「怎么验证」和「通了之后能干嘛」。**验证脚本：`scripts/probe_direct.py`（Windows 上跑）。**
>
> 已确认走不通的（别再试）：PostMessage 鼠标消息（3 次实验无效）、CEF 吃 SendInput 键盘、
> `.script_temp` 明文草稿（改了编辑器不认）。见 `pitfalls.md` §A。

## 速查表（按性价比排）

| # | 通道 | 一句话 | 验证命令 | 通了之后 |
|---|---|---|---|---|
| 1 | **CEF 远程调试（CDP）** | 脚本编辑器是 CEF(Chromium)，开 `--remote-debugging-port` 就能用 JS 直控 DOM | `python probe_direct.py relaunch 9222` → `python probe_direct.py ports` | 读代码 / 设代码 / 调按钮全走 JS：**不用 OCR、不用鼠标、不用文件对话框** |
| 2 | **CEF 无障碍（UIA）** | 加 `--force-renderer-accessibility` 后，Windows UIA 能拿到按钮名并 `Invoke()` | `python probe_direct.py uia` | 结构化 UI 树替代 OCR；Invoke 点按钮**不碰鼠标** |
| 3 | **print 日志落盘** | 若日志写文件，读日志不用 OCR | `python probe_direct.py logs`（先试玩让脚本 print 一条） | `logs`/`等日志` 变读文件：0ms、100% 准 |
| 4 | **世界数据明文 / .script 格式** | 磁盘上若有脚本明文副本，或 `.script` 能解开 | `python probe_direct.py marker <唯一字符串>` + `script` | 直接改盘 → 省掉「导入→保存」流程 |
| 5 | **进程命令行参数** | 看启动器给游戏传了什么（项目路径/世界 id） | `python probe_direct.py cmdline` | 构造「直达某世界编辑模式」的启动命令，省掉主菜单导航 |
| 6 | **Lua 沙箱能力** | `io`/`os`/`debug`/`require` 在不在 | `do "跑脚本 ...\probe_env.lua PROBE-DONE"`（看日志 LIB 行） | 若 `io` 可用 → 写「常驻命令轮询 bot」：`OnPeriodicTask` 读 `%TEMP%\mw_cmd.txt` 执行 = 游戏内控制台 |

---

## 1. CEF 远程调试（CDP）—— 最像「调试器」的一条

**原理**：脚本编辑器是 CEF（我们见过子窗口 `Chrome_WidgetWin_0` / `Chrome_RenderWidgetHostHWND`）。CEF 默认会透传 Chromium 开关；只要 `--remote-debugging-port=9222` 生效（或应用自己在 `CefSettings` 里开了 `remote_debugging_port`），本机 `http://127.0.0.1:9222/json` 就会列出页面 + `webSocketDebuggerUrl`。

**怎么验**（游戏先开着，随意进一个世界）：
```powershell
python probe_direct.py relaunch 9222     # 关掉游戏 → 用 minigameapp.exe --remote-debugging-port=9222 --remote-allow-origins=* --force-renderer-accessibility 重启
python probe_direct.py ports             # 看端口 + /json/version、/json 有没有 CDP 响应
```
- 输出 `>>> ✅ CDP 可用！` → 通了。再手动 `curl http://127.0.0.1:9222/json` 看 target 列表。
- 没响应 → 见下方「开关被吃掉的 fallback」。

**通了之后怎么用**（要新写一个 `cdp.py`，用 `websocket-client` 或纯 socket 连 `webSocketDebuggerUrl`）：
- `Runtime.evaluate` → `document.body.innerText`：拿编辑器整页文字（菜单/侧栏/代码），不 OCR。
- 找编辑器实例：`window.monaco?.editor.getModels()` / `window.ace?.edit(...)` / `document.querySelector('textarea')` / CodeMirror（`document.querySelector('.CodeMirror')?.CodeMirror.getValue()`）—— 看 mini 用的哪家。
- `editor.setValue('<新lua>')` 直接改代码 → 再 `document.querySelector('...保存按钮...').click()` 或直接调它内部保存函数 → **整个「导入 .lua → 覆盖确认 → 保存」全免**。
- 点菜单：`[...document.querySelectorAll('*')].find(e=>e.textContent.trim()==='文件').click()`。
- 风险：编辑器页面可能被 CSP 限制？CDP 的 evaluate 不受 CSP 影响。改完要 `保存` 才会写 `.script`。

**开关被吃掉的 fallback（按顺序）**：
1. 经启动器传：`MicroMiniNew.exe --remote-debugging-port=9222 --force-renderer-accessibility`；
2. 看游戏目录有没有 `libcef.dll` / `chrome_elf.dll`（确认是 CEF）；CEF 版本新的话 `--remote-debugging-pipe` 也未必有用；
3. 看 `minigameapp.exe` 旁边有没有配置文件/启动脚本可写开关；
4. 都不行 → 走第 2 条 UIA。

## 2. CEF 无障碍（UIA）—— 不碰鼠标的结构化 UI

**原理**：Chromium 只有在「无障碍被启用」时才向 Windows UIA 暴露 DOM 树；`--force-renderer-accessibility` 开关能强制打开（同样受 CEF 是否透传开关影响）。

**怎么验**：
```powershell
python probe_direct.py relaunch 9222     # 这个命令同时带了 --force-renderer-accessibility
python probe_direct.py uia               # 枚举窗口的 UIA 树：控件类型 / name / AutomationId / 是否支持 Invoke
```
- 如果树里出现 `name=[文件]`、`name=[保存]`、`name=[打开]` 之类的按钮/菜单项 → **通了**：用 UIA `InvokePattern.Invoke()` 点按钮不需要移动鼠标；`ValuePattern` 可读写输入框。
- 如果只有顶层窗口（`Chrome_WidgetWin_0` 下一层就没了）→ 说明开关没生效或 CEF 禁了无障碍；退而求其次：进编辑器后先手点一下、再用 `uia` 试。

**通了之后**：`find`/OCR 的活换成 UIA 树查询（毫秒级、无误识别）；菜单点击 = `Invoke()`。

## 3. print 日志落盘

**怎么验**：先让游戏打印一条带唯一标记的日志（试玩中），3 分钟内：
```powershell
python probe_direct.py logs
```
输出里看有没有 `.log` / `.txt` 文件被改动；把可疑文件 `Select-String -Pattern 'MWCTL'` 一下。
另外：调试面板里可能有「导出日志」之类按钮（`ui debug` 里未标定），点了会写文件——值得 `see` 看一眼面板。
也可以全盘找：`Get-ChildItem $env:APPDATA\miniworddata110,$env:USERPROFILE\AppData\LocalLow -Recurse -File -Include *log*,*.txt | Sort LastWriteTime -Desc | Select -First 20`。
（若引擎是 Unity：`%USERPROFILE%\AppData\LocalLow\<厂商>\<产品>\Player.log` 是经典位置。）

**通了之后**：`logs` / `等日志` 直接读文件，把 OCR 从「校验」里摘掉；脚本跑完 0.1s 出结果。

## 4. 世界数据明文副本 / `.script` 格式

**怎么验**：
```powershell
python probe_direct.py marker MWCTL-V3-OK     # 在 %APPDATA%\miniworddata110 里全盘搜脚本里的唯一字符串（UTF-8 + UTF-16LE）
python probe_direct.py script                 # 看 .script 的 zip 结构：加密标志位 / 无密码能否读
```
- `marker` 命中某个 `.json/.txt/.lua/.db` → 那是脚本的**明文副本**：看游戏读它还是读 `.script`（改它 → 重启世界 → 试玩看生效没）。
- `script` 显示 `ENCRYPTED` 且无密码读失败 → 若只是 ZipCrypto，可尝试已知明文攻击/翻二进制找密码（深水区，最后再碰）。
- 已知：`ugc\...\scripts\...script_temp\` 下有明文草稿但编辑器不读它；**要确认游戏会不会在某些时刻用别的明文文件**。

**通了之后**：直接写盘 → 重启世界/重进即可，`导入→覆盖→保存` 全免。

## 5. 进程命令行参数

**怎么验**：
```powershell
python probe_direct.py cmdline
```
看 `minigameapp.exe` 的 `CommandLine` 里有没有 `-project`/`--world`/路径之类。如果有项目路径/世界 id 参数 → 试着手工拼一条命令行直接进「某世界编辑模式」，写成 `mwctl.py` 的快捷启动。

## 6. Lua 沙箱能力（游戏内控制台！）

```powershell
python mwctl.py do "跑脚本 <skill>\scripts\examples\probe_env.lua PROBE-DONE"
python mwctl.py logs      # 或 do "读日志"
```
看输出里的 `LIB xxx = function/table/nil` 与 `TRY ...` 行：
- `io = table` 且 `TRY io.open_write => wrote` → **最理想**：写一个常驻脚本（`OnPeriodicTask` 每 0.1~0.3s 读 `%TEMP%\mw_cmd.txt`，一行一条命令：print / PushCustomEvent / 移动 / 生成对象…）→ 这就是**真正跑在游戏进程里的调试控制台**，AI 写文件就能指挥游戏，零鼠标零 OCR。
- `os = table` 但没有 `io` → 只能做时间/闹钟类，不能读命令文件。
- 全 nil → 沙箱干净，走 CDP/UIA 路线。

---

## 周末检查清单（按顺序，10 分钟）

1. 开迷你世界进入任意世界的世界编辑视图（游戏保持在前台）。
2. `python probe_direct.py cmdline ports` —— 记录输出（是否已有监听端口/参数长什么样）。
3. `python probe_direct.py relaunch 9222` —— 看游戏能不能带开关起来 + `>>> ✅ CDP 可用！` 有没有出现。
   - 没起来/弹登录 → 手动用启动器开游戏，然后只跑 `ports` 和 `uia` 看（不带开关时大概率没有）。
4. `python probe_direct.py uia` —— 看 UIA 树里有没有 `文件/保存/打开` 这类名字。
5. 试玩一次带 `print("MWCTL-OK")` 的脚本 → 立刻 `python probe_direct.py logs` —— 看有没有日志文件落盘。
6. `python probe_direct.py script` 和 `python probe_direct.py marker MWCTL-OK` —— 看 .script 结构与明文副本。
7. `python mwctl.py do "跑脚本 C:\...\probe_env.lua PROBE-DONE"` → `python mwctl.py logs` —— 看 Lua 沙箱 LIB 行。
8. 把 2~7 的输出整段贴回给 AI，决定下一步把哪条通道做成正式功能（写 `cdp.py` / `uia_ctl.py` / 文件日志读取 / 启动快捷方式 / 游戏内命令 bot）。

> 提醒：`relaunch` 会 `Stop-Process minigameapp -Force` 再拉起来，先存好你正在编辑的东西。
> 探测脚本本身只读不写游戏文件（除了 relaunch 正常重启进程）。