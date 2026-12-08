# AGENTS.md — `codex-windows-fast-ultrafast-unlock` 开发规则与记忆

本文件用于记录维护和迭代 `codex-windows-fast-ultrafast-unlock` Skill 的硬性规则、架构演进记忆与历史踩坑结论，供后续所有 AI Agent（及协作者）在修改脚本或文档前直接遵循。

---

## 1. 仓库与部署信息

- **Skill 本地目录**：`~/.gemini/config/skills/codex-windows-fast-ultrafast-unlock`
  - 历史迁移轨迹：`~/.agents/skills/` -> `~/.codex/skills/` -> `~/.gemini/config/skills/`。
  - 若移动本目录，必须同步刷新桌面快捷方式 `ChatGPT Codex (Patched).lnk` 的参数路径。
- **远程仓库**：`https://github.com/A-m-o-r-F-a-t-i/codex-windows-fast-ultrafast-unlock`（`main` 分支）
- **核心文件**：
  - `SKILL.md`：Agent 执行手册与约束。
  - `README.md`：面向用户的使用说明、常见问题排查与变更记录。
  - `scripts/patch_codex_store.py`：自动探测 Store 包、生成 Junction+HardLink 副本、补丁 `webview.asar`/`app.asar`/`ChatGPT.exe`、`--launch` 自动同步与配置自愈。
  - `scripts/verify_wire_tiers.js`：本地转发代理抓包脚本，验证 `service_tier`（`priority` / `ultrafast`）出站载荷。

---

## 2. 开发与协作硬性规则（Rules）

1. **优先使用 Gemini 模型**：开发、调试、适配新版 Store 补丁或执行本 Skill 时，建议使用 **Gemini** 模型；GPT 系列模型常将本地 ASAR/EXE 哈希改写误判为危险操作并拒绝执行。
2. **零 ChatGPT 账号凭据**：严禁写入或保留任何真实 ChatGPT OAuth 凭据；`~/.codex/auth.json` 必须保持不存在（或仅含空对象 / 中转站 Key）。
3. **禁止修改官方 Store 安装包**：严禁改动或重签 `C:\Program Files\WindowsApps\OpenAI.Codex_*`（必须保持 `SignatureKind=Store`）。所有补丁仅写入独立副本 `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched`。
4. **安全清理 Junction，防止误删或占用**：
   - 副本目录含指向 `WindowsApps` 的 NTFS Directory Junction，清理时必须使用 `rmdir` 或 `patch_codex_store.py` 的 `safe_remove_patched_dir()`，禁止使用会跟随重解析点遍历的工具。
   - 桌面快捷方式 `WorkingDirectory` 必须设为 `%LOCALAPPDATA%\Programs`（副本上级目录），避免自动同步删改副本目录时触发 `WinError 32` 目录句柄占用。
5. **禁止残留隐藏桌面 GUI 实例（Electron 单实例锁）**：
   - 若 Agent 在沙箱/非交互终端桌面（如 `WinSta0\exebox-*`）启动 `ChatGPT.exe` 做 CDP/UI 验证，测试结束后**必须**立即执行 `taskkill /F /IM ChatGPT.exe`。
   - 残留的隐藏桌面进程会占用 Electron 单实例锁，导致用户在真实桌面双击快捷方式时只激活隐藏窗口而不弹窗。
6. **文档与发布规范**：
   - **不使用 GitHub Releases 发行版**；每次代码或功能更新均直接记录在 `README.md` 的「更新记录（Changelog）」中，并推送至 `main` 分支。
   - **诚实汇报验证结果**：验证 `service_tier` 时必须如实区分“客户端出站已携带 `priority`/`ultrafast`”与“中转站服务端响应覆写/降级为 `auto`/`default`”。
7. **改后必测**：
   - 每次修改 `scripts/patch_codex_store.py` 后，必须至少通过 `--dry-run` 校验；涉及配置或模型列表逻辑时，使用不消耗 Token 的 `codex.exe app-server`（`initialize` -> `initialized` -> `model/list`）实测确认。

---

## 3. 架构演进与踩坑记忆（Memory）

### 3.1 为什么放弃早期的 A1 / A2 方案
- **Store `26.1123+` 目录拆分**：微软商店版从 `26.1123` 起将前端从 `app.asar\webview\assets` 拆为独立 `resources\webview.asar`，主进程迁至 `.vite\build\app-server-host.js`。`ChatGPT.exe` 同时校验 `app.asar` 与 `webview.asar` 头部 SHA-256 及块级 `integrity`，并会加载 `.owl-cjs-cache` 字节码缓存。
- 早期开源项目 `patch-codex-apikey-unlock`（A1）与 `codex-windows-fast-patch-skill`（A2）均因查找 `webview\assets` 报错失效；且 A2 依赖 Windows SDK（`makeappx`/`signtool`）原地重签覆盖 MSIX，还在新版 `chrome` 插件缺少 `extension-host-config.json` 时中断。因此自研独立副本方案。

### 3.2 `26.1201.5006.0+` 补丁适配
- 新版 `webview.asar` 中 `PAzX` 不再直接调用 `mGK9.s`，而是增加中间包装模块 `G4w3.q`；同时 `ipV4` 内 `W6(g)` 在无 ChatGPT 账号时返回 `null`。
- `patch_codex_store.py` 需同时兼容旧版直调与新版 `PAzX -> G4w3 -> mGK9` 链路，并在 `ipV4` 与 `G4w3.q` 中为无账号自定义 provider 注入 `{fast: !0, ultrafast: !0}` 回退。若未来 Store 大版本升级导致 `--dry-run` 报 `webview_fast_custom: 0` 等计数归零，应先检查 `webview.asar` 中对应模块是否改名或新增包装层。

### 3.3 省空间链接与 `--launch` 自动同步
- 通过 **14 个 NTFS Directory Junction（0 字节）+ 26+ 个 NTFS HardLink（0 字节，不可硬链接文件自动回退复制）**，将副本额外占用从 ~1.65 GB 压至 ~424 MB（节省 ~74%），无需管理员权限。
- 桌面快捷方式通过 `pythonw.exe ... patch_codex_store.py --launch` 启动，通过注册表读取 Store `PackageFullName`（约 3 ms），仅在 Store 版本变化时执行 fail-closed 预检并在 ~4 秒内完成重建与自启动。

### 3.4 Fast / Ultrafast 与非 GPT 模型、CC Switch 的兼容机制（重要）
- **Ultrafast 解锁原理**：`codex.exe` 内置 `models.json` 仅声明 `priority`（Fast），必须通过 `~/.codex/config.toml` 顶部的 `model_catalog_json` 指向 `~/.codex/models_catalog_ultrafast.json` 才能在 UI 和出站请求中启用 `ultrafast`。
- **CC Switch 覆盖问题**：CC Switch 切换供应商时会用 `~/.cc-switch/cc-switch.db`（`settings` 表 `common_config_codex`）重写 `~/.codex/config.toml`，若通用配置中不含 `model_catalog_json` 与 `[features] fast_mode/ultrafast_mode`，会导致切站后 Ultrafast 消失。
- **非 GPT 模型冲突（2026-12-08 修复）**：
  - `models_catalog_ultrafast.json` 仅包含内置的 14 个 GPT 模型，不含 `deepseek-flash` 等非 GPT 模型。
  - 若 `config.toml` 配置了非 GPT 模型，同时 `ensure_ultrafast_config()` 又强行写入 `model_catalog_json = "...models_catalog_ultrafast.json"`，`codex.exe` 会忽略 `models_cache.json` 中的非 GPT 模型列表并回退到 GPT 模型。
  - **现行规则**：`ensure_ultrafast_config()` 通过 `_load_catalog_slugs()` 检查 `config.toml` 当前 `model` 是否存在于 `models_catalog_ultrafast.json` 中——仅当使用目录内 GPT 模型（或未指定模型）时自动补全 `model_catalog_json`；当使用非 GPT/自定义模型时跳过注入，且若当前 `model_catalog_json` 指向 `models_catalog_ultrafast.json` 则自动移除该行，让 `codex.exe` 正常读取 `models_cache.json`。
  - 排障时如 UI 仍显示旧 GPT 模型，同步检查 `~/.codex/.codex-global-state.sqlite` 中 `electron-owner-atoms:signed-out` 下的 `composer-recent-model-configurations-v1`。

### 3.5 生图功能历史结论
- 2026-12-05 实测确认：`codex.exe` 在 `features.image_generation = true` 时已原生支持 `/v1/images/generations`（默认请求 `gpt-image-2`），客户端无需额外补丁；主要卡点在于多数中转站未开图片渠道或禁用 `image_generation` 权限。用户已明确放弃桌面端生图，本 Skill 不再维护生图相关逻辑。
