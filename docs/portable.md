# SWAS · Windows x64 首次使用

> v0.1.1 会在启动时[自动检查更新](#自动更新与检查)。已有 v0.1.0 请按[旧版升级步骤](#从-v010-升级)操作。首次安装请下载完整便携包。

1. 从 [GitHub Releases](https://github.com/RrkwM/SWAS/releases) 下载 `SWAS-v0.1.2-windows-x64.zip` 和 `SHA256SUMS.txt`。用 PowerShell 的 `Get-FileHash .\SWAS-v0.1.2-windows-x64.zip` 对照 SHA-256。GitHub 自动生成的 Source code 压缩包只供开发使用。
2. 解压整个文件夹至当前用户可写的新目录。建议短路径，如 `D:\Games\SWAS`。运行 `SWAS.exe`。无需管理员权限、系统 Python、Git、Node.js 或 Conda。本次启动器未作数字签名。
3. 首次运行需要能访问 GitHub、api.github.com、GitHub Releases、codeload.github.com、raw.githubusercontent.com 和 files.pythonhosted.org。约 76 MB 的外部依赖会按 [版本锁](https://github.com/RrkwM/SWAS/blob/v0.1.2/portable.lock.json) 校验，后续可离线启动 WebUI。下载中断可重新运行。不要关闭 HTTPS 或摘要校验。
4. 启动器在打开网页前检查 ADB。已有可用版本就直接复用，缺少时请在 Windows 确认框里选择是否从 Google 下载。此时不连接设备。
5. 浏览器自动打开本机 [WebUI](http://127.0.0.1:22267/)。打开 `config/deploy.yaml`，只在自己的浏览器中输入 Backend 下的 Password，点击「登录」或按回车。请勿公开此文件、登录口令、配置数据库、日志或设备信息。
6. 初始所有玩法均关闭。先确保手机或模拟器已打开游戏并停留在常规界面，点击左侧「启动」即可自动连接唯一在线设备并在「Overview」查看实时画面；随后进入各分类页面，点击任意玩法卡片右上角的「已关闭」斜角徽标开启需要的任务。

## 使用游戏任务

- 打开游戏并停留在主岛、世界地图或次元之门等常规界面。只打开 WebUI 不会搜索设备；点击「启动」后会立即按「通用设置 → 游戏设备」自动查找并连接唯一在线设备，并抓取首帧画面。若所有玩法仍为关闭状态，日志会明确提示如何开启任务卡片。
- 在「通用设置 → 游戏设备」将设备序列号或地址设为 `auto`，留空效果相同。只有一个在线连接时会自动使用。找不到设备时，请开启手机 USB 调试、允许电脑连接，或开启模拟器的 ADB 调试。多台设备或同机 USB 和无线同时在线时会暂停。请从日志复制目标序列号或 `IP:端口` 填入该栏。
- **「ADB 路径」留空即可。** SWAS 会查找根目录里的 `platform-tools/adb.exe`、系统 PATH、Android SDK 常用位置、SWAS 已校验的缓存和 Alasio 识别到的模拟器自带 ADB。用本地 `adb version` 检查能否运行。已有可用 ADB 但设备不在线时，只提示检查连接。
- **如果电脑上没有可用的 ADB**，启动 `SWAS.exe` 时 Windows 会弹出确认框。「否」在浏览器查看 [Google Android SDK 许可条款](https://developer.android.com/studio/terms)，「是」表示已阅读并同意，随后 SWAS 从 `dl.google.com` 下载 Windows 版 [Platform-Tools](https://developer.android.com/tools/releases/platform-tools) 37.0.3（约 8 MB），完成校验后再打开 WebUI。「取消」会跳过本次下载，仍可打开设置。网络失败或取消后，重启 `SWAS.exe` 即可重试。游戏任务中不会弹出下载提示。
- **下载与缓存**　SWAS 检查整包长度和 SHA-256，单独校验 ADB、两个 DLL、许可说明与版本信息，仅保存这五个文件到 `runtime/platform-tools`。复用前会重新校验。不会修改系统 PATH、覆盖你放置的工具或在其他目录安装软件。更新 SWAS 时保留缓存。若要禁用此下载，可设置环境变量 `SWAS_ADB_DOWNLOAD=0`。
- **指定已有 ADB**　界面填写的 `adb.exe` 绝对路径优先，其次使用环境变量 `SWAS_ADB_PATH`。显式路径无效会暂停，清空或更正后重新启动任务即可。若无法连接 Google，可从 [Android 官方网站](https://developer.android.com/tools/releases/platform-tools) 获取 Windows 版，解压后将整个 `platform-tools` 文件夹放在 SWAS 根目录。
- **换机或连接地址变化**时，程序会在连接前暂停。可在配置列表选择对应配置。同一个游戏账号可在“通用设置 → 游戏设备 → 设备变化时使用的配置”选择“同号换机，沿用当前配置”，然后重新启动。确认仅对本次提示的设备有效，保留原配置、预算及账本。请先结清原设备上的批次及待确认交易。程序无法判断同一设备内是否换了游戏账号，切换账号时请自行选择对应配置。
- 新配置的 20 个玩法均关闭。开启主岛收菜默认收三类可见资源，自动读取建筑满仓时间，缺少读数时约 4 小时后复查。每日福利默认全选，每日任务只领奖。九名限时 NPC 默认全选，单轮上限为 0 表示不限制场次，保留白翅膀后按冷却再来。迷宫宝箱默认手选，也可按中文顺序自动选。
- 商店、兑换和制作每项只填一个份数，0 跳过，正数即允许购买到所填上限。预算为 0 不额外限额，魔力石仍受通用比例保护。**补体、出售和清包要单独开启**。红水晶和友情点补体预算为 0 不购买。当前定时魔法商店仅开放未知召唤书，其他未实机校准的空壳选项已隐藏；兑换与周制作仍受[实测范围](https://github.com/RrkwM/SWAS/blob/main/docs/phase4.md)限制。探索、特殊地下城、公会对手与围剿战当前仅提供时间/报价或预览检查。
- 停止前先按 WebUI 中的圆形暂停按钮，待回到“启动”状态再在控制台按 Ctrl+C。关闭网页不会停止调度。

## 从 v0.1.0 升级

1. 先完成原设备上的连战和待确认交易。在 WebUI 暂停任务，退出控制台并等候进程结束。只关网页不会停止程序。备份整个 `config` 和 `runtime`，保留原件在原目录。
2. 从 [v0.1.2 发布页](https://github.com/RrkwM/SWAS/releases/tag/v0.1.2) 下载 `SWAS-Update.exe`，用 `Get-FileHash .\SWAS-Update.exe` 和同页的 `SHA256SUMS.txt` 核对。把工具放到原来的 `SWAS.exe` 旁边，双击运行。不要改名覆盖旧启动器。
3. 等待下载和检查完成，重新双击原目录的 `SWAS.exe`。更新器查找最新正式版，保留原配置、账本、日志和 `platform-tools`，已安装的依赖会按新版本的校验值复用或重建。程序目录里的自定义代码和资源可能被替换。
4. 窗口意外关闭时，请先退出所有 SWAS 进程，再次运行 `SWAS-Update.exe`。若出现 `.swas-pending`，请保留它供恢复使用。升级成功后，旧程序在同目录的 `.swas-backup-*` 中。确认新版正常后可按需清理。此备份不含玩家配置，切勿用旧程序覆盖已迁移的数据库。

## 自动更新与检查

v0.1.1 起，正常启动会在打开 WebUI 前检查 GitHub 最新正式版。成功检查后 24 小时内不重复检查。发现更高版本时自动下载完整便携包，核对 GitHub 提供的文件长度和 SHA-256，在独立目录运行新版 `--check`，成功后才替换程序。不会在战斗中途更新。无法联网或校验失败时保留旧程序，首次安装外部依赖仍需要联网。

| 操作 | 使用方法 |
|---|---|
| 立即检查并更新，完成后退出 | `.\SWAS.exe --update` |
| 本次跳过版本检查 | `.\SWAS.exe --no-update` |
| 长期关闭自动更新 | 将当前用户环境变量 `SWAS_AUTO_UPDATE` 设为 `0`，重新打开终端或重新登录后生效。删除该变量可恢复 |
| 校验安装与依赖，跳过版本更新与 ADB 准备 | `.\SWAS.exe --check` |

启动器与独立升级工具使用同一份程序，文件名决定默认操作。若希望手动控制升级，可在首次启动前关闭自动更新。下载与校验信任本项目的 GitHub 发布渠道，没有额外的独立数字签名。

## 配置迁移与故障排查

从旧版升级后，已启用或保存过选择的日常任务会尽量保留原选择。收菜按资源合并，同类任一建筑原先设置过有效间隔就会启用该类。旧版只查看报价的项目不会变成购买授权，只有原先明确启用消费、选中商品且有正预算的项目才保留购买份数；已移除的空壳开关与开发期探针会在升级时自动清理。迷宫宝箱默认手动领取。建议首次运行前核对这些设置。

- 在解压目录执行 `.\SWAS.exe --check`。首次会联网准备依赖，再检查 Python、宿主、前端、任务索引、Maa 及 OCR，全程不连接设备。
- 端口被占用时可用 `.\SWAS.exe --port 22268`，无需自动打开浏览器时加 `--no-browser`。
- WebUI 启动依赖下载失败时可从版本锁对应的上游获取同名文件，放在 `toolkit\downloads\` 后重新启动。已安装的依赖如损坏，请重新解压到空目录。
- 先结清批次，退出调度和 WebUI 后，完整备份 `config` 与 `runtime`。若需手动迁移到另一安装目录，请在同一磁盘卷内一起移动这两个原目录，保留数据库文件身份和账本。即使同盘复制数据库也可能改变文件身份，触发账本保护。恢复备份时请先人工核账，不要覆盖未决交易或运行中的批次。请勿上传用过的安装目录。

## 打包来源

发行目录含 CPython 3.12.16、运行所需 DLL 和固定版本的基础 Python 依赖。Python 及 DLL 来源与许可在 `toolkit/licenses`，各 Python 包许可随其发行元数据保留。首次启动从上游下载 [Alasio 固定源码](https://github.com/LmeSzinc/Alasio/tree/858eb2df881d10d4bceb6ae2318932708a5443bf)、[2.0.8 官方前端](https://github.com/LmeSzinc/Alasio/releases/tag/v2.0.8)、[MaaFramework](https://pypi.org/project/MaaFw/6.0.0/)、[MaaAgentBinary](https://pypi.org/project/MaaAgentBinary/1.0.1/) 与 [简中 PP-OCRv5 模型](https://github.com/MaaXYZ/MaaCommonAssets/tree/dabcd4681ac990dc4361de26416d986abd80e4aa/OCR/ppocr_v5/zh_cn)。模型、设备标识、个人配置和登录凭据不随仓库或 ZIP 分发。

开发者按 README 创建锁定环境后可用 `.\.venv\python.exe -m tools.portable --models-only` 安装模型。打包命令为 `.\.venv\python.exe -m tools.package_release`，需保留 conda 包缓存及 Windows 自带的 .NET Framework 4.x 编译器，输出目录为 `dist`。所有开发期离线校验脚本、测试集与阶段验收文档（`tests/`、`tools/verify.py`、`tools/check_pipeline.py`、`tools/bootstrap.py`、`AGENTS.md`、`docs/phase*.md` 等）均标记为 Dev-only，打包时由 `package_release.py` 强制排除，不进入发行 ZIP。
