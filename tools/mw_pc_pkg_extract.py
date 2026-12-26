# -*- coding: utf-8 -*-
"""
mw_pc_pkg_extract.py — PC 版 迷你世界 1.61 资源包（.pkg, ver 0x2AF34 / unk=9）抽取器

与 MiniWorldPkgUnpacker 的 v3 (0x29cc2) 同构，只是 A-record 数为 0、全部是 12 字节记录：
  [16B header] u32 ver | u32 unk(=9) | u32 index_offset | u32 index_size
  [data region] LZ4 分块流（块大小 262144），stream offset = X - 16
  [index region] LZ4 块（u32 解压长 + block）→
      u32 N;  N * 44B A-record   (本包 N=0)
      u32 M;  M * 12B B-record [X][Y][Z]
      u32 C;  C 条路径: [u32 L][path][pad4][u32 A]   (A 的 bit31 选中 B 记录)
      u32 chunk_count; chunk_count * [u32 usize][u32 zsize]

用法: python mw_pc_pkg_extract.py <pkg> <outdir>
"""
import sys, os, struct, json, bisect
import lz4.block

HDR_SIZE = 16


def load_index(path):
    with open(path, "rb") as f:
        head = f.read(HDR_SIZE)
        ver, unk, idx_off, idx_size = struct.unpack("<4I", head)
        f.seek(idx_off)
        blob = f.read(idx_size)
    iusize = struct.unpack_from("<I", blob, 0)[0]
    idx = lz4.block.decompress(blob[4:], uncompressed_size=iusize)
    return ver, unk, idx_off, idx_size, idx


def parse_index(idx):
    pos = 0
    N = struct.unpack_from("<I", idx, pos)[0]; pos += 4
    recA = []
    for _ in range(N):
        recA.append({"md5": idx[pos:pos + 16], "X": struct.unpack_from("<I", idx, pos + 16)[0],
                     "Y": struct.unpack_from("<I", idx, pos + 20)[0],
                     "Z": struct.unpack_from("<I", idx, pos + 40)[0]})
        pos += 44
    M = struct.unpack_from("<I", idx, pos)[0]; pos += 4
    recB = []
    for _ in range(M):
        X, Y, Z = struct.unpack_from("<III", idx, pos); pos += 12
        recB.append({"X": X, "Y": Y, "Z": Z})
    C = struct.unpack_from("<I", idx, pos)[0]; pos += 4
    entries = []
    for _ in range(C):
        L = struct.unpack_from("<I", idx, pos)[0]; pos += 4
        p = idx[pos:pos + L]; pos += L
        pos = (pos + 3) & ~3
        a = struct.unpack_from("<I", idx, pos)[0]; pos += 4
        entries.append((p, a))
    cc = struct.unpack_from("<I", idx, pos)[0]; pos += 4
    us, zs = [], []
    for _ in range(cc):
        u, z = struct.unpack_from("<II", idx, pos); pos += 8
        us.append(u); zs.append(z)
    return recA, recB, entries, us, zs, pos


def safe_rel(raw):
    s = raw.decode("utf-8", "replace").replace("\\", "/")
    while s.startswith("../"):
        s = s[3:]
    parts = [p for p in s.split("/") if p not in ("", ".", "..")]
    return "/".join(parts) if parts else None


def extract(pkg, outdir, verbose=True):
    ver, unk, idx_off, idx_size, idx = load_index(pkg)
    recA, recB, entries, us, zs, pos = parse_index(idx)
    if verbose:
        print("ver=%#x unk=%d  A=%d B=%d paths=%d chunks=%d idx_consumed=%d/%d"
              % (ver, unk, len(recA), len(recB), len(entries), len(us), pos, len(idx)))
    assert pos == len(idx), "index not fully consumed"
    f = open(pkg, "rb")
    coffs, acc = [], HDR_SIZE
    for z in zs:
        coffs.append(acc); acc += z
    assert acc == idx_off, "data region end != index offset (%d vs %d)" % (acc, idx_off)
    uoff, acc = [], 0
    for u in us:
        uoff.append(acc); acc += u
    cache = {}

    def read_stream(off, ln):
        out = bytearray()
        while ln > 0:
            ci = bisect.bisect_right(uoff, off) - 1
            ch = cache.get(ci)
            if ch is None:
                f.seek(coffs[ci]); raw = f.read(zs[ci])
                ch = raw if zs[ci] == us[ci] else lz4.block.decompress(raw, uncompressed_size=us[ci])
                cache.clear(); cache[ci] = ch
            s = off - uoff[ci]; take = min(ln, len(ch) - s)
            out += ch[s:s + take]; off += take; ln -= take
        return bytes(out)

    stats = {"files": 0, "lj": 0, "text": 0, "other": 0, "empty": 0}
    for raw, a in entries:
        rel = safe_rel(raw)
        if a & 0x80000000:
            rec = recB[a & 0x7FFFFFFF]
        else:
            rec = recA[a]
        if rec["Y"] == 0:
            stats["empty"] += 1
            continue
        data = read_stream(rec["X"] - HDR_SIZE, rec["Y"])
        dst = os.path.join(outdir, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "wb").write(data)
        stats["files"] += 1
        if data[:3] == b"\x1bLJ": stats["lj"] += 1
        elif data[:1] in (b"-", b"\n", b"{", b"[") or data[:2] == b"if": stats["text"] += 1
        else: stats["other"] += 1
    if verbose:
        print("extracted:", stats)
    return stats


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    extract(sys.argv[1], sys.argv[2])