# -*- coding: utf-8 -*-
"""
迷你世界 PC 端 LuaJIT 字节码批量反编译器
==========================================

基于 Dr-MTN/luajit-decompiler（znixian 系 Python 版 ljd），带两处本项目补丁：
  1. ljd/rawdump/header.py  : 接受 BCDUMP_VERSION=0x90（迷你世界自改 LuaJIT）
  2. ljd/rawdump/luajit/v2_1/luajit_opcode.py : 按实测反推的 opcode 置换表重排
     （ljd/rawdump/code.py 同步改为「raw->类 映射」与「官方序号 opcode」分离）

用法:
    python mw_pc_decompile.py <字节码根目录> <输出目录> [-j 6] [--only <子路径前缀>] [--limit N]

示例:
    python mw_pc_decompile.py "..\\..\\decrypted\\pc_game_script\\script" "..\\..\\decrypted\\pc_game_script_src" -j 6

输出:
    <输出目录>/...          与输入同构目录的 .lua 源码（UTF-8）
    <输出目录>/_report.json       成功/失败统计 + 失败明细
"""
import argparse
import io
import json
import os
import sys
import time
import contextlib
from concurrent.futures import ProcessPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
LJD_DIR = os.path.join(HERE, "ljd_decompiler")
if LJD_DIR not in sys.path:
    sys.path.insert(0, LJD_DIR)

_INIT = False


def _init_ljd():
    global _INIT
    if _INIT:
        return
    import ljd
    import ljd.rawdump.parser  # noqa: F401
    import ljd.rawdump.code
    import ljd.pseudoasm.writer  # noqa: F401
    import ljd.pseudoasm.instructions
    import ljd.ast.builder
    import ljd.ast.slotworks
    import ljd.ast.validator
    import ljd.ast.locals  # noqa: F401
    import ljd.ast.unwarper
    import ljd.ast.mutator  # noqa: F401
    import ljd.lua.writer  # noqa: F401
    import ljd.rawdump.luajit.v2_1.luajit_opcode as op

    ljd.CURRENT_VERSION = 2.1
    ljd.rawdump.code.init(op._OPCODES)
    ljd.ast.builder.init()
    ljd.pseudoasm.instructions.init()

    # 与 main.py 的 -c/--catch_asserts 等价
    ljd.ast.builder.handle_invalid_functions = True
    ljd.ast.unwarper.catch_asserts = True
    ljd.ast.slotworks.catch_asserts = True
    ljd.ast.validator.catch_asserts = True
    _INIT = True


def _decompile_to_source(path):
    import ljd
    import ljd.rawdump.parser
    import ljd.ast.builder
    import ljd.ast.slotworks
    import ljd.ast.validator
    import ljd.ast.locals
    import ljd.ast.unwarper
    import ljd.ast.mutator
    import ljd.lua.writer

    header, prototype = ljd.rawdump.parser.parse(path, None)
    if not prototype:
        raise ValueError("parse failed (not valid bytecode?)")

    ast = ljd.ast.builder.build(header, prototype)
    assert ast is not None
    ljd.ast.validator.validate(ast, warped=True)
    ljd.ast.mutator.pre_pass(ast)
    ljd.ast.validator.validate(ast, warped=True)
    ljd.ast.locals.mark_locals(ast)

    try:
        ljd.ast.slotworks.eliminate_temporary(ast, identify_slots=True)
    except AssertionError:
        pass  # catch_asserts 模式：带着告警继续

    ljd.ast.unwarper.unwarp(ast, False)
    ljd.ast.locals.mark_local_definitions(ast)
    ljd.ast.mutator.primary_pass(ast)
    try:
        ljd.ast.validator.validate(ast, warped=False)
    except AssertionError:
        pass
    ljd.ast.locals.mark_locals(ast, alt_mode=True)
    ljd.ast.locals.mark_local_definitions(ast)

    buf = io.StringIO()
    ljd.lua.writer.write(buf, ast)
    return buf.getvalue()


def _work(job):
    """worker: (src_path, dst_path) -> (src_path, ok, err_or_None)"""
    src, dst = job
    try:
        _init_ljd()
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                with open(src, "rb") as f:
                    head = f.read(3)
            except OSError as e:
                return src, False, "read: " + str(e)
            if head != b"\x1bLJ":
                return src, False, "not-luajit-bytecode"
            code = _decompile_to_source(src)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8", errors="replace", newline="\n") as f:
            f.write(code)
        return src, True, None
    except Exception as e:  # noqa: BLE001
        return src, False, (type(e).__name__ + ": " + str(e))[:300]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="字节码根目录（或单个 .lua 文件）")
    ap.add_argument("dst", help="输出目录")
    ap.add_argument("-j", "--jobs", type=int, default=6)
    ap.add_argument("--only", default="", help="只处理相对路径包含该子串的文件")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--skip-existing", action="store_true", help="跳过已存在且非空的输出文件")
    ap.add_argument("--list", type=str, default="", help="从文本文件读要处理文件的相对路径列表")
    args = ap.parse_args()

    src_root = os.path.abspath(args.src)
    dst_root = os.path.abspath(args.dst)

    jobs = []
    if os.path.isfile(src_root):
        jobs.append((src_root, os.path.join(dst_root, os.path.basename(src_root))))
    else:
        wanted = None
        if args.list:
            with open(args.list, "r", encoding="utf-8") as f:
                wanted = set(x.strip().replace("\\", "/") for x in f if x.strip())
        for path, _, files in os.walk(src_root):
            for fn in files:
                if not fn.lower().endswith(".lua"):
                    continue
                full = os.path.join(path, fn)
                rel = os.path.relpath(full, src_root).replace("\\", "/")
                if wanted is not None and rel not in wanted:
                    continue
                if args.only and args.only.replace("\\", "/") not in rel:
                    continue
                out = os.path.join(dst_root, rel.replace("/", os.sep))
                if args.skip_existing and os.path.exists(out) and os.path.getsize(out) > 0:
                    continue
                jobs.append((full, out))
        if args.limit > 0:
            jobs = jobs[: args.limit]

    total = len(jobs)
    print("jobs:", total, flush=True)
    t0 = time.time()
    ok = 0
    fails = []
    done = 0
    if total:
        with ProcessPoolExecutor(max_workers=args.jobs) as ex:
            futs = [ex.submit(_work, j) for j in jobs]
            for fut in as_completed(futs):
                src, good, err = fut.result()
                done += 1
                if good:
                    ok += 1
                else:
                    fails.append({"file": os.path.relpath(src, src_root).replace("\\", "/"), "err": err})
                if done % 500 == 0 or done == total:
                    el = time.time() - t0
                    print("  %d/%d ok=%d fail=%d  %.1fs  (%.1f f/s)" % (
                        done, total, ok, len(fails), el, done / max(el, 1e-6)), flush=True)
    report = {
        "src": src_root,
        "dst": dst_root,
        "total": total,
        "ok": ok,
        "fail": len(fails),
        "elapsed_s": round(time.time() - t0, 1),
        "failures": fails,
    }
    os.makedirs(dst_root, exist_ok=True)
    rp = os.path.join(dst_root, "_report.json")
    with open(rp, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("done. ok=%d fail=%d, report: %s" % (ok, len(fails), rp), flush=True)
    if fails:
        from collections import Counter
        c = Counter(x["err"].split("\n")[0][:80] for x in fails)
        for k, v in c.most_common(15):
            print("  %4d  %s" % (v, k), flush=True)


if __name__ == "__main__":
    main()