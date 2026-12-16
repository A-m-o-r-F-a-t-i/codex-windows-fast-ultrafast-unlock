# 更新记录（Changelog）

> 本仓库不使用 GitHub Releases 发行版形式，每次更新均记录于本文件中。

- **2026-12-16**
  - **AI 一键安装提示词与 `SKILL.md` 补全**：在 `README.md` 最前方新增极简的一句话 AI 安装提示词；在 `SKILL.md` 补齐永久目录安装与动态 `<SKILL_DIR>` 路径规则、环境与配置前置检查、`--store-root` / `--skip-catalog` 参数说明、非 GPT 与合并 `http_headers` 配置指引、零 Token `model/list` 校验说明，以及 CC Switch / SQLite 最近模型缓存排查项。
  - **核心解锁与可选增强解耦（默认纯洁，按需开启）**：`patch_codex_store.py` 默认仅执行 Fast / Ultrafast 核心解锁、非 GPT 模型兼容与无登录态稳定性修复；将屏蔽 `Ultra` 确认弹窗（`--bypass-ultra-confirm`）、解锁 `Persistent mode`（`--unlock-persistent`）、上游 `/v1/models` 模型同步（`--sync-upstream-models`）、强制关闭 `instant_interrupt`（`--no-instant-interrupt`）、容量错误自动重试与退避调优（`--capacity-retry`）改为显式可选参数（支持 `--all-tweaks` 一键全开），并自动持久化至 `.store-sync.json` 与桌面快捷方式 `--launch` 参数中。
  - **代码去重与重建加固**：清理 `patch_app_js` 中冗余的 webview 补丁重复代码；修复重建副本时因 WindowsApps 硬链接只读 ACL 触发 `PermissionError` 的问题（`safe_remove_patched_dir(..., ignore_locked=True)` 原地覆盖 + `link_or_copy_file` 硬链接复用）。
  - **文档结构整理**：精简 `README.md` 开头描述，将更新记录拆分为独立 [CHANGELOG.md](./CHANGELOG.md)，并在 `SKILL.md` 增加执行完成后的可选拓展功能询问流程。
- **2026-12-13**
  - 新增 `webview_doc_control_toggle` 修复：无登录态 API Key 模式下读取有效配置 `B81s.uV` 作为回退，使 Settings -> Computer Use 中的 Office 文档控制开关准确反映 `config.toml` 状态。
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
