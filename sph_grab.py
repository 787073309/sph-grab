# -*- coding: utf-8 -*-
"""sph-grab: 微信视频号直播回放保存工具 (主入口 CLI)。

模式:
  watch    启动内存监控, 等待微信播放回放并自动快照 (Ctrl+C 停止)
  build    从快照 + 密文文件拼装成品 MP4 并验证
  auto     一条龙: 监控(限时) → 提取 → 拼装 → 验证
  snap     立即对指定 pid 做一次全量快照

示例:
  python sph_grab.py watch  --work work
  python sph_grab.py build  --cipher video.bin --duration 11454.92 --out final.mp4
  python sph_grab.py auto   --cipher video.bin --out final.mp4 --wait 600
"""
import argparse
import glob
import os
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
HDR_LEN = 131072  # 视频号加密区长度 (X-enclen, 当前观测恒为 128KB)


def _log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _ffprobe_duration(path):
    """用 ffprobe 读取时长, 不可用时返回 None。"""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip())
    except Exception:
        return None


def cmd_watch(args):
    from memwatch import watch
    watch(args.work, interval=args.interval,
          duration=None if args.wait == 0 else abs(args.wait), log=_log)


def cmd_snap(args):
    from memwatch import snapshot, has_mvhd
    ok, mb = has_mvhd(args.pid)
    _log(f"pid {args.pid}: mvhd={ok} mem={mb}MB")
    if not ok:
        _log("该进程内存中未见 mvhd (回放未播放或已退出), 不执行快照")
        return 1
    out = os.path.join(args.work, f"snap_{args.pid}_{int(time.time())}.bin")
    os.makedirs(args.work, exist_ok=True)
    total, cost = snapshot(args.pid, out)
    _log(f"snapshot {total >> 20}MB in {cost:.0f}s -> {out}")
    return 0


def cmd_build(args):
    from headgrab import extract_header
    from assemble import assemble, verify_chain
    os.makedirs(args.work, exist_ok=True)
    _log(f"从 {args.work} 的快照提取明文头 ...")
    ts = None
    dur_ms = None
    if args.duration:
        dur_ms = round(args.duration * 1000)
        ts = 1000
    header, copies = extract_header(
        args.work, HDR_LEN,
        timescale=ts, duration=dur_ms, log=_log)
    if header is None:
        _log("未找到合格明文头。请确认: 回放已播放 30 秒+ 且监控/快照发生在播放期间")
        return 1
    if copies < 2:
        _log(f"只有 {copies} 份拷贝, 建议多播一次以获取更多拷贝交叉校验 (仍继续)")
    with open(os.path.join(args.work, "merged_header.bin"), "wb") as f:
        f.write(header)
    _log(f"明文头 {len(header)}B 已存 merged_header.bin")
    _log(f"拼装成品: {args.cipher} + header -> {args.out}")
    size = assemble(header, args.cipher, args.out)
    _log(f"成品 {size}B")
    ok, dur = verify_chain(args.out, log=_log)
    if not ok:
        _log("box 链未闭合, 成品可能不完整")
        return 2
    pd = _ffprobe_duration(args.out)
    if pd:
        _log(f"ffprobe duration = {pd:.2f}s")
    if args.duration and pd and abs(pd - args.duration) > 5:
        _log(f"时长与预期 {args.duration:.0f}s 偏差过大, 请人工确认")
        return 3
    _log(f"完成 -> {args.out}")
    return 0


def cmd_auto(args):
    """一条龙: 先限时监控等播放, 之后自动提取+拼装+验证。
    密文文件来源: work/capture/ (mitmproxy addon 保存) 或 --cipher 指定。"""
    from memwatch import watch
    cipher = args.cipher
    if not cipher:
        cands = sorted(
            glob.glob(os.path.join(args.work, "capture", "video_*.bin")),
            key=os.path.getmtime)
        if cands:
            cipher = cands[-1]
            args.cipher = cipher  # 回写, 否则 cmd_build 拿到 None
            _log(f"使用最新捕获的密文: {cipher}")
        else:
            _log("work/capture/ 无密文文件。请先启动 mitmdump 捕获下载流量, "
                 "或用 --cipher 直接指定密文路径")
            return 1
    if args.wait != 0:
        wait_desc = "无限等待" if args.wait < 0 else f"{args.wait:g}s 内"
        _log(f"进入监控 ({wait_desc}播放回放即可) ...")
        watch(args.work, interval=args.interval,
              duration=None if args.wait < 0 else args.wait, log=_log)
    return cmd_build(args)


def main():
    ap = argparse.ArgumentParser(description="微信视频号直播回放保存工具")
    ap.add_argument("mode", choices=["watch", "build", "auto", "snap"])
    ap.add_argument("--work", default="sph-grab-work", help="工作目录 (快照/捕获/中间产物)")
    ap.add_argument("--cipher", help="CDN 密文文件路径 (build/auto)")
    ap.add_argument("--out", default="final.mp4", help="成品输出路径")
    ap.add_argument("--duration", type=float, help="预期时长(秒), 用于指纹匹配与验证")
    ap.add_argument("--pid", type=int, help="snap 模式: 目标进程 pid")
    ap.add_argument("--interval", type=float, default=5.0, help="watch 轮询间隔秒")
    ap.add_argument("--wait", type=float, default=600,
                    help="watch/auto 最长等待秒 (0 或负数=无限等待)")
    args = ap.parse_args()
    os.makedirs(args.work, exist_ok=True)
    if args.mode == "watch":
        sys.exit(cmd_watch(args))
    if args.mode == "snap":
        sys.exit(cmd_snap(args))
    if args.mode == "build":
        if not args.cipher:
            print("build 需要 --cipher <密文文件>", file=sys.stderr)
            sys.exit(2)
        sys.exit(cmd_build(args))
    if args.mode == "auto":
        sys.exit(cmd_auto(args))


if __name__ == "__main__":
    main()
