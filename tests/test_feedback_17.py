# -*- coding: utf-8 -*-
"""1.7.0 使用反馈单测（不连游戏，纯函数/合成图）：
连接失败结构化、world_list/lobby 识别、OCR 设计坐标↔click 一致、enter-world 短语、
play.shot 结构化字段、logs 0 匹配 hint、ui get --brief、start.ps1 -WaitForGame 提示。

    python tests/test_feedback_17.py -v
"""
import importlib.util
import json
import os
import sys
import types
import unittest

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODGEN_DIR = os.path.join(ROOT, "modgen")
SCRIPTS_DIR = os.path.join(ROOT, "scripts")


def _load_modgen():
    if "mcp" not in sys.modules:
        mcp = types.ModuleType("mcp")
        mcp.ClientSession = object
        mcp_client = types.ModuleType("mcp.client")
        mcp_sh = types.ModuleType("mcp.client.streamable_http")
        mcp_sh.streamablehttp_client = lambda *a, **k: None
        sys.modules["mcp"] = mcp
        sys.modules["mcp.client"] = mcp_client
        sys.modules["mcp.client.streamable_http"] = mcp_sh
    if MODGEN_DIR not in sys.path:
        sys.path.insert(0, MODGEN_DIR)
    p = os.path.join(MODGEN_DIR, "modgen.py")
    spec = importlib.util.spec_from_file_location("mwce_modgen_feedback17", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_mwctl():
    if SCRIPTS_DIR not in sys.path:
        sys.path.insert(0, SCRIPTS_DIR)
    p = os.path.join(SCRIPTS_DIR, "mwctl.py")
    spec = importlib.util.spec_from_file_location("mwce_mwctl_feedback17", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ref_geom(left=0, top=0, bx=8, by=31, k=1.0):
    cw, ch = int(1280 * k), int(720 * k)
    return {"left": left, "top": top, "bx": bx, "by": by, "k": k, "cw": cw, "ch": ch,
            "w": cw + 2 * bx, "h": ch + 2 * by, "ox": left + bx, "oy": top + by,
            "hwnd": 0, "iconic": False}


class Feedback17Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mg = _load_modgen()
        cls.mw = _load_mwctl()

    # ---- P0-1: 连接失败结构化 ----
    def test_not_connected_payload_from_exception_group(self):
        mg = self.mg

        class ConnectError(Exception):
            pass

        try:
            raise ExceptionGroup("unhandled errors in a TaskGroup", [ConnectError("All connection attempts failed")])
        except Exception as e:
            self.assertTrue(mg._is_connect_failure(e))
            out = mg._not_connected_result(e)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_connected")
        self.assertIn("mwrc\\start.ps1", out["error"])
        self.assertIn("游戏未注入", out["error"])
        self.assertIn("ConnectError", out["detail"])

    def test_connect_failure_from_cause_and_unrelated(self):
        mg = self.mg

        class ConnectError(Exception):
            pass

        try:
            try:
                raise ConnectError("dial tcp 127.0.0.1:11460: connectex: No connection could be made")
            except ConnectError as inner:
                raise RuntimeError("outer") from inner
        except Exception as e:
            self.assertTrue(mg._is_connect_failure(e))
        self.assertFalse(mg._is_connect_failure(ValueError("ordinary bug")))

    def test_connect_failure_toolerror_no_game_client(self):
        """真机实测：mwrc 在监听但游戏已退出/没注入时，不是 httpx ConnectError，而是
        ToolError exec_lua [TOOL_ERROR] No game client connected —— 也必须走结构化 JSON。"""
        mg = self.mg
        e = mg.ToolError("exec_lua", "TOOL_ERROR", "No game client connected")
        self.assertTrue(mg._is_connect_failure(e))
        out = mg._not_connected_result(e)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "not_connected")
        self.assertIn("No game client connected", out["detail"])

    # ---- P1-5: play.shot 结构化 ----
    def test_parse_json_output_with_prefix_noise(self):
        long_path = r"C:\Users\Roy\AppData\Local\Programs\MWCE\modgen\logs\snaps\20270101_190000_play_smoke.png"
        data = {"ok": True, "path": long_path, "w": 1296, "h": 759,
                "window_foreground": True, "frame_age_ms": 23, "captured_at": "2027-01-01 19:00:00"}
        parsed = self.mg._parse_json_output("[vdesk] forwarded\n" + json.dumps(data))
        self.assertEqual(parsed["path"], long_path)
        shot = self.mg._play_shot_payload("play_smoke", True, parsed, None)
        self.assertTrue(shot["ok"])
        self.assertEqual(shot["path"], long_path)
        self.assertEqual(shot["tag"], "play_smoke")
        self.assertEqual(shot["width"], 1296)
        self.assertEqual(shot["height"], 759)
        self.assertTrue(shot["foreground"])
        self.assertEqual(shot["frame_age_ms"], 23)
        self.assertNotIn("detail", shot)

    def test_play_shot_payload_failure_has_error(self):
        shot = self.mg._play_shot_payload("x", False, None, "boom")
        self.assertFalse(shot["ok"])
        self.assertEqual(shot["tag"], "x")
        self.assertIn("boom", shot["error"])

    # ---- P1-7: logs --grep 0 匹配 hint ----
    def test_logs_grep_zero_hint(self):
        h = self.mg._LOGS_GREP_ZERO_HINT
        self.assertIn("聊天栏/Toast 不进入调试日志", h)
        self.assertIn("print", h)
        self.assertIn("Chat:SendSystemMsg", h)

    # ---- P2-9: ui get --brief ----
    def test_ui_brief_node_only_requested_fields(self):
        r = {"result": {"id": "7720-9303_9", "attrs": {
            "_hasAutoSizeType": True, "autoSizeType": 3, "horizontalAlign": 1, "verticalAlign": 1,
            "text": "热量", "x": 12, "y": 34, "width": 100, "height": 30,
            "posXIsPer": False, "widthIsPer": False, "fontSize": 20, "outlineSize": 2,
            "relation": "x", "pivotX": 0.5, "name": "lbl_heat"}}}
        attrs = self.mg._ui_attrs_of(r)
        b = self.mg._ui_brief_node(r, attrs, "7720-9303_9", [])
        self.assertEqual(set(b.keys()), {"id", "text", "x", "y", "width", "height",
                                         "autoSizeType", "horizontalAlign", "verticalAlign", "warnings"})
        self.assertEqual(b["id"], "7720-9303_9")
        self.assertEqual(b["text"], "热量")
        self.assertEqual((b["x"], b["y"], b["width"], b["height"]), (12, 34, 100, 30))
        self.assertEqual(b["autoSizeType"], 3)
        self.assertEqual(b["horizontalAlign"], 1)
        self.assertEqual(b["verticalAlign"], 1)
        self.assertEqual(b["warnings"], [])

    # ---- P0-2: world_list / lobby 识别 ----
    def test_world_list_art_synthetic(self):
        mw = self.mw
        g = _ref_geom()
        im = Image.new("RGB", (1296, 759), (10, 20, 40))
        for x in (1020, 1040, 1160, 1180):
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    im.putpixel((x + dx, 74 + dy), (52, 214, 180))
        self.assertTrue(mw._world_list_art(im, g))
        self.assertEqual(mw.classify(im, False, g), "world_list")
        dark = Image.new("RGB", (1296, 759), (10, 20, 40))
        self.assertFalse(mw._world_list_art(dark, g))

    def test_lobby_art_synthetic(self):
        mw = self.mw
        g = _ref_geom()
        im = Image.new("RGB", (1296, 759), (10, 20, 40))
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                im.putpixel((600 + dx, 500 + dy), (60, 220, 250))
                im.putpixel((1100 + dx, 70 + dy), (236, 204, 132))
        self.assertTrue(mw._lobby_art(im, g))
        self.assertEqual(mw.classify(im, False, g), "main_menu")

    def test_world_list_real_snapshots_if_present(self):
        base = r"C:\Users\Roy\AppData\Local\Programs\MWCE\modgen\logs\snaps"
        nav2 = os.path.join(base, "20270101_172840_nav2.png")
        nav1 = os.path.join(base, "20270101_172818_nav1.png")
        if not (os.path.isfile(nav2) and os.path.isfile(nav1)):
            self.skipTest("historical snapshots not available")
        g = _ref_geom()
        self.assertEqual(self.mw.classify(Image.open(nav2).convert("RGB"), False, g), "world_list")
        self.assertEqual(self.mw.classify(Image.open(nav1).convert("RGB"), False, g), "main_menu")

    def test_ocr_loose_world_name_matching(self):
        """v1.7.0：OCR 把 modgen_test 读成 modgen test、把 冰封末日mod 读成 冰封末日m 时仍能命中。"""
        mw = self.mw
        self.assertEqual(mw._compact_text("modgen_test"), "MODGENTEST")
        self.assertEqual(mw._compact_text("冰封末日mod"), "冰封末日MOD")
        nav2 = r"C:\Users\Roy\AppData\Local\Programs\MWCE\modgen\logs\snaps\20270101_172840_nav2.png"
        if not os.path.isfile(nav2):
            self.skipTest("historical world_list snapshot not available")
        g = _ref_geom()
        img = Image.open(nav2).convert("RGB")
        h1 = mw.find_text_all("modgen_test", img, g)
        self.assertTrue(h1)
        self.assertTrue(h1[0].get("loose"))
        h2 = mw.find_text_all("冰封末日mod", img, g)
        self.assertTrue(h2)
        self.assertTrue(h2[0].get("loose"))
        self.assertGreaterEqual(h2[0].get("loose_ratio", 0), 0.75)

    # ---- P0-3: OCR 设计坐标 ↔ click 坐标一致 ----
    def test_design_from_img_roundtrip(self):
        mw = self.mw
        for k, bx, by in ((1.0, 8, 31), (1.3, 12, 40), (0.75, 6, 23)):
            g = _ref_geom(left=100, top=200, bx=bx, by=by, k=k)
            for dx0, dy0 in ((702, 588), (795, 300), (100, 48)):
                cx = bx + (dx0 - mw.REF_BX) * k
                cy = by + (dy0 - mw.REF_BY) * k
                dx, dy = mw._design_from_img(cx, cy, g, k)
                self.assertEqual((dx, dy), (dx0, dy0))
                sx, sy = g["left"] + int(round(cx)), g["top"] + int(round(cy))
                sx2, sy2 = mw.design_to_screen(dx, dy, "lt", g)
                self.assertLessEqual(abs(sx2 - sx), 1)
                self.assertLessEqual(abs(sy2 - sy), 1)

    def test_hit_design_coords_roundtrip_to_click_screen(self):
        mw = self.mw
        for k, bx, by in ((1.0, 8, 31), (1.3, 12, 40)):
            g = _ref_geom(left=100, top=200, bx=bx, by=by, k=k)
            dx0, dy0 = 702, 588
            cx = bx + (dx0 - mw.REF_BX) * k
            cy = by + (dy0 - mw.REF_BY) * k
            ln = {"text": "编辑模式", "x": cx - 30, "y": cy - 15, "w": 60, "h": 30}
            hit = mw._hit_from_line(ln, 0, "编辑模式", g, k)
            self.assertLessEqual(abs(hit["dx"] - dx0), 1)
            self.assertLessEqual(abs(hit["dy"] - dy0), 1)
            sx2, sy2 = mw.design_to_screen(hit["dx"], hit["dy"], "lt", g)
            self.assertLessEqual(abs(sx2 - hit["sx"]), 1)
            self.assertLessEqual(abs(sy2 - hit["sy"]), 1)

    # ---- P0-4: 短语/规划 ----
    def test_phrases_and_plan_request_include_navigation(self):
        mw = self.mw
        self.assertIn("进入游戏", mw.PHRASES)
        self.assertIn("开始游戏", mw.PHRASES)
        plan, _notes = mw.plan_request("进入游戏")
        self.assertEqual(plan, ["进入游戏"])
        plan2, _notes2 = mw.plan_request("开始游戏")
        self.assertEqual(plan2, ["开始游戏"])
        self.assertTrue(callable(getattr(mw, "cmd_enter_world", None)))

    # ---- P2-10: start.ps1 提示 / -WaitForGame ----
    def test_start_ps1_wait_for_game_and_hint(self):
        p = os.path.join(ROOT, "mwrc", "start.ps1")
        txt = open(p, encoding="utf-8-sig").read()
        self.assertIn("[switch]$WaitForGame", txt)
        self.assertIn("-WaitForGameSec", txt)
        self.assertIn("mwrc 服务已经启动", txt)
        self.assertIn("启动游戏并进入世界后再运行一次本脚本完成注入", txt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
