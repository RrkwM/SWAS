# SWAS · 魔灵召唤自动化助手

当前为 **Phase 4 审计版**。Alasio WebUI 提供 14 项前台任务、6 项共享后台独占轨的任务和两个离线探针。所有玩法默认关闭。启动 WebUI 不选择设备，离线宿主不创建真机控制器。真机校准使用单独授权的有线设备和隔离配置。连战结算只在本批核账通过后允许原地确认保留未售奖励。旧批次、交易未决和凭据不一致仍须人工接管。

[Phase 4 实测与限制](docs/phase4.md) · [无人值守复验](docs/unattended.md) · [Phase 1–3 真机校准报告](docs/live_calibration_phase1_3.md) · [Phase 3 离线报告](docs/phase3.md) · [Phase 2 离线报告](docs/phase2.md) · [Phase 1 离线报告](docs/phase1.md) · [Phase 0 基线](docs/phase0.md) · [离线截图资产索引表](docs/offline_screenshot_index.md) · [开发约定](AGENTS.md) · [资源与架构](docs/architecture_and_resource_map.md) · [资产迁移](docs/legacy_maasw_migration.md) · [v6 协议](docs/reference_maafw_pipeline_v6.md)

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

### 前台任务

- 主岛收菜按七座建筑分别设置小时数。0 表示关闭。同类不同节奏需要填写相对许愿神殿中心的浮标偏移，格式为 `dx,dy`。只处理当前画面中可确认的建筑。
- 每日免费福利有六个子开关。限时对手只执行玩家勾选的 NPC，拖动顺序只影响已授权的对手。世界首领按当日余次自动预留普通能量，三连模式不会自行降档。
- 公会迷宫要同时给出每日灯数上限、普通格规则和宝箱偏好。上限包含今天玩家已用的灯。每盏计划用灯默认预留 5 体，可调为零。预留只保护普通体力，开战仍按屏幕报价核账。周期箱可独立授权。
- 每日任务独立盘点十行及五档，领奖、未知书单抽和符文强化分别授权。刷本补差还需启用 **后台连战 → 每日差额补刷** 并选择补差项。未开启时保留快照，不自动改动开关。加仑丛林外围普通和水之地下城各实打过一场，两条路线还通过了从地图选本到返回地图的双画幅回放。

### Phase 4 设置与可用范围

- **定时魔法商店** 的岛店、公会店分别读取 1 小时、8 小时货架的剩余时间。玩家指定商品顺序、每轮限额和魔力石预算，默认仅核价。达到通用设置的单笔或累计比例上限即拒绝。不会点击手动刷新。未知召唤书按当前货架的份内数量和报价核对到账。未验证购买回执的商品只核价。
- **兑换与制作** 分周兑换、月兑换、周制作。先拖动顺序，再逐项允许并设置份数。兑换还需按币种设置预算。周制作只接受已审查材料的两种炼化石，二者共用“每周魔力石总预算”，默认 0。启用实际制作后仍需预算充足，且满足单笔与累计比例限制。请将两家定时商店和研究所放在主岛可见范围。研究所未入镜或无法确认目标货架时会在当期内提前复查。本轮实测没有支付任何稀有货币或制作材料。
- **周期副本** 的试炼之塔只接受普通与困难。目标层填 0 表示跳过。开战前重新核对任务开关、目标与通用资源策略。后台已有最小化连战时，一层一交权，临近巡检会推迟开战。公会战对手只核查窗口和指定 NPC 预览，围剿只核查开放时间，未校准的战斗不会发出。
- **特殊副本与探索** 与四个原有刷本任务共用一张后台票据。探索默认等幸运归零，显式覆盖只放宽幸运条件。时长为 2、4、8 小时。当前仅验证探索报价、限时地下城入口与未开放状态，尚未开放自动启动。

### 后台连战设置

- 四个计划的最晚开批时间使用本地时区的 `HH:MM`，留空不限。到期仍巡检旧票据。批次和能量上限按日累计，结算日计入整批。友情点与红水晶预算跨日、跨进程累计。
- 补体顺序、渠道、档位、前台额外预留、出售、明确满包清理和高品质授权均在 **通用设置 → 全局资源授权** 维护。默认关闭补体总开关及高风险权限。开启补体总开关后默认只启用邮箱。
- 红水晶 IV 在真机核对报价后取消，支付只做模拟。友情点滑条缺少完整付款证据时跳过，次元突袭仅识别入口、不自动开战。请参阅 [未校准项清单](docs/phase3.md#待校准的识别项)。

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

- 任务定义在 `module/tasks/`。全局组、前台任务、连战和补差计划、离线探针的 YAML 分别位于 `module/config/general/`、`module/config/front/`、`module/config/farm/`、`module/config/probe/`。入口和 DSL 见 [mod_entry.yaml](module/config/_index/mod_entry.yaml)。中文组名在各导航 `*_i18n.json`，一级导航、队列名称分别由 `nav.index.json` 和 `queue.index.json` 保留。
- 修改任务注册或 YAML 后先生成，再运行验证。若只做验收，直接运行 `tools/verify.py`。它先验证依赖，连续两次生成并检查文件和 Git 索引，运行 Ruff、pytest、Git 差异与未跟踪文本检查。它不会暂存或提交。发现生成漂移时保留变化并报错供审查。
- 独立测试可以运行 `.\.venv\python.exe -m pytest -q tests`，不触发代码生成。浏览器测试使用临时 self_mod、临时数据库、回环端口及独立浏览器上下文，实际运行上游后端与工作进程。私图目录和旧项目不属于测试依赖。
- 默认包含 v6 Schema、控件摘要、原生 Maa 内存模拟、异常诊断和账本损坏保护。仅主集成者可通过 `--replay-root` 追加经审查的 P1–P4 回放。可通过 `SWAS_P4_REPLAY` 与 `SWAS_LUCK_REPLAY` 加载仓外脱敏实拍包及幸运样本，详见 [Phase 4 回放步骤](docs/phase4.md#复验方法)。回放只向识别器传递脱敏区域，不向仓库写入私图、OCR 模型或旧项目代码。

## 公共资源维护

1. [manifest.json](assets/resource/manifest.json) 只列出分片。[公共导航](assets/resource/manifest/hub.json) 定义页面与有向边，[连战清单](assets/resource/manifest/farm.json) 定义任务入口、目标、区域、翻页限制及局部守卫。[简中清单](assets/resource/manifest/zh_cn/farm.json) 保存标题、字段规则与校准状态。每条导航边声明起点、终点。新增输入必须在 `primary_inputs` 或 `interference` 中恰好登记一次。后者由全局公共弹窗开关控制。Python 通过设备当前清单读取角色和有向图。
2. Pipeline 根下第一层目录代表玩法域，子目录可按用途或语言分层。公共域含 [导航](assets/resource/pipeline/hub/navigation.json) 与 [启动和恢复](assets/resource/pipeline/hub/recovery.json)。动作、入口、等待和局部停止节点必须留在所属域，操作证据只能来自本域或公共域。局部停止条件可识别其他模式以拒绝误入。只有同域的局部干扰可使用 `[JumpBack]`，其分支必须先检查清单指定的遮挡守卫。
3. 无文字图标放在 `image/common/`，带字控件放在对应语言目录。按相对路径登记 [模板摘要](tools/ui_templates.json)。对屏幕居中标题，用清单的 `center_bands` 声明受限高度的横条。Maa v6 的宽度 0 允许识别区域延伸到画面右缘，高度仍须明确，禁止整屏搜索。
4. 新促销先审查局部证据。在 [简中特征集](assets/resource/pipeline/hub/zh_cn/offer_signals.json) 增补或替换标题识别分支，保留独立关闭控件验证。将来使用 OCR 时，可将分支改为带 `expected` 和受限 ROI 的 OCR 节点。接入模型后须另做识别回放。连战 OCR 节点集中在 [简中识别文件](assets/resource/pipeline/farm/zh_cn/ocr.json)，未取得真实样本的节点标注 `calibrated: false`。竖向列表需登记有界识别区。滑动使用控件命中框相对位移。
5. 在仓库根目录运行 `.\.venv\python.exe tools/check_pipeline.py` 单独校验资源，随后由主集成者运行完整验收。

## 恢复

业务状态独立保存在 `runtime/<配置文件身份摘要>/state.json`。如有待确认交易、账本损坏或版本不符，应停止任务并保留整个配置状态目录和诊断包，核对交易后再处理。切勿用旧备份覆盖当前凭据或清空预算。请勿公开日志、状态和诊断包。

先停止工作进程与 WebUI，把本机 `config/` 和 `runtime/` 一同备份至仓库外的私有位置。部署设置在 `config/deploy.yaml`，任务数据在 `config/SWAS.db`，宿主另有 `config/gui.db`。不要向仓库添加这些文件。

- 登录失败先核对本机密码，在输入框按 Enter。部署配置损坏、密码遗失或离线保护拒绝启动时，备份后将 `config/deploy.yaml` 改名保留，再启动。程序会依 [本机模板](deploy.localhost.yaml) 重建部署设置并生成新密码。任务数据库不变。
- 任务配置误改可在页面重置相关字段。配置数据库与账本通过本机文件身份及随机标记绑定，正常改名保留原归属。复制已有账本的配置、异机迁移、恢复到新文件或丢失状态目录时，系统会拒绝继续使用无法核实的凭据。必须先保留原文件、核对归属及未决交易。此版本没有自动迁移或重置账本的入口。
- 生成物缺失时先确认 YAML 和翻译输入仍在，主集成者重新生成并验收。若人工维护的中文翻译也丢失，需从可靠备份恢复这些输入。安装损坏时按上面的独立目录方式复装后验证，旧环境可保留。
