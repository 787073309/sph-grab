# -*- coding: utf-8 -*-
"""视频号 MP4 头部指纹库与 box 链解析工具。

核心思路: 不依赖固定内存偏移, 用「mvhd(timescale+duration) → moov → ftyp」
三级指纹在内存/快照中定位解密后的明文 MP4 头, 对微信版本更新抗性强。
"""
import struct

# mvhd box 头: size=0x6c + 'mvhd'
MVHD_NEEDLE = b"\x00\x00\x00\x6c\x6d\x76\x68\x64"
FTYP_TYPES = (b"ftyp", b"styp")
# ftyp 合法 size (本例 0x20=32; 常见 0x18=24)
FTYP_SIZES = (0x18, 0x1C, 0x14, 0x16, 0x20, 0x2C)

KNOWN_BOX_TYPES = (
    b"moov", b"mdat", b"sidx", b"free", b"emsg", b"prft",
    b"ftyp", b"styp", b"stak", b"pasp", b"mfra",
)


def parse_box(buf, off):
    """读一个 box 头, 返回 (size, type) 或 None。size==1 时读 largesize。"""
    if off + 8 > len(buf):
        return None
    sz = struct.unpack(">I", buf[off:off + 4])[0]
    typ = buf[off + 4:off + 8]
    if sz == 1:
        if off + 16 > len(buf):
            return None
        sz = struct.unpack(">Q", buf[off + 8:off + 16])[0]
    return sz, typ


def walk_boxes(read, size, start=0, end=None, max_boxes=64):
    """遍历 box 链。read(off, ln) 按需取数据 (文件坐标)。
    返回 ([(type, size, off)], ok, stop_off)。"""
    end = size if end is None else end
    boxes, p, ok = [], start, True
    while p + 8 <= end and len(boxes) < max_boxes:
        head = read(p, 16)
        b = parse_box(head, 0)
        if b is None:
            ok = False
            break
        sz, typ = b
        if sz == 0:  # 到文件尾
            boxes.append((typ.decode("latin1"), end - p, p))
            p = end
            break
        if sz < 8 or p + sz > end:
            ok = False
            break
        boxes.append((typ.decode("latin1"), sz, p))
        p += sz
    return boxes, ok, p


def box_chain_ok(read, size):
    """从 0 开始整链解析, 闭合 (链走到文件尾) 即视为合法布局。"""
    boxes, ok, _ = walk_boxes(read, size)
    return ok, boxes


def moov_duration(buf, moov_off=8):
    """从 moov 数据 (含头) 中提取 mvhd 的 timescale/duration。"""
    i = buf.find(MVHD_NEEDLE, moov_off)
    if i < 0 or i + 36 > len(buf):
        return None
    ts, dur = struct.unpack(">II", buf[i + 20:i + 28])
    return ts, dur


def identify_target(fingerprint):
    """fingerprint: (timescale, duration, filesize) 用于多视频歧义配对。
    返回秒数。"""
    ts, dur, _ = fingerprint
    return dur / ts if ts else 0.0
