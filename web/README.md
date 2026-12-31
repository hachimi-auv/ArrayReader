# ArrayReader Web · 阵列读出工作台（网页版）

> 静态、本地优先的浏览器工作台：无账号、无云端、无遥测、无后端。实验数据、样片档案、记录与设置默认只保存在当前浏览器。
>
> **发布状态**：已上线于 [ArrayReader Web](https://hachimi-auv.github.io/ArrayReader/)（GitHub Pages，2026-12-31 部署）。已用未登录的新浏览器配置完成匿名验收：HTTPS 首页与静态资源、刷新与本地数据保留、能力窗口、模拟采集、CSV 下载、样片档案导入导出、离线重开，以及受控缺失 Web Serial 时的降级；真实 Web Serial 实板、系统原生选择器、其他浏览器/操作系统、真实旧版升级/更新提示未实测。`web/` 包含完整源码、测试、合成夹具与文档，可按下方步骤本地构建和运行。

ArrayReader Web 使用 Vue 3 + TypeScript + Vite 实现，与 ArrayReader 桌面版共享协议与数据格式（桌面参考基线读取于 2026-12-30，APP_VERSION 1.3.2），是桌面版的配套实现，而不是桌面应用的复制品。真实设备连接通过 Web Serial；缺少 Web Serial 时，模拟板、教程、样片档案、记录、回放与浏览器下载 CSV 仍可使用。

> 许可与品牌：见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [LICENSE-Inter.txt](LICENSE-Inter.txt)。本网页项目未声明新的仓库级开源许可；SMIL/ArrayReader 品牌资产与主题来自同一项目桌面仓，所有者已确认可随网页版公开托管。

完整操作说明见 [中文用户指南](docs/USER_GUIDE.zh-CN.md) 与 [English User Guide](docs/USER_GUIDE.en.md)。

## 功能概览

### 板卡、模拟与串口

- L1 V1-mini（12×12；USB1 500 Hz 级 / USB2 10 Hz 级；模拟板可公告 520.833 Hz）与 SIM 32×32（双向 10 Hz）平台；板卡中心展示接口、上限与能力，仅查看型号不改变当前实验。
- 模拟板使用真实 V1/V1.1 协议字节流、漏帧注入与温度源，不访问串口，不自动开始采集或录制。
- Web Serial 仅在用户点击“连接设备…”并在浏览器弹窗中选择端口后请求端口；真实串口连接需要 HTTPS 或 localhost。
- 串口单一控制权：以完整 12 字节 UID + 硬件身份（型号、硬件/固件版本、几何）仲裁；同 UID 的 USB1+USB2 合并为一板并显示接口；重复同角色或身份矛盾拒绝第二个控制器并释放临时资源；不同 UID 可并行；控制接口切换仅在空闲且无录制/导出时显式确认，不发送 STOP、不自动 START。上述合并/拒绝/切换/拔线行为由网页层与串口替身（真实 SimBoard 字节流）验证，不代表真实固件或物理 USB 行为。

### 映射来源、多组合与接线

- 不按尺寸推断接线：只有样片声明组合（完整行列数组）、用户在接线编辑器中加载并确认的预设、用户手工编辑，或显式“仅板端电阻”才能成为有效绑定。
- 首次使用或无匹配样片时提供“手动接线 / 加载预设 / 仅板端电阻”；取消保留原绑定与会话。仅板端电阻采集全部板端坐标（12×12 = 144 点，CSV 149 列），禁用样片坐标、压力与子集 CSV。
- 草稿目标与有效绑定分开：新目标默认空白草稿；载入预设或编辑只改草稿，应用并确认才替换有效绑定。采集中应用显示“下次开始采集生效”，已到达帧继续使用旧快照。
- 多组合选择：样片声明多个兼容组合且无已验证选择时，弹出紧凑选择器（组合名/ID、转接线、曲线修订、未接行列、样板坐标差异与完整预览）；不按数组顺序取第一个。零个兼容组合保留手动/预设/仅板端入口；唯一兼容组合直接绑定。确认前不激活候选、不写固定、不采集或导出其坐标；已有会话维持旧快照。
- 启动/录制/换速守卫：未确认映射来源、样片与映射尺寸不一致、当前库中修订/组合缺失或变化时阻止开始并说明原因；活动会话仍用旧映射而当前配置已换时阻止录制与换速；当前帧与配置不一致时阻止当前帧导出。旧记录与回放使用冻结快照。
- 内置合成样片 S03（多版本）提供两个兼容组合，可用于体验选择器；应用后可在侧栏或传感器库点“更换组合…”主动切换。

### 接线适用性、冲突与未确认草稿

- 统一判定“允许 / 需要复核 / 阻止”：按平台定义（L1 V1-mini 型号 1 或 SIM32 型号 0xFF01 的型号、配置、通道定义、硬件修订）与组合/曲线修订的声明、冻结快照来源比较；在传感器库、侧栏与选择对话框中显示限定板型、当前板型与处理方式。阻止的组合不能应用、固定或沿用；需要复核的组合必须逐次勾选确认，不写入固定安装或“上次配置”；未知板型身份按需要复核处理，绝不因字符串相同而放行。
- 板型限制来源冲突：现行 `compatibility.board_models` 与旧别名 `compatibility.boards` 作为独立来源分别评估，不能互相放宽。同一列表内多值仍任选匹配，已验证别名与 `0x` 十六进制规范化；任一来源明确排除当前板即阻止并列出两来源值；仅旧字段的合法旧档仍可用，空字段/空列表不构成限制。
- 修订与快照冲突：当前修订 `compat` 与组合内 `compatibility.curve_compat` 快照分别评估板型、几何、映射、方向与接线预设，按“阻止 > 复核 > 允许”取严格结果并附来源。快照中同名字段不能抹除当前修订的复核条件，快照自身声明的复核条件同样生效；空字段与一致声明不误伤。
- 所有入口共用同一判定：传感器库、侧栏、显式 `combo_id`、混合候选、更换组合、接线预设、固定恢复、重连沿用与重启。被阻止时仍可查看、导出与保存档案；只有显式“仅板端电阻”继续（不继承不兼容接线或标定）。空闲或活动会话的拒绝路径不发送额外 START/STOP，活动会话的 sid、录制与绑定保持不变，其他板不受影响；旧录制与回放保留冻结快照。
- 固定恢复、重连“沿用”与启动/录制守卫除冻结绑定外，还会重新评估**当前浏览器样片库**中的组合与修订；库端仅 `revision.compat` 漂移也会进入复核（`fixed.review.compatBlocked`）并禁用沿用，而不是被旧快照绕过。
- 未确认接线草稿：`wiring.source=swipe` 且 `confirmed=false` 的样片可导入、查看、导出与继续手动修正，但标为“待确认”，不会因数组齐全或选中档案而自动采用；选择时弹出确认对话框，取消或刷新保持未确认。用户明确确认后才应用，并把 `confirmed=true`（保留来源 swipe 与确认时间）写入浏览器本地样片库，之后刷新、固定与重连沿用有效。本版本不提供手划识别。

### 采集、录制与回放

- 连续/单次采集；按 INFO 动态限制帧率；十进制 mHz 校验；请求/ACK/有效实收/绘制 FPS 分开；暂停查看只冻结视图；运行时换速先确认录制、STOP→ACK→核对代次→新 START；失联标“会话中断”，不补帧、不自动重启。
- 录制仅在显式点击后写入本地草稿，持续写入 IndexedDB 并显示帧数/时长/估计大小；停录不停止采集；结束时可保存记录、稍后、放弃或直接导出 CSV；崩溃/关闭后恢复为草稿；停止板卡/停止全部自动收尾并保留草稿。
- 记录与回放：正式记录、草稿、导入三类；回放使用冻结的板卡/样片/接线快照，不停止其他板卡采集；可导出记录归档 ZIP（`manifest.json`、`frames.bin`、`index.jsonl`、`temps.jsonl` 或等价元数据），可导入桌面 `arrayreader.recording/1`（ZIP 或四个文件）。导入只加入本地列表，不自动打开、不覆盖已有记录。

### CSV 导出

- 文件、记录页与停录对话框共用同一向导：当前帧深冻结快照或整段记录/草稿；全阵列/选中测点/温度流；宽表/长表；传感器/板端坐标；整段/起止原帧号/最后 N 秒/每 N 帧抽取（原帧号不重排）；电阻 Ω、压力 kPa、R16 原始码、质量码、解卷时间；可改名；预览；取消不回落下载。
- 保存方式：浏览器下载（UTF-8 BOM + CRLF CSV + metadata JSON；32 MiB 或 100 万行先到分卷；多卷只生成逐卷链接与 manifest，不自动连续下载）与“另存为 CSV…”（File System Access，用户选择位置并允许写入，成功关闭后才显示“已保存 文件名”；取消不偷偷改走下载；多卷单文件 FSA 明确拒绝；目录模式核心已实现但 UI 未接入）。
- 单文件浏览器下载需在内存中组装整个文件，界面显示内存提示；约 30 万帧 × 86 列约 179 MiB，浏览器下载自动分为 6 卷 + manifest。导出期间底部进度可取消；取消后不留链接、不触发下载；重试重新生成。manifest 记录字段、单位、时间定义、冻结映射、标定快照、分卷边界与 SHA-256。

### 传感器库

- 内置合成样例（只读）+ 浏览器本地样片。导入桌面导出 JSON：预览与 `points_digest` 校验 → 同名/同 ID 冲突（保留已有 / 另存新样片 / 取消）→ 确认入库 → 显式应用。应用不改变历史记录/回放。
- 本地记录以规范对外交换格式存储（`storage_version: 2`），读写经同一编解码入口；旧版内部模型记录首次加载时迁移并保留合法未知扩展字段（不再产生 `extra.extra`，字段名恰为 `extra` 也保留）。导出与桌面器件 JSON 语义一致；桌面库回读按已知字段比较，忽略桌面导入刷新 `updated_utc` 的差异；桌面会剥离设备/修订/组合根/路径/组件/补偿层的未知字段，但保留原始 `wiring.snapshot` 内的未知字段并计入内容摘要（同 UUID 带与不带快照扩展会显示内容冲突，不静默覆盖）。
- 复制、编辑元数据、可选新增曲线修订（不删除旧修订）、新建样片（元数据 + 可选曲线点，linear/pchip，留空为仅电阻）；删除本地样片不影响历史记录，已绑定板退回仅板端电阻并撤销固定/上次记录。

### 固定安装与重连

- 固定安装 v2 保存完整不可变绑定（样片、稳定 `combo_id`、修订/组合指纹与内容、几何、完整行列数组含 null、映射版本、板卡完整 UID/型号/硬件与固件版本/尺寸、整绑定指纹），不保存组合数组序号。
- 同一页面移除再添加或刷新后重连，仅在完整 UID 与硬件身份匹配、配方仍有效且板卡空闲时自动恢复，绝不自动 START、写板或录制。旧版 v1、缺失/变化的修订或组合、被改动的线序或损坏/不可读存储进入“待复核”；写入/撤销失败显式报错并回滚 UI。关闭固定安装保留“上次配置”供重连沿用；解绑、仅板端电阻、更换样片/接线或删除已绑定样片会撤销旧关联。
- 重连可选“沿用上次配置 / 更换样片或接线 / 仅板端电阻”；沿用前重新验证当前库中等价性，无法证明时禁用并显示原因；取消保留旧记录，下次重连再提示。固定恢复、沿用与启动守卫会重新评估当前库的适用性与硬件身份。

### 模拟身份与演示隔离

- 同型号多实例按“空闲且持久化优先”分配完整 UID，活动 UID 永不复用；删除后新增不继承已有固定/最近绑定。双板演示使用临时 `DEMO-*` 身份，不写、不撤销普通固定/最近记录，也不改用户样片；退出或刷新后恢复原配置且空闲。

### 界面、主题与多语言

- 工作台：顶部菜单、命令面板、快捷键、活动栏、可收起侧栏、多标签、底部输出与状态栏；热图 Canvas 2D（传感器/板端坐标、对数/线性、锁定范围、旋转/镜像）、测点检查器、uPlot 趋势、时间轴与回放；悬停详情按视口自动翻转并避让停止按钮。
- 短屏与提示：520×360 级短屏合并为单条紧凑提示并停靠状态栏区域，不拦截指针；工具栏/时间轴更紧凑，热图吸收剩余高度；时间轴轴号按单元格大小抽稀（保留首尾）。停止本板/停止全部/停止全部模拟保持可见可点；设置关闭后立即 Ctrl+B 只切换一次，焦点返回原控件。
- 外观：14 套主题（至少包含 lavender、graphite、contrast、contrast-light）；预览/取消/应用才持久化；减少动效时直接切换；字号 90%–150%；简体中文/English 运行时切换（不改数字、存储键、测点编号、CSV 字段名）；绘制上限 30/60 FPS（仅绘制，不丢帧/记录）。

### PWA 与离线

- 应用外壳 precache（版本化缓存，仅清理本应用前缀的旧缓存）；离线可打开并继续模拟/回放/本地数据；首次加载需要网络，应用外壳缓存完成后才可离线打开。
- 安装提示可“不安装，继续使用网页”并持久忽略；新版本等待，不自动 skipWaiting；采集/录制/导出/保存对话框期间禁用并解释；仅空闲且用户点击后激活并重载。

### 备份、恢复与清理

- 设置（活动栏齿轮或“视图 → 外观”）包含主题、字号、语言、绘制上限、显示输出、本地数据备份/恢复、站点存储估算。
- 备份下载 JSON（样片库、预设、记录/草稿及帧、设置）；恢复会替换当前浏览器本地数据，需确认；采集/录制/导出/保存对话框进行中拒绝恢复。
- 清理站点数据、换域名/浏览器、隐私窗口或配额不足都可能丢失本地库，请先备份。备份文件可能包含实验数据，请勿上传公共仓库。

### 浏览器能力窗口

- 帮助 →“浏览器与设备能力…”按 API 探测（不按 UA 猜测）显示安全上下文、Web Serial、File System Access 文件保存、目录选择、IndexedDB、Service Worker/离线缓存、StorageManager 配额估算的“可用/不可用”卡片与诊断信息；每次打开重新探测。
- “可用”只表示当前环境允许发起请求：Web Serial 可用仅表示可以请求端口，真实连接必须由用户点击“连接设备…”并选择端口，不代表已授权或已连接；文件保存可用仅表示可以发起保存请求，用户仍需在系统弹窗中选择位置并允许写入，浏览器下载 CSV 始终可用；目录选择独立探测与展示（`showDirectoryPicker`），CSV 目录模式当前未接入 UI。
- 安全环境缺少 Web Serial 时只提示串口限制，模拟、教程、样片档案、记录、回放与浏览器下载 CSV 仍可用；缺少保存 API 时只提示 CSV 回退浏览器下载；两者独立判断。非安全上下文（非 HTTPS 且非 localhost）优先解释环境限制与 HTTPS/localhost 解决方式，不把环境导致的不可用归因于浏览器不支持，并且只显示一条环境警告。
- 诊断信息与文案均支持中英文切换；打开、关闭或重开窗口只重新探测 API，不会请求端口、选择文件、连接、采集或写入文件/实验数据。切换界面语言只更新窗口文案并由应用保存语言偏好（`arrayreader.web.v1.settings`），同样不触发上述请求、采集或写入文件。详见用户指南“浏览器与设备能力窗口”一节。

## 快速开始

环境：Node.js 22–24（`package.json` 的 `engines` 为 `>=22 <25`）与 npm ≥10。所有脚本通过 `node` 直接调用本地依赖入口，不依赖全局 CLI，也不嵌套调用 npm。

```bash
# 从仓库根目录进入 web/ 后执行
cd web
npm ci                      # 按 package-lock.json 安装
npm run dev                 # 开发服务器 http://127.0.0.1:5173/（base = /）
npm run typecheck           # vue-tsc --noEmit -p tsconfig.app.json
npm test                    # Vitest 单元/互通测试（tests/unit）
npm run test:perf           # 300,000 帧 / 500 Hz 协议逻辑回放基准（Node）
npm run test:e2e            # 类型检查 + 构建 + Playwright 真实 Chrome 测试（tests/e2e）
npm run test:long           # 10 分钟 500 Hz 实时前台长跑 + 重开 + CSV 下载
npm run build               # 生产构建到 dist/（默认 /ArrayReader/ 子路径）
npm run preview             # 静态子路径预览 http://127.0.0.1:4173/ArrayReader/
```

- 生产构建是纯静态文件（`dist/index.html`、`assets/`、`manifest.webmanifest`、`sw.js`、品牌/图标），不需要 Python 或后端服务。
- 默认构建 base 为 `/ArrayReader/`；自定义域名/根路径用 `VITE_BASE=/ npm run build`，更换仓库名用 `VITE_BASE=/<repo-name>/ npm run build`。manifest 的 `start_url`/`scope` 与 Service Worker 缓存随 base 生成。
- 预览与 E2E 使用 `scripts/preview.mjs`：只服务 `dist/`，固定挂在 `/ArrayReader/`，对入口、`sw.js`、manifest 使用 no-cache，其余资源长期缓存；E2E 会自动启动预览服务，本地已有服务时复用（CI 环境不复用）。
- `npm run test:e2e` 会先执行类型检查与生产构建，再运行 Playwright；浏览器使用本地已安装的 Google Chrome（Playwright `channel: 'chrome'`），项目不下载浏览器。
- 若 `node`/`npm` 不在 PATH，请先把对应可执行目录加入 PATH 后再运行上述命令。

## 目录结构

```text
web/
  index.html                 入口（%BASE_URL% manifest、主题色、apple-touch-icon）
  package.json / package-lock.json
  vite.config.ts             子路径 base；构建期生成 sw.js 的 precache 清单与版本
  vitest*.config.ts          单元测试与性能基准配置
  playwright.config.ts       Chrome channel、zh-CN、单 worker、JSON 报告
  public/
    manifest.webmanifest     PWA manifest（相对 start_url/scope）
    assets/icons/            192/512/maskable/apple-touch 图标
    assets/brand/            SMIL/ArrayReader 品牌资产副本
  src/
    core/protocol/           V1 分帧/CRC、INFO/TLV/STATUS/TEMP、R16 全表、mHz 帧率与能力、双向
    core/sim/                虚拟板（真实协议字节）、漏帧注入、温度源
    core/transport/          传输抽象（模拟/串口）
    core/serial/             Web Serial 仅用户点击 requestPort；串口替身
    core/runtime/            每板状态机：握手/准入/会话/心跳/单次/失联/读锁写锁
    core/sensor/             样片档案、points_digest、单位、压力、映射、预设、内置样例、适用性判定
    core/csv/                统一 CSV 计划/编码/分卷/元数据/命名/FSA 与 Blob 目的地
    core/recording/          桌面兼容 arrayreader.recording/1 读写、ZIP
    core/storage/            IndexedDB 与备份/恢复
    app/                     偏好/标签/主题、工作台状态、命令、PWA、能力探测
    components/              外壳、对话框、输出、趋势图、主题选择器等
    views/                   欢迎/板卡中心/热图/传感器库/接线/记录回放/CSV 向导/教程
    i18n/                    zh / en 完整资源（键集合编译期约束一致）
    data/tutorials.json      桌面教程 8 主题/50 步骤双语文本
    assets/themes/*.json     14 套桌面主题色
  tests/
    unit/                    Vitest 单元/互通测试（协议、模拟板、样片、CSV、记录、绑定、适用性等）
    perf/                    300k 帧协议回放基准（不随 npm test 运行）
    e2e/                     Playwright 浏览器测试、helpers 与合成夹具
    fixtures/                合成测试夹具（csv/protocol/recording/sensor 等）
  scripts/
    preview.mjs              /ArrayReader/ 静态预览
    longrun-500hz-10min.mjs  10 分钟 500 Hz 实时长跑与证据脚本
  docs/                      中英文用户指南
  THIRD_PARTY_NOTICES.md     第三方依赖、资产来源与许可说明
  LICENSE-Inter.txt          Inter 字体 OFL-1.1 许可文本
```

`web/` 是自包含组件：构建、测试与文档不依赖外部证据目录、桌面程序或任何后端。

## 数据、文件与隐私

- **浏览器本地存储**：IndexedDB 数据库 `ArrayReaderWeb_v1_default`；传感器记录存规范对外交换格式并带 `storage_version: 2`；偏好/最近帧率/旧版标记在 `arrayreader.web.v1.*`；固定安装与上次确认绑定在 `arrayreader.web.v2.fixedBindings` / `arrayreader.web.v2.lastBindings`（含稳定 `combo_id`、完整线序、指纹与机器身份）；旧版 `arrayreader.web.v1.fixedBindings` 只用于提示复核，绝不自动套用；演示板 `DEMO-*` 身份仅存在于当前页面会话；Service Worker 缓存前缀 `arrayreader-web-shell-`，只清理本应用缓存，不注销其他应用 Service Worker。
- **CSV/记录归档**：浏览器下载会真实触发下载，文件进入浏览器下载目录（由浏览器设置决定）；网页无法读取或控制该目录。选择“另存为 CSV…”时通过 `showSaveFilePicker` 在用户点击时发起保存，成功关闭后才显示“已保存 文件名”，不编造绝对路径。单文件 FSA 只写 CSV 本身，metadata 内容保留在结果文本中；需要独立 manifest 文件请使用浏览器下载（生成 CSV + metadata.json 两个链接）。
- **备份/恢复**：备份为 JSON 下载；恢复会替换当前浏览器中的样片、记录与设置，需确认。清理站点数据、换域名/浏览器、隐私窗口或配额不足都可能丢失本地库。
- **隐私**：串口数据、板 UID、档案、记录、文件名、权限句柄留在浏览器本地；不写入 URL、不上传、无遥测/分析/云账号。当前仅使用模拟数据与桌面仓合成样例，未使用真实用户数据。
- **导入安全**：JSON、CSV、记录归档与文件名均按不可信文本解析，限制大小/层级/路径（ZIP 防越界、展开上限等），不执行用户代码。
- **安全上下文**：Web Serial、File System Access 文件保存与目录选择需要 HTTPS 或 localhost；安全上下文缺失时仍可使用模拟、教程、档案、记录、回放与浏览器下载 CSV。

## 浏览器支持与能力边界

| 环境 | 状态 |
|---|---|
| 桌面 Chrome（Playwright 驱动，headless） | 已自动化验证：核心采集与 CSV 下载、多板隔离、串口替身、记录/回放/导入、传感器库、适用性与冲突、窄屏与短屏、离线与更新门控、长跑与全宽分卷导出 |
| 公网 GitHub Pages HTTPS（2026-12-31） | 已用未登录 Chrome 159 新配置匿名验收：首页/JS/CSS/manifest/sw 200、刷新与本地数据保留、能力窗口、模拟采集、真实 CSV 下载、样片导入导出、离线重开、受控无串口降级；真实 Web Serial 实板、系统原生选择器、其他 OS/浏览器与真实旧版升级未实测 |
| 桌面 Chrome/Edge（人工操作） | 未逐项人工验证；自动化未使用真实 Web Serial 端口或系统原生文件选择器 |
| Edge | 未单独运行；使用相同的 Chromium 能力探测路径 |
| Firefox / Safari / macOS / Linux | 未测试；Web Serial/FSA 可能缺失，此时降级为模拟、记录、回放与浏览器下载 |
| 移动设备/手机浏览器 | 未在真机测试；520×360 级响应式与模拟/回放/教程可用性已自动检查；不承诺手机直连板卡 |
| 真实 L1/SIM 32×32 板卡、CH340X 驱动、真实 USB 枚举/合并、真实拔线/休眠/重新枚举 | 未测试；串口路径仅通过串口替身（真实 SimBoard 字节流）验证 |
| 真实 Web Serial 权限弹窗、系统 COM 列表、原生保存/目录选择器 | 未测试；自动化使用串口替身与结构化 FSA 句柄模拟，浏览器下载为真实事件 |
| 浏览器 Ctrl+加减号缩放 | 未自动化；应用内字号 90%–150% 与 520×360 短屏中英文 100/125/150% 已检查 |
| 在线托管、HTTPS 线上地址、真实旧版升级 | 已通过手动 GitHub Pages 工作流部署到 <https://hachimi-auv.github.io/ArrayReader/>；公网匿名验收通过。真实旧版升级与跨版本更新提示尚未验证；不启用 push 自动部署 |

能力边界（与“帮助 → 浏览器与设备能力…”一致）：

- 能力窗口通过对象/API 探测（`navigator.serial.requestPort`、`showSaveFilePicker`、`showDirectoryPicker`、`indexedDB`、`serviceWorker`、`navigator.storage.estimate`），不按 User-Agent 猜测；每次打开重新探测。
- **安全上下文**：Web Serial、文件保存与目录选择在 HTTPS 或 localhost 下才可能可用。非安全上下文先解释环境限制与 HTTPS/localhost 解决方式，不把环境导致的不可用归因于浏览器不支持；只显示一条环境警告。
- **Web Serial 可用 ≠ 已授权/已连接**：仅表示浏览器允许请求端口；必须由用户点击“连接设备…”并在弹窗中选择端口；授权不等于选中正确板卡，浏览器不能保证显示原生 COM 编号或静默重连。
- **文件保存可用 ≠ 已授权写入**：仅表示可以发起保存请求；用户仍需在系统弹窗中选择位置并允许写入；取消不会回落下载，也不会写入。浏览器下载 CSV 始终可用。
- **缺少串口**：只提示串口限制；模拟板、教程、样片档案、记录、回放与浏览器下载 CSV 仍可用。
- **缺少保存 API**：只提示 CSV 回退到浏览器下载；不影响模拟、记录与回放。
- **目录选择**：单独显示并跟随 `showDirectoryPicker`；与文件保存分别判断；当前 CSV 目录模式未接入 UI，目录选择“可用”仅表示可以请求目录授权。
- 打开、关闭或重开能力窗口只重新探测 API 并更新文案，不请求端口、选择文件、连接、采集或写入文件/实验数据；切换界面语言只更新文案并保存语言偏好（`arrayreader.web.v1.settings`），同样不触发请求、采集或写入。中英文文案均可切换。

## 已知限制与范围说明（务必阅读）

1. **真实硬件/串口未联调**：没有真实 Web Serial 端口/硬件。串口替身覆盖取消/拒绝/占用/驱动/冒充模拟/未知板型/成功 USB1/USB2/同 UID USB2 合并/重复同角色/身份矛盾/无完整 UID/拔出重连，但真实权限弹窗、驱动、吞吐、真实 USB 枚举/合并、真实掉电与休眠均未验证；Web 层合并/拒绝/切换不能推断物理固件行为。
2. **划线识别手势助手未交付**：接线页隐藏入口并说明；手工逐线、整排粘贴、反序、交换、预设、导入导出、反查与预览完整可用；真实手势、按压核对与 CSV 曲线导入未实现。
3. **固定安装仅限当前浏览器**：配方保存在当前浏览器配置的 localStorage v2；未验证跨浏览器/跨机器/真实重启与硬件掉电；旧版/损坏/指纹或线序不符进入复核，不自动套用；存储失败显式报错并回滚，但浏览器完全拒绝存储时刷新后无法保证清除旧记录；软件无法检测无源阵列是否被换掉。
4. **FSA 目录模式与 Worker 未接入**：CSV UI 只提供单文件“另存为 CSV…”与浏览器下载，不提供目录选择入口；单文件 FSA 遇多卷明确拒绝；CSV 导出在主线程执行，未使用 Web Worker，大表导出期间 UI 主线程仍会被长任务占用；单文件浏览器下载需在内存中组装整文件，低内存设备可能卡顿或失败。
5. **没有 URL 深链路由**：应用为页签式单页；刷新会回到应用外壳/欢迎页，hash 不驱动视图切换；可分享具体页面的链接属于后续功能。
6. **在线托管与部署范围**：站点通过手动 `workflow_dispatch` 工作流部署到 GitHub Pages，未启用 push 自动部署。公网匿名验收于 2026-12-31 通过；真实旧版升级、跨版本更新提示、CDN 缓存行为、真实 Web Serial 实板、系统原生选择器与其他浏览器/操作系统仍未验证。
7. **桌面契约差异（未改桌面源码）**：网页为实现“显式排除必须阻止、未确认不得自动采用、未知身份不算已验证”独立落实判定；桌面 `validate_combo` 对修订级显式排除只给复核，不读取 `curve_compat` 快照与旧 `boards` 别名，不校验快照来源，对未确认 swipe 草稿返回 ok，且未对 `0x1` 做数字规范化。桌面可能允许网页阻止的旧档，或剥离部分未知扩展字段；桌面真实修复不在本项目范围。
8. **样片档案的部分桌面能力无编辑入口**：R₀ 空载基线、逐线线阻、外部串联路径仅解析/展示/保留并导出，不提供录入、版本化、恢复或自动扣除；临时调零未接入 UI；压力使用曲线原始电阻与 PCHIP/linear 换算，无温度补偿模型，不自动扣线阻。
9. **设备健康/范围**：健康对话框展示 INFO/STATUS/温度/计数；不提供固件刷新、桌面 EXE 更新、任意插件、云同步或固件中心。
10. **主题揭色**：不使用 View Transitions，改为不接收指针事件的 DOM 遮罩；减少动效时直接切换。离线仅缓存应用外壳，不缓存实验数据、记录或 CSV。
11. **打包与语言细节**：主 JS 以单个较大分块打包（构建时 Vite 可能给出分块体积提示），未做代码分割；首次加载与更新会请求站点静态资源。核心层少数错误原因/CSV 警告文本为英文，中文界面下可能中英混合；CSV 字段名固定英文。
12. **长时高频与全宽导出**：`npm run test:long` 在自动化 headless Chrome 单标签可见/聚焦（Playwright 关闭后台节流）下用模拟 L1 以 500 Hz 录制 10 分钟（约 30 万帧），含真实 IndexedDB 落库、重开回放与全帧 CSV 下载（自选测点）。约 30 万帧 × 86 列全宽导出约 179 MiB，浏览器下载自动分为 6 卷 + manifest，逐卷点击；单文件替代路径内存占用更高。以上为无头环境、合成记录或模拟板结果，不代表物理显示器前台、真实串口、固件或外部磁盘。
13. **多组合选择范围**：选择器只在样片声明多个兼容组合时出现，不会凭空生成或推断接线；零个/唯一组合的行为如上；组合名称/内容变化或缺失会要求复核；固定安装不依赖数组序号。
14. **档案迁移与未知字段**：网页保留合法的未知扩展字段；仅对旧版无版本记录中的单层 `{extra:{...}}` 包裹做一次解包迁移并回写 `storage_version: 2`；迁移失败保留原记录并报告错误。桌面回读一致按已知字段比较并忽略 `updated_utc` 差异；原始 `wiring.snapshot` 内的未知字段会保留并计入摘要。
15. **适用性判定边界**：`board_models` 按精确标识 token（数字、`0x` 十六进制、平台 id、配置、短别名）匹配已登记的 L1/SIM32 平台，绝不做子串匹配；未登记协议型号不因字符串相同而视为已验证；新增板卡/固件平台需先登记平台定义；未知板型身份按需要复核处理；与当前已知板无关的第三个板型号返回排除。手工重映射若与阻止组合的快照/声明一致仍会被拒绝；用户明确选择仅板端电阻或另一可用映射才可继续。需复核组合不写固定安装与“上次配置”。
16. **未确认接线确认范围**：确认更新浏览器本地样片库中的 `wiring.confirmed=true`（保留 `source=swipe`，写入 `verified_utc`/`updated_utc`）并重算组合/绑定指纹；不改写导入的原始 JSON 文件，也不回写桌面库；查看/继续手动修正不会自动确认，应用/保存草稿仍需显式勾选；确认状态随网页导出档案往返，桌面是否保留取决于桌面实现（未验证）。
17. **短屏与移动端**：520×360 中英文 100/125/150% 已自动检查；更小手机屏与真机未测；单采集/录制中按钮文字的最坏换行未逐一测量；极小屏可能仍拥挤。

## 测试与运行时证据

测试与夹具全部在 `web/` 内自包含，不需要外部证据目录或真实设备。夹具为合成数据，位于 [tests/fixtures/](tests/fixtures/)；单元/互通测试位于 [tests/unit/](tests/unit/)；浏览器测试位于 [tests/e2e/](tests/e2e/)；性能基准位于 `tests/perf/`。精确用例数量以 `npm test` 与 `npm run test:e2e` 的实际输出为准，本文档不固定总数。

```bash
cd web
npm test            # Vitest 单元/互通测试
npm run test:perf   # 300,000 帧协议回放基准
npm run test:e2e    # 类型检查 + 构建 + Playwright 浏览器测试
npm run test:long   # 可选的 10 分钟 500 Hz 实时长跑
```

- **测试范围**：协议 V1 分帧/CRC/INFO/TLV/STATUS/TEMP、R16 全表、帧率与能力、模拟板、串口替身、CSV 计划/编码/分卷/元数据、记录读写与 ZIP、样片编解码/摘要/映射/曲线、绑定与适用性、多组合/冲突/快照判定、固定安装与重连、档案迁移与未知字段、热图/时间轴/主题/多语言/PWA 等界面行为。
- **性能基准**：DATA 帧 = 16 B 头 + 288 B 负载 + 2 B CRC = 306 B；300,000 帧 DATA = 91,800,000 B；控制流量单独统计；0 丢帧/0 CRC/0 序号错。
- **证据输出目录**：E2E、性能与长跑脚本在未设置 `ARRAYREADER_ACCEPTANCE_DIR` 时，默认写入本地被忽略目录 `web/test-results/local-acceptance/`；设置 `ARRAYREADER_ACCEPTANCE_DIR=<dir>` 时写入该目录。日志、下载、截图与性能 JSON 等运行证据不属于仓库内容，`.gitignore` 已忽略 `test-results/`；请在本地或自己的 CI 中生成与保存，不要依赖仓库内预置验证记录。
- **测试钩子**：仅当页面由自动化通过 `addInitScript` 设置 `window.__ARRAYREADER_TEST__` 时生效（串口模式、固定/存储故障注入、调试状态）；正常访问不会启用，也不访问真实串口。调试状态只暴露工作台状态、串口发送帧留痕、替身统计与固定/重连记录，不写业务数据。
- **未自动化项**：真实 Web Serial 权限弹窗与硬件、系统原生文件选择器、真实旧版升级、跨浏览器/跨 OS 兼容性、浏览器级缩放、手机真机。
- 测试命令说明：`npm run test:e2e` 使用本地已安装的 Google Chrome（Playwright `channel: 'chrome'`）；如本地无 Chrome，需自行安装或调整 `playwright.config.ts`。`npm run test:long` 约需 10 分钟，输出写入上述证据目录。

## 第三方、许可与来源

- 依赖与许可清单见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；Inter 字体以 `@fontsource-variable/inter` 本地打包（OFL-1.1），许可文本为 [LICENSE-Inter.txt](LICENSE-Inter.txt)；uPlot（MIT）与 fflate（MIT）本地打包；Vue（MIT）为 UI 运行时。
- 协议、R16 表、样片处理与 CSV/记录兼容性参照 ArrayReader 桌面源码实现；本网页项目是配套实现，不是桌面应用的复制品。教程文案与结构来自同一项目的桌面教程/i18n 资源，网页教程为改编的只读工作台视图。
- 品牌与主题：SMIL/ArrayReader 品牌图、PWA 图标与 14 套主题来自同一项目桌面仓；所有者已确认可随网页版源码、主题与品牌图形资产公开托管。该确认不改变本网页项目未声明新的仓库级开源许可（`package.json` 为 `UNLICENSED`）的状态，也不要假定可脱离项目与品牌上下文单独再分发；本文档不构成法律意见。

## 英文摘要 / English summary

ArrayReader Web is a static, local-first Vue 3 + TypeScript + Vite workbench for browser-side array readout, built as a desktop-compatible companion (desktop reference baseline read 2026-12-30, APP_VERSION 1.3.2). It is deployed at <https://hachimi-auv.github.io/ArrayReader/> via a manual GitHub Pages workflow (2026-12-31) and passed anonymous verification in a fresh, logged-out Chrome context: HTTPS home and assets, refresh with local-data persistence, capabilities, simulation, real CSV download, sample-profile import/export, offline reopen and controlled serial-missing degradation. Real hardware/Web Serial, native file pickers, other browsers/OS and real old-to-new update prompts remain untested. It has no accounts, backend, cloud storage or telemetry — experimental data, sensor profiles, recordings and settings stay in the browser.

It covers L1 V1-mini 12×12 and SIM 32×32 boards with simulator and Web Serial transports sharing one V1 protocol parser/state machine, traceable mapping provenance (declared combos, confirmed presets, manual editing, or explicit board-only resistance; never inferred from array size), multi-combo selection, board × combo applicability (allowed / needs-review / blocked) with separate restriction sources (`board_models` vs legacy `boards`; current revision `compat` vs `curve_compat` snapshot), unconfirmed swipe drafts, fixed installs with reconnect Keep/Change/board-only, frozen-snapshot recording/replay, a unified CSV export wizard with real browser downloads or File System Access saving, a sensor library with desktop JSON interchange, backup/restore, 14 themes, zh/en i18n, and a PWA app shell with offline support and user-gated updates. Applicability, fixed restore, reconnect Keep and start guards re-evaluate the current library, so library-side revision drift is caught.

The browser capability window (Help → Browser & device capabilities…) probes APIs rather than the User-Agent. “Available” only means a request may be made: Web Serial still requires the user to click Connect and choose a port; file saving still requires choosing a location and allowing writes; browser-download CSV always remains available. Insecure contexts are explained first as an environment limitation (use HTTPS or localhost) with a single warning. Opening, closing or reopening the window only re-probes APIs and never requests ports/files, connects, acquires, writes files or touches experimental data; switching the UI language only updates its copy and persists the locale preference (`arrayreader.web.v1.settings`), with no port/file request, acquisition or file write.

Quick start from `web/`: `npm ci`, `npm run dev`, `npm run typecheck`, `npm test`, `npm run test:perf`, `npm run test:e2e`, `npm run test:long`, `npm run build`, `npm run preview`. Node.js 22–24 and npm ≥10 are required; the default production base is `/ArrayReader/` (override with `VITE_BASE`). All tests and fixtures are self-contained under `tests/` (synthetic data); evidence output defaults to the ignored local directory `web/test-results/local-acceptance/` and can be redirected with `ARRAYREADER_ACCEPTANCE_DIR`, but evidence is not shipped in the repository.

Known limits: no real hardware/serial validation (stand-in evidence only); native file pickers untested; gesture-recognition wiring assistant not delivered; FSA directory mode and Web Workers are not wired into the UI; fixed installs are browser-local; no URL deep-link routing; the web deliberately differs from the desktop `validate_combo` on revision-level exclusions, `curve_compat` snapshots, legacy `boards`, unconfirmed swipe drafts and hex normalization; deployment is a manual GitHub Pages workflow (no push auto-deploy), with public anonymous verification completed 2026-12-31, while real old-to-new upgrades, CDN cache behaviour and other browsers/OS remain untested. Licences and brand notes are in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSE-Inter.txt](LICENSE-Inter.txt): the owner confirmed permission to host the SMIL/ArrayReader brand assets with the web source/theme; the web project declares no new repository-wide OSS licence.
