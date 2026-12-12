# -*- coding: utf-8 -*-
"""微信播放器进程内存监控与快照模块。

低资源设计: 轮询扫描只比对指纹字节, 命中后才全量快照;
快照逐 region 流式写盘, 内存占用 = 最大单 region (通常 <64MB)。
仅读取本机用户态可读内存 (PROCESS_VM_READ), 不注入不修改。
"""
import ctypes
import ctypes.wintypes as wt
import os
import struct
import subprocess
import time

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
# 可读保护位: READONLY/READWRITE/EXECUTE_READ/EXECUTE_READWRITE/WRITECOPY
PAGE_READABLE = {0x02, 0x04, 0x08, 0x20, 0x40, 0x80}
MAX_REGION = 0x10000000  # 跳过 >256MB 的单 region (通常是映射文件)

# 真实解密头的 mvhd box 指纹: size=0x6c + 'mvhd' (空闲进程 JS 残留的裸 mvhd 不匹配)
MVHD_NEEDLE = b"\x00\x00\x00\x6c\x6d\x76\x68\x64"

k32 = ctypes.windll.kernel32


class MBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("_pad", wt.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


def wechat_player_pids():
    """返回 WeChatAppEx / WeChatPlayer 进程 pid 列表。"""
    out = subprocess.run(
        ["tasklist", "/FO", "CSV"], capture_output=True, text=True,
        encoding="utf-8", errors="replace"
    ).stdout or ""
    pids = []
    for line in out.splitlines():
        if "WeChatAppEx.exe" in line or "WeChatPlayer.exe" in line:
            try:
                pids.append(int(line.split('","')[1]))
            except (IndexError, ValueError):
                pass
    return pids


def open_process(pid):
    return k32.OpenProcess(
        PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid
    )


def iter_regions(h):
    """遍历 committed 可读内存 region, 逐个 yield (addr, data)。"""
    addr, mbi = 0x10000, MBI()
    while addr < 0x7FFFFFFF:
        if not k32.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            break
        if mbi.State == MEM_COMMIT and mbi.Protect in PAGE_READABLE and mbi.RegionSize < MAX_REGION:
            a, end = mbi.BaseAddress, mbi.BaseAddress + mbi.RegionSize
            while a < end:
                chunk = min(1 << 22, end - a)
                buf = ctypes.create_string_buffer(chunk)
                got = ctypes.c_size_t(0)
                if not k32.ReadProcessMemory(h, ctypes.c_void_p(a), buf, chunk, ctypes.byref(got)):
                    break
                yield a, buf.raw[:got.value]
                a += got.value
        nxt = mbi.BaseAddress + mbi.RegionSize
        if nxt <= addr:
            break
        addr = nxt


def has_mvhd(pid, min_total=50 * 1024 * 1024):
    """检查进程内存是否含真实解密头的 mvhd box 指纹
    (size=0x6c + mvhd, 空闲进程的 JS 残留裸 mvhd 不匹配)。
    返回 (bool, total_mb)。"""
    h = open_process(pid)
    if not h:
        return False, 0
    try:
        total = 0
        for _, data in iter_regions(h):
            total += len(data)
            if MVHD_NEEDLE in data and total > min_total:
                return True, total >> 20
        return (MVHD_NEEDLE in data) if total else False, total >> 20
    finally:
        k32.CloseHandle(h)


def snapshot(pid, out_path):
    """全量快照: committed 可读内存流式写盘 + .idx 索引 (addr size)。"""
    h = open_process(pid)
    if not h:
        raise OSError(f"OpenProcess({pid}) failed err={k32.GetLastError()}")
    t0 = time.time()
    total = 0
    idx = open(out_path + ".idx", "w", encoding="utf-8")
    try:
        with open(out_path, "wb") as f:
            for addr, data in iter_regions(h):
                f.write(data)
                idx.write(f"{addr:x} {len(data)}\n")
                total += len(data)
    finally:
        idx.close()
        k32.CloseHandle(h)
    return total, time.time() - t0


def watch(out_dir, interval=5.0, duration=None, log=print):
    """轮询监控: 发现含 mvhd 且内存足够大的播放器进程即快照, 一个进程只抓一次。
    duration 为 None 时一直运行, 否则最多运行 duration 秒。"""
    os.makedirs(out_dir, exist_ok=True)
    snapped = set()
    t0 = time.time()
    log(f"watching WeChatAppEx/WeChatPlayer (interval {interval}s)")
    log("请在微信里打开直播回放并播放 30 秒以上 ...")
    while True:
        for pid in wechat_player_pids():
            if pid in snapped:
                continue
            try:
                ok, mb = has_mvhd(pid)
            except OSError:
                continue
            if ok:
                out = os.path.join(out_dir, f"snap_{pid}_{int(time.time())}.bin")
                log(f"TRIGGER pid {pid} ({mb}MB, mvhd) -> {out}")
                try:
                    total, cost = snapshot(pid, out)
                    log(f"snapshot {total >> 20}MB in {cost:.0f}s")
                    snapped.add(pid)
                except OSError as e:
                    log(f"snapshot failed: {e}")
        if duration is not None and time.time() - t0 > duration:
            log("watch duration elapsed, exit")
            break
        time.sleep(interval)
