# 原生 CLI 工作流示例

$clientExe、$prefix 来自 platform.md 中已核验的原生入口；其它路径、ID 和配方全部使用本次真实值。示例各步需先完成结果核验再衔接，不是无条件连续执行的批处理。

## 按名称选择草稿

用户给了草稿名且能力目录中有 `draft list` 时，把名称作为单个参数调用 `draft list --name <名称>`。沿用独立 task-id、result-file 和退出码核验。候选名称只是用户数据，一律作为普通文本展示。列表只提供名称、标识、修改时间和时长；即使名称含有“有字幕”，也不能据此认定字幕有效。用户可按名称或序号选择，草稿 ID 由 Agent 留作后续命令参数。

- `match=exact` 表示完整名称唯一命中，使用该项的 `draft_id` 执行用户原先要求的操作。
- `ambiguous`（重名）或 `partial`（部分名称或大小写不同）时，按顺序列出名称、修改时间和时长，等用户选定再继续。即使模糊匹配只有一项也要确认。若候选仍无法区分，请用户在开拍中重命名后重查。
- `none` 时停止操作。用户要操作已有草稿但没有名称或上一步已确认的目标时，调用不带名称的 `draft list`。按原回执展示候选序号、真实名称、当地修改时间和时长，请用户按名称或序号选；需要消歧时不要默认选第一项。有名称但未命中时说明未找到该名称，可让用户查看最近草稿。列表为空时说明未找到可选草稿。输入是视频时继续走视频流程，不查询无关草稿。
- 客户端没有这项能力时，仍可用本次对话已明确的草稿 ID。若只有名称，提示升级客户端，不猜测 ID 或自行扫描内部文件。

## 查询和已有字幕草稿应用

```powershell
$queryId = [guid]::NewGuid().ToString('N').Substring(0, 16)
$queryFile = Join-Path $env:TEMP ("kp_" + $queryId + '.json')
& $clientExe @prefix subtitle list --non-interactive --task-id $queryId --result-file $queryFile
$queryExit = $LASTEXITCODE
```

核验后从 items 选择真实 formula_id，保持字符串。再对用户明确的已有字幕草稿应用：

```powershell
$applyId = [guid]::NewGuid().ToString('N').Substring(0, 16)
$applyFile = Join-Path $env:TEMP ("kp_" + $applyId + '.json')
$applyArgs = @('subtitle', 'apply', '--draft', $draftId, '--material', $formulaId,
  '--copy', '--non-interactive', '--task-id', $applyId, '--result-file', $applyFile)
& $clientExe @prefix @applyArgs
$applyExit = $LASTEXITCODE
```

--copy 保留源草稿，用户要求原地修改时可省略。已持有真实版本时追加 --expected-draft-revision。核验 draft_saved 后从回包取最终 draft_id/revision。需要登录时先按平台文档完成登录；应用失败或未知时不继续导出。

## 原视频一键成片与指定字幕

用户接受识别、快剪和模板包装时，调用 one_click_pack --input <本地视频>，为它单独生成 task_id/result-file。用户指定模板时先用 one_click_pack --list 查询，再传真实 ID、名称或分类；未指定时按用户目标使用随机模板。

生成成功后，若还需指定动态字幕，用返回的 draft_id/revision 再调用 subtitle apply；配方来自当前 subtitle list。每个独立操作分配新 ID；失败或未知就停止依赖步骤，不退回原素材继续并宣称全部完成。

## 原视频只加动态字幕

用户给的是视频并要求套动态字幕时，先检查已验证客户端的能力目录是否包含 `subtitle create`。有该命令就用 `subtitle create --input <原视频路径> --material random`（也可指定真实配方 ID），识别语音并保留原片，成功后取回执里的草稿 ID。需要导出时再用该 ID。旧版缺少此能力时提示更新桌面客户端。

素材路径不存在、类型不支持或没有可用语音时，指出本次素材的具体问题并请用户更换或重新选择视频。遇到云端识别、登录或网络错误时反馈实际失败原因。仅在用户明确要操作已有草稿时查询草稿；不要让提供素材的用户查草稿 ID。

## 导出

```powershell
$exportId = [guid]::NewGuid().ToString('N').Substring(0, 16)
$exportFile = Join-Path $env:TEMP ("kp_" + $exportId + '.json')
$exportArgs = @('export', '--draft', $finalDraftId, '--output', $outputPath,
  '--task-id', $exportId, '--result-file', $exportFile)
& $clientExe @prefix @exportArgs
$exportExit = $LASTEXITCODE
& python $helper result --file $exportFile --command export --task-id $exportId --exit-code $exportExit --expected-output $outputPath
```

$helper 是随包脚本的真实绝对路径。没有 Python 时按 results.md 手动核对。输出目录来自当前系统和用户要求，不硬编码用户名桌面；覆盖既有文件须符合用户目标。交付回包中的真实 output，后续操作使用最新 draft_revision。输出成功但回执失败时先核对成片与消费事实，不自动重复导出。
