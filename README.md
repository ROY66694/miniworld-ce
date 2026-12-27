# 迷你造物引擎 MWCE（miniworld-ce）v1.0.0

> MiniWorld Creation Engine · GitHub: https://github.com/ROY66694/miniworld-ce · License: MIT

《迷你世界》PC 1.61（开发 3.0）的 **AI 模组生成工具链** —— 一句话 → Lua 脚本 / 贴图 / 自定义方块 prefab / 道具 prefab / 模组包（.mod）/ 触发器 / 自定义 UI 界面 / 蓝图建筑 / 世界方块写入 → 进游戏试玩 → 读日志断言 → 自修 → 打包成品（**正式发布由用户在游戏里手工完成**）。
2026-12-26 打包（2026-12-27 更新：⑳ 外部反馈 18 条修复 + vdesk 诊断）。

---

## 这是什么

- **modgen 主力通道**：mwrc 把 Lua 注入游戏的 `lua_State`，miniworld-mcp 把 UGC 3.0 编辑器暴露成 41 个 MCP 工具；`modgen/modgen.py` 把这些包成一条条 CLI 子命令。**不点鼠标、不抢焦点、不读屏**。（含自定义 UI 工程：`modgen ui` 建工程/套模板/增删改挪节点/锚点百分比/复制节点/工程开关/打进模组包，脚本 `Player:OpenUIView` 打开、`bind_to_scene` 工程在试玩自动显示、运行期 `CustomUI:SetText/SetSize/...` 动态改）
- **mwctl 兜底通道**：`scripts/mwctl.py`（OCR 读屏 + 模拟鼠标 + 界面层级地图）。只有 mwrc 连不上时才用。
- **全程留痕**：每个命令自动记操作日志 `modgen/logs/actions.jsonl`（附人话中文摘要 `zh`：标题 / 要点 / 原因 / 建议 / 日志摘录）→ 悬浮窗 / HTML 时间线（支持 精简·标准·详细 三档详细度 + 只看失败）。

## 包内容

| 路径 | 内容 |
|---|---|
| `SKILL.md` | **给 AI 看的主入口**（frontmatter 的 name/description 用于触发；正文 = 命令速查 + 工作流 + 红线 + 文档索引） |
| `AGENTS.md` | 给 Codex / 其它 agent 的指针：先读 `SKILL.md` |
| `modgen/` | `modgen.py` 主 CLI · `actlog.py` 操作日志 · `teximport.py` 贴图导入 · `minidive_link.py` 世界数据通道 · 模板 `hello_template.lua` · `specs/` `logs/` |
| `tools/` | `lua.py`（exec_lua）· `fgs.py`（fgui 界面查）· `fgclick.py`（按路径点）· `mwcall.py`（任意 MCP 工具）· `minidive_*.py` · `actlog_report.py` / `actlog_viewer.ps1/.cmd`（看板）· `mw_*` 解密/反编译研究脚本 · **`vdesk/`（虚拟桌面：child session 开关 + 子会话内 agent，点击不抢用户焦点）** · `child_session/`（子会话 RDP 宿主源码） |
| `mwrc/` | `start.ps1` 一键起服务+注入 · `mw.py`/`mw.ps1` 调试 CLI · `README.md` |
| `inject/` | 注入所需 4 个文件副本（`InjectorAPC.exe` `MwrcLoader_mm.dll` `inject.lua` `mwrc_connect.json`） |
| `scripts/` | 旧通道：`mwctl.py` `ocr.ps1` `probe_direct.py` `probe_world.py` `examples/` |
| `references/` | 文档：`NOTES.md`（~127KB 实测全记录）+ 11 份专题（lua-api / ui-tree / save-generation / pitfalls / mwctl-readme …） |
| `third_party/` | `mwrc-main/`（mwrc 服务端源码）· `miniworld-mcp-main/`（MCP 插件源码）——**不含 `.venv`** |

## 环境要求

- Windows 10/11
- 《迷你世界》PC 版 1.61（`minigameapp.exe`；装在一个能进「开发 3.0」编辑器模式的世界里）
- Python 3.11 ~ 3.13（建 venv 用）
- 可选：`minidive3.0mcp`（只有 `modgen.py world …` 子命令需要；路径在 `config.local.json` 的 `minidive_root` 或环境变量 `MINIDIVE_ROOT` 里配，见下方「配置」）

## 配置（`config.local.json` / 环境变量）

**仓库里不带任何个人路径 / 账号 / 世界 ID**，这些值由 `modgen/mwce_config.py` 统一解析：**环境变量 > `<PKG>\config.local.json`（已进 `.gitignore`，不会入库）> 无（报错并给指引）**。

```powershell
Copy-Item <PKG>\config.example.json <PKG>\config.local.json
notepad <PKG>\config.local.json
```

```jsonc
{
  "owid": 0,                        // 目标世界 owid（整数）。modgen 的默认世界；必填，没配会报错给指引；单次可用 --owid N 覆盖
  "game_dir": "D:\\...\\miniworldLauncher",   // 迷你世界启动器目录（里面有 MicroMiniNew.exe）
  "minidive_root": "D:\\...\\minidive3.0mcp", // 可选：minidive 根目录（里面有 server.py，只有 modgen world … 用）
  "minidive_py": ""                 // 可选：minidive 的 python；留空用 <minidive_root>\.venv\Scripts\python.exe
}
```

| 值 | 环境变量 | 字段 | 谁在用 |
|---|---|---|---|
| 世界 owid | `MWCE_OWID` | `owid` | `modgen.py run / closed-loop / heal / texture / prefab / modpack create` |
| 启动器目录 | `MWCE_GAME_DIR` | `game_dir` | `scripts\mwctl.py launch`、vdesk 起游戏示例 |
| minidive 根目录 | `MINIDIVE_ROOT` | `minidive_root` | `modgen.py world …`、`tools\minidive_*.py` |
| minidive 的 python | `MINIDIVE_PY` | `minidive_py` | 同上（缺省用 minidive 自带的 `.venv`） |

> 注入目录不属于配置项：`mwrc\start.ps1 -InjectDir <目录>`，默认 `%USERPROFILE%\mwrc_inject`。

## 在新机器上安装（恢复 venv）

```powershell
cd <PKG>\third_party\mwrc-main
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m pip install -e ..\miniworld-mcp-main
# 验证
.venv\Scripts\python.exe -c "import mwrc, miniworld_mcp, mcp; print('ok')"
```

> 原机的 venv 是绑死 Python 路径的（`pyvenv.cfg`），不能直接拷走，所以包里没带。
> 也可以整目录拷 `third_party\mwrc-main\.venv` 过来应急（同一台机的 Python 路径不变时才能用）。

## 启动 & 冒烟测试

```powershell
$env:PYTHONUTF8='1'
# 1) 起 mwrc 服务端（11455/11460）并注入（游戏要开着、在一个 3.0 世界）
powershell -ExecutionPolicy Bypass -File <PKG>\mwrc\start.ps1
# 2) 通了？
& <PKG>\mwrc\mw.ps1 ping                               # pong
# 3) 世界上的脚本组件 + 是否在编辑器
& <PKG>\third_party\mwrc-main\.venv\Scripts\python.exe <PKG>\modgen\modgen.py state
```

**注入说明**：`start.ps1` 默认从 `%USERPROFILE%\mwrc_inject` 找 `InjectorAPC.exe / MwrcLoader_mm.dll`（这是 loader 编译时写死的回退目录 `MWRC_FALLBACK_DIR`）。`inject/` 就是那 4 个文件的副本：换机器时把它们放回 `%USERPROFILE%\mwrc_inject`，或用 `start.ps1 -InjectDir <目录>`。要换路径得重新编译 MwrcLoader（源码在 `mwrc_build`）。

## 快速上手

```powershell
$py = '<PKG>\third_party\mwrc-main\.venv\Scripts\python.exe'
$mg = '<PKG>\modgen\modgen.py'

# 跑一个脚本组件（建/更新 → 挂世界 → 试玩 → 读日志 → 诊断 → 回编辑器）
& $py $mg run --script C:\work\mod.lua --name my_mod --expect MYMOD-OK

# 贴图 → 自定义方块 prefab
& $py $mg texture import --png C:\work\pic128.png

# 道具 prefab（item-kind: mess|tool|bow|projectile_item|food|equipment|gun）
& $py $mg prefab --action create --kind item --item-kind food --name my_item --icon 图片4 --desc "回复生命" --stack 32

# 模组包
& $py $mg modpack create --name MyMod --prefab <uuid或名字> --desc "演示"

# 自定义 UI 界面（建工程套模板 → 看树 → 加节点 → 改文本 → 保存；试玩时自动显示）
& $py $mg ui create --name my_hud --template hud_status_panel
& $py $mg ui tree --uiid <uiid>
& $py $mg ui add --uiid <uiid> --type label --parent <父id> --name my_label --attrs '{"text":"你好","x":20,"y":20,"width":160,"height":28}'
& $py $mg ui setcomp --uiid <uiid> --node <节点id> --property text --value "新文本"
& $py $mg ui save --uiid <uiid>
& $py $mg ui delete --uiid <uiid> --confirm
# 进阶：锚点/百分比 · 复制/删节点 · 工程开关 · 进模组包
& $py $mg ui anchor --uiid <uiid> --node <节点id> --relation-h 3 --relation-v 1 --size-relation 2 --pivot-x 0 --pivot-y 0 --w-per on
& $py $mg ui dup --uiid <uiid> --node <节点id> --to <新父id> --name copy1
& $py $mg ui del-node --uiid <uiid> --node <节点id> --confirm
& $py $mg ui opt --uiid <uiid> --open-show-mouse on --level 2
& $py $mg modpack create --name MyUiMod --prefab <uiid或工程名> --desc "带自定义 UI 的模组"
# 自定义 UI 贴图：本地 PNG → 地图图片资源（= 编辑器「上传图片→本地选图」同一条通道，无弹窗），可顺手设到节点并保存
& $py $mg ui img-import --png C:\work\icon.png --name my_icon --uiid <uiid> --node <texture节点id>
& $py $mg ui img-list

# 看 AI 干了什么
& $py $tools\actlog_report.py --open      # → modgen/logs/timeline.html（右上切 精简/标准/详细 + 只看失败）
& <PKG>\tools\actlog_viewer.cmd           # 悬浮窗（托盘图标；右键→设置 里调「日志详细度」「只看失败」）
```

更细的：读 `SKILL.md`（AI 入口）和 `references/NOTES.md`（全部逆向 + 实测记录）。

---

## 怎么把这个给 AI 用

**前提**：AI 得能执行命令（有 shell 的 agent，比如豆包、Claude Code、Cursor、Codex CLI、Cline…）。纯聊天框模型只能读文档、写代码，跑不了。
**通用做法**：把整包解压到任意目录，然后告诉 AI 两件事 —— 「工具包在 `<PKG>`」+「先读 `<PKG>\SKILL.md`」。

| 平台 | 放哪 / 怎么说 |
|---|---|
| **豆包** | 把 `SKILL.md + references + scripts` 拷进豆包 user skills 目录（如 `<skills 目录>\.user_skills\miniworld-ce\` 与 `<skills 目录>\.user_skills\mini-world-console\`，两份同内容；`<PKG>` 指回本包目录）。直接说：「帮我用 modgen 生成一个 XX 模组」即可触发 |
| **Claude Code** | 把包目录拷到 `~/.claude/skills/miniworld-ce/`（`SKILL.md` 在根），之后说「用 miniworld-ce 帮我…」；或者不入库，直接说「先读 `<PKG>\SKILL.md` 然后照做」 |
| **Codex / 其它 agent** | 包里带 `AGENTS.md`，工作目录设成 `<PKG>` 就会提示读 `SKILL.md` |
| **任何有 shell 的 AI** | 一句话模板：「你在 `<PKG>` 有迷你世界工具链。先读 `SKILL.md` 和 `references/NOTES.md`，然后照 SKILL 的命令帮我做：<你的需求>」 |

**给 AI 时的顺序建议**（省 token）：

1. 让 AI 读 `SKILL.md`（~6KB）
2. 干活时按需查 `references/*.md`（`NOTES.md` 只在遇到怪事时搜）
3. 开工前先跑 `mwrc\start.ps1` → `mw.ps1 ping` → `modgen.py state` 三连确认链路
4. **发布交给用户**：AI 只做到「成品 + 试玩验证 + 打包」，最后把成品位置（`.mod` 路径 / prefab uuid / UI 工程名 / 模组名）告诉你；正式发布由你自己在游戏里走「发布」UI + 审核（AI 不自动发布）

## 2026-12-27 更新（⑳：外部反馈 18 条 P0/P1/P2 全修 + vdesk 诊断）

- **vdesk 起不来诊断**：`vdesk.py status` 枚举 WTS 所有会话并标 `stale`（旧的 child_session_id 不作数）；`start` 失败立刻读 Security **4625** 给中文原因 + `launcher.log` 尾巴 + 自动清理残留（state/agent.json/host 进程/子会话）。实锤：若 console 用 **PIN** 登录，子会话 loopback 自动登录会 4625（`0xc000006a`）→ 注销后改用**密码**登录再 start。
- **会话保护**：没走 vdesk（游戏在 Console 会话 1）时，modgen/mwctl 会在 stderr 打「会话降级」警告，结果 JSON 带 `session`/`vdesk`/`session_warning`；`MWCE_REQUIRE_VDESK=1` 直接拒绝执行。
- **UI 界面脚本（ScriptDev 组件）**：`modgen ui-script get/save --uiid <UI工程uiid> [--script-id c...] [--file x.lua]`（等价 `ui ui-script …`）；`ui list` 增加 `script_components` / `ui_script_components`。
- **`Script:PushCustomEvent(...)` 静默陷阱**：`check` / `run` / `ui-script save` 加 Python 静态检查直接拦（error）；`references/lua-api.md` §2.1 给出 `live = self` + pcall helper 正确写法。
- **光标/窗口**：`mwctl cursor release`（按 ` 切光标态）、`mwctl click` 捕获态默认拒绝（`--ensure-cursor` / `--allow-captured`）、`mwctl fixwin`（恢复 1296×759）；`modgen run` 进试玩后自动 release 光标、进试玩前自动 fixwin。
- **试玩调试**：`run --open-ui <uiid>` / `--send-chat <text>` / `--recent-logs N` / `--no-release-cursor` / `--allow-static` / `--ignore-other-errors`；`ui test-open --uiid`。
- **日志**：`run` 改为拉全量日志后按组件 id/displayName 过滤（print 不用再带名字），新增 `all_errors` / `other_component_errors` / `recent_logs` / `total_log_entries`，nil 尾巴自动清；别的组件（含界面脚本）报错会进诊断 `other_component_error`。
- **UI 开关**：`ui opt` 返回 `before/after/changed/saved`；新增 `ui getopt --uiid`；注明「重进试玩或重新 OpenUIView 才生效」。
- **工具名事实**：组件代码读写是 `component_code`（`action: get|save`），没有 `get_component_code`；`read_debug_log` 没有按组件过滤参数（modgen 客户端做）。
- 详见 `SKILL.md` §2/§3/§E/§F 与 `references/NOTES.md` ⑳ 节。

## 已知限制 / 注意

- `modgen.py` 的默认世界 owid **不再写死**：读 `config.local.json` 的 `owid` 或环境变量 `MWCE_OWID`（见「配置」）→ 没配会报错给指引；单次可用 `--owid N` 覆盖
- `minidive` 路径同样走 `config.local.json` 的 `minidive_root` / 环境变量 `MINIDIVE_ROOT`（只有 `modgen world …` 需要）；`modgen/minidive_link.py`、`tools/minidive_*.py` 已统一走 `modgen/mwce_config.py`
- `third_party\mwrc-main\config.json` 与 `inject\mwrc_connect.json` 里的 token 是一对（127.0.0.1 本地回环用）；仓库里已替换成占位符 `CHANGE_ME_MWRC_TOKEN`，**用之前把两处改成同一个随机串**（并同步到 `%USERPROFILE%\mwrc_inject\mwrc_connect.json`；`inject\mwrc_connect.json` 里的 `script` 是占位路径 `%USERPROFILE%/mwrc_inject/inject.lua`，按你的注入目录改）
- 开发机的 `decrypted/`（183MB 反编译产物）与 `.venv`（83MB）**未进包**；要研究游戏源码自己解包（`tools\mw_pc_*.py`）
- 游玩/发布链：`modpack create` 只产 `.mod` 文件；**AI 不自动发布**——正式发布由用户在游戏里走「发布」UI + 审核（步骤见 `references/NOTES.md` ⑪）
- 操作日志悬浮窗需要 PowerShell + WinForms（Windows 自带），`actlog_viewer.ps1` 必须存为 UTF-8 BOM
---

## 开源协议

- 本项目（迷你造物引擎 MWCE）：MIT，见 `LICENSE`
- `third_party/mwrc-main`、`third_party/miniworld-mcp-main`（含 `third_party/mwrc-main/plugins/miniworld-mcp`）：版权归各自作者，按其目录内 `LICENSE` 执行
- 仓库地址：https://github.com/ROY66694/miniworld-ce
