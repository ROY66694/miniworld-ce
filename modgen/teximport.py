# -*- coding: utf-8 -*-
"""teximport.py — 迷你世界 贴图导入（预制体编辑器 UI 自动化 + Win32 原生文件框）。

被 modgen.py 的 `texture import` 子命令调用，不单独运行。

流程（编辑器主界面出发）:
  btn_reslib → 资源库 ResourceFrameAutoGen
  → 新增 m2_addResBtn → ResourceButtonListWindowAutoGen
  → 创建资源 → ResourceItemListWindowAutoGen → 自定义方块 → m2_confirmBtn
      → 新建 prefab + 自动打开预制体编辑器 ComponentParamAutoGen
  → param_Model_materialGroup 行按钮 → level2 → iconBtn
      → 方块材质选择器 UGCSelectorMainAutoGen
  → 「自定义」分类 → 「新建」格 → Windows 原生「打开」框(#32770)
      → windialog.ps1 填 PNG 路径（不抢鼠标键盘）
  → 「导入图片」命名框 → 确认 → 选择器出现「图片N_1 审核中」tile → 点它应用
  → 关选择器 → prefab_session save → get_prefab_tree 回读 Model.materialGroup[0].value.material

已知坑:
  * 点「新建」那一次 fgui 调用必然被原生模态框卡死（MCP 超时），要 catch 住继续走。
  * 原生框关闭后桥接 ~2~8 秒才恢复，之后所有 fgui 调用用 _wait_until 重试。
  * 只接受 128x128 或 256x256 的 PNG（这里提前校验，省得弹「上传失败」框）。
"""
from __future__ import annotations

import asyncio
import json
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WINDIALOG = os.path.join(HERE, "windialog.ps1")

# 注意：不能直接写 "powershell" —— 这台机器 PATH 上 python subprocess 解析到的可能是 pwsh 7
# （参数集不同，直接报 usage），所以固定用 Windows PowerShell 5.1 的绝对路径（windialog.ps1 用 Add-Type C# 也依赖 5.1）
PS_EXE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
if not os.path.isfile(PS_EXE):
    PS_EXE = "powershell"

# ---- global-lua 探针/兜底 ----
# 当前 SceneProjectMgr 的 curProject 是不是 prefab（是的话「创建资源」会被 GetS(307282)「不可重复打开预制编辑界面」拦截）
LUA_PROBE_PREFAB = r'''
local ok, m = pcall(GetInst, "SceneProjectMgr")
if not ok or not m then return "nop" end
local ok2, p = pcall(function() return m:GetCurProject() end)
if not ok2 or not p then return "noproj" end
local ok3, r = pcall(function() return GetInst("SceneTreeInterface"):IsScenePrefab(p) end)
if not ok3 then return "err" end
return tostring(r == true)
'''

# 退出残留的 prefab 编辑态（UGCCommon:ExitPrefabEditScene → SceneEditorMainframe:BackActionCall）
LUA_EXIT_PREFAB = r'''
local f = GetInst or UGCGetInst
local ok, e = pcall(function() f("UGCCommon"):ExitPrefabEditScene(true) end)
return tostring(ok) .. "|" .. tostring(e)
'''

# 联机时点「新增」会被「联机时无法新增资源」拦截 → 直接 OpenUI 拉出新增窗（ResourceButtonListWindow）
LUA_OPEN_RES_BTNLIST = r'''
local f = GetInst or UGCGetInst
local ok, e = pcall(function()
  f("UGCCommon"):OpenUI("ResourceButtonListWindow", "miniui/miniworld/ugc_resource", "ResourceButtonListWindowAutoGen", {createSource="top_add", windowType=1})
end)
return tostring(ok) .. "|" .. tostring(e)
'''


def log(*a):
    print("[tex]", *a, file=sys.stderr, flush=True)


class TexError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# 低层 fgui 小工具
# --------------------------------------------------------------------------- #
async def _find(b, **kw):
    d = await b.fgui(action="find", limit=100, **kw)
    return d.get("matches") or []


async def _snap(b, base=None, max_depth=16, max_nodes=4000):
    a = {"action": "snapshot", "max_depth": max_depth, "max_nodes": max_nodes}
    if base:
        a["ref"] = {"path": base}
    d = await b.fgui(**a)
    return d.get("nodes") or []


async def _click_path(b, path):
    return await b.fgui(action="act", op="click", target={"path": path})


async def _wait_until(fn, timeout, what, interval=0.35):
    t0 = time.time()
    err = None
    while time.time() - t0 < timeout:
        try:
            r = await fn()
        except Exception as e:  # 桥接暂时断开（原生框阻塞）等
            err = e
            r = None
        if r:
            return r
        await asyncio.sleep(interval)
    raise TexError("等待超时: %s (%.0fs)%s" % (
        what, timeout, ("，last_err=" + str(err)[:200]) if err else ""))


def _area(n):
    r = n.get("rect") or {}
    return (r.get("w") or 0) * (r.get("h") or 0)


def _pick_button(ms, want=None):
    """从 find 结果里挑最像「可点按钮」的那个。want=期望的精确文本时优先精确匹配。"""
    def score(m):
        s = 0
        cls = m.get("cls") or ""
        if cls.endswith("GButton"):
            s += 10
        elif cls.endswith("GBasicTextField") or cls.endswith("GRichTextField"):
            s += 2
        elif cls.endswith("GList") or cls.endswith("GComponent"):
            s -= 5
        if m.get("visible"):
            s += 2
        if m.get("touchable"):
            s += 1
        s += min(3, (m.get("path") or "").count("/") // 2)
        if want:
            t = str(m.get("text") or "")
            if t == want:
                s += 8
            elif t.startswith(want):
                s -= 4          # 「创建资源」vs「创建资源包」：前缀多字的是别的按钮
            if "m2_btnList" in (m.get("name_path") or "") or "m2_itemList" in (m.get("name_path") or ""):
                s += 3
        return s
    return sorted(ms, key=score, reverse=True)[0]


async def _list_prefabs(b, owid):
    r = await b.call("list_prefabs", {"owid": owid})
    return r.get("prefabs") or []


def _collect_texts(nodes):
    return [str(n.get("text") or "") for n in nodes if n.get("text")]


def _find_materials(obj, out=None):
    """递归找出 prefab tree 里所有 material 字段的 value。"""
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "material" and isinstance(v, dict) and isinstance(v.get("value"), str):
                out.append(v["value"])
            else:
                _find_materials(v, out)
    elif isinstance(obj, list):
        for it in obj:
            _find_materials(it, out)
    return out


# --------------------------------------------------------------------------- #
# windialog.ps1 驱动
# --------------------------------------------------------------------------- #
def _run_windialog(mode="fill", png=None, timeout=25.0):
    """循环调 windialog.ps1 直到找到 #32770 对话框并填完（或超时抛错）。"""
    t0 = time.time()
    last = ""
    while time.time() - t0 < timeout:
        cmd = [PS_EXE, "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-File", WINDIALOG, "-Mode", mode]
        if png:
            cmd += ["-Text", png]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=40)
            out = (p.stdout or "") + (p.stderr or "")
        except Exception as e:
            out = "EXC " + str(e)
        last = out.strip()
        if mode == "fill" and ("clicked" in last or "sent IDOK" in last):
            return last.replace("\r", "").replace("\n", " | ")
        if mode == "dump" and "DLG=" in last and "dumped lines" in last:
            return last.replace("\r", "").replace("\n", " | ")
        time.sleep(0.8)
    raise TexError("windialog(%s) 超时未完成: %s" % (mode, last[:300]))


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
async def import_texture(b, png, *, owid, do_save=True, close_ui=True):
    steps = []
    t0 = time.time()

    def note(s):
        steps.append(s)
        log(s)

    try:
        png = os.path.abspath(png)
        if not os.path.isfile(png):
            raise TexError("找不到 PNG: " + png)
        with open(png, "rb") as f:
            head = f.read(24)
        if head[:8] != b"\x89PNG\r\n\x1a\n":
            raise TexError("不是 PNG 文件: " + png)
        w, h = struct.unpack(">II", head[16:24])
        if (w, h) not in ((128, 128), (256, 256)):
            raise TexError("贴图必须 128x128 或 256x256，当前 %dx%d" % (w, h))
        note("png=%s (%dx%d)" % (os.path.basename(png), w, h))

        # 记下现有 prefab（稍后用 diff 认出新 prefab 的 uuid）
        before_uuids = set()
        try:
            before_uuids = {p.get("uuid") for p in await _list_prefabs(b, owid) if p.get("uuid")}
        except Exception as e:
            note("list_prefabs(before) 失败(忽略): %s" % str(e)[:120])
        note("prefab before=%d" % len(before_uuids))

        # ---- 0a. 清残留：上一轮若停在 prefab 编辑态 → 先退出，否则「创建资源」会被拦截 ----
        try:
            pr = (await b.lua(LUA_PROBE_PREFAB) or "").strip()
            if pr.lower().endswith("true"):
                er = (await b.lua(LUA_EXIT_PREFAB) or "").strip()
                note("检测到残留 prefab 编辑态 → ExitPrefabEditScene: %s" % er[:80])
                await asyncio.sleep(0.8)
            else:
                note("prefab 态探针: %s" % pr[:80])
        except Exception as e:
            note("prefab 态探针失败(忽略): %s" % str(e)[:120])

        # ---- 0. 打开资源库 ----
        ms = await _find(b, name="m2_addResBtn")
        if not ms:
            ms = await _find(b, name="btn_reslib")
            if not ms:
                raise TexError("找不到 btn_reslib（当前不在编辑器主界面？）")
            await _click_path(b, _pick_button(ms)["path"])
            note("click btn_reslib → %s" % _pick_button(ms)["path"])
            await _wait_until(lambda: _find(b, name="m2_addResBtn"), 20, "资源库窗口")
        note("资源库已开")

        # ---- 1. 新增 → 创建资源 → 模板窗（失败一次就 ExitPrefabEditScene 强退再重试） ----
        async def _open_template_window():
            ms = await _find(b, name="m2_addResBtn")
            await _click_path(b, _pick_button(ms)["path"])
            try:
                await _wait_until(lambda: _find(b, name="m2_btnList"), 8, "新增窗口")
            except TexError:
                note("新增窗口没出来（联机 mp!=0 时会被「联机时无法新增资源」拦截）→ OpenUI 兜底")
                await b.lua(LUA_OPEN_RES_BTNLIST)
                await _wait_until(lambda: _find(b, name="m2_btnList"), 10, "新增窗口(OpenUI)")
            note("新增窗口 open")
            ms = await _find(b, text="创建资源")
            await _click_path(b, _pick_button(ms, want="创建资源")["path"])
            await _wait_until(lambda: _find(b, name="m2_itemList"), 15, "模板窗 ResourceItemListWindow")

        try:
            await _open_template_window()
        except TexError as e1:
            note("第1次开模板窗失败(%s) → ExitPrefabEditScene 强退残留 prefab 态后重试" % str(e1)[:100])
            await b.lua(LUA_EXIT_PREFAB)
            await asyncio.sleep(1.2)
            await _open_template_window()
        note("模板窗 open")

        # ---- 2. 自定义方块 → 确认 → 预制体编辑器 ----
        ms = await _find(b, text="自定义方块")
        await _click_path(b, _pick_button(ms, want="自定义方块")["path"])
        note("选 自定义方块")
        await asyncio.sleep(0.4)
        ms = await _find(b, name="m2_confirmBtn")
        if not ms:
            ms = await _find(b, text="确认")
            await _click_path(b, _pick_button(ms, want="确认")["path"])
        else:
            await _click_path(b, _pick_button(ms)["path"])
        note("click 确认 → 新建 prefab")
        await _wait_until(lambda: _find(b, name="com_Model"), 25, "预制体编辑器 (com_Model)")
        note("预制体编辑器 open")

        # 认出新 prefab uuid
        uuid = None
        after = []
        try:
            # 新建后 list_prefabs 可能晚一拍才把新 prefab 注册进来 → 轮询最多 10s；
            # 还认不出就用 opened_in_ui（当前在编辑器里打开的那个）= 真值兜底，别瞎拿一个同名旧 prefab
            t0p = time.time()
            while time.time() - t0p < 10:
                after = await _list_prefabs(b, owid)
                newp = [p for p in after if p.get("uuid") not in before_uuids]
                if newp:
                    uuid = newp[0].get("uuid")
                    break
                await asyncio.sleep(0.4)
            if not uuid:
                op = [p for p in after if p.get("opened_in_ui")]
                if op:
                    uuid = op[0].get("uuid")
                    note("uuid 走 opened_in_ui 兜底")
            if not uuid:
                cand = [p for p in after if "自定义方块" in (p.get("name") or "")]
                if cand:
                    uuid = cand[0].get("uuid")
                    note("uuid 走 同名 兜底(危险)")
        except Exception as e:
            note("list_prefabs(after) 失败: %s" % str(e)[:120])
        note("new prefab uuid=%s" % uuid)

        # ---- 3. 材质行按钮 → level2 → iconBtn → 选择器 ----
        nodes = await _snap(b, "3/1", 16, 5000)
        mg = next((n for n in nodes if n.get("name") == "param_Model_materialGroup"), None)
        if not mg:
            raise TexError("预制体编辑器里找不到 param_Model_materialGroup")
        mg_abs = "3/1/" + str(mg.get("path") or "")
        sub = await _snap(b, mg_abs, 12, 1500)
        btns = [n for n in sub
                if (n.get("cls") or "").endswith("GButton")
                and n.get("touchable") and n.get("visible", True)]
        if not btns:
            raise TexError("materialGroup 子树里没有可点按钮")
        btns.sort(key=_area, reverse=True)
        pick = btns[0]
        note("materialGroup btns=%s → click %s" % (
            [(str(x.get("path")), x.get("name"), int(_area(x))) for x in btns[:4]],
            pick.get("path")))
        await _click_path(b, mg_abs + "/" + str(pick.get("path")))

        await _wait_until(lambda: _find(b, name="iconBtn"), 8, "level2 iconBtn")
        ms = await _find(b, name="iconBtn")
        # 注意：level1「模型」行和 level2「材质」行都有 iconBtn（同分，_pick_button 会打平选错）
        # → 必须按 name_path 过滤到 materialGroup 那个（level2）
        mat_btn = [m for m in ms if "materialGroup" in (m.get("name_path") or "")]
        if not mat_btn:
            mat_btn = [m for m in ms if (m.get("path") or "").startswith("3/1/5/4/")]
        if not mat_btn:
            raise TexError("找不到材质行的 iconBtn: %s" % [m.get("path") for m in ms])
        await _click_path(b, _pick_button(mat_btn)["path"])
        note("click iconBtn(材质行) → %s → 打开方块材质选择器" % _pick_button(mat_btn)["path"])
        await _wait_until(lambda: _find(b, name="typeList"), 12, "方块材质选择器")

        # ---- 4. 自定义分类 ----
        ms = await _find(b, text="自定义")
        cand = [m for m in ms if "typeList" in (m.get("name_path") or "")
                or (m.get("path") or "").startswith("3/2/")]
        if not cand:
            raise TexError("选择器里找不到「自定义」分类: %s" % [(m.get("path"), m.get("text")) for m in ms[:6]])
        chosen = _pick_button(cand, want="自定义")
        cpath = str(chosen.get("path") or "")
        if not (chosen.get("cls") or "").endswith("GButton"):
            # find 命中的往往是 typeList 项的 title 子文本 → 要点它的父 GButton
            cpath = cpath.rsplit("/", 1)[0]
        await _click_path(b, cpath)
        note("click 自定义分类 → %s" % cpath)
        await asyncio.sleep(0.5)

        # 记下点「新建」之前已有的 tile（后面要等"新"的那张出现，别点到旧图）
        pre_tiles = set()
        try:
            for n in await _snap(b, "3/2/1/2/9/0/1", 8, 600):
                t = str(n.get("text") or "")
                if t:
                    pre_tiles.add(t)
        except Exception:
            pass
        note("pre_tiles=%s" % sorted(pre_tiles)[:8])

        # ---- 5. 点「新建」→ 原生文件框 ----
        ms = await _find(b, text="新建")
        cand = [m for m in ms if (m.get("path") or "").startswith("3/2/")]
        if not cand:
            raise TexError("点完分类后没出现「新建」格: %s" % [(m.get("path"), m.get("text")) for m in ms[:8]])
        note("click 新建格 %s" % _pick_button(cand, want="新建")["path"])
        # 点「新建」会弹 Windows 原生 #32770 文件框 → fgui 调用被阻塞（最坏 180s 超时才返回）
        # → 点击丢到后台 task，本协程用 to_thread 立刻跑 windialog 填框，省掉整段等待
        click_task = asyncio.create_task(
            _click_path(b, _pick_button(cand, want="新建")["path"]))
        await asyncio.sleep(0.12)   # 让点击请求发出去
        wd = await asyncio.to_thread(_run_windialog, "fill", png, 25.0)
        note("windialog: " + wd[:200])
        try:
            await asyncio.wait_for(click_task, timeout=20)
            note("click 新建 → 返回（原生框关了）")
        except Exception as e:
            note("click 新建 task: %s" % type(e).__name__)

        # ---- 7. 等桥接恢复 & 命名框出现 ----
        await _wait_until(lambda: _find(b, name="comfirm"), 40, "导入图片命名框 (comfirm)")
        dlg = await _snap(b, "4", 8, 400)
        texts = _collect_texts(dlg)
        if any("上传失败" in t for t in texts):
            raise TexError("上传失败: " + " / ".join(t for t in texts if t)[:300])
        note("命名框 texts=%s" % [t for t in texts if t][:8])

        ms = await _find(b, name="comfirm")
        await _click_path(b, _pick_button(ms)["path"])
        note("click 确认(命名框)")
        await asyncio.sleep(0.8)

        # ---- 8. 等「新」tile 出现并点击应用 ----
        async def _rows():
            ns = await _snap(b, "3/2/1/2/9/0/1", 6, 400)
            rows = [n for n in ns if n.get("depth") == 1 and (n.get("cls") or "").endswith("GButton")]
            if len(rows) < 2:
                return None
            names = {str(x.get("text") or "") for x in ns if x.get("text")}
            if pre_tiles and not (names - pre_tiles):
                return None        # 新导入的那张还没出现在列表里
            return rows

        rows = await _wait_until(_rows, 20, "新贴图 tile 出现")
        note("tile rows=%d" % len(rows))

        # 优先点带「图片」文字且不在 pre_tiles 里的（= 刚导入的那张）
        ns2 = await _snap(b, "3/2/1/2/9/0/1", 8, 600)
        target_row = None
        for only_new in (True, False):
            for n in ns2:
                tx = str(n.get("text") or "")
                if "图片" not in tx:
                    continue
                if only_new and tx in pre_tiles:
                    continue
                p = str(n.get("path") or "")
                top = p.split("/")[0] if p else ""
                if top.isdigit():
                    target_row = top
                    note("tile 选中 %s (text=%s)" % (top, tx))
                    break
            if target_row:
                break
        if target_row is None:
            target_row = str(rows[-1].get("path") or "")
        await _click_path(b, "3/2/1/2/9/0/1/" + target_row)
        note("click tile row %s → 应用材质" % target_row)
        await asyncio.sleep(0.5)

        # ---- 9. 关选择器 ----
        ms = await _find(b, name="btnClose")
        sel_close = [m for m in ms if "UGCSelectorMain" in (m.get("name_path") or "")]
        if sel_close:
            await _click_path(b, sel_close[0]["path"])
            note("close selector")
            await asyncio.sleep(0.8)

        # ---- 10. save + 回读验证 ----
        saved = None
        if do_save and uuid:
            r = await b.call("prefab_session", {"action": "save", "uuid": uuid})
            saved = r.get("saved")
            note("prefab_session save → saved=%s bytes=%s" % (saved, r.get("bytes")))

        mats = []
        if uuid:
            try:
                tree = await b.call("get_prefab_tree", {"owid": owid, "uuid": uuid})
                mats = _find_materials(tree)
            except Exception as e:
                note("get_prefab_tree 失败: %s" % str(e)[:200])
        note("materials=%s" % mats)

        applied = any(m.startswith("8_s_") for m in mats)

        # ---- 11. 收尾：关预制体编辑器 + 关资源库 ----
        if close_ui:
            try:
                ms = await _find(b, name="btnClose")
                pf_close = [m for m in ms if "ComponentParamAutoGen" in (m.get("name_path") or "")]
                if pf_close:
                    await _click_path(b, pf_close[0]["path"])
                    note("close prefab editor")
                    await asyncio.sleep(0.6)
                ms = await _find(b, name="m2_closeBtn")
                cand = [m for m in ms if m.get("visible")]
                if cand:
                    await _click_path(b, cand[0]["path"])
                    note("close resource library")
            except Exception as e:
                note("收尾失败(忽略): %s" % str(e)[:120])

        return {
            "ok": bool(applied and (saved is not False)),
            "applied": applied,
            "prefab_uuid": uuid,
            "materials": mats,
            "saved": saved,
            "png": png,
            "steps": steps,
            "elapsed": round(time.time() - t0, 1),
        }
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "error_type": type(e).__name__,
            "png": png if isinstance(png, str) else str(png),
            "steps": steps,
            "elapsed": round(time.time() - t0, 1),
        }