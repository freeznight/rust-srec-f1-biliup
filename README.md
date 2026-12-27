# Live Content Pipeline · Rust-Srec F1

**本地优先的直播内容生产流水线** | A local-first Windows pipeline for recorded livestreams, danmu rendering and guarded publishing.

[架构](docs/architecture.md) · [本地内容工作台](docs/catalog.md) · [AI 切片](docs/ai-clips.md) · [更新记录](CHANGELOG.md) · [路线图](docs/roadmap.md) · [第三方组件](THIRD_PARTY_NOTICES.md) · [MIT](LICENSE)

- **可复查的录播后处理**：时间轴合并、越界弹幕跳过并记账、可选降噪及轻量音量平衡、F1 动态弹幕和本地 Emoji。
- **可靠投稿**：会话去重、文件完整性校验、B站回执对账；已开始的投稿不盲目重试。
- **独立本地工作流**：录像和原始 XML 不改动，结果、日志及账本保留本地。

| 模块 | 当前范围 |
|---|---|
| 自动录播后处理与 B 站投稿 | v0.3 延续 v0.2 稳定流程；默认只在本地处理 |
| Studio / 内容工作台 | v0.3 本地目录、分页筛选、版本绑定审核；原只读 Studio 保留 |
| AI 转写、对齐、高光切片、字幕和封面 | v0.3 实验性可选本地流程；需要用户安装模型并审核候选 |
| 抖音、快手适配 | [v0.4 投稿契约](docs/publish-contract.md)（仅本地 dry-run 与模拟传输；真实投稿适配待完成） |

**English:** The recorder remains independent. After a closed session, this project validates segment boundaries, merges synchronized media, optionally preprocesses audio, renders F1 danmu, and can submit authorized recordings through a separately installed Bilibili uploader. Public submission is disabled by default.

Rust-Srec 在一场直播结束时把会话 ID 交给本机队列。程序按分段顺序合并录像，保留原音频时间关系并做异步重采样，合并 XML，再渲染左下角动态弹幕。可选用 biliup 将完成的 F1 版以公开转载方式提交到 B 站。

**默认只做本地处理。** 一个实例绑定明确授权的直播间列表和一个投稿账号。请先确认录像与弹幕的发布授权。此仓库不含账号、录像、真实会话清单或投稿账本。

## 运行条件

- Windows 10/11、Python 3.11+、FFmpeg 和 FFprobe。需有 libx264、AAC 以及微软雅黑常规与粗体字体。
- 对接 Rust-Srec Desktop 0.9.1 本地服务，默认 7219 端口。输入为同名 FLV 和 XML，输出保留实际源画面尺寸；混合尺寸取最大实际画布，等比缩放与填充，H.264 CRF 15。时间按北京时间。
- 自动投稿适配 biliup CLI 1.3.8。使用“生活·日常”分区 21，适用于该分区的已授权直播录像。若账号无任何历史稿件，程序会因不能辨别空列表与解析异常而停在投稿前。
- 处理盘至少预留 20 GiB 和分段体积六倍中的较大值。分 P 需要额外空间。既有输出与中断文件会保留。

## 安装

将项目放到稳定目录。以下 PowerShell 命令在项目根目录执行。

```powershell
python -m pip install -r requirements.txt
Copy-Item -LiteralPath settings.example.json -Destination settings.json -ErrorAction Stop
python -X utf8 configure.py rooms
```

先核对 `settings.json` 的 `database` 路径。填入主播 UUID、名称、直播间原网址、录像目录、独立成品目录和 FFmpeg 所在目录。提前建立两个目录。可用正斜杠和环境变量。设置文件及本机状态默认被 Git 忽略。

```powershell
python -X utf8 configure.py validate
.\install-task.ps1 -Python (Get-Command python.exe).Source
python -X utf8 configure.py apply
python -X utf8 configure.py preview
```

- 安装脚本注册当前用户的 `RustSrec-F1-Queue`，只在登录或按需调用时启动。登录后恢复也需要录制端启动，请在桌面端启用登录自启。
- `apply` 通过本机官方 API 验证并保存工作流。按提示输入全权限 API 密钥，程序不保存。已配置不同工作流时拒绝覆盖。`preview` 需要一场已结束的录像，可加 `--session UUID` 指定会话。
- 已有其他处理任务时，确认原生任务能入队后停用它们的后续触发，等当前任务自然结束。确认路径和授权后再激活队列。

```powershell
New-Item -ItemType File -Path ACTIVE
Start-ScheduledTask -TaskName RustSrec-F1-Queue
python -X utf8 worker.py status
```

补处理一场用 `python -X utf8 worker.py one UUID`。批量补处理时将明确选定的 UUID 字符串数组写入本地 `history.json`，运行 `python -X utf8 worker.py history`。无需定时扫描录像盘。

## v0.2 新增配置

- `audio_preprocess`：新安装示例默认开启；旧配置未声明时保持音频直通。同步合并后进行音频专用处理（降噪、受限响度调整、高频瞬态保护），生成独立 M4A 与 JSON 收据，原始音频内容不覆盖。若处理后时长或输入身份不匹配，停止渲染而非猜测。
- `additional_rooms`：可选数组，每项填写 `streamer_id`、`name`、`room`，以及可选 `since_ms`（Unix 毫秒，下限）。与原有顶层房间配置合并为明确授权名单，第二个及后续房间使用独立会话目录。发布开关及账号仍是实例级，开启前逐一确认全部房间权限。
- 对已验证的分段区间，有限但落在区间外的弹幕不进入派生成片；记录 `outside_events` 及每段原始/有效/跳过数。无效或非有限的时间戳仍会报错。该规则不修复源视频内部的时间戳断点。

### 可选 Studio 只读预览

```powershell
python -X utf8 studio_preview.py --clips-root "D:/ClipWork"
```

访问 `http://127.0.0.1:7221/`。可不提供切片目录；默认读取本项目的 `sessions.sqlite3`，只读、无公开投稿或配置写入控制。每类展示最近100条，手动刷新。它不是未来的可编辑验收工作台，也不支持跨平台投稿状态同步。

## v0.3 可选内容工作台与 AI 切片

- [统一目录与本地验收工作台](docs/catalog.md)：分开长录播、已渲染短片和未渲染候选；查看当前版本，历史归档仍可访问。
- [可选本地转写与切片](docs/ai-clips.md)：显式允许名单、录制优先、本地模型/独立运行时、语义选择与私有审核；只生成一份 Mobile 安全区字幕成品，分平台封面独立。
- 公开投稿仍需明确授权。工作台验收本身不会上传作品；抖音/快手自动投稿不属于此版本。

## 启用公开投稿

用 biliup 登录后，在配置中填写可执行文件和登录文件路径。运行 `python -X utf8 configure.py account` 取得本地账号校验值，写到 `account_hash`。检查所有待发场次，确认授权后把 `publish` 改为 JSON 布尔值 `true`，再次运行 `configure.py validate` 并启动队列。**开启会提交已有的 ready 场次**。

程序生成“主播名 YYYY-MM-DD HH:mm 场”标题、来源、简介、标签和横版封面。它会检查创作中心账号和分区，限制单 P 时长与大小，必要时无重编码分 P，并校验分段前后音视频帧数。各 P 作为同一稿件提交。实际可见性、审核和平台规则以创作中心为准。

## 任务状态和恢复

| 状态 | 含义与处理 |
|---|---|
| queued / processing / ready | 已入队、处理中、等待投稿。登录或启动任务时继续。 |
| sending / receipt / review | 提交已开始、拿到回执、结果不明。只核实稿件，绝不自动重投。 |
| submitted | 已回查 BV、来源、公开标志、转载标志、标题和会话标记。审核通过与否需另查。 |
| failed / blocked | 处理或投稿前检查失败。处理原因后，在队列空闲时用 `python worker.py retry UUID`。 |

- 每场保留同步版、F1 版、合并 XML 与时间轴 JSON。查 `queue.log` 和对应的 UUID 日志。独立账本 `sessions.sqlite3` 使用会话主键、标题、SHA-256 与 BV 唯一约束。空闲时备份账本，勿通过删除账本来重试。
- 结果不明时核对所有状态的稿件、原直播间和简介内录制编号。用 `python publish.py check UUID` 回查。没有唯一匹配时交由人工核实。外部手动改标题或多机并行上传不在本地锁的保护范围。
- 新建空文件 `PAUSE` 可暂停后续任务，正在进行的步骤会自然结束。移走它再启动计划任务即可恢复。彻底停用时移除 Rust-Srec 会话结束工作流，并在队列空闲时禁用计划任务。
- Rust-Srec 侧的完成表示会话已交接。Execute 步骤最长 120 秒，总计最多 3 次。编码和上传由独立队列执行。运行期间只在待处理时检查录制端和相关进程。

## 测试和参考

`python -X utf8 -m unittest -v test_queue test_media test_f1_text test_audio_preprocess test_studio_preview` 使用临时数据库和本地生成的两段示例视频。测试不注册任务，不连接真实录制库，也不投稿。

[官方文档](https://docs.srec.rs/) · [API 密钥](https://docs.srec.rs/api/api-keys-mcp) · [Execute](https://docs.srec.rs/reference/processors) · [会话清单定义](https://github.com/hua0512/rust-srec/blob/rust-srec-v0.9.1/rust-srec/crates/srec-core/src/domain/processor.rs) · [biliup 投稿实现](https://github.com/biliup/biliup/blob/v1.3.8/crates/biliup-cli/src/uploader.rs)


## F1 表情渲染与可选本地素材

F1 按 Unicode 字素簇绘制文本和表情，保留普通文字符号（含 VS15）；已识别 Emoji 优先使用本地图像资源，否则回退到 Windows Segoe UI Emoji 字体。未知代号保留原文，缺失、损坏或多义图标不阻断渲染。原始 XML、视频时间轴、音频和投稿流程不变。

默认素材根目录为 `render_native.py` 同级 `emoji_assets`，也可用环境变量 `F1_EMOJI_ASSETS` 指定。渲染期间不会联网或自动下载资源。按以下结构放入有权使用的本地素材：

```
emoji_assets/
  douyin/
    info.json                      # {"stickers":[{"display_name":"[...]", "uri":"image.png"}]}
    static/
      image.png
  twemoji-v17.0.3.zip                # Twemoji v17.0.3 官方源码 ZIP
  fonts/                           # 可选：有相应许可的备用 TTF
```

标准 Emoji 可使用 [Twemoji v17.0.3 官方源码压缩包](https://github.com/jdecked/twemoji/releases/tag/v17.0.3) 中的 assets/72x72 PNG。保留署名及许可证：Twemoji graphics by Twitter and contributors，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)，见 [LICENSE-GRAPHICS](https://github.com/jdecked/twemoji/blob/v17.0.3/LICENSE-GRAPHICS)。可选字体也应保留其相应许可文件。

**本仓库不打包或下载抖音原素材及元数据。** 请只导入有权使用的资源。代号必须与本地表情名称精确匹配，图标文件必须位于 static 目录内；未知代号以文字显示，不猜测语义。

运行 `python -m unittest test_f1_text -v` 可进行离线表情测试。

## v0.3 release scope

This source release includes the local catalog/workbench and native-resolution recording outputs. [Optional local AI clipping](docs/ai-clips.md) remains experimental: room-scoped queue, resumable FireRed/VAD transcription, provisional candidate windows, explicit semantic selection, Qwen alignment and private platform-format rendering. Optional GPU environments and weights are user-supplied. Validate the optional pipeline on your device before enabling its watcher. No multi-platform publishing adapter or AI model is bundled.

### Native-resolution recording outputs

The merge canvas is chosen from actual segment dimensions (highest pixel area, even-sized for H.264). A homogeneous 720p or 1080p session retains its original dimensions; mixed segments are proportionally fitted to the largest original canvas with padding, never stretched. F1 danmu and subtitle layouts scale proportionally. Cover dimensions remain platform-specific. Re-encoding still uses the configured codecs/quality, so this is not lossless compression. Existing 720p outputs are not overwritten.

### Optional editorial desk (v0.5 candidate)

See [editorial review and receipt workflow](docs/editorial-desk.md). This loopback preview preserves decisions and draft edits, regenerates title-bearing covers and binds the explicitly submitted review to dry-run platform intents. Independent real-account acceptance is still required. No upload endpoint is enabled.
