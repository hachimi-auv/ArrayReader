# ArrayReader 软件更新离线工具（维护者）

本目录独立于客户端，**不进入安装包**。用于维护者离线生成/保管软件更新密钥、导出公钥和指纹、按最终文件生成待签清单、预览确认签名、独立验签、同版本续签与换钥过渡。工具已完成源码与隔离测试；客户端已内置软件专用生产公钥（**私钥/口令不在工程内**），官方 Stable 源已上线，1.2.2、1.3.0、1.3.1、1.3.2、1.3.3 与 1.3.4 已公开发布；1.3.4 已通过已签 Stable 清单（sequence 6）上线，签名产物与发布记录见 `08_验证/待复验/发布1.3.4_取消一致性/signing/stable.json` 与 `08_验证/待复验/发布1.3.4_取消一致性/github/发布记录.md`。工具不联网、不上传；正式签名与发布由维护者离线完成。

## 现在怎么启动

1. 使用项目锁定的 Python 3.13 环境（需要 `cryptography`；构建/开发机已安装）。
2. 在资源管理器双击 [`ArrayReader_SoftwareUpdate_Tool.cmd`](ArrayReader_SoftwareUpdate_Tool.cmd)，出现编号菜单。
3. 也可以在该目录运行：

~~~powershell
python -B tools\software_release.py interactive
python -B tools\software_release.py --help
~~~

Windows 入口只是调用同一个工具；也可以在命令行用子命令（见下）。首次和后续正式操作都要求维护者在场输入口令，工具不会接受口令写在命令行中。

## 当前状态（必须如实告知使用者）

- 软件专用生产信任资源 `01_通用上位机/源码/resources/software/trust/software_production_trust.json` 已内置 1 把维护者离线导出的软件生产公钥（key ID `arrayreader-software-prod-2026`，指纹 `3f581758f7f82609d3f980142b88027c575a237ed2fce0eaf83e4ba941327cb4`）；**生产私钥/口令不在工程、安装包或证据中**。
- 官方源配置 `resources/software/sources.json`：Stable 已指向正式 GitHub Raw 地址并 `launched=true`；Beta 未开通。`distribution/software/stable.json` 当前已签目录登记已上线的 1.3.4（sequence 6，SHA-256 `9baf9a74fd2fc677e5379630aad70e5c6a6436f351f34047cdd050ad1eca8f74`，签发 2027-01-01T04:03:12Z，到期 2027-06-30T04:03:12Z）；上一份 1.3.3（sequence 5，SHA-256 `5ccabbd5…5287`）保留在 Git 历史，不应再用于后续上线。
- 密钥工具演练仍可在隔离临时目录或测试存储中完成生成→导出→备份→待签→签名→独立验签→续签→换钥合并；正式密钥只能由维护者亲自生成并离线保管。
- 本地测试生成的临时密钥不是生产密钥；不要把测试密钥或测试输出写入生产信任资源，也不要把私钥放入工程、证据、发布物或聊天。

## 第一次上线：维护者亲自做两件事

### 1. 首次生成并备份软件更新密钥

1. 选择仓库、桌面同步和云同步目录之外的离线位置（例如离线 U 盘或本地专用文件夹）。不要把私钥放工程目录、OneDrive/Dropbox 等同步目录、日志或聊天。
2. 双击 Windows 入口，选择 **1 首次生成软件更新密钥并导出公钥**：填写加密私钥文件路径、公钥导出路径、密钥 ID（可空自动生成），按隐藏提示输入至少 12 个字符的口令两次。
3. 记下屏幕显示的**密钥 ID、公钥指纹 SHA-256（原始 32 字节 Ed25519 公钥的 SHA-256）**；将导出的 `software_production_trust.json` 和指纹交给集成/发布负责人（A）。**只交公钥文件和指纹，不交私钥、口令**。
4. 用菜单 **3 备份加密密钥与公钥** 到第二份离线介质；把备份文件放进一个只保存加密文件的安全位置。
5. 用菜单 **9 恢复演练**：选取备份中的加密私钥与公钥文件，输入口令，确认显示“口令正确且公钥匹配”。这一步不会输出或保存任何明文私钥。

### 2. 收到正式请求时再在离线环境签名

1. A 将软件专用公钥内置到客户端，按实际公钥指纹核对；C 确认官方源实际可匿名读取且清单发布顺序正确。未完成前不要宣称正式在线更新已开通。
2. 维护者把最终安装版 `ArrayReader-<版本>-win-x64-setup.exe`、便携版 `ArrayReader-<版本>-win-x64.zip` 放入同一个暂存文件夹（不要放私钥）。使用菜单 **4**：首次建源在首次问询中输入 `y`/`yes`/`是`（仅序号 1，不能带上一份目录）；后续发版输入 `n`/`no`/`否` 并提供已验证的同通道上一份已签目录与对应**公钥**文件；直接回车安全默认为否，无法识别的输入会重新询问。再输入通道、版本、递增序号、最终文件完整路径、版本说明与有效期，生成 `pending-*.json`。
3. 用菜单 **5 预览并确认签名**：工具重新读取最终文件并重算字节数/SHA-256，展示版本、通道、序号、有效期、版本化 HTTPS 链接、文件名、大小、SHA-256 和中英文说明；核对无误后输入 `SIGN`，再按隐藏提示输入口令。工具只写签名后的公开清单，签名后自动用公开文件独立复验。
4. 用菜单 **6 独立验签并检查到期**，把**已签公开清单与最终附件**交给发布负责人。发布时先发布版本附件并匿名核对，再发布/切换已签清单；更换任何附件后必须重新生成并重新签名，不能覆盖同一序号的旧清单。
5. 发布或续签后，把新序号、有效期、清单 SHA-256、公钥指纹与核对结果记录到发布记录中。**不要发送私钥或口令，也不要把加密私钥文件放进发布物。**

## 菜单与命令对照

| 菜单 | 子命令 | 作用 |
|---|---|---|
| 1 | `keygen --key-file ... --trust-out ... [--key-id ...] [--environment production]` | 生成加密 Ed25519 私钥与软件专用公钥库（口令隐藏输入，拒绝覆盖和危险位置） |
| 2 | `export-public --key-file ... --trust-out ...` | 从密钥文件公开元数据导出单钥公钥库与指纹（不需口令，不读取私钥明文） |
| 3 | `backup --key-file ... --trust-file ... --out-dir ...` | 复制加密私钥和公钥库到离线备份目录，不覆盖同名文件 |
| 4 | `prepare --out ... --channel ... --version ... --sequence ... --installer ... --portable ... --notes-zh ... --notes-en ... (--initial | --previous ... --trust-file ...)` | 显式首次（仅序号 1）或验证同通道上份目录后生成待签清单；菜单首次问询接受 y/yes/是 或 n/no/否（回车=否，无法识别重问）；核对精确官方文件名/形态/平台/URL；拒绝覆盖、同/低序号、重复/缺形态与同一文件 |
| 5 | `sign --draft ... --key-file ... --trust-file ... --out ...` | 重算哈希→显示摘要→输入 SIGN 确认→口令解密私钥签名→仅用公开信任复验→拒绝覆盖 |
| 6 | `verify --catalog ... --trust-file ... [--warn-days 30]` | 独立验签、结构校验、到期预警；过期返回非 0 |
| 7 | `renew --previous ... --trust-file ... --out ... --installer ... --portable ... [--expires-days 180]` | 同版本续签：序号+1，重读最终文件并核对与旧目录字节完全一致，生成新有效期草稿 |
| 8 | `merge-trust --trust ... --key-file ... --out ...`；`rotation-plan` | 生成旧+新公钥过渡信任库并打印换钥计划；同 key_id 不同公钥拒绝 |
| 9 | `keycheck --key-file ... --trust-file ...` | 隐藏口令解密并核对私钥对应的公钥在信任库中，用于备份/恢复演练 |

`prepare` 的最终文件必须位于待签清单所在目录树内；清单只记录相对文件名，不记录本机绝对路径。`--notes-zh @路径`/`--notes-en @路径` 可从 UTF-8 文件读取说明。`--environment test` 只用于隔离测试，不能写入生产信任。

发版序号规则：`--initial` 只用于显式首次建源，必须 `sequence=1` 且不能同时给 `--previous`；后续发版必须 `--previous <同通道已签目录>` 加 `--trust-file <验证它的公钥库>`，工具验证签名、结构、通道与序号严格递增，不能省略上份文件后把同序号改内容当正常发版。`renew` 同样必须验证上份已签目录。

资产规则：安装版必须是 `ArrayReader-<版本>-win-x64-setup.exe`（`exe-installer`），便携版必须是 `ArrayReader-<版本>-win-x64.zip`（`zip-portable`）；两者都必须是 Windows/x64，且恰各一份。GitHub 官方资产 URL 必须精确为 `https://github.com/hachimi-auv/ArrayReader/releases/download/host-v<版本>/<真实附件名>`；非 GitHub 的自定义 HTTPS 源仍要求无凭据、无查询/片段、路径含版本且末段等于真实附件名。EXE/ZIP 填反、后缀错、标签/仓库错误、重复或缺少形态、同一文件重复指定都会在待签生成、预览/签名前复检中拒绝；独立发布预检也会再次核对。

私钥/备份位置检测：工具会拒绝工程根目录、目标自身及所有祖先含 `.git`（目录或文件式 worktree）的 Git 工作树、独立上传克隆、环境变量声明的同步根（含 `OneDriveCommercial`/`OneDriveConsumer` 等）以及 OneDrive 企业/个人等常见同步文件夹名。检测是尽力而为，仍需维护者人工确认目标确实是离线、未同步的位置；测试只使用临时目录和模拟路径。

## 上线预检（只读）

正式模式在正式启用“支持正式在线更新”的声明前、获准打包时运行：

~~~powershell
python -B ..\01_通用上位机\源码\tools\software_update_preflight.py --mode formal --trust-file <已批准软件生产公钥> --sources-file <已批准官方源配置> --catalog <已签stable.json> --expected-version <版本> --target-version <目标旧客户端版本> --target-protocol 1.0 --target-os-version 10.0.22631 --candidate-dir <候选目录> --installer <setup.exe> --portable <zip> --json-out preflight.json
~~~

`--trust-file`/`--sources-file` 是**已批准值基线**，不能替代候选目录里的资源。正式模式必须从候选自身 `_internal/resources/software/trust/software_production_trust.json` 与 `_internal/resources/software/sources.json` 读取，缺文件直接失败。预检独立检查：候选资源存在、schema/environment=production/purpose=software、公钥非空且为 32 字节 Ed25519 公钥、不是仓库已知测试公钥、候选公钥指纹集合/key-id 映射与批准基线一致；候选目标通道存在、URL 为 HTTPS、`launched=true` 且 URL 与批准基线一致；外部批准信任也须非空且同用途/环境。目录使用**候选实际公钥**验签，不能退回外部公钥；目录必须为 production、目标通道、目标版本且未过期、恰有安装版一份与便携版一份，文件名/格式/OS/架构/版本命名和精确官方 GitHub repo/tag/附件 URL 都要通过；最终安装包和 ZIP 必须分别匹配对应形态资产的文件名、字节数、SHA-256，两个最终路径不能是同一文件。候选还需有 `ArrayReader.exe`、匹配版本的 `_internal/resources/build_info.json` 且不含 `install_form.json`。

预检同时运行**声明目标适用性**检查：以项目声明的 Windows x64/协议 1.0/Windows 10.0.22631 为默认基线，可用 `--target-version`（或兼容的 `--current-version`）、`--target-protocol`、`--target-os-version` 为每次发版明确目标旧客户端版本与最低系统约定。安装版与便携版分别调用正式客户端的 `evaluate` 与资产兼容判定：目标客户端必须确实收到清单中的指定版本和对应形态附件；官方首发清单版本等于旧客户端版本时，`up_to_date` 是正确结果，但仍核对两形态资产的协议/最低系统适用性。只提高目标协议或系统门槛不会硬编码到未来版本：维护者显式提高时，报告 `target_requirement_change`，列出项目基线旧客户端是否变成 `no_platform_asset`/不适用及需要手动升级的影响。

`material_ready` 只说明**材料核对**（候选资源、批准基线、签名、资产与最终文件哈希一致）；`target_applicability_ready` 只说明**声明目标客户端能收到指定版本且资产适用**；`formal_online_ready`/`local_ready` 要求两者都通过，`online_live_verified` 仍始终为 false。真实官方 URL 可匿名读取、线上目录/附件与已批准文件一致必须另行实测并单独报告，预检不联网。正式模式任何一项缺失返回非 0 并输出带稳定错误码的 `errors`/`error_codes`（含 `material_errors`/`target_errors` 分组）；`--mode development` 允许当前空配置运行并返回 0，但仍如实报告未就绪且不宣称上线。当前源码资源缺少生产公钥、官方 Stable 未上线、没有正式签名目录/发布物，所以现在运行正式预检会如实报告未就绪。

## 密钥保管、续签、换钥与丢钥

详细步骤见 [密钥管理.md](密钥管理.md)；英文版见 [key-management.en.md](key-management.en.md)。核心要求：私钥只以口令加密的 PKCS#8 PEM 存在主存储与离线备份；拒绝明文私钥导出；口令至少 12 个字符、仅隐藏输入；不把私钥、口令、令牌放进仓库/同步目录/安装包/日志/测试证据/聊天；每次签名前重读最终文件，签名后只用公开文件复验。

## 边界

- 本工具不联网、不上传、不创建 GitHub Release、不编辑远端，也不修改客户端代码或生产信任；正式密钥生成、托管和发布由维护者按上线阶段另行执行。
- Windows 入口和工具逻辑已在本机隔离运行测试；没有生成真实生产密钥，没有在真实官网/发布环境验证，也没有在本轮实际安装/打包。
- 任何发布前都必须先完成应用打包、候选校验、安装版/便携版真实测试与发布复核；本工具只覆盖离线清单与公钥流程。
