# sph-grab

微信视频号直播回放保存工具（Windows）。把「只能在微信里播放、无法分享外链」的回放视频还原成标准 MP4 文件。

> ⚠️ **仅用于备份你自己有权访问的内容**（如自己账号的回放）。请勿用于下载他人付费内容或二次分发。

## 目录

1. [原理（30 秒版）](#原理30-秒版)
2. [环境要求](#环境要求)
3. [快速上手：一条龙流程](#快速上手一条龙流程)
4. [分步模式详解](#分步模式详解)
5. [如何判断成功](#如何判断成功)
6. [常见问题排查](#常见问题排查)
7. [已知边界](#已知边界)
8. [文件说明](#文件说明)

---

## 原理（30 秒版）

视频号 CDN 视频只有**前 128KB 加密**（ISAAC64 流密码，密钥走微信私有协议，无法抓包），其余部分是明文。播放器播放时会把**解密后的完整 MP4 头（ftyp + moov 索引）**放进进程内存。本工具的做法：

1. 用 mitmproxy 抓 CDN 下载流量，保存密文文件
2. 监控微信播放器进程（WeChatAppEx），发现视频索引指纹（mvhd box）后自动全量快照进程内存
3. 从快照中按指纹链（mvhd → moov → ftyp）定位明文头，多份拷贝逐字节投票合并
4. 明文头 + 密文文件的明文区拼接 → box 链闭合校验 + ffprobe 时长验证

全程只读取本机用户态可读内存（PROCESS_VM_READ），不注入、不修改目标进程。识别靠字节指纹而非固定内存地址，对微信版本更新抗性较好。

## 环境要求

- Windows 10/11 + Python 3.8+（**无需管理员权限**）
- 微信 PC 版已登录
- 可选（捕获密文用）：`pip install mitmproxy`
- 可选（验证用）：ffmpeg/ffprobe（不加也能跑，只是少了时长校验）

## 安装为 Claude Code skill

本仓库自带 `SKILL.md`，可注册为 Claude Code 技能，之后对话里说「用 sph-grab 抓回放」即可走引导式流程：

```powershell
git clone https://github.com/787073309/sph-grab.git "$env:USERPROFILE\.claude\skills\sph-grab"
```

重启 Claude Code 即生效（用户级技能，对所有项目可用）。

## 快速上手：一条龙流程

三个准备动作，然后两条命令。

### 准备

**1. 选定工作目录**（快照/捕获/中间产物都放这里，需要数 GB 临时空间）：

```powershell
$env:SPH_GRAB_WORK = "D:\sph-grab-work"
```

**2. 终端 1 启动流量捕获**：

```powershell
mitmdump -s capture_addon.py -p 8888 --ssl-insecure
```

首次使用需在微信里随便打开一个网页，安装 mitmproxy CA 证书（只做一次）。然后把**系统代理**设为 `127.0.0.1:8888`——微信主进程的明文 HTTP 视频下载会走它。

**3. 找到回放时长**：在微信里打开目标回放页面，记下显示的时长（如 `190:54`），换算成秒：`190*60 + 54 = 11454` 秒。

### 运行

**终端 2 启动一条龙**：

```powershell
python sph_grab.py auto --work D:\sph-grab-work --wait 600 --out final.mp4 --duration 11454.92
```

然后**去微信里播放目标回放 30 秒以上**。工具会自动完成：等播放 → 快照 → 提取明文头 → 用最新捕获的密文拼装 → 验证输出。

命令参数说明：

| 参数 | 说明 |
|------|------|
| `--work` | 工作目录（快照、捕获、中间产物） |
| `--wait` | 最长等待播放的秒数，超时退出（`0` = 一直等） |
| `--out` | 成品输出路径 |
| `--duration` | 预期时长（秒），用于精确指纹匹配与成品校验 |
| `--cipher` | 直接指定密文文件（跳过流量捕获时用） |
| `--interval` | 进程轮询间隔秒数（默认 5） |

> `--duration` 强烈建议提供：它让指纹匹配从「所有 timescale=1000 的视频头」收窄到「时长精确匹配的那一个」，还能在成品校验时兜底。

### 之后

完成后可以还原系统代理、停掉 mitmdump。工作目录里的 `snap_*.bin`（数百 MB 快照）确认成品没问题后可删。

## 分步模式详解

调试或想手动控制每一步时用。

**watch：只监控快照**（播放期间运行，Ctrl+C 停）：

```powershell
python sph_grab.py watch --work D:\sph-grab-work
```

发现含 mvhd 指纹的播放器进程即自动快照，一个进程只抓一次。播放中暂停/继续播放可制造更多进程状态，积累更多明文头拷贝。

**snap：手动对指定进程快照**（先用任务管理器看 pid）：

```powershell
python sph_grab.py snap --pid 12345 --work D:\sph-grab-work
```

**build：从快照 + 密文拼装成品**（密文来自 `work/capture/video_*.bin` 或手动提供）：

```powershell
python sph_grab.py build --cipher video.bin --duration 11454.92 --out final.mp4
```

退出码：`0` 成功；`1` 未找到合格明文头；`2` box 链未闭合；`3` 成品时长与预期偏差超 5 秒。

## 如何判断成功

依次看到这些输出才算成功：

```
merged N copies, conflict bytes: 0
top-level boxes: ftyp(32), moov(12135196), free(8), mdat(647265873)
mvhd: timescale=1000 duration=11454920 (11454.92s)
ffprobe duration = 11454.92s
完成 -> final.mp4
```

**三条判定标准**：

- **conflict bytes = 0**：多份明文头拷贝逐字节完全一致，头数据可信
- **box 链闭合**：顶层 ftyp → moov → free → mdat 首尾相接、mdat 大小精确到文件尾，结构无损
- **ffprobe 时长与预期一致**：成品可被标准播放器索引，时长匹配说明 moov 完整正确

建议最后用播放器实际拖动进度条验证几个随机位置。

## 常见问题排查

**「未找到合格明文头」（退出码 1）**

按顺序检查：回放是否真实播放了 30 秒以上；监控/快照是否发生在播放期间（播放结束再快照就晚了，解密现场可能已被清理）；`--duration` 是否算错（去掉该参数重跑 build，日志会显示快照里识别到的所有时长，帮你定位真实值）。

**auto 结束报「work/capture/ 无密文文件」**

mitmdump 没在跑、系统代理没设置、或回放还没开始播放（密文是播放时下载的）。看 `work/capture.log` 确认流量是否进来。

**快照很大但提取不到头**

拷贝全被 0 洞过滤（内存分页未换入）。多播放几次、每次多播一会儿再快照，多份拷贝投票可以互补。

**conflict bytes 非 0**

拷贝之间有字节冲突，通常是混入了坏拷贝。多播一次多积累几份干净拷贝重跑 build。

**杀毒软件告警**

ReadProcessMemory 是正常只读读取，不注入不修改，自行判断放行。

**OpenProcess 失败 err=5**

目标进程权限高于当前用户（少见）。以管理员重跑监控终端。

## 已知边界

- **必须在微信里真实播放回放**（哪怕 30 秒），解密头才会进内存——这是方法的物理下限，绕不过
- 播放器进程退出后解密现场消失，快照必须在播放期间完成（`auto`/`watch` 会自动触发）
- 加密区长度读取自流量中的 `X-enclen`，当前观测恒为 131072；若腾讯调整策略需同步改 `sph_grab.py` 的 `HDR_LEN`
- 快照期间播放器可能卡顿数秒（大量内存读取），属正常现象

## 文件说明

| 文件 | 职责 |
|------|------|
| `sph_grab.py` | CLI 主入口（watch / snap / build / auto 四模式） |
| `memwatch.py` | 播放器进程发现、mvhd 指纹探测、全量内存快照（流式写盘，内存占用 = 最大单 region） |
| `headgrab.py` | 快照中按指纹链提取明文头 + 多拷贝逐字节投票合并 |
| `assemble.py` | 明文头 + 密文明文区拼装 + box 链闭合验证 |
| `boxtools.py` | MP4 box 解析与时长提取工具库 |
| `capture_addon.py` | mitmproxy 插件，保存 stodownload 密文与 X-enclen |
