# -*- coding: utf-8 -*-
"""MWCE 本机配置 —— 仓库里不写死任何个人路径 / 账号 / 世界 ID。

取值优先级：环境变量 > <PKG>/config.local.json（不进版本库） > 空（由调用方给出指引报错）
config.local.json 模板见仓库根目录 config.example.json：
    {"owid": 123456789,
     "game_dir": "D:\\\\...\\\\miniworldLauncher",
     "minidive_root": "D:\\\\...\\\\minidive3.0mcp"}

环境变量：MWCE_OWID · MWCE_GAME_DIR · MINIDIVE_ROOT · MINIDIVE_PY
"""
from __future__ import annotations

import json
import os
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
CONFIG_LOCAL = PKG_ROOT / "config.local.json"

OWID_HINT = ("未配置测试世界 owid：传 --owid N，或设环境变量 MWCE_OWID，"
             "或在 <PKG>/config.local.json 写 \"owid\": <你的测试世界 owid>（模板见 config.example.json）")
GAME_DIR_HINT = ("未配置迷你世界启动器目录：设环境变量 MWCE_GAME_DIR，"
                 "或在 <PKG>/config.local.json 写 \"game_dir\": \"...\\\\miniworldLauncher\"（目录里要有 MicroMiniNew.exe）")
MINIDIVE_HINT = ("未配置 minidive3.0mcp 路径：设环境变量 MINIDIVE_ROOT，"
                 "或在 <PKG>/config.local.json 写 \"minidive_root\": \"...\\\\minidive3.0mcp\"")


def load_local_config():
    """读 <PKG>/config.local.json；不存在或坏了都返回 {}。"""
    try:
        if CONFIG_LOCAL.is_file():
            data = json.loads(CONFIG_LOCAL.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _pick(env_name, cfg_key):
    v = (os.environ.get(env_name) or "").strip()
    if v:
        return v
    v = load_local_config().get(cfg_key)
    if v is None:
        return ""
    return str(v).strip()


def default_owid():
    """默认测试世界 owid；未配置返回 0。"""
    v = _pick("MWCE_OWID", "owid")
    try:
        return int(v) if v else 0
    except ValueError:
        return 0


def game_dir():
    """迷你世界启动器目录（含 MicroMiniNew.exe）；未配置返回 None。"""
    v = _pick("MWCE_GAME_DIR", "game_dir")
    return Path(v) if v else None


def game_exe():
    """启动器 exe 完整路径；未配置返回 None。"""
    d = game_dir()
    if not d:
        return None
    for name in ("MicroMiniNew.exe", "miniworldLauncher.exe"):
        if (d / name).is_file():
            return d / name
    return d / "MicroMiniNew.exe"


def minidive_root():
    """minidive3.0mcp 项目根；未配置返回 None。"""
    v = _pick("MINIDIVE_ROOT", "minidive_root")
    return Path(v) if v else None


def minidive_py(root=None):
    """minidive 的 python（默认 <root>/.venv/Scripts/python.exe）；未配置返回 None。"""
    v = _pick("MINIDIVE_PY", "minidive_py")
    if v:
        return Path(v)
    root = root or minidive_root()
    return (Path(root) / ".venv" / "Scripts" / "python.exe") if root else None


def _truthy(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y", "是")
    return False


def require_vdesk():
    """是否强制要求 vdesk（没走虚拟桌面就拒绝在 Console 会话操作游戏）。

    优先级：环境变量 MWCE_REQUIRE_VDESK（1/0，空=未设）> config.local.json 的 "vdesk" 布尔值 > False。
    安装向导勾了「在虚拟桌面（vdesk）里开发模组」会把 "vdesk": true 写进 config.local.json。
    """
    env = (os.environ.get("MWCE_REQUIRE_VDESK") or "").strip()
    if env != "":
        return env == "1"
    return _truthy(load_local_config().get("vdesk"))


def show_actlog():
    """config.local.json 的 "show_actlog": true → modgen 启动时自动拉起置顶日志悬浮窗（已在跑就不重复开）。"""
    env = (os.environ.get("MWCE_SHOW_ACTLOG") or "").strip()
    if env != "":
        return env == "1"
    return _truthy(load_local_config().get("show_actlog"))