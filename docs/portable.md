# SWAS v0.1.0 · Windows x64 首次使用

1. 从 [GitHub Releases](https://github.com/RrkwM/SWAS/releases) 下载 `SWAS-v0.1.0-windows-x64.zip` 和 `SHA256SUMS.txt`。用 PowerShell 的 `Get-FileHash .\SWAS-v0.1.0-windows-x64.zip` 对照 SHA-256。GitHub 自动生成的 Source code 压缩包只供开发使用。
2. 解压整个文件夹至当前用户可写的新目录。建议短路径，如 `D:\Games\SWAS`。运行 `SWAS.exe`。无需管理员权限、系统 Python、Git、Node.js 或 Conda。本次启动器未作数字签名。
3. 首次运行需要能访问 GitHub、GitHub Releases、codeload.github.com、raw.githubusercontent.com 和 files.pythonhosted.org。约 76 MB 的外部依赖会按 [版本锁](https://github.com/RrkwM/SWAS/blob/v0.1.0/portable.lock.json) 校验，后续可离线启动 WebUI。下载中断可重新运行。不要关闭 HTTPS 或摘要校验。
4. 浏览器自动打开本机 [WebUI](http://127.0.0.1:22267/)。打开 `config/deploy.yaml`，只在自己的浏览器中输入 Backend 下的 Password，按 Enter。请勿公开此文件、登录口令、配置数据库、日志或设备信息。
5. 初始所有玩法均关闭。可先在“调度验证”中开启一个离线探针并启动，确认下次执行时间更新后暂停。离线探针不需要安卓设备。

## 使用游戏任务

- 从 [Android 官方网站](https://developer.android.com/tools/releases/platform-tools) 下载适用于 Windows 的 SDK Platform-Tools，阅读并接受其条款后解压，使 `platform-tools\adb.exe` 与所需 DLL 保持在同一目录，`platform-tools` 文件夹与 `SWAS.exe` 同级。也可在启动前将环境变量 `SWAS_ADB_PATH` 指向已安装的 adb.exe 的绝对路径。
- 授权自己的测试设备，在 SWAS 目录的 PowerShell 执行 `.\platform-tools\adb.exe devices`，确认状态为 `device`。在 WebUI 的“通用设置 → 游戏设备 → ADB 设备序列号”填写完整标识。空值与 auto 不会连接。模拟器或无线设备必须先手动连接。
- 手动打开简体中文游戏并回到主岛。只有游戏任务获得执行权后才初始化控制器。启动器不自动启动游戏、不替换 ADB、不重启设备。
- **换机或连接地址变化**时，程序会在连接前暂停。可在配置列表选择对应配置。同一个游戏账号可在“通用设置 → 游戏设备 → 设备变化时使用的配置”选择“同号换机，沿用当前配置”，然后重新启动。确认仅对本次提示的设备有效，保留原配置、预算及账本。请先结清原设备上的批次及待确认交易。程序无法判断同一设备内是否换了游戏账号，切换账号时请自行选择对应配置。
- 先试主岛收菜或仅盘点日常。购物、补体、出售和制作请先了解 [README](https://github.com/RrkwM/SWAS/blob/v0.1.0/README.md) 与 [校准限制](https://github.com/RrkwM/SWAS/blob/v0.1.0/docs/phase4.md)。探索与特殊地下城只核查，不启动。公会对手和围剿只查窗口或预览。请勿将本工具用于真人对战。
- 停止前先按 WebUI 中的圆形暂停按钮，待回到“启动”状态再在控制台按 Ctrl+C。关闭网页不会停止调度。

## 检查与升级

- 在解压目录执行 `.\SWAS.exe --check`。首次会联网准备依赖，再检查 Python、宿主、前端、任务索引、Maa 及 OCR，全程不连接设备。
- 端口被占用时可用 `.\SWAS.exe --port 22268`，无需自动打开浏览器时加 `--no-browser`。
- 下载失败时可从版本锁对应的上游获取同名文件，放在 `toolkit\downloads\` 后重新启动。已安装的依赖如损坏，请重新解压到空目录。
- 先结清批次，退出调度和 WebUI 后，完整备份 `config` 与 `runtime`。升级时在同一磁盘卷内一起移动这两个原目录，保留数据库文件身份和账本。即使同盘复制数据库也可能改变文件身份，触发账本保护。恢复备份时请先人工核账，不要覆盖未决交易或运行中的批次。请勿上传用过的安装目录。

## 打包来源

发行目录含 CPython 3.12.16、运行所需 DLL 和固定版本的基础 Python 依赖。Python 及 DLL 来源与许可在 `toolkit/licenses`，各 Python 包许可随其发行元数据保留。首次启动从上游下载 [Alasio 固定源码](https://github.com/LmeSzinc/Alasio/tree/858eb2df881d10d4bceb6ae2318932708a5443bf)、[2.0.8 官方前端](https://github.com/LmeSzinc/Alasio/releases/tag/v2.0.8)、[MaaFramework](https://pypi.org/project/MaaFw/6.0.0/)、[MaaAgentBinary](https://pypi.org/project/MaaAgentBinary/1.0.1/) 与 [简中 PP-OCRv5 模型](https://github.com/MaaXYZ/MaaCommonAssets/tree/dabcd4681ac990dc4361de26416d986abd80e4aa/OCR/ppocr_v5/zh_cn)。模型、设备标识、个人配置和登录凭据不随仓库或 ZIP 分发。

开发者按 README 创建锁定环境后可用 `.\.venv\python.exe -m tools.portable --models-only` 安装模型。打包命令为 `.\.venv\python.exe -m tools.package_release`，需保留 conda 包缓存及 Windows 自带的 .NET Framework 4.x 编译器。输出目录为 `dist`。
