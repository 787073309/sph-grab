---
name: sph-grab
version: 0.2
description: 保存微信视频号直播回放为标准 MP4（Windows）。主流程：mitmproxy 抓一个完整 CDN URL + 内存快照拿明文头 → 脚本直接 Range 下载全量密文 → 拼装验证，每课约 10 分钟。仅用于备份用户自己有权访问的内容。
---

# sph-grab: 微信视频号直播回放保存

> ⚠️ **合规边界**：仅用于备份用户自己有权访问的内容（如自己账号的回放）。不得用于下载他人付费内容或二次分发。开始前向用户确认目标视频属于其本人或已获授权。

工具在本目录 `tool/` 下（纯 Python 标准库 + mitmproxy + ffmpeg，Windows 10/11）。详细原理见 `tool/README.md`。

## 合规与清理

- 目标视频须是用户本人账号的回放或已获授权；开始前确认。
- 含 token 的 `capture/full_urls.txt` 仅本机临时使用，全部抓完后删除。
- 结束后恢复系统代理为用户原设置（如 v2rayN 的 127.0.0.1:10808）。

## 主流程（推荐，已 5 课验证）

总耗时约 10 分钟/课；用户只需播放 30 秒。

### 1. 环境布置

```powershell
# 新建独立 work 目录（每课一个）
mkdir D:\sph-grab-work\<课名>

# mitmdump（SPH_GRAB_WORK 必须指向当前课目录，否则密文落错地方）
$env:SPH_GRAB_WORK = "D:\sph-grab-work\<课名>"
mitmdump -s <skill目录>\tool\capture_addon.py -p 8888
```

系统代理指到 `127.0.0.1:8888`（`HKCU\...\Internet Settings` 的 ProxyEnable=1、ProxyServer=127.0.0.1:8888）。注意：用户若退出 v2rayN，ProxyEnable 会被清 0，需重新启用；若用户开着 v2rayN 又改了注册表，先重启 mitmdump。首次使用需在微信里打开任意网页安装 mitmproxy CA 证书。不加 `--ssl-insecure`（密文走明文 HTTP，无需 weaken TLS）。

### 2. 监控快照（后台运行）

```powershell
python <skill目录>\tool\sph_grab.py watch --work D:\sph-grab-work\<课名> --wait 0 --interval 5
```

`--wait 0` = 无限等待（0 或负数都是无限）。watcher 用严格 mvhd 指纹（size=0x6c + mvhd + timescale=1000），空闲进程的 JS 残留不会误触发。

让用户在微信里**正常播放 30 秒**即可（不用快进）。预期日志：

- `TRIGGER pid <pid> ... -> snap_*.bin`（快照数百 MB）
- `FULLURL saved`（完整 token URL 落盘到 capture/full_urls.txt）

### 3. 探测大小 + 全量下载

```powershell
# 1 字节 Range 探测总大小（响应头 Content-Range: bytes 0-0/<TOTAL>）
# 然后全量下载（8MB 分块、断点续传，约 7MB/s）
python <skill目录>\tool\direct_download.py <work>\capture\full_urls.txt <work>\capture\video_full.bin <TOTAL>
```

要点：

- URL 必须是**当前播放会话**的（key 每会话动态下发，密文与快照须同会话配对）。
- token 会过期，下载失败就重抓（让用户重新播放 30 秒）。
- 同一 work 目录里 full_urls.txt 有多行时取**最后一行**（最新的）。

### 4. 拼装 + 验证

```powershell
# --duration 用快照里的精确毫秒值！页面显示 183:51 ≠ 183*60+51 整秒，
# 真实值可能是 11031.979 秒；差几百毫秒会匹配失败。
# 拿不准就先不带 --duration 跑 build，从日志读识别到的时长。
python <skill目录>\tool\sph_grab.py build --work <work> --cipher <work>\capture\video_full.bin --out <成品>.mp4 --duration <精确秒>
```

三条验证全过才算成功：

- `top-level boxes: ftyp, moov, free, mdat` 且 box 链闭合
- `ffprobe duration` 与页面显示时长吻合（±1 秒内）
- `ffmpeg -v error -i <成品> -f null -` 退出码 0（全文件解码无错）

### 5. 收尾（全部课抓完后）

- 恢复系统代理（改回用户原代理，如 127.0.0.1:10808）。
- 停 mitmdump 与 watcher。
- 删除各课 `capture/full_urls.txt`（含 token）。
- 询问是否清理 work 目录的密文/快照大文件（每课数百 MB）。

## 备用流程（直接下载失败时）

若 CDN 拒绝直接下载（未验证会遇到），退回旧路线：让用户全程播放并分段快进，靠 capture_addon 的 206 分块聚合攒密文。缺点：快进只拉对应区间会留洞，通常攒不齐，仅适合短视频。另 `auto` 模式（监控+自动 build 一条龙）仍可用，见 tool/README.md。

## 常见故障

- **快照/URL 没出现**：先查流量过了 mitmdump 没有（mitmdump 窗口有 stodownload 行）；没过就是系统代理没生效或 ProxyEnable=0。
- **URL 落到了别的课的 capture 目录**：SPH_GRAB_WORK 没切。URL 文件手动复制过来也能用（按时间取最新行）。
- **build 匹配失败 / 「未找到合格明文头」**：`--duration` 不匹配（去精确毫秒值）或快照与密文不同会话。
- **Claude Code 后台任务被杀**：系统内存压力回收（可用 `CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP=1` 关闭），不是程序故障。
- **杀软告警**：ReadProcessMemory 属正常只读行为，由用户判断放行。

## 实施注意

- 快照会写数百 MB 到 work 目录，结束后可清理 `snap_*.bin`。
- 播放器进程退出后解密现场消失；抓完快照即可关页面（直接下载不依赖播放器）。
- Windows 下用 Claude Code 操作注册表时 `reg query` 的 `/v` 要写成 `//v`。
