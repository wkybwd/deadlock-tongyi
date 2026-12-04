# 通译｜Deadlock 聊天双向翻译

让英文、俄语、日语、韩语等外语聊天直接显示中文，也能把你输入的中文翻译成英文发出去。

## 功能

- **多语自动译成中文**：队友和对手的英、俄、日、韩、希、泰语消息会自动在聊天框和英雄头像下方的气泡中显示中文，支持双语或只显示译文。
- **Deadlock 暗黑暖金气泡与字体**：内置「墨曜暖金 / 炭影魂绿 / 暖纸融合」3 套气泡风格与 13–16px 字号，可在网页工作台实时预览并热同步进游戏。
- **用中文回复**：输入中文后连按两下空格，输入框会变成中英对照内容，确认后按回车发送。
- **网页配置工作台 + 游戏内快捷控制**：在浏览器 [本机设置页](http://localhost:8791/settings) 统一配置 API Key、服务商（DeepSeek / 本地 Ollama / 自定义 OpenAI 兼容端点）与气泡样式；游戏内按 `Tab` 唤出鼠标点击聊天框右侧的「通译」按钮即可快捷开关、重译或回看最近译文。

## 下载

从 [GitHub Releases](https://github.com/wkybwd/deadlock-tongyi/releases/latest) 下载最新版 `tongyi-players.zip`。这是 Windows 玩家安装包，包含翻译桥和游戏内 mod，**无需安装 Python**。

`v0.3.0` 全新升级：
- 重构头顶气泡与中文字体样式（Deadlock 暗黑暖金默认风格 + 3 套主题/字号可选），修复气泡失败态配色被覆盖的问题；
- 重构浏览器设置页（`http://localhost:8791/settings`）为完整离线配置工作台，新增自定义 OpenAI 兼容端点与常用服务商预设、气泡实时预览和多语试翻沙盒；
- 游戏内控制面板瘦身为极简对局应急卡，鼠标点击聊天框右侧「通译」按钮即可打开，配置改动经心跳自动同步进游戏（亦支持 `/ty off`、`/ty on` 快捷静音/恢复）；
- 新增日语、韩语、泰语接收翻译支持，并修复纯非拉丁外语偶发未送模型和无法重译的问题。

**已有用户更新：**退出游戏，使用新版 ZIP 中的 `tongyi_launch` 启动器文件，并在 DMM 移除旧版通译、导入新版 VPK；翻译桥和模组必须一起更新。保留个人配置，已有 API Key 无需重填。若更换启动器目录，重新运行 `START_HERE.bat` 并粘贴 Steam 启动选项。源码构建与一键打包见 [launcher.md](docs/launcher.md) 和 [mod-build.md](docs/mod-build.md)。

**推荐使用默认的 DeepSeek API。** 使用前需到 [DeepSeek 开放平台](https://platform.deepseek.com/)充值购买 API 调用额度，并创建自己的 **API Key（Token）**；也可在设置页切换本地 Ollama 或任意 OpenAI 兼容端点（如通义千问、硅基流动、OpenRouter 等）。安装包不包含 Key；API 调用[按用量计费](https://api-docs.deepseek.com/quick_start/pricing/)。

## 安装

1. 将 ZIP 解压到普通文件夹，避免放在 `Program Files`。
2. 双击 `tongyi_launch\START_HERE.bat`。脚本会把 Steam 启动选项复制到剪贴板；在 Steam 中打开「库 → Deadlock → 属性 → 启动选项」，按 `Ctrl+V` 粘贴。
3. 安装 [Deadlock Mod Manager（DMM）](https://deadlockmods.app/)。在 **My Mods → 添加本地 mod** 中选择解压后的 `mod\tongyi-pak01_dir.vpk` 文件，再到「我的模组」里启用通译。
4. 在 DMM 点击 **Launch Modded** 启动游戏，再在浏览器打开 [本机设置页](http://localhost:8791/settings)，配置 API Key（或切换本地 Ollama / 自定义端点）、气泡样式与翻译参数并保存。设置页只在游戏运行、翻译桥启动后可访问。

游戏大版本更新后，请使用适配新版的通译 VPK，并通过 DMM 重新应用加载配置。如果出现 `TargetHeroImage` 或 `TypingIndicatorChatMessage` 的 FATAL ERROR，说明仍加载了旧聊天布局；卸载旧版后还需检查 `addons` 中是否残留重复包，详见 [mod 排查说明](docs/mod-usage.md#排查)。

## 使用

- 进入游戏后，收到的外语聊天（英/俄/日/韩等）会自动显示中文译文。翻译桥会随游戏启动和退出。
- 在聊天框输入中文，**连按两下空格**触发翻译，确认输入框中的内容后按回车发送。
- **游戏内快捷控制**：按回车打开聊天框（需要鼠标时按 `Tab`），**鼠标点击通译按钮**可打开极简对局应急卡，即时开关收发翻译、重译最近一条或回看最近译文；也可直接输入 `/ty off` / `/ty on` 快速暂停或恢复翻译。
- **完整设置与样式调整**：浏览器打开 [http://localhost:8791/settings](http://localhost:8791/settings)，保存后约 15 秒内自动同步进游戏（或点击「通译」应急卡中的「刷新」立即生效）。
