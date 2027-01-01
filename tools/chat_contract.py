#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MWCE 1.4.0 联动契约种子：聊天指令「字母代数字」编解码 + mwtest 应答解析。

契约（与 modgen/testmod.lua 严格一致）::

    请求（玩家聊天框）:  mw <seq> <cmd> [args...]
    应答（调试日志）  :  [MWTEST] RSP <seq> OK <k>=~<v> ...
                        [MWTEST] RSP <seq> ERR <msg>
    事件（调试日志）  :  [MWTEST] EV <EventName> <k>=~<number>|<k>=<string> ...

alpha 编码：0=a 1=b 2=c 3=d 4=e 5=f 6=g 7=h 8=i 9=j  -=k .=l
- 只有「seq」和「数字参数 / 数值型字段」做 alpha 编码，命令词和 key 保持原样；
- 非数字词参数（如 ``moblock on|off`` 的 `on`/`off`、`echo` 的 token）原样拼进聊天文本，不做 alpha 编码；
  参数里含空白/换行（聊天会按空格分词，拼进去就变多段）直接 ``raise ValueError``；
- 应答里带 `~` 前缀的值才解码（避免把 true/false/on/off 这种词误当数字）；
- 工具在把结果交给 AI 之前已解码回普通数字 —— AI 看到的是带数字的原文。

用法::

    python tools/chat_contract.py encode 1 time 23      -> mw b time ce
    python tools/chat_contract.py encode 2 sky 5 150    -> mw c sky f bfa
    python tools/chat_contract.py decode "mw b time ce"
    python tools/chat_contract.py parse <日志文本文件>   -> 解析其中所有 [MWTEST] 行
"""
from __future__ import annotations

import argparse
import json
import re
import sys

DIGITS_TO_LETTERS = {str(i): chr(ord("a") + i) for i in range(10)}  # 0->a ... 9->j
LETTERS_TO_DIGITS = {v: k for k, v in DIGITS_TO_LETTERS.items()}
LETTERS_TO_DIGITS.update({"k": "-", "l": "."})
_ALPHA_RE = re.compile(r"[a-l]")

PREFIX = "[MWTEST]"


def encode_number(value) -> str:
    """普通数字/字符串 -> alpha 编码（0-9 -> a-j, '-' -> k, '.' -> l）。"""
    s = str(value)
    out = []
    for ch in s:
        if ch.isdigit():
            out.append(DIGITS_TO_LETTERS[ch])
        elif ch == "-":
            out.append("k")
        elif ch == ".":
            out.append("l")
        else:
            raise ValueError("encode_number: 非法字符 %r（只接受数字/负号/小数点）" % ch)
    return "".join(out)


def decode_number(token: str) -> str:
    """alpha 编码 -> 普通数字字符串；出现 a-l 以外的字符直接报错。"""
    out = []
    for ch in token:
        if ch in LETTERS_TO_DIGITS:
            out.append(LETTERS_TO_DIGITS[ch])
        else:
            raise ValueError("decode_number: 非法字符 %r（token=%r）" % (ch, token))
    return "".join(out)


_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def build_chat(seq, cmd: str, *args) -> str:
    """拼一条可交给 mwctl type 发送的聊天指令。

    seq 和「看起来是数字的参数」做 alpha 编码；非数字词（如 moblock 的 on/off）原样保留。
    """
    parts = ["mw", encode_number(seq), str(cmd)]
    for a in args:
        s = str(a)
        if _NUM_RE.match(s):
            parts.append(encode_number(s))
        elif s and not re.search(r"\s", s):
            parts.append(s)
        else:
            raise ValueError("build_chat: 参数不能为空或含空白：%r" % (a,))
    return " ".join(parts)


def decode_chat(line: str):
    """把一条聊天指令解回 {seq:int, cmd:str, args:[str...]}；不是 mw 指令返回 None。

    参数 token 全由 a-l 组成时按 alpha 解码成数字（ce→24）；含其它字母的词（on/off）原样保留。
    """
    s = (line or "").strip()
    m = re.match(r"^mw\s+(\S+)\s+(\S+)\s*(.*)$", s)
    if not m:
        return None
    seq_tok, cmd, rest = m.groups()
    try:
        seq = int(decode_number(seq_tok))
    except ValueError:
        return None
    args = []
    for t in (rest.split() if rest else []):
        try:
            args.append(decode_number(t))
        except ValueError:
            args.append(t)
    return {"seq": seq, "cmd": cmd, "args": args}


def _maybe_number(s: str):
    """把 '211.69' / '150' 这种转成 int/float；不像数字就原样返回字符串。"""
    try:
        if re.fullmatch(r"-?\d+", s):
            return int(s)
        if re.fullmatch(r"-?\d+\.\d+", s):
            return float(s)
    except Exception:
        pass
    return s


def parse_kv(payload: str) -> dict:
    out = {}
    for tok in (payload or "").split():
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        if v.startswith("~"):
            body = v[1:]
            segs = body.split(",")
            vals = []
            for seg in segs:
                try:
                    vals.append(decode_number(seg))
                except ValueError:
                    vals.append(seg)
            s = ",".join(vals)
            out[k] = _maybe_number(s) if len(segs) == 1 else s
        else:
            out[k] = v
    return out


_RSP_RE = re.compile(r"\[MWTEST\]\s+RSP\s+(\S+)\s+(OK|ERR)\s*(.*)$")
_EV_RE = re.compile(r"\[MWTEST\]\s+EV\s+(\S+)\s*(.*)$")


def parse_line(line: str):
    """解析一行日志（可带时间戳等前缀）。返回 dict 或 None。

    RSP -> {"kind":"rsp","seq":int,"status":"OK"|"ERR","data":{...},"raw":tail}
            (ERR 时 data={"msg": tail})
    EV  -> {"kind":"ev","event":name,"data":{...}}
    """
    if PREFIX not in (line or ""):
        return None
    body = line[line.index(PREFIX):]
    m = _RSP_RE.search(body)
    if m:
        seq_tok, status, tail = m.groups()
        try:
            seq = int(decode_number(seq_tok))
        except ValueError:
            seq = seq_tok
        if status == "OK":
            return {"kind": "rsp", "seq": seq, "status": "OK", "data": parse_kv(tail), "raw": tail.strip()}
        return {"kind": "rsp", "seq": seq, "status": "ERR", "data": {"msg": tail.strip()}, "raw": tail.strip()}
    m = _EV_RE.search(body)
    if m:
        name, tail = m.groups()
        return {"kind": "ev", "event": name, "data": parse_kv(tail)}
    return None


def parse_lines(lines) -> list:
    out = []
    for ln in lines:
        p = parse_line(ln)
        if p:
            out.append(p)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="MWCE 1.4.0 聊天联动契约：字母代数字编解码")
    sub = ap.add_subparsers(dest="action", required=True)
    p_enc = sub.add_parser("encode", help="拼一条 mw 指令（seq/cmd/args 用普通数字）")
    p_enc.add_argument("seq")
    p_enc.add_argument("cmd")
    p_enc.add_argument("args", nargs="*")
    p_enc.add_argument("--json", action="store_true", help="以 JSON 输出 {chat: ...}")
    p_dec = sub.add_parser("decode", help="解一条 mw 指令")
    p_dec.add_argument("line")
    p_par = sub.add_parser("parse", help="解析日志文本文件里的所有 [MWTEST] 行")
    p_par.add_argument("file")
    args = ap.parse_args(argv)

    if args.action == "encode":
        chat = build_chat(args.seq, args.cmd, *args.args)
        print(json.dumps({"chat": chat}, ensure_ascii=False) if args.json else chat)
        return 0
    if args.action == "decode":
        print(json.dumps(decode_chat(args.line), ensure_ascii=False))
        return 0
    if args.action == "parse":
        with open(args.file, "r", encoding="utf-8", errors="replace") as f:
            res = parse_lines(f.read().splitlines())
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
