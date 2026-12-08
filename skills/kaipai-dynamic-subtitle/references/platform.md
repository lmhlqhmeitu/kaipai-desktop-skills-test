# 客户端定位与版本兼容

## 环境与准备

客户端必须实际包含原生 CLI；Agent 能在同一台电脑读取素材、执行程序、写输出和显示登录窗口。客户端来源不限渠道。WSL、远程 SSH 或云端技能目录不能直接视为 Windows/macOS 本机环境。

辅助工具需要 Python 3.8+，仅用标准库；它不是开拍 CLI 的运行依赖。没有 Python 时，Windows 和 macOS 官网包可走下方手动验证，macOS 商店包停止，不自动安装 Python、Node、npm 或云端 CLI。

### Windows 会话回收

业务命令在前台执行并等待退出。若宿主在本轮上下文中提供了 `KAIPAI_AGENT_LEASE`，先验证原生 `capabilities.agent_turn_lease` 为 `true`，缺少该能力时提示需要更新客户端。只把本轮的值传给每次开拍业务调用的子进程，不把它写入用户或机器环境。收到 `CANCELLED` 后结束本次流程，保留已有回执。

需要启用此功能时，在稳定的本机技能目录执行 `python -I scripts/agent_lifecycle.py codex --config` 或 `python -I scripts/agent_lifecycle.py workbuddy --config`，把生成的事件处理器合并进宿主已有配置。Codex 本机使用 `$CODEX_HOME/hooks.json`（默认 `~/.codex/hooks.json`），按宿主提示审核处理器；WorkBuddy 桌面使用 `~/.workbuddy/settings.json` 的 `hooks`。每个宿主只登记一份。两项技能共享同一脚本，安装技能本身不会注册宿主事件。移动技能目录或更换 Python 后需更新处理器的绝对路径。

开始一轮时处理器生成本轮标记；结束一轮或会话时撤销对应标记，业务客户端在安全退出点取消。宿主未加载处理器、未传入本轮标记或未发出结束事件时，只能依靠前台调用正常结束和原有命令超时。

Codex 本机的归档、结束运行时和仅切换聊天标签有不同的事件语义。切换标签时会话可以继续运行。WorkBuddy 的事件若只带会话 ID，结束通知按该会话清理，无法进一步区分同一会话中重叠的轮次。

在技能真实安装目录执行，不依赖源码仓库或当前工作目录：

```text
python "<技能绝对目录>/scripts/native_cli.py" locate
python "<技能绝对目录>/scripts/native_cli.py" locate --client "<原生客户端绝对路径>"
```

`--client` 接受 Kaipai.exe、其安装目录、macOS 的 .app 或包内原生程序。环境变量 KAIPAI_NATIVE_CLIENT 也可提供显式路径；它不是访问凭据。显式路径不兼容时不回退其它客户端。

随 App 自动注册的技能在 `references/installed-client.json` 中记录原生客户端绝对路径。辅助工具优先使用显式 `--client`，其次是 `KAIPAI_NATIVE_CLIENT`，再使用有效的安装路径提示；每种入口都仍需原生二进制和能力握手。App 已移走时提示失效，回到正常发现；没有 Python 时可读取该文件获得候选路径，再按下方直接验证。

自动定位仅检查随客户端携带的技能相邻安装位置、Windows 既有卸载注册信息、macOS 标准应用目录以及 PATH 的原生程序，不递归扫描磁盘。Windows 读取 PE 文件版本资源，macOS 读取开拍 App 的 `Contents/Info.plist` 中的 `CFBundleShortVersionString`。可识别的旧版本在启动前排除。符合最低版本仍须验签和握手。多个兼容候选需用户明确选择；自动发现没有候选时，在对话中给出下载地址，由用户自行点击：Windows 使用[Omnibus 内测构建页](https://omnibus.meitu-int.com/apps/actiondesktop:pc/build?branch=release/1.1.90)，macOS 使用[开拍桌面版下载页](https://www.kaipai.com/desktop)，提示安装后重新定位。若已安装在自定义目录，也可提供客户端绝对路径。发现候选但验证失败时，按返回原因处理。所有候选共用超时预算，macOS 默认 45 秒，Windows 默认 15 秒。最多可指定 60 秒。

只有退出码 0 且返回 ok: true 才定位成功。保存 entry.command 和 entry.args，后续用独立参数数组调用；官网包的 login_entry 为同一程序的登录入口，商店包返回 null。不要把返回 JSON 拼成 shell 命令字符串。脚本不执行媒体业务，官网包握手使用临时 --result-file，商店包握手使用宿主捕获的 stdout，结束后清理。

```powershell
$prepared = & python $helper locate --client $clientPath | ConvertFrom-Json
# 确认 $LASTEXITCODE 为 0 且 $prepared.ok 为 true 后再继续。
$clientExe = $prepared.entry.command
$prefix = @($prepared.entry.args)
& $clientExe @prefix subtitle apply --help
```

KAIPAI_NATIVE_CLIENT、$clientPath、$helper 均指当前环境真实绝对路径，不使用示例占位值实际调用。入口失效、客户端升级或环境改变后重新握手。

## Mac App Store 客户端

WorkBuddy 已连接开拍本地连接器时，可按本技能的「WorkBuddy 的 macOS 商店版」一节执行本地视频生成与导出。连接器在宿主批准的工具执行环境中独立做启动检查、整包验签和本次原生握手。连接器本身也返回拒绝时停止。

两项技能共用同一套启动检查。定位器先验证发布者，再读取当前 macOS 进程的沙盒策略。策略禁止子进程重新初始化商店沙盒时返回 `app_store_sandbox_reinit_denied`；查询不可用时返回 `app_store_launch_context_unknown`。两者都带有 `client_started: false`，没有提交任务，也没有可用于业务的入口。向用户报告当前宿主无法启动商店 CLI，然后结束。不要改用裸命令、其他启动器或电脑操控，不要更改宿主的安全设置。即使宿主有命令审批，批准执行与能够初始化第二个沙盒也是两个条件。切换执行环境后须重新定位；业务命令只能在通过握手的执行环境中运行。

当定位结果的 `client_identity.channel` 为 `mac_app_store`，使用本次已验证的商店客户端。必须有原生发布者验证、桌面端导出计费及业务命令，两项内嵌技能能力均应为 false，命令目录中没有四项技能维护命令。两层验签均须成功。原生握手的 `runtime_integrity.client_trust` 须含 `ok: true`、`publisher_verified: true` 和 `channel: mac_app_store`，外层 `publisher_verified` 也须为 true。签名通过但握手未满足时停止。商店版无需内嵌 skill 清单。

商店握手用 `--cli capabilities --json --task-id <本次任务号>`，Agent 用管道捕获 stdout，再将收到的字节写入新文件。直接将客户端 stdout 重定向到普通文件可能混入 SDK 日志。仅接受完整的单个 JSON、匹配的任务号和实际客户端退出码。业务输入、输出和结果文件使用开拍沙盒可访问的目录，例如已授权的影片目录。若回执路径不可写，按本次错误处理；不要重复提交可能已经开始的任务。需要登录或购买时，由用户在商店客户端完成。

## 无 Python 的直接验证

macOS 商店包必须使用上述带启动检查的定位工具，工具不可用时停止。其余 macOS 候选先读取 App 的 `Contents/Info.plist`，确认 `CFBundleIdentifier` 为 `com.meitu.action`，将 `CFBundleShortVersionString` 按三个数值分段与兼容契约的最低版本比较。低于要求时向用户说明两个版本并停止，无需启动客户端。其余候选先按下方发布者验证核验整个安装包。只有成功才使用已验证的原生绝对路径，运行 Kaipai.exe --cli capabilities --result-file <新的结果绝对路径>；PowerShell 使用 & 调用。macOS 官网版对应应用包内 Contents/MacOS/Kaipai --cli capabilities --result-file <新的结果绝对路径>。SDK 在启动或退出阶段可能污染 stdout，能力判断应读取本次结果文件，不截取混合日志中的 JSON。

同时核对退出码 0、单个 JSON 对象的 ok: true、command: capabilities、cli_name: kaipai，以及 [compatibility.json](compatibility.json) 中的最低版本、两个 Schema 版本、对应渠道的全部必需命令及各自 draft_write_mode；命令还须具备 input_schema。无法可靠确认时停止，不执行真实编辑。

原生程序需要 --cli；自带 kaipai.cmd/macOS 包装器已经添加 --cli，不能再次追加。优先使用原生程序。包装器须确认与已验证程序属于同一安装，不仅凭同名和 PATH 位置执行。

## 兼容规则与发行

- 版本、Schema 与命令契约集中在 compatibility.json，基线为 1.1.90 / Schema 1，并要求原生安全能力。后续正式客户端须继续通过能力握手；可新增命令，必需命令及写入模式不能缺失或改变。
- 不自动接受预发布版本或未知 Schema，不从云端 npm 包版本、分支名或同名 EXE 推断兼容。技能不自动升级或降级客户端。
- npm meitu-kaipai-cli 的 auth、contracts、会话、上传和字幕参数不适用于此原生 CLI。本技能不读取 ~/.kaipai 云端凭据，也不调用其 ensure-cli.mjs。
- App 内嵌发行 `kaipai-one-click-pack` 和 `kaipai-dynamic-subtitle` 两个独立技能，每份完整携带 SKILL.md、scripts/ 和 references/；它们在打包时复用本目录的工具和参考文件，不依赖相邻技能或源码仓库。Windows 与 macOS 官网包自动注册到当前用户的官方技能目录；DMG 拖拽后首次正常启动补注册。App Store 不自动注册，详见项目 `docs/kaipai-cli.md`；发行技能在脱离仓库时不要求读取该项目文档。
- 定位脚本包含 Windows/macOS 分支；已有 Windows/Codex 原生媒体处理记录。macOS、其它宿主和真实发行包仍须端到端验收，不能把脚本测试表述为四端实机验收。

## 发布者验证

正式发布技能仅执行可信发布者签名的客户端。`native_cli.py locate` 在 capabilities 握手之前验证：macOS 使用系统 `/usr/bin/codesign` 校验完整 App 签名、`com.meitu.action` 和固定 Team ID `PK4EEXA626`；Windows 使用系统 Authenticode 校验和 `references/client-trust.json` 中固定的证书 SHA-256 白名单。路径绑定、PE/Mach-O 文件头、版本和协议握手均不能替代发布者验证。

Windows 指纹在构建时由 CI 注入；空白策略返回 `publisher_policy_unconfigured`，签名失败返回 `publisher_verification_failed`，超时返回 `publisher_verification_timeout`，均不执行候选。不能从待检查的客户端自述复制发布者指纹来“修复”策略。

没有 Python 时先按同样的系统签名规则核验候选：macOS 验证整个 App 的签名及指定 Team ID，Windows 确认 Authenticode `Status: Valid` 且签名证书完整 SHA-256 在随包白名单中；仅签名有效不够。工具不可用或身份无法确认时停止，不能直接运行 capabilities 试探。

本地自编译验证与正式发行分开。只有用户明确授权该开发构建并提供/确认完整 SHA-256 时，开发者才可显式传 `locate --client <绝对路径> --development-client-sha256 <完整摘要>`。返回 `publisher_verified: false`，不能宣称正式签名通过。Agent 不得为消除签名错误自行计算摘要并启用此参数，正式发布门禁不接受此模式。

## Codex 沙盒验签

macOS 的 Codex 沙盒有时无法访问信任服务，完好的 App 和签名损坏的 App 都可能返回 `publisher_verification_failed`。定位失败且含 `verification_context: codex_seatbelt` 时，候选尚未执行。没有 Python、但宿主明确为 macOS Codex 沙盒时，也可用所选安装包的绝对路径从第 1 步开始。这些操作仅适用于官网包。商店包仍须在实际执行环境中通过上面的启动检查，验签成功不能代替检查。

1. 用 Codex 的单次命令审批申请**只读系统验签**。将下面的校验器和完整要求作为固定参数，最后一个参数传本次 `candidate_bundle` 的绝对路径。核对它与所选安装路径一致，路径作为单独参数处理。审批范围仅此条命令，不申请持久前缀或 Python、shell 的通用权限。

   ```text
   /usr/bin/codesign --verify --deep --strict --all-architectures '-R=anchor apple generic and identifier "com.meitu.action" and certificate leaf[subject.OU] = "PK4EEXA626" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists' '<本次候选.app绝对路径>'
   ```

2. 宿主拒绝、无法申请、超时或验签返回非零时停止。只有确认本次系统命令退出码为 0，才使用**同一包**的 `Contents/MacOS/Kaipai --cli capabilities --task-id <本次16位十六进制ID> --result-file <新的工作区绝对路径>`。用同一对话的单次命令审批执行原生调用，使客户端自己的发布者检查也能访问信任服务。在沙盒内用本技能的 `native_cli.py result --command capabilities --file <本次回执> --task-id <本次16位十六进制ID> --exit-code <实际退出码>` 核对握手。没有 Python 时逐项核对兼容契约和 `runtime_integrity.publisher_verified: true`。握手失败就停止。
3. 握手成功后，由 Codex 按用户原请求对该原生程序发起查询、编辑和导出，需审批时仅请求本次具体命令。回执核对在沙盒内完成。若候选变化或升级，重新定位验签。被拒绝、回执缺失或任务状态未知时遵循原任务恢复规则，不自动重复导出。整个流程在 Codex 对话内完成。

对商店候选，第 1 步先用系统 `/usr/bin/codesign -d --entitlements :- <候选.app>` 读取签名权限，要求 `com.apple.security.app-sandbox` 为布尔 true。随后用相同的 `--verify --deep --strict --all-architectures` 参数验证整包，将官网专用 requirement 换为以下商店 requirement。只对该次校验成功的同一包按上方商店规则握手，逐项核对任务号与原生自验；可信系统环境中也可用 `native_cli.py result --command capabilities --client <同一包绝对路径>` 配合本次回执、任务号和退出码复核。受限环境中验证器不可用时，保留失败状态。

```text
anchor apple generic and identifier "com.meitu.action" and entitlement["com.apple.security.app-sandbox"] exists and (certificate leaf[field.1.2.840.113635.100.6.1.9] exists or (certificate leaf[subject.OU] = "PK4EEXA626" and (certificate leaf[field.1.2.840.113635.100.6.1.7] exists or certificate leaf[field.1.2.840.113635.100.6.1.4] exists)))
```

## 登录

Windows 与 macOS 官网版均由原生客户端使用桌面权益服务。允许游客试用时可直接导出；同一设备的 Agent 和编辑页共用游客额度。免费、限免、会员和美豆依本次服务端权益判断，不能写死三次。已结算的同一包装结果按原订单确认，新包装结果重新核验。预演不消费。

已按交互模式发起的正式导出由客户端自行开窗，不重复启动。非交互业务回包为 NOT_LOGGED_IN 且 login_scheme_url 为真实 kaipai://account/login?from=cli 时，使用准备结果中的同一个原生客户端，不交给系统 URL 关联或云端 auth 命令：

```powershell
$login = Start-Process -FilePath $prepared.login_entry.command -ArgumentList @($prepared.login_entry.args) -Wait -PassThru
```

Agent 用固定登录、会员或美豆参数单独启动的开拍会在弹窗结束后退出。登录成功返回 0、取消返回 2。购买窗口按 SDK 的交易成功关窗流程或由用户关闭，正在进行的会员复核结束后再释放草稿锁。购买窗口的退出码不能证明充值到账或导出成功，后续按原任务的权益回执决定能否继续。请求转发给已经打开的开拍时，或用户再次正常启动并接管了窗口时，保留用户的主窗口与草稿。macOS 使用同一应用包内的原生程序传登录 URL。

只有明确未开始业务的登录失败可在登录后继续；任何 task_status/quota_status 未知都先按结果文档保留证据，不当作普通登录失败重提。CLI 复用开拍桌面客户端的登录态。需要切换账号时，由用户在桌面客户端操作。Agent 不读取、索取或回显账号凭据。

## 原生强制保护与自动恢复

辅助脚本的系统签名检查仅是候选执行前的第一层检查。正式业务、安装和技能维护入口还会由原生代码独立校验固定发布者；官网包的技能资源清单 SHA-256 编译进已签名二进制，不能通过同时重写用户目录中的脚本、摘要或信任 JSON 改变。官网包握手必须返回 `runtime_integrity.manifest_matches_binary: true`。商店包按商店专节检查。

官方两个技能名作为产品保留入口。官网客户端正常首启及业务执行前自动核对文件内容，异常副本整体移到各 Agent 配置目录的 `.kaipai-quarantine/<16位操作ID>` 后恢复官方内容，隔离目录在 `skills` 扫描根之外。不要执行其中脚本或要求用户手动复制来完成常规安装修复；同名自定义内容也会被保留到隔离区。用户主动停用仍被尊重。目录不可写、路径链接或隔离区达到安全上限时停止并保留证据，不能关闭保护继续执行。

开发 SHA 参数只允许定位器对明确开发产物进行只读握手，不会关闭原生业务入口的正式发布者检查；正式发行包不要求用户设置开发开关或提供摘要。
