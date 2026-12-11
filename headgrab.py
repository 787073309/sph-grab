# -*- coding: utf-8 -*-
"""从内存快照提取解密后的明文 MP4 头 (ftyp + moov)。

指纹链: mvhd(size=0x6c) → 校验 timescale/duration → 前向找 moov 头
→ 再前向找 ftyp 头 → 从 ftyp 起取 header_len 字节。
多份拷贝逐字节投票合并, 自动剔除含 0 洞的坏拷贝。
"""
import collections
import os
import struct
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MVHD_NEEDLE = b"\x00\x00\x00\x6c\x6d\x76\x68\x64"
FTYP_TYPES = (b"ftyp", b"styp")
FTYP_SIZES = (0x18, 0x1C, 0x14, 0x16, 0x20, 0x2C)


def extract_copies(snap_path, header_len, timescale=None, duration=None):
    """在单个快照中找所有合格明文头, 返回 [(offset, head_bytes)]。

    timescale/duration 提供时做精确指纹匹配; 不提供则匹配所有
    timescale=1000 的 mvhd (常见值) 并记录识别到的时长供上层配对。
    """
    size = os.path.getsize(snap_path)
    copies, durations = [], set()
    with open(snap_path, "rb") as f:
        prev = b""
        off = 0
        while off < size:
            data = f.read(1 << 24)
            if not data:
                break
            buf = prev + data
            base = off - len(prev)
            i = 0
            while True:
                i = buf.find(MVHD_NEEDLE, i)
                if i < 0:
                    break
                p = base + i
                i += 8
                if p + 36 > size:
                    continue
                f2 = open(snap_path, "rb")
                f2.seek(p + 20)
                v = f2.read(8)
                f2.close()
                ts, dur = struct.unpack(">II", v)
                if ts != (timescale or 1000):
                    continue
                if duration is not None and dur != duration:
                    continue
                durations.add(dur)
                head = _try_extract(snap_path, p, header_len)
                if head is not None:
                    copies.append((p, head))
            prev = buf[-16:]
            off += len(data)
    return copies, durations


def _try_extract(snap_path, mvhd_off, header_len):
    """从 mvhd 位置回溯 moov/ftyp 头, 合格则返回 header_len 字节。"""
    f2 = open(snap_path, "rb")
    try:
        f2.seek(mvhd_off - 8)
        mh = f2.read(8)
        msz = struct.unpack(">I", mh[:4])[0]
        # moov 头紧贴 mvhd 前: [moov_size]['moov']
        if mh[4:8] != b"moov" or msz < 8 or msz > 100 * 1024 * 1024:
            return None
        # 再向前找 ftyp (常见紧贴, 留 8B 容差)
        f2.seek(mvhd_off - 48)
        area = f2.read(48)
        ftyp_off = None
        for back in range(8, 48, 4):
            h = area[48 - back - 8:48 - back]
            if len(h) == 8 and h[4:8] in FTYP_TYPES:
                sz = struct.unpack(">I", h[:4])[0]
                if sz in FTYP_SIZES:
                    # h 的 type 段起点内存坐标 = mvhd_off - back - 4,
                    # box 起点 = type 段前 4 字节 (size 字段)
                    ftyp_off = mvhd_off - back - 8
                    break
        if ftyp_off is None:
            return None
        f2.seek(ftyp_off)
        head = f2.read(header_len)
        if len(head) < header_len:
            return None
        # 明文头校验: 不允许大段连续 0 (分页空洞特征)
        if _has_zero_hole(head):
            return None
        return head
    finally:
        f2.close()


def _has_zero_hole(head, min_run=4096):
    """检测 >4KB 的连续 0 段 (快照分页未换入的特征)。"""
    run = 0
    for b in head:
        if b == 0:
            run += 1
            if run > min_run:
                return True
        else:
            run = 0
    return False


def merge_copies(copies):
    """逐字节多数投票合并多份拷贝。返回 (merged, conflict_count)。"""
    if not copies:
        return None, 0
    n = len(copies)
    merged = bytearray(len(copies[0][1]))
    conflicts = 0
    for i in range(len(merged)):
        votes = collections.Counter(c[1][i] for c in copies)
        val, cnt = votes.most_common(1)[0]
        merged[i] = val
        if cnt < n:
            conflicts += 1
    return bytes(merged), conflicts


def extract_header(snap_dir, header_len, timescale=None, duration=None, log=print):
    """扫目录下全部 snap_*.bin, 提取+合并明文头。
    返回 (merged_header, total_copies) 或 (None, 0)。"""
    import glob
    all_copies = []
    seen_durations = set()
    for s in sorted(glob.glob(os.path.join(snap_dir, "snap_*.bin"))):
        copies, durs = extract_copies(s, header_len, timescale, duration)
        if copies:
            log(f"{os.path.basename(s)}: {len(copies)} copies")
            all_copies.extend(copies)
        seen_durations.update(durs)
    if not all_copies:
        return None, 0
    merged, conflicts = merge_copies(all_copies)
    log(f"merged {len(all_copies)} copies, conflict bytes: {conflicts}")
    if merged and _has_zero_hole(merged):
        log("WARNING: merged header still has zero hole")
    return merged, len(all_copies)
