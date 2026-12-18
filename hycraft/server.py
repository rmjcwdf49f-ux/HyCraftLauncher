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
from . import config, launch, mcpath, mojang, mods as mods_mod, versions
from .tasks import TASKS

def _resource_root() -> Path:
    # PyInstaller 单文件模式下资源解压到 sys._MEIPASS
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


WEB_DIR = _resource_root() / "web"

TOKEN = ""

LAUNCH_STATE: Dict[str, Any] = {
    "running": False, "version": "", "pid": 0, "startedAt": 0, "logs": [],
    "logFile": "", "account": "", "error": "", "exitCode": None,
}
_launch_lock = threading.Lock()


def _log_launch(msg: str) -> None:
    with _launch_lock:
        LAUNCH_STATE["logs"].append(msg)
        if len(LAUNCH_STATE["logs"]) > 600:
            del LAUNCH_STATE["logs"][:200]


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
        for r in mcpath.list_mc_folders(cfg):
            rv = versions.scan_versions(r)
            for v in rv:
                v["root"] = str(r)
                v["key"] = f"{r}|{v['id']}"
            vlist.extend(rv)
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
        "launch": {k: v for k, v in LAUNCH_STATE.items() if k != "logs"},
        "themes": config.theme_meta(),
        "xmsClientIdSet": bool(cfg.get("msClientId")),
    }


def launch_java_async(vid: str, root: Optional[str] = None) -> Dict[str, Any]:
    cfg = config.load_config()
    with _launch_lock:
        if LAUNCH_STATE["running"]:
            raise ValueError("游戏已经在运行了")
        LAUNCH_STATE.update({"running": True, "version": vid, "pid": 0, "startedAt": time.time(),
                             "logs": [], "logFile": "", "error": "", "exitCode": None})
    _log_launch(f"准备启动 {vid} …")

    def on_exit(code: int):
        with _launch_lock:
            LAUNCH_STATE["running"] = False
            LAUNCH_STATE["exitCode"] = code

    def runner():
        try:
            res = launch.launch_java(cfg, vid, on_log=_log_launch, on_exit=on_exit, root=root)
            with _launch_lock:
                LAUNCH_STATE["pid"] = res.get("pid", 0)
                LAUNCH_STATE["logFile"] = res.get("logFile", "")
                LAUNCH_STATE["account"] = res.get("account", "")
            if cfg.get("closeAfterLaunch"):
                threading.Timer(2.5, lambda: os._exit(0)).start()
        except Exception as e:  # noqa: BLE001
            with _launch_lock:
                LAUNCH_STATE["running"] = False
                LAUNCH_STATE["error"] = str(e)
            _log_launch(f"启动失败：{e}")

    threading.Thread(target=runner, daemon=True).start()
    return {"ok": True}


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
    root = _root_from(p, cfg)
    kind = p.get("kind", "minecraft")
    vid = p.get("id") or ""
    target = {
        "minecraft": root, "versions": root / "versions", "mods": root / "mods",
        "logs": config.log_dir(), "app": config.app_dir(), "assets": root / "assets",
        "saves": root / "saves",
    }.get(kind, root)
    if kind == "mods" and vid:
        target = mods_mod.mods_dir(root, vid, cfg)
    if kind == "version" and vid:
        target = mcpath.version_dir(root, vid)
    mcpath.open_in_explorer(Path(target))
    return {"ok": True, "path": str(target)}


def h_import_mc(p):
    path = p.get("path") or _pick_path("folder", "选择 .minecraft 文件夹", str(mcpath.resolve_mc_folder(config.load_config())))
    if not path:
        raise ValueError("没有选择文件夹")
    res = versions.import_mc_folder(path)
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
    cfg = config.load_config()
    root = mcpath.resolve_mc_folder(cfg)
    mcpath.ensure_structure(root)
    res = versions.import_version_folder(path, root)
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


def h_launch_java(p):
    return launch_java_async(p.get("id"), p.get("root"))


def h_launch_status(p):
    with _launch_lock:
        return {"ok": True, **{k: v for k, v in LAUNCH_STATE.items()},
                "logs": LAUNCH_STATE["logs"][-300:]}


def h_launch_stop(p):
    pid = LAUNCH_STATE.get("pid")
    if not LAUNCH_STATE.get("running") or not pid:
        return {"ok": False, "error": "没有正在运行的游戏"}
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=0x08000000)
        return {"ok": True}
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


def h_download_start(p):
    vid = p.get("id")
    url = p.get("url")
    cfg = config.load_config()
    root = mcpath.resolve_mc_folder(cfg)
    if not vid or not url:
        raise ValueError("缺少版本信息")

    def job(task):
        task.log(f"开始下载 {vid}")
        res = mojang.install_version(
            root, vid, url, cfg.get("downloadSource", "official"),
            int(cfg.get("downloadThreads") or 32), int(cfg.get("downloadTimeout") or 15),
            int(cfg.get("downloadRetry") or 3),
            progress=lambda prog: (task.set_progress(prog), task.log(
                f"{prog.get('stage','')} {prog.get('done',0)}/{prog.get('total',0)}")),
            log=task.log)
        task.log(f"完成，用时 {res['seconds']} 秒")
        if cfg.get("autoSelectDownloadVersion"):
            return {"version": vid}
        return {"version": vid}

    t = TASKS.start("download", f"下载 {vid}", job)
    return {"ok": True, "task": t}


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
        items = mods_mod.modrinth_versions(str(pid), mc, loader)
        if not items and not show_all:
            items = mods_mod.modrinth_versions(str(pid), "", "")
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
        else:
            res = mods_mod.install_from_modrinth(pid, mc, loader, dest, version=chosen)
        task.log(f"已保存：{res['name']}")
        if res.get("deps"):
            task.log("该模组依赖：" + "、".join(str(d.get("project_id", "") or d.get("name", "")) for d in res["deps"]))
        return res

    return {"ok": True, "task": TASKS.start("mod", f"安装模组 {p.get('title') or pid}", job)}


def h_account_offline(p):
    acc = acc_mod.login_offline(p.get("name", ""))
    return {"ok": True, "account": acc_mod.public_account(acc), "accounts": _accs()}


def _accs():
    return [acc_mod.public_account(a) for a in config.load_accounts().get("list", [])]


def h_account_littleskin(p):
    acc = acc_mod.login_littleskin(p.get("email", ""), p.get("password", ""))
    return {"ok": True, "account": acc_mod.public_account(acc), "accounts": _accs()}


def h_account_ms_start(p):
    cfg = config.load_config()
    cid = p.get("clientId") or cfg.get("msClientId") or ""
    return {"ok": True, **acc_mod.ms_start(cid)}


def h_account_ms_poll(p):
    res = acc_mod.ms_finish(p.get("clientId", ""), p.get("device_code", ""))
    if res.get("status") == "ok":
        return {"ok": True, "account": res["account"], "accounts": _accs()}
    return {"ok": True, "status": res.get("status")}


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


def h_open_url(p):
    url = p.get("url", "")
    if not url.startswith(("http://", "https://")):
        raise ValueError("不支持的链接")
    os.startfile(url)  # noqa: S606
    return {"ok": True}


def h_clear_logs(p):
    LAUNCH_STATE["logs"] = []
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
    "account.offline": h_account_offline,
    "account.littleskin": h_account_littleskin,
    "account.ms_start": h_account_ms_start,
    "account.ms_poll": h_account_ms_poll,
    "account.select": h_account_select,
    "account.remove": h_account_remove,
    "account.refresh": h_account_refresh,
    "open.url": h_open_url,
    "logs.clear": h_clear_logs,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "HyCraft/1.0"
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
    global TOKEN
    import secrets

    TOKEN = secrets.token_urlsafe(24)
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    actual = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://{host}:{actual}/"