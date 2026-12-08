# 结果、交付与恢复

每次操作使用唯一 task_id 和新的绝对 result-file；调用前确认该文件不存在，避免读取旧回执。持续观察本次原生进程，退出后同时取得退出码和结果 JSON，不把 stdout/stderr 混成同一结果。SDK 输出可能混有日志，优先读取 result-file。

## 辅助核验

```text
python "<技能绝对目录>/scripts/native_cli.py" result --file "<本次结果绝对路径>" --command "subtitle apply" --task-id <16hex> --exit-code <本次进程退出码>
python "<技能绝对目录>/scripts/native_cli.py" result --file "<本次结果绝对路径>" --command export --task-id <16hex> --exit-code <本次进程退出码> --expected-output "<用户要求的输出绝对路径>"
```

one_click_pack --list 的核验额外传 --query；正常一键成片不传。命令写为规范名，不用别名。辅助工具只读回执，不执行、重试、删除或上传业务。它的退出码不是原生退出码；摘要不包含目录原文，选择配方时仍从原回执的 items 读取真实 ID。

结果文件缺失或无法读取时，可用 --stdout-file 指定本次 stdout 备份。只接受完整单个 JSON，不从混合 SDK 日志中截取猜测的成功对象。没有可信回包就保留原 task_id，终态按未知处理；不能仅看同名视频存在。辅助工具不暴露原始 SDK 输出。

本机正式导出由客户端在明确权益拒绝时打开相应窗口。Agent 不再开第二个窗口；关闭或完成购买均不能当作导出成功，含未知核销的任务先查询原任务诊断。

用户指定开拍导出时，只交付本次原生 `export` 成功回执核验过的视频。客户端要求登录时按诊断处理，用户取消登录或导出失败时停止交付；不改用其他编码器或复制已有视频来完成同一请求。

## 状态与交付

| 摘要 state | 后续行为 |
| --- | --- |
| query_completed | 查询完成，从原回执读取真实目录。查询可能没有 task_id，但必须匹配 command 和本次全新回执路径。 |
| validated | 仅 dry-run，不能宣称成片、草稿修改或结算成功。 |
| draft_saved | 一键成片/字幕应用成功，记录 draft_id 和最新 draft_revision；需要视频时再导出。 |
| export_completed | 原生退出码和回包成功、任务匹配、artifact_confirmed 为 true、核销状态明确，且目标存在并非空；交付真实本地路径。 |
| login_required | 使用发起任务的客户端打开登录窗口。导出时须同时有本次登录入口和允许登录后继续的诊断。 |
| blocked | GUI/任务占用或权益不足；处理真实原因，不强关窗口或绕过权益。 |
| failed | 明确失败，保留错误及任务；不自动重提。 |
| unknown 或核验错误 | 证据不足、冲突、超时、交付失败或核销未知，保留原任务并停止自动处理。 |

辅助工具对视频仅核验存在和非空，media_validation: existence_only 不代表完整解码或视觉验收。有可用媒体检查能力时，再核对视频流、时长或预览；不额外编造工具或重复生成。

无 Python 时按同样规则判断：原生退出码 0 且 ok === true；成功写入须有匹配 task_id、completed、真实 draft_id 和 64 位 draft_revision。subtitle apply 和 subtitle create 还须 draft_saved === true；one_click_pack 当前成功回包没有 draft_saved，不人为要求该字段。导出还需核对 artifact_confirmed、明确 quota_status、用户要求的路径及真实文件。

## 错误与未知状态

按实际调用说明失败步骤，例如 `one_click_pack --list` 失败属于查询模板。业务回执中的 `client_trust.ok=false` 表示客户端在执行该步骤前拒绝了调用。核验摘要保留原始 `error=INTERNAL`，并将已识别的具体验签原因放在 `reason`。此时直接向用户反馈；通用的 `diagnostic.next_action=inspect_task` 不要求在回复前排查。

- task_status: unknown、quota_status: unknown/pending、source_changed、artifact_validation_failed、result_delivery_ok: false 或退出码不一致均不按完整成功处理。
- TIMEOUT、INTERNAL、进程被杀、缺少回包或 JSON 不可信，可能已经改草稿、消费或导出；不以失败退出码证明可以重做。失败回包中的 quota_status: settled 同样需要保留。
- 导出在 `quota` 阶段明确返回 `CLOUD_FAILED` 和 `reason: guest_identity_unavailable` 时，客户端在本次试用查询、核销之前已停止。保留已生成的草稿和原导出回执，无需打开登录窗口。此错误无法判断剩余次数；模板列表成功也不能证明设备身份服务可用。
- 早期失败和列表查询可能没有 task_id；可以据明确错误处理，但成功修改/导出不能省略任务核对。回包若带有不同 task_id，立即停止。
- 原生 NOT_LOGGED_IN 只能使用已声明的本次登录 URL；DRAFT_BUSY/TASK_BUSY 停止并等待释放；INVALID_ARGS/INVALID_INPUT 依真实参数或输入修正。只有已确认业务未受理且原目标仍有效时才继续，未知终态不换 ID 自动重做。
- `diagnose --task-id` 只读当前缓存位置的任务证据，不是通用 resume，也不扫描草稿。诊断未找到不证明任务未执行；缓存可能迁移、清理或写入失败。保留原任务并说明缺少的证据。

### 登录和权益受阻时怎样反馈

收到失败回执后，先在对话中告诉用户哪一步停了，再执行已允许的登录恢复。正常交互导出可能已由客户端打开窗口；仍要反馈原任务结果。仅有窗口参数不能证明窗口已显示或用户已经处理。
- `NOT_LOGGED_IN` 说明该步骤没有可用登录态，需要到这台电脑的开拍客户端登录或确认当前账号。仅按原回执允许的路径恢复。
- 换模板返回 `NOT_LOGGED_IN` 且诊断原因为 `template_trial_exhausted` 时，告诉用户这次所选模板没有可用游客试用，需要在同一客户端登录。此时尚未生成新草稿或核销。登录后重新检查当前账号，实际导出须以新导出回执为准。查询服务失败时应报告查询失败，不能推断试用耗尽。
- `VIP_REQUIRED` 说明导出需要会员权益；只在有可信等级依据时说 SVIP 或 MAX。`INSUFFICIENT_BEANS` 说明本次所需的美豆不足。两个错误共用退出码 3，按 JSON 的 `error` 区分。本次回执有 `login_required=true`，或旧版权益回执给出固定登录动作时，先告知用户本次导出需要登录，再说明权益拒绝和核销状态。沿用原任务号，不把上一次成片成功当作当前登录的依据。
- 如果还有 `quota_status=pending/unknown` 或 `task_status=unknown`，同时报告已返回的业务错误和仍待核对的事项，保留 task_id，不能断言未扣次或重跑。已确认结算时说明已结算。错误与回执不匹配或缺失时，只报告可核实的事实。

## 临时文件与隐私

任务证据保留到结果可确认。只清理本轮自己创建、且无需恢复的临时文件，不删除用户媒体或客户端内部工作区。不回显 token、凭据或 SDK 原始日志；对话只展示完成目标需要的业务结果。

## 按任务快速诊断

草稿保存成功时，用成功回执的 `name` 告诉用户在草稿箱里找哪一份；此前已确认草稿且后续导出失败时，保留并展示该名称。旧回执缺少名称时，仅使用已核对同一 ID 的名称。

草稿生成或导出失败时，第一条回复就说明哪一步失败、已确认的原因和原任务 ID。优先用原生命令的错误码、`diagnostic.reason`、`phase` 和 SDK 错误码；`ending_tail_composition_failed` 表示模板自带的片尾合成失败。包装生成失败时，按 `pack_failure_stage` 区分准备、创建任务、轮询、解析配方、下载或应用模板，并保留 `pack_error_code`。旧回执只有总阶段时说明具体原因待查。草稿已保存而导出失败时，说明草稿仍可用。保留结果文件及发生时间，避免让用户重复生成或再次扣次。

报告已知失败后，如需查明仍未知的阶段或结果，用下面的 `diagnose` 查询原任务，并把原任务 ID、客户端版本、失败阶段、错误码和本次结果文件位置提供给用户。`task_snapshot.diagnostic.process_id` 对应原进程；查询命令自身的 PID 属于另一次运行。默认会话日志在客户端缓存目录的 `Temp/Log/kpf_debug_年月日_时分秒_PID.txt`；单文件日志模式使用 `kpf_debug.txt`。仅需用户提供故障时段对应日志或错误附近的片段，分享前去除账号信息、访问令牌与本地素材路径。

```text
<已验证的原生客户端> --cli diagnose --task-id <原16位任务ID> --non-interactive --result-file <新的绝对JSON路径>
<已验证的原生客户端> --cli skills status --non-interactive --result-file <新的绝对JSON路径>
<已验证的原生客户端> --cli skills repair --non-interactive --result-file <新的绝对JSON路径>
```

`diagnose` 不初始化账号、网络或媒体 SDK，GUI 占用期间也可执行。结果的 `task_snapshot.diagnostic` 包含失败阶段、分类、数字 SDK 错误、结算事实和下一步动作。`request_record_present` 或残留进度只能证明存在执行证据；`lock_file_present` 不保证进程仍活着；`artifact_revalidated: false` 表示没有重新验证视频或草稿。不能将诊断查询的 `ok: true` 当成原任务成功。

| diagnostic.next_action | Agent 后续行为 |
| --- | --- |
| login_same_client | 仅当 retry_after_recovery 为 true，打开已验证同一客户端的固定登录 URL；一次成功后沿用原任务 ID 继续，仍失败停止。 |
| wait_for_release | 等待 GUI/任务释放；不强杀，不删除锁或改用新 ID 绕过。 |
| check_inputs | 检查真实输入、草稿版本和输出路径。应用包、技能/Agent 配置目录及凭据目录均禁止写入；说明路径冲突，按用户确认的视频输出目录继续。 |
| resolve_entitlement | 引导用户在客户端处理真实权益，不代购、不绕过。 |
| inspect_task | 保留原 ID 和回执；查询诊断，说明缺失证据和是否已结算。render 分类保留 SDK 数字错误码、硬编降级事实和失败时工作区可用字节；不得自动切换编码器、修改草稿或重复消费。 |
| none | 继续核对该命令原有的业务成功协议，不能跳过产物检查。 |

`automatic_retry` 始终为 false。`retry_after_recovery` 只描述登录前的明确拒绝，不授权循环重试或处理未知终态。遇到未声明的动作停止，不执行回包中任意命令。向研发反馈仅需客户端版本、task_id、diagnostic 和必要的退出码；完整路径、字幕、客户视频、token 和原始 SDK 日志不自动上传或放入对话。

技能修复尊重 `enabled`，不会覆盖自定义内容；`skills disable` 关闭后续自动注册并移除当前 App 管理且未修改的副本，`skills enable` 显式重新启用。只在用户请求技能注册修复或启停时操作，不能为了执行媒体业务擅自撤销用户停用。

收到 `input_file_missing`、`unsupported_media` 或 `no_usable_captions` 时，按[原视频工作流](workflows.md#原视频只加动态字幕)处理输入问题。

## 生成诊断包

用户要求把草稿或导出失败的材料发给研发时，从刚才的失败回执取得原任务 ID。对已验证的本机客户端，检查 `capabilities` 中 `diagnose.input_schema.properties.bundle` 是否存在，再运行：

```text
--cli diagnose --task-id <原任务ID> --bundle --receipt "<原失败回执的绝对路径>" --non-interactive --result-file "<新的诊断结果绝对路径>"
```

- 原回执丢失时省略 `--receipt`，客户端仍会查找本地任务记录。旧客户端未声明 `bundle` 时，使用普通 `diagnose` 返回任务快照，并说明该版本只能提供摘要。
- 核对退出码、原任务 ID 和 `bundle.path` 指向的文件，给用户可点击的本地 ZIP 链接，由用户查看并自行添加为对话附件。根据 `bundle.files` 说明实际材料；`log_status=not_matched` 表示本次没有关联到会话日志。没有证据时告知具体缺项，保留原任务，不重新执行。
- 默认只打包按字段筛选的 JSON，包括任务快照、可用的回执摘要和错误线索。旧版缺少任务标记时，用户可指定对应的开拍会话日志绝对路径给 `--session-log`；`user_selected` 表示来自用户选择。仅在用户明确同意附上可能含本地路径、业务内容的日志原文后，才加 `--include-session-log`。原文最多保留最后 4 MiB。不要自动上传。
