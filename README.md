<div align="center">
  <img alt="SWAS" src="./docs/images/logo.png" width="320" />
  <h1>SWAS · Summoners War Automation Suite</h1>
  <p><strong>《魔灵召唤：天空之役》资源导向双轨自动化助手</strong></p>
  <p>
    <a href="https://github.com/LmeSzinc/Alasio"><img alt="Alasio" src="https://img.shields.io/badge/Host-Alasio%202.0.8-3898d6" /></a>
    <a href="https://github.com/MaaXYZ/MaaFramework"><img alt="MaaFramework" src="https://img.shields.io/badge/Engine-MaaFramework%20v6.0.0-3898d6" /></a>
    <img alt="Python" src="https://img.shields.io/badge/Python-3.12-3898d6" />
    <img alt="Platform" src="https://img.shields.io/badge/Platform-Windows%20x64-3898d6" />
    <img alt="Client" src="https://img.shields.io/badge/Client-%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87%209.4.3-2ea44f" />
  </p>
</div>

**SWAS** (*Summoners War Automation Suite*) is a Windows automation assistant for *Summoners War: Sky Arena* (Simplified Chinese client), built as an [Alasio](https://github.com/LmeSzinc/Alasio) `self_mod` powered by [MaaFramework v6](https://github.com/MaaXYZ/MaaFramework).

《魔灵召唤》是一款运营十余年的深度刷子手游，真正有趣的是配符文、打 RTA 和公会策略，而不是每天机械重复点收菜、清副本。

**SWAS** 打破传统的“一键日常单线程脚本”思路，以**资源获取与真实冷却节拍**为核心，将游戏拆分为 **20 个独立原子模块**，结合魔灵独有的 **「连战最小化」后台挂机机制** 实现单线程双轨协同——让连战在后台稳步刷本的同时，前台无缝穿插收菜、限时 NPC、世界首领、迷宫、试炼之塔与商店巡检。

> **当前状态**：已完成 **Phase 0–4 洁净室开发、离线全量回归（1,468 个 Pipeline 节点 / 279 张公共 UI 模板）及真机实测校准**，包括连续多批无人值守连战 + 前台穿插与试炼之塔穿插实测。所有玩法默认关闭，零侵入、不改客户端文件。

---

## 目录

- [一、面向玩家（使用指南）](#一面向玩家使用指南)
  - [核心设计理念](#核心设计理念)
  - [全部功能与实测状态](#全部功能与实测状态)
  - [快速开始](#快速开始)
  - [推荐首次配置路线](#推荐首次配置路线)
  - [安全边界与配置说明](#安全边界与配置说明)
  - [数据备份与故障恢复](#数据备份与故障恢复)
  - [如何反馈问题](#如何反馈问题)
- [二、面向开发者（架构与贡献）](#二面向开发者架构与贡献)
  - [三层架构与双轨调度](#三层架构与双轨调度)
  - [从干净环境搭建](#从干净环境搭建)
  - [配置生成与全量验证](#配置生成与全量验证)
  - [公共资源与 Pipeline 维护规范](#公共资源与-pipeline-维护规范)
  - [设计文档与验收报告索引](#设计文档与验收报告索引)
- [致谢](#致谢)

---

# 一、面向玩家（使用指南）

## 核心设计理念

1. **玩家主权，全部可配**：所有 20 项业务任务**默认关闭**。买什么、按什么顺序兑换、花多少预算、何时停刷、是否开启自动出售或补体，全部通过 WebUI 开放给玩家自行配置（支持拖拽排序），脚本绝不替你做价值决定，也不擅自降档。
2. **双轨委托式并发**：利用游戏原生的「连战最小化」机制，后台刷本每次唤醒只做短事务（开批 → 最小化 → 估算完成时间 → 交权；到点回来核账结算），期间单线程调度器自动穿插前台收菜、奖励副本、爬塔与商店巡检，**无需第二套调度线程，互不打架**。
3. **复用游戏原生能力**：符文筛选与出售完全走游戏内置的「出售所选」预设，外部不重造符文评分器，也绝不修改你的游戏内筛选/除外规则。
4. **四级安全红线**：
   - **L1 安全自动**：免费领奖、建筑收菜、玩家选定的固定 PvE 玩法。
   - **L2 严格核账消耗**：魔力石（蓝水）单笔与本轮累计严格低于全局阈值（默认 **20%**，可配）放行；红水晶补体单独授权并限额，商店、兑换和制作按商品份数授权，可另设预算；**严禁点击任何商店手动刷新**。
   - **L3 受控装备清理**：仅在确认本脚本亲手开启的批次结算或明确满包拦截时调用游戏内置预设；绝不出售无归属旧批次，绝不手选单件。
   - **L4 红线禁入**：彻底排除真人竞技场、跨服战、RTA 常规赛与特殊联赛、挑战对决、次元竞技场、占领战/据点战、世界公会战及试炼之塔**地狱**难度。

---

## 全部功能与实测状态

### 后台独占轨（6 项，全局最多同时运行 1 条，彼此严格互斥）

| 任务模块 | 功能说明 | 消耗池 / 幸运 | 当前实测状态 |
| :--- | :--- | :--- | :--- |
| **幸运优先连战** (`FarmAmeriaLucky`) | 将每日 500 点阿美利亚的幸运优先灌入指定终端本（符文/神器/异界等），默认尾数打完至 0 | 普通能量 · 吃幸运 | ✅ 真机连续多批无人值守通过 |
| **次元连战** (`FarmDimension`) | 独立次元能量池刷次元地下城/犬神二觉（二觉满进度停），与前台普通体力玩法零冲突 | 次元能量 · 不吃幸运 | ✅ 选层核价实测；二觉百分比待校准 |
| **每日差额补刷** (`FarmDailyGap`) | 读取每日任务快照，按需补齐当日属性精髓本与剧情本（支持 10 连与单场分流） | 普通能量 | ✅ 剧情与属性单场均已真机实测 |
| **常规清体连战** (`FarmEnergyDump`) | 按玩家设定的轮数、体力上限、红水预算或最晚开批时间（`HH:MM`）持续刷本 | 普通能量 | ✅ 与幸运连战共用已实测引擎 |
| **特殊魔灵地下城** (`FarmSpecialMonster`) | 英雄地下城 / 限时活动本 / 秘密地下城，支持按场次或碎片上限截止 | 普通能量 · 不吃幸运 | ⏳ 入口核查与互斥已实测；待开放窗口校准开战 |
| **探索战斗** (`ScoutBattle`) | 2/4/8 小时离线清体替身；默认仅幸运归零后启动，支持显式覆盖开关（不解除互斥/预算） | 预付普通能量 · 不吃幸运 | ⏳ 多时长核价、幸运拦截与互斥已实测；启动待实测 |

### 前台并行轨（14 项，全部可在连战最小化期间无缝穿插）

| 分类 | 任务模块 | 功能说明 | 当前实测状态 |
| :--- | :--- | :--- | :--- |
| **主岛收菜** | **直接产出建筑** (`IslandHarvest`) | 只收许愿神殿附近当前可见的体力、魔力石和红水晶，按最早满仓时间自动回来 | ✅ 5 座建筑信息页已实拍回放，另 2 座暂按浮标收取 |
| | **主岛魔法商店** (`MagicShopIsland`) | 读取真实 1h 倒计时唤醒，按拖拽优先级与蓝水 `<20%` 阈值核账购货，禁手刷 | ✅ 多轮核价实测；神秘/刻印书待自然刷新校准 |
| | **公会魔法商店** (`MagicShopGuild`) | 读取真实 8h 倒计时唤醒，双道确认 + 售罄与持有量增量核账，禁手刷 | ✅ 真机实购核账通过 |
| | **每周制作** (`WeeklyCraft`) | 魔法制作研究所周限纯材料白名单（炼化石 / 远古炼化石），共用周蓝水预算，禁耗魔灵配方 | ✅ 配方材料与限次核价实测；实付为模拟验证 |
| **社交福利** | **每日免费福利** (`DailyFreebies`) | 免费许愿、特别礼物、免费次元结晶、公会签到、好友送心、非体力邮件一键领（6 个独立子开关） | ✅ 核心项真机核账通过 |
| **奖励副本** | **竞技场限时 NPC** (`ArenaNPC`) | 9 名限时 NPC 独立勾选、拖拽排序与冷却唤醒，保留白翅膀预留，遇真人列表即停 | ✅ 真机实战与冷却核账通过 |
| | **世界首领** (`WorldBoss`) | 每日 3 刀（支持单场与三连、空队自动布置），动态预留普通体力防止被连战吃光 | ✅ 真机实战与预留联动通过 |
| | **公会迷宫** (`GuildMaze`) | 每日 5 灯清普通 PvE 格，默认停在宝箱页交给玩家，也可按拖拽顺序领取，自动避开特殊格与首领 | ✅ 真机实战选箱核账通过 |
| | **试炼之塔** (`ToA`) | 仅自动爬**普通 / 困难**（每月 15 日 13:00 重置），连战在线时单层交权、空闲可原生十层；遇地狱硬停 | ✅ 真机单层穿插连战 & 困难十层实测通过 |
| | **公会战对手** (`GuildNPC`) | 每日 3 刀 PvE 窗口核查与对手预览 | ⏳ 窗口识别已实测；待 9.4.3 新制自动开启后校准出战 |
| | **魔灵围剿战** (`GuildSubjugation`) | 双周 PvE 窗口识别与开放时间自动排期 | ⏳ 未开放排期已实测；待 12/26 开放窗口校准出战 |
| **任务与兑换** | **每日任务闭环** (`DailyMission`) | 独立翻页盘点十行与五档（100 分仍查漏领），按授权执行未知书单抽与符文 +1，写快照供补差 | ✅ 真机穿插盘点与单抽实测通过 |
| | **每周兑换** (`ExchangeShopWeekly`) | 按拖拽优先级与币种预算兑换周限项（恶魔怪、神秘书、五星彩虹怪、刻印书等） | ✅ 五种周限核价实测；实付为模拟验证 |
| | **每月兑换** (`ExchangeShopMonthly`) | 按拖拽优先级与币种预算兑换月限项（遗物、远古币传说碎片等） | ✅ 三种月限核价实测；实付为模拟验证 |

### 全局公共服务（统一收口在 `通用设置 → 全局资源授权`，不分散重复配置）

- **统一补体链**：邮箱能量邮件 → 友情点换体力 → 红水晶买体（默认最高档 IV，严格按档不降档、预算不足即停；默认关闭总开关，开启后默认仅启用邮箱）。
- **装备出售与满包清理**：本批预设出售、明确满包触发的预设清包、高品质警告放行（默认全部关闭）。
- **魔力石阈值与弹窗策略**：全局蓝水放行比例（默认 20%）、通用广告/公告/通行证弹窗开关（默认关闭，邮箱绝不作为普通广告自动关闭）。

---

## 快速开始

**Windows x64 便携版** · [下载 v0.1.2](https://github.com/RrkwM/SWAS/releases/download/v0.1.2/SWAS-v0.1.2-windows-x64.zip) · [中文更新日志](docs/releases/v0.1.2.md) · [首次使用指南](docs/portable.md)

- **首次安装**　完整解压 ZIP 后双击 `SWAS.exe`，首次启动需联网。登录按钮和回车都可使用。
- **连接设备**　「ADB 路径」留空即可。双击 `SWAS.exe` 后，启动器会在打开 WebUI 前检查并复用已有的 ADB。缺少时，确认 [Google 许可条款](https://developer.android.com/studio/terms) 后，SWAS 会自动从 Google 下载并校验 Platform-Tools，无需手动解压或设置 PATH。
- **从 v0.1.1 升级**　退出后正常启动即可自动检查。若 24 小时内已检查过，可在原目录运行 `.\SWAS.exe --update` 立即更新，完成后重新打开。
- **从 v0.1.0 升级**　结清连战与待确认交易，暂停并退出控制台，备份 `config` 和 `runtime`。下载 [SWAS-Update.exe](https://github.com/RrkwM/SWAS/releases/download/v0.1.2/SWAS-Update.exe)，放到原版 `SWAS.exe` 旁边双击升级。完成后从原目录启动，原账号配置与账本继续使用。
- **后续自动更新**　启动时自动检查正式版，成功检查后 24 小时内不重复。新版先下载并校验，验证通过后再替换。可用 `--update` 主动检查，或用 `--no-update` 跳过本次检查。[关闭自动更新与恢复说明](docs/portable.md#自动更新与检查)

可在 [Release 页面](https://github.com/RrkwM/SWAS/releases/tag/v0.1.2) 下载 `SHA256SUMS.txt` 核对文件。启动器和升级工具未做 Windows 代码签名。

### 1. 运行前准备

- **系统**：Windows 10 / 11（64 位）。
- **设备**：安卓真机（开启「USB 调试」或「无线调试」并授权电脑）或安卓模拟器（开启 ADB 调试）。
- **游戏设置**：简体中文客户端、横屏显示。基于短边 720 归一化与相对锚点定位，支持 16:9 及常见宽屏比例，无需强行锁定 `1280 × 720`。
- **主岛摆位建议**：将主岛 7 座产出建筑、许愿神殿、主岛魔法商店、公会魔法商店和魔法制作研究所尽量集中在默认登录视野内（SWAS 绝不做全岛盲拖搜索）。

### 2. 启动 WebUI

若已按下方[开发者安装步骤](#从干净环境搭建)准备好 `.venv` 环境，直接在仓库根目录用 PowerShell 启动（无需激活 Conda，也无需另起前端服务）：

```powershell
.\.venv\python.exe gui.py
```

1. 等待控制台提示就绪后，用浏览器打开 **[http://127.0.0.1:22267/](http://127.0.0.1:22267/)**（若端口冲突可追加 `--port 22268`）。
2. **首次登录密码**：首次启动会在本地生成 `config/deploy.yaml`，用编辑器打开该文件，复制 `Backend.Password` 的值，粘贴进网页密码框后点击「登录」或按回车。**切勿分享此文件或口令**。
3. **平稳停止任务**：点击「停止」旁的**圆形暂停图标**，等待状态恢复为「启动」后，再在控制台按一次 `Ctrl+C`。直接点大号「停止」会强制终止工作进程；仅关闭浏览器标签页不会退出后台服务。

---

## 推荐首次配置路线

新配置的 **20 个玩法任务全部关闭**。只打开 WebUI 不会搜索设备；点击左侧「启动」后会立即按「通用设置 → 游戏设备」自动连接唯一在线设备并抓取首帧画面，再点击任意玩法卡片右上角的「已关闭」斜角徽标即可开启对应任务。

1. **连接游戏**。打开简体中文游戏并停留在主岛、世界地图或次元之门等常规界面。在「通用设置 → 游戏设备」保留 `auto` 或留空即可连接唯一在线设备。多个连接时会暂停，请从日志复制想用的序列号或 `IP:端口`。同号换机可以继续用原配置，详见[设备选择](docs/portable.md#使用游戏任务)。
2. **选择日常**。主岛收菜默认收取三类资源，只处理当前画面的浮标。每日免费福利默认开启六项，非体力邮件由游戏预选。每日任务默认领取行奖和五档积分奖，未知书召唤和符文强化需另行开启。
3. **安排挑战**。限时 NPC 默认全选九人，单轮次数填 `0` 会按顺序打完当前可挑战的对手，并保留你指定的白翅膀。下次运行取最早冷却结束时间，翅膀不足时也会等自然恢复。迷宫沿用你设置的灯数和关卡，默认等你手选宝箱。切换为自动领取后可拖动中文选项排序。
4. **开始连战**。选择副本和截止条件。首次开批约 60 秒后查看进度，之后按副本和楼层参考实测用时安排巡检。只有「幸运优先」显示幸运尾数选项。开启出售或清包前请先在游戏中检查筛选与除外预设。
5. **选择商品或配方**。拖动列表确定顺序。**份数为 0 就跳过，正数允许按该上限购买、兑换或制作**。两座魔法商店按每轮计算，兑换和制作按周或月计算。**这些页面的预算为 0 表示不额外限制**，仍检查余额和游戏限额，魔力石单笔及累计花费仍须低于全局比例。红水晶和友情点补体预算为 0 时不会购买体力。

主岛收菜会读取建筑的生产速率和满仓倒计时，在最早满仓前约两分钟回来。已核对能量提取机、魔力之泉、魔力水晶矿、水晶巨人和水晶巨龙。古代魔力石与深深森林缺少信息页样本。读不到可靠时间时通常会在 4 小时后复查，如有更早的已知时间则优先处理。

---

## 安全边界与配置说明

- **后台连战与截止条件**：四个常规刷本计划的最晚开批时间填本地时区 `HH:MM`（留空不限），到期后仍会巡检并结清已在跑的旧票据。批次与能量上限按日累计，友情点与红水晶预算跨日、跨进程累计。
- **前台体力预留**：开启 `WorldBoss`（每余 1 次预留 10 体）或 `GuildMaze`（每计划灯默认预留 5 体，可调为 0）后，普通体力连战会自动扣减前台预留，避免刷本把体力清零导致打不了世界首领；次元能量连战不受影响。
- **已知实机限制**：
  - 红水晶 IV 档已在真机核对报价后取消，实际扣费仅做模拟；友情点滑条版商店在缺少独立限购与付款凭据时自动跳过。
  - 次元突袭当前仅作识别，不会自动开战；犬神二觉需读取到有效进度百分比才允许开战。
  - 未完成实机校准的功能（如 12/21 公会战对手新制出战、12/26 围剿战出战、开放态英雄/秘密地下城、探索实际启动、稀有代币首次实付弹窗）均受程序硬门禁保护，即使设置了份数，无法核实商品、确认页或到账结果时也不会付款。完整明细见 [Phase 3 待校准清单](docs/phase3.md#待校准的识别项) 与 [Phase 4 实测与限制](docs/phase4.md#待校准的识别项)。

---

## 数据备份与故障恢复

SWAS 将业务状态与交易账本原子保存在 `runtime/<配置文件身份摘要>/state.json`（含 SHA-256 校验与文件身份绑定），配置与任务调度数据保存在 `config/SWAS.db` 与 `config/gui.db`。

- **备份方法**：先平稳停止工作进程与 WebUI，将 `config/` 与 `runtime/` **一并备份**到仓库外的私有目录（切勿提交到 Git 或公开分享）。
- **遇到待确认交易 / 账本告警停机**：这是保护机制，说明上一次支付、领体、出售或开战在拿到游戏回执前中断。请**先保留 `runtime/` 目录和错误诊断包**，回游戏肉眼确认实际余额/状态后再处理，切勿用旧备份覆盖当前账本。
- **遗失登录密码或 `deploy.yaml` 损坏**：备份并将 `config/deploy.yaml` 改名后重启 `gui.py`，程序会依据 [deploy.localhost.yaml](deploy.localhost.yaml) 重建部署配置并生成新密码，任务数据库不受影响。

---

## 如何反馈问题

提交 Issue 或反馈前，请整理以下信息以加快定位：

1. 当前 Git Commit（`git rev-parse --short HEAD`）、设备型号及游戏画面比例。
2. 启用的任务名称、关键开关与预算配置。
3. 报错前的运行日志及自动留存的错误诊断截图——**上传前务必遮盖账号昵称、公会名称、设备序列号与本机目录路径**。

---

# 二、面向开发者（架构与贡献）

## 三层架构与双轨调度

Alasio 2.0.8 提供 Svelte 5 WebUI 和单线程调度器 `AlasioScheduler`。YAML 配置生成 `msgspec` 模型，配置数据通过 SQLite 和 msgpack 持久化。

| 层次 | 主要入口 | 职责 |
| :--- | :--- | :--- |
| **宿主适配** | `module/main.py`、`module/tasks/`、`module/device.py` | 通过 `@alasio_task` 注册任务，管理生命周期、体力预留与 `purchase_guard`，把业务结果交还调度器。 |
| **业务核心** | `sw_core/` 下的 `commission.py`、`planning.py`、`refill.py` 等 | 负责玩法、导航、连战规划和补体。`state.py` 管理 `StateStore` v4 账本，`cycles.py` 通过 `ManaTrail` 核对周期内的魔力石支出。 |
| **识别与操作** | MaaFramework v6.0.0、`assets/resource/` | `Resource` 加载按领域拆分的清单、分语言 Pipeline 和模板。`Tasker` 执行流程，通过 ADB 控制设备。 |

**任务流**从调度器进入 `module/tasks/`，由 `sw_core/` 决定下一步操作。游戏客户端在后台运行最小化连战，调度器可在两次巡检之间安排前台任务。

**画面流**由 `FrameBridge` 转交给 `MaaDevice`。每张截图从 BGR 转为 RGB 后更新缓存和错误帧队列，按需发送到 WebUI 预览。

- **绝对单向依赖**：`sw_core/` 严禁导入 `alasio` 或 `module`，并受 `tests/test_foundation.py` AST 静态门禁强制约束。
- **数据驱动反硬编码**：所有入口、有向页面图、干扰动作、OCR 规则、简中文本与相对偏移统一声明在 `assets/resource/`，通过 `tests/test_resources.py` AST 检查与**整包全节点改名变异测试**防止 Python 硬编码漂移。
- **协议与纪律**：开发前务必通读 [AGENTS.md](AGENTS.md)。

---

## 从干净环境搭建

已在 Windows x64（CPython 3.12.16）验证。需提前准备好 Git、Miniconda/Conda、可运行脚本的 Python、Node.js `26.13.1`、npm 以及用于浏览器集成测试的 Chrome。

```powershell
python tools/bootstrap.py
.\.venv\python.exe tools/verify.py
```

- [toolchain.lock.json](toolchain.lock.json) 锁定了 CPython、Node、pnpm 与上游 Alasio 固定提交（`858eb2df`）及摘要；[requirements.lock](requirements.lock) 锁定全部 Python 依赖版本。
- `tools/bootstrap.py` 会在仓外缓存 `%USERPROFILE%\.cache\SWAS\` 中通过上游构建器编译含 Svelte 前端的 Alasio wheel 并安装（仅 `pip install -r requirements.lock` 不含前端产物，无法直接启动 WebUI）。
- 如需在不影响当前 `.venv` 的前提下做独立干净复装验证：

```powershell
$prefix = Join-Path $env:USERPROFILE '.cache\SWAS\restore'
python tools/bootstrap.py --prefix $prefix
& (Join-Path $prefix 'python.exe') tools/verify.py
& (Join-Path $prefix 'python.exe') gui.py
```

---

## 配置生成与全量验证（Dev-only，不进入发行包）

> **开发期专用边界**：`tests/`、`tools/verify.py`、`tools/check_pipeline.py`、`tools/bootstrap.py`、`tools/index_screenshots.py`、`AGENTS.md` 及 `docs/phase*.md` 等离线检查与验收资料均为 **Dev-only**，仅用于仓库开发与回归验证，不向玩家展示，并由 [tools/package_release.py](tools/package_release.py) 在打包时强制排除出发行 ZIP。

修改 `module/tasks/` 任务注册或 `module/config/**/*.yaml` 后，需在仓库根目录重新生成配置并运行全量门禁：

```powershell
# 1. 重新生成 Alasio 配置模型、索引与任务入口
.\.venv\python.exe -m module.config.gen

# 2. 单独校验 MaaFramework v6 Schema、分域隔离与模板摘要
.\.venv\python.exe tools/check_pipeline.py

# 3. 单独运行离线测试（含调度注入、内存控制器、AST 门禁、Chrome WebUI 集成）
.\.venv\python.exe -m pytest -q tests

# 4. 完整门禁（pip check → 两轮幂等生成 → Ruff → Pipeline v6 → pytest → 工作区洁净检查）
.\.venv\python.exe tools/verify.py
```

<details>
<summary>主集成者私有脱敏回放命令（需本机历史素材与遮罩样本包）</summary>

私图、遮罩实拍包与 OCR 模型均不随仓库分发。主集成者可通过环境变量与 `--replay-root` 追加 Phase 1–4 脱敏回放（详见 [docs/phase4.md](docs/phase4.md#复验方法)）：

```powershell
$env:SWAS_P4_REPLAY = $maskedPhase4
$env:SWAS_LUCK_REPLAY = $maskedRepeat
.\.venv\python.exe tools/verify.py --replay-root ..\MaaSW
```

</details>

---

## 公共资源与 Pipeline 维护规范

- **清单分片**：[assets/resource/manifest.json](assets/resource/manifest.json) 仅作索引；中性结构位于 `assets/resource/manifest/<domain>.json`，简中读取规则、正则、别名与 `calibrated` 状态位于 `assets/resource/manifest/zh_cn/<domain>.json`。
- **Pipeline 分域**：`assets/resource/pipeline/<domain>/` 存放流程与模板节点，`zh_cn/ocr.json` 存放本地化 OCR 节点。禁止使用已废弃的 `interrupt`、`is_sub`；`[JumpBack]` 仅允许同域局部恢复；所有新增输入动作必须在 `primary_inputs` 或 `interference` 中唯一登记。
- **双画幅兼容**：无文字图标放 `assets/resource/image/common/`，带字控件放 `assets/resource/image/zh_cn/`，全部在 [tools/ui_templates.json](tools/ui_templates.json) 登记相对路径与 SHA-256。居中面板使用 `center_bands`（有界高度横条），滑动使用控件命中框相对位移，新增或修改控件须覆盖 16:9（`1280×720`）与 21:9（`1680×720`）落点回归。
- **新促销弹窗维护**：新档期活动弹窗可在 [assets/resource/pipeline/hub/zh_cn/offer_signals.json](assets/resource/pipeline/hub/zh_cn/offer_signals.json) 增补或替换特征分支，同时保留独立关闭控件校验。

---

## 设计文档与验收报告索引

| 类别 | 文档 | 内容说明 |
| :--- | :--- | :--- |
| **顶层规范** | [AGENTS.md](AGENTS.md) | 开发约定、安全红线、反硬编码纪律与多代理协作边界 |
| | [资源与原子模块架构规范](docs/architecture_and_resource_map.md) | 魔灵召唤资源经济地图、副本三分、双轨铁律与 20 模块边界 |
| | [旧版资产迁移指南](docs/legacy_maasw_migration.md) | 从旧版 MaaSW 复用视觉经验与架构清零清单 |
| | [MaaFramework v6 Pipeline 协议](docs/reference_maafw_pipeline_v6.md) | Pipeline v6 节点、组合识别、动作与回跳语义本地参考 |
| | [离线截图资产索引表](docs/offline_screenshot_index.md) | 历史离线素材纯文件名分期索引（3,093 项） |
| **里程碑验收** | [Phase 4 开发与实机验收报告](docs/phase4.md) | 10 个 Phase 4 模块、试炼塔穿插、跨日互斥与完整验证摘要 |
| | [Phase 1–3 无人值守复验报告](docs/unattended.md) | 连续 2 批无人值守连战 + 前台穿插、领体与世界首领实测 |
| | [Phase 1–3 真机校准报告](docs/live_calibration_phase1_3.md) | 首轮真机校准、桥接覆盖率、问题修正与覆盖率变化 |
| | [Phase 3 离线验收报告](docs/phase3.md) | 7 个前台与补差模块架构验证及 Phase 1–3 待校准清单 |
| | [Phase 2 离线验收报告](docs/phase2.md) | 委托式后台连战、补体链、预设出售与满包清理 |
| | [Phase 1 离线验收报告](docs/phase1.md) | `MaaDevice` 内部取帧桥接、`StateStore` 与公共页面图 |
| | [Phase 0 基线报告](docs/phase0.md) | Alasio `self_mod` 独立构建、依赖锁与调度器适配 |

---

## 致谢

- [Alasio](https://github.com/LmeSzinc/Alasio) & [AzurLaneAutoScript (ALAS)](https://github.com/LmeSzinc/AzurLaneAutoScript) — 现代 Svelte 5 WebUI、强类型配置生成与原子任务调度哲学
- [MaaFramework](https://github.com/MaaXYZ/MaaFramework) — 强大的跨平台图像识别、OCR 与 Pipeline v6 状态机底座
