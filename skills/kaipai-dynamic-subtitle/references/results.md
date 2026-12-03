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

无 Python 时按同样规则判断：原生退出码 0 且 ok === true；成功写入须有匹配 task_id、completed、真实 draft_id 和 64 位 draft_revision。subtitle apply 还须 draft_saved === true；one_click_pack 当前成功回包没有 draft_saved，不人为要求该字段。导出还需核对 artifact_confirmed、明确 quota_status、用户要求的路径及真实文件。

## 错误与未知状态

- task_status: unknown、quota_status: unknown/pending、source_changed、artifact_validation_failed、result_delivery_ok: false 或退出码不一致均不按完整成功处理。
- TIMEOUT、INTERNAL、进程被杀、缺少回包或 JSON 不可信，可能已经改草稿、消费或导出；不以失败退出码证明可以重做。失败回包中的 quota_status: settled 同样需要保留。
- 导出在 `quota` 阶段明确返回 `CLOUD_FAILED` 和 `reason: guest_identity_unavailable` 时，客户端在本次试用查询、核销之前已停止。保留已生成的草稿和原导出回执，无需打开登录窗口。此错误无法判断剩余次数；模板列表成功也不能证明设备身份服务可用。
- 早期失败和列表查询可能没有 task_id；可以据明确错误处理，但成功修改/导出不能省略任务核对。回包若带有不同 task_id，立即停止。
- 原生 NOT_LOGGED_IN 只能使用已声明的本次登录 URL；DRAFT_BUSY/TASK_BUSY 停止并等待释放；INVALID_ARGS/INVALID_INPUT 依真实参数或输入修正。只有已确认业务未受理且原目标仍有效时才继续，未知终态不换 ID 自动重做。
- `diagnose --task-id` 只读当前缓存位置的任务证据，不是通用 resume，也不扫描草稿。诊断未找到不证明任务未执行；缓存可能迁移、清理或写入失败。保留原任务并说明缺少的证据。

## 临时文件与隐私

任务证据保留到结果可确认。只清理本轮自己创建、且无需恢复的临时文件，不删除用户媒体或客户端内部工作区。不回显 token、凭据或 SDK 原始日志；对话只展示完成目标需要的业务结果。

## 按任务快速诊断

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
