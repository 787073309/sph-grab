---
name: sph-grab
description: 保存微信视频号直播回放为标准 MP4（Windows）。可分享链接的普通视频走 URL 直接下载；「不可分享外链、只能在微信里播放」的回放走 sph-grab 工具（mitmproxy 抓密文 + 进程内存提取解密头 + 拼装验证）。仅用于备份用户自己有权访问的内容。
---

# sph-grab: 微信视频号直播回放保存

> ⚠️ **合规边界**：仅用于备份用户自己有权访问的内容（如自己账号的回放）。不得用于下载他人付费内容或二次分发。开始前向用户确认目标视频属于其本人或已获授权。

工具脚本在本目录（仓库根）下（纯 Python 标准库，Windows 10/11，无需管理员权限）。详细原理与故障排查见 `README.md`。

**安装为 Claude Code skill**：把本仓库整体克隆（或复制）到 `C:\Users\<你>\.claude\skills\sph-grab\` 即可，重启 Claude Code 后自动识别。

## 第一步：判断视频类型

1. **可分享外链**（普通视频号帖子/视频，右键或分享能拿到 `channels.weixin.qq.com` 链接）→ 优先走简单路径：用 WebFetch/HTTP 客户端解析页面拿 CDN 地址直接下载，通常不需要本工具。
2. **不可分享外链**（直播回放、仅限微信内播放）→ 必须走下面的完整流程。

## 完整流程（不可分享回放）

前置条件：微信 PC 版已登录；可选安装 `mitmproxy` 与 `ffmpeg/ffprobe`（无 mitmproxy 时用户可手动提供密文文件）。

自动化下限：**用户必须在微信里真实播放目标回放 30 秒以上**（哪怕只播 30 秒），解密后的 MP4 头才会进入播放器进程内存；播放器进程退出后现场消失。提前告知用户这一点。

### 阶段 1：流量捕获（终端 1，常驻）

```powershell
$env:SPH_GRAB_WORK = "D:\sph-grab-work"
mitmdump -s capture_addon.py -p 8888 --ssl-insecure
```

让系统代理指向 `127.0.0.1:8888`（微信主进程的明文 HTTP 下载会走它）。首次使用需在微信里打开任意网页安装 mitmproxy CA 证书。

### 阶段 2：一条龙监控提取（终端 2）

```powershell
python sph_grab.py auto --work D:\sph-grab-work --wait 600 --out final.mp4 --duration <预期秒数>
```

启动后让用户去微信播放回放 30 秒+。`--duration` 从回放页面显示的时长换算（如 190:54 ≈ 11454.92 秒），用于精确指纹匹配与成品校验，强烈建议提供。

### 阶段 3：判定成功

依次出现才算成功：

- `merged N copies, conflict bytes: 0`（多拷贝逐字节一致）
- `top-level boxes: ftyp(...), moov(...), ... mdat(...)` 且 box 链闭合
- `ffprobe duration` 与预期一致

## 分步模式（调试用）

- `watch`：只监控快照，Ctrl+C 停
- `snap --pid <pid>`：手动对某进程快照
- `build --cipher <密文> --duration <秒>`：从快照 + 密文拼装验证

## 常见故障

- **「未找到合格明文头」**：回放未播放够 30 秒、快照发生在播放结束之后、或 `--duration` 不匹配（去掉该参数重试可看识别到的所有时长）。
- **快照后无产出**：播放器进程已退出（现场消失），需重新播放并在播放期间完成监控。
- **conflict bytes 非 0**：拷贝质量差，多播一次多取几份拷贝。
- **杀软告警**：ReadProcessMemory 属正常只读行为，由用户判断放行。

## 实施注意

- 快照会写数百 MB 临时文件到 work 目录，结束后可清理 `snap_*.bin`。
- 建议用户播放全程保持监控运行；播放中分段播放多次可积累更多明文头拷贝，提高合并质量。
