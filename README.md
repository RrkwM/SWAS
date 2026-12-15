# SWAS · 魔灵召唤自动化助手

当前版本是 **Phase 1 离线验证版**。可在本机打开 Alasio WebUI，修改全局资源授权，观察两个离线探针的时间表、日志和调度。MaaFramework 6.0.0 通过内存控制器验收。启动 WebUI 不会选择设备、连接 ADB 或执行游戏操作。

[Phase 1 离线报告](docs/phase1.md) · [Phase 0 基线](docs/phase0.md) · [离线截图资产索引表](docs/offline_screenshot_index.md) · [开发约定](AGENTS.md) · [资源与架构](docs/architecture_and_resource_map.md) · [资产迁移](docs/legacy_maasw_migration.md) · [v6 协议](docs/reference_maafw_pipeline_v6.md)

## 启动

已安装环境时，在仓库根目录用 PowerShell 运行下列命令。无需激活 Conda，也不用另起前端服务器。

```powershell
.\.venv\python.exe gui.py
```

1. 等待控制台显示启动完成，浏览器打开 [本机 WebUI](http://127.0.0.1:22267/)。端口被占用可运行 `.\.venv\python.exe gui.py --port 22268`，浏览器端口同步更改。
2. 首次启动会在本机 `config/deploy.yaml` 随机生成 `Backend.Password`。在本地编辑器打开该文件，复制这一项的值，在密码框按 **Enter** 登录。上游当前页面的“登录”按钮可能不提交。请勿分享此文件、口令或登录截图。
3. 打开 **SWAS → 通用设置 → 离线诊断**。可以开启详细日志、调整间隔（1–1440 分钟），在“日志字段优先级”中点“编辑”，拖动并保存。间隔作用于探针下一次执行后的排期。
4. 在 **调度验证** 中启用离线任务甲和乙，再点“启动”。两项默认都关闭。两者同时到期由 DSL 决定甲先乙后，等待中的任务先比较 NextRun。字段拖拽只改变日志顺序。两条重启占位只把自己排到下一天，不执行设备操作。
5. 要平稳停下，点“停止”旁的**圆形暂停图标**，等恢复为“启动”后再在控制台按一次 Ctrl+C。直接点大号“停止”会请求立即终止工作进程。单独关闭浏览器不会退出服务。

## 从干净环境安装

Windows x64 已验证。先准备 Git、Miniconda 或 Conda、可运行脚本的 Python、Node.js 26.13.1 和 npm，浏览器测试使用已安装的 Chrome。新环境需能获取 Conda、PyPI、npm 依赖和 GitHub 固定提交，已有本机缓存可复用。脚本遇到已存在的目标目录会停止，避免改写其他环境。

```powershell
python tools/bootstrap.py
.\.venv\python.exe tools/verify.py
```

- [工具链锁](toolchain.lock.json) 固定 CPython、Node、pnpm、Alasio 提交和校验值。[Python 锁](requirements.lock) 固定其余 Python 包版本。Alasio 单独用上游构建器从该提交生成携带 Svelte 前端的 wheel，单装 Python 依赖列表不足以启动。
- 构建缓存在 `%USERPROFILE%\.cache\SWAS\`。脚本检查仓库来源、HEAD、工作树及前端锁，使用 `pnpm install --frozen-lockfile`，不全局安装 pnpm。没有打包 Electron。校验使用包文件名和内容摘要，并按清单验证 WebUI。
- 若要独立重建而保留当前环境，可指定新的外部目录。以下示例仅在目标不存在时使用。

```powershell
$prefix = Join-Path $env:USERPROFILE '.cache\SWAS\restore'
python tools/bootstrap.py --prefix $prefix
& (Join-Path $prefix 'python.exe') tools/verify.py
& (Join-Path $prefix 'python.exe') gui.py
```

## 配置生成与验证

以下操作由主集成者在根目录运行。开发子代理不要执行生成器或全量验证入口。

```powershell
.\.venv\python.exe -m module.config.gen
.\.venv\python.exe tools/verify.py
```

- 任务定义在 `module/tasks/probe.py`，全局组和两项探针的 YAML 分别位于 `module/config/general/` 和 `module/config/probe/`。入口和 DSL 见 [mod_entry.yaml](module/config/_index/mod_entry.yaml)。中文组名在各导航 `*_i18n.json`，一级导航、队列名称分别由 `nav.index.json` 和 `queue.index.json` 保留。
- 修改任务注册或 YAML 后先生成，再运行验证。若只做验收，直接运行 `tools/verify.py`。它先验证依赖，连续两次生成并检查文件和 Git 索引，运行 Ruff、pytest、Git 差异与未跟踪文本检查。它不会暂存或提交。发现生成漂移时保留变化并报错供审查。
- 独立测试可以运行 `.\.venv\python.exe -m pytest -q tests`，不触发代码生成。浏览器测试使用临时 self_mod、临时数据库、回环端口及独立浏览器上下文，实际运行上游后端与工作进程。私图目录和旧项目不属于测试依赖。
- 默认包含 v6 Schema 校验、公共控件摘要、原生 Maa 内存模拟、异常诊断和账本损坏保护。限定范围的私图回放由主集成者单独指定 `--replay-root`，详见 [Phase 1 报告](docs/phase1.md)。测试只传递脱敏区域，禁止将私图或旧项目代码放入本仓库。

## 公共资源维护

1. 在 [manifest.json](assets/resource/manifest.json) 维护语义页面和公开入口。每条导航边声明起点、终点。新增输入必须在 `primary_inputs` 或 `interference` 中恰好登记一次。后者由全局公共弹窗开关控制。Python 通过设备当前清单读取角色和有向图。
2. Pipeline 根下第一层目录代表玩法域，子目录可按用途或语言分层。公共域含 [导航](assets/resource/pipeline/hub/navigation.json) 与 [启动和恢复](assets/resource/pipeline/hub/recovery.json)。只有同域的局部干扰可使用 `[JumpBack]`，其分支必须先检查清单指定的遮挡守卫。
3. 无文字图标放在 `image/common/`，带字控件放在对应语言目录。按相对路径登记 [模板摘要](tools/ui_templates.json)。对屏幕居中标题，用清单的 `center_bands` 声明受限高度的横条。Maa v6 的宽度 0 允许识别区域延伸到画面右缘，高度仍须明确，禁止整屏搜索。
4. 新促销先审查局部证据。在 [简中特征集](assets/resource/pipeline/hub/zh_cn/offer_signals.json) 增补或替换标题识别分支，保留独立关闭控件验证。将来使用 OCR 时，可将分支改为带 `expected` 和受限 ROI 的 OCR 节点。接入模型后须另做识别回放。当前只验证 OCR 配置兼容。
5. 在仓库根目录运行 `.\.venv\python.exe tools/check_pipeline.py` 单独校验资源，随后由主集成者运行完整验收。

## 恢复

业务状态独立保存在 `runtime/<配置文件身份摘要>/state.json`。如有待确认交易、账本损坏或版本不符，应停止任务并保留整个配置状态目录和诊断包，核对交易后再处理。切勿用旧备份覆盖当前凭据或清空预算。请勿公开日志、状态和诊断包。

先停止工作进程与 WebUI，把本机 `config/` 和 `runtime/` 一同备份至仓库外的私有位置。部署设置在 `config/deploy.yaml`，任务数据在 `config/SWAS.db`，宿主另有 `config/gui.db`。不要向仓库添加这些文件。

- 登录失败先核对本机密码，在输入框按 Enter。部署配置损坏、密码遗失或离线保护拒绝启动时，备份后将 `config/deploy.yaml` 改名保留，再启动。程序会依 [本机模板](deploy.localhost.yaml) 重建部署设置并生成新密码。任务数据库不变。
- 任务配置误改可在页面重置相关字段。配置数据库与账本通过本机文件身份及随机标记绑定，正常改名保留原归属。复制已有账本的配置、异机迁移、恢复到新文件或丢失状态目录时，系统会拒绝继续使用无法核实的凭据。必须先保留原文件、核对归属及未决交易。此版本没有自动迁移或重置账本的入口。
- 生成物缺失时先确认 YAML 和翻译输入仍在，主集成者重新生成并验收。若人工维护的中文翻译也丢失，需从可靠备份恢复这些输入。安装损坏时按上面的独立目录方式复装后验证，旧环境可保留。
