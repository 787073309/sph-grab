# -*- coding: utf-8 -*-
"""mitmproxy addon: 捕获视频号 CDN 视频下载流量, 自动落盘密文。

捕获 stodownload 响应并保存完整响应体 (密文文件),
同时记录 X-enclen 与 Range 便于排查。API JSON 不在此捕获。
用法: mitmdump -s capture_addon.py -p 8888 --ssl-insecure
配合微信主进程走代理 127.0.0.1:8888。
"""
import os
import time
import json

WORK = os.environ.get("SPH_GRAB_WORK", os.path.join(os.path.expanduser("~"), "sph-grab-work"))
CAPTURE_DIR = os.path.join(WORK, "capture")
LOG = os.path.join(WORK, "capture.log")


def _log(line):
    os.makedirs(WORK, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + line + "\n")


def load(loader):
    os.makedirs(CAPTURE_DIR, exist_ok=True)


def response(flow):
    url = flow.request.pretty_url
    if "stodownload" not in url:
        return
    body = flow.response.raw_content or b""
    enc = flow.response.headers.get("X-enclen", "0")
    rng = flow.request.headers.get("range", "-")
    _log(f"VID range={rng} enclen={enc} len={len(body)} {url[:120]}")
    if not body or flow.response.status_code not in (200, 206):
        return
    # 完整 200 响应且足够大 → 保存密文文件
    if flow.response.status_code == 200 and len(body) > 10 * 1024 * 1024:
        fn = os.path.join(CAPTURE_DIR, f"video_{int(time.time())}.bin")
        with open(fn, "wb") as f:
            f.write(body)
        meta = {"url": url, "enclen": enc, "size": len(body), "time": time.time()}
        with open(fn + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        _log(f"SAVED {fn} ({len(body)}B, X-enclen={enc})")
