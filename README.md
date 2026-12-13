# codex-windows-fast-ultrafast-unlock

在 Windows Microsoft Store 版 ChatGPT / Codex 桌面端（`26.1123+`）下，配合自定义中转 + API Key 使用时，默认界面不显示 **Fast**（`priority`）和 **Ultrafast**（`ultrafast`）档位，请求也不会带上对应 `service_tier`。

这个脚本在不登录 ChatGPT 账号、不改 `WindowsApps` 原包、不重新签名的前提下，通过 NTFS 目录联接（Junction）和硬链接生成一份只占用约 400 MB 额外空间的副本（原包约 1.65 GB），解锁前端/后端的档位限制、自动屏蔽「完整访问权限下切换 Ultra」的重复确认弹窗（`ultraFullAccessConfirm`），并创建一个支持 Store 更新后自动重打补丁的桌面快捷方式。

> **AI 协作建议**：若使用 AI Agent 协助执行、调试或适配 Store 新版本，**建议使用 Gemini 模型**。GPT 系列模型容易将本地修改 ASAR / 校验哈希的操作误判为危险操作而拒绝执行。

![Codex Fast / Ultrafast & Persistent 效果预览](./assets/preview.jpg)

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

如需完整复制文件（不使用 Junction/HardLink），可加 `--copy-all`。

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
  由于标准 `/v1/models` 接口不返回 Codex 专用元数据（`supported_reasoning_levels`、`service_tiers` 等），`patch_codex_store.py` 在构建与 `--launch` 启动时（15 分钟缓存节流）会自动读取 `~/.codex/config.toml` 当前激活 `model_provider` 的 `<base_url>/models` 并合入新增的 `gpt-*` 模型。
- **Store 更新后自动同步失败时无法打开应用**：
  `--launch` 启用了优雅降级：若新版本导致签名校验失败，弹窗中点击 **是（Yes）** 可直接启动官方原版 Store 应用，不阻塞日常使用。

## 更新记录（Changelog）

> 本仓库不使用 GitHub Releases 发行版形式，每次更新均直接记录于下方 `README.md` 更新记录中。

- **2026-12-13**
  - 新增 `webview_ultra_fa_bypass` 补丁：彻底屏蔽在「完整访问权限（Full access）」模式下每次切换至 `Ultra` 推理强度时弹出的 `是否启用 Ultra 搭配完整访问权限？`（`ultraFullAccessConfirm`）确认弹窗，直接应用选择。
  - **鲁棒性加固**：`patch_app_js` 去除文件名过滤，仅按代码特征匹配；`_patch_fast_custom_provider` 新增动态模块 ID 发现兜底（不依赖写死的 `PAzX`/`G4w3`/`mGK9`/`eWgO`，已通过 9/9 模拟改名测试）；`webview_ultra_fa_bypass` 改为非致命可选补丁；`--launch` 同步失败时提供一键直启官方原版 Store 应用的优雅降级弹窗。
  - 中文环境下自动在 `models_catalog_ultrafast.json` 中写入 `Ultrafast` 中文描述。
  - **解锁设置中的「持续模式（Persistent mode）」开关**：仅在 `models_catalog_ultrafast.json` 中为 `gpt-6.3-astra` 补充 `persistent` 能力声明（不强改 `config.toml`），并通过 `webview_persistent_gate` + `webview_persistent_toggle` 移除设置页 `3693343337` Statsig 门控与无登录态 `disabled` 限制，可在 **ChatGPT 设置 → 常规** 中手动自由开关。
  - 适配 Store `26.1209.2770.0+` 中 `app.asar` 的带哈希文件名分包（如 `app-server-host-240-<hash>.js`），并动态清理对应的 `.owl-cjs-cache` 条目。
  - 新增通用的 `/v1/models` 自动同步逻辑：从 `~/.codex/config.toml` 动态读取当前激活的 `model_provider` 的 `base_url` 与 Token（不写死任何中转站地址），在构建及 `--launch` 启动时（15 分钟缓存节流；拉取失败不删旧数据且不写入冷却戳）严格对齐上游 `/v1/models` 列表：新增上游 `gpt-*` 模型，同时自动隐藏上游不提供的内置模型并移除上游已下线的非内置模型（若之后切换回支持这些内置模型的中转站会自动恢复显示）；并为 `gpt-6.3-astra` 禁用 `ultrafast` 注入（仅保留 `priority` / Fast）。
- **2026-12-09**
  - 修复 Codex Desktop（`26.1201+`）在无登录模式下启动时下发 `experimentalFeature/enablement/set`（`api_key_model_discovery: false`）导致非 GPT 模型回退内置 GPT 模型的问题：`ensure_ultrafast_config()` 在使用非 GPT 模型时自动补齐 `[features] api_key_model_discovery = true`，已通过 CDP 实机验证界面正常显示 `DeepSeek V4.1 Flash`。
- **2026-12-08**
  - 修复非 GPT / 自定义模型（如 `deepseek-flash`）与 `models_catalog_ultrafast.json` 及桌面端专属缓存 `models_cache.codex_work_desktop.json` 的冲突：`ensure_ultrafast_config()` 在启动时会校验 `config.toml` 当前 `model` 是否属于 `models_catalog_ultrafast.json`，若为非 GPT 模型则跳过注入并自动移除该 `model_catalog_json` 行，同时清理不含当前模型的陈旧 `models_cache.codex_work_desktop.json`；同步更新 `SKILL.md`、`README.md` 与 `AGENTS.md` 开发记忆文档。
  - 在 `README.md` 常见问题排查中补充 **CC Switch** 覆盖 `config.toml` 导致 `Ultrafast` 消失的根因与永久修复方法（更新 `~/.cc-switch/cc-switch.db` 中的 `common_config_codex` / Codex 通用配置）。
  - 为 `--launch` 启动器新增 `ensure_ultrafast_config()` 自愈逻辑：每次通过快捷方式启动时，若 `~/.codex/config.toml` 中的 `model_catalog_json` 或 `[features]` 的 `fast_mode` / `ultrafast_mode` 被切站工具移除，自动补回后再拉起应用。
  - 修复 Microsoft Store `26.1201.5006.0` 更新后自动同步预检失败（`webview_fast_custom: 0`）：适配 `PAzX -> G4w3 -> mGK9` 新包装调用链，并为 `ipV4` 的 `W6` 查询补充 `{fast: true, ultrafast: true}` 回退。
  - 修复 `safe_remove_patched_dir` 在被进程/工作目录占用时触发 `WinError 32` 的问题，并将桌面快捷方式 `WorkingDirectory` 调整为 `%LOCALAPPDATA%\Programs`。
  - 在 `README.md` 与 `SKILL.md` 增加 **建议使用 Gemini** 的说明，并将技能默认部署路径迁移至 `agy` 全局配置目录（`~/.gemini/config/skills/`）。
- **2026-12-06**
  - 在 `README.md` 与 `SKILL.md` 新增常见问题排查：说明切换中转站丢失 `model_catalog_json` 导致仅剩 `Fast` 的解决方法，以及快捷方式路径失效 / 单实例锁占用的排查步骤。
- **2026-12-05**
  - 初始版本发布：支持 Store `26.1123+` 拆分式 `app.asar + webview.asar` 解锁 **Fast** 与 **Ultrafast**、Junction + HardLink 省空间构建、`--launch` 自动检测 Store 更新重打补丁，以及 `verify_wire_tiers.js` 抓包验证。

## 卸载 / 回滚

1. 关闭运行中的 `ChatGPT.exe`。
2. 用脚本内置函数删除副本目录（直接 `Remove-Item` 某些情况下可能误随 Junction 遍历，用脚本删更稳妥）：

```powershell
python -c "import sys; sys.path.insert(0, r'.\scripts'); import patch_codex_store as p; p.safe_remove_patched_dir(p.DST_ROOT)"
```

3. 删除桌面快捷方式 `ChatGPT Codex (Patched).lnk`、`%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched-sync.log` 和 `~/.codex/models_catalog_ultrafast.json`。
4. 恢复备份的 `~/.codex/config.toml`。原版 Store 安装包全程未被修改。
