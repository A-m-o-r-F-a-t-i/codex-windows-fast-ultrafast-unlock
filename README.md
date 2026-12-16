# codex-windows-fast-ultrafast-unlock

解锁 Windows 版 ChatGPT / Codex 桌面端（Store `26.1123+`）在 **API 中转站** 模式下的 **Fast**（`priority`）与 **Ultrafast**（`ultrafast`）加速档位前端显示与后端功能。

## 快速开始：发给 AI 一句话安装

将下面这句话发给支持终端与文件操作的 AI Agent（推荐选用 **Gemini** 模型）即可：

```text
请帮我安装并使用这个 Skill：https://github.com/A-m-o-r-F-a-t-i/codex-windows-fast-ultrafast-unlock
```

## 核心特点

- **不改原包、零账号**：不改动 `WindowsApps` 原版安装包，无需登录 ChatGPT 账号或重新签名。
- **省空间独立副本**：通过 NTFS Junction + 硬链接构建副本，仅占约 424 MB 额外空间（原包约 1.65 GB）。
- **Store 更新自动重打补丁**：桌面快捷方式启动时自动检测 Store 更新并重打补丁。
- **基础兼容与可选增强**：默认额外包含非 GPT 模型兼容及无账号 Office 开关回显修复；其余体验增强默认关闭，可通过下方参数按需开启。

> **AI 协作建议**：若使用 AI Agent 协助执行、调试或适配 Store 新版本，**建议使用 Gemini 模型**。GPT 系列模型容易将本地修改 ASAR / 校验哈希的操作误判为危险操作而拒绝执行。

![Codex Fast / Ultrafast & Persistent 效果预览（目前官方尚未支持 6.3 Astra Ultrafast 速度，图片仅演示当前项目的解锁能力）](./assets/preview.jpg)

*Codex Fast / Ultrafast & Persistent 效果预览（目前官方尚未支持 6.3 Astra Ultrafast 速度，图片仅演示当前项目的解锁能力）*

## 环境要求

- Windows 10 / 11，已安装 Microsoft Store 版 `OpenAI.Codex`（`26.1123+`）
- Python 3.11+
- Node.js（仅运行抓包验证脚本时需要）

## 使用方法

### 1. 预检（不写入文件）

```powershell
python .\scripts\patch_codex_store.py --dry-run
```

如果 Microsoft Store 刚推了大版本更新导致预检失败，说明 `webview.asar` 或 `app.asar` 里的模块名变了，先确认补丁点再执行。

### 2. 生成补丁副本与快捷方式

```powershell
python .\scripts\patch_codex_store.py
```

默认输出到 `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched`，并在桌面创建 `ChatGPT Codex (Patched).lnk`。之后通过该快捷方式启动即可；如果 Store 更新了原版应用，启动器会自动重打补丁再拉起应用。

默认不带额外参数时**仅执行核心 Fast / Ultrafast 解锁与无登录态基础修复**。如需附加个人向/中转站增强，可按需传入以下可选参数（所选参数会自动写入 `.store-sync.json` 与桌面快捷方式，Store 自动更新时也会保持一致）：

| 参数 | 作用说明 |
| :--- | :--- |
| `--bypass-ultra-confirm` | 屏蔽「完整访问权限（Full access）」下切 `Ultra` 时的确认弹窗 |
| `--unlock-persistent` | 解锁设置页 `Persistent mode` 开关及 `gpt-6.3-astra` 特性配置 |
| `--sync-upstream-models` | 同步当前 `model_provider` 的 `/v1/models` 上游模型列表到目录 |
| `--no-instant-interrupt` | 强制关闭 `instant_interrupt`（即时打断） |
| `--capacity-retry` | 开启容量错误自动重试与退避间隔（`[5,15,30,60,120,300]`） |
| `--all-tweaks` | 一键开启以上全部可选增强 |
| `--copy-all` | 不使用 Junction/HardLink，改为完整复制文件 |

### 3. 修改 `~/.codex/config.toml`

先备份原有配置，再确认包含以下字段（按实际使用的 `model_provider` 名称修改）：

```toml
model_catalog_json = "C:\\Users\\<你的用户名>\\.codex\\models_catalog_ultrafast.json"

[model_providers.<active_provider>]
requires_openai_auth = false
http_headers = { "x-openai-actor-authorization" = "codex-unlock" }

[features]
fast_mode = true
ultrafast_mode = true
```

### 4. 验证请求载荷

```powershell
node .\scripts\verify_wire_tiers.js
```

脚本会起一个本地转发代理，依次用 `priority` 和 `ultrafast` 调用 `codex.exe exec`，打印实际发出的 `service_tier` 以及上游返回的 `service_tier`。

## 常见问题排查

- **切换中转站或使用 CC Switch 后，界面只剩 `Fast` 没有 `Ultrafast`**：
  部分切站工具（特别是 **CC Switch**）或手动修改 `~/.codex/config.toml` 时会重写顶部字段并删掉 `model_catalog_json`。缺少该字段时 `codex.exe` 会回退内置 `models.json`（仅声明了 `priority` / Fast）。
  - **CC Switch 根因与彻底修复**：CC Switch 在 `~/.cc-switch/cc-switch.db` 的 `settings` 表中维护了 `common_config_codex`（Codex 通用配置），每次切换供应商都会将其合并覆盖到 `~/.codex/config.toml`。只需在 CC Switch 的 **Codex 通用配置**（或退出 CC Switch 后更新数据库中的 `common_config_codex`）中加入 `model_catalog_json = "C:\\Users\\<你的用户名>\\.codex\\models_catalog_ultrafast.json"` 以及 `[features]` 下的 `fast_mode = true`、`ultrafast_mode = true`，之后切换供应商即可永久保留。
  - **临时恢复**：确认 `~/.codex/config.toml` 顶部保留 `model_catalog_json` 且 `[features]` 中有 `ultrafast_mode = true`（通过本仓库桌面快捷方式启动也会自动自愈补回），从系统托盘**完全退出** `ChatGPT.exe` 后重新双击桌面快捷方式启动即可。
- **切换到非 GPT / 自定义模型（如 `deepseek-flash`）后，启动仍显示或使用 GPT 模型**：
  有两层原因：
  1. `models_catalog_ultrafast.json` 仅包含内置的 14 个 GPT 模型，若 `config.toml` 仍指向该目录，`codex.exe` 会忽略中转站模型列表；
  2. Codex Desktop（`26.1201+`）在无 ChatGPT 登录态下启动时，会通过 `experimentalFeature/enablement/set` 向 `codex.exe` 下发 `api_key_model_discovery: false`，导致 `codex.exe` 禁用 API Key `/v1/models` 模型发现并回退内置 GPT 模型。
  - **解决**：`patch_codex_store.py --launch` 的 `ensure_ultrafast_config()` 已自动处理——当检测到 `config.toml` 的 `model` 不在 `models_catalog_ultrafast.json` 中时，会跳过/移除 `model_catalog_json`、在 `[features]` 下自动补齐 `api_key_model_discovery = true`（优先级高于桌面端运行时下发），并清理不含当前模型的陈旧 `models_cache.codex_work_desktop.json`；切回 GPT 模型时自动恢复 `model_catalog_json`。
- **双击桌面快捷方式后后台有进程但无窗口**：
  - 若移动过本技能目录，快捷方式仍指向旧路径会导致 `pythonw.exe` 静默退出；重新运行 `python .\scripts\patch_codex_store.py` 刷新快捷方式即可。
  - 若此前在非交互/沙箱终端内拉起过 `ChatGPT.exe` 测试且未关闭，旧进程会占用 Electron 单实例锁；执行 `taskkill /F /IM ChatGPT.exe` 清理后重新从桌面启动即可。
- **中转站新增模型（如 `gpt-6.3-astra`）未显示**：
  由于标准 `/v1/models` 接口不返回 Codex 专用元数据（`supported_reasoning_levels`、`service_tiers` 等），可在构建时传入 `--sync-upstream-models`（或 `--all-tweaks`）：`patch_codex_store.py` 在构建与 `--launch` 启动时（15 分钟缓存节流）会自动读取 `~/.codex/config.toml` 当前激活 `model_provider` 的 `<base_url>/models` 并合入新增的 `gpt-*` 模型。
- **Store 更新后自动同步失败时无法打开应用**：
  `--launch` 启用了优雅降级：若新版本导致签名校验失败，弹窗中点击 **是（Yes）** 可直接启动官方原版 Store 应用，不阻塞日常使用。

## 更新记录（Changelog）

详见 [CHANGELOG.md](./CHANGELOG.md)（本仓库不使用 GitHub Releases 发行版形式，所有版本变更均记录于该文件中）。

## 卸载 / 回滚

1. 关闭运行中的 `ChatGPT.exe`。
2. 用脚本内置函数删除副本目录（直接 `Remove-Item` 某些情况下可能误随 Junction 遍历，用脚本删更稳妥）：

```powershell
python -c "import sys; sys.path.insert(0, r'.\scripts'); import patch_codex_store as p; p.safe_remove_patched_dir(p.DST_ROOT)"
```

3. 删除桌面快捷方式 `ChatGPT Codex (Patched).lnk`、`%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched-sync.log` 和 `~/.codex/models_catalog_ultrafast.json`。
4. 恢复备份的 `~/.codex/config.toml`。原版 Store 安装包全程未被修改。
