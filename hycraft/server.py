# -*- coding: utf-8 -*-
"""本地 HTTP 服务：静态页面 + JSON API（供 WebView2 / 浏览器前端调用）。"""
from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlparse

from . import accounts as acc_mod
from . import config, launch, mcdata, mcpath, mojang, mods as mods_mod, resourcepacks as rp_mod, shaders as sh_mod, versions
from .tasks import TASKS

def _resource_root() -> Path:
    # PyInstaller 单文件模式下资源解压到 sys._MEIPASS
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


WEB_DIR = _resource_root() / "web"

TOKEN = ""
SERVER_URL = ""
EMBEDDED_OPENER: Optional[Callable[[str, str], bool]] = None
BROWSER_OPENER: Optional[Callable[[str], None]] = None
DEVTOOLS_OPENER: Optional[Callable[[], bool]] = None
EGG_OPENER: Optional[Callable[[], Dict[str, Any]]] = None
EGG_STOPPER: Optional[Callable[[], None]] = None
LINKS: Dict[str, tuple] = {
    "website": ("https://huyxa.pages.dev/", "HyCraft 官网"),
    "github": ("https://github.com/rmjcwdf49f-ux/HyCraftLauncher", "HyCraftLauncher · GitHub"),
}


def configure_window_hooks(embedded: Optional[Callable[[str, str], bool]] = None,
                           browser: Optional[Callable[[str], None]] = None,
                           devtools: Optional[Callable[[], bool]] = None,
                           egg: Optional[Callable[[], Dict[str, Any]]] = None,
                           egg_stop: Optional[Callable[[], None]] = None) -> None:
    global EMBEDDED_OPENER, BROWSER_OPENER, DEVTOOLS_OPENER, EGG_OPENER, EGG_STOPPER
    if embedded is not None:
        EMBEDDED_OPENER = embedded
    if browser is not None:
        BROWSER_OPENER = browser
    if devtools is not None:
        DEVTOOLS_OPENER = devtools
    if egg is not None:
        EGG_OPENER = egg
    if egg_stop is not None:
        EGG_STOPPER = egg_stop


# 多开：每个启动实例独立保存 PID / 日志 / 状态；同一版本也可以同时启动多个实例
LAUNCH_INSTANCES: Dict[int, Dict[str, Any]] = {}
_launch_seq = 0
_launch_lock = threading.RLock()
_CLOSE_SCHEDULED = False

# 兼容旧代码/旧状态字段：保留一个聚合字典
LAUNCH_STATE: Dict[str, Any] = {
    "running": False, "version": "", "pid": 0, "startedAt": 0, "logs": [],
    "logFile": "", "account": "", "error": "", "exitCode": None,
}


def _public_instance(inst: Dict[str, Any], with_logs: bool = False) -> Dict[str, Any]:
    d = {
        "iid": inst.get("iid", 0),
        "version": inst.get("version", ""),
        "root": inst.get("root", ""),
        "key": inst.get("key", ""),
        "running": bool(inst.get("running")),
        "status": inst.get("status", ""),
        "pid": inst.get("pid", 0),
        "startedAt": inst.get("startedAt", 0),
        "endedAt": inst.get("endedAt", 0),
        "logFile": inst.get("logFile", ""),
        "account": inst.get("account", ""),
        "error": inst.get("error", ""),
        "exitCode": inst.get("exitCode"),
        "world": inst.get("world", ""),
        "server": inst.get("server", ""),
    }
    if with_logs:
        d["logs"] = list(inst.get("logs") or [])[-300:]
    return d


def _launch_snapshot(iid: Optional[int] = None, with_logs: bool = False) -> Dict[str, Any]:
    with _launch_lock:
        insts = list(LAUNCH_INSTANCES.values())
        running = [x for x in insts if x.get("running")]
        target = None
        if iid is not None:
            try:
                target = LAUNCH_INSTANCES.get(int(iid))
            except Exception:
                target = None
        if target is None:
            target = running[-1] if running else (insts[-1] if insts else None)
        snap: Dict[str, Any] = {
            "running": bool(running),
            "count": len(running),
            "iid": target.get("iid", 0) if target else 0,
            "version": target.get("version", "") if target else "",
            "pid": target.get("pid", 0) if target else 0,
            "startedAt": target.get("startedAt", 0) if target else 0,
            "logFile": target.get("logFile", "") if target else "",
            "account": target.get("account", "") if target else "",
            "error": target.get("error", "") if target else "",
            "exitCode": target.get("exitCode") if target else None,
            "instances": [_public_instance(x, with_logs=False) for x in insts],
        }
        if with_logs:
            snap["logs"] = list(target.get("logs") or [])[-300:] if target else []
        return snap


def _log_launch(msg: str, iid: Optional[int] = None) -> None:
    with _launch_lock:
        inst = LAUNCH_INSTANCES.get(int(iid)) if iid is not None else None
        if inst is None and LAUNCH_INSTANCES:
            inst = list(LAUNCH_INSTANCES.values())[-1]
        if inst is not None:
            inst["logs"].append(msg)
            if len(inst["logs"]) > 600:
                del inst["logs"][:200]


# ------------------------------------------------------------------ 工具
def _pick_path(mode: str, title: str = "选择", initial: str = "") -> str:
    # 首选 Windows 原生 IFileOpenDialog（归属到启动器窗口，必定弹在最前面）
    try:
        from . import native_dialog

        r = native_dialog.pick(mode, title, initial,
                               "版本压缩包 (*.zip)|*.zip" if mode == "zip" else "")
        if r is not None:
            return r
    except Exception:
        pass
    # 回退：tkinter 子进程（不用 CREATE_NO_WINDOW，避免子进程没有桌面交互）

    if mode == "zip":
        mode = "file"
    if getattr(sys, "frozen", False):
        # 打包后的 EXE 不能再用 python -c，改走 main.py --pick-dialog
        tmp = Path(os.environ.get("TEMP") or str(config.app_dir())) / f"hycraft-pick-{os.getpid()}-{time.time_ns()}.txt"
        try:
            flags = 0x00000008 if os.name == "nt" else 0
            subprocess.run([sys.executable, "--pick-dialog", mode, title, str(tmp)],
                           timeout=600, creationflags=flags)
            return tmp.read_text("utf-8").strip() if tmp.exists() else ""
        except Exception:
            return ""
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
    py = sys.executable
    code = (
        "import tkinter as tk\n"
        "from tkinter import filedialog\n"
        "r = tk.Tk(); r.withdraw()\n"
        "r.wm_attributes('-topmost', 1)\n"
        "r.update(); r.focus_force()\n"
        f"p = filedialog.askdirectory(title={title!r}) if {mode!r} == 'folder' "
        f"else filedialog.askopenfilename(title={title!r}, filetypes=[('zip', '*.zip'), ('all', '*.*')])\n"
        "print(p or '')\n"
    )
    try:
        flags = 0x00000008 if os.name == "nt" else 0  # DETACHED_PROCESS：给子进程一个独立控制台/桌面
        out = subprocess.run([py, "-c", code], capture_output=True, text=True, timeout=600,
                             encoding="utf-8", errors="ignore", creationflags=flags)
        return (out.stdout or "").strip().splitlines()[-1] if out.stdout.strip() else ""
    except Exception:
        return ""


def open_settings_window() -> Dict[str, Any]:
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--settings"]
        cwd = str(config.app_dir())
    else:
        cmd = [sys.executable, "-m", "hycraft.native_settings"]
        cwd = str(WEB_DIR.parent)
    subprocess.Popen(cmd, cwd=cwd,
                     creationflags=0x00000008 if os.name == "nt" else 0)  # DETACHED_PROCESS
    return {"ok": True}


# ------------------------------------------------------------------ states
def build_state() -> Dict[str, Any]:
    cfg = config.load_config()
    root = mcpath.resolve_mc_folder(cfg)
    try:
        vlist = []
        seen_dirs = set()
        for r in mcpath.list_mc_folders(cfg):
            rv = versions.scan_versions(r)
            for v in rv:
                v["root"] = str(r)
                v["key"] = f"{r}|{v['id']}"
                try:
                    if v.get("dir"):
                        seen_dirs.add(str(Path(v["dir"]).resolve()).lower())
                except Exception:
                    pass
            vlist.extend(rv)
        # 反编译版 / 无反编译工作区：原目录直接登记为虚拟版本，不生成 json、不复制、不迁移
        for raw in (cfg.get("decompiledFolders") or []):
            try:
                fp = Path(raw).resolve()
                if not fp.is_dir():
                    continue
                key_dir = str(fp).lower()
                if key_dir in seen_dirs:
                    continue
                ent = versions.decompiled_project_entry(fp)
                vlist.append(ent)
                seen_dirs.add(key_dir)
            except Exception:
                continue
    except Exception:
        vlist = []
    javas = []
    try:
        javas = launch.scan_javas()[:8]
    except Exception:
        pass
    acc = acc_mod.selected_account()
    if acc and acc.get("type") == "littleskin" and not acc.get("skin"):
        threading.Thread(target=acc_mod.backfill_skin, args=(acc,), daemon=True).start()
    return {
        "ok": True,
        "app": {"name": config.APP_DISPLAY, "version": config.APP_VERSION},
        "config": cfg,
        "mcFolder": str(root),
        "mcFolders": [str(r) for r in mcpath.list_mc_folders(cfg)],
        "folders": mcpath.candidate_folders()[:6],
        "versions": vlist,
        "accounts": [acc_mod.public_account(a) for a in config.load_accounts().get("list", [])],
        "account": acc_mod.public_account(acc),
        "javas": javas,
        "ram": launch.total_ram_mb(),
        "bedrock": launch.detect_bedrock_state(),
        "launch": _launch_snapshot(with_logs=False),
        "themes": config.theme_meta(),
        "xmsClientIdSet": bool(cfg.get("msClientId")),
    }


def launch_java_async(vid: str, root: Optional[str] = None,
                      opts: Optional[Dict[str, Any]] = None,
                      key: Optional[str] = None) -> Dict[str, Any]:
    global _launch_seq, _CLOSE_SCHEDULED
    if not vid:
        raise ValueError("请先选择一个版本")
    cfg = config.load_config()
    try:
        root_path = Path(root) if root and Path(root).is_dir() else mcpath.resolve_mc_folder(cfg)
    except Exception:
        root_path = mcpath.resolve_mc_folder(cfg)
    norm_root = mcpath.normalize_root(str(root_path))
    opts = dict(opts or {})
    iid = 0
    with _launch_lock:
        _launch_seq += 1
        iid = _launch_seq
        inst = {
            "iid": iid, "version": vid, "root": norm_root,
            "key": key or f"{norm_root}|{vid}",
            "running": True, "status": "starting", "pid": 0,
            "startedAt": time.time(), "endedAt": 0,
            "logs": [], "logFile": "", "account": "", "error": "", "exitCode": None,
            "world": str(opts.get("world") or ""), "server": str(opts.get("server") or ""),
        }
        LAUNCH_INSTANCES[iid] = inst
        # 清理过旧已结束实例，避免无限增长
        ended = [x for x in LAUNCH_INSTANCES.values() if not x.get("running")]
        if len(ended) > 12:
            for old in ended[:len(ended) - 12]:
                LAUNCH_INSTANCES.pop(old.get("iid"), None)
    target_label = f"{vid}（直接进入世界 {opts.get('world')}）" if opts.get("world") else (
        f"{vid}（连接服务器 {opts.get('server')}）" if opts.get("server") else vid)
    _log_launch(f"准备启动 {target_label} …", iid)

    def on_exit(code: int):
        with _launch_lock:
            if iid in LAUNCH_INSTANCES:
                LAUNCH_INSTANCES[iid]["running"] = False
                LAUNCH_INSTANCES[iid]["exitCode"] = code
                if LAUNCH_INSTANCES[iid].get("status") != "error":
                    LAUNCH_INSTANCES[iid]["status"] = "exited"
                LAUNCH_INSTANCES[iid]["endedAt"] = time.time()

    def runner():
        global _CLOSE_SCHEDULED
        try:
            res = launch.launch_java(cfg, vid, on_log=lambda m: _log_launch(m, iid),
                                     on_exit=on_exit, root=root_path, launch_opts=opts)
            with _launch_lock:
                if iid in LAUNCH_INSTANCES:
                    etc = LAUNCH_INSTANCES[iid]
                    etc["pid"] = res.get("pid", 0)
                    etc["logFile"] = res.get("logFile", "")
                    etc["account"] = res.get("account", "")
                    if etc.get("running"):
                        etc["status"] = "running"
            if cfg.get("closeAfterLaunch") and not _CLOSE_SCHEDULED:
                _CLOSE_SCHEDULED = True
                threading.Timer(2.5, lambda: os._exit(0)).start()
        except Exception as e:  # noqa: BLE001
            with _launch_lock:
                if iid in LAUNCH_INSTANCES:
                    etc = LAUNCH_INSTANCES[iid]
                    etc["running"] = False
                    etc["status"] = "error"
                    etc["error"] = str(e)
                    etc["endedAt"] = time.time()
            _log_launch(f"启动失败：{e}", iid)

    threading.Thread(target=runner, daemon=True).start()
    return {"ok": True, "iid": iid, "version": vid, "root": norm_root,
            "key": key or f"{norm_root}|{vid}"}


# ------------------------------------------------------------------ 处理表
def _root_from(p: Dict[str, Any], cfg: Dict[str, Any]) -> Path:
    raw = p.get("root") or ""
    if raw:
        try:
            r = Path(raw)
            if r.is_dir():
                return r.resolve()
        except Exception:
            pass
    return mcpath.resolve_mc_folder(cfg)


def h_state(p):
    return build_state()


def h_config_set(p):
    patch = p.get("patch") or {}
    cfg = config.patch_config(patch)
    return {"ok": True, "config": cfg}


def h_config_reset(p):
    config.save_config(json.loads(json.dumps(config.DEFAULT_CONFIG)))
    return {"ok": True, "config": config.load_config()}


def h_settings_open(p):
    return open_settings_window()


def h_pick(p):
    cfg = config.load_config()
    root = mcpath.resolve_mc_folder(cfg)
    mode = p.get("mode", "folder")
    initial = p.get("initial") or (str(root) if mode == "folder" else str(root / "versions"))
    return {"ok": True, "path": _pick_path(mode, p.get("title", "选择"), initial)}


def h_open_folder(p):
    cfg = config.load_config()
    kind = p.get("kind", "minecraft")
    vid = str(p.get("id") or "")
    root_raw = str(p.get("root") or "")
    # 前端选中值可能是 "root|版本id" 组合 key，拆出真实 root 和版本 id
    if "|" in vid:
        rpart, _, idpart = vid.partition("|")
        if not root_raw:
            root_raw = rpart
        vid = idpart or vid
    root = _root_from({"root": root_raw}, cfg) if root_raw else _root_from(p, cfg)
    target = {
        "minecraft": root, "versions": root / "versions", "mods": root / "mods",
        "logs": config.log_dir(), "app": config.app_dir(), "assets": root / "assets",
        "saves": root / "saves",
    }.get(kind, root)
    if kind == "mods" and vid:
        target = mods_mod.mods_dir(root, vid, cfg)
    if kind == "version" and vid:
        # 独立登记的反编译版/工作区：始终打开原始工作区目录
        # （不能被旧版误建的 root/versions/<id>/mods 空目录带偏）
        is_decomp_root = False
        try:
            is_decomp_root = bool(versions.is_standalone_workspace(root, vid))
        except Exception:
            is_decomp_root = False
        if is_decomp_root:
            target = root
        else:
            target = mcpath.version_dir(root, vid)
            if not target.is_dir() and root.is_dir():
                try:
                    registered = {mcpath.normalize_root(x).lower()
                                  for x in (cfg.get("decompiledFolders") or []) if x}
                    if str(root.resolve()).lower() in registered:
                        target = root
                except Exception:
                    pass
        if not target.is_dir():
            # 兜底：在所有已登记的 .minecraft 目录里按版本 id 找真实文件夹
            for r in mcpath.list_mc_folders(cfg):
                cand = mcpath.version_dir(r, vid)
                if cand.is_dir():
                    target = cand
                    break
            else:
                raise ValueError(f"版本目录不存在：{os.path.normpath(str(target))}")
    target = Path(os.path.normpath(str(target)))
    mcpath.open_in_explorer(target)
    return {"ok": True, "path": str(target)}


def _register_mc_folder(root: Path) -> str:
    """把根目录加入已登记的 .minecraft 列表（不改当前默认目录）。"""
    cfg = config.load_config()
    cur = str(mcpath.resolve_mc_folder(cfg))
    norm = mcpath.normalize_root(root)
    folders = []
    for x in [*(cfg.get("mcFolders") or []), cur, norm]:
        if not x:
            continue
        nx = mcpath.normalize_root(x)
        if nx.lower() not in [f.lower() for f in folders]:
            folders.append(nx)
    config.patch_config({"mcFolders": folders})
    return norm


def _register_decompiled_folder(folder: Path) -> str:
    """把反编译/无 json 工作区的原目录登记到配置（不写 json、不复制文件、不改 mcFolders）。"""
    norm = mcpath.normalize_root(folder)
    # 清理旧版本启动器在原目录生成过的内部标记 json（不是用户自己的版本 json）
    try:
        jp = Path(norm) / f"{Path(norm).name}.json"
        if jp.is_file():
            data = versions.read_json(jp) or {}
            if data.get("_hycraftDecompiled"):
                jp.unlink()
    except Exception:
        pass
    cfg = config.load_config()
    lst = []
    for x in (cfg.get("decompiledFolders") or []):
        if not x:
            continue
        nx = mcpath.normalize_root(x)
        if nx.lower() not in [f.lower() for f in lst]:
            lst.append(nx)
    if norm.lower() not in [f.lower() for f in lst]:
        lst.append(norm)
        config.patch_config({"decompiledFolders": lst})
    return norm


def _looks_like_decompiled_source(sp: Path) -> bool:
    """判断选中目录是否应按“反编译版/无 json 工作区”原位置导入。"""
    try:
        if not sp.is_dir():
            return False
        if sp.name.lower() in (".minecraft", "versions"):
            return False
        if (sp / "versions").is_dir():
            return False
        jp, data = versions._pick_version_json(sp)
        if jp is not None and isinstance(data, dict) and not data.get("_hycraftDecompiled"):
            # 有真正的版本 json 时，只有同时是反编译工作区/带 libraries 才按反编译原址登记
            return bool(versions._is_decompiled_project(sp) or (sp / "libraries").is_dir())
        info = versions._decompiled_info(sp)
        if info.get("decompiled") or info.get("libraryDir"):
            return True
        if (sp / "libraries").is_dir():
            return True
    except Exception:
        return False
    return False


def _decompiled_identity(folder: Path, vid: str):
    """返回该反编译目录在 build_state 中实际使用的 (root, key)。"""
    norm = mcpath.normalize_root(folder)
    fp = Path(norm)
    try:
        scanned_as_decomp = bool(versions._decompiled_info(fp).get("decompiled"))
        if scanned_as_decomp and fp.parent.name.lower() == "versions":
            parent_root = fp.parent.parent
            for r in mcpath.list_mc_folders(config.load_config()):
                if mcpath.normalize_root(str(r)).lower() == mcpath.normalize_root(str(parent_root)).lower():
                    return str(r), f"{r}|{fp.name}"
    except Exception:
        pass
    return norm, f"decompiled::{norm}"


def _import_decompiled_in_place(sp: Path) -> Dict[str, Any]:
    norm = _register_decompiled_folder(sp)
    ent = versions.decompiled_project_entry(sp)
    root_id, key = _decompiled_identity(sp, ent["id"])
    note = "反编译版：已在原目录直接登记（不生成 json、不复制文件、不迁移目录）"
    return {
        "ok": True,
        "kind": "version",
        "id": ent["id"],
        "ids": [ent["id"]],
        "count": 1,
        "hasJar": bool(ent.get("hasJar")),
        "decompiled": True,
        "base": ent.get("mcVersion") or "",
        "path": norm,
        "note": note,
        "items": [{"id": ent["id"], "hasJar": bool(ent.get("hasJar")), "note": note}],
        "errors": [],
        "root": root_id,
        "key": key,
    }


def h_import_mc(p):
    path = p.get("path") or _pick_path("folder", "选择 .minecraft 或反编译版文件夹", str(mcpath.resolve_mc_folder(config.load_config())))
    if not path:
        raise ValueError("没有选择文件夹")
    try:
        sp0 = Path(path)
        if _looks_like_decompiled_source(sp0):
            return h_import_version({"path": path})
    except Exception:
        pass
    try:
        res = versions.import_mc_folder(path)
    except ValueError as e:
        # 选到的是单个版本 / 无 json 无反编译版文件夹时，自动按版本文件夹导入
        sp = Path(path)
        is_single = False
        try:
            if sp.is_dir():
                pr = sp.resolve()
                is_single = (
                    pr.parent.name.lower() == "versions"
                    or versions._pick_version_json(pr)[0] is not None
                    or versions._is_decompiled_project(pr)
                )
        except Exception:
            pass
        if is_single or "反编译" in str(e) or "单个版本" in str(e):
            return h_import_version({"path": path})
        raise
    cfg = config.load_config()
    old = str(mcpath.resolve_mc_folder(cfg))
    norm_new = mcpath.normalize_root(res["path"])
    folders = []
    for x in [*(cfg.get("mcFolders") or []), old, norm_new]:
        if not x:
            continue
        nx = mcpath.normalize_root(x)
        if nx.lower() not in [f.lower() for f in folders]:
            folders.append(nx)
    config.patch_config({"mcFolder": norm_new, "mcFolders": folders})
    res["path"] = norm_new
    res["versions"] = len(versions.scan_versions(Path(norm_new)))
    return {"ok": True, **res}


def h_folder_remove(p):
    root = mcpath.normalize_root(p.get("root") or "")
    cfg = config.load_config()
    cur = mcpath.normalize_root(str(mcpath.resolve_mc_folder(cfg)))
    folders = [mcpath.normalize_root(x) for x in (cfg.get("mcFolders") or []) if x]
    folders = [x for x in folders if x.lower() != root.lower()]
    patch = {"mcFolders": folders}
    if root.lower() == cur.lower():
        patch["mcFolder"] = folders[0] if folders else ""
    config.patch_config(patch)
    return {"ok": True}


def h_import_version(p):
    path = p.get("path") or _pick_path("zip" if p.get("kind") == "zip" else "folder",
                                       "选择版本文件夹（含版本 json，或只有游戏文件夹的反编译/解包版，可无 jar）",
                                       str(mcpath.resolve_mc_folder(config.load_config()) / "versions"))
    if not path:
        raise ValueError("没有选择文件夹")
    # 反编译版 / 无 json 工作区：原目录登记并直接启动（不生成 json、不复制、不迁移到其他 .minecraft）
    try:
        sp0 = Path(path)
        if sp0.is_dir() and _looks_like_decompiled_source(sp0):
            return _import_decompiled_in_place(sp0.resolve())
    except Exception:
        pass
    cfg = config.load_config()
    root = mcpath.resolve_mc_folder(cfg)
    # 普通版本文件夹：如果是某个 .minecraft/versions/<版本> 下的标准版本，优先原地登记其父 .minecraft，不复制
    try:
        sp = Path(path).resolve()
        if sp.is_dir() and sp.parent.name.lower() == "versions" and sp.parent.parent.is_dir():
            root = sp.parent.parent
    except Exception:
        pass
    mcpath.ensure_structure(root)
    res = versions.import_version_folder(path, root)
    actual_root = root
    try:
        actual_root = Path(res["path"]).resolve().parent.parent
    except Exception:
        pass
    norm_root = _register_mc_folder(actual_root)
    res["kind"] = "version"
    res["root"] = norm_root
    res["key"] = f"{norm_root}|{res['id']}"
    return {"ok": True, **res}


def h_version_delete(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("id") or ""
    if p.get("confirm") != vid:
        raise ValueError("需要确认")
    d = mcpath.version_dir(root, vid)
    if not d.is_dir() or d.parent != root / "versions":
        raise ValueError("路径不合法")
    import shutil

    shutil.rmtree(d, ignore_errors=True)
    return {"ok": True}


def h_version_settings(p):
    cfg = config.load_config()
    vid = p.get("id")
    if p.get("patch") is not None:
        vs = cfg.setdefault("versions", {}).setdefault(vid, {})
        vs.update(p["patch"])
        config.save_config(cfg)
        return {"ok": True, "settings": versions.get_version_settings(cfg, vid)}
    return {"ok": True, "settings": versions.get_version_settings(cfg, vid)}


def _version_game_dir_for(p: Dict[str, Any], cfg: Dict[str, Any]) -> Path:
    root = _root_from(p, cfg)
    vid = str(p.get("id") or "")
    if not vid or vid == "__bedrock__":
        raise ValueError("请选择 Java 版版本")
    return rp_mod.game_dir(root, vid, cfg)


def h_version_data(p):
    cfg = config.load_config()
    try:
        gd = _version_game_dir_for(p, cfg)
    except Exception:
        return {"ok": True, "gameDir": "", "worlds": [], "servers": []}
    return {
        "ok": True,
        "gameDir": str(gd),
        "worlds": mcdata.list_worlds(gd),
        "servers": mcdata.list_servers(gd),
    }


def h_server_add(p):
    cfg = config.load_config()
    gd = _version_game_dir_for(p, cfg)
    res = mcdata.add_server(gd, p.get("name", ""), p.get("address", ""))
    return {"ok": True, **res, "gameDir": str(gd)}


def h_launch_java(p):
    opts: Dict[str, Any] = {}
    if p.get("world"):
        opts["world"] = str(p.get("world")).strip()
    if p.get("server"):
        opts["server"] = str(p.get("server")).strip()
    return launch_java_async(p.get("id"), p.get("root"), opts=opts, key=p.get("key"))


def h_launch_status(p):
    iid = p.get("iid")
    try:
        iid = int(iid) if iid not in (None, "") else None
    except Exception:
        iid = None
    return {"ok": True, **_launch_snapshot(iid=iid, with_logs=True)}


def h_launch_stop(p):
    iid = p.get("iid")
    inst = None
    with _launch_lock:
        if iid not in (None, ""):
            try:
                inst = LAUNCH_INSTANCES.get(int(iid))
            except Exception:
                inst = None
            if inst is not None and not inst.get("running"):
                inst = None
        else:
            for x in reversed(list(LAUNCH_INSTANCES.values())):
                if x.get("running"):
                    inst = x
                    break
        if inst is None:
            raise ValueError("没有正在运行的游戏")
        pid = inst.get("pid")
        target_iid = inst.get("iid")
    if not pid:
        raise ValueError("游戏正在准备启动，尚无可结束的进程")
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=0x08000000)
        return {"ok": True, "iid": target_iid, "pid": pid}
    except Exception as e:  # noqa: BLE001
        raise ValueError(str(e))


def h_launch_bedrock(p):
    cfg = config.load_config()
    res = launch.launch_bedrock(cfg, p.get("mode", "normal"), p.get("params", ""),
                                p.get("label", ""), p.get("package", "auto"))
    return {"ok": True, **res}


def h_manifest(p):
    d = mojang.fetch_manifest_cached(p.get("source") or "official")
    return {"ok": True, **mojang.manifest_for_ui(d)}


def _install_root_from(p: Dict[str, Any], cfg: Dict[str, Any]) -> Path:
    """解析下载游戏的目标目录；不传则使用当前默认 .minecraft。"""
    raw = str(p.get("root") or "").strip().strip('"')
    if not raw:
        return mcpath.resolve_mc_folder(cfg)
    path = Path(os.path.expandvars(os.path.expanduser(raw)))
    if path.exists() and not path.is_dir():
        raise ValueError("安装目录不是文件夹：" + str(path))
    # 如果用户选的是包含 .minecraft 的父目录，自动落到其中的 .minecraft
    if path.name.lower() != ".minecraft" and (path / ".minecraft").is_dir():
        path = path / ".minecraft"
    try:
        path = path.resolve()
    except Exception:
        pass
    path.mkdir(parents=True, exist_ok=True)
    return path


def h_download_start(p):
    vid = p.get("id")
    url = p.get("url")
    cfg = config.load_config()
    root = _install_root_from(p, cfg)
    if not vid or not url:
        raise ValueError("缺少版本信息")

    def job(task):
        task.log(f"开始下载 {vid} 到 {root}")
        res = mojang.install_version(
            root, vid, url, cfg.get("downloadSource", "official"),
            int(cfg.get("downloadThreads") or 32), int(cfg.get("downloadTimeout") or 15),
            int(cfg.get("downloadRetry") or 3),
            progress=lambda prog: (task.set_progress(prog), task.log(
                f"{prog.get('stage','')} {prog.get('done',0)}/{prog.get('total',0)}")),
            log=task.log)
        if str(root).lower() != str(mcpath.resolve_mc_folder(config.load_config())).lower():
            _register_mc_folder(root)
        task.log(f"完成，用时 {res['seconds']} 秒")
        return {"version": vid, "root": str(root), "path": res.get("path", "")}

    t = TASKS.start("download", f"下载 {vid}", job)
    return {"ok": True, "task": t, "root": str(root)}


def h_task_get(p):
    t = TASKS.get(p.get("id"))
    if not t:
        raise ValueError("任务不存在")
    return {"ok": True, "task": t}


def h_tasks(p):
    return {"ok": True, "tasks": TASKS.latest()}


def h_mods_list(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("id") or ""
    if not vid:
        return {"ok": True, "dir": str(root / "mods"), "items": [], "enabled": 0, "total": 0}
    return {"ok": True, **mods_mod.list_mods(root, vid, cfg)}


def h_mods_toggle(p):
    return {"ok": True, **mods_mod.toggle_mod(p.get("path"), bool(p.get("enable")))}


def h_mods_delete(p):
    mods_mod.delete_mod(p.get("path"))
    return {"ok": True}


def h_mods_search(p):
    cfg = config.load_config()
    source = p.get("source") or cfg.get("modSource", "modrinth")
    if source == "curseforge":
        return {"ok": True, **mods_mod.search_curseforge(
            p.get("apiKey") or cfg.get("curseforgeApiKey", ""), p.get("q", ""),
            p.get("mc", ""), p.get("loader", ""), int(p.get("offset", 0)),
            int(p.get("limit", 24)), p.get("sort", "downloads"))}
    if source == "mcim":
        return {"ok": True, **mods_mod.search_modrinth(
            p.get("q", ""), p.get("mc", ""), p.get("loader", ""), int(p.get("offset", 0)),
            int(p.get("limit", 24)), p.get("sort", "downloads"), p.get("category", ""),
            base=mods_mod.MCIM_MODRINTH, source="mcim")}
    return {"ok": True, **mods_mod.search_modrinth(
        p.get("q", ""), p.get("mc", ""), p.get("loader", ""), int(p.get("offset", 0)),
        int(p.get("limit", 24)), p.get("sort", "downloads"), p.get("category", ""))}


def h_mods_versions(p):
    """获取某个模组可选的版本（文件）列表，供用户挑选后再安装。"""
    cfg = config.load_config()
    source = p.get("source") or "modrinth"
    pid = p.get("id")
    if pid in (None, ""):
        raise ValueError("缺少模组 ID")
    show_all = bool(p.get("all"))
    mc = "" if show_all else (p.get("mc") or "")
    loader = "" if show_all else (p.get("loader") or "")
    if source == "curseforge":
        items = mods_mod.curseforge_versions(cfg.get("curseforgeApiKey", ""), int(pid), mc, loader)
    else:
        base = mods_mod.MCIM_MODRINTH if source == "mcim" else mods_mod.MODRINTH_API
        items = mods_mod.modrinth_versions(str(pid), mc, loader, base=base, source=source)
        if not items and not show_all:
            items = mods_mod.modrinth_versions(str(pid), "", "", base=base, source=source)
    return {"ok": True, "source": source, "items": items, "total": len(items)}


def h_mods_install(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("vid") or ""
    if not vid:
        raise ValueError("请先选择一个版本")
    dest = mods_mod.mods_dir(root, vid, cfg)
    mc = p.get("mc") or ""
    loader = p.get("loader") or ""
    source = p.get("source") or "modrinth"
    pid = p.get("id")
    chosen = p.get("version") if isinstance(p.get("version"), dict) else None
    file_id = p.get("fileId")

    def job(task):
        task.log(f"下载 {p.get('title') or pid} …")
        if source == "curseforge":
            res = mods_mod.install_from_curseforge(cfg.get("curseforgeApiKey", ""), int(pid), mc, loader, dest,
                                                   file_id=file_id)
        elif source == "mcim":
            res = mods_mod.install_from_modrinth(pid, mc, loader, dest, version=chosen,
                                                 prefer_mirror=True, base=mods_mod.MCIM_MODRINTH)
        else:
            res = mods_mod.install_from_modrinth(pid, mc, loader, dest, version=chosen)
        task.log(f"已保存：{res['name']}")
        if res.get("deps"):
            task.log("该模组依赖：" + "、".join(str(d.get("project_id", "") or d.get("name", "")) for d in res["deps"]))
        return res

    return {"ok": True, "task": TASKS.start("mod", f"安装模组 {p.get('title') or pid}", job)}


# ------------------------------------------------------------------ 材质包
def h_rp_list(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("id") or ""
    if not vid:
        return {"ok": True, "dir": str(root / "resourcepacks"), "items": [], "total": 0, "enabled": 0}
    return {"ok": True, **rp_mod.list_resourcepacks(root, vid, cfg)}


def h_rp_delete(p):
    rp_mod.delete_resourcepack(p.get("path") or "")
    return {"ok": True}


def h_rp_search(p):
    cfg = config.load_config()
    source = p.get("source") or "modrinth"
    mc = p.get("mc", "")
    offset = int(p.get("offset", 0))
    limit = int(p.get("limit", 24))
    sort = p.get("sort", "downloads")
    category = p.get("category", "")
    if source == "curseforge":
        return {"ok": True, **rp_mod.search_curseforge(
            cfg.get("curseforgeApiKey", ""), p.get("q", ""), mc, offset, limit, sort)}
    if source == "mcim":
        return {"ok": True, **rp_mod.search_modrinth(
            p.get("q", ""), mc, offset, limit, sort, category,
            base=rp_mod.MCIM_MODRINTH, source="mcim")}
    return {"ok": True, **rp_mod.search_modrinth(
        p.get("q", ""), mc, offset, limit, sort, category, base=rp_mod.MODRINTH_API)}


def h_rp_versions(p):
    cfg = config.load_config()
    source = p.get("source") or "modrinth"
    pid = p.get("id")
    if pid in (None, ""):
        raise ValueError("缺少材质包 ID")
    show_all = bool(p.get("all"))
    mc = "" if show_all else (p.get("mc") or "")
    if source == "curseforge":
        items = rp_mod.curseforge_versions(cfg.get("curseforgeApiKey", ""), int(pid), mc)
    elif source == "mcim":
        items = rp_mod.modrinth_versions(str(pid), mc, base=rp_mod.MCIM_MODRINTH, source="mcim")
        if not items and not show_all:
            items = rp_mod.modrinth_versions(str(pid), "", base=rp_mod.MCIM_MODRINTH, source="mcim")
    else:
        items = rp_mod.modrinth_versions(str(pid), mc, base=rp_mod.MODRINTH_API)
        if not items and not show_all:
            items = rp_mod.modrinth_versions(str(pid), "", base=rp_mod.MODRINTH_API)
    return {"ok": True, "source": source, "items": items, "total": len(items)}


def h_rp_install(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("vid") or ""
    if not vid:
        raise ValueError("请先选择一个 Java 版本")
    dest = rp_mod.resourcepacks_dir(root, vid, cfg)
    mc = p.get("mc") or ""
    source = p.get("source") or "modrinth"
    pid = p.get("id")
    chosen = p.get("version") if isinstance(p.get("version"), dict) else None
    file_id = p.get("fileId")

    def job(task):
        task.log(f"下载材质包 {p.get('title') or pid} …")
        if source == "curseforge":
            res = rp_mod.install_from_curseforge(cfg.get("curseforgeApiKey", ""), int(pid), mc, dest,
                                                 file_id=file_id)
        elif source == "mcim":
            res = rp_mod.install_from_modrinth(pid, mc, dest, version=chosen,
                                               prefer_mirror=True, base=rp_mod.MCIM_MODRINTH)
        else:
            res = rp_mod.install_from_modrinth(pid, mc, dest, version=chosen)
        task.log(f"已保存：{res['name']}")
        return res

    return {"ok": True, "task": TASKS.start("resourcepack", f"安装材质包 {p.get('title') or pid}", job)}


# ------------------------------------------------------------------ 光影包
def h_sh_list(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("id") or ""
    if not vid:
        return {"ok": True, "dir": str(root / "shaderpacks"), "items": [], "total": 0, "enabled": 0}
    return {"ok": True, **sh_mod.list_shaderpacks(root, vid, cfg)}


def h_sh_delete(p):
    sh_mod.delete_shaderpack(p.get("path") or "")
    return {"ok": True}


def h_sh_search(p):
    cfg = config.load_config()
    source = p.get("source") or "modrinth"
    mc = p.get("mc", "")
    offset = int(p.get("offset", 0))
    limit = int(p.get("limit", 24))
    sort = p.get("sort", "downloads")
    category = p.get("category", "")
    if source == "curseforge":
        return {"ok": True, **sh_mod.search_curseforge(
            cfg.get("curseforgeApiKey", ""), p.get("q", ""), mc, offset, limit, sort)}
    if source == "mcim":
        return {"ok": True, **sh_mod.search_modrinth(
            p.get("q", ""), mc, offset, limit, sort, category,
            base=rp_mod.MCIM_MODRINTH, source="mcim")}
    return {"ok": True, **sh_mod.search_modrinth(
        p.get("q", ""), mc, offset, limit, sort, category, base=rp_mod.MODRINTH_API)}


def h_sh_versions(p):
    cfg = config.load_config()
    source = p.get("source") or "modrinth"
    pid = p.get("id")
    if pid in (None, ""):
        raise ValueError("缺少光影包 ID")
    show_all = bool(p.get("all"))
    mc = "" if show_all else (p.get("mc") or "")
    if source == "curseforge":
        items = sh_mod.curseforge_versions(cfg.get("curseforgeApiKey", ""), int(pid), mc)
    elif source == "mcim":
        items = sh_mod.modrinth_versions(str(pid), mc, base=rp_mod.MCIM_MODRINTH, source="mcim")
        if not items and not show_all:
            items = sh_mod.modrinth_versions(str(pid), "", base=rp_mod.MCIM_MODRINTH, source="mcim")
    else:
        items = sh_mod.modrinth_versions(str(pid), mc, base=rp_mod.MODRINTH_API)
        if not items and not show_all:
            items = sh_mod.modrinth_versions(str(pid), "", base=rp_mod.MODRINTH_API)
    return {"ok": True, "source": source, "items": items, "total": len(items)}


def h_sh_install(p):
    cfg = config.load_config()
    root = _root_from(p, cfg)
    vid = p.get("vid") or ""
    if not vid:
        raise ValueError("请先选择一个 Java 版本")
    dest = sh_mod.shaderpacks_dir(root, vid, cfg)
    mc = p.get("mc") or ""
    source = p.get("source") or "modrinth"
    pid = p.get("id")
    chosen = p.get("version") if isinstance(p.get("version"), dict) else None
    file_id = p.get("fileId")

    def job(task):
        task.log(f"下载光影包 {p.get('title') or pid} …")
        if source == "curseforge":
            res = sh_mod.install_from_curseforge(cfg.get("curseforgeApiKey", ""), int(pid), mc, dest,
                                                 file_id=file_id)
        elif source == "mcim":
            res = sh_mod.install_from_modrinth(pid, mc, dest, version=chosen,
                                               prefer_mirror=True, base=rp_mod.MCIM_MODRINTH)
        else:
            res = sh_mod.install_from_modrinth(pid, mc, dest, version=chosen)
        task.log(f"已保存：{res['name']}")
        return res

    return {"ok": True, "task": TASKS.start("shaderpack", f"安装光影包 {p.get('title') or pid}", job)}


def h_account_offline(p):
    acc = acc_mod.login_offline(p.get("name", ""))
    return {"ok": True, "account": acc_mod.public_account(acc), "accounts": _accs()}


def _accs():
    return [acc_mod.public_account(a) for a in config.load_accounts().get("list", [])]


def h_account_littleskin(p):
    acc = acc_mod.login_littleskin(p.get("email", ""), p.get("password", ""))
    return {"ok": True, "account": acc_mod.public_account(acc), "accounts": _accs()}


def h_account_ms_start(p):
    return {"ok": True, **acc_mod.ms_start()}


def h_account_ms_finish(p):
    res = acc_mod.ms_finish_code(p.get("code", ""))
    return {"ok": True, "account": res["account"], "accounts": _accs()}


def h_account_select(p):
    acc_mod.select_account(p.get("id", ""))
    return {"ok": True, "account": acc_mod.public_account(acc_mod.selected_account())}


def h_account_remove(p):
    acc_mod.remove_account(p.get("id", ""))
    return {"ok": True, "accounts": _accs(),
            "account": acc_mod.public_account(acc_mod.selected_account())}


def h_account_refresh(p):
    acc = acc_mod.selected_account()
    if not acc:
        raise ValueError("没有账户")
    acc = acc_mod.ensure_valid(acc)
    return {"ok": True, "account": acc_mod.public_account(acc)}


def _open_external(url: str) -> None:
    if BROWSER_OPENER is not None:
        BROWSER_OPENER(url)
        return
    os.startfile(url)  # noqa: S606


def h_open_url(p):
    url = p.get("url", "")
    if not url.startswith(("http://", "https://")):
        raise ValueError("不支持的链接")
    _open_external(url)
    return {"ok": True}


def h_link_open(p):
    key = p.get("key", "")
    item = LINKS.get(key)
    if not item:
        raise ValueError("不支持的链接")
    url, title = item
    if EMBEDDED_OPENER is not None:
        try:
            if EMBEDDED_OPENER(url, title):
                return {"ok": True, "url": url, "mode": "embedded"}
        except Exception:
            pass
    _open_external(url)
    return {"ok": True, "url": url, "mode": "external"}


def h_app_open_browser(p):
    if not SERVER_URL:
        raise ValueError("本地服务地址尚未就绪")
    _open_external(SERVER_URL)
    return {"ok": True, "url": SERVER_URL}


def h_app_devtools(p):
    if DEVTOOLS_OPENER is None:
        raise ValueError("当前环境不支持开发者工具（请使用 WebView2 窗口模式运行）")
    try:
        opened = bool(DEVTOOLS_OPENER())
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"打开开发者工具失败：{e}")
    if not opened:
        raise ValueError("未能打开开发者工具：主窗口尚未就绪")
    return {"ok": True, "opened": True}


def h_app_egg_start(p):
    """启动彩蛋的原生桌面特效：整个桌面反色 + 应用窗口抖动 + 屏幕上下颠倒。"""
    if EGG_OPENER is None:
        raise ValueError("当前环境不支持桌面彩蛋特效（请使用 WebView2 窗口模式运行）")
    try:
        res = EGG_OPENER() or {}
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"启动桌面彩蛋特效失败：{e}")
    if not res.get("ok"):
        raise ValueError("桌面彩蛋特效不可用")
    return {
        "ok": True,
        "invert": bool(res.get("invert")),
        "shake": bool(res.get("shake")),
        "flip": bool(res.get("flip")),
    }


def h_app_egg_stop(p):
    if EGG_STOPPER is not None:
        try:
            EGG_STOPPER()
        except Exception:
            pass
    return {"ok": True}


def h_clear_logs(p):
    with _launch_lock:
        for inst in LAUNCH_INSTANCES.values():
            inst["logs"] = []
    return {"ok": True}


HANDLERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "state": h_state,
    "config.set": h_config_set,
    "config.reset": h_config_reset,
    "settings.open": h_settings_open,
    "pick": h_pick,
    "folder.open": h_open_folder,
    "import.mc": h_import_mc,
    "import.version": h_import_version,
    "folder.remove": h_folder_remove,
    "version.delete": h_version_delete,
    "version.settings": h_version_settings,
    "version.data": h_version_data,
    "server.add": h_server_add,
    "launch.java": h_launch_java,
    "launch.status": h_launch_status,
    "launch.stop": h_launch_stop,
    "launch.bedrock": h_launch_bedrock,
    "download.manifest": h_manifest,
    "download.start": h_download_start,
    "task.get": h_task_get,
    "tasks": h_tasks,
    "mods.list": h_mods_list,
    "mods.toggle": h_mods_toggle,
    "mods.delete": h_mods_delete,
    "mods.search": h_mods_search,
    "mods.versions": h_mods_versions,
    "mods.install": h_mods_install,
    "rp.list": h_rp_list,
    "rp.delete": h_rp_delete,
    "rp.search": h_rp_search,
    "rp.versions": h_rp_versions,
    "rp.install": h_rp_install,
    "sh.list": h_sh_list,
    "sh.delete": h_sh_delete,
    "sh.search": h_sh_search,
    "sh.versions": h_sh_versions,
    "sh.install": h_sh_install,
    "account.offline": h_account_offline,
    "account.littleskin": h_account_littleskin,
    "account.ms_start": h_account_ms_start,
    "account.ms_finish": h_account_ms_finish,
    "account.select": h_account_select,
    "account.remove": h_account_remove,
    "account.refresh": h_account_refresh,
    "open.url": h_open_url,
    "link.open": h_link_open,
    "app.open_browser": h_app_open_browser,
    "app.devtools": h_app_devtools,
    "app.egg_start": h_app_egg_start,
    "app.egg_stop": h_app_egg_stop,
    "logs.clear": h_clear_logs,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "HyCraft/1.2"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静音访问日志
        if config.load_config().get("debugMode"):
            sys.stderr.write("[web] " + (fmt % args) + "\n")

    # ---------------- 静态
    def _serve_static(self, path: str):
        rel = path.lstrip("/") or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        target = (WEB_DIR / rel).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.exists():
            target = WEB_DIR / "index.html"
            rel = "index.html"
        body = target.read_bytes()
        if target.suffix in (".html", ".htm", ".js", ".css"):
            body = body.replace(b"__HY_TOKEN__", TOKEN.encode())
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix in (".html", ".htm"):
            ctype = "text/html; charset=utf-8"
        elif target.suffix in (".svg",):
            ctype = "image/svg+xml"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith("/api/"):
            self._api(u.path[len("/api/"):], {})
            return
        self._serve_static(u.path)

    def do_POST(self):
        u = urlparse(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            payload = {}
        if u.path.startswith("/api/"):
            self._api(u.path[len("/api/"):], payload)
            return
        self.send_error(404)

    def _api(self, name: str, payload: Dict[str, Any]):
        if self.headers.get("X-Hy-Token") != TOKEN:
            self._json({"ok": False, "error": "token 校验失败，请从启动器内打开界面"}, 403)
            return
        fn = HANDLERS.get(name)
        if not fn:
            self._json({"ok": False, "error": f"未知接口：{name}"}, 404)
            return
        try:
            res = fn(payload if isinstance(payload, dict) else {})
            self._json(res if isinstance(res, dict) else {"ok": True, "result": res})
        except Exception as e:  # noqa: BLE001
            if config.load_config().get("debugMode"):
                traceback.print_exc()
            self._json({"ok": False, "error": str(e)}, 200)

    def _json(self, obj: Any, status: int = 200):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def serve(host: str = "127.0.0.1", port: int = 0) -> tuple:
    global TOKEN, SERVER_URL
    import secrets

    TOKEN = secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    actual = httpd.server_address[1]
    SERVER_URL = f"http://{host}:{actual}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, SERVER_URL