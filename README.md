# 迷你造物引擎 MWCE（miniworld-ce）v1.14.2

> MiniWorld Creation Engine · GitHub: https://github.com/ROY66694/miniworld-ce · License: MIT

> [!WARNING]
> **免责声明**：本应用通过**进程注入**（向《迷你世界》游戏进程手动映射加载 mwrc 注入器并执行 Lua 脚本）实现功能，**可能触发游戏反作弊机制并导致封号等账号处罚**。**介意者勿用**；使用本工具即视为你已了解并自行承担全部风险，作者不对任何账号处罚或损失负责。

《迷你世界》PC 1.61（开发 3.0）的 **AI 模组生成工具链** —— 一句话 → Lua 脚本 / 贴图 / 自定义方块 prefab / 道具 prefab / 模组包（.mod）/ 触发器 / 自定义 UI 界面 / 蓝图建筑 / 世界方块写入 → 进游戏试玩 → 读日志断言 → 自修 → 打包成品（**正式发布由用户在游戏里手工完成**）。
2026-12-26 打包（2026-12-27 更新：⑳ 外部反馈 18 条修复 + vdesk 诊断 → ㉑ 安装向导 → ㉒ 主界面 1.0.1 → ㉓ 提示词先查 Skill 1.0.2 → ㉔ 1.1.0《冰封末日》反馈全修 → ㉕ 1.2.0 少看图：ocr-roi / snap / world aim 闭环 / click-block / 测试规范 → ㉖ 1.3.0 运行档案 runlog / 虚拟桌面监视窗（能看能点）/ vdesk 队列通道 / P0 修复 → ㉗ 1.4.0 测试模组 testmod + 聊天联动契约 + `modgen chat` + `run --log-tag` + UI 回调证实 + OCR 修复 → ㉘ 1.5.0 实际使用反馈修复：UI 顶栏脚本卡死红线、autoSizeType/短节点 ID、`run --fresh-ui`、`ensure-play`、click-block 遮挡与站位、日志等待、`ui inspect/style/raw-lua`、state 区分界面脚本 → ㉙ 1.6.0 反馈收尾：`modgen play` 组合冒烟、`ui add` 默认沿用模板 label autoSizeType、`img-import --node` 短 ID、`logs --follow` 真流式 NDJSON → ㉚ 1.7.0 第二轮反馈 10 项：连接失败结构化 JSON、world_list/大厅识别与 `mwctl enter-world` 冷启动一条龙、mwctl OCR 坐标修正、`play --script` 部署+冒烟、play.shot 结构化、logs 0 匹配 hint、`move-to` 落点字段拆分、`ui get --brief`、`start.ps1 -WaitForGame` → ㉛ 1.8.0 第三轮反馈：`world set` NameError 修复、自定义方块 prefab 映射与受控写入/还原、vdesk 左键防误挖/block_broken 检测、日志 200 条缓冲告警、`play` 字段语义与 `--fresh-ui` 别名、`testenv` 高空测试环境一条龙、`shot --tag`、`user_hint` 跨轮清理、文档对齐 → ㉜ 1.9.0 工作日 backlog：声明式测试工位 `modgen workbench`（`tools\env_presets\` 预设、一键 up/run/down、可选 `TEST_PARAMS` 条件降级）、`modgen testparams` + `modgen\test_params.lua`、`testmod.lua` 1.9.0（`block/place/fill/param`）、UGC 全量 API 扫描归档 `references\ugc_surface_20270101.*` + lua-api §9 → ㉝ 1.9.1 自查修复：`--test-param` 改走 `mwp` 到被测脚本、`test_params.lua` 事件取值兜底、`workbench down` 关预开 UI 且失败可重试、`sky` 复用高空平台、`size` 奇数校验 → ㉞ 1.9.2 真机实测修复：`workbench run` click_args 坐标字段崩溃、`test_params.lua` `TP:set` 返回契约、`click_block` 目标同层防遮挡、夜间先 `moblock` 后 `time/weather`、捕获态聊天释放/重试/右键补点 → ㉟ 1.10.0 测试环境主线起步：`mwce_testenv` 积木式环境、光照/基岩垫块/生物笼/预设 → ㊱ 1.11.0 测试环境动作层：`env new` 自动执行 `click`/`spawn_egg`、`env act` 重跑、`spawn_egg` 生物检测与自动清理 → ㊲ 1.11.1 测试环境生物生命周期：`env use` 重建缺失生物、`env end/delete` 清扫外包盒未登记生物、`confine` 顶玻璃与生成中心修复 → ㊳ 1.12.0 测试环境动作层扩展：`actions[]` 多步流水线、`ui_click`/`use_item`/`wait`/`expect_log`/`shot`、失败即停与诊断 → ㊴ 1.13.0 测试环境内置预设：`empty_room`/`click_block`/`mob_cage`/`action_pipeline` 随包分发、同名用户预设优先、内置不可删 + 边界矩阵真机验收 → ㊵ 1.14.0 UI 界面脚本数据绑定：`ui-script create/bind` 官方数据路径新建/绑定 ScriptDev、`ui list`/`ui-script` 按实际绑定匹配、`ui_click` 回调端到端真机验收 + 安装包重建 → ㊶ 1.14.1 `use_item` 结果校验：物品消耗数量 + 环境外包盒新生成生物差集、`verify` 开关、AddItem 静默失败兜底与失败诊断 + 安装包重建 → ㊷ 1.14.2 `ui_click` 受保护节点 `confirm` 门禁修复 + 安装包重建；暂停「启动游戏→进入世界」链路开发）。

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
| `modgen/` | `modgen.py` 主 CLI · `actlog.py` 操作日志 · `teximport.py` 贴图导入 · `minidive_link.py` 世界数据通道 · **`testmod.lua`（1.14.2 测试模组：聊天指令收/回执 + 点击/UI 事件回执 + 造平台/时间/天气/锁刷怪 + block/place/fill/param 调试控制台）** · `test_params.lua`（1.14.2 `TEST_PARAMS` 条件降级标准助手） · 模板 `hello_template.lua` · `specs/` `logs/` |
| `tools/` | `lua.py`（exec_lua global）· **`lua_ugc.py`（exec_lua ugc 沙箱：Player/Actor/CustomUI/Backpack）** · **`chat_contract.py`（1.4.0 聊天数字编码/解码 + `[MWTEST]` 日志解析）** · `fgs.py`（fgui 界面查）· `fgclick.py`（按路径点）· `mwcall.py`（任意 MCP 工具）· `minidive_*.py` · `actlog_report.py` / `actlog_viewer.ps1/.cmd`（看板）· `mw_*` 解密/反编译研究脚本 · **`vdesk/`（虚拟桌面：child session 开关 + 子会话内 agent，点击不抢用户焦点）** · **`env_presets.py` + `env_presets/*.json`（1.9.0 声明式测试工位预设 `click_block` / `empty_sky`）** · `child_session/`（子会话 RDP 宿主源码） |
| `mwrc/` | `start.ps1` 一键起服务+注入 · `mw.py`/`mw.ps1` 调试 CLI · `README.md` |
| `inject/` | 注入所需 4 个文件副本（`InjectorAPC.exe` `MwrcLoader_mm.dll` `inject.lua` `mwrc_connect.json`） |
| `scripts/` | 旧通道：`mwctl.py` `ocr.ps1` `ocr_winrt.cs`（PS7/IFEO 重定向时的 WinRT OCR 回退助手） `probe_direct.py` `probe_world.py` `examples/` |
| `references/` | 文档：`NOTES.md`（实测全记录）+ 专题（lua-api / ui-tree / save-generation / pitfalls / mwctl-readme …）+ **`ugc_surface_20270101.txt/.json`（1.9.0 UGC 全量 API 只读扫描归档）** |
| `third_party/` | `mwrc-main/`（mwrc 服务端源码）· `miniworld-mcp-main/`（MCP 插件源码）——**不含 `.venv`** |

## 环境要求

- Windows 10/11
- 《迷你世界》PC 版 1.61（`minigameapp.exe`；装在一个能进「开发 3.0」编辑器模式的世界里）
- Python 3.11 ~ 3.13（建 venv 用）
- 可选：`minidive3.0mcp`（只有 `modgen.py world …` 子命令需要；路径在 `config.local.json` 的 `minidive_root` 或环境变量 `MINIDIVE_ROOT` 里配，见下方「配置」）

## 一键安装（Windows 安装包 `MWCE-Setup-1.14.2.exe`）

装好环境最省事的方式：拿 `MWCE-Setup-1.14.2.exe`（发行版或仓库 `dist\`；自己从源码打见文末「构建安装包」），双击按向导走。

1. **安装目录**：默认 `%LOCALAPPDATA%\Programs\MWCE`（per-user 可写 —— modgen 运行时要在这里写 `config.local.json`、`modgen\logs\`）。需要管理员权限（写 SYSTEM 计划任务、装 Python、改空密码策略要用）。
2. **迷你世界目录**：向导自动探测（运行中的游戏进程 / 卸载注册表）并预填，可改、可留空（之后在 `config.local.json` 的 `"game_dir"` 改）。
3. **世界 ID（owid）**：向导会列出 `%APPDATA%\miniworddata*\data\w<数字>` 里检测到的存档目录供参考；可留空。
4. **Python 环境**（三选一）：① 用本机已有 Python 3.11~3.13（没找到就自动装 3.13）② 安装程序直接自动装 Python 3.13（winget → 官方安装包静默 `InstallAllUsers=1`）③ 跳过（自己按下面「在新机器上安装（恢复 venv）」手动建）。选好会自动建 `third_party\mwrc-main\.venv` 并 `pip install -e mwrc-main -e miniworld-mcp-main pillow`。
5. **Windows 账户密码（可选）**：只用于「虚拟桌面」子会话自动登录。本地 `LogonUserW` 校验一次，然后用 **Windows DPAPI（当前用户）** 加密写入 `config.local.json` 的 `vdesk_password_dpapi` —— 只在本机、只有当前 Windows 用户能解密，**不联网、不上传**。不想填可留空，之后 `tools\vdesk\vdesk.py set-password` 随时补。
6. **任务页**：
   - `vdesk`（默认勾）：模组开发走虚拟桌面（`config.local.json` 的 `"vdesk": true`，后台子会话注入，不抢主桌面鼠标键盘焦点）
   - `showlog`（默认勾）：modgen 运行时自动弹出「AI 操作日志」置顶悬浮窗（`"show_actlog": true`）
   - `blankpwd`（默认不勾，**仅无密码电脑**）：允许空密码账户用于虚拟桌面自动登录 —— 把 `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\LimitBlankPasswordUse` 设为 `0`（实验性、有安全风险、需要管理员；卸载不会自动改回）
   - 桌面快捷方式「MWCE」（打开主界面）/ 开机自启日志窗
7. 安装末尾自动运行 `installer\install_config.ps1`：写 `config.local.json` → 随机生成 mwrc token（替换占位符 `CHANGE_ME_MWRC_TOKEN`）并同步 `inject\mwrc_connect.json` 与 `%USERPROFILE%\mwrc_inject\mwrc_connect.json` → 把 `InjectorAPC.exe / MwrcLoader_mm.dll / inject.lua / mwrc_connect.json` 放进 `%USERPROFILE%\mwrc_inject` → 建 venv 装依赖并验证 → 结果写到 `<安装目录>\install_result.txt` 并弹窗摘要（有 `[WARN]` 也不影响已完成的项，可按提示补）。

静默安装（脚本 / 批量）：`MWCE-Setup-1.14.2.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="<目录>" /TASKS="vdesk,showlog"`。

### 卸载

控制面板 → 应用 → MWCE → 卸载，或开始菜单「卸载 MWCE」。卸载前会弹窗，**逐项勾选要删的数据**（默认全勾 = 全删；**取消勾选 = 保留**）：

| 勾选项 | 删什么 |
|---|---|
| ① 配置与日志 | `config.local.json`、`install_result.txt`、`install.log`、`modgen\logs\`（AI 操作日志 / 时间线 / 悬浮窗设置） |
| ② 注入文件 / 临时文件 / 计划任务 | `%USERPROFILE%\mwrc_inject` 里由 MWCE 写入的 4 个文件（`InjectorAPC.exe / MwrcLoader_mm.dll / inject.lua / mwrc_connect.json`；目录空了才删目录，**里面其它文件不动**）、`%TEMP%\mwce_vdesk`、`%TEMP%\g25_host.log` 等、计划任务 `mwce_vdesk_launch` |
| ③ 豆包 Skill 目录 | `.user_skills\miniworld-ce` 与 `.user_skills\mini-world-console`（以及 `.skills\` 下的同名目录） |
| ④ 快捷方式 / 开机自启 | 桌面 / 启动文件夹 / 开始菜单里的 `MWCE*.lnk`、`AI 操作日志*.lnk` |

- 安装目录本身（程序本体 + `.venv` + `__pycache__` + `installer\uninstall_cleanup.ps1`）总是删；**只要有任一项被保留，就不再整棵删安装目录**（被保留的 ① 数据留在原安装目录里）。点「取消卸载」直接中止。
- 静默卸载（`unins000.exe /VERYSILENT`）不弹窗，按「4 项全勾（全删）」处理。
- 卸载不会自动改回 `LimitBlankPasswordUse`，也不会删你的 `decrypted\` 之类自建目录。

### Windows 密码与虚拟桌面（vdesk）

- **为什么要密码**：`tools/vdesk/vdesk.py` 靠 RDP ActiveX `ConnectToChildSession` 起子会话，Windows 官方机制拿当前 console 登录凭据做回环登录；主桌面用 **PIN / Windows Hello** 登录时密码没缓存 → 子会话登录 4625（`0xc000006a`），vdesk 起不来。
- **怎么存**：密码用 **DPAPI `CurrentUser`** 加密存 `config.local.json` 的 `vdesk_password_dpapi`；起子会话时经 `IMsTscNonScriptable::put_ClearTextPassword` 显式传给子会话（`tools/child_session/child_session_host.cs`）。只在本机，不上传，别的 Windows 用户 / 别的电脑解不开。
- **优先级**：环境变量 `MWCE_VDESK_PASSWORD`（临时测试用）> `vdesk_password_dpapi`（DPAPI 解密）> `vdesk_blank_password`（空密码模式）。`vdesk.py status` 会显示当前用的是哪种。
- **本来就是空密码的电脑**：Windows 默认策略 `LimitBlankPasswordUse=1` 会拒绝空密码回环登录（2027-01-01 真机实测：把 `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\LimitBlankPasswordUse` 置 `0` + `vdesk_blank_password=true` 后 `vdesk.py start/restart` 可正常自动登录子会话；仍标实验性）。可以在安装向导任务页勾 `blankpwd`（把 `LimitBlankPasswordUse=0`，需管理员、有安全风险），或者给 Windows 账户设个密码再 `vdesk.py set-password`（推荐）。若实在不想设密码且 vdesk 起不来，`vdesk` 失败时诊断会给出 4625 中文原因，此时可把 `config.local.json` 的 `"vdesk"` 改 `false` 退回主桌面直连（会抢焦点，不推荐）。
- **常用命令**：

```powershell
$py = '<PKG>\third_party\mwrc-main\.venv\Scripts\python.exe'
& $py <PKG>\tools\vdesk\vdesk.py status               # 看会话 / 凭据来源（DPAPI 已保存 / 空密码 / 未保存）
& $py <PKG>\tools\vdesk\vdesk.py set-password         # 交互输入（不回显）→ LogonUserW 校验 → DPAPI 加密保存
& $py <PKG>\tools\vdesk\vdesk.py set-password --stdin # 从管道读一行密码（脚本用）
& $py <PKG>\tools\vdesk\vdesk.py set-password --clear # 清掉保存的密码
```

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
  "minidive_py": "",                // 可选：minidive 的 python；留空用 <minidive_root>\.venv\Scripts\python.exe
  "vdesk": true,                    // 是否必须走虚拟桌面（不抢主桌面焦点）；等价于 MWCE_REQUIRE_VDESK=1（环境变量优先）
  "show_actlog": true,              // modgen 运行时是否自动拉起「AI 操作日志」置顶悬浮窗；等价于 MWCE_SHOW_ACTLOG=1
  "vdesk_user": "",                 // 保存虚拟桌面密码时记下的 Windows 账户（DOMAIN\\User）
  "vdesk_password_dpapi": "",       // 由 vdesk.py set-password / 安装向导写入：Windows DPAPI（当前用户）加密后的密码（base64），不联网不上传
  "vdesk_blank_password": false     // true = 空密码电脑模式（起子会话时不传密码）
}
```

| 值 | 环境变量 | 字段 | 谁在用 |
|---|---|---|---|
| 世界 owid | `MWCE_OWID` | `owid` | `modgen.py run / closed-loop / heal / texture / prefab / modpack create` |
| 启动器目录 | `MWCE_GAME_DIR` | `game_dir` | `scripts\mwctl.py launch`、vdesk 起游戏示例 |
| minidive 根目录 | `MINIDIVE_ROOT` | `minidive_root` | `modgen.py world …`、`tools\minidive_*.py` |
| minidive 的 python | `MINIDIVE_PY` | `minidive_py` | 同上（缺省用 minidive 自带的 `.venv`） |
| 必须走虚拟桌面 | `MWCE_REQUIRE_VDESK` | `vdesk` | `modgen.py` / `scripts\mwctl.py` 的会话守卫 |
| 自动拉起置顶日志窗 | `MWCE_SHOW_ACTLOG` | `show_actlog` | `modgen.py`（`_ensure_actlog_viewer`，用互斥体 `Local\Doubao_ActLogViewer` 判单实例） |
| 虚拟桌面密码（临时） | `MWCE_VDESK_PASSWORD` | ——（不要写进文件） | `tools\vdesk\vdesk.py`：优先级 环境变量 > DPAPI 字段 > 空密码模式 |

> 注入目录不属于配置项：`mwrc\start.ps1 -InjectDir <目录>`，默认 `%USERPROFILE%\mwrc_inject`。
> 安装向导（见上）会自动生成并写好上面大部分字段，一般不用手改。

## 在新机器上安装（恢复 venv，手动版）

> 一般直接用上面的 `MWCE-Setup-1.0.0.exe` 安装向导即可，下面是手动等价步骤（或者安装时选了「跳过 Python」后补做）。

```powershell
cd <PKG>\third_party\mwrc-main
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
.venv\Scripts\python.exe -m pip install -e ..\miniworld-mcp-main
.venv\Scripts\python.exe -m pip install pillow
# 验证（miniworld-mcp 是 mwrc 的 Lua 插件包，Python 里没有叫 miniworld_mcp 的模块，要按发行版名查）
.venv\Scripts\python.exe -c "import mwrc, mcp, PIL, importlib.metadata as m; print('ok', m.version('miniworld-mcp'), m.version('mwrc-console'))"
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

# 1.4.0：测试模组（聊天指令通道）——部署 testmod.lua 后发一条 mw 指令并等回复
& $py $mg run --script <PKG>\modgen\testmod.lua --name mwtest --keep-playing --log-tag MWTEST
& $py $mg chat ping                # → mw <seq> ping，返回 pos/hours/daytime/weather 等
& $py $mg chat sky 5 150           # 造高空平台并传送（数字自动 alpha 编码）
& $py $mg chat time 23             # 改时间；moblock on/off 锁/恢复刷怪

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

## 主界面（`tools\mwce_home.ps1`）

装好之后，**桌面「MWCE」快捷方式 / 开始菜单「打开 MWCE 主界面」**打开的就是它（PowerShell + WinForms，无额外依赖）：

- 选 AI（豆包 / Claude Code / Codex（ChatGPT）/ Cursor / Trae / 通用模板）→ 中间只读文本框给出对应的**「接入提示词」**——它只是 AI 的**开机引导**（告诉 AI 本机有 MWCE、文档在哪、怎么起步），不含具体需求 → 点「复制提示词」→ 去 AI 聊天窗口 Ctrl+V 粘贴发送，然后自己跟 AI 说要做什么。
- 豆包那条提示词**不含“已装好技能”的写死断言**（1.0.2 起）：要求豆包先检查 `%LOCALAPPDATA%\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\miniworld-ce\SKILL.md`（以及同样内容的 `mini-world-console` 目录）在不在；没装或目录不全就把安装目录里的 `SKILL.md`、`references\`、`scripts\` 复制过去各放一份，装好不动。
- 底部入口：**AI 操作日志悬浮窗** / **使用说明（README）** / **打开安装目录** / **检查环境**（config、game_dir、owid、venv 依赖、mwrc 端口、注入目录）/ **编辑配置**（notepad 打开 `config.local.json`）。
- 自测：`powershell -NoProfile -ExecutionPolicy Bypass -File tools\mwce_home.ps1 -PrintPrompts` 打印所有提示词后退出。
- 1.0.1 起桌面快捷方式只有「MWCE」（开主界面）；原 1.0.0 的「MWCE 操作日志」桌面快捷方式在升级安装时会被删掉（开机自启日志窗那个不受影响）。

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

## 2026-12-27 更新（㉑：Windows 安装/卸载向导 + vdesk 显式密码/DPAPI + 新配置字段）

- **安装包**：`installer\mwce.iss` + `installer\build.ps1` → `dist\MWCE-Setup-1.0.0.exe`（Inno Setup 6；中文向导；装到 `%LOCALAPPDATA%\Programs\MWCE`；开始菜单 / 控制面板卸载 / 桌面日志快捷方式 / 可选开机自启）。向导页：安装目录 → 迷你世界目录（自动探测预填）→ owid（列出 `miniworddata*\data\w*` 存档）→ Python 三选一（本机已有 / 自动装 3.13 / 跳过）→ Windows 密码（可选，DPAPI 加密）→ 任务页（vdesk / showlog / blankpwd / 快捷方式）。
- **安装后配置** `installer\install_config.ps1`：写 `config.local.json`（`game_dir` / `owid` / `vdesk` / `show_actlog` / `vdesk_user` / `vdesk_password_dpapi` / `vdesk_blank_password`）；随机生成 mwrc token 并同步到 `third_party\mwrc-main\config.json`、`inject\mwrc_connect.json`、`%USERPROFILE%\mwrc_inject\mwrc_connect.json`；把 `inject\` 4 个文件拷进 `%USERPROFILE%\mwrc_inject`；建 venv + `pip install -e`（mwrc-main、miniworld-mcp-main、pillow）并用 `importlib.metadata` 验证；结果写 `<AppDir>\install_result.txt`。
- **卸载** `installer\uninstall_cleanup.ps1`：WinForms 勾选窗 4 项（① 配置与日志 ② 注入文件/临时/计划任务 ③ 豆包 Skill 目录 ④ 快捷方式/开机自启），全勾=全删（含整棵安装目录 + venv），有保留则不删安装目录；② 只删 MWCE 写入的 4 个文件，`%USERPROFILE%\mwrc_inject` 里其它文件不动；静默卸载（`/VERYSILENT`）按全勾处理。
- **vdesk 密码链路**：`child_session_host.cs` 新增 `IMsTscNonScriptable` ComImport 接口（`put_ClearTextPassword`，明文密码属性不在 IDispatch 上，`InvokeMember` 会 `DISP_E_UNKNOWNNAME`），从 `MWCE_VDESK_USER` / `MWCE_VDESK_PASSWORD` 读凭据并设 `UserName`/`Domain`；`vdesk.py` 新增 DPAPI（`CryptProtectData/CryptUnprotectData`，CurrentUser）与 `set-password [--stdin] [--force] [--clear]`，凭据优先级 环境变量 > DPAPI 字段 > `vdesk_blank_password`，`status` 显示凭据来源。
- **新配置字段**：`vdesk`（必须走虚拟桌面，等价 `MWCE_REQUIRE_VDESK=1`）、`show_actlog`（modgen 自动拉起置顶日志窗；`modgen.py` 的 `_ensure_actlog_viewer` 用互斥体 `Local\Doubao_ActLogViewer` 判单实例）—— `mwce_config.require_vdesk()/show_actlog()`，环境变量优先于 config。
- 实测：安装包静默装到临时目录 exit 0（venv 复用二次安装 18.5 s）→ `install_result.txt` 全 OK；静默卸载 exit 0，安装目录 / 注入 4 文件 / Skill 目录 / `%TEMP%\mwce_vdesk` 全清；DPAPI 注入后 `vdesk.py start` 无环境变量 `vdesk ready`（`put_ClearTextPassword hr=0`）。
- 详见 `references/NOTES.md` ㉑ 节。

## 2026-12-27 更新（㉒：主界面 `tools\mwce_home.ps1` + 安装包 1.0.1）

- **主界面**：新增 `tools\mwce_home.ps1`（WinForms）：选 AI → 生成「接入提示词」→ 一键复制（复制成功按钮变「已复制 ✓」）；底部：AI 操作日志悬浮窗 / 使用说明 / 打开安装目录 / 检查环境 / 编辑配置。
- **安装器 1.0.1**：桌面快捷方式改为「MWCE」（打开主界面，`{autodesktop}\MWCE.lnk`）；开始菜单新增「打开 MWCE 主界面」；升级安装时自动删除 1.0.0 留下的 `MWCE 操作日志.lnk`。
- **修 bug**：① `detect_gamedir.ps1` 现在也认卸载注册表项的 `DisplayIcon` / `UninstallString`（之前只认 `InstallLocation`，很多国产游戏那项是空的 → 探测为空）；② 迷你世界目录页由 `TInputDirWizardPage` 换成 `TInputQueryWizardPage`，真正可以留空（之前空值会被 Inno 内置校验拦住，和「可留空」文案矛盾），并自动去掉粘贴路径两侧的引号；③ `[Tasks]` 的 vdesk / showlog / desktopicon 去掉 `checkedonce`（Inno 的 `checkedonce` 是「只有首次安装才默认勾」，升级安装时会变成全不勾 → vdesk/showlog 被悄悄关掉、桌面快捷方式不建），并加 `UsePreviousTasks=no`（Inno 默认会记住上次的任务勾选并沿用，一旦某次全不勾，后面就一直不勾），现在每次安装/升级都默认勾选。

## 2026-12-27 更新（㉓：1.0.2 — 豆包提示词改为“先查技能装没装，没装就自己装”）

- `tools\mwce_home.ps1` 里豆包那条 Hint 原来写死“这台电脑上的豆包已装好 mini-world-console / miniworld-ce 技能，可直接调用”——换台没装技能的电脑就是假话。现在改成让 AI 自己核实：看 `%LOCALAPPDATA%\Doubao\User Data\Default\.doubao\agent_mode\workspace\.user_skills\miniworld-ce\SKILL.md` 和 `mini-world-console` 目录在不在；没有或不全就把安装目录里的 `SKILL.md`、`references\`、`scripts\` 复制过去，两个目录各一份；已装好不用动。
- 其它 AI（Claude Code / Codex / Cursor / Trae / 通用）的提示词不变；`installer\build.ps1` 默认版本、`installer\mwce.iss` 默认版本升到 1.0.2。

## 2026-12-27 更新（㉔：1.1.0 — 《冰封末日》MWCE 工具反馈全修：P0×3 / P1×6 / P2×5）

反馈原文：`冰封末日/docs/MWCE工具反馈_2026-12-27.md`。逐条：

**P0（阻塞级）**
1. **会话语义颠倒（P0-1）**：以前 `modgen state` 的 `vdesk` 只看「当前进程在不在子会话」，从主桌面调用（游戏其实在 vdesk 子会话）会误报 `vdesk=false, downgraded=true` 并弹「会话降级」警告。现在 `vdesk` = **游戏是否在子会话**（`in_vdesk_session or game_in_vdesk`），只有游戏也不在子会话才 `downgraded`；新增 `caller_session`；`mwctl.py` 的 `session_status()` 同步（新增 `game_in_vdesk`）。
2. **mwrc 端口占用没校验（P0-2）**：`mwrc\start.ps1` 现在查 11460 的占用者（pid / 进程名 / 完整路径 / 命令行）并比对是否本安装目录：不是本目录的旧 mwrc → 打印占用者后**默认结束它**再用本目录的重启（`-KeepForeign` 只提示不杀）；是本目录的就直接复用。根除了「旧版 mwrc 占着 11460 → 注入后游戏闪退」。
3. **vdesk 环境变量透传（P0-3）**：`vdesk.py run` / `vdesk.py mwctl` 生成的 `.cmd` 现在显式 `set` 调用方的 `MINIDIVE_ROOT` / `MINIDIVE_PY` / `MWCE_*` / `MODGEN_OP`（不含 `MWCE_VDESK_PASSWORD`）——计划任务投递不继承父环境块，以前子会话里 `modgen world` 会丢 `MINIDIVE_ROOT`。

**P1**
4. **操作日志悬浮窗不弹在子会话 + 去掉 cmd 黑框（P1-1）**：`modgen.py` `_ensure_actlog_viewer` 在 `MWCE_VDESK_INNER=1` 或已在 vdesk 会话时跳过，`world …` 转发进子会话前先由主桌面进程拉起；`vdesk_launcher.cs` 的 `CreateProcessAsUser` 加 `CREATE_NO_WINDOW` + `STARTF_USESHOWWINDOW/SW_HIDE`。
5. **`mwctl logs` 语义分裂 + OCR `MemoryError`（P1-2）**：`mwctl logs` 改为真正的调试日志（转发 `modgen logs`：`--grep/--component/--level/--tail/--clear`）；旧 OCR 读屏版**改名 `ocr-logs`**（短语 `读日志`/`等日志` 仍走 OCR）。OCR 缩放加 `_safe_resize`（面积 ≤16MP、边长 ≤8192，失败逐级降倍），不再 `MemoryError`。
6. **`modgen logs` 新子命令 + 时间排序（P1-3/4）**：`modgen logs [--grep S] [--component X] [--level error] [--tail 50] [--clear]` 直接走 MCP `read_debug_log`，客户端按消息里的 `[(HH:MM:SS.mmm)]` 做时间排序（`flatten_log` 增加 `ts`/`group_timestamp` 并稳定排序），`--tail` 默认 50、`0`=全部；`--level` 打 `error` 看到 warn/error，`--grep` 同时匹配 message 与 param（触发器模板值在 param 里）。
7. **`mwctl --help` 被 vdesk 转发吞掉 / `click --interact` / 按键别名（P1-5）**：`-h/--help` 现在永远本地打印；`mwctl click --interact` = `--right --allow-captured`（捕获态右键交互）；`key` 认 `` ` `` / `backquote` / `backtick` / `grave` / `tilde` / `0xC0` / `192` 及 `- = , . / ; ' [ ] \` 等符号键（`vdesk.py` 的 `_vk` 也认十进制）；捕获态拒绝文案更新。
8. **`modgen world aim X Y Z`（P1-6，新增）**：按玩家当前坐标算目标 yaw/pitch → 转成 `mwctl relmove` 的鼠标像素移动（参数 `--eye 1.62 --cur-yaw 0 --cur-pitch 0 --deg-per-px 0.15 --steps 8 --dry-run`），输出 `target_yaw/target_pitch/delta_*/relmove/applied`。

**P2**
9. **`modgen run --keep-pos`**：试玩前记下玩家坐标（minidive `player_pos`），进试玩后 `exec_lua(mode=ugc)` 调 `Actor:SetPosition(u,x,y,z)` 放回原位；新增 `_read_player_pos_md()` / `_set_ugc_player_pos()`。
10. **`tools\lua_ugc.py`（新增）**：`exec_lua(mode=ugc)` 的封装（`-e/-e code/--name/--out`）——`Player/Actor/CustomUI/Backpack` 只在 ugc 沙箱里，`lua.py` 的 global 层碰不到（`World:GetAllPlayers` 就是 nil）。
11. **`references\lua-api.md` §8 真机补测**：`Player:GetHostUin()` ✅、`Actor:GetPosition(u)` ✅ 返回 3 个数字多返回值（不是表）、`Actor:SetPosition(u,x,y,z)` ✅、`Backpack:AddItem(u,item,num)` ✅、`Actor:GetRotation` ❌ 不存在、`World:GetAllPlayers`（global）❌ nil。
12. **`modgen world box` 自动分块**：超过单次上限不再直接报错，按 `--max`（chunk 至少 512）自动分块读并合并直方图；`--chunk-limit`（默认 65536）总块数超了才报错并给缩放提示；输出带 `chunks`。
13. **`modgen state` 玩家坐标**：新增 `--owid`（默认 config/DEFAULT_OWID，`0` 表示不带）；玩家坐标只在 `--with-world` 或「当前会话就是游戏会话」时查（`_world_brief()`：minidive player_pos/status/world_info，8s 超时），否则 `player=None` + `player_note`，不会跨会话白等 8 秒超时；失败给 `player_error`。
14. 文档：`SKILL.md`（E 节 mwctl 命令块 + 两套 `click` 坐标对照表 + start.ps1 端口占用说明 + vdesk 环境透传/无黑框说明 + `lua_ugc.py`）、`references\mwctl-readme.md` v1.1 节、`references\lua-api.md` §8、`references\NOTES.md` ㉔ 节；`installer\build.ps1` / `installer\mwce.iss` 默认版本升到 **1.1.0**。

## 2026-12-27 更新（㉕：1.2.0 — 「少看图」：ocr-roi / snap + world aim 重写 + world click-block + 测试规范）

起因：《冰封末日》开发 AI 复盘——几十次截图裁剪放大识图，真正必须看图的只有「UI 长什么样、Toast 写了什么、是否被遮挡」。三项全做：

1. **`mwctl.py ocr-roi X1 Y1 X2 Y2 [--expect S ...] [--grep S] [--timeout 8] [--poll 0.4] [--up 2] [--json] [--save F]`**：只对固定 ROI（设计坐标 1296×759，按窗口缩放 k 自动换算）做 OCR + 关键词断言；`--expect` 可多次=AND、轮询到超时；`--json` 单行 JSON；退出码 0=ok / 1=没等到；`--save` 留 ROI 裁剪证据图。
2. **`mwctl.py snap 标签 [--roi X1 Y1 X2 Y2] [--dir D] [--json]`**：回归截图 → `<PKG>\modgen\logs\snaps\<时间>_<标签>.png`（关键节点各截一张，不当每步判定）。
3. **`modgen world aim X Y Z` 重写（UGC 实况闭环）**：真机探明 `Actor:GetFaceYaw/GetFacePitch`（度；yaw=-180→+Z、-90→+X；pitch 正=低头）、`Player:GetRayOriginPos`、`Player:GetAimPos`（准星命中的方块坐标，仅试玩态）、`Block:GetBlockID` 可用；`Actor:SetFaceYaw/Pitch`、`RotateCamera`、`World:GetRayBlock` 等不可用。新 aim 每轮：读实况 → 算目标角 → `mwctl relmove --steps 8` → 读回用实测 Δ角/px 更新增益（灵敏度随鼠标加速 0.16–0.36°/px 漂移）→ 直到 `Player:GetAimPos == 目标方块`。旧 `--eye/--cur-yaw/--cur-pitch` 仍接受但忽略；新增 `--rounds/--max-step/--settle`。
4. **`modgen world click-block X Y Z [--button left|right] [--rounds 8] [--steps 8] [--max-step 160] [--wait 0.8] [--expect-log S ...] [--no-aim] [--dry-run]`（新增）**：先 world aim → 对屏幕中心（设计坐标 648,391）`click --allow-captured` 真点一下（左键=PlayerClickBlock，右键=使用/交互）→ 读回状态 `after`；`--expect-log` 点前先清 `read_debug_log` 缓存、点后断言（可多次=AND）→ `matched_logs / missing_logs / logs_tail`。
5. **测试规范写入 `SKILL.md §G`**：① 关键分支自己 `print` → `modgen logs --grep` / `world click-block --expect-log` / `lua_ugc.py` 查状态（首选）；② 需要看 UI 用 `ocr-roi` 断言 + 关键节点 `snap`；③ 瞄准/点击走坐标不靠识图；④ 验收口径 0～2 张回归截图 + 全程日志断言。`references\mwctl-readme.md` 加「v1.2 变更」节，`references\lua-api.md` 新增 §8.1 相机/射线/准星 API 实测表，`references\NOTES.md` 新增 ㉕ 节。
6. **真机验证（冰封末日世界试玩态）**：`world aim -687 64 664` 命中；`world click-block -687 64 664 --expect-log 点击机器` → ok=true、matched `[冰封] 点击机器 kind=convert OpenUIView=true`；`relmove(240,40)` 转偏后 aim 2 轮收敛（增益 0.3577 → 命中）。
7. 版本：`installer\build.ps1` 默认 `-Version 1.2.0`、`installer\mwce.iss` 默认 `1.2.0`；生成 `dist\MWCE-Setup-1.3.0.exe`。

## 2027-01-01 更新（㉖：1.3.0 — 运行档案 runlog + 虚拟桌面监视窗 + vdesk 队列通道 + P0 修复）

> 说明：1.3.0 先在云主机（Linux，无游戏）上完成编码 + Linux 可跑单测；**2027-01-01 已在本机 Windows 真机按 `references\NOTES.md` ㉖⑦ 清单 1–7 逐项验收，全部通过**，真机发现并修掉 8 处问题（Windows 文件句柄、队列 resp 残留、接管联锁回声误拦、agent 断连不立刻判卡等，明细见 NOTES ㉖⑧）。`tests\test_runlog.py` 9 项全过（Linux + Windows）。

1. **运行档案 `tools\runlog.py`**（纯标准库，Windows/Linux 都能跑）：一次 `vdesk.py start` → 一轮 `%LOCALAPPDATA%\MWCE\logs\rounds\<round_id>\`，含 `round.json` / `events.jsonl` / `run.log` / `timeline.html` / `shots\`；根目录 `index.tsv`、`current.txt`（长期保留不自动清理；`MWCE_RUNLOG_ROOT` 可改根，`MWCE_ROUND_ID` 可强制指定轮次）。CLI：`status [--json]` / `tail [-n 20]` / `render` / `new-round` / `emit` / `set-phase` / `heartbeat` / `close-round` / `hint "…"`。
2. **自动埋点**：`vdesk.py`（start/stop/restart/send/失败清理）、`mwctl.py` 每条子命令（耗时/退出码/参数摘要，经 `main()` 包装器）、`modgen` actlog 双写（`src=ai`）、`mwrc\start.ps1`（服务/注入退出码/loader log/bridge 结果）。**卡点判定**：最后一条**非心跳**事件 >30s = warn、>60s = stuck（心跳只证明监视窗/agent 活着，不掩盖卡点）。
3. **vdesk P0 修复**：`send()` 前校验子会话 WTS 是 Active（Disconnected 直接中文报错）；`start` 自动识别/清理 stale（host 已死、别人的 Disconnected/Idle 会话自动清理后重建；别人的 Active 拒绝并提示 `kill-session`），失败给中文诊断+清理，就绪后再核 WTS；`status` 标 stale；`stop/kill-session` 轮询等注销完成；新增 `restart`；`shot` 检查截图确实是本次新帧；`mwctl launch` 等 WinPlayer 窗口就绪（`--timeout`/`--no-wait`，超时打印进程并清残留 `MicroMiniNew.exe`）；`mwctl info` MemoryError 友好化、主菜单/大厅不再误报 debug、并显示 `user_hint` 与运行档案判定。
4. **虚拟桌面监视窗 `tools\vdesk_viewer.ps1`**（session 1 WinForms；`vdesk.py start` 成功自动拉起，`vdesk.py viewer` 手动开；配置 `vdesk_viewer` 默认开，`MWCE_VDESK_VIEWER=0` 关；单实例互斥）：
   - **能看**：`vdesk_agent.cs` 每 ~0.8s 抓子会话画面 `live.jpg`（宽 960，`live.on` 开关，25s 没人刷新自动停采）+ 状态条（轮次/阶段/会话/agent/bridge/心跳/最后事件/卡点）+ 最近事件列表；
   - **能点**：点「进入接管模式」（整条变红）→ 画面上的点击/拖动/滚轮/按键经 `req\<id>.txt → resp\<id>.txt` 队列发给子会话 agent（与 `vdesk.py send()` 同一队列，先到先做）；默认只读；AI 正在操作（`live.json` `busy`/`last_op<1.5s`）时拦截并提示；失焦 / Esc / 10 分钟无操作自动退出；退出时自动松开按住的键；
   - **已手动处理**：文本框内容写 `user_hint`（events `src=user cat=hint` + `%TEMP%\mwce_vdesk\user_hint.txt`）→ AI 跑 `runlog.py status` 或 `mwctl info` 能看到；「打开本轮回放」打开 `timeline.html`；每 5s 写 `heartbeat`。
   - `tools\mwce_home.ps1` 底部新增入口按钮「虚拟桌面监视窗」（原 5 个按钮宽度略收窄以排下）。
5. **vdesk agent 升级（`tools\vdesk\vdesk_agent.cs`）**：请求队列 `req/resp`（`agent.json` 写 `proto:2`；老 `vdesk.py` 仍可走旧 `cmd.txt/res.txt`）+ 实时预览线程（`live.jpg` / `live.json`，含 `busy/last_op/cursor/fg/sw/sh`）+ `ping` 命令。`vdesk.py send()` 见 `proto>=2` 走队列，超时撤回未处理请求。
6. 版本：`README` / `SKILL.md` / `installer\build.ps1` 默认 `-Version 1.3.0` / `installer\mwce.iss` `MyAppVersion "1.3.0"`；安装包 `dist\MWCE-Setup-1.3.0.exe` 已在本机重建（含下述真机修复）并覆盖安装验证，SHA256 见文末。
7. **2027-01-01 Windows 真机验收（清单 1–7 全过）顺手修掉 8 处**：① `runlog.close_round` 在 Windows 上删仍打开中的 `current.txt` 被 PermissionError 吞掉 → 句柄外再删；② 监视窗会话字段读 `state.json.session_id`（回退 `agent.json.session`）；③ `vdesk.py _send_queue` 读完 `resp\<id>.txt` 即删；④ 监视窗 `Send-AgentCmd` 同样删 resp；⑤ 监视窗接管联锁加 1.7s 自回声窗口（`OwnEchoUntil`），自己连点不再被自己刚发的命令误判「AI 正在操作」；⑥ agent 进程不在（子会话断连/被杀）→ 监视窗立刻写 `<round>\agent_dead` + emit `[vdesk/agent][warn]`，判定立刻红字「卡住：agent … 不在了」不等 30/60s；⑦ `runlog.py status_info` 读 `agent_dead` 立刻判 stuck（末事件去重）；⑧ `vdesk.py viewer` 用 `CREATE_NO_WINDOW` 拉起，不再挂住调用方 shell。单测 `tests\test_runlog.py` 增至 9 项全过。详见 `references\NOTES.md` ㉖⑧。
8. 安装包：`dist\MWCE-Setup-1.3.0.exe`（3.03 MB，2027-01-01 含上述修复重建；构建会打印 SHA256，具体值记在该次 git 提交说明里——因为文档本身进包，写进 README 会自指对不上）；已静默覆盖安装到本机，安装后文件与仓库哈希一致、`config.local.json` 保留（`vdesk_blank_password=true` 等），并用新装文件 `restart → status → stop` 冒烟通过（session 6 起来又注销、轮次 closed、current.txt 清除、无残留游戏进程）。

## 2027-01-02 更新（㊷：1.14.2 — `ui_click` 受保护节点 confirm 门禁修复 + P1 测试环境收口）

1. **修复**（`modgen/modgen.py` `_env_ui_click`）：UI 节点点击返回 `CONFIRM_REQUIRED` 时映射为结构化 `error.kind="action_ui_confirm_required"`（`stage:"action"`，保留 `ui_result` 原始 `code/raw`），hint 提示在动作里加 `"confirm": true` 后重试。真机验证：受保护节点（文本「购买」）无 confirm 明确失败、环境保持 active；`confirm:true` 两步流水线（`ui_click + shot`）通过（`via=InputProcessor:simulateClick`、命中文本「购买」，截图留存）。
2. **P1 测试环境真机收口（`modgen_test`，详见 `references/NOTES.md` ㊷）**：光照目标 12 抑制刷怪稳态成立（暗室 15s 刷野萌宝、同规格光照房 60s 0 怪）；跨进程/跨 CLI 光照备份恢复、`>512` 格分块构建清理、`env end/delete` 清扫未登记生物全部通过；`lighting.auto` 小房观测不充分已弃用，构造期 `moblock:false` 存在先铺方块→后补光的黑暗窗口（未拍板是否改为先锁刷怪）。
3. **测试与交付**：`tests/test_testenv_cli.py` 新增 `test_ui_click_confirm_required_error_and_confirm_true`，全量 `discover` **286 tests OK**（约 28s）。版本升 **1.14.2**（`installer\build.ps1`、`installer\mwce.iss`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`、`modgen\testmod.lua`、`modgen\test_params.lua`、测试断言同步）；安装包 `dist\MWCE-Setup-1.14.2.exe` 已重建。
4. **范围调整**：按 2027-01-02 决定，**暂停「启动游戏→进入世界」自动化链路的开发**（问题多、暂无力维护；现有命令保留不删、不再继续投入）；后续转向其它开发线，测试环境仍是当前底座。

## 2027-01-02 更新（㊶：1.14.1 — `use_item` 结果校验：不再把“右键没反应”当成功）

1. **声明与 schema**：`use_item` 新增可选 `verify`（默认 `true`）；仅 `use_item` 可带，非布尔报 `invalid_type`，其它动作显式给 `verify` 报 `invalid_param`；`to_dict()` 对 `use_item` 显式输出 `verify`（`false` 会保留）。
2. **执行器校验逻辑**（`modgen/modgen.py`）：
   - 有 `item` 时先用 `Backpack:GetItemNum(u, item, false)` 记基线 → `Backpack:AddItem` 后复核数量；`ret<=0`、`ERR` 或返回后数量没增加按 `action_use_item_give_failed` 失败。当前游戏版本 `AddItem` 偶发返回 1 但未入包，改为扫描快捷栏 1000..1007 找到空槽用 `Backpack:SetGridItem` 写入兜底（记 `give_fallback`），仍不增加才失败。
   - 右键前后对比物品总数（`item_count_baseline/before/after`、`consumed`）与环境外包盒生物 id 差集（`area_creatures_before/after`、`spawned`、`spawned_objids`）；`consumed > 0` 或 `spawned > 0` 才判 `verified=true`，否则默认失败 `action_use_item_no_effect`（`stage:"verify"`）；两个信号都读不到判 `action_use_item_unverifiable`；`verify:false` 保留旧行为，仅用于日志/自定义效果断言。
   - 新生成生物的 `spawned_objids` 照旧进入运行时清理名单，`env end`/`env delete` 会 `DespawnActor` 并复扫外包盒。
3. **真机验收（`modgen_test`，2027-01-02）**：
   - 先前失败根因已确认：测试时游戏实际仍处于编辑器光标态（`editor:true` / `captured=False`），并非校验误报；`modgen play` 进入试玩捕获态后重测。
   - 对石墙（`p0_wall`）：`env act` 返回失败信封 `action_use_item_no_effect`，`consumed=0, spawned=0, verified=false, item_count_baseline=1, item_count_before=2, item_count_after=2, clicked=true, give_fallback={"mode":"set_grid_item","slot":1000}`。
   - 对地面（`p0_floor`，`modgen world aim 232 150 806` 命中后 `env act`）：`ok=true, verified=true, consumed=1, spawned=1, spawned_objids=[4296692419], baseline=1, before=2, after=1`；截图 `20270102_170214_p0_floor_ok.png` 可见生成的生物。随后 `env end`：`cleanup.cleared=195, verified=true, player_returned=true`，`entity_cleanup` 对 `4296692419` `despawned`，`area_scan before=1 / after=0`。测试后快捷栏 1000 还原为 104×1，槽 0 为空，蛋计数 0。
4. **测试与交付**：新增 `tests/test_testenv_use_item_verify.py` 8 项；全量 `discover` **285 tests OK**（约 28s）。文档：`SKILL.md` / `README.md` / `references/NOTES.md` ㊶ / `references/lua-api.md`；版本升 **1.14.1**（`installer\build.ps1`、`installer\mwce.iss`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`、`modgen\testmod.lua`、`modgen\test_params.lua` 同步）。安装包 `dist\MWCE-Setup-1.14.1.exe` 已重建，大小/SHA256 记在本次 git 提交说明与 docs 发布说明。
5. **已知未接通 / 后续**：`player.look_at`/`yaw`/`pitch` 在 `env new` 中仍只记录（`pending_real_game`），不会自动转视角或自动进试玩；当前需先 `modgen play`（或 `mwctl ensure-play`）进入试玩捕获态，再用 `modgen world aim` 对准，最后 `env act` 重跑。是否把「自动进试玩 + 落实瞄准」并入 `env new` 列入 P1 待确认。

## 2027-01-02 更新（㊵：1.14.0 — UI 界面脚本数据绑定打通 + `ui_click` 回调端到端真机验收）

1. **数据绑定路径**：`UIObjectMgr._uiProjects[uiid]:CreateComponent(scriptId)` + `SetUICmpRef` + `OnSaveEditData(uiid)` + `pUIProject:Save()`；ScriptDev 由 `GetInst("UGCCommon"):CreateTriggerScriptID()` → `ComponentsMgr:AddMapScriptInfo(..., ComponentSourceType.ScriptDev, {ObjType.UI}, displayName)` → `CreateScriptDefalutFile(...)` 创建，全程不点 UI 编辑器顶栏「脚本」按钮（P0 红线仅保留为禁止项）。
2. **新增命令**：`modgen ui-script create --uiid U [--display-name N] [--file x.lua] [--force]`（新建 ScriptDev + 绑定 + 落盘 + 可选写代码；已有绑定默认复用）、`modgen ui-script bind --uiid U --script-id c... [--file x.lua]`；`ui list` 增加 `bound_script_components` / `bound_uiids`；`ui-script get/save --uiid` 优先按实际绑定匹配（`matched_by:"bound"`）。
3. **真机验收**：`modgen_test` 中手工路径与 CLI 路径均端到端通过；`ui create --template dialog_panel` → `ui-script create --file ...` → `modgen run --open-ui` 见 `ONSTART`/`REG ok=true` → `env new --preset empty_room --overrides '{"actions":[{"type":"ui_click",...expect_log...}]}'` 命中按钮并收到 `eventType=UI.Button.NewClick` 回调日志（`sample` 含 `[MWCEB2] HIT`），`env delete` 清场 `cleanup.cleared=194/verified=true/player_returned=true`；临时 UI 与 ScriptDev 已删除。
4. **测试与交付**：新增 `tests/test_ui_script_bind.py` 10 项，全量 `discover` **277 tests OK**（约 26.4s）。文档：`SKILL.md` §2/§F/§I/§6 与 `references/NOTES.md` ㊵；版本升 **1.14.0**（`installer\build.ps1`、`installer\mwce.iss`、`tools\runlog.py`、`tools\vdesk_viewer.ps1`、`modgen\testmod.lua`、`modgen\test_params.lua` 同步）。安装包 `dist\MWCE-Setup-1.14.0.exe` 已重建：**3,428,268 字节（约 3.27 MB），SHA256 `66A3B6C7791730964E0600AD640BF66C67889570034D1276ED78DE81202F99B2`**，文件版本 1.14.0。

## 2027-01-02 更新（㊴：1.13.0 — 测试环境内置预设与边界矩阵验收）

1. **内置预设**：新增 `modgen/mwce_testenv/builtin_presets.py`，随包提供 4 套稀疏内置预设：`empty_room`（5×4×5 石房，自动补光 12、锁刷怪）、`click_block`（3×3×3 石房 + `target_block` 自动点击）、`mob_cage`（5×4×5 石房 + 鸡 `chick` 玻璃限制笼 + 玩家角落看向鸡）、`action_pipeline`（3×3×3 石房 + `wait → click → wait → shot`）。记录带 `source:"builtin"`、`title/description`，每次返回深拷贝，不写入用户 `presets.json`。
2. **CLI 接入**：`env preset list/show/instantiate` 与 `env validate/plan/new --preset` 自动包含内置预设；同名用户预设优先，内置不可删除，删除同名用户预设后内置重新可见。`store.PRESET_FIELDS` 补 `actions` 字段，`save-preset` 可保留多步流水线；`list_presets` 透传 `title/description`。
3. **测试**：离线 `test_testenv*.py` 132 项、全量 `discover` **267 项通过**；新增 `tests/test_testenv_builtin_presets.py` 与 CLI 内置预设用例（列表/展示/实例化/校验/规划/不可删/同名覆盖）。
4. **真机验收（`modgen_test`）**：4 套内置预设全部 `env new --preset → env end` 清零；边界矩阵覆盖 `count=3` 同格限制笼、`confine.top=false` 敞顶、悬空实体自动补玻璃底、未写 `at` 自动中心锚点、`at`+`confine:false` 多只自由生成、生物与限制笼重叠报 `entity_placement_failed` 且无残留；`use_item` 对可放置地面消耗 1 蛋并生成生物、`env end` 连同生物清理。
5. **边界/观察**：`use_item` 准星对墙面时仍 `ok=true/clicked=true` 但无消耗/无生成（沿用不校验手持/触发结果的既有口径，需 `expect_log`/生物差集断言）；`ui_click` 绑定 ScriptDev Lua 回调的端到端仍未单独验证。版本/文档/安装包升 1.13.0。

## 2027-01-02 更新（㊳：1.12.0 — 测试环境动作层扩展：actions[] 流水线）

1. **`action` 兼容扩展为 `actions[]` 多步流水线**：旧单步 `action` 保留且与 `actions` 互斥；`actions` 支持 1..64 步顺序执行，类型覆盖 `click` / `ui_click` / `spawn_egg` / `use_item` / `wait` / `expect_log` / `shot` / `none`。`click`/`ui_click` 必填 `target`，`expect_log` 必填模式，`shot` 必填标签；`use_item` 可给 `item`（数字 id 或名称）+ `count`（1..64，默认 1），`confirm` 仅 `ui_click` 可用；每个 `spawn_egg` 步骤可独立声明 `spawn_egg_pad`。
2. **流水线运行时语义**：按声明顺序逐步执行，任一步失败立即停（后续步骤不执行），环境保持 active；返回带 `steps` / `total_steps` / `completed_steps` / `failed_step_index` / `failed_step` / `pipeline`，CLI 失败信封 `error.detail.action` 同带诊断（环境 ID/实例在内）。单步或旧 `action` 保持旧结果形状；`none` 跳过执行器。
3. **新增动作执行器**：`ui_click` 走 fgui find/snapshot（选择器 `name:` / `text:` / `cls:` / `id:` / `path:`，默认按 name），优先真实 GButton/可点击目标（避免选中带聚合文本的父容器），用 `fgui act op=click`（simulateClick），失败给 `action_ui_not_found` / `action_ui_click_failed` / `action_ui_confirm_required`；`use_item` 可选 UGC `Backpack:AddItem` 向快捷栏发物品后再于屏幕中心右键使用当前手持物；独立 `expect_log` 轮询当前调试日志，独立 `wait` 等待 `wait` 秒，独立 `shot` 走 mwctl snap 截图；`ui_click`/`use_item` 可内嵌 `wait` / `expect_log` / `shot`。
4. **规划器/校验**：动作计划逐步骤生成（`state_plan.action` 兼容旧单步、`state_plan.actions` 为新列表）；`spawn_egg` 生物蛋垫块按步骤解析，同一地板格不同材质报 `conflict`，相同材质共用一格。
5. **测试与真机验收**：离线 `test_testenv*.py` 129 项、全量 `discover` **264 项通过**（新增 actions 解析/校验/规划、多 pad 冲突、流水线顺序/失败即停/诊断/CLI 重跑、`ui_click` 候选评分测试）。`modgen_test` 真机验收：`wait → shot → expect_log` 三步流水线通过；`use_item` 发嘟嘟鸟蛋并右键生成 1 只生物、`env end` 连同生物清理（`area_scan.after.count=0`）；`ui_click` 选中真实 GButton `69699`（修复前误选对话框父容器 `69692`）；失败流水线第 2 步 `ui_click` 失败即停、第 3 步 shot 未执行、环境保持 active、错误信封含 `failed_step_index=2`/`failed_step`，`env delete` 清理干净。
6. **版本与文档**：`SKILL.md` / `README.md` / `references/NOTES.md` / `references/lua-api.md` 补 1.12.0 说明；`installer`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.12.0；安装包 `dist\MWCE-Setup-1.12.0.exe`。

## 2027-01-02 更新（㊲：1.11.1 — 测试环境生物生命周期收口）

1. **`env use` 同步声明生物**：按 `Actor:IsExist` 回读 `runtime.entities` 里登记的 objid，缺失的按原 `mob_id`/数量/格子中心补生成，更新 `runtime.entities` 与返回 `entities`（`status=rebuilt|verified`，`rebuilt_items` 带 `new_objids`/`spawn_pos`）；存活的不重复生成。动作层 `spawn_egg` 生成的生物存活则保留；丢失只给 warning + `runtime.action_missing_objids` 并提示用 `modgen env act` 重跑（无法仅凭 objid 还原种类）。
2. **删除/清场前全外包盒清生物**：`EnvRuntime._despawn_record_entities` 先汇总已登记 objid（`entities` + `action_spawned_objids`），再用 `Area:GetAllCreaturesInAreaRange` 扫环境外包盒取补集（`discovered_objids`）一并 `World:DespawnActor`，随后复扫外包盒，仍有残留或移除失败则抛 `entity_cleanup_failed`、保留方块供重试，避免漏网生物随高空平台消失后坠落摔不死。`env end`（非 keep）与 `env delete`（含 kept 快照）都走这条路径；`env end --keep` 不清理。
3. **`confine` 两处真机修复**：顶玻璃从生物头部格 `y+1` 改到头顶之上 `y+2`（否则真机嘟嘟鸟当场消失）；生物生成坐标改取方块中心 `(x+0.5,y,z+0.5)`，避免围笼/贴墙时碰撞体积压进相邻方块。`World:SpawnCreature` 初始生成与 `env use` 重建共用同一坐标逻辑。
4. **测试与真机验收**：离线单测 **257 项通过**（新增后端 `list_creatures_in_area`/`creature_status`、运行时 use 重建/存活保留/失败回滚、delete/end 外包盒清扫/清扫失败保留方块、confine 顶玻璃位置与中心坐标断言）。`modgen_test` 真机验证：无围笼 `env use` 存活→`verified` 不重生成、强制 `DespawnActor` 后 `use` 补建新 objid；`end --keep` 后生物仍存活；`end`/`delete` 清扫未登记额外生物（`discovered_objids` 命中、`area_scan before/after` 正确）并清空方块；带围笼生物中心生成后稳定存活、`end --keep`/`use` 重建后存活。修复前真机曾暴露 confine 顶玻璃挤死生物与整数角点碰撞，均已实测确认修复。
5. **版本与文档**：`SKILL.md` / `README.md` / `references/NOTES.md` / `references/lua-api.md` 补 1.11.1 说明；`installer`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.11.1；安装包 `dist\MWCE-Setup-1.11.1.exe`。

## 2027-01-02 更新（㊱：1.11.0 — 测试环境动作层接通：click / spawn_egg 真机执行）

1. **`env new` 自动执行动作**：`action` 不再只是规划字段；`click` 按 `click_world` 走 `world click-block`，`spawn_egg` 右键玩家脚下地板或 `spawn_egg_pad` 垫块，支持 `wait` / `expect_log` / `shot` 串联。动作失败返回 `mwce.result.v1` 失败信封（`stage:"action"`，`detail.instance_id` + `detail.action`），环境保持 active，不自动结束或清场。
2. **新增 `modgen env act [环境ID]`**：在 active 环境上单独重跑声明动作，复用同一动作执行器；空手/没生成生物等验证失败同样保留环境，可换好手持物后重试。
3. **`spawn_egg` 生物检测与清理**：点击前后用 `Area:GetAllCreaturesInAreaRange` 对比外包盒生物，新生物 objid 登记到 `runtime.action_spawned_objids`，`env end/delete` 自动 `World:DespawnActor`；未检测到新生物时返回 `action_spawn_egg_no_creature` 并提示检查手持物/落点/等待时间。
4. **测试与真机验收**：离线单测 **247 项通过**；`modgen_test` 真机跑通 `click` 成功、动作断言失败保持 active、`env act` 重跑、`spawn_egg` 检测 `0→1`、`env end` 自动 despawn（`requested=1, applied`）并清场还原玩家 `[212.5,72,800.5]`。
5. **版本与文档**：`SKILL.md` / `README.md` / `references/NOTES.md` 补 1.11.0 动作层说明；`installer`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.11.0；安装包 `dist\MWCE-Setup-1.11.0.exe`。

## 2027-01-02 更新（㉟：1.10.0 — 测试环境主线起步：mwce_testenv 积木式环境）

1. **`modgen env` 测试环境运行时**：新增 `mwce_base` 底座 v0 与 `mwce_testenv`，`modgen env validate|plan|new|end|delete|use|list|show|save-preset|preset ...` 接入。环境声明支持 `inner/enclosure/materials/protection/lighting/moblock/time/weather/player/objects/entities/action/cleanup`；建环境后保持 active，`end` 回原位、还原全局状态并清空外包盒，`end --keep` 保留不可变快照，`delete` 强制清场删记录，`use` 原地补块并重新应用状态。
2. **光照与批量优化**：`lighting.mode=auto/fixed` 逐格补光 + 延迟回读 + 结束/删除还原；方块批量读写走单次 global Lua，3×3×3 `new` 2.26s / `end` 0.94s / `delete` 0.31s。
3. **基岩与生物生成**：`materials` 默认岩石，`protection.blast` 可用基岩；基岩默认不可放生物蛋，`action.spawn_egg_pad` 可在基岩壳内单格替换可放生物蛋方块；顶层 `entities` 可生成指定生物（`mob`/`count`/`at`/`confine`），`confine:true` 默认四周 + 头顶透明玻璃块（632）限制乱跑但保留交互，`env end/delete` 调 `World:DespawnActor` 移除。
4. **预设短命令**：`env new --preset <预设名> [--overrides '<JSON>']`，`validate`/`plan` 同样支持 `--preset`；`env preset instantiate` 输出信封可直接自动解包喂给文件入参；稀疏预设用 `--include/--exclude` 自由选择保存字段。
5. **真机验收**：`modgen_test` 世界验证环境闭环、光照 auto/fixed 还原、生物生成与玻璃笼、`env new --preset`；详见 `docs` 仓库 `projects/miniworld-ce/notes/2027-01-02-*.md` 与 `releases/v1.10.0-*.md`。离线单测 **238 项通过**。安装包 `dist\MWCE-Setup-1.10.0.exe` 已构建（大小/SHA256 见 git 提交说明与发布记录）。
6. **版本与文档**：`SKILL.md`/`README.md`/`references/NOTES.md` 补 `modgen env` 速查与测试环境说明；`installer/build.ps1`、`installer/mwce.iss`、`tools/runlog.py`、`tools/vdesk_viewer.ps1`、`testmod.lua`、`test_params.lua` 升 1.10.0。

## 2027-01-01 更新（㉞：1.9.2 — 首次真机实测修复：workbench/testparams 真实链路跑通）

> 来源：1.9.1 交付后用户指出「只做了离线 mock、没有真机测试」。本轮实际启动《迷你世界》+ mwrc，在 `modgen_test` 世界部署 `mwtest` 与 `tp_probe`（内嵌 `test_params.lua`）跑真实试玩，暴露并热修以下缺陷。

1. **P0 `workbench run` 必然 `internal_error: ExceptionGroup`**（`modgen\modgen.py`）：`cmd_workbench` 构造的 `click_args` 只有 `coordinates`，而 `cmd_world_click_block` 只读 `coords/target` → `TypeError: cannot unpack non-iterable NoneType object`；现 `cmd_world_click_block` 依次兼容 `coords/coordinates/target`，`click_args` 三字段都填；回归测试覆盖仅带 `coordinates` 的命名空间。
2. **P0 `test_params.lua` 的 `TP:set` 永远回 `ERR 1`**（`modgen\test_params.lua`）：`TP:set` 成功原返回 `old, value`，被 `handle_chat` 当成错误；改为返回 `old, nil`。真机 `tp_probe` 实测 `mwp set fuelNeed 1` → `[TEST] RSP ... OK key=fuelNeed old=10 new=1 overridden=true`，`list`/`clear` 回执正常。
3. **P1 `click_block` 目标被前方平台格挡**（`tools\env_presets\click_block.json`）：`target_offset` 由 `[0,-1,2]` 改为 `[0,0,2]`（目标在平台顶面 y=150 同层，视线越过平台面；layout target 变 `[100,150,202]`），不再出现「瞄准被挡：准星连续 3 轮被方块 100 遮挡」。
4. **P1 夜间刷怪窗口**（`tools\env_presets.py`）：`moblock` 步骤移到 `time/weather` 之前（`sky → place×3 → moblock → time → weather → test_param×2`），避免设成夜晚后锁刷怪前蝙蝠把玩家打死；真机夜间 run 通过。
5. **P1 捕获态聊天丢失 / 光标释放键是切换键**（`modgen\modgen.py`）：新增 `_release_cursor_if_captured`，先读 `mwctl info`，仅当出现 `捕获(captured): True` 才 `cursor release`（避免无条件发送把已释放的光标重新捕获）；`_workbench_chat` 发送前释放，首次无回执 0.6s 后同 seq 重发一次；`_tp_rpc` 同样带一次重试；`world click-block` 在 vdesk 右键无回执且本次 0 条新日志时补点一次（输出 `click_retry`）。单测 fake bridge 带 `mwce_fake=True` 跳过真实 mwctl。
6. **真机结果**：`modgen run` 部署 `mwtest` 后日志出现 `[MWTEST] BOOT ... version=1.9.1`；`tp_probe` 出现 `[TEST] READY test_params attached` / `[TPCHK] READY ok=true err=nil fuelNeed=10`；`workbench run click_block --param size=5 --param alt=150 --param moblock=true --test-param fuelNeed=1 --expect-log "[MWTEST] EV PlayerClickBlock" --shot ...` 连续 4 次全绿（`up/click/down` 全 ok、`sky reused=25`、`mwp clear cleared=1`、`shot.foreground=true` / `frame_age_ms≈33–55` / 完整 `shot.path`）；夜间 `--param time=23 --param weather=1` 全绿并还原到地面 `206,71,803 hours=8`；`workbench up/down` 真实还原成功。测试世界 `modgen_test` 保留 `mwtest`/`tp_probe` 组件与测试高空平台。
7. **测试与落版**：`tests\test_workday_19.py` 增加 1.9.2 回归（坐标字段兼容、`TP:set` 返回契约、捕获态释放与重发）；旧断言适配新顺序/新 target y=150；版本号升 1.9.2（SKILL/README/NOTES/lua-api/testmod.lua/test_params.lua/installer/tools）。安装包 `dist\MWCE-Setup-1.9.2.exe` 已构建并静默覆盖安装（大小/SHA256 见交付消息与 git 提交说明）。

## 2027-01-01 更新（㉝：1.9.1 — 1.9.0 自查修补：TEST_PARAMS 真下发 / down 关 UI 可重试 / sky 复用平台 / 参数校验）

> 来源：交付 1.9.0 后复查工作日 backlog 的遗漏；不新增范围，只修实现缺口。

1. **`--test-param` 真正下发到被测脚本**（`modgen\modgen.py`）：`workbench up/run --test-param K=V` 不再发给 mwtest 自己的 `param` 表，改为走 `_tp_rpc` 发 `mwp <seq> set k v` 并等 `[TEST] RSP`（与 `modgen testparams` 同一实现）；被测脚本未内嵌 `test_params.lua`/未 `TP:attach(self)` → 阶段失败 `testparams_no_response`+hint，不静默假装已放宽；`down` 同时 `param clear`（mwtest 调试表）+ `mwp clear`（被测脚本 TP）。`_wb_preview_steps` / `build_plan` 的 dry-run 预览同步为 `mwp`。
2. **`modgen\test_params.lua` 事件原文兜底**：`TP:attach` 回调与 `testmod.lua` 一致，依次取 `event.content` → `event.CurEventParam.EventString` → `event.EventString`（真机事件封装 content 为空时仍能收 `mwp`）；删掉未使用的 `TP_DIG`。
3. **`workbench down` 补全**（`modgen\modgen.py`）：预开 UI（`ui_opened`）通过新 `_hide_ui_view` 调 `Player:HideUIView` 关闭，输出 `ui_close` 步骤；任一步失败不再写 `restored_at`（备份保持可重试），`last_restore.ok=false`，已成功的 `moblock off`/`ui_close` 才清对应标记；全部成功才返回 `restored:true` 并保持二次 down `already_restored`。
4. **高空平台复用**（`modgen\testmod.lua` 1.9.1）：`sky` 统计已有同类平台方块返回 `reused=~N`；`workbench up/run` 在 `placed=0` 但 `reused>0` 时复用已有平台并给 warning（上次 `down` 留下的高空平台可再次跑同一工位），只有 `reused=0` 才报 `workbench_step_failed`。
5. **参数校验/小修**（`tools\env_presets.py`、`modgen\modgen.py`）：`size` 增 `odd:true` 校验（传偶数直接 `invalid_param`，不再出现 layout=6 实际天空平台被 testmod 自动改成 7 的不一致）；`testparams` 暴露 `--seq N`；无目标预设 `run --expect-log` 给出「已忽略断言」warning；`references\lua-api.md` §8.3 补齐 1.9.1 testmod 命令与 `mwp`/TEST_PARAMS 协议。
6. **测试**：`tests\test_workday_19.py` 升 17 项（新增偶数 size 拒绝、test_param 无回执失败、sky 复用成功、down 关 UI + 部分失败重试/成功语义）；`tests\test_feedback_18.py` 版本断言升 1.9.1；全套 8 个测试文件 90 项全过。安装包 `dist\MWCE-Setup-1.9.1.exe`（3,299,070 字节，SHA256 `3B235A0074D053D3693017F90B773835477A4E80866F869A8F464431D2785313`；已静默覆盖安装到本机并核对 15 个文件哈希一致）。⚠ 以上都是离线 mock/静态验证，真机链路仍未做。

## 2027-01-01 更新（㉜：1.9.0 — 工作日 backlog：声明式测试工位 / TEST_PARAMS / testmod 调试控制台 / UGC API 全量归档）

> 来源：2026-12-29~30 工作日夜间讨论的 1.4.0 测试体系设计主体落地。本轮为离线实现 + 只读真机扫描归档；**未部署 mwtest、未在用户世界写入**，真机链路待后续单独验证。

1. **声明式测试工位 `modgen workbench`**：`tools\env_presets.py` + `tools\env_presets\*.json` 预设（`click_block`、`empty_sky`）——AI 只声明环境（`--param block=100 --param fill=2 --param ground=grass --param size=7 --param alt=150 --param time=23 --param weather=1 --param moblock=true --param ui=<uiid>`），工具负责造平台/目标方块/站到站位/开 UI/复位，并带默认断言（`suggested_expect_log`）。子命令：`list | show <preset> | up <preset> | run <preset> | down`；`up` 前检查 `mwtest` 已部署（缺则 `mwtest_not_deployed`，不自动加组件）、记 `ping` 基线并备份到 `%LOCALAPPDATA%\MWCE\logs\workbench_last.json`（`MWCE_WORKBENCH_BACKUP` 覆盖，与 testenv 备份独立）；`down` 撤刷怪锁/送回原位置/恢复时间天气/清 TEST_PARAMS/复核 ping，二次 `down` 返回 `already_restored`，并记录可能留下的 `leftover_platform`；`run` = `up` →（有 target 时）`mwctl ensure-play` → 复用 `world click-block`（支持 `--expect-log/--button/--safe/--allow-vdesk-left/--shot/--rounds...`）→ 默认 `down`（`--keep` 跳过）；无 target 时可 `--shot [TAG]`；输出 `ok = up.ok and core_ok and down_ok`，失败带 `error_kind/error/hint`。
2. **`TEST_PARAMS` 条件降级**：`modgen workbench ... --test-param KEY=VALUE`（可多次，进入 `relaxed_params/relaxed_notice`）通过聊天契约下发 `param set k v`；新增 `modgen testparams set <key> <value> | list | clear [key] [--dry-run] [--timeout 8]`（dry-run 离线），发 `mwp <alpha> set ...` 后轮询日志等 `[TEST] RSP <seq>` 解码 `k=v`；无回执给 `testparams_no_response` + 内嵌/挂载 `test_params.lua` 的 hint。新增 `modgen\test_params.lua`（`MWCE_TestParams(defaults)`，提供 `TP:get/set/clear/overrides_text/handle_chat/attach(script)`；未知 key 返回 `nil,"unknown_key"`；`TP:attach(script)` 打印 `[TEST] READY test_params attached`）。
3. **`testmod.lua` 升 1.9.0（完整调试控制台）**：在 `ping/time/weather/moblock/tp/sky/echo` 基础上新增 `block x y z`（读方块）、`place bid x y z`（`Block:PlaceBlock` + 回读 `was/now`）、`fill bid x1 y1 z1 x2 y2 z2`（闭区间，体积上限 512，返回 placed/failed/total）、`param set/get/list/clear`（`testParams` 表，数值 `~` 编码）；BOOT `version=1.9.0`。
4. **UGC 全量 API 扫描归档**：用 `scripts\probe_ugc_surface.py` 只读复扫 21 个命名空间（与 2026-12-29 结果一致），归档到 `references\ugc_surface_20270101.txt/.json`（`_G 1 / Player 99 / Actor 91 / World 86 / Block 44 / Backpack 44 / CustomUI 68 / GameObject 9 / Mini 52 / ObjType 21 / RoleAttr 31 / TriggerEvent 262 / KeyCode 47 / Item 46`；`Event/Scene/Camera/UI/Math/Vec3/Vec2` 为 nil）；`references\lua-api.md` 新增 §9 汇总表与复现方式。
5. **测试**：新增 `tests\test_workday_19.py`（15 项离线单测：env_presets 校验/解析/计划、workbench list/show/dry-run/up/down/run 的 mock 闭环、TEST_PARAMS 编解码与无回执错误、testmod.lua 新命令/版本、UGC 归档与 lua-api §9、文档条款）；旧 `tests\test_feedback_18.py` 版本断言升 1.9.0；全套 8 个测试文件全过。
6. **版本号同步 1.9.0**：`installer\build.ps1` / `installer\mwce.iss` / `tools\runlog.py` / `tools\vdesk_viewer.ps1` / `SKILL.md` / `README.md` / `references\NOTES.md`；安装包 `dist\MWCE-Setup-1.9.1.exe`（SHA256 见交付消息）。

## 2027-01-01 更新（㉛：1.8.0 — 第三轮实测反馈：正确性/防护/高空测试环境）

> 来源：《MWCE 1.7.0 实测反馈（2027-01-01 晚）》；1.7.0 的 `modgen play`、`--fresh-ui`、`state` 角色标注、`ui inspect`、短节点 ID、`world click-block --move-to`、`snap` 自动 focus 全部保留不回退。

1. **P0 正确性**：`world set/fill` 的 `new_op_id` NameError 修复（`new_op_id` 改为本地时间戳+uuid 生成，不再依赖 `minidive_link`/mcp，离线也可用）；所有命令的非连接异常统一结构化 `{ok:false, error_kind:"internal_error", stage:"<命令>", error, hint}`，退出码 1，不再整屏 Python traceback（`MWCE_DEBUG=1` 才在 stderr 打 traceback）。
2. **自定义方块 prefab 映射与写入**：`world set/fill` 的 `id` 支持数值 / prefab UUID / prefab 名字（精确或唯一子串，歧义返回 `ambiguous_prefab` + candidates）；`--owid` 可覆盖，默认优先读当前世界 `GetCurOwid`（不再误用 config 里旧世界的 owid）。新增 `modgen world id-map [--owid N]`（列 数值 id↔prefab UUID↔名字）与 `world get --with-uuid`（每块附 `uuid/prefab_name/is_custom_prefab`）。minidive 报 `Unknown block ID` 时自动切换 mwrc global Lua `CurWorld:setBlockAll` 受控写入（逐格前置校验 expected_id/data、写入后回读验证），journal 存 `%LOCALAPPDATA%\MWCE\world_ops\<op>.json`（`MWCE_WORLD_OPS_DIR` 可覆盖），`world restore --op` 自动识别自定义 journal 并支持冲突检测/还原。
3. **vdesk 捕获态左键误挖/丢事件防护**：`world click-block` / `play --target` 的 `--button` 默认改为 auto（vdesk 捕获态→右键，Console→左键，返回 `button_defaulted/button_safe/vdesk/game_session`）；vdesk 下显式 `--button left` 默认拒绝（`stage:"vdesk-left-refused"`, `clicked:false`, `vdesk_left_click_unreliable:true`），确需加 `--allow-vdesk-left`（带 warning）；`--safe` 一律禁左键（`safe-left-refused`）。点击前后探测目标方块，非 0→0 立即失败 `stage:"block_broken", block_broken:true`；新 `--shot [TAG]` 点完自动截图；`world aim --move-to` 落点脚下方块探测写入 `landing_foot_block_id/landing_foot_block_coords`。
4. **调试日志 200 条满缓冲告警**：`modgen logs` 返回 `total_groups/total_messages/buffer_full/truncated`（缓冲上限 200 组）；满缓冲时 hint 提示 `modgen logs --clear`（并说明 200 组后新日志可能挤掉旧日志）。`--clear` 返回 `cleared_count/cleared_groups/entries_are_before_clear:true/clear_note`。`--wait-new/--follow` 在满缓冲且无新日志时直接结构化失败 `error_kind:"log_buffer_full"` 不再干等。`--tail` 增加 `--limit` 同义别名。
5. **`play` 字段语义**：`already_playing/was_playing_before_deploy` 固定表示整条命令开始前是否已在试玩；`entered_playtest` 表示本次是否触发进试玩（`--script` 部署触发也算，另给 `deploy_entered_playtest/state_initial/state_before_play_phase/already_playing_after_deploy`）；`--fresh-ui` 作为 no-op 别名（默认已清 UI，`--no-fresh-ui` 关闭）；`--safe/--allow-vdesk-left` 透传 click-block；顶层与 `mwctl session_status/info` 新增 `game_session`。
6. **测试环境一条龙 + 强制高空测试条款**：`modgen testenv [--size 5 --alt 150 --block auto|grass|brown|数字id] [--time H] [--weather ID] [--moblock on|off] [--restore] [--no-sky] [--timeout 8.0] [--dry-run]`——先确认 `mwtest` 已部署（未部署返回 `mwtest_not_deployed` + 部署命令，不自动添加组件），`ping` 记基线并备份（`%LOCALAPPDATA%\MWCE\logs\testenv_last.json`，`MWCE_TESTENV_BACKUP` 可覆盖）→ sky/time/weather/moblock → 复核 ping；`--restore` 还原刷怪锁/坐标/时间/天气。`testmod.lua` 升 1.8.0，`sky [size] [alt] [block]` 支持 `auto/grass(100)/brown(101)/数字 id` 并回 `block_src`。`SKILL.md` §6/§G/§I 写入强制条款：玩法模式放方块/摆测试格/放机器/改地形前必须先建高空测试环境（仅点击已有机器/打开已有 UI 且不摆方块可豁免），结束 `testenv --restore`。
7. **其他体验**：`modgen shot --tag/--name TAG` 走 mwctl snap 返回结构化 `path/width/height/foreground/frame_age_ms`（路径不截断），不带 tag 保留旧 fgui shot；`hide_all_ui_views` 返回 `scope:"current_map"`、`items[{uiid,name,record,source}]`、`leftover_test_uiids`；`tools/runlog.py` 新一轮把上一轮 `user_hint.txt` 归档到上一轮目录 `user_hint.last.txt` 并清理，`status_info/format_status` 输出 `hint_round_id/hint_ts/hint_source/hint_current`，`mwctl info` 只显示当前轮 hint；`modgen state` 已区分 `world_script/trigger/ui_script` 角色（1.7.0）；文档与 CLI 参数全量对齐（`--fresh-ui`/`--limit`/`world id-map`/`--with-uuid`/`--allow-vdesk-left`）。
8. **测试**：新增 `tests\test_feedback_18.py`（21 项，全部离线 mock：world 映射/自定义写入/journal/restore、click-block 防护、logs 缓冲、hide_all_ui 来源、play 字段、shot、testenv、testmod、runlog、mwctl、结构化 internal_error、文档条款）；连同既有 test_feedback_17/15/test_runlog/test_chat_contract/test_followup_16/test_modgen_logfilter 全套运行通过。
9. **版本号同步 1.8.0**：`installer\build.ps1` / `installer\mwce.iss` / `tools\runlog.py` / `tools\vdesk_viewer.ps1` / `SKILL.md` / `README.md` / `references\NOTES.md`。安装包：`dist\MWCE-Setup-1.8.0.exe`（SHA256 见交付消息）。

## 2027-01-01 更新（㉚：1.7.0 — 第二轮实际使用反馈 10 项）

> 用户确认 1.6.0 的 `modgen play`、`--fresh-ui`、`state` 角色标注、`ui inspect`、短节点 ID、`world click-block --move-to`、`snap` 自动 focus 已解决上一轮痛点，全部保留不回退。

1. **连接失败结构化**：`modgen` 任意命令遇到 mwrc 未启动/连接拒绝，或真机常见的 `ToolError: exec_lua [TOOL_ERROR] No game client connected`（mwrc 在监听但游戏未注入/已断开）都不再抛整屏 Python traceback，输出 `{ok:false, error_kind:"not_connected", error, hint, url, detail}`，退出码 1；hint 直接提示重跑 `mwrc\start.ps1`。
2. **mwctl 界面识别与冷启动一条龙**：新增 `world_list`（开始游戏·世界卡片网格）识别、冬季亮色大厅识别（避免落 unknown 卡死导航）；新增 `mwctl enter-world <世界名> [--edit] [--timeout 90]`：主菜单「进入游戏」→ 大厅「开始游戏」→ 世界列表按 OCR 找卡片 → 详情弹窗「编辑模式」(edit) /「打开地图」(默认) → 等进入世界。世界卡片名支持宽松 OCR 匹配（`modgen_test` ↔ `modgen test`、`冰封末日mod` ↔ `冰封末日m`）。`do/ask` 短语表补「进入游戏」「开始游戏」。
3. **mwctl 设计坐标与点击基准统一**：`_design_from_img()` 改为与 `design_to_screen()` 互逆，修掉 `see`/`find` 输出的设计坐标与 `mwctl click X Y` 差约 8/32px 的问题；`mwctl.py` 末尾改用 `sys.exit(main())`，失败命令真正返回非 0。
4. **modgen play 自动化闭环**：
   - 新增 `--script F --name N [--deploy-timeout 2.0]`：先部署/更新脚本组件并留在试玩态，再执行 fresh-ui / ensure-play / 目标方块 / 断言 / 截图，省掉「run 退出试玩 → play 再进」一轮；部署失败会标 `stage:"deploy"` / `deploy_fatal:true` 并停止，部署成功但无日志不误判失败。
   - `play.shot` 改为结构化字段 `{ok,tag,path,width,height,foreground,frame_age_ms,captured_at}`，不再把路径截断成 `ograms\\MWCE\\...` 的 `shot.detail`。
   - `--back-to-editor` 前先 `mwctl cursor release` 再调用 `ensure_editor`（修掉 1.6 默认捕获态下点击编辑地图按钮不生效/卡死风险；该附加修复尚未真机复测）。
5. **日志 0 匹配 hint**：`modgen logs --grep` 匹配 0 条时返回/打印提示「聊天栏/Toast 不进入调试日志，请用 print 输出需要断言的标记」。
6. **`--move-to` 落点字段拆分**：`world aim/click-block --move-to` 输出 `move_to.target/requested`（SetPosition 请求目标）、`player_after_setpos`（调用后立即读回）、`move_to.landed_player/landed_delta`（物理落地及差值）与顶层 `player`（最终落地坐标）；`world stand` 同样附带 `player_after_setpos/landed_delta`。
7. **`ui get --brief`**：单节点只返回 `id/text/x/y/width/height/autoSizeType/horizontalAlign/verticalAlign/warnings`，避免 80+ 行全量 attrs。
8. **`mwrc\start.ps1`**：新增 `-WaitForGame` / `-WaitForGameSec 120` 自动等待 `MiniGameApp.exe` 出现再注入；未加参数且游戏没开时，仍保留已启动的 mwrc 服务，打印「mwrc 服务已经启动（11460 正在监听）；请启动游戏并进入世界后再运行一次本脚本完成注入」及 `-WaitForGame` 提示后 exit 3。
9. **单测与真机验证（2027-01-01）**：新增 `tests\test_feedback_17.py` 15 项，全套 52 项通过；真机验证：mwrc 监听但游戏已退出时 `modgen state` 输出结构化 JSON（无 traceback、exit 1）；`see` 设计坐标 `(652,550)` 直接 `mwctl click` 成功进大厅；`mwctl enter-world 冰封末日mod --edit` 从主菜单/大厅/世界列表经 OCR 识别卡片与「编辑模式」按钮进入世界编辑器（`modgen_test` 卡片同样实测）；安装版 `start.ps1 -WaitForGame` 自动等到 MiniGameApp 注入成功（exit 0）与无游戏超时提示（exit 3）均已验证；`modgen play --script` 真机部署组件并输出结构化 shot；`logs --grep` 0 匹配 hint、`ui get --brief` 已真机验证；测试产生的 `mwce_t170_play` 组件已用 `modgen delete` 删除，重进 `冰封末日mod` 复核 count=5 仅剩用户原有组件。
10. 版本号同步 1.7.0：`installer\build.ps1` / `installer\mwce.iss` / `tools\runlog.py` / `tools\vdesk_viewer.ps1` / `SKILL.md` / `README.md`。安装包：`dist\MWCE-Setup-1.7.0.exe`（3.09 MB；SHA256 见交付消息）。
11. 未真机复测项（代码已改）：`play --back-to-editor` 的 `cursor release` 修复、`world click-block --move-to` 新字段输出。

## 2027-01-01 更新（㉙：1.6.0 — 1.5.0 反馈收尾：play 组合冒烟 / label 默认样式 / img-import 短 ID / logs 真流式）

1. **`modgen play` 组合冒烟**：编辑器态自动点试玩 → `--fresh-ui` 隐藏残留 UI → `mwctl ensure-play` 切准星 → 可选 `--move-to/--stand-offset` 站位 → `--target X Y Z` 走 `world click-block` + `--expect-log` 断言 → `--shot [TAG]` 截图；默认留在试玩，`--back-to-editor` 才回编辑器；不带 `--target` 也能只做进试玩→清 UI→切准星→(可选)断言→截图，用于 UI/流程冒烟。
2. **`ui add` 新 label 默认样式 + 百分比 flag 真落地**：加 label（或 `--children` 子树含 label）时先读工程里同类 label，沿用已启用的 `autoSizeType`；找不到模板就回退 3；add 后通过 Lua `SetAutoSizeType` 应用到新增 label 并返回 `default_label_style`；`--no-default-label-style` 可关。真机发现 `ui_node add` 忽略 attrs 里的 `*IsPer` flag（1.5.0 只塞 attrs 实际不生效）→ 现在 add 后再用 Lua `SetPosXIsPer/SetPosYIsPer/SetWidthIsPer/SetHeightIsPer(false)` 真正写入并返回 `auto_percent_applied`；`ui add` 遇编辑器未开返回 hint 不再 traceback。
3. **`ui img-import --node` 短 ID**：先解析 `_12` → 完整节点 ID，解析失败直接返回错误，不浪费图片入库。
4. **`modgen logs --follow` 真流式**：新匹配日志立即以 NDJSON 逐行打到 stdout（`{"event":"log","seq":N,"waited":...,"time":...,"level":...,"cmp_name":...,"message":...,"param":...}`），`--timeout` 到后再输出汇总 JSON（含 `streamed` / `stream_format:"ndjson"`）；`mwctl logs` 透传显示。
5. 新增单测 `tests\test_followup_16.py`（6 项），全套 37 项通过。其余 1.5.0 修复保留不变。
6. **1.6.0 真机验证（2027-01-01）**：vdesk 子会话启动迷你世界 1.62.12 进 modgen_test 编辑器，实测通过：`ui add` 默认 label autoSizeType（fallback 3 与 template 3 两种来源）、短父 ID、`ui get` 回读/无 warnings、`ui add` 百分比 flag 真写入（`ui get _10` 四项 false）、`ui img-import --node _3` 短 ID 绑定+save、`modgen play --shot` 从编辑器进入试玩→fresh-ui→ensure-play→截图、`modgen play --target ... --stand-offset ...` 调 `world click-block` 命中并点击、`--expect-log` 断言命中、`modgen play --back-to-editor` 回编辑器、`logs --follow --grep` 真流出 3 行 NDJSON（0.74/1.78/2.47s）再出汇总。测后已删测试脚本组件/UI 工程（list/ui list 归零）、确认目标方块未被破坏、停 vdesk 并清掉残留 mwrc/bridge。真机期间修掉 2 个离线没覆盖的问题：`ui_node add` 不认 `*IsPer` flag（改为 add 后 Lua setter），`cmd_world_click_block` 只读 `args.coords` 不认 `--target`（已兼容）。

## 2027-01-01 更新（㉘：1.5.0 — 实际使用反馈修复轮）

> 来源：另一对话在《冰封末日》中使用 MWCE 1.4.0 的实测反馈。**本节功能只完成代码与离线单测（31 项 OK），尚未实机复核**；安装包与真机冒烟见下方「1.5.0 收尾」。

1. **P0 UI 编辑器顶栏「脚本」卡死红线**：实测点该按钮会拉起 VisualCode 导致 `minigameapp` 未响应、`mwrc` 断开。`SKILL.md` 顶部/§2/§F/§I.7/§6 红线已用 ⛔ 写死「不要点」，界面脚本一律走稳定的 `modgen ui-script get/save` CLI。
2. **UI 样式与短 ID**：`ui setcomp` 支持 `autoSizeType`（走 `node:SetAutoSizeType`）与 `textAlign`（`node:SetTextAlign`）；`ui get` 对 `_hasAutoSizeType:false` 返回 warnings；`ui get/set/setcomp/move/del-node/dup/anchor/style/raw-lua` 全部接受 `_12` 短节点 ID；`ui add` 数值宽高自动关百分比；新增 `ui inspect`（批量检查 label）、`ui style`（常用 FGUI 样式一次改）、`ui raw-lua`（单节点任意 Lua 逃生口）。
3. **试玩与瞄准**：`modgen run --fresh-ui` 进试玩先 HideUIView 清掉自动恢复的旧 UI；`run` 结果新拆 `deployed` / `phase` / `error_kind`，`--expect` 未命中但已部署时明确提示「聊天栏消息不会进调试日志」；`world stand X Y Z`、`world aim/click-block --move-to/--stand-offset`，被邻格挡住时返回 `blocked_by{coords,block_id}` 并早停。
4. **mwctl 与日志**：新增 `mwctl ensure-play`（自动 focus/关覆盖层/循环按 ` 直到 captured=True，退出码 0/2/3）；`snap` 截前 focus 并返回 `window_foreground`/`frame_age_ms`/`captured_at`；`modgen logs --wait-new/--follow [--interval] [--timeout]`；`modgen state` 给组件标 `role` 并单列 `ui_scripts`（attached=false 的界面脚本属正常 ScriptDev）。
5. 单测合计 31 项（新增 `tests\test_feedback_15.py` 7 项）。未做：`modgen play` 组合冒烟命令、`ui add` 自动套模板 label 的对齐默认值、`img-import --node` 短 ID。
6. **1.5.0 收尾**：版本号 `installer\build.ps1` / `mwce.iss` / `runlog.py` / `vdesk_viewer.ps1` / README / SKILL 同步 1.5.0；构建 `dist\MWCE-Setup-1.5.0.exe`（3.07 MB，SHA256 记在该次 git 提交说明里——文档进包不能自指）；静默覆盖安装 exit 0、venv 依赖验证通过（`ok 3.2.0 2.0.1`）、9 个关键文件哈希与仓库一致、`config.local.json` 保留；安装后 `modgen ui/world/logs/run --help` + `mwctl ensure-play --help` 均 exit 0；`vdesk.py status` 无残留会话。**游戏内实机验证仍未做**（本轮没有启动游戏，待下次实机时按 `references\NOTES.md` ㉘ 待真机清单复核）。

## 2027-01-01 更新（㉗：1.4.0 — 测试模组 + 聊天联动契约 + `modgen chat` + UI 回调证实 + OCR 修复）

1. **测试模组 `modgen\testmod.lua`**（组件名 `mwtest`）：注册 10 个游戏事件（`PlayerClickBlock` / `PlayerUseItem` / `BlockPlaceBy` / `UIButtonClick` / `UIBtnClick` / `UIButtonTouchBegin/End` / `UIButtonLongPress` / `UIGridClick` / `WeatherChanged`），把事件打印成 `[MWTEST] EV …`；同时提供聊天指令：`ping` / `echo` / `sky [size] [height]`（高空造平台并传送）/ `time <h>` / `weather <g> <id>` / `moblock on|off`（全 90 组刷怪权重清零/恢复）/ `tp` 等。部署：`modgen run --script <PKG>\modgen\testmod.lua --name mwtest --keep-playing --log-tag MWTEST`。
2. **聊天联动契约 `tools\chat_contract.py`**：请求 `mw <seq> <cmd> [args...]`，seq 与数字参数用字母代数字（`0=a…9=j -=k .=l`，规避联机聊天数字拦截）；应答 `[MWTEST] RSP <seq> OK k=~v …` / `ERR <msg>`（`~` 前缀为数字）；`encode/decode/parse` 子命令 + `tests\test_chat_contract.py` 9 项单测。
3. **`modgen chat <cmd> [args...] [--seq N] [--timeout 8.0] [--dry-run]`**：一条命令完成「编码 → 进聊天框发送（`mwctl send-chat`）→ 轮询日志等 `[MWTEST] RSP <seq>` → 解码」，返回 `ok/seq/chat/send/status/data/raw/error`；真机实测 `ping` / `echo hi` / `time 23` 往返通过。
4. **`modgen run --log-tag TAG`（可多次）+ `pick_component_entries()`**：脚本 `print` 的日志在 `read_debug_log` 里被归到 `cmpid=system` 组，以前按组件 id 过滤抓不到 → 现在可按日志标签子串匹配；`tests\test_modgen_logfilter.py` 6 项单测。
5. **1.4.0 八项候选真机验证**（详见 `references\NOTES.md` ㉗）：① UGC 全量扫描 21 命名空间、编辑器态/试玩态逐字节一致、试玩态 2.37 s；② 耗时打点：单条 lua/日志查询百毫秒级，慢在进试玩/切世界（秒~几十秒）；③ 编辑器态 `exec_lua(mode=ugc)` 可跑（`GetAimPos`=nil、`GetGameMode`=4）；④ 单机聊天 6 条（含 `abc123`/`12345`/`一二三`）全部原样抵达，**未复现数字拦截**（联机链路未测）；⑤ 测试模组部署 + 聊天往返通；⑥ 高空平台/视角/`PlayerClickBlock` 回执 ✅、`play_cursor` 态按 `mwctl key esc` 回准星；⑦ 契约种子（工具 + 单测 + 模组三处一致）；⑧ `SetHours` / `SetTimeVanishingSpeed(0)` 冻时间、`SetGroupWeather`（1..6 有效）、`SetWorldCreateMobRule` 权重清零锁刷怪并可恢复。
6. **UI 回调（缺口2）证实**：官方 UI 编辑器「脚本」按钮自动创建的 ScriptDev（`scope=ui`，绑定 UI 工程）里 `self:AddTriggerEvent(TriggerEvent.UIButtonClick, fn)`，用 `fgui act op=click` 点按钮即可触发 → 日志 `[MWTEST] EV UIButtonClick … eventType=UI.Button.NewClick`；注意 MCP 直建 ScriptDev 不绑 UI 不会跑，VisualCode 窗开着会自动保存覆盖 MCP 写入（先关窗再 `ui-script save`）。**⚠ v1.5.0 实测更正：该顶栏「脚本」按钮会拉起 VisualCode 导致 minigameapp 未响应/mwrc 断开，禁止再点；见 ㉘。**
7. **OCR 修复（`scripts\ocr.ps1` + `ocr_winrt.cs` + `mwctl.py`）**：本机 `powershell.exe` 被 IFEO 重定向到 PowerShell 7 时 WinRT 类型字面量报 `Unable to find type [Windows.Storage.StorageFile, …]` → `ocr.ps1` 自动回退：用 .NET Framework 4.x `csc.exe` 把同目录 `ocr_winrt.cs` 现场编译到 `%TEMP%\mwce_ocr\ocr_winrt_<hash>.exe` 再识别（输出格式不变，`-Boxes` 一致）；`mwctl.py` 改用 Windows PowerShell 绝对路径（避免 python subprocess 把 `powershell` 解析到 pwsh 7 报 rc=64）。已用主菜单底片验证 plain 13 行 / `-Boxes` 159 行。
8. 单测合计 24 项：`tests\test_runlog.py`(9) + `tests\test_chat_contract.py`(9) + `tests\test_modgen_logfilter.py`(6)。版本：`installer\build.ps1` 默认 `-Version 1.4.0`、`installer\mwce.iss` `MyAppVersion "1.4.0"`。
9. **收尾修复**：① 监视窗小尾巴：输入框/提示标签按窗口宽度重排，接管闲置退出阈值支持 `MWCE_TAKEOVER_IDLE_MIN`（默认 10 分钟，>0；测试可用 0.05 分钟快速验证）；② `mwctl state` 新增 `loading` 状态并标定加载画面（进度条/白屏/「检查配置中」「正在更新」），不再误判 `main_menu`；③ `modgen_test` 测试世界残留清空并保存重载持久化（`modgen state` count=0 / `modgen ui list` total=0）；④ 联机链路聊天数字拦截仍**未验证**（本机单账号无第二客户端/房间；单机含数字原样抵达已验）。
10. 安装包：`dist\MWCE-Setup-1.4.0.exe`（3.06 MB，2027-01-01 构建；SHA256 记在该次 git 提交说明里——文档进包不能自指）；已静默覆盖安装并核对 10 个关键文件哈希与仓库一致、`config.local.json` 保留，新装文件 `vdesk.py restart → status → stop` 冒烟通过（session 10 起来又注销，之后手动结束仍驻留的监视窗进程）。

## 已知限制 / 注意

- `modgen.py` 的默认世界 owid **不再写死**：读 `config.local.json` 的 `owid` 或环境变量 `MWCE_OWID`（见「配置」）→ 没配会报错给指引；单次可用 `--owid N` 覆盖
- `minidive` 路径同样走 `config.local.json` 的 `minidive_root` / 环境变量 `MINIDIVE_ROOT`（只有 `modgen world …` 需要）；`modgen/minidive_link.py`、`tools/minidive_*.py` 已统一走 `modgen/mwce_config.py`
- `third_party\mwrc-main\config.json` 与 `inject\mwrc_connect.json` 里的 token 是一对（127.0.0.1 本地回环用）；仓库里是占位符 `CHANGE_ME_MWRC_TOKEN` —— **安装向导会自动生成随机 token 并同步两处 + `%USERPROFILE%\mwrc_inject\mwrc_connect.json`**；手动装就自己把两处改成同一个随机串（`inject\mwrc_connect.json` 里的 `script` 指向注入目录的 `inject.lua`）
- 安装包需要管理员权限（`PrivilegesRequired=admin`），而默认安装目录在 `%LOCALAPPDATA%\Programs\MWCE`：同一账户 UAC 提权时 `{localappdata}` 仍是你的目录；若用**另一个管理员账户**去批准 UAC，会装到那个管理员的 `%LOCALAPPDATA%` 下（尽量避免）
- 空密码电脑的虚拟桌面（`vdesk_blank_password` + `HKLM\SYSTEM\CurrentControlSet\Control\Lsa\LimitBlankPasswordUse=0`）2027-01-01 已真机实测可用（start/restart 自动登录子会话）；仍属实验性且有安全风险（等价于放开空密码网络/回环登录），推荐给 Windows 账户设密码 + `vdesk.py set-password`
- 开发机的 `decrypted/`（183MB 反编译产物）与 `.venv`（83MB）**未进包**；要研究游戏源码自己解包（`tools\mw_pc_*.py`）
- 游玩/发布链：`modpack create` 只产 `.mod` 文件；**AI 不自动发布**——正式发布由用户在游戏里走「发布」UI + 审核（步骤见 `references/NOTES.md` ⑪）
- 操作日志悬浮窗需要 PowerShell + WinForms（Windows 自带），`actlog_viewer.ps1` 必须存为 UTF-8 BOM
- **1.2.0 的 `modgen world aim` / `world click-block` 已真机实测**（冰封末日世界试玩态：aim 命中、click-block 日志断言通过、转偏后 2 轮收敛）；两者**必须在试玩·准星模式**（`mwctl info` 的 state=`play`、captured=True）里用——编辑器态 `Player:GetAimPos` 为空 → 返回 `ok:false` + hint；先 `--dry-run` 可只看实况角度/第一轮像素。1.1.0 的 `run --keep-pos` / `modgen logs` 仍按反馈文档实测数据实现（`modgen logs` 已在 1.2.0 真机用到）。`mwctl ocr-roi` / `snap` 有 mock 单测，OCR 走本机 Windows OCR（`ocr.ps1`）
- **升级安装前先停 mwrc**：若 11460 上还挂着旧的 `mwrc.exe`（从安装目录 `.venv` 起的），安装器的 `pip install -e` 在替换 `mwrc.exe` 时会报 `WinError 32 被占用` → `mwrc-console` 被卸成半截（`venv 依赖验证失败` WARN）。覆盖安装前先结束 mwrc 进程可避免；已经踩坑就按 `references\NOTES.md` ㉔ 的修复命令重装 venv 依赖
---

## 构建安装包（开发者）

```powershell
# 依赖 Inno Setup 6（一次）：winget install -e --id JRSoftware.InnoSetup
powershell -ExecutionPolicy Bypass -File installer\build.ps1                 # → dist\MWCE-Setup-1.14.2.exe
powershell -ExecutionPolicy Bypass -File installer\build.ps1 -Version 1.14.2  # 改版本号
```

- `installer\build.ps1` 会：把 `installer\*.ps1` 与 `mwce.iss` 统一转 **UTF-8 with BOM**（Windows PowerShell 5.1 读中文需要）→ 用 PS 5.1 语法解析器自检 3 个 ps1 → `robocopy` 把仓库 stage 到 `installer\build\stage`（排除 `.git / dist / installer / build / decrypted / venv / .venv / __pycache__ / logs / node_modules`、`config.local.json / *.pyc / *.log`）→ 安全检查（stage 里出现 `config.local.json` 或 `vdesk_password_dpapi` 密文直接拒绝打包）→ 调 `ISCC.exe` 编译 → 打印大小 + SHA256。
- 安装包文件：
  - `installer\mwce.iss` — Inno 脚本：向导页（目录 / 迷你世界目录 / owid / Python / 密码）、任务、开始菜单与桌面快捷方式、`ssPostInstall` 调配置脚本、卸载勾选窗与 `DelTree`
  - `installer\install_config.ps1` — 安装后环境配置脚本（见上）
  - `installer\uninstall_cleanup.ps1` — 卸载勾选窗 + 清理脚本（`-Silent` = 全删；`-Keep config,inject,skills,shortcuts` 仅调试）
  - `installer\detect_gamedir.ps1` — 探测迷你世界目录（运行中进程 → 卸载注册表）预填向导
  - `installer\ChineseSimplified.isl` — 简体中文语言文件（社区翻译，适配 Inno 6.5+；官方 Inno 安装目录不带中文）
- 产物 `dist\` 与 `installer\build\` 已进 `.gitignore`，不入库。

---

## 上游项目与致谢

MWCE 站在这些项目的肩膀上：

- **mwrc**（https://github.com/ReYueY1ng/mwrc ，MIT，© ReYueY1ng）—— 注入服务端、游戏内客户端脚本 `MWRCClient.lua`（`inject/inject.lua` 即其生成的副本）与上游注入器源码（`lua_injector/`）；`InjectorAPC.exe / MwrcLoader_mm.dll` 是在其 loader 基础上适配腾讯 ACE 的手动映射 + QueueUserAPC 改版。
- **miniworld-mcp**（https://github.com/ReYueY1ng/mwrc-plugins ，同作者 mwrc 插件仓库，MIT）—— 把迷你世界 UGC 3.0 编辑器包装成 41 个 MCP 工具（`exec_lua` / `read_debug_log` / `create_prefab` …），`contract/official_catalog.json` 为从游戏客户端导出的 API 目录；本仓库 `third_party/miniworld-mcp-main` 即其副本。
- **minidive3.0mcp**（第三方本地发布包，`release-manifest.json` 标 `release_name=minidive3.0mcp / release_version=3.0.0`，无公开仓库链接）—— 世界存档读写 / 玩家坐标数据通道（`modgen world …` 使用）。

其余（modgen / mwctl / vdesk / actlog / 安装器 / 相机准星等 UGC API 真机实测）为本项目自研。

## 开源协议

- 本项目（迷你造物引擎 MWCE）：MIT，见 `LICENSE`
- `third_party/mwrc-main`、`third_party/miniworld-mcp-main`（含 `third_party/mwrc-main/plugins/miniworld-mcp`）：版权归各自作者，按其目录内 `LICENSE` 执行
- 仓库地址：https://github.com/ROY66694/miniworld-ce
