#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""minidive3.0mcp 通用命令行调用器（stdio → server.py）。

用法（用 minidive3.0mcp 的 .venv python）：
  python minidive_mcp_call.py list [子串]                 # 列出工具（名字+首行描述）
  python minidive_mcp_call.py schema <tool>               # 看某工具输入 JSON Schema
  python minidive_mcp_call.py call <tool> '<json args>'   # 调一个工具
  python minidive_mcp_call.py call <tool> '<json>' --save-images DIR   # 把返回的图片存到 DIR
  python minidive_mcp_call.py call <tool> '<json>' --out FILE          # 完整结果写 JSON 文件

例：
  python minidive_mcp_call.py call search_block_catalog '{"query":"石头"}'
  python minidive_mcp_call.py call get_block_icon '{"query":224}' --save-images icons
"""
import asyncio
import base64
import json
import sys
import time
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "modgen"))
try:
    from actlog import log as _al
except Exception:
    def _al(*a, **k):
        return {}
import mwce_config as _cfg


def _paths():
    """minidive 根目录与 python：环境变量 MINIDIVE_ROOT / MINIDIVE_PY 或 <PKG>/config.local.json。"""
    root = _cfg.minidive_root()
    if not root:
        raise SystemExit(_cfg.MINIDIVE_HINT)
    return root, _cfg.minidive_py(root)


def _params():
    root, py = _paths()
    return StdioServerParameters(
        command=str(py),
        args=["-B", "-X", "utf8", "-u", str(root / "server.py")],
        cwd=str(root),
    )


async def _with_session(fn):
    async with stdio_client(_params()) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=90)) as session:
            await session.initialize()
            return await fn(session)


def _content_texts(res):
    return [c.text for c in res.content if getattr(c, "type", None) == "text"]


def _content_images(res):
    out = []
    for c in res.content:
        if getattr(c, "type", None) == "image":
            out.append((getattr(c, "mimeType", "image/png"), c.data))
    return out


async def cmd_list(session, args):
    t = await session.list_tools()
    sub = args[0].lower() if args else ""
    for tool in t.tools:
        if sub and sub not in tool.name.lower():
            continue
        desc = (tool.description or "").strip().split("\n")[0][:90]
        ro = ""
        if tool.annotations is not None:
            ro = " [readOnly]" if getattr(tool.annotations, "readOnlyHint", False) else " [write?]"
        print("%-34s %s%s" % (tool.name, desc, ro))
    print("total:", len(t.tools))


async def cmd_schema(session, args):
    name = args[0]
    t = await session.list_tools()
    for tool in t.tools:
        if tool.name == name:
            print(json.dumps(tool.inputSchema, ensure_ascii=False, indent=2))
            print("--- description ---")
            print(tool.description)
            return
    print("no such tool:", name)


async def cmd_call(session, args):
    name = args[0]
    args_json = args[1] if len(args) > 1 else "{}"
    payload = json.loads(args_json)

    save_dir = None
    out_file = None
    rest = args[2:]
    i = 0
    while i < len(rest):
        if rest[i] == "--save-images":
            save_dir = Path(rest[i + 1]); i += 2
        elif rest[i] == "--out":
            out_file = Path(rest[i + 1]); i += 2
        else:
            i += 1

    t0 = time.time()
    res = await session.call_tool(name, payload)
    texts = _content_texts(res)
    imgs = _content_images(res)
    print("isError=%s  (%.0fms)  images=%d" % (res.isError, (time.time() - t0) * 1000, len(imgs)))
    for tx in texts:
        print(tx[:8000])
    if res.structuredContent is not None and out_file:
        out_file.write_text(json.dumps(res.structuredContent, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[structuredContent -> %s]" % out_file)
    if save_dir and imgs:
        save_dir.mkdir(parents=True, exist_ok=True)
        for k, (mime, b64) in enumerate(imgs):
            ext = ".png" if "png" in mime else ".bin"
            p = save_dir / ("%s_%d%s" % (name, k, ext))
            p.write_bytes(base64.b64decode(b64))
            print("[saved %s]" % p)


def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    cmd = sys.argv[1]
    args = sys.argv[2:]
    t0 = time.time()
    try:
        if cmd == "list":
            asyncio.run(_with_session(lambda s: cmd_list(s, args)))
        elif cmd == "schema":
            asyncio.run(_with_session(lambda s: cmd_schema(s, args)))
        elif cmd == "call":
            asyncio.run(_with_session(lambda s: cmd_call(s, args)))
        else:
            print(__doc__); return 2
    except Exception as e:
        _al("minidive_mcp", sys.argv[1:], summary="minidive %s 异常: %s: %s" % (cmd, type(e).__name__, str(e)[:160]),
            ok=False, ms=int((time.time() - t0) * 1000), cmd=cmd)
        raise
    if cmd == "call":
        tgt = args[0] if args else "?"
        summary = "调用 minidive 工具 %s(%s)" % (tgt, (args[1] if len(args) > 1 else "{}")[:100])
    elif cmd == "schema":
        summary = "看 minidive 工具 schema: %s" % (args[0] if args else "")
    else:
        summary = "列 minidive 工具%s" % ((" 含 " + args[0]) if args else "")
    _al("minidive_mcp", sys.argv[1:], summary=summary, ok=True,
        ms=int((time.time() - t0) * 1000), cmd=cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())