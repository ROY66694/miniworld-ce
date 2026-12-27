# mwrc × miniworld-mcp 接入说明（Windows 本机 · 迷你世界 1.61）

2026-12-25 打通并实测。这条路替代了旧 `mwctl.py` 的 OCR+坐标点击。

## 一、链路

```
mw.py (MCP client, streamable HTTP)
   ↓  http://127.0.0.1:11460/mcp        ← miniworld-mcp 插件 (41 个工具)
mwrc 服务端 (mwrc.exe --no-hotreload)   ← WebSocket 127.0.0.1:11455，带 token
   ↓  WebSocket
MiniGameApp.exe 里的 MWRCClient.lua     ← 由 MwrcLoader 注入，挂在游戏自己的 lua_State 上
```

注入被腾讯 ACE (`ACE-Base64.dll`) 拦截：`LoadLibraryW` / `LdrLoadDll` / `CreateRemoteThread`
都返回哨兵 `0xDEADC0DE`。可行路线（已通）：

1. `%USERPROFILE%\mwrc_inject\InjectorAPC.exe <pid> %USERPROFILE%\mwrc_inject\MwrcLoader_mm.dll --alert`
   - 手动映射 PE（重定位/导入表/DllMain 参数），再对目标进程全部线程 `QueueUserAPC(stub)` + `NtAlertThread`
   - `MwrcLoader_mm.dll` 是打过补丁的 loader：源码 `%USERPROFILE%\mwrc_build\src\src\loader\dllmain.cpp`，
     编译期 `MWRC_FALLBACK_DIR` 写死成 `%USERPROFILE%\mwrc_inject\`（手动映射拿不到自身路径，靠它找
     `mwrc_connect.json` / `inject.lua` / `mwrc_loader.log`）
2. loader 只 hook `lua_pcall`（改 IAT）；等游戏执行脚本环境时，用 `luaL_loadbuffer` 把 `inject.lua`
   当 payload 跑掉，随后恢复 IAT（一次性）。
3. `inject.lua` = `third_party\mwrc-main\client\MWRCClient.lua` 的副本（82818 B）。它连上 11455，
   服务端 `[Init]` 后自动下发 miniworld-mcp 的 client.lua（846 KB）。

> 每次注入是一次性的：要重连就重新跑一遍 InjectorAPC（会映射到新基址，不影响旧映射）。

## 二、一键启动 / 常用命令

```powershell
# 启动 mwrc 服务端 + 检查/注入（已连接则直接通过）
powershell -ExecutionPolicy Bypass -File .\mwrc\start.ps1

$mw = '.\mwrc\mw.ps1'          # 所有命令的入口（内部用 mwrc 的 venv python 跑 mw.py）
& $mw ping
& $mw screen                    # 列出当前 FGUI 屏幕
& $mw find guide                # 按 name 子串找
& $mw find 知道啦 --by text      # 按 text 找
& $mw click m2_guide_bg_btn     # 找 + simulateClick（不抢真实鼠标）
& $mw act --path 1/2/9/1 --op click
& $mw act --path 1/2/10/5/6 --op set --text modgen_test   # GTextInput 双缓冲写入 + notify
& $mw snap --depth 8 --search 1/2
& $mw shot --out C:\temp\shot.png
& $mw lua 'return 1+1'          # exec_lua mode=ugc
& $mw luafile C:\temp\a.lua
& $mw call create_prefab source=empty name=xxx owid=<owid>
& $mw call exec_lua mode=global confirm=true code=...   # 还需服务端 env MINIWORLD_MCP_ALLOW_GLOBAL_EXEC=1
```

## 三、实测通过的入口流程（纯 API，无真实鼠标键盘）

| 步骤 | 操作 |
|---|---|
| 主页 | `1/0` HomePageAutoGen。有 8 个引导遮罩（`*_guide`，点击任意位置关闭）；`role_guide` 之外大多在屏幕外 |
| 我的游戏 | `click btn_myGame --path 1/0/15` → `NewArchiveLobbyMain` |
| 创建新世界 | 引导可能盖在上面（`guide_create/btn_createWorld` = `1/0/20/3`，`tip_guide_create/btn_guide_click` 要点掉再等它复原） → 点到真正的 `btn_createWorld` → `ChooseGameplayFrame` |
| 选创作工具 | `1/1/4/2`（GButton，text 创作工具，无 name） |
| 选 3.0 | `1/2/9/1`（ugc3，测试版）→ 切到 ParamFrame3 模板页（随机地形/平坦草地/…） |
| 地图名 | `1/2/10/5/6` nameEdit，`op=set --text 名字`（双缓冲+notify，返回 text_after 确认） |
| 开始创作 | `1/2/11` Start → 等 10~20s → `status detail=world` 看 mapid/owid |
| 初始化桥 | `init target=prefab owid=<owid>`（不带 owid 会 INVALID_PARAMS）。`skill_session` 报 `SkillConfigAssetService is not registered`，属部分成功，可忽略 |
| 预制体 | `list_prefabs owid=` → `create_prefab source=empty name=modgen_demo owid=` → 落盘 `%APPDATA%\miniworddata110\data\w<owid>\ugc\scene\prefabs\actor\<uuid>.uprefab` → `get_prefab_tree uuid=` |

## 四、本次产出（测试资产）

- 新地图 `modgen_test`，`owid = <owid>`（创作工具 3.0，随机地形模板）
- 预制体 `modgen_demo`，`uuid = r7_7723223649222384551_9328`，已保存，磁盘 751 B
  - 路径 `%APPDATA%\miniworddata110\data\w<owid>\ugc\scene\prefabs\actor\r7_7723223649222384551_9328.uprefab`
- 世界数据目录 `%APPDATA%\miniworddata110\data\w<owid>\`

## 五、坑 & 注意

- PowerShell 5.1 的 .ps1 含中文必须存成 **UTF-8 with BOM**，否则 parser 直接炸。
- PS 传 JSON 给 python 会被剥引号：`mw.py` 改用 `k=v` 或 `@file.json`。
- `fgui action=find` 返回的 `click_target` 才是 click 要用的对象；`hit x= y=` 用来探测"实际点到的节点"。
- `act op=click` 走 `InputProcessor:simulateClick`，**不移动真实鼠标**，和用户自己用鼠标不冲突。
- 引导层（`*_guide`）会吃掉/转移点击：先找 `*_guide` / `btn_guide_click` / `m2_guide_bg_btn` 点掉，再操作底下的按钮。
- `mwrc.exe --no-hotreload` 在无 TTY 下 console 命令不可用（日志照样写 `third_party\mwrc-main\logs\`）。
- 敏感文件：`%USERPROFILE%\mwrc_inject\mwrc_connect.json`、`third_party\mwrc-main\config.json` 含明文 token，
  **不要提交到 git / 发到群里**。
- **升级 / 换安装目录后先停旧 mwrc（MWCE 1.1.0 起 `start.ps1` 自动处理）**：11460 上若还挂着旧目录（或旧版本）起的 mwrc，`start.ps1` 会打印占用者（pid / 进程名 / 路径）：属于本安装目录就复用；**不属于本目录就默认 `Stop-Process -Force` 并用本目录的 mwrc 重启**（`-KeepForeign` 只提示不杀）。手动排查：`Get-NetTCPConnection -State Listen -LocalPort 11460 | Select OwningProcess` → `Get-CimInstance Win32_Process -Filter "ProcessId=<pid>"`。