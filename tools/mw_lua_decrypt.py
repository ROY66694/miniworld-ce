# -*- coding: utf-8 -*-
"""
mw_lua_decrypt.py — 迷你世界/迷你编程 加密 lua 解密器（2026-12-26 破）

来源：反汇编 迷你编程_3.7.100.apk 的 lib/arm64-v8a/libAppPlayJNI.so（0x16b40e0 起的函数，紧跟 MINIW::DecryptMyFile 之后）

加密格式（三个魔数分支）：
  FFD9FFD7 | orig_size(4B, 大端) | body = zlib.compress(source) 再逐字节 XOR 16 字节 key（i%16）
  FFD9FFD9 | body = source 逐字节 XOR 16 字节 key（从偏移 4 起）
  FFD9FFD8 | orig_size(4B, 大端) | body = source 逐字节 XOR 16 字节 key（从偏移 8 起），取 min(size, len-8)

XOR key（libAppPlayJNI.so .rodata @0x44b5ae0）：
  d6 02 08 00 f4 fe ff 3f 01 00 00 00 d0 ca 01 00

用法：
  python mw_lua_decrypt.py <apk路径> <输出目录>      # 解出 apk 里 assets/luascript/**/*.lua（保留相对路径）
  python mw_lua_decrypt.py --check <apk路径>          # 只统计各 apk 的加密/明文数量
"""
import sys, os, struct, zipfile, zlib

XOR_KEY = bytes.fromhex("d6020800f4feff3f01000000d0ca0100")
MAGIC = {
    b"\xff\xd9\xff\xd7": "zlib+xor16",
    b"\xff\xd9\xff\xd9": "xor16(len-4)",
    b"\xff\xd9\xff\xd8": "xor16(size)",
}


def xor16(data):
    k = XOR_KEY
    return bytes(b ^ k[i % 16] for i, b in enumerate(data))


def decrypt_bytes(b: bytes):
    """返回 (原文, 模式)；明文或失败返回 (None, reason)"""
    m = b[:4]
    mode = MAGIC.get(m)
    if mode is None:
        return None, "plain" if (b[:1] in (b"-", b"\n") or b[:2] == b"if") else "unknown"
    if mode == "zlib+xor16":
        orig = struct.unpack(">I", b[4:8])[0]
        out = zlib.decompress(xor16(b[8:]))
        return out, "zlib+xor16" + ("" if len(out) == orig else " (size mismatch %d vs %d)" % (len(out), orig))
    if mode == "xor16(len-4)":
        return xor16(b[4:]), "xor16(len-4)"
    # xor16(size)
    size = struct.unpack(">I", b[4:8])[0]
    n = min(size, len(b) - 8) if size > 0 else len(b) - 8
    return xor16(b[8:8 + n]), "xor16(size)"


def iter_lua(zf):
    for n in zf.namelist():
        if n.startswith("assets/") and n.endswith(".lua") and "/luascript/" in n:
            yield n, zf.read(n)


def dump(apk, outdir):
    ok = plain = bad = 0
    with zipfile.ZipFile(apk) as zf:
        for n, b in iter_lua(zf):
            data, mode = decrypt_bytes(b)
            if data is None:
                if mode == "plain":
                    data = b; plain += 1
                else:
                    bad += 1
                    print("  !! cannot decrypt:", n, b[:8].hex())
                    continue
            else:
                ok += 1
            rel = n[len("assets/"):]
            dst = os.path.join(outdir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            open(dst, "wb").write(data)
    print("apk=%s\n  decrypted=%d plain=%d failed=%d -> %s" % (apk, ok, plain, bad, outdir))
    return ok, plain, bad


def check(apk):
    from collections import Counter
    c = Counter()
    with zipfile.ZipFile(apk) as zf:
        for n, b in iter_lua(zf):
            m = MAGIC.get(b[:4])
            if m:
                try:
                    decrypt_bytes(b); c[m + " OK"] += 1
                except Exception as e:
                    c[m + " FAIL"] += 1
            else:
                c["plain"] += 1
    print(os.path.basename(apk), dict(c))


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--check":
        check(sys.argv[2])
    elif len(sys.argv) >= 3:
        dump(sys.argv[1], sys.argv[2])
    else:
        print(__doc__)