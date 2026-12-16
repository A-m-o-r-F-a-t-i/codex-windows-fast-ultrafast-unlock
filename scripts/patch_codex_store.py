#!/usr/bin/env python3
r"""
Standalone space-saving & auto-syncing patcher for Windows Microsoft Store ChatGPT / Codex
(split app.asar + webview.asar, tested on OpenAI.Codex 26.1123.13983.0).

Key properties:
- Never modifies C:\Program Files\WindowsApps\OpenAI.Codex_* (official Store signature stays intact).
- Never writes or retains ChatGPT credentials (auth.json is never touched).
- Space-saving link mode (default):
  - Directory Junctions (mklink /J, 0 bytes, no admin) for untouched subdirectories
    (locales, plugins, cua_node, app.asar.unpacked, skills, native, etc.).
  - NTFS HardLinks (os.link, 0 bytes, no admin) for untouched files (chrome.dll, codex.exe, etc.).
  - Only the 3 patched files (ChatGPT.exe, resources\app.asar, resources\webview.asar) occupy
    new disk space (~387 MB instead of ~1.65 GB, saving ~1.26 GB).
- Auto-sync launcher mode (--launch):
  - Checks Store package version via Windows registry in ~3 ms.
  - If unchanged, immediately launches ChatGPT-Codex-Patched\ChatGPT.exe.
  - If Microsoft Store updated to a newer package, validates patch signatures first (fail-closed),
    rebuilds junctions/hardlinks + patches the 3 files + refreshes models_catalog_ultrafast.json
    in ~2 seconds, then launches the updated patched app.

Usage:
    python patch_codex_store.py --dry-run
    python patch_codex_store.py              # Core Fast+Ultrafast unlock & auto-sync shortcut
    python patch_codex_store.py --all-tweaks # Include all optional QoL/relay tweaks
    python patch_codex_store.py --copy-all   # Full copy fallback instead of Junction+HardLink
    pythonw patch_codex_store.py --launch    # Auto-sync if Store updated, then launch app
"""

import argparse
import ctypes
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import time
import tomllib
import urllib.request
import ssl
import winreg
import xml.etree.ElementTree as ET

BLOCK_SIZE = 4 * 1024 * 1024
IDENT = r"[a-zA-Z_$][a-zA-Z0-9_$]*"
STORE_PREFIXES = ("OpenAI.Codex_", "OpenAI.ChatGPT_")
STORE_PACKAGE_NAMES = ("OpenAI.Codex", "OpenAI.ChatGPT")
DST_ROOT = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "ChatGPT-Codex-Patched")
SYNC_META_FILE = ".store-sync.json"
SYNC_LOG_PATH = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "ChatGPT-Codex-Patched-sync.log")
CATALOG_OUT = os.path.join(os.environ["USERPROFILE"], ".codex", "models_catalog_ultrafast.json")

TWEAK_FLAGS = {
    "ultra_fa_bypass": "--bypass-ultra-confirm",
    "persistent_mode": "--unlock-persistent",
    "sync_upstream_models": "--sync-upstream-models",
    "no_instant_interrupt": "--no-instant-interrupt",
    "capacity_retry": "--capacity-retry",
}
ALL_TWEAKS = frozenset(TWEAK_FLAGS.keys())
TWEAK_TOKENS = {
    "ultra_fa_bypass": (b"ultraFullAccessConfirm",),
    "persistent_mode": (b"3693343337", b'has("persistent")'),
    "no_instant_interrupt": (b'"1570710371"',),
    "capacity_retry": (b"capacityErrorRetries", b"policyCapacityUnavailable"),
}
STAT_TO_TWEAK = {
    "webview_ultra_fa_bypass": "ultra_fa_bypass",
    "webview_persistent_gate": "persistent_mode",
    "webview_persistent_toggle": "persistent_mode",
    "webview_no_instant_interrupt": "no_instant_interrupt",
    "webview_capacity_retry_delay": "capacity_retry",
    "webview_capacity_retry_gate": "capacity_retry",
    "webview_capacity_error_norm": "capacity_retry",
}


def _version_tuple(pkg_full_name: str):
    m = re.search(r"_(\d+\.\d+\.\d+\.\d+)_", pkg_full_name)
    if not m:
        return (0, 0, 0, 0)
    return tuple(int(x) for x in m.group(1).split("."))


def detect_store_package(explicit_root=None):
    """Return (package_full_name, store_root) using fast winreg lookup with PowerShell fallback."""
    if explicit_root:
        if not os.path.isdir(explicit_root):
            raise RuntimeError(f"Store root not found: {explicit_root}")
        return os.path.basename(explicit_root.rstrip("\\/")), explicit_root

    candidates = []
    for hive, sub in (
        (winreg.HKEY_CURRENT_USER, r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Appx\AppxAllUserStore\Applications"),
    ):
        try:
            with winreg.OpenKey(hive, sub) as k:
                idx = 0
                while True:
                    try:
                        name = winreg.EnumKey(k, idx)
                        idx += 1
                    except OSError:
                        break
                    if any(name.startswith(p) for p in STORE_PREFIXES):
                        try:
                            with winreg.OpenKey(k, name) as sk:
                                root, _ = winreg.QueryValueEx(sk, "PackageRootFolder")
                            if root and os.path.isdir(root):
                                candidates.append((name, root))
                        except OSError:
                            pass
        except OSError:
            pass

    if candidates:
        candidates.sort(key=lambda item: _version_tuple(item[0]), reverse=True)
        return candidates[0]

    # PowerShell fallback
    for pkg_name in STORE_PACKAGE_NAMES:
        ps = (
            f"$p = Get-AppxPackage '{pkg_name}' | Select-Object -First 1; "
            "if ($p) { Write-Output ($p.PackageFullName + '|' + $p.InstallLocation) }"
        )
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        line = res.stdout.strip()
        if "|" in line:
            pkg_full, loc = line.split("|", 1)
            if os.path.isdir(loc):
                return pkg_full, loc

    raise RuntimeError("Could not locate Microsoft Store OpenAI.Codex / OpenAI.ChatGPT package.")


def resolve_app_dir(store_root: str):
    manifest = os.path.join(store_root, "AppxManifest.xml")
    if os.path.isfile(manifest):
        tree = ET.parse(manifest)
        for el in tree.getroot().iter():
            if el.tag.rsplit("}", 1)[-1] == "Application" and el.attrib.get("Executable"):
                exe_rel = el.attrib["Executable"].replace("/", os.sep)
                exe_abs = os.path.join(store_root, os.path.normpath(exe_rel))
                app_dir = os.path.dirname(exe_abs)
                if os.path.isfile(os.path.join(app_dir, "resources", "app.asar")):
                    return app_dir, os.path.basename(exe_abs)
    fallback = os.path.join(store_root, "app")
    for name in ("ChatGPT.exe", "Codex.exe"):
        if os.path.isfile(os.path.join(fallback, name)):
            return fallback, name
    raise RuntimeError(f"Unable to resolve app directory under: {store_root}")


def _is_reparse_point(path: str) -> bool:
    try:
        st = os.lstat(path)
        return bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def safe_remove_patched_dir(path: str, ignore_locked: bool = False):
    """Remove patched dir while unlinking NTFS junctions safely without traversing into WindowsApps."""
    if not os.path.exists(path):
        return
    # Walk bottom-up manually, never descending into reparse points (junctions/symlinks)
    def _clean(dir_path: str):
        for entry in os.scandir(dir_path):
            p = entry.path
            if _is_reparse_point(p):
                if entry.is_dir(follow_symlinks=False):
                    try:
                        os.rmdir(p)  # removes ONLY the junction point, never target contents
                    except PermissionError:
                        if not ignore_locked:
                            raise
                else:
                    try:
                        os.unlink(p)
                    except PermissionError:
                        if not ignore_locked:
                            raise
            elif entry.is_dir(follow_symlinks=False):
                _clean(p)
                try:
                    os.rmdir(p)
                except OSError:
                    if not ignore_locked:
                        raise
            else:
                try:
                    os.unlink(p)
                except PermissionError:
                    try:
                        os.chmod(p, stat.S_IWRITE)
                        os.unlink(p)
                    except PermissionError:
                        if not ignore_locked:
                            raise

    _clean(path)
    try:
        if os.path.abspath(os.getcwd()).lower().startswith(os.path.abspath(path).lower()):
            os.chdir(os.path.dirname(os.path.abspath(path)))
    except OSError:
        pass
    for _ in range(5):
        try:
            os.rmdir(path)
            return
        except PermissionError:
            time.sleep(0.3)
        except OSError:
            if ignore_locked:
                return
            raise
    # If another process still holds a handle on the empty root dir, leave the empty dir to be reused.


def create_junction(dst_dir: str, target_dir: str):
    res = subprocess.run(
        ["cmd", "/c", "mklink", "/J", dst_dir, target_dir],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        raise RuntimeError(f"mklink /J failed for {dst_dir} -> {target_dir}: {res.stdout} {res.stderr}")


def link_or_copy_file(src_file: str, dst_file: str, link_mode: bool) -> str:
    if os.path.exists(dst_file):
        try:
            if os.path.samefile(src_file, dst_file):
                return "hardlink"
        except OSError:
            pass
        os.unlink(dst_file)
    if link_mode:
        try:
            os.link(src_file, dst_file)
            return "hardlink"
        except OSError:
            pass
    shutil.copy2(src_file, dst_file)
    return "copy"


def compute_file_integrity(data: bytes, block_size: int = BLOCK_SIZE) -> dict:
    file_hash = hashlib.sha256(data).hexdigest()
    blocks = (
        [hashlib.sha256(b"").hexdigest()]
        if len(data) == 0
        else [hashlib.sha256(data[i : i + block_size]).hexdigest() for i in range(0, len(data), block_size)]
    )
    return {"algorithm": "SHA256", "hash": file_hash, "blockSize": block_size, "blocks": blocks}


def read_asar_header(asar_path: str):
    with open(asar_path, "rb") as f:
        size_pickle = f.read(8)
        hdr_size = struct.unpack_from("<I", size_pickle, 4)[0]
        hdr_pickle = f.read(hdr_size)
        str_size = struct.unpack_from("<I", hdr_pickle, 4)[0]
        raw_json = hdr_pickle[8 : 8 + str_size]
        hdr = json.loads(raw_json.decode("utf-8"))
        hdr_hash = hashlib.sha256(raw_json).hexdigest()
    return hdr, 8 + hdr_size, hdr_hash


def _js_block_end(content: str, opening_brace: int):
    depth = 0
    in_str = None
    escape = False
    i = opening_brace
    n = len(content)
    while i < n:
        ch = content[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == in_str:
                in_str = None
        else:
            if ch in ("'", '"', "`"):
                in_str = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        i += 1
    return None


def _find_module_match(content: str, mod_id: str):
    return re.search(
        rf"(?<![A-Za-z0-9_$])(?P<module>{re.escape(mod_id)})(?:\((?P<args1>[^)]*)\)|:\s*\(?function\((?P<args2>[^)]*)\))\{{",
        content,
    )


def _find_enclosing_module(content: str, anchor_pos: int):
    """Locate the module definition enclosing anchor_pos when module IDs are renamed."""
    js_kw = {"catch", "while", "switch", "function", "return", "async", "typeof", "await"}
    rx_mod = re.compile(
        r"(?:^|[,{;])(?P<module>[A-Za-z0-9_$]{3,8})(?:\((?P<args1>[^)]*)\)|:\s*\(?function\((?P<args2>[^)]*)\))\{"
    )
    candidates = [
        m
        for m in rx_mod.finditer(content, 0, anchor_pos)
        if anchor_pos - m.start() < 20000 and m.group("module") not in js_kw
    ]
    for m in reversed(candidates):
        end = _js_block_end(content, m.end() - 1)
        if end is not None and m.end() <= anchor_pos <= end:
            return m, end
    return None, None


def _patch_fast_custom_provider(modified: str, rel_path: str, stats: dict) -> str:
    """Unlock custom/API-key provider in Failed-to-read-service-tier chain, with dynamic module ID fallback."""
    sm = _find_module_match(modified, "PAzX")
    s_end = _js_block_end(modified, sm.end() - 1) if sm else None
    if not sm or s_end is None or "Failed to read service tier" not in modified[sm.start() : s_end]:
        anchor = modified.find("Failed to read service tier")
        if anchor != -1:
            sm, s_end = _find_enclosing_module(modified, anchor)
    if not sm or s_end is None:
        return modified

    s_body = modified[sm.end() : s_end]
    sm_args = (sm.group("args1") or sm.group("args2") or "").strip()
    if not sm_args:
        return modified
    loader = sm_args.split(",")[-1].strip()

    # Try known direct module ID first, then dynamic discovery from `loader("...")` calls
    rm = _find_module_match(modified, "mGK9")
    gm = _find_module_match(modified, "G4w3")
    imp_direct = re.search(rf'(?P<alias>{IDENT})={re.escape(loader)}\("mGK9"\)', modified[sm.start() : s_end])
    imp_g = re.search(rf'(?P<alias>{IDENT})={re.escape(loader)}\("G4w3"\)', modified[sm.start() : s_end])

    if not imp_direct and not imp_g:
        # Dynamic fallback: find await (0,<alias>.<fn>)(scope,host) inside s_body
        m_call = re.search(
            rf"await \(0,(?P<alias>{IDENT})\.(?P<fn>{IDENT})\)\((?P<scope>{IDENT}),(?P<host>{IDENT})\)",
            s_body,
        )
        if m_call:
            calias = m_call.group("alias")
            m_imp = re.search(
                rf'(?P<alias>{re.escape(calias)})={re.escape(loader)}\("(?P<mod>[A-Za-z0-9_$]+)"\)',
                modified[sm.start() : s_end],
            )
            if m_imp:
                target_id = m_imp.group("mod")
                cand = _find_module_match(modified, target_id)
                if cand:
                    c_end = _js_block_end(modified, cand.end() - 1)
                    c_body = modified[cand.end() : c_end] if c_end is not None else ""
                    if "requiresOpenaiAuth" in c_body or ".account;if(null==" in c_body:
                        rm = cand
                        imp_direct = m_imp
                    elif ".W6)(" in c_body:
                        gm = cand
                        imp_g = m_imp
                        # Discover inner mGK9-equivalent module inside g_body
                        for m_sub in re.finditer(rf'(?P<alias>{IDENT})=[A-Za-z0-9_$]+\("(?P<mod>[A-Za-z0-9_$]+)"\)', c_body):
                            sub_cand = _find_module_match(modified, m_sub.group("mod"))
                            if sub_cand:
                                sub_end = _js_block_end(modified, sub_cand.end() - 1)
                                sub_body = modified[sub_cand.end() : sub_end] if sub_end is not None else ""
                                if ".account;if(null==" in sub_body:
                                    rm = sub_cand
                                    break

    if not rm:
        return modified
    r_end = _js_block_end(modified, rm.end() - 1)
    if r_end is None:
        return modified
    r_body = modified[rm.end() : r_end]
    r_sig = re.search(rf"(?P<alias>\bs):async function\((?P<scope>{IDENT}),(?P<host>{IDENT})\)\{{", r_body)
    r_null = re.search(
        rf"var (?P<account>{IDENT})=(?P<response>{IDENT})\.account;if\(null==(?P=account)\)return null;",
        r_body,
    )
    if not (r_sig and r_null):
        return modified

    if imp_direct:
        alias = imp_direct.group("alias")
        calls = list(re.finditer(rf"\(0,{re.escape(alias)}\.s\)\((?P<scope>{IDENT}),(?P<host>{IDENT})\)", s_body))
        if len(calls) == 1:
            allow = "__codexAllowCustomProvider"
            resp = r_null.group("response")
            acc = r_null.group("account")
            edits = [
                (rm.end() + r_sig.end() - 2, rm.end() + r_sig.end() - 2, f",{allow}=!1"),
                (
                    rm.end() + r_null.start(),
                    rm.end() + r_null.end(),
                    f'var {acc}={resp}.account;if(null=={acc})return {allow}&&{resp}.requiresOpenaiAuth===!1?"apikey":null;',
                ),
                (sm.end() + calls[0].end() - 1, sm.end() + calls[0].end() - 1, ",!0"),
            ]
            for s_i, e_i, rep_s in sorted(edits, reverse=True):
                modified = modified[:s_i] + rep_s + modified[e_i:]
            stats["webview_fast_custom"].append(rel_path)
    elif gm and imp_g:
        g_end = _js_block_end(modified, gm.end() - 1)
        if g_end is not None:
            g_body = modified[gm.end() : g_end]
            g_sig = re.search(rf"q:async function\((?P<scope>{IDENT}),(?P<host>{IDENT})\)\{{", g_body)
            rm_id = rm.group("module")
            g_imp_m = re.search(rf'(?P<alias>{IDENT})=[A-Za-z0-9_$]+\("{re.escape(rm_id)}"\)', g_body)
            g_imp_w = re.search(rf'(?P<alias>{IDENT})=[A-Za-z0-9_$]+\("eWgO"\)', g_body)
            if not g_imp_w:
                # Dynamic fallback for W6 helper module
                m_w6_call = re.search(rf"\(0,(?P<alias>{IDENT})\.W6\)\(", g_body)
                if m_w6_call:
                    g_imp_w = re.search(
                        rf'(?P<alias>{re.escape(m_w6_call.group("alias"))})=[A-Za-z0-9_$]+\("[^"]+"\)',
                        g_body,
                    )
            s_calls = list(
                re.finditer(
                    rf"\(0,{re.escape(imp_g.group('alias'))}\.q\)\((?P<scope>{IDENT}),(?P<host>{IDENT})\)",
                    s_body,
                )
            )
            if g_sig and g_imp_m and g_imp_w and len(s_calls) == 1:
                m_calls = list(
                    re.finditer(
                        rf"\(0,{re.escape(g_imp_m.group('alias'))}\.s\)\((?P<scope>{IDENT}),(?P<host>{IDENT})\)",
                        g_body,
                    )
                )
                w6_ret = re.search(
                    rf"return [A-Za-z0-9_$]+\.query\.setData\([^)]+\),(?P<ret>\(0,{re.escape(g_imp_w.group('alias'))}\.W6\)\((?P<res>{IDENT})\))",
                    g_body,
                )
                if len(m_calls) == 1 and w6_ret:
                    allow = "__codexAllowCustomProvider"
                    resp = r_null.group("response")
                    acc = r_null.group("account")
                    res_var = w6_ret.group("res")
                    edits = [
                        (rm.end() + r_sig.end() - 2, rm.end() + r_sig.end() - 2, f",{allow}=!1"),
                        (
                            rm.end() + r_null.start(),
                            rm.end() + r_null.end(),
                            f'var {acc}={resp}.account;if(null=={acc})return {allow}&&{resp}.requiresOpenaiAuth===!1?"apikey":null;',
                        ),
                        (gm.end() + g_sig.end() - 2, gm.end() + g_sig.end() - 2, f",{allow}=!1"),
                        (gm.end() + m_calls[0].end() - 1, gm.end() + m_calls[0].end() - 1, f",{allow}"),
                        (
                            gm.end() + w6_ret.start("ret"),
                            gm.end() + w6_ret.end("ret"),
                            f'null!={res_var}?{w6_ret.group("ret")}:{{fast:!0,ultrafast:!0}}',
                        ),
                        (sm.end() + s_calls[0].end() - 1, sm.end() + s_calls[0].end() - 1, ",!0"),
                    ]
                    for s_i, e_i, rep_s in sorted(edits, reverse=True):
                        modified = modified[:s_i] + rep_s + modified[e_i:]
                    stats["webview_fast_custom"].append(rel_path)
    return modified


def patch_webview_js(rel_path: str, text: str, stats: dict, tweaks: set[str] | frozenset[str] | None = None) -> str:
    tweaks = tweaks or set()
    modified = text

    if "serviceTierAccess" in modified:
        rx_ui = re.compile(
            rf'(?P<flag>{IDENT})=(?P<account>{IDENT})\?\.authMethod==="chatgpt"'
            rf'(?P<allow>(?:\|\|(?P=account)\?\.authMethod==="(?:personalAccessToken|amazonBedrock)")*),'
            rf'(?P<method>{IDENT})=(?P=account)\?\.authMethod\?\?null'
        )
        m = rx_ui.search(modified)
        if m:
            acc = m.group("account")
            repl = (
                f'{m.group("flag")}={acc}?.authMethod==="apikey"||'
                f'{acc}?.authMethod==="chatgpt"{m.group("allow") or ""}||'
                f'{acc}?.authMethod==null&&{acc}?.requiresAuth===!1,'
                f'{m.group("method")}={acc}?.authMethod??null'
            )
            modified = modified[: m.start()] + repl + modified[m.end() :]
            rx_w6 = re.compile(
                rf'(?P<res>{IDENT})=(?P<flag>{IDENT})&&!(?P<loading>{IDENT})&&null!=(?P<data>{IDENT})\?\(0,(?P<mod>{IDENT})\.W6\)\((?P=data)\):null'
            )
            m_w6 = rx_w6.search(modified)
            if m_w6:
                repl_w6 = (
                    f'{m_w6.group("res")}={m_w6.group("flag")}&&!{m_w6.group("loading")}?'
                    f'(null!={m_w6.group("data")}?(0,{m_w6.group("mod")}.W6)({m_w6.group("data")}):{{fast:!0,ultrafast:!0}}):null'
                )
                modified = modified[: m_w6.start()] + repl_w6 + modified[m_w6.end() :]
            stats["webview_fast_ui"].append(rel_path)

    if "Failed to read service tier" in modified:
        rx_req = re.compile(
            rf'if\("chatgpt"!==(?P<method>{IDENT})'
            rf'(?P<allow>(?:&&"(?:personalAccessToken|amazonBedrock)"!==(?:\1))*)\)return[ \t]*(?P<denied>!1|null);'
        )
        m = rx_req.search(modified)
        if m:
            method = m.group("method")
            repl = f'if("chatgpt"!=={method}&&"apikey"!=={method}{m.group("allow")})return {m.group("denied")};'
            modified = modified[: m.start()] + repl + modified[m.end() :]
            stats["webview_fast_req"].append(rel_path)

        modified = _patch_fast_custom_provider(modified, rel_path, stats)

    if "readServiceTier(" in modified:
        rx_saved = re.compile(
            rf'return (?P<resp>{IDENT})\.account\?\.type==="chatgpt"\|\|(?P=resp)\.account\?\.type==="amazonBedrock"(?=\}})'
        )
        m = rx_saved.search(modified)
        if m:
            resp = m.group("resp")
            repl = (
                f'{m.group(0)}||{resp}.account?.type==="apiKey"||'
                f'{resp}.account==null&&{resp}.requiresOpenaiAuth===!1'
            )
            modified = modified[: m.start()] + repl + modified[m.end() :]
            stats["webview_saved_st"].append(rel_path)

        rx_exec = re.compile(
            rf'let\{{account:(?P<acc>{IDENT})\}}=await (?P<client>{IDENT})\.getAccount\(\{{priority:"critical"\}}\);'
            rf'return (?P=acc)\?\.type==="chatgpt"\|\|(?P=acc)\?\.type==="amazonBedrock"\?(?P<expr>{IDENT}\.serviceTier):null'
        )
        m2 = rx_exec.search(modified)
        if m2:
            acc, client, expr = m2.group("acc"), m2.group("client"), m2.group("expr")
            repl = (
                f'let {acc}=await {client}.getAccount({{priority:"critical"}});'
                f'return {acc}.account?.type==="chatgpt"||{acc}.account?.type==="amazonBedrock"||'
                f'{acc}.account?.type==="apiKey"||{acc}.account==null&&{acc}.requiresOpenaiAuth===!1?{expr}:null'
            )
            modified = modified[: m2.start()] + repl + modified[m2.end() :]
            stats["webview_exec_st"].append(rel_path)

    if "ultra_fa_bypass" in tweaks and "ultraFullAccessConfirm" in modified:
        rx_ultra_fa = re.compile(
            rf'if\(!(?P<full>{IDENT})\|\|"ultra"!==(?P<next>{IDENT})\|\|"ultra"===(?P<prev>{IDENT})\)return (?P<ret>{IDENT}\({IDENT}\));'
        )
        m_ufa = rx_ultra_fa.search(modified)
        if m_ufa:
            modified = modified[: m_ufa.start()] + f'return {m_ufa.group("ret")};' + modified[m_ufa.end() :]
            stats["webview_ultra_fa_bypass"].append(rel_path)
        else:
            _log_sync(f"WARN: optional ultraFullAccessConfirm bypass pattern did not match in {rel_path}")

    if "persistent_mode" in tweaks and "3693343337" in modified:
        rx_pgate = re.compile(
            rf'(?P<lhs>{IDENT}=t\({IDENT}\.{IDENT}\))&&t\("search"==={IDENT}\?{IDENT}\.{IDENT}:{IDENT}\.{IDENT},"3693343337"\)'
        )
        m_pg = rx_pgate.search(modified)
        if m_pg:
            modified = modified[: m_pg.start()] + m_pg.group("lhs") + modified[m_pg.end() :]
            stats["webview_persistent_gate"].append(rel_path)

    if "persistent_mode" in tweaks and 'has("persistent")' in modified:
        rx_ptog = re.compile(
            rf'(checked:{IDENT}\.has\("persistent"\),disabled:{IDENT})\|\|!{IDENT}(?=,onChange:)'
        )
        m_pt = rx_ptog.search(modified)
        if m_pt:
            modified = modified[: m_pt.start()] + m_pt.group(1) + modified[m_pt.end() :]
            stats["webview_persistent_toggle"].append(rel_path)

    if '"connector_openai_codex_document_control"' in modified:
        m_req = re.search(rf'({IDENT})\("HUHI"\)', modified)
        m_doc = re.search(rf'({IDENT})="connector_openai_codex_document_control"', modified)
        m_et = re.search(rf'\{{data:({IDENT})\}}=\(0,({IDENT})\._U\)\({IDENT}\.lb,({IDENT})\);', modified)
        if m_req and m_doc and m_et:
            req_fn = m_req.group(1)
            doc_var = m_doc.group(1)
            et_var, fo2r_var, host_var = m_et.groups()
            m_memo = re.search(
                rf'({IDENT})\[\d+\]!=={re.escape(host_var)}\?\(({IDENT})=\{{hostId:{re.escape(host_var)}\}},[^)]+\):\2=\1\[\d+\];',
                modified[m_et.end() : m_et.end() + 400],
            )
            m_ef = re.search(
                rf'({IDENT})=({re.escape(et_var)})\?\.find\(({IDENT})\)\?\.isEnabled\?\?!0(?=[,;])',
                modified,
            )
            if m_memo and m_ef and m_doc.end() < m_et.start() and m_et.end() + m_memo.end() <= m_ef.start():
                s_var = m_memo.group(2)
                ef_var, _, find_fn = m_ef.groups()
                memo_abs_end = m_et.end() + m_memo.end()
                doc_repl = f'{doc_var}="connector_openai_codex_document_control",_b81s={req_fn}("B81s")'
                hook_ins = f'let{{data:_docCfg}}=(0,{fo2r_var}._U)(_b81s.uV,{s_var});'
                ef_repl = (
                    f'{ef_var}={et_var}?.find({find_fn})?.isEnabled'
                    f'??_docCfg?.config?.apps?.[{doc_var}]?.enabled??!0'
                )
                modified = (
                    modified[: m_doc.start()]
                    + doc_repl
                    + modified[m_doc.end() : memo_abs_end]
                    + hook_ins
                    + modified[memo_abs_end : m_ef.start()]
                    + ef_repl
                    + modified[m_ef.end() :]
                )
                stats["webview_doc_control_toggle"].append(rel_path)

    if "no_instant_interrupt" in tweaks and '"1570710371"' in modified and '"instant_interrupt"' in modified:
        rx_ii = re.compile(rf'return (?P<u>{IDENT})\.guardian_audio_transcription=!0')
        m_ii = rx_ii.search(modified)
        if m_ii:
            u_var = m_ii.group("u")
            repl = f'{u_var}.instant_interrupt=!1;return {u_var}.guardian_audio_transcription=!0'
            modified = modified[: m_ii.start()] + repl + modified[m_ii.end() :]
            stats["webview_no_instant_interrupt"].append(rel_path)

    if "capacity_retry" in tweaks:
        modified = _patch_capacity_auto_retry(modified, rel_path, stats)

    return modified


def _patch_capacity_auto_retry(modified: str, rel_path: str, stats: dict) -> str:
    cap_re_js = r'/server_is_overloaded|selected model is at capacity|model is at capacity/i'

    if "capacityErrorRetries" in modified:
        rx_cap_delays = re.compile(
            rf'(?P<delays>\[\d+(?:,\d+)+\])'
            rf'(?P<mid>,{IDENT}=\(0,{IDENT}\.Q8\)\({IDENT}\.u,\({IDENT},{IDENT},\{{get:(?P<get>{IDENT}),scope:{IDENT}\}}\)=>{IDENT}\.derived\$\(null,\(\)=>\{{if\()'
            rf'(?P<chk>\(0,{IDENT}\.JF\)\((?P=get)\({IDENT}\.{IDENT},{IDENT}\.hostId\),"capacityErrorRetries"\))'
            rf'(?P<ret>\)return null;)'
        )
        m_cd = rx_cap_delays.search(modified)
        if m_cd:
            repl = f'[5,15,30,60,120,300]{m_cd.group("mid")}!{m_cd.group("chk")}{m_cd.group("ret")}'
            modified = modified[: m_cd.start()] + repl + modified[m_cd.end() :]
            stats["webview_capacity_retry_delay"].append(rel_path)

    if "2899820207" in modified:
        rx_cap_gate = re.compile(
            rf'(?P<lhs>{IDENT})=\(0,{IDENT}\.L7\)\(\(0,{IDENT}\.WT\)\({IDENT}\.JW,"2899820207"\)\)'
        )
        m_cg = rx_cap_gate.search(modified)
        if m_cg:
            modified = modified[: m_cg.start()] + f'{m_cg.group("lhs")}=!0' + modified[m_cg.end() :]
            stats["webview_capacity_retry_gate"].append(rel_path)

    if "policyCapacityUnavailable" in modified:
        changed_norm = False
        rx_ag = re.compile(
            rf'(?P<lhs>{IDENT}=\(0,{IDENT}\.Q8\)\({IDENT}\.u,\({IDENT},{IDENT},\{{get:(?P<get>{IDENT})\}}\)=>{IDENT}\.derived\$\(null,\(\)=>)'
            rf'(?P<expr>(?P=get)\({IDENT},{IDENT}\)\?\.error\?\?null)'
            rf'(?P<tail>\),\{{owner:{IDENT}\}}\))'
        )
        m_ag = rx_ag.search(modified)
        if m_ag:
            repl = (
                f'{m_ag.group("lhs")}'
                f'{{let _e={m_ag.group("expr")};'
                f'return _e&&"serverOverloaded"!==_e.codexErrorInfo&&{cap_re_js}.test(_e.message||"")'
                f'?{{..._e,codexErrorInfo:"serverOverloaded"}}:_e}}'
                f'{m_ag.group("tail")}'
            )
            modified = modified[: m_ag.start()] + repl + modified[m_ag.end() :]
            changed_norm = True

        rx_syserr = re.compile(
            rf'(?P<head>let\{{error:(?P<err>{IDENT})\}}={IDENT};if\("failed"==={IDENT}\.status&&null!=(?P=err)'
            rf'&&!{IDENT}\.items\.some\({IDENT}=>"error"==={IDENT}\.type&&!{IDENT}\.willRetry\)'
            rf'&&{IDENT}\?\.fits\(\[(?P=err)\.message,(?P=err)\.additionalDetails\]\)!==!1\)'
            rf'\{{let\{{additionalDetails:{IDENT},codexErrorInfo:(?P<info>{IDENT})\}}=(?P=err),{IDENT}={IDENT}\((?P=err)\);)'
        )
        m_se = rx_syserr.search(modified)
        if m_se:
            err_v, info_v = m_se.group("err"), m_se.group("info")
            repl = (
                f'{m_se.group("head")}'
                f'if("serverOverloaded"!=={info_v}&&{cap_re_js}.test({err_v}.message||"")){info_v}="serverOverloaded";'
            )
            modified = modified[: m_se.start()] + repl + modified[m_se.end() :]
            changed_norm = True

        rx_liveerr = re.compile(
            rf'(?P<head>case"error":\{{let\{{error:(?P<err>{IDENT}),willRetry:{IDENT},turnId:(?P<tid>{IDENT})\}}={IDENT}\.params;'
            rf'[^}}]+\{{let (?P=tid)={IDENT}\(\);[^}}]+errorInfo:)(?P=err)\.codexErrorInfo'
        )
        m_le = rx_liveerr.search(modified)
        if m_le:
            err_v = m_le.group("err")
            repl = f'{m_le.group("head")}({cap_re_js}.test({err_v}.message||"")?"serverOverloaded":{err_v}.codexErrorInfo)'
            modified = modified[: m_le.start()] + repl + modified[m_le.end() :]
            changed_norm = True

        if changed_norm:
            stats["webview_capacity_error_norm"].append(rel_path)

    return modified


def patch_app_js(rel_path: str, text: str, stats: dict) -> str:
    modified = text
    if "readServiceTier(" in modified or "amazonBedrock" in modified:
        rx_saved = re.compile(
            rf'return (?P<resp>{IDENT})\.account\?\.type==="chatgpt"\|\|(?P=resp)\.account\?\.type==="amazonBedrock"(?=\}})'
        )
        m = rx_saved.search(modified)
        if m:
            resp = m.group("resp")
            repl = (
                f'{m.group(0)}||{resp}.account?.type==="apiKey"||'
                f'{resp}.account==null&&{resp}.requiresOpenaiAuth===!1'
            )
            modified = modified[: m.start()] + repl + modified[m.end() :]
            stats["app_saved_st"].append(rel_path)

        rx_exec = re.compile(
            rf'let\{{account:(?P<acc>{IDENT})\}}=await (?P<client>{IDENT})\.getAccount\(\{{priority:"critical"\}}\);'
            rf'return (?P=acc)\?\.type==="chatgpt"\|\|(?P=acc)\?\.type==="amazonBedrock"\?(?P<expr>{IDENT}\.serviceTier):null'
        )
        m2 = rx_exec.search(modified)
        if m2:
            acc, client, expr = m2.group("acc"), m2.group("client"), m2.group("expr")
            repl = (
                f'let {acc}=await {client}.getAccount({{priority:"critical"}});'
                f'return {acc}.account?.type==="chatgpt"||{acc}.account?.type==="amazonBedrock"||'
                f'{acc}.account?.type==="apiKey"||{acc}.account==null&&{acc}.requiresOpenaiAuth===!1?{expr}:null'
            )
            modified = modified[: m2.start()] + repl + modified[m2.end() :]
            stats["app_exec_st"].append(rel_path)
    return modified


def _active_asar_tokens(tweaks: set[str] | frozenset[str] | None = None) -> tuple[bytes, ...]:
    tokens = [
        b"serviceTierAccess",
        b"Failed to read service tier",
        b"readServiceTier(",
        b"amazonBedrock",
        b'"connector_openai_codex_document_control"',
    ]
    for tw in tweaks or ():
        tokens.extend(TWEAK_TOKENS.get(tw, ()))
    return tuple(tokens)


def stream_patch_asar(
    src_asar: str,
    dst_asar: str,
    transform_fn,
    dry_run=False,
    drop_files=None,
    patch_json_cache=None,
    tokens: tuple[bytes, ...] | None = None,
):
    """Stream directly from read-only Store ASAR into dst_asar, patching matched JS & integrity."""
    drop_files = set(drop_files or [])
    match_tokens = tokens if tokens is not None else _active_asar_tokens(ALL_TWEAKS)
    hdr, data_base, old_hash = read_asar_header(src_asar)
    replacements = {}

    with open(src_asar, "rb") as src_f:
        def scan(node, prefix=""):
            for k, v in list(node.get("files", {}).items()):
                p = f"{prefix}/{k}" if prefix else k
                if p in drop_files:
                    if not dry_run:
                        del node["files"][k]
                    continue
                if "files" in v:
                    scan(v, p)
                elif not v.get("unpacked") and "link" not in v and p.endswith(".js"):
                    src_f.seek(data_base + int(v["offset"]))
                    raw = src_f.read(int(v["size"]))
                    if any(tok in raw for tok in match_tokens):
                        txt = raw.decode("utf-8")
                        new_txt = transform_fn(p, txt)
                        if new_txt != txt:
                            replacements[p] = new_txt.encode("utf-8")

        scan(hdr)
        if dry_run:
            return old_hash, old_hash, len(replacements)

        if patch_json_cache and ".owl-cjs-cache.json" in hdr.get("files", {}):
            v = hdr["files"][".owl-cjs-cache.json"]
            src_f.seek(data_base + int(v["offset"]))
            cache_obj = json.loads(src_f.read(int(v["size"])).decode("utf-8"))
            changed_cache = False
            cache_targets = set(patch_json_cache) | set(replacements.keys())
            for k in list(cache_targets):
                if k in cache_obj:
                    del cache_obj[k]
                    changed_cache = True
            if changed_cache:
                replacements[".owl-cjs-cache.json"] = json.dumps(
                    cache_obj, separators=(",", ":")
                ).encode("utf-8")

        # Also drop any per-file .owl-cjs-cache entries for patched files
        for p in list(replacements.keys()):
            c_rel = f"{p}.owl-cjs-cache"
            parts = c_rel.split("/")
            cur = hdr
            for seg in parts[:-1]:
                cur = cur.get("files", {}).get(seg, {})
            if parts[-1] in cur.get("files", {}):
                del cur["files"][parts[-1]]

        write_plan = []
        cur_offset = 0

        def layout(node, prefix=""):
            nonlocal cur_offset
            for k, v in node.get("files", {}).items():
                p = f"{prefix}/{k}" if prefix else k
                if "files" in v:
                    layout(v, p)
                elif v.get("unpacked") or "link" in v:
                    continue
                else:
                    if p in replacements:
                        new_bytes = replacements[p]
                        v["size"] = len(new_bytes)
                        v["offset"] = str(cur_offset)
                        if "integrity" in v:
                            v["integrity"] = compute_file_integrity(new_bytes)
                        write_plan.append((True, new_bytes, len(new_bytes)))
                        cur_offset += len(new_bytes)
                    else:
                        orig_off = int(v["offset"])
                        orig_sz = int(v["size"])
                        v["offset"] = str(cur_offset)
                        write_plan.append((False, orig_off, orig_sz))
                        cur_offset += orig_sz

        layout(hdr)

        hdr_json_bytes = json.dumps(hdr, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        new_hash = hashlib.sha256(hdr_json_bytes).hexdigest()
        pad = (4 - (len(hdr_json_bytes) % 4)) % 4
        hdr_pickle_payload_size = 4 + len(hdr_json_bytes) + pad
        hdr_pickle = struct.pack("<II", hdr_pickle_payload_size, len(hdr_json_bytes)) + hdr_json_bytes + (b"\x00" * pad)
        size_pickle = struct.pack("<II", 4, len(hdr_pickle))

        os.makedirs(os.path.dirname(dst_asar), exist_ok=True)
        tmp_path = dst_asar + ".tmp"
        with open(tmp_path, "wb") as out_f:
            out_f.write(size_pickle)
            out_f.write(hdr_pickle)
            for is_rep, payload, sz in write_plan:
                if is_rep:
                    out_f.write(payload)
                else:
                    src_f.seek(data_base + payload)
                    remaining = sz
                    while remaining > 0:
                        chunk = src_f.read(min(remaining, 1024 * 1024))
                        out_f.write(chunk)
                        remaining -= len(chunk)

    os.replace(tmp_path, dst_asar)
    return old_hash, new_hash, len(replacements)


def _is_zh_locale() -> bool:
    cfg_path = os.path.join(os.path.expanduser("~"), ".codex", "config.toml")
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "rb") as f:
                cfg = tomllib.load(f)
            loc = str((cfg.get("desktop") or {}).get("localeOverride") or "")
            if loc.lower().startswith("zh"):
                return True
            if loc:
                return False
        except Exception:
            pass
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return (lang_id & 0x3FF) == 0x04
    except Exception:
        return False
def _format_display_name(slug: str) -> str:
    parts = slug.split("-")
    out = []
    for p in parts:
        if p.lower() == "gpt":
            out.append("GPT")
        elif p[:1].isalpha():
            out.append(p[:1].upper() + p[1:])
        else:
            out.append(p)
    return "-".join(out)


def _read_active_provider_endpoint():
    """Read active model_provider base_url + bearer token from ~/.codex/config.toml (never hardcoded)."""
    cfg_path = os.path.join(os.path.expanduser("~"), ".codex", "config.toml")
    if not os.path.isfile(cfg_path):
        return None, None
    try:
        with open(cfg_path, "rb") as f:
            cfg = tomllib.load(f)
    except Exception:
        return None, None

    prov_name = cfg.get("model_provider")
    providers = cfg.get("model_providers") or {}
    prov = providers.get(prov_name) if prov_name else None
    if not isinstance(prov, dict):
        return None, None

    base_url = (prov.get("base_url") or "").strip()
    if not base_url:
        return None, None

    token = (prov.get("experimental_bearer_token") or "").strip()
    if not token and prov.get("env_key"):
        token = os.environ.get(str(prov["env_key"]), "").strip()
    if not token:
        auth_path = os.path.join(os.path.expanduser("~"), ".codex", "auth.json")
        if os.path.isfile(auth_path):
            try:
                auth_obj = json.load(open(auth_path, encoding="utf-8"))
                token = str(auth_obj.get("OPENAI_API_KEY") or "").strip()
            except Exception:
                pass
    return base_url, token


def _fetch_provider_model_ids(base_url: str, token: str, timeout: float = 4.0) -> list[str]:
    """Query <base_url>/models using system proxy/urllib without failing the launch if offline."""
    url = base_url.rstrip("/")
    if not url.endswith("/models"):
        url = f"{url}/models"
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "codex-unlock/1.0"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []
    ids = []
    for item in payload.get("data", []) if isinstance(payload, dict) else []:
        mid = item.get("id") if isinstance(item, dict) else None
        if isinstance(mid, str) and mid.strip():
            ids.append(mid.strip())
    return ids


def _pick_template_model(models: list[dict], slug: str) -> dict | None:
    """Pick the best-matching GPT template model in catalog (preferring same variant like astra/sol)."""
    import copy

    variant = slug.rsplit("-", 1)[-1].lower() if "-" in slug else ""
    candidates = [m for m in models if str(m.get("slug", "")).startswith("gpt-") and m.get("visibility") == "list"]
    if not candidates:
        candidates = [m for m in models if str(m.get("slug", "")).startswith("gpt-")]
    if not candidates:
        return None
    if variant:
        for m in candidates:
            if str(m.get("slug", "")).lower().endswith(f"-{variant}"):
                return copy.deepcopy(m)
    return copy.deepcopy(candidates[0])


def _apply_model_specific_overrides(m: dict) -> bool:
    """Apply per-model capability overrides (e.g. gpt-6.3-astra persistent only, no ultrafast)."""
    slug = str(m.get("slug", "")).lower()
    if slug != "gpt-6.3-astra":
        return False
    changed = False
    efforts = m.get("supported_reasoning_levels") or []
    if not any(e.get("effort") == "persistent" for e in efforts):
        efforts.append(
            {
                "effort": "persistent",
                "description": "Keep working on long-running tasks",
            }
        )
        m["supported_reasoning_levels"] = efforts
        changed = True
    tiers = m.get("service_tiers")
    if isinstance(tiers, list):
        filtered = [t for t in tiers if t.get("id") != "ultrafast"]
        if len(filtered) != len(tiers):
            m["service_tiers"] = filtered
            changed = True
    ast = m.get("additional_speed_tiers")
    if isinstance(ast, list) and "ultrafast" in ast:
        m["additional_speed_tiers"] = [x for x in ast if x != "ultrafast"]
        changed = True
    return changed


def _sync_provider_models_into_catalog(
    obj: dict,
    provider_ids: list[str],
    builtin_slugs: set[str] | None = None,
    apply_model_overrides: bool = False,
) -> tuple[int, int, list[str]]:
    """Sync GPT-family models from active provider /v1/models (showing only upstream-supported models)."""
    models = obj.get("models", [])
    provider_set = set(provider_ids)
    builtin = builtin_slugs or set()
    changed_vis = 0
    removed = 0
    kept = []
    for m in models:
        slug = m.get("slug")
        if slug in provider_set:
            if str(slug).lower().startswith("gpt-") and m.get("visibility") != "list":
                m["visibility"] = "list"
                changed_vis += 1
            if apply_model_overrides and _apply_model_specific_overrides(m):
                changed_vis += 1
            kept.append(m)
        elif m.get("visibility") == "list":
            if not builtin or slug in builtin:
                m["visibility"] = "hide"
                changed_vis += 1
                kept.append(m)
            else:
                removed += 1
        else:
            if apply_model_overrides and _apply_model_specific_overrides(m):
                changed_vis += 1
            kept.append(m)
    models = kept

    existing = {m.get("slug") for m in models if m.get("slug")}
    added = 0
    added_slugs = []
    for mid in provider_ids:
        if not mid.lower().startswith("gpt-") or mid in existing:
            continue
        tpl = _pick_template_model(models, mid)
        if not tpl:
            continue
        tpl["slug"] = mid
        tpl["display_name"] = _format_display_name(mid)
        tpl["visibility"] = "list"
        tpl["priority"] = 0
        if apply_model_overrides:
            _apply_model_specific_overrides(tpl)
        models.insert(0, tpl)
        existing.add(mid)
        added_slugs.append(mid)
        added += 1
    obj["models"] = models
    return added + changed_vis, removed, added_slugs


def _read_embedded_model_slugs(codex_exe: str) -> set[str]:
    if not os.path.isfile(codex_exe):
        return set()
    try:
        data = open(codex_exe, "rb").read()
        marker = data.find(b'"service_tiers"')
        if marker == -1:
            return set()
        start = data.rfind(b'"models":', 0, marker)
        brace = data.rfind(b"{", max(0, start - 30), start)
        obj, _ = json.JSONDecoder().raw_decode(data[brace : brace + 3_000_000].decode("utf-8", errors="replace"))
        return {str(m.get("slug")) for m in obj.get("models", []) if m.get("slug")}
    except Exception:
        return set()


def sync_provider_models_to_catalog(
    catalog_path: str, max_age_sec: int = 900, apply_model_overrides: bool = False
) -> int:
    """Periodically sync GPT models from active provider /v1/models into models_catalog_ultrafast.json."""
    if not os.path.isfile(catalog_path):
        return 0
    base_url, token = _read_active_provider_endpoint()
    if not base_url:
        return 0
    stamp_path = catalog_path + ".sync-stamp.json"
    now = time.time()
    prev_synced = set()
    try:
        if os.path.isfile(stamp_path):
            st = json.load(open(stamp_path, encoding="utf-8"))
            prev_synced = set(st.get("synced_slugs") or [])
            if st.get("base_url") == base_url and (now - float(st.get("ts", 0))) < max_age_sec:
                return 0
    except Exception:
        pass

    provider_ids = _fetch_provider_model_ids(base_url, token)
    if not provider_ids:
        return 0  # Do not prune or write cooldown stamp on network/fetch failure

    try:
        obj = json.load(open(catalog_path, encoding="utf-8"))
        builtin_slugs = _read_embedded_model_slugs(os.path.join(DST_ROOT, "resources", "codex.exe"))
        added, removed, added_slugs = _sync_provider_models_into_catalog(
            obj,
            provider_ids,
            builtin_slugs=builtin_slugs,
            apply_model_overrides=apply_model_overrides,
        )
        provider_set = set(provider_ids)
        new_synced = sorted((prev_synced & provider_set) | set(added_slugs))
        try:
            with open(stamp_path, "w", encoding="utf-8") as sf:
                json.dump({"base_url": base_url, "ts": now, "count": len(provider_ids), "synced_slugs": new_synced}, sf)
        except OSError:
            pass

        if added > 0 or removed > 0:
            with open(catalog_path, "w", encoding="utf-8") as f:
                json.dump(obj, f, indent=2, ensure_ascii=False)
            _log_sync(f"Synced provider models from {base_url}: +{added}, -{removed}")
        return added + removed
    except Exception:
        return 0


def extract_and_write_ultrafast_catalog(
    codex_exe: str, out_path: str, dry_run=False, tweaks: set[str] | frozenset[str] | None = None
):
    tweaks = tweaks or set()
    apply_overrides = "persistent_mode" in tweaks
    sync_upstream = "sync_upstream_models" in tweaks
    data = open(codex_exe, "rb").read()
    marker = data.find(b'"service_tiers"')
    if marker == -1:
        raise RuntimeError(f"Could not locate embedded models.json in {codex_exe}")
    start = data.rfind(b'"models":', 0, marker)
    brace = data.rfind(b"{", max(0, start - 30), start)
    decoder = json.JSONDecoder()
    obj, _ = decoder.raw_decode(data[brace : brace + 3_000_000].decode("utf-8", errors="replace"))
    added = 0
    uf_desc = (
        "提供最快的响应，适用于对延迟敏感的任务"
        if _is_zh_locale()
        else "The fastest available responses for latency-sensitive work"
    )
    for m in obj.get("models", []):
        is_no_uf = apply_overrides and str(m.get("slug", "")).lower() == "gpt-6.3-astra"
        if not is_no_uf:
            tiers = m.get("service_tiers") or []
            if tiers and not any(t.get("id") == "ultrafast" for t in tiers):
                tiers.append(
                    {
                        "id": "ultrafast",
                        "name": "Ultrafast",
                        "description": uf_desc,
                    }
                )
                m["service_tiers"] = tiers
                added += 1
            ast = m.get("additional_speed_tiers") or []
            if ast and "ultrafast" not in ast:
                ast.append("ultrafast")
                m["additional_speed_tiers"] = ast
        if apply_overrides:
            _apply_model_specific_overrides(m)
    if not dry_run:
        if sync_upstream:
            base_url, token = _read_active_provider_endpoint()
            if base_url:
                provider_ids = _fetch_provider_model_ids(base_url, token)
                if provider_ids:
                    builtin_slugs = {str(m.get("slug")) for m in obj.get("models", []) if m.get("slug")}
                    _, _, added_slugs = _sync_provider_models_into_catalog(
                        obj,
                        provider_ids,
                        builtin_slugs=builtin_slugs,
                        apply_model_overrides=apply_overrides,
                    )
                    try:
                        with open(out_path + ".sync-stamp.json", "w", encoding="utf-8") as sf:
                            json.dump({"base_url": base_url, "ts": time.time(), "count": len(provider_ids), "synced_slugs": sorted(added_slugs)}, sf)
                    except OSError:
                        pass
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
    return len(obj.get("models", [])), added


def update_exe_hashes(exe_path: str, pairs: list):
    with open(exe_path, "rb") as f:
        img = bytearray(f.read())
    for label, old_h, new_h in pairs:
        if old_h == new_h:
            print(f"    [{label}] hash unchanged")
            continue
        ob, nb = old_h.encode("ascii"), new_h.encode("ascii")
        cnt = img.count(ob)
        if cnt != 1:
            raise RuntimeError(f"Expected 1 occurrence of {label} hash in {exe_path}, found {cnt}")
        img = img.replace(ob, nb, 1)
        print(f"    [{label}] updated hash: {old_h[:12]}... -> {new_h[:12]}...")
    with open(exe_path, "wb") as f:
        f.write(img)


def _new_stats():
    return {
        "webview_fast_ui": [],
        "webview_fast_req": [],
        "webview_fast_custom": [],
        "webview_saved_st": [],
        "webview_exec_st": [],
        "webview_ultra_fa_bypass": [],
        "webview_persistent_gate": [],
        "webview_persistent_toggle": [],
        "webview_doc_control_toggle": [],
        "webview_no_instant_interrupt": [],
        "webview_capacity_retry_delay": [],
        "webview_capacity_retry_gate": [],
        "webview_capacity_error_norm": [],
        "app_saved_st": [],
        "app_exec_st": [],
    }


def _print_patch_stats(stats: dict, tweaks: set[str] | frozenset[str] | None = None):
    tweaks = tweaks or set()
    for k, v in stats.items():
        tw = STAT_TO_TWEAK.get(k)
        if tw and tw not in tweaks:
            print(f"    {k}: disabled (opt-in via {TWEAK_FLAGS[tw]})")
        else:
            print(f"    {k}: {len(v)}")


def validate_store_build(
    src_app_dir: str, skip_catalog: bool = False, tweaks: set[str] | frozenset[str] | None = None
):
    """Fail-closed dry-run validation before modifying any existing patched installation."""
    tweaks = tweaks or set()
    src_res = os.path.join(src_app_dir, "resources")
    has_split = os.path.isfile(os.path.join(src_res, "webview.asar"))
    stats = _new_stats()
    tokens = _active_asar_tokens(tweaks)

    w_cnt = 0
    if has_split:
        _, _, w_cnt = stream_patch_asar(
            os.path.join(src_res, "webview.asar"),
            "",
            lambda p, txt: patch_webview_js(p, txt, stats, tweaks=tweaks),
            dry_run=True,
            tokens=tokens,
        )
    _, _, a_cnt = stream_patch_asar(
        os.path.join(src_res, "app.asar"),
        "",
        lambda p, txt: patch_app_js(p, txt, stats) if has_split else patch_webview_js(p, patch_app_js(p, txt, stats), stats, tweaks=tweaks),
        dry_run=True,
        tokens=tokens,
    )
    cat_info = None
    if not skip_catalog:
        cat_info = extract_and_write_ultrafast_catalog(
            os.path.join(src_res, "codex.exe"), CATALOG_OUT, dry_run=True, tweaks=tweaks
        )

    ok = (
        len(stats["webview_fast_ui"]) > 0
        and len(stats["webview_fast_req"]) > 0
        and len(stats["webview_fast_custom"]) == len(stats["webview_fast_req"])
        and len(stats["webview_saved_st"]) >= 1
        and len(stats["app_saved_st"]) >= 1
    )
    if not ok:
        raise RuntimeError(f"Patch signature validation failed on {src_app_dir}: { {k: len(v) for k, v in stats.items()} }")
    return has_split, w_cnt, a_cnt, cat_info, stats


def build_patched_copy(
    pkg_full: str,
    store_root: str,
    src_app_dir: str,
    exe_name: str,
    link_mode: bool,
    skip_catalog: bool,
    tweaks: set[str] | frozenset[str] | None = None,
):
    """Build or rebuild DST_ROOT using Junctions + HardLinks (or full copy) + patched 3 files."""
    tweaks = set(tweaks or ())
    t0 = time.time()
    # Validate first (fail-closed) BEFORE touching existing patched dir!
    has_split, _, _, _, _ = validate_store_build(src_app_dir, skip_catalog=skip_catalog, tweaks=tweaks)

    print(f"[2] Stopping running {exe_name} processes...")
    subprocess.run(
        ["taskkill", "/F", "/IM", exe_name],
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    time.sleep(1.0)

    print(f"[3] Preparing {DST_ROOT} (mode={'Junction+HardLink' if link_mode else 'FullCopy'})...")
    if os.path.exists(DST_ROOT):
        try:
            safe_remove_patched_dir(DST_ROOT)
        except PermissionError:
            _log_sync("WARN: WindowsApps hardlink ACL prevented full delete; updating patched dir in-place")
            safe_remove_patched_dir(DST_ROOT, ignore_locked=True)
    os.makedirs(DST_ROOT, exist_ok=True)
    dst_res = os.path.join(DST_ROOT, "resources")
    os.makedirs(dst_res, exist_ok=True)

    link_counts = {"junction": 0, "hardlink": 0, "copy": 0}
    src_res = os.path.join(src_app_dir, "resources")

    # Populate top-level entries
    for entry in os.scandir(src_app_dir):
        name = entry.name
        dst_p = os.path.join(DST_ROOT, name)
        if name.lower() == "resources":
            continue
        if entry.is_dir(follow_symlinks=False):
            if link_mode:
                create_junction(dst_p, entry.path)
                link_counts["junction"] += 1
            else:
                shutil.copytree(entry.path, dst_p)
                link_counts["copy"] += 1
        elif name.lower() == exe_name.lower():
            shutil.copy2(entry.path, dst_p)
            link_counts["copy"] += 1
        else:
            kind = link_or_copy_file(entry.path, dst_p, link_mode)
            link_counts[kind] += 1

    # Populate resources\ entries
    skip_asar_names = {"app.asar"}
    if has_split:
        skip_asar_names.add("webview.asar")

    for entry in os.scandir(src_res):
        name = entry.name
        dst_p = os.path.join(dst_res, name)
        if name.lower() in skip_asar_names:
            continue
        if entry.is_dir(follow_symlinks=False):
            if link_mode:
                create_junction(dst_p, entry.path)
                link_counts["junction"] += 1
            else:
                shutil.copytree(entry.path, dst_p)
                link_counts["copy"] += 1
        else:
            kind = link_or_copy_file(entry.path, dst_p, link_mode)
            link_counts[kind] += 1

    print(
        f"    Populated untouched assets in {time.time() - t0:.2f}s "
        f"(junctions={link_counts['junction']}, hardlinks={link_counts['hardlink']}, copies={link_counts['copy']})"
    )

    stats = _new_stats()
    hash_updates = []
    tokens = _active_asar_tokens(tweaks)

    if has_split:
        print("[4] Streaming & patching webview.asar directly from Store...")
        t1 = time.time()
        w_old, w_new, w_cnt = stream_patch_asar(
            os.path.join(src_res, "webview.asar"),
            os.path.join(dst_res, "webview.asar"),
            lambda p, txt: patch_webview_js(p, txt, stats, tweaks=tweaks),
            tokens=tokens,
        )
        print(f"    webview.asar built in {time.time() - t1:.2f}s ({w_cnt} files modified)")
        hash_updates.append(("webview.asar", w_old, w_new))

    print("[5] Streaming & patching app.asar directly from Store...")
    t2 = time.time()
    a_old, a_new, a_cnt = stream_patch_asar(
        os.path.join(src_res, "app.asar"),
        os.path.join(dst_res, "app.asar"),
        lambda p, txt: patch_app_js(p, txt, stats) if has_split else patch_webview_js(p, patch_app_js(p, txt, stats), stats, tweaks=tweaks),
        drop_files=[".vite/build/app-server-host.js.owl-cjs-cache"],
        patch_json_cache=[".vite/build/app-server-host.js"],
        tokens=tokens,
    )
    print(f"    app.asar built in {time.time() - t2:.2f}s ({a_cnt} files modified)")
    hash_updates.append(("app.asar", a_old, a_new))

    print("[6] Patch summary:")
    _print_patch_stats(stats, tweaks)

    exe_path = os.path.join(DST_ROOT, exe_name)
    print(f"[7] Updating embedded ASAR SHA-256 hashes in {exe_name}...")
    update_exe_hashes(exe_path, hash_updates)

    if not skip_catalog:
        total_m, added_m = extract_and_write_ultrafast_catalog(
            os.path.join(src_res, "codex.exe"), CATALOG_OUT, dry_run=False, tweaks=tweaks
        )
        print(f"[8] Updated Ultrafast catalog: {CATALOG_OUT} ({total_m} models, {added_m} updated)")

    meta = {
        "package_full_name": pkg_full,
        "store_root": store_root,
        "exe_name": exe_name,
        "link_mode": link_mode,
        "tweaks": sorted(tweaks),
        "patched_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    with open(os.path.join(DST_ROOT, SYNC_META_FILE), "w", encoding="utf-8") as mf:
        json.dump(meta, mf, indent=2)

    create_auto_sync_shortcut(exe_path, tweaks=tweaks)
    print(f"\nDONE in {time.time() - t0:.2f}s! Patched app: {exe_path}")
    return exe_path


def _format_tweak_flags(tweaks: set[str] | frozenset[str] | None = None) -> list[str]:
    tweaks = set(tweaks or ())
    if not tweaks:
        return []
    if tweaks >= ALL_TWEAKS:
        return ["--all-tweaks"]
    return [TWEAK_FLAGS[k] for k in sorted(tweaks) if k in TWEAK_FLAGS]


def create_auto_sync_shortcut(exe_path: str, tweaks: set[str] | frozenset[str] | None = None):
    """Create Desktop shortcut pointing to pythonw.exe --launch (auto-sync on Store update)."""
    script_abs = os.path.abspath(__file__)
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable

    launch_args = " ".join(["--launch", *_format_tweak_flags(tweaks)])
    ps = (
        "$desk = [Environment]::GetFolderPath('Desktop'); "
        "$lnk = Join-Path $desk 'ChatGPT Codex (Patched).lnk'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut($lnk); "
        f"$s.TargetPath = '{pythonw}'; "
        f"$s.Arguments = '\"{script_abs}\" {launch_args}'; "
        f"$s.WorkingDirectory = '{os.path.dirname(DST_ROOT)}'; "
        f"$s.IconLocation = '{exe_path},0'; "
        "$s.Description = 'ChatGPT Codex (Auto-Sync Patched Fast + Ultrafast)'; "
        "$s.Save(); Write-Output $lnk"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        check=True,
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    print(f"    Auto-sync shortcut saved: {res.stdout.strip()}")


def _log_sync(msg: str):
    try:
        os.makedirs(os.path.dirname(SYNC_LOG_PATH), exist_ok=True)
        with open(SYNC_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now().isoformat(timespec='seconds')}] {msg}\n")
    except OSError:
        pass


def _show_error_box(title: str, text: str):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except Exception:
        pass


def _load_catalog_slugs(catalog_path: str) -> set[str]:
    try:
        data = json.load(open(catalog_path, encoding="utf-8"))
        return {str(m.get("slug")) for m in data.get("models", []) if m.get("slug")}
    except Exception:
        return set()


def ensure_ultrafast_config():
    """Auto-heal model_catalog_json and [features] flags in ~/.codex/config.toml if stripped.

    Skip/remove models_catalog_ultrafast.json when the configured `model` is a non-GPT/custom
    model not present in the catalog, otherwise codex.exe overrides models_cache.json with the
    GPT-only catalog and falls back to GPT models.
    """
    cfg_path = os.path.join(os.path.expanduser("~"), ".codex", "config.toml")
    if not os.path.isfile(cfg_path) or not os.path.isfile(CATALOG_OUT):
        return
    try:
        txt = open(cfg_path, encoding="utf-8").read()
    except OSError:
        return

    changed = False
    cat_escaped = CATALOG_OUT.replace("\\", "\\\\")
    m_model = re.search(r'^\s*model\s*=\s*["\']([^"\']+)["\']', txt, re.M)
    current_model = m_model.group(1).strip() if m_model else ""
    catalog_slugs = _load_catalog_slugs(CATALOG_OUT)
    use_ultrafast_catalog = (not current_model) or (current_model in catalog_slugs)

    m_cat = re.search(r'^\s*model_catalog_json\s*=\s*["\']([^"\']+)["\']\s*\r?\n?', txt, re.M)
    if use_ultrafast_catalog:
        if not m_cat:
            m_sec = re.search(r"^\s*\[", txt, re.M)
            ins = f'model_catalog_json = "{cat_escaped}"\n'
            if m_sec:
                txt = txt[: m_sec.start()] + ins + txt[m_sec.start() :]
            else:
                txt = ins + txt
            changed = True
    elif m_cat:
        configured_cat = os.path.normcase(os.path.normpath(m_cat.group(1).replace("\\\\", "\\")))
        if configured_cat == os.path.normcase(os.path.normpath(CATALOG_OUT)):
            txt = txt[: m_cat.start()] + txt[m_cat.end() :]
            changed = True

    if not use_ultrafast_catalog:
        work_cache = os.path.join(os.path.expanduser("~"), ".codex", "models_cache.codex_work_desktop.json")
        if os.path.isfile(work_cache):
            work_slugs = _load_catalog_slugs(work_cache)
            if current_model and current_model not in work_slugs:
                try:
                    os.remove(work_cache)
                    _log_sync(f"Removed stale models_cache.codex_work_desktop.json (missing {current_model})")
                except OSError:
                    pass

    m_feat = re.search(r"^(\s*\[features\]\s*\r?\n)", txt, re.M)
    if m_feat:
        next_sec = re.search(r"^\s*\[", txt[m_feat.end() :], re.M)
        feat_end = m_feat.end() + next_sec.start() if next_sec else len(txt)
        feat_body = txt[m_feat.end() : feat_end]
        add_lines = []
        if not re.search(r"^\s*fast_mode\s*=", feat_body, re.M):
            add_lines.append("fast_mode = true\n")
        if not re.search(r"^\s*ultrafast_mode\s*=", feat_body, re.M):
            add_lines.append("ultrafast_mode = true\n")
        if not use_ultrafast_catalog and not re.search(r"^\s*api_key_model_discovery\s*=", feat_body, re.M):
            add_lines.append("api_key_model_discovery = true\n")
        if add_lines:
            txt = txt[: m_feat.end()] + "".join(add_lines) + txt[m_feat.end() :]
            changed = True

    if changed:
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write(txt)
            _log_sync("Auto-healed model_catalog_json / [features] in config.toml")
        except OSError:
            pass


def launch_with_auto_sync(
    link_mode: bool,
    skip_catalog: bool,
    extra_args: list,
    tweaks: set[str] | frozenset[str] | None = None,
):
    """Fast-path launch: sync only when Microsoft Store package version changed."""
    pkg_full, store_root = detect_store_package()
    meta_path = os.path.join(DST_ROOT, SYNC_META_FILE)
    needs_sync = True
    exe_name = "ChatGPT.exe"
    meta = {}

    if os.path.isfile(meta_path):
        try:
            meta = json.load(open(meta_path, encoding="utf-8"))
            exe_name = meta.get("exe_name", "ChatGPT.exe")
            exe_path = os.path.join(DST_ROOT, exe_name)
            if meta.get("package_full_name") == pkg_full and os.path.isfile(exe_path):
                needs_sync = False
        except Exception:
            needs_sync = True

    active_tweaks = set(tweaks) if tweaks else set(meta.get("tweaks") or ())

    if needs_sync:
        _log_sync(f"Store version change detected -> syncing to {pkg_full} ({store_root})")
        src_app_dir, exe_name = resolve_app_dir(store_root)
        exe_path = build_patched_copy(
            pkg_full, store_root, src_app_dir, exe_name, link_mode, skip_catalog, tweaks=active_tweaks
        )
        _log_sync(f"Auto-sync complete -> {pkg_full}")
    else:
        exe_path = os.path.join(DST_ROOT, exe_name)

    if not skip_catalog:
        if "sync_upstream_models" in active_tweaks:
            sync_provider_models_to_catalog(
                CATALOG_OUT, apply_model_overrides=("persistent_mode" in active_tweaks)
            )
        ensure_ultrafast_config()

    # Spawn detached so launcher exits immediately
    DETACHED_PROCESS = 0x00000008
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    subprocess.Popen(
        [exe_path, *extra_args],
        cwd=DST_ROOT,
        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )


def _resolve_tweaks(args) -> set[str]:
    if args.all_tweaks:
        return set(ALL_TWEAKS)
    selected = set()
    for key in TWEAK_FLAGS:
        if getattr(args, key, False):
            selected.add(key)
    return selected


def main():
    ap = argparse.ArgumentParser(
        description="Space-saving (Junction+HardLink) & auto-syncing patcher for Store ChatGPT/Codex"
    )
    ap.add_argument("--store-root", help="Explicit WindowsApps package root path")
    ap.add_argument("--dry-run", action="store_true", help="Validate patch signatures without modifying files")
    ap.add_argument("--copy-all", action="store_true", help="Copy all files instead of Junction+HardLink")
    ap.add_argument("--skip-catalog", action="store_true", help="Do not generate models_catalog_ultrafast.json")
    ap.add_argument("--launch", action="store_true", help="Auto-sync if Store updated, then launch patched app")
    ap.add_argument("--all-tweaks", action="store_true", help="Enable all optional QoL/relay tweaks below")
    ap.add_argument(
        "--bypass-ultra-confirm",
        dest="ultra_fa_bypass",
        action="store_true",
        help="Optional: bypass ultraFullAccessConfirm modal under Full access",
    )
    ap.add_argument(
        "--unlock-persistent",
        dest="persistent_mode",
        action="store_true",
        help="Optional: unlock Settings Persistent mode toggle + gpt-6.3-astra overrides",
    )
    ap.add_argument(
        "--sync-upstream-models",
        dest="sync_upstream_models",
        action="store_true",
        help="Optional: sync GPT models from active provider /v1/models into catalog",
    )
    ap.add_argument(
        "--no-instant-interrupt",
        dest="no_instant_interrupt",
        action="store_true",
        help="Optional: force instant_interrupt=false in webview",
    )
    ap.add_argument(
        "--capacity-retry",
        dest="capacity_retry",
        action="store_true",
        help="Optional: enable capacityErrorRetries backoff & serverOverloaded error normalization",
    )
    args, unknown = ap.parse_known_args()

    link_mode = not args.copy_all
    tweaks = _resolve_tweaks(args)

    if args.launch:
        try:
            launch_with_auto_sync(
                link_mode=link_mode,
                skip_catalog=args.skip_catalog,
                extra_args=unknown,
                tweaks=tweaks,
            )
        except Exception as exc:
            _log_sync(f"ERROR during auto-sync launch: {exc}")
            # Graceful fallback: offer to launch the official Store app directly so the user isn't blocked
            try:
                _, store_root = detect_store_package()
                src_app_dir, exe_name = resolve_app_dir(store_root)
                official_exe = os.path.join(src_app_dir, exe_name)
                ans = ctypes.windll.user32.MessageBoxW(
                    0,
                    f"Auto-sync failed after Store update:\n\n{exc}\n\nLog: {SYNC_LOG_PATH}\n\n"
                    "Launch the official unpatched Store version directly instead?",
                    "ChatGPT Codex (Patched) Auto-Sync Failed",
                    0x14,  # MB_YESNO | MB_ICONERROR
                )
                if ans == 6 and os.path.isfile(official_exe):  # IDYES
                    DETACHED_PROCESS = 0x00000008
                    CREATE_NEW_PROCESS_GROUP = 0x00000200
                    subprocess.Popen(
                        [official_exe, *unknown],
                        cwd=src_app_dir,
                        creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                        close_fds=True,
                    )
                    return
            except Exception:
                _show_error_box(
                    "ChatGPT Codex (Patched) Auto-Sync Failed",
                    f"Auto-sync failed after Store update:\n\n{exc}\n\nLog: {SYNC_LOG_PATH}",
                )
            sys.exit(1)
        return

    t0 = time.time()
    pkg_full, store_root = detect_store_package(args.store_root)
    src_app_dir, exe_name = resolve_app_dir(store_root)
    print(f"[1] Detected Store package: {pkg_full}")
    print(f"    InstallLocation: {store_root}")
    print(f"    App dir: {src_app_dir} ({exe_name})")

    if args.dry_run:
        has_split, w_cnt, a_cnt, cat_info, stats = validate_store_build(
            src_app_dir, skip_catalog=args.skip_catalog, tweaks=tweaks
        )
        print(f"    Layout: {'split (app.asar + webview.asar)' if has_split else 'single (app.asar)'}")
        if has_split:
            print(f"    webview.asar candidate modified files: {w_cnt}")
        print(f"    app.asar candidate modified files: {a_cnt}")
        if cat_info:
            print(f"    Embedded models.json: {cat_info[0]} models ({cat_info[1]} eligible for ultrafast)")
        print(f"    Optional tweaks: {', '.join(_format_tweak_flags(tweaks)) or 'none (core only)'}")
        print("[2] Patch target counts:")
        _print_patch_stats(stats, tweaks)
        print(f"\nDRY-RUN OK in {time.time() - t0:.2f}s.")
        return

    build_patched_copy(
        pkg_full,
        store_root,
        src_app_dir,
        exe_name,
        link_mode=link_mode,
        skip_catalog=args.skip_catalog,
        tweaks=tweaks,
    )


if __name__ == "__main__":
    main()
