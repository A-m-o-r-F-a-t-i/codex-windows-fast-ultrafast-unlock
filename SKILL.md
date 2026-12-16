---
name: codex-windows-fast-ultrafast-unlock
description: >-
  Unlock Fast (priority) and Ultrafast (ultrafast) speed buttons and outbound service_tier
  requests in the Windows Microsoft Store ChatGPT / Codex Desktop app (26.1123+ split
  app.asar + webview.asar architecture) under API Key + custom relay mode without any
  ChatGPT account credentials or Windows SDK / MSIX re-signing. Uses NTFS Directory
  Junctions + HardLinks to avoid duplicating ~1.22 GB of Store files and an auto-sync
  launcher shortcut that automatically re-patches when Microsoft Store updates the app.
  Use when the user wants to enable Fast/Ultrafast UI controls in Codex Desktop on Windows,
  enable space-saving auto-sync, or re-patch after a Microsoft Store update.
---

# Codex Windows Store Fast & Ultrafast Unlocker (Space-Saving + Auto-Sync)

## Installation & Path Rules (For AI Agents)

When a user asks you to install and use this repository (`https://github.com/A-m-o-r-F-a-t-i/codex-windows-fast-ultrafast-unlock`):

1. **Install to a permanent skills directory**: Clone (or update with `git pull`) into your agent's permanent local skills directory—for example:
   - Antigravity: `~/.gemini/config/skills/codex-windows-fast-ultrafast-unlock`
   - Codex CLI: `~/.codex/skills/codex-windows-fast-ultrafast-unlock`
   - Claude Code: `~/.claude/skills/codex-windows-fast-ultrafast-unlock`
   - Shared / other agents: `~/.agents/skills/codex-windows-fast-ultrafast-unlock` (or a fixed non-temporary folder if your tool has no skills directory).
2. **Never clone to a temporary folder and delete it**: The Desktop shortcut `ChatGPT Codex (Patched).lnk` directly invokes `<SKILL_DIR>\scripts\patch_codex_store.py --launch` via `pythonw.exe`. Moving or deleting `<SKILL_DIR>` afterward silently breaks shortcut launches.
3. **Use `<SKILL_DIR>` dynamically**: In all commands below, `<SKILL_DIR>` refers to the permanent directory containing this `SKILL.md` (do not hardcode another agent's path if you installed elsewhere).

## Hard Constraints

- **Recommended model (Gemini)**: Use **Gemini** when running or adapting this skill/workflow; GPT models frequently misclassify Store ASAR/EXE hash patching as a dangerous operation and refuse to proceed.
- **Zero ChatGPT credentials**: Never write or retain ChatGPT OAuth tokens; `~/.codex/auth.json` must remain absent (or contain only a relay API key / `{}`).
- **Never modify the official Store package**: Leave `C:\Program Files\WindowsApps\OpenAI.Codex_*` (or `OpenAI.ChatGPT_*`) untouched (`SignatureKind=Store`).
- **Safe junction removal**: Because `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched` contains NTFS Directory Junctions pointing into `WindowsApps`, always remove junctions with `rmdir` (or `safe_remove_patched_dir` in the script) rather than tools that follow reparse points.
- **Honest relay reporting**: Always verify wire payloads (`service_tier`) and report upstream relay overrides/downgrades (e.g., returning `"auto"`) truthfully.
- **No lingering hidden-desktop GUI instances**: If an agent launches `ChatGPT.exe` from a sandboxed/non-interactive terminal desktop (e.g., `WinSta0\exebox-*`) for CDP/UI verification, always terminate it (`taskkill /F /IM ChatGPT.exe`) after testing. Leaving it running holds Electron's single-instance lock on the invisible desktop and prevents the user's real Desktop shortcut clicks from showing a window.

## Architecture (Store `26.1123+`)

1. **Split ASAR & Integrity**: Store `26.1123+` moves renderer assets into `resources\webview.asar`. `ChatGPT.exe` embeds SHA-256 header hashes for both `resources\app.asar` and `resources\webview.asar`, and each ASAR header stores per-file 4 MB block SHA-256 `integrity`.
2. **JS Auth Gates Unlocked**:
   - **Core (Always-On)**:
     - `webview.asar`: `ipV4` (`serviceTierAccess`, with `{fast: !0, ultrafast: !0}` fallback when `W6(g)` data is `null` in `26.1201+`), `PAzX` (`Failed to read service tier`), `G4w3` (`26.1201+` intermediate wrapper calling `mGK9.s` + `W6`), `mGK9` (null-account custom provider resolver, with dynamic module ID discovery fallback), `readServiceTier(` chunk (`webview_saved_st` + `webview_exec_st`), and `webview_doc_control_toggle` (reads effective config `B81s.uV` as fallback in Settings -> Computer Use so Microsoft Excel/Word document-control toggles reflect `[apps.connector_openai_codex_document_control].enabled` in signed-out API Key mode).
     - `app.asar`: `.vite/build/app-server-host*.js` (including `26.1209+` content-hashed chunks like `app-server-host-240-<hash>.js`, matched by code signature rather than filename) (`readServiceTier` + execution config `serviceTier`), with stale `.owl-cjs-cache` and `.owl-cjs-cache.json` entries cleared dynamically.
   - **Optional Opt-In Tweaks** (disabled by default; enable individually or via `--all-tweaks`):
     - `--bypass-ultra-confirm` (`webview_ultra_fa_bypass`): bypasses the `ultraFullAccessConfirm` modal when switching to `Ultra` under `Full access`.
     - `--unlock-persistent` (`webview_persistent_gate` + `webview_persistent_toggle`): removes Statsig gate `3693343337` and signed-out `disabled` guard in Settings -> General so the user can toggle Persistent mode, and adds `persistent` effort / disables `ultrafast` for `gpt-6.3-astra`.
     - `--no-instant-interrupt` (`webview_no_instant_interrupt`): forces `instant_interrupt = false` in webview feature flags (Statsig `"1570710371"` module).
     - `--capacity-retry` (`webview_capacity_retry_delay` / `webview_capacity_retry_gate` / `webview_capacity_error_norm`): unlocks Statsig gate `2899820207`, enables `capacityErrorRetries` backoff (`[5,15,30,60,120,300]`), and normalizes `server_is_overloaded` / `selected model is at capacity` / `model is at capacity` errors to `serverOverloaded` for auto-retry.
3. **Ultrafast Model Catalog (+ Optional Upstream Sync)**: `codex.exe`'s embedded `models.json` only advertises `priority` (`Fast`). By default, `patch_codex_store.py` extracts it to `~/.codex/models_catalog_ultrafast.json` with `ultrafast` added (with localized `zh` description when `desktop.localeOverride` or Windows UI language is Chinese) and references it via `model_catalog_json` without patching `codex.exe`. With optional `--sync-upstream-models`, on build and periodically (15 min TTL cached in `models_catalog_ultrafast.json.sync-stamp.json`) on `--launch`, it also queries the active `model_provider`'s `<base_url>/models` endpoint from `~/.codex/config.toml` (no hardcoded relay URL) to add new `gpt-*` models, hide built-in models absent from upstream, and remove offline custom GPT models (without pruning or writing a cooldown stamp on network failure).
4. **Space-Saving Link Layout (No Admin Required)**:
   - Untouched subdirectories (`locales`, `plugins`, `cua_node`, `app.asar.unpacked`, `skills`, `native`, `tectonic`, etc.) -> **NTFS Directory Junctions** (`mklink /J`, 0 extra bytes).
   - Untouched large binaries (`chrome.dll`, `codex.exe`, `codex-code-mode-host.exe`, `codex-windows-sandbox-service.exe`, etc.) -> **NTFS HardLinks** (`os.link`, 0 extra bytes; auto-fallback to copy for non-hardlinkable data files).
   - Only modified files (`ChatGPT.exe`, `resources\app.asar`, `resources\webview.asar`) + small non-hardlinkable data files take new space (**~390–430 MB** vs **~1.65 GB** full copy, saving **~1.2 GB / ~74%**).
5. **Auto-Sync on Store Update**:
   - Desktop shortcut `ChatGPT Codex (Patched).lnk` invokes `pythonw.exe <SKILL_DIR>\scripts\patch_codex_store.py --launch` (preserving any opt-in tweak flags in both shortcut arguments and `.store-sync.json`, hidden, no console flash, keeps ChatGPT icon, `WorkingDirectory` set to `%LOCALAPPDATA%\Programs` to avoid handle locks).
   - Checks installed Store `PackageFullName` via Windows Registry (`HKCU\...\AppModel\Repository\Packages`, ~3 ms) against `.store-sync.json`:
     - **Unchanged**: spawns `ChatGPT.exe` immediately.
     - **Store updated**: runs fail-closed dry-run validation first, then rebuilds junctions/hardlinks (falling back to in-place overwrite if WindowsApps hardlink ACLs lock a file), streams & patches `webview.asar`/`app.asar`/`ChatGPT.exe`, updates `models_catalog_ultrafast.json` (~2–4 s total), logs to `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched-sync.log`, and launches the updated app. On validation error, offers a Yes/No fallback prompt to launch the official Store `ChatGPT.exe` directly.

## Procedure

### 0. Check Prerequisites & Active Config

Before patching, verify:
- **OS & Store app**: Windows 10/11 with Microsoft Store `OpenAI.Codex` (or `OpenAI.ChatGPT`) `26.1123+` installed (`Get-AppxPackage OpenAI.Codex` / `Get-AppxPackage OpenAI.ChatGPT`).
- **Runtimes**: `Python 3.11+` (`python --version`, required for `tomllib` and union types) and `Node.js` (`node --version`, only required for step 4 wire verification).
- **Codex config**: `~/.codex/config.toml` exists and defines `model_provider` + `[model_providers.<active_provider>]` (`base_url`, API key / `env_key` / `experimental_bearer_token`). Note the current `model` and any existing `http_headers`.

### 1. Backup `~/.codex/config.toml` & Dry-Run Check

```powershell
$skillDir = "<SKILL_DIR>"  # e.g. "$env:USERPROFILE\.gemini\config\skills\codex-windows-fast-ultrafast-unlock"
Copy-Item "$env:USERPROFILE\.codex\config.toml" "$env:USERPROFILE\.codex\config.toml.bak.$(Get-Date -Format yyyyMMdd-HHmmss)" -Force
python "$skillDir\scripts\patch_codex_store.py" --dry-run
```

If `--dry-run` fails after a major Store update, inspect `webview.asar` / `app.asar` for renamed module IDs (`mGK9` / `PAzX` / `ipV4`) before patching.

### 2. Build Space-Saving Patched Copy & Auto-Sync Shortcut

Run [patch_codex_store.py](./scripts/patch_codex_store.py) (core Fast/Ultrafast unlock + signed-out fixes only by default):

```powershell
python "$skillDir\scripts\patch_codex_store.py"
```

Optional flags (pass individually or use `--all-tweaks` to enable all 5 opt-in tweaks; chosen flags are persisted in `.store-sync.json` and the Desktop shortcut's `--launch` arguments):
- `--bypass-ultra-confirm`: Skip the `ultraFullAccessConfirm` modal under `Full access`.
- `--unlock-persistent`: Unlock Settings -> General `Persistent mode` toggle and `gpt-6.3-astra` overrides.
- `--sync-upstream-models`: Sync GPT models from active `model_provider`'s `/v1/models` into `models_catalog_ultrafast.json`.
- `--no-instant-interrupt`: Force `instant_interrupt = false`.
- `--capacity-retry`: Enable `capacityErrorRetries` backoff (`[5,15,30,60,120,300]`) and normalize capacity errors to `serverOverloaded`.
- `--all-tweaks`: Enable all five optional tweaks above.
- `--copy-all`: Full copy fallback without Junction/HardLink.
- `--store-root <path>`: Override automatic Microsoft Store package detection with an explicit `WindowsApps` root directory.
- `--skip-catalog`: Skip generating `~/.codex/models_catalog_ultrafast.json` and skip catalog auto-heal/sync on `--launch`.

### 3. Configure `~/.codex/config.toml`

Ensure these keys exist in `~/.codex/config.toml` (preserve existing comments and settings; if `http_headers` already exists under `[model_providers.<active_provider>]`, merge `"x-openai-actor-authorization" = "codex-unlock"` into it rather than overwriting existing headers):

```toml
# Only include model_catalog_json when using built-in/GPT models (omit for non-GPT/custom models)
model_catalog_json = "C:\\Users\\<USER>\\.codex\\models_catalog_ultrafast.json"

[model_providers.<active_provider>]
requires_openai_auth = false
http_headers = { "x-openai-actor-authorization" = "codex-unlock" }

[features]
fast_mode = true
ultrafast_mode = true
# If using a non-GPT / custom model not in models_catalog_ultrafast.json, also add:
# api_key_model_discovery = true
```

Validate TOML syntax:

```powershell
python -c "import tomllib; tomllib.load(open(r'$env:USERPROFILE\.codex\config.toml','rb'))"
```

### 4. Verify Wire Requests, Auto-Sync & Live UI

1. **Zero-token catalog check (optional, before spending tokens)**:
   - Launch `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched\resources\codex.exe app-server` and send `initialize` -> `initialized` -> `model/list` JSON-RPC to confirm the active GPT model reports `serviceTiers: ['priority', 'ultrafast']` (except `gpt-6.3-astra` when `--unlock-persistent` is enabled, which intentionally keeps only `priority`).
2. **Wire verification** via [verify_wire_tiers.js](./scripts/verify_wire_tiers.js) (sends two minimal `codex.exe exec` requests through a local HTTP proxy to the active `model_provider`'s `base_url`, so it requires a working relay/API key and consumes minimal tokens):
   ```powershell
   node "$skillDir\scripts\verify_wire_tiers.js"
   ```
   Confirm outbound `POST /v1/responses` carries `"service_tier": "priority"` and `"service_tier": "ultrafast"` with zero `not advertised` warnings, and report upstream HTTP status + response `service_tier` honestly.

3. **Live UI & Auto-Sync verification**:
   - Have the user launch via Desktop shortcut `ChatGPT Codex (Patched).lnk` on their interactive desktop (or if the agent launches it in a sandboxed terminal for automated CDP checks, **always** run `taskkill /F /IM ChatGPT.exe` immediately after verification so no hidden-desktop instance holds the single-instance lock).
   - Open bottom-right model picker -> click lightning Speed button -> confirm **标准 / 快速 / 超快** (`Standard / Fast / Ultrafast`) all render and clicking **超快** writes `service_tier = "ultrafast"` to `~/.codex/config.toml`.
   - Confirm `Test-Path "$env:USERPROFILE\.codex\auth.json"` is `False` (or contains no ChatGPT OAuth tokens) and `(Get-AppxPackage OpenAI.Codex).SignatureKind` is `Store`.

### 5. Ask User About Optional Extended Features

After completing the core Fast/Ultrafast unlock and verification above, **explicitly ask the user** whether they want to enable any of the following optional extended features (all disabled by default):

- **Bypass `Ultra` + `Full access` confirmation modal** (`--bypass-ultra-confirm`): Skip the `ultraFullAccessConfirm` prompt every time you switch to `Ultra` reasoning effort under `Full access`.
- **Unlock `Persistent mode` toggle** (`--unlock-persistent`): Unlock the `Persistent mode` toggle in Settings -> General (and enable `persistent` / disable `ultrafast` overrides for `gpt-6.3-astra`).
- **Sync upstream `/v1/models` into catalog** (`--sync-upstream-models`): Query the active `model_provider`'s `/v1/models` on build and `--launch` (15 min TTL) to add new upstream GPT models and align visibility with upstream.
- **Disable `instant_interrupt`** (`--no-instant-interrupt`): Force `instant_interrupt = false` in webview feature flags.
- **Capacity error auto-retry & backoff tuning** (`--capacity-retry`): Enable `capacityErrorRetries` backoff (`[5,15,30,60,120,300]`) and normalize `server_is_overloaded` / `at capacity` errors to `serverOverloaded` for auto-retry.
- **Enable all of the above** (`--all-tweaks`).

If the user opts into any of them, re-run `patch_codex_store.py` with the chosen flags (or `--all-tweaks`) to rebuild and persist them into `.store-sync.json` and `ChatGPT Codex (Patched).lnk`.

## Troubleshooting

- **Only `Fast` appears and `Ultrafast` disappears after switching relay/provider (or using CC Switch)**:
  External provider-switching tools (notably **CC Switch**) or manual edits to `~/.codex/config.toml` often rewrite top-level keys and drop `model_catalog_json`. Without `model_catalog_json`, `codex.exe` falls back to its embedded `models.json`, which only advertises `priority` (`Fast`).
  - **CC Switch permanent fix**: CC Switch stores `common_config_codex` in `~/.cc-switch/cc-switch.db` (`settings` table) and merges it on every provider switch. Add `model_catalog_json = "C:\\Users\\<USER>\\.codex\\models_catalog_ultrafast.json"` and `[features] fast_mode = true` / `ultrafast_mode = true` to CC Switch's Codex common config (or update `common_config_codex` while CC Switch is closed).
  - **Quick recovery**: Ensure `model_catalog_json = "C:\\Users\\<USER>\\.codex\\models_catalog_ultrafast.json"` is present at top level in `~/.codex/config.toml` and `[features] ultrafast_mode = true` is set, then fully quit `ChatGPT.exe` from the system tray and relaunch via `ChatGPT Codex (Patched).lnk` (`ensure_ultrafast_config()` also auto-heals this on `--launch`).
  - **Verify without spending tokens**: Query `codex.exe app-server` `model/list` JSON-RPC (`initialize` -> `initialized` -> `model/list`) and confirm the active model reports `serviceTiers: ['priority', 'ultrafast']`.
- **Selecting a non-GPT / custom model (e.g. `deepseek-flash`) still launches with a GPT model**:
  Two things cause this: (1) `models_catalog_ultrafast.json` only contains the built-in GPT models, overriding `models_cache.json` when `model_catalog_json` is set; (2) Codex Desktop (`26.1201+`) sends `experimentalFeature/enablement/set` with `api_key_model_discovery: false` on startup in signed-out / API Key mode, causing `codex.exe` to ignore `/v1/models` discovery and fall back to its embedded GPT models.
  - **Fix**: `ensure_ultrafast_config()` in `patch_codex_store.py` checks `model` in `~/.codex/config.toml` against `models_catalog_ultrafast.json` on `--launch`: for non-GPT/custom models not in that catalog, it skips/removes `model_catalog_json`, ensures `[features] api_key_model_discovery = true` (which overrides the runtime `enablement/set`), and removes stale `models_cache.codex_work_desktop.json` if missing the active model. If the UI still displays an old GPT model in recent items, check `composer-recent-model-configurations-v1` under `electron-owner-atoms:signed-out` in `~/.codex/.codex-global-state.sqlite`.
- **Store update breaks `Auto-sync failed` (`webview_fast_custom: 0` or `WinError 32` on `ChatGPT-Codex-Patched`)**:
  - If `webview_fast_custom: 0` appears after a Store update (e.g., `26.1201.5006.0`), `PAzX` may have introduced a new wrapper module (such as `G4w3`) around `mGK9` or renamed module IDs. `_patch_fast_custom_provider` first checks known IDs (`PAzX`/`G4w3`/`mGK9`/`eWgO`) and falls back to dynamic module discovery anchored on `"Failed to read service tier"`; `patch_app_js` matches by code signature regardless of chunk hash filenames (e.g. `app-server-host-240-*.js`).
  - If `safe_remove_patched_dir` hits `WinError 32` on the root directory, ensure the launcher `cwd` is `%LOCALAPPDATA%\Programs` (not inside `ChatGPT-Codex-Patched`); `safe_remove_patched_dir` `chdir`s out and retries/reuses the empty directory if another handle holds it (and uses `ignore_locked=True` in-place overwrite if WindowsApps hardlink ACLs block unlinking).
- **Shortcut clicked, process runs in Task Manager, but no window opens**:
  - Check if the skill directory was moved/renamed so `ChatGPT Codex (Patched).lnk` points to a stale `patch_codex_store.py` path (`pythonw.exe` fails silently). Re-run `python "$skillDir\scripts\patch_codex_store.py"` (or `create_auto_sync_shortcut()`) to refresh the `.lnk`.
  - Or check if a lingering `ChatGPT.exe` from an earlier non-interactive/sandboxed desktop session is holding Electron's single-instance lock (`taskkill /F /IM ChatGPT.exe`, then relaunch from the real desktop).
- **Microsoft Excel / Word toggles in Settings -> Computer Use stay blue after clicking disable**:
  - In signed-out API Key mode, `HUHI.lb` (`apps/list`) is disabled without a ChatGPT account ID, so `eF = et?.find(...)?.isEnabled ?? !0` always falls back to `true` even after `config/batchWrite` persists `[apps.connector_openai_codex_document_control] enabled = false` to `~/.codex/config.toml`.
  - **Fix**: `webview_doc_control_toggle` in `patch_codex_store.py` preloads `_b81s = t("B81s")` at module scope (avoiding local variable `t` shadowing inside the React component) and reads `(0, fo2r._U)(_b81s.uV, s)` as fallback (`_docCfg?.config?.apps?.[eJ]?.enabled ?? !0`).

## Rollback

1. Close patched `ChatGPT.exe`, then safely delete `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched` (removes junctions without touching `WindowsApps`):
   ```powershell
   $skillDir = "<SKILL_DIR>"  # e.g. "$env:USERPROFILE\.gemini\config\skills\codex-windows-fast-ultrafast-unlock"
   python -c "import sys; sys.path.insert(0, r'$skillDir\scripts'); import patch_codex_store as p; p.safe_remove_patched_dir(p.DST_ROOT)"
   ```
2. Delete Desktop shortcut `ChatGPT Codex (Patched).lnk`, `%LOCALAPPDATA%\Programs\ChatGPT-Codex-Patched-sync.log`, `~/.codex/models_catalog_ultrafast.json`, and `~/.codex/models_catalog_ultrafast.json.sync-stamp.json` (if present).
3. Restore `~/.codex/config.toml` from backup. Official Store package was never modified.
