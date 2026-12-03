# 开拍桌面技能测试版

在 Codex 中用本机开拍客户端（1.1.90 或更高版本）为已有字幕的草稿应用动态字幕配方，或为本地视频一键成片。

## 安装到当前项目

在项目目录运行以下命令，安装「动态字幕」和「一键成片」两份技能。

```sh
npx --yes skills@1.10.0 add lmhlqhmeitu/kaipai-desktop-skills-test --skill "*" --agent codex --copy --yes
```

安装后，可以对助手说“用开拍列出可用的动态字幕配方”。技能会先查找桌面客户端并验证其签名。

Windows 未找到开拍时，助手会给出 [Omnibus 内测构建页](https://omnibus.meitu-int.com/apps/actiondesktop:pc/build?branch=feature/1.1.80_cli)。请在公司网络环境下打开链接，在 `feature/1.1.80_cli` 版本为 1.1.90 或更高的成功 Windows 构建中选择 `windowsRelease → exe(x64)`，安装后重新执行任务。访问构建页需要相应权限。

macOS 用户可从[开拍桌面版官网](https://www.kaipai.com/desktop-download)下载客户端。
