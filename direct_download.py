"""Direct Range downloader for sph-grab: pulls the FULL cipher from CDN
using the captured stodownload URL (same trick as lesson 3's 629MB grab).
Single-threaded sequential 8MB ranges with retry; direct connection
(v2rayN is off; CDN is domestic). Stops early if server closes support.
"""
import os
import sys
import time
import urllib.request

URL_FILE = sys.argv[1] if len(sys.argv) > 1 else None
OUT = sys.argv[2] if len(sys.argv) > 2 else None
TOTAL = int(sys.argv[3]) if len(sys.argv) > 3 else None
CHUNK = 8 * 1024 * 1024
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"

if not (URL_FILE and OUT and TOTAL):
    print("usage: direct_download.py <url_file> <out> <total_bytes>")
    sys.exit(2)

with open(URL_FILE, encoding="utf-8") as f:
    url = f.read().splitlines()[-1].strip()

part = OUT + ".part"
pos = os.path.getsize(part) if os.path.exists(part) else 0
t0 = time.time()
print(f"downloading {TOTAL} bytes from {url[:80]}... starting at {pos}", flush=True)
while pos < TOTAL:
    end = min(pos + CHUNK, TOTAL) - 1
    req = urllib.request.Request(url, headers={"Range": f"bytes={pos}-{end}", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            if r.status not in (206, 200):
                raise RuntimeError(f"HTTP {r.status}")
            data = r.read()
    except Exception as e:
        print(f"[{time.strftime('%H:%M:%S')}] error at {pos}: {e}; retry in 3s", flush=True)
        time.sleep(3)
        continue
    with open(part, "ab") as f:
        f.write(data)
    pos += len(data)
    print(f"[{time.strftime('%H:%M:%S')}] {pos*100.0/TOTAL:.1f}% ({pos>>20}/{TOTAL>>20} MB) "
          f"speed={pos/max(time.time()-t0,1)/1048576:.1f}MB/s", flush=True)
os.rename(part, OUT)
print(f"DONE {OUT} {os.path.getsize(OUT)} bytes", flush=True)
