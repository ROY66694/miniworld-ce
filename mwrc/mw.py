# -*- coding: utf-8 -*-
"""mw.py - CLI for the Mini World (迷你世界) mwrc + miniworld-mcp bridge.

Runs with the mwrc venv python:
  C:\\Users\\Roy\\Doubao\\chats\\2026-12-20\\new-chat\\迷你世界控制台\\third_party\\mwrc-main\\.venv\\Scripts\\python.exe

Commands:
  ping
  call TOOL [k=v ...] [@file.json]        raw MCP tool call, dumps text + structuredContent
  find NAME [--path P] [--visible]
  click NAME [--path P] [--index N] [--confirm] [--no-alt]   find a node by name then fgui act click
  snap [--depth N] [--filter interactive] [--max N] [--search S]
  screen                                    fgui action=screen op=list
  shot [--out FILE] [--scope ui|screen] [--hide-ui]
  wait NAME [--timeout MS]
  key KEYS                                  fgui action=key (comma separated)
"""
import asyncio
import base64
import json
import os
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

URL = os.environ.get("MW_MCP_URL", "http://127.0.0.1:11460/mcp")


def parse_call_args(tokens):
    if not tokens:
        return {}
    if len(tokens) == 1 and tokens[0].startswith("@"):
        with open(tokens[0][1:], "r", encoding="utf-8-sig") as f:
            return json.load(f)
    out = {}
    for tok in tokens:
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        if v.startswith("@"):
            with open(v[1:], "r", encoding="utf-8-sig") as f:
                out[k] = json.load(f)
            continue
        try:
            out[k] = json.loads(v)
        except Exception:
            out[k] = v
    return out


class Bridge:
    def __init__(self, session):
        self.s = session

    async def raw(self, name, args, timeout=120.0):
        res = await asyncio.wait_for(self.s.call_tool(name, args), timeout=timeout)
        texts = []
        images = []
        for c in res.content:
            t = getattr(c, "text", None)
            if t is not None:
                texts.append(t)
            else:
                images.append(c)
        sc = getattr(res, "structuredContent", None)
        return res.isError, "\n".join(texts), sc, images

    async def fgui(self, **kw):
        err, text, sc, _ = await self.raw("fgui", kw)
        data = None
        if isinstance(sc, dict):
            # unwrap {success, result} envelope if present
            if "result" in sc and ("success" in sc or "error" in sc or len(sc) <= 4):
                data = sc.get("result")
                if sc.get("success") is False:
                    raise RuntimeError("fgui error: %s" % json.dumps(sc, ensure_ascii=False)[:800])
            else:
                data = sc
        if data is None:
            try:
                data = json.loads(text)
            except Exception:
                data = {"_text": text}
        return data


def fmt_rect(r):
    if not isinstance(r, dict):
        return ""
    return "(%s,%s %sx%s)" % (r.get("x"), r.get("y"), r.get("w", r.get("width")), r.get("h", r.get("height")))


def pick_match(matches, path=None, index=None):
    if index is not None:
        return matches[index]
    if path is not None:
        for m in matches:
            if m.get("path") == path:
                return m
        return None
    # prefer non-guide, visible, touchable
    def score(m):
        np = (m.get("name_path") or "") + "/" + (m.get("name") or "")
        s = 0
        if "guide" in np or "mask" in np:
            s -= 10
        if m.get("visible"):
            s += 2
        if m.get("touchable"):
            s += 2
        return s
    return sorted(matches, key=score, reverse=True)[0]


async def run(session, argv):
    b = Bridge(session)
    cmd = argv[0]
    rest = argv[1:]

    if cmd == "ping":
        err, text, sc, _ = await b.raw("ping", {})
        print(text)
        return

    if cmd == "call":
        tool = rest[0]
        args = parse_call_args(rest[1:])
        err, text, sc, images = await b.raw(tool, args)
        print("isError:", err)
        if text:
            print("TEXT:\n" + text)
        if sc is not None:
            print("STRUCTURED:\n" + json.dumps(sc, ensure_ascii=False, indent=1))
        for im in images:
            print("IMAGE:", getattr(im, "mimeType", ""), len(getattr(im, "data", "") or ""))
        return

    if cmd == "screen":
        d = await b.fgui(action="screen", op="list")
        print("screens:", d.get("count"))
        for s in d.get("screens", []):
            print(" %-10s %-34s %-36s vis=%s children=%s %s" % (
                s.get("path"), s.get("name"), s.get("classlua"), s.get("visible"), s.get("children"), fmt_rect(s.get("rect"))))
        return

    if cmd == "back":
        r = await b.fgui(action="act", op="back")
        print(json.dumps(r, ensure_ascii=False)[:600])
        return

    if cmd == "act":
        # act --path P --op click [--text T] [--confirm]
        path = None
        op = "click"
        text = None
        confirm = False
        i = 0
        while i < len(rest):
            a = rest[i]
            if a == "--path":
                path = rest[i + 1]; i += 2; continue
            if a == "--op":
                op = rest[i + 1]; i += 2; continue
            if a == "--text":
                text = rest[i + 1]; i += 2; continue
            if a == "--confirm":
                confirm = True; i += 1; continue
            i += 1
        d = await b.fgui(action="snapshot", max_depth=14, max_nodes=4000)
        nodes = d.get("nodes", [])
        target = None
        for n in nodes:
            if str(n.get("path")) == str(path):
                target = {"ref": n.get("ref"), "path": n.get("path")}
                break
        if target is None:
            print("path not found in snapshot:", path)
            return
        args = {"action": "act", "op": op, "target": target}
        if text is not None:
            args["text"] = text
        if confirm:
            args["confirm"] = True
        if op in ("set",):
            args["notify"] = True
        r = await b.fgui(**args)
        print(json.dumps(r, ensure_ascii=False)[:1200])
        return

    if cmd == "find":
        val = rest[0]
        by = "name"
        if "--by" in rest:
            by = rest[rest.index("--by") + 1]
        d = await b.fgui(action="find", limit=50, **{by: val})
        ms = d.get("matches", [])
        print("matches:", len(ms))
        for m in ms:
            print(" %-10s %-28s %-22s %s vis=%s touch=%s %s %s" % (
                m.get("path"), m.get("name"), m.get("cls"), fmt_rect(m.get("rect")),
                m.get("visible"), m.get("touchable"), ("text=" + (m.get("text") or "")[:40]) if m.get("text") else "",
                m.get("name_path", "")))
        return

    if cmd == "click":
        name = rest[0]
        path = None
        index = None
        confirm = False
        by = "name"
        i = 1
        while i < len(rest):
            a = rest[i]
            if a == "--path":
                path = rest[i + 1]; i += 2; continue
            if a == "--index":
                index = int(rest[i + 1]); i += 2; continue
            if a == "--confirm":
                confirm = True; i += 1; continue
            if a == "--by":
                by = rest[i + 1]; i += 2; continue
            i += 1
        d = await b.fgui(action="find", limit=50, **{by: name})
        ms = d.get("matches", [])
        if not ms:
            print("NOT_FOUND:", name)
            return
        m = pick_match(ms, path=path, index=index)
        if m is None:
            print("NO MATCH for path", path)
            return
        target = m.get("click_target") or {"ref": m.get("ref"), "path": m.get("path")}
        print("clicking:", m.get("path"), m.get("name"), m.get("name_path"), fmt_rect(m.get("rect")))
        args = {"action": "act", "op": "click", "target": target}
        if confirm:
            args["confirm"] = True
        try:
            r = await b.fgui(**args)
            print(json.dumps(r, ensure_ascii=False)[:1500])
        except RuntimeError as e:
            print(e)
        return

    if cmd == "snap":
        depth = 6
        flt = None
        maxn = 250
        search = None
        i = 0
        while i < len(rest):
            a = rest[i]
            if a == "--depth":
                depth = int(rest[i + 1]); i += 2; continue
            if a == "--filter":
                flt = rest[i + 1]; i += 2; continue
            if a == "--max":
                maxn = int(rest[i + 1]); i += 2; continue
            if a == "--search":
                search = rest[i + 1]; i += 2; continue
            i += 1
        args = {"action": "snapshot", "max_depth": depth, "max_nodes": maxn}
        if flt:
            args["filter"] = flt
        d = await b.fgui(**args)
        nodes = d.get("nodes", d.get("result", {}).get("nodes", []))
        print("epoch:", d.get("epoch"), "count:", d.get("count", len(nodes)), "truncated:", d.get("truncated"))
        for n in sorted(nodes, key=lambda x: str(x.get("path", ""))):
            s = "%s %s [%s] %s %s" % (n.get("path"), n.get("name", ""), n.get("cls", ""), fmt_rect(n.get("rect")), n.get("text", "") or "")
            if search and search not in s:
                continue
            print(s)
        return

    if cmd == "shot":
        out = None
        scope = "ui"
        hide = False
        i = 0
        while i < len(rest):
            a = rest[i]
            if a == "--out":
                out = rest[i + 1]; i += 2; continue
            if a == "--scope":
                scope = rest[i + 1]; i += 2; continue
            if a == "--hide-ui":
                hide = True; i += 1; continue
            i += 1
        args = {"action": "shot", "scope": scope}
        if hide:
            args["hide_ui"] = True
        err, text, sc, images = await b.raw("fgui", args, timeout=60.0)
        print("isError:", err)
        if sc is not None:
            meta = {k: v for k, v in sc.items() if k not in ("image_base64",)}
            print(json.dumps(meta, ensure_ascii=False)[:1200])
        saved = False
        for im in images:
            data = getattr(im, "data", None)
            if data:
                if out is None:
                    out = os.path.join(os.environ.get("TEMP", "."), "mw_shot.png")
                with open(out, "wb") as f:
                    f.write(base64.b64decode(data))
                saved = True
                print("saved:", out, os.path.getsize(out))
        if not saved and text:
            print(text[:800])
        return

    if cmd == "wait":
        name = rest[0]
        timeout = 3000
        i = 1
        while i < len(rest):
            if rest[i] == "--timeout":
                timeout = int(rest[i + 1]); i += 2; continue
            i += 1
        # poll by find
        waited = 0
        while waited <= timeout:
            d = await b.fgui(action="find", name=name, limit=20)
            ms = d.get("matches", [])
            vis = [m for m in ms if m.get("visible")]
            if vis:
                print("found/visible:", vis[0].get("path"), vis[0].get("name"))
                return
            await asyncio.sleep(0.25)
            waited += 250
        print("TIMEOUT waiting for", name)
        return

    if cmd == "key":
        keys = rest[0].split(",")
        d = await b.fgui(action="key", keys=keys)
        print(json.dumps(d, ensure_ascii=False)[:800])
        return

    if cmd in ("lua", "luafile", "luaglobal", "luaglobfile"):
        mode = "ugc"
        if cmd in ("luaglobal", "luaglobfile"):
            mode = "global"
            cmd = "luaglobal" if cmd == "luaglobal" else "luafile"
        elif "--global" in rest:
            rest = [x for x in rest if x != "--global"]
            mode = "global"
        if cmd == "luafile":
            with open(rest[0], "r", encoding="utf-8-sig") as f:
                code = f.read()
        else:
            code = " ".join(rest)
        args = {"mode": mode, "code": code}
        if mode == "global":
            args["confirm"] = True
        err, text, sc, _ = await b.raw("exec_lua", args, timeout=120.0)
        print("isError:", err)
        if text:
            print("TEXT:\n" + text)
        if sc is not None:
            print("STRUCTURED:\n" + json.dumps(sc, ensure_ascii=False, indent=1))
        return

    print("unknown command", cmd)


async def main():
    argv = sys.argv[1:]
    async with streamablehttp_client(URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await run(session, argv)


if __name__ == "__main__":
    asyncio.run(main())