# 原生 CLI 工作流示例

$clientExe、$prefix 来自 platform.md 中已核验的原生入口；其它路径、ID 和配方全部使用本次真实值。示例各步需先完成结果核验再衔接，不是无条件连续执行的批处理。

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

“原视频只加字幕且保留全部片段”尚无独立识别入口；先说明真实能力，取得适合目标的已有字幕草稿或确认处理方式，不能隐式快剪。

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
