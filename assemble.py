# -*- coding: utf-8 -*-
"""拼装成品 MP4: 明文头 + CDN 密文文件明文区, 并做 box 链闭合验证。"""
import os
import struct
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def assemble(header, ct_path, final_path):
    """header: 解密后的前 header_len 字节; ct_path: CDN 密文文件。
    成品 = header + 密文文件 [header_len, EOF)。"""
    hdr_len = len(header)
    ct_size = os.path.getsize(ct_path)
    if ct_size <= hdr_len:
        raise ValueError(f"密文文件 ({ct_size}B) 不大于头长度 ({hdr_len}B)")
    with open(final_path, "wb") as fo:
        fo.write(header)
        with open(ct_path, "rb") as fi:
            fi.seek(hdr_len)
            remaining = ct_size - hdr_len
            while remaining:
                chunk = fi.read(min(1 << 24, remaining))
                if not chunk:
                    break
                fo.write(chunk)
                remaining -= len(chunk)
    return os.path.getsize(final_path)


def verify_chain(final_path, log=print):
    """成品 box 链闭合校验: 顶层链 + moov 内部链 + mvhd 时长。
    read 按 (off, ln) 从成品文件取数据。"""
    size = os.path.getsize(final_path)
    f = open(final_path, "rb")

    def read(off, ln):
        if off >= size:
            return b""
        f.seek(off)
        return f.read(min(ln, size - off))

    def walk(start, end, max_boxes=64):
        boxes, p, ok = [], start, True
        while p + 8 <= end and len(boxes) < max_boxes:
            head = read(p, 16)
            if len(head) < 8:
                ok = False
                break
            sz = struct.unpack(">I", head[:4])[0]
            typ = head[4:8]
            if sz == 1:
                if len(head) < 16:
                    ok = False
                    break
                sz = struct.unpack(">Q", head[8:16])[0]
            if sz == 0:
                boxes.append((typ.decode("latin1"), end - p, p))
                p = end
                break
            if sz < 8 or p + sz > end:
                ok = False
                break
            boxes.append((typ.decode("latin1"), sz, p))
            p += sz
        return boxes, ok, p

    top, ok, _ = walk(0, size)
    log("top-level boxes: " + ", ".join(f"{t}({s})" for t, s, _ in top))
    if not ok:
        f.close()
        return False, None
    # moov 内部链
    moov = next(((t, s, o) for t, s, o in top if t == "moov"), None)
    dur = None
    if moov:
        _, msz, moff = moov
        sub, ok2, _ = walk(moff + 8, moff + msz)
        log("moov sub-boxes: " + ", ".join(f"{t}({s})" for t, s, _ in sub))
        ok = ok and ok2
        # mvhd duration
        moov_head = read(moff, msz if msz < (1 << 22) else 1 << 22)
        i = moov_head.find(b"\x00\x00\x00\x6c\x6d\x76\x68\x64")
        if i >= 0 and i + 36 <= len(moov_head):
            ts, d = struct.unpack(">II", moov_head[i + 20:i + 28])
            if ts:
                dur = d / ts
                log(f"mvhd: timescale={ts} duration={d} ({dur:.2f}s)")
    f.close()
    return ok, dur
