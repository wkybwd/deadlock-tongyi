# 通译｜Deadlock 全球多语聊天双向翻译

支持**任意语言 ↔ 7 种目标语言**（简体中文 / 繁體中文 / 英文 / 日语 / 韩语 / 俄语 / 泰语）对称双向实时翻译：收到的任意语种聊天会自动译为你配置的目标语言，在聊天框输入任意语言按触发键也能就地转写为发送目标语言。

## 功能

- **全语种对称接收**：队友和对手发来的英、中、日、韩、俄、法、德、西、泰、阿等任意语种消息，会自动译为所选接收目标语言（默认简体中文，共支持 7 种目标语言；已是目标语种自动跳过不重复渲染），支持双语对照或仅显示译文。
- **全语种对称发送**：在聊天框输入任意语言后连按两下空格，输入框会就地转写为所选发送目标语言（默认英文，支持全部 7 种目标语言与双语对照/仅译文，`gg`/`wp` 等短词不误触），确认后按回车发送。
- **Deadlock 暗黑暖金气泡与字体**：内置「墨曜暖金 / 炭影魂绿 / 暖纸融合」3 套气泡风格与 13–16px 字号，可在网页工作台实时预览并热同步进游戏。
- **工业级浏览器工作台 · 游戏内零弹窗**：在浏览器 [本机设置页](http://localhost:8791/settings) 六大分类一站式配置 DeepSeek 云端（模型下拉）/ 本地 Ollama、收发目标语言、气泡样式、**术语词库浏览器**、**多语双向试翻沙盒**与 2.5 秒**实时状态诊断**，保存后约 15 秒内自动热同步进游戏；游戏内零弹窗、无额外按钮，仅留 8px 状态灯、单行状态提示，并支持聊天框输入 `/ty off` / `/ty on` 免鼠标快捷暂停或恢复。

## 下载

从 [GitHub Releases](https://github.com/wkybwd/deadlock-tongyi/releases/latest) 下载最新版 `tongyi-players.zip`。这是 Windows 玩家安装包，包含翻译桥和游戏内 mod，**无需安装 Python**。

`v0.4.1` 重要修复：
- **修复 2K / 4K / 720p 等非 1080p 分辨率下游戏内连不上翻译（红/灰灯）的问题**：升级图片尺寸通信通道为「`160×240` 实测自校准 + `16px` 大步长像素桶（`q16`）」与 32 槽并行传输，彻底免疫不同分辨率、窗口缩放与取整误差，并自动支持 `localhost` / `127.0.0.1` 回退。
- 请务必**同步更新**本版 `tongyi_launch` 启动器与 DMM 里的 `tongyi-pak01_dir.vpk`，并在首次安装或游戏更新后通过 DMM 的 **Launch Modded** 启动一次以生效模组加载。

`v0.4.0` 全新升级：
- **对称全球多语双向翻译**：接收端与发送端均支持任意源语言 → 7 种目标语言（简中 / 繁中 / 英文 / 日语 / 韩语 / 俄语 / 泰语）自由配置，内置同语种自动去重与 `gg`/`wp` 防误触保护；
- **工业级六分类浏览器工作台**（`http://localhost:8791/settings`）：模型与引擎（DeepSeek 模型下拉 / 本地 Ollama 免填 Key）、聊天与翻译、外观与气泡、**术语词库浏览器**、多语双向试翻与 2.5s 实时遥测诊断，右侧常驻游戏内 HUD 实时预览；
- **重构头顶气泡与游戏内零弹窗**：Deadlock 墨曜暖金等 3 套主题与 13–16px 字号热同步，彻底移除游戏内冗余弹窗与按钮（仅留 8px 状态灯与 `/ty off`、`/ty on` 免鼠标静音/恢复）；
- **同步最新 Deadlock 官方术语库**：从 Deadlock Build `27071638` 自动抽取最新术语表（4,295 条术语 / 305 条短语，总计 4,867 条词库，覆盖新版 Broadway / Greenwich / York 呼号与旧颜色呼号）。

**已有用户更新：**退出游戏，使用新版 ZIP 中的 `tongyi_launch` 启动器文件，并在 DMM 移除旧版通译、导入新版 VPK；翻译桥和模组必须一起更新。保留个人配置，已有 API Key 无需重填。若更换启动器目录，重新运行 `START_HERE.bat` 并粘贴 Steam 启动选项。源码构建与一键打包见 [launcher.md](docs/launcher.md) 和 [mod-build.md](docs/mod-build.md)。

**推荐使用默认的 DeepSeek API。** 使用前需到 [DeepSeek 开放平台](https://platform.deepseek.com/)充值购买 API 调用额度，并创建自己的 **API Key（Token）**；也可在设置页切换为离线隐私的本地 Ollama。安装包不包含 Key；API 调用[按用量计费](https://api-docs.deepseek.com/quick_start/pricing/)。

## 安装

1. 将 ZIP 解压到普通文件夹，避免放在 `Program Files`。
2. 双击 `tongyi_launch\START_HERE.bat`。脚本会把 Steam 启动选项复制到剪贴板；在 Steam 中打开「库 → Deadlock → 属性 → 启动选项」，按 `Ctrl+V` 粘贴。
3. 安装 [Deadlock Mod Manager（DMM）](https://deadlockmods.app/)。在 **My Mods → 添加本地 mod** 中选择解压后的 `mod\tongyi-pak01_dir.vpk` 文件，再到「我的模组」里启用通译。
4. 在 DMM 点击 **Launch Modded** 启动游戏，再在浏览器打开 [本机设置页](http://localhost:8791/settings)，配置 DeepSeek API Key（或切换本地 Ollama）、收发目标语言、气泡样式与翻译参数并保存。设置页只在游戏运行、翻译桥启动后可访问。

游戏大版本更新后，请使用适配新版的通译 VPK，并通过 DMM 重新应用加载配置。如果出现 `TargetHeroImage` 或 `TypingIndicatorChatMessage` 的 FATAL ERROR，说明仍加载了旧聊天布局；卸载旧版后还需检查 `addons` 中是否残留重复包，详见 [mod 排查说明](docs/mod-usage.md#排查)。

## 使用

- 进入游戏后，收到的任意语种聊天会自动译为所选接收目标语言（默认简体中文）。翻译桥会随游戏启动和退出。
- 在聊天框输入任意语言，**连按两下空格**即可就地转写为所选发送目标语言（默认英文），确认输入框中的内容后按回车发送。
- **完整设置与样式调整**：游戏运行期间在浏览器打开 [http://localhost:8791/settings](http://localhost:8791/settings)，修改保存后约 15 秒内自动热同步进游戏，无需重启游戏或重装 VPK。
- **对局内免鼠标快捷开关**：在聊天框直接输入 `/ty off` 暂停翻译，输入 `/ty on` 恢复翻译（不会发给队友）；输入 `/tongyi` 会在状态行提示设置页地址。
