# 开拍桌面版 · WorkBuddy 内测安装

适用 Apple Silicon Mac、WorkBuddy 桌面版及安装在 /Applications/开拍.app 的开拍 Mac App Store 客户端（1.1.90 起，已测 #1766）。

1. 解压后双击「安装并复制连接配置.command」。已有 `kaipai-desktop` 自定义连接配置时，只同步两个技能，完成后直接使用第 3 步。已有变化的旧技能备份在「资源库 → Application Support → Kaipai → WorkBuddy → backups」中。
2. 首次配置时，安装器也会部署运行程序并复制连接配置。在 WorkBuddy 打开「专家·技能·连接器 → 连接器 → 自定义连接器」，新增本地 MCP 服务，粘贴并启用。如果版本显示的是全部服务的 JSON 编辑框，仅将剪贴板中的 `kaipai-desktop` 项加入现有 `mcpServers`，保留其他服务。按 WorkBuddy 提示确认连接，保持默认权限。
3. 新建对话，选择一个有权访问的 MP4 或 MOV，说「用开拍把这个视频一键成片并导出 MP4」或「用开拍给这个视频加动态字幕并导出 MP4」。登录和付费仍由开拍处理。导出位置以开拍本次回执为准。

通过其他方式连接过开拍、仅需同步技能时，也可以在解压目录运行 `./kaipai-workbuddy --update-workbuddy-skills`。这会保留当前运行程序、连接配置和剪贴板。已停用的连接可以在 WorkBuddy 中重新启用。

卸载时可在 WorkBuddy 中移除连接器，按需移除上述 WorkBuddy 子目录中的专用运行程序。两个技能也可以在 WorkBuddy 的已安装技能中管理。

此离线候选包用于内部验收。面向用户下载的官网发行件需要使用开拍发布身份签名、公证，并在干净 Mac 上验证首次安装和升级。
