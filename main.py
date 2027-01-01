# -*- coding: utf-8 -*-
"""HyCraft 启动器入口：内置 HTTP 服务 + WebView2 外壳。

用法：
    python main.py                # 使用 WebView2（pywebview）打开
    python main.py --browser      # 用默认浏览器 / Edge 应用窗口打开
    python main.py --port 8848    # 固定端口
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

# 打包成无控制台 EXE 后 stdout/stderr 为 None，避免 print / 第三方库写入时崩溃
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from hycraft import config, server, desktop_fx  # noqa: E402

APP_ID = "HyCraftLauncher.Desktop.1"


_API: dict = {}
_WEB_WINDOWS: list = []
_TITLEBAR_STARTED = False
_SIZE_TIMER = None
_LAST_SIZE = (0, 0)
_EGG_FX = desktop_fx.EasterEggEffects(
    lambda: _window_hwnd(_WEB_WINDOWS[0]) if _WEB_WINDOWS else 0
)


def _start_easter_egg_fx() -> dict:
    hwnd = _window_hwnd(_WEB_WINDOWS[0]) if _WEB_WINDOWS else 0
    return _EGG_FX.start(hwnd)


def _stop_easter_egg_fx() -> None:
    try:
        _EGG_FX.stop()
    except Exception:
        pass


def _winapi() -> dict:
    """懒加载 Win32 API（统一设置 64 位安全的 argtypes）。"""
    if _API:
        return _API
    try:
        import ctypes
        from ctypes import byref, c_int, c_uint, c_void_p

        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [c_void_p, c_uint, c_void_p, c_uint]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        dwm.DwmGetWindowAttribute.argtypes = [c_void_p, c_uint, c_void_p, c_uint]
        dwm.DwmGetWindowAttribute.restype = ctypes.c_long
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsWindow.argtypes = [c_void_p]
        user32.IsWindow.restype = c_int
        user32.IsIconic.argtypes = [c_void_p]
        user32.IsIconic.restype = c_int
        user32.SetWindowPos.argtypes = [c_void_p, c_void_p, c_int, c_int, c_int, c_int, c_uint]
        user32.SetWindowPos.restype = c_int
        user32.RedrawWindow.argtypes = [c_void_p, c_void_p, c_void_p, c_uint]
        user32.RedrawWindow.restype = c_int
        _API.update({"dwm": dwm.DwmSetWindowAttribute, "dwm_get": dwm.DwmGetWindowAttribute, "is_window": user32.IsWindow,
                     "is_iconic": user32.IsIconic, "setpos": user32.SetWindowPos,
                     "redraw": user32.RedrawWindow, "ctypes": ctypes,
                     "byref": byref, "c_int": c_int, "c_void_p": c_void_p})
    except Exception:
        _API["failed"] = True
    return _API


def _is_system_dark() -> bool:
    """Windows 系统当前是否为深色应用模式（用于内嵌网页窗口的默认标题栏）。"""
    try:
        import winreg

        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        winreg.CloseKey(k)
        return int(v) == 0
    except Exception:
        return False


def _colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def _apply_titlebar(hwnd: int, dark: bool, refresh: bool = False,
                    colors: tuple = None) -> None:
    """按指定深/浅模式与配色设置 DWM 标题栏（支持自定义颜色时直接着色）。"""
    api = _winapi()
    if not api or api.get("failed"):
        return
    try:
        byref, c_int, c_void_p = api["byref"], api["c_int"], api["c_void_p"]
        dwm = api["dwm"]
        val = c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            dwm(c_void_p(hwnd), attr, byref(val), 4)
        v38 = c_int(2 if dark else 1)  # 与 pywebview 新版使用的属性保持一致
        dwm(c_void_p(hwnd), 38, byref(v38), 4)

        # Windows 11：直接指定标题栏/文字/边框颜色；Windows 10 会自动忽略不支持的属性，
        # 仍通过上面的沉浸式深/浅色标题栏生效。
        if colors:
            caption, text_c, border = colors
        elif dark:
            caption, text_c, border = "#07080b", "#f2f5fa", "#1d222c"
        else:
            caption, text_c, border = "#edf3fb", "#16202f", "#d3ddee"
        for attr, col in ((35, caption), (36, text_c), (34, border)):
            cv = c_int(_colorref(col))
            dwm(c_void_p(hwnd), attr, byref(cv), 4)

        if refresh:
            # SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
            api["setpos"](c_void_p(hwnd), None, 0, 0, 0, 0, 1 | 2 | 4 | 0x10 | 0x20)
            api["redraw"](c_void_p(hwnd), None, None, 0x1 | 0x4 | 0x100 | 0x400)
    except Exception:
        pass


def _apply_main_titlebar(hwnd: int, refresh: bool = False) -> None:
    """启动器主窗口固定使用黑色标题栏（原始外观）。"""
    _apply_titlebar(hwnd, True, refresh=refresh,
                    colors=("#07080b", "#f2f5fa", "#1d222c"))


def _window_hwnd(win) -> int:
    try:
        native = getattr(win, "native", None)
        if native is None:
            return 0
        h = native.Handle
        try:
            return int(h.ToInt64())
        except Exception:
            return int(h)
    except Exception:
        return 0


def _apply_default_titlebar(hwnd: int, refresh: bool = False) -> None:
    """把内嵌网页窗口的标题栏恢复为系统默认样式（不强制纯黑标题栏）。"""
    api = _winapi()
    if not api or api.get("failed"):
        return
    try:
        byref, c_int, c_void_p = api["byref"], api["c_int"], api["c_void_p"]
        dwm = api["dwm"]
        dark = _is_system_dark()
        val = c_int(1 if dark else 0)
        for attr in (20, 19):
            dwm(c_void_p(hwnd), attr, byref(val), 4)
        v38 = c_int(2 if dark else 1)
        dwm(c_void_p(hwnd), 38, byref(v38), 4)
        # DWMWA_COLOR_DEFAULT (0xFFFFFFFF)：让 DWM 使用系统默认的标题栏/文字/边框颜色
        default_c = c_int(-1)
        for attr in (35, 36, 34):
            dwm(c_void_p(hwnd), attr, byref(default_c), 4)
        if refresh:
            api["setpos"](c_void_p(hwnd), None, 0, 0, 0, 0, 1 | 2 | 4 | 0x10 | 0x20)
            api["redraw"](c_void_p(hwnd), None, None, 0x1 | 0x4 | 0x100 | 0x400)
    except Exception:
        pass


def _style_window_now(win, refresh: bool = True) -> None:
    """主窗口固定黑色标题栏；官网/GitHub 等内嵌子窗口保持系统默认标题栏。"""
    hwnd = _window_hwnd(win)
    if not hwnd:
        return
    is_main = bool(_WEB_WINDOWS) and win is _WEB_WINDOWS[0]
    if is_main:
        _apply_main_titlebar(hwnd, refresh=refresh)
    else:
        _apply_default_titlebar(hwnd, refresh=refresh)


def _load_launcher_size() -> tuple:
    """读取上次记住的启动器窗口大小（默认 1280x820）。"""
    w, h = 1280, 820
    try:
        cfg = config.load_config()
        w = int(cfg.get("launcherWidth") or w)
        h = int(cfg.get("launcherHeight") or h)
    except Exception:
        pass
    w = max(1120, min(w, 3840))
    h = max(700, min(h, 2160))
    return w, h


def _save_launcher_size(width: int, height: int) -> None:
    global _LAST_SIZE
    try:
        w, h = _load_launcher_size()
        w = max(1120, min(int(width), 3840))
        h = max(700, min(int(height), 2160))
        _LAST_SIZE = (w, h)
        try:
            cfg = config.load_config()
            if int(cfg.get("launcherWidth") or 0) == w and int(cfg.get("launcherHeight") or 0) == h:
                return
        except Exception:
            pass
        config.patch_config({"launcherWidth": w, "launcherHeight": h})
    except Exception:
        pass


def _bind_window_size_events(win) -> None:
    """监听窗口缩放并记住大小（最小化 / 最大化时保持上次正常尺寸）。"""
    global _SIZE_TIMER, _LAST_SIZE

    def _native_state():
        try:
            native = getattr(win, "native", None)
            if native is None:
                return "Normal"
            st = getattr(native, "WindowState", None)
            return str(st) if st is not None else "Normal"
        except Exception:
            return "Normal"

    def _on_resized(width, height):
        global _SIZE_TIMER, _LAST_SIZE
        try:
            w, h = int(width), int(height)
        except Exception:
            return
        if w < 400 or h < 300:
            return
        if _native_state() != "Normal":
            return
        _LAST_SIZE = (w, h)
        if _SIZE_TIMER is not None:
            try:
                _SIZE_TIMER.cancel()
            except Exception:
                pass
        _SIZE_TIMER = threading.Timer(0.6, lambda: _save_launcher_size(w, h))
        _SIZE_TIMER.daemon = True
        _SIZE_TIMER.start()

    def _on_closing(*_args):
        global _SIZE_TIMER
        if _SIZE_TIMER is not None:
            try:
                _SIZE_TIMER.cancel()
            except Exception:
                pass
            _SIZE_TIMER = None
        if _LAST_SIZE[0] >= 1120 and _LAST_SIZE[1] >= 700:
            _save_launcher_size(*_LAST_SIZE)

    try:
        win.events.resized += _on_resized
    except Exception:
        pass
    try:
        win.events.closing += _on_closing
    except Exception:
        pass


def _bind_titlebar_events(win) -> None:
    """在窗口显示前/恢复时同步重设标题栏，避免首帧半黑或恢复后回退系统样式。"""
    def _on(*_args):
        _style_window_now(win, refresh=True)

    for evname in ("before_show", "shown", "restored"):
        try:
            ev = getattr(getattr(win, "events", None), evname, None)
            if ev is not None:
                ev += _on
        except Exception:
            pass


def _titlebar_loop() -> None:
    """持续维护启动器主窗口的黑色标题栏；内嵌网页窗口保持系统默认标题栏。"""
    import time as _t

    tracked: dict = {}
    while True:
        _t.sleep(0.4)
        api = _winapi()
        if not api or api.get("failed"):
            continue
        c_void_p = api["c_void_p"]
        # 只维护主窗口；官网/GitHub 等内嵌子窗口使用系统默认标题栏
        for win in list(_WEB_WINDOWS[:1]):
            hwnd = _window_hwnd(win)
            if not hwnd:
                continue
            try:
                if not api["is_window"](c_void_p(hwnd)):
                    continue
                iconic = bool(api["is_iconic"](c_void_p(hwnd)))
            except Exception:
                continue
            now = _t.time()
            st = tracked.get(hwnd)
            if st is None:
                if not iconic:
                    _apply_main_titlebar(hwnd, refresh=True)
                tracked[hwnd] = {"iconic": iconic, "n": 1, "t": now}
                continue
            # 读取当前 DWM 属性，检测是否被系统 / pywebview 的 SystemEvents 处理器改回浅色
            actual = -1
            try:
                c_int = api["c_int"]
                cur = c_int(-1)
                if api["dwm_get"](c_void_p(hwnd), 20, api["byref"](cur), 4) == 0:
                    actual = cur.value
            except Exception:
                pass
            restored = bool(st["iconic"]) and not iconic
            override = actual not in (-1, 1)
            if restored or override:
                _apply_main_titlebar(hwnd, refresh=True)
                st.update(iconic=iconic, n=1, t=now)
                continue
            # 启动后短时间内多刷两次，修复首帧标题栏绘制异常
            if not iconic and st["n"] < 3 and now - st["t"] > 0.45:
                _apply_main_titlebar(hwnd, refresh=(st["n"] == 1))
                st.update(iconic=iconic, n=st["n"] + 1, t=now)
            elif not iconic and now - st["t"] > 3.0:
                # 长时间未变化也静默重设，防止恢复成系统默认样式
                _apply_main_titlebar(hwnd, refresh=False)
                st["t"] = now
            st["iconic"] = iconic


def _ensure_titlebar_thread() -> None:
    global _TITLEBAR_STARTED
    if _TITLEBAR_STARTED:
        return
    _TITLEBAR_STARTED = True
    threading.Thread(target=_titlebar_loop, name="hy-titlebar", daemon=True).start()


def _open_devtools() -> bool:
    """在 WebView2 主窗口中启用并弹出浏览器 DevTools。"""
    if not _WEB_WINDOWS:
        return False
    win = _WEB_WINDOWS[0]
    try:
        native = getattr(win, "native", None)
    except Exception:
        native = None
    if native is None:
        return False
    result = {"ok": False, "err": ""}

    def _do():
        wv = getattr(native, "webview", None)
        if wv is None:
            b = getattr(native, "browser", None)
            wv = getattr(b, "webview", None) if b is not None else None
        if wv is None:
            raise RuntimeError("找不到 WebView2 控件")
        core = getattr(wv, "CoreWebView2", None)
        if core is None:
            raise RuntimeError("WebView2 尚未初始化完成，请稍后再试")
        try:
            settings = core.Settings
            settings.AreDevToolsEnabled = True
            settings.AreBrowserAcceleratorKeysEnabled = True
            settings.AreDefaultContextMenusEnabled = True
            settings.AreDefaultScriptDialogsEnabled = True
        except Exception:
            pass
        core.OpenDevToolsWindow()
        result["ok"] = True

    try:
        from System import Action  # type: ignore

        if bool(getattr(native, "InvokeRequired", False)):
            native.Invoke(Action(_do))
        else:
            _do()
    except Exception as e:  # noqa: BLE001
        result["err"] = str(e)
    if result["err"]:
        raise RuntimeError(result["err"])
    return result["ok"]


def _open_default_browser(url: str) -> None:
    try:
        os.startfile(url)  # noqa: S606
    except Exception:
        import webbrowser

        webbrowser.open(url)


def _enable_embedded_features(win) -> None:
    """内嵌网页窗口（官网 / GitHub 等）：启用右键菜单、快捷键、下载与新窗口内嵌浏览。"""
    def _attempt(n: int = 0) -> None:
        try:
            native = getattr(win, "native", None)
        except Exception:
            native = None
        if native is None:
            if n < 80:
                threading.Timer(0.25, lambda: _attempt(n + 1)).start()
            return
        state = {"ok": False, "err": ""}

        def _do() -> None:
            try:
                wv = getattr(native, "webview", None)
                if wv is None:
                    b = getattr(native, "browser", None)
                    wv = getattr(b, "webview", None) if b is not None else None
                if wv is None:
                    return
                core = getattr(wv, "CoreWebView2", None)
                if core is None:
                    return
                settings = core.Settings
                settings.AreDefaultContextMenusEnabled = True
                settings.AreBrowserAcceleratorKeysEnabled = True
                settings.AreDevToolsEnabled = True
                settings.AreDefaultScriptDialogsEnabled = True
                settings.IsStatusBarEnabled = True
                settings.IsZoomControlEnabled = True
                try:
                    settings.IsGeneralAutofillEnabled = True
                except Exception:
                    pass
                state["ok"] = True
            except Exception as e:  # noqa: BLE001
                state["err"] = str(e)

        try:
            from System import Action  # type: ignore

            if bool(getattr(native, "InvokeRequired", False)):
                native.Invoke(Action(_do))
            else:
                _do()
        except Exception as e:  # noqa: BLE001
            state["err"] = str(e)
        if not state["ok"] and n < 80:
            threading.Timer(0.25, lambda: _attempt(n + 1)).start()

    threading.Thread(target=lambda: _attempt(0), name="hy-embed-init", daemon=True).start()


def _open_embedded_window(url: str, title: str) -> bool:
    """用 WebView2（pywebview 子窗口）内嵌打开官网 / GitHub。

    注意：内嵌网页窗口不强制黑色标题栏（保持系统默认标题栏），
    并开启 WebView2 右键菜单、快捷键与下载；主窗口仍保持黑色标题栏。
    """
    try:
        import webview  # type: ignore

        ex, ey = _centered_window_pos(1120, 760)
        win = webview.create_window(
            title, url, width=1120, height=760, x=ex, y=ey, min_size=(720, 520),
            background_color="#ffffff", text_select=True, zoomable=True,
        )
        if win is None:
            return False
        _WEB_WINDOWS.append(win)
        _bind_titlebar_events(win)
        _style_window_now(win, refresh=True)
        _enable_embedded_features(win)
        try:
            win.events.shown += lambda *_a: (_style_window_now(win, refresh=True), _enable_embedded_features(win))
            win.events.loaded += lambda *_a: _enable_embedded_features(win)
        except Exception:
            pass
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[webview] 内嵌窗口打开失败：{e}")
        return False


def _centered_window_pos(w: int, h: int) -> tuple:
    """一次性计算主屏工作区居中坐标，避免 WebView2 首次显示落在屏幕右下角。"""
    try:
        import ctypes
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

        rc = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0):
            sw = max(1, rc.right - rc.left)
            sh = max(1, rc.bottom - rc.top)
            return rc.left + max(0, (sw - w) // 2), rc.top + max(0, (sh - h) // 2)
    except Exception:
        pass
    return 100, 80


def run_webview(url: str, w: int, h: int) -> bool:
    try:
        import webview  # type: ignore
    except Exception as e:  # noqa: BLE001
        print(f"[webview] 未安装 pywebview：{e}")
        return False
    # 允许内嵌网页下载文件，并让 target=_blank 链接继续在 WebView2 内打开（不跳外部浏览器）
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    except Exception:
        pass
    try:
        x, y = _centered_window_pos(w, h)
        window = webview.create_window(
            "HyCraft 启动器", url,
            width=w, height=h, x=x, y=y, min_size=(1120, 700),
            background_color="#11131a", text_select=False, confirm_close=False,
        )
        _WEB_WINDOWS.append(window)
        _bind_titlebar_events(window)
        _bind_window_size_events(window)
        try:
            window.events.closing += lambda *_a: _stop_easter_egg_fx()
        except Exception:
            pass
        server.configure_window_hooks(embedded=_open_embedded_window, browser=_open_default_browser,
                                      devtools=_open_devtools, egg=_start_easter_egg_fx,
                                      egg_stop=_stop_easter_egg_fx)

        def on_start():
            try:
                window.events.shown.wait(10)
            except Exception:
                pass
            _style_window_now(window, refresh=True)
            _ensure_titlebar_thread()

        try:
            webview.start(on_start, gui="edgechromium", private_mode=False,
                          storage_path=str(config.app_dir() / "webview"))
            return True
        finally:
            _stop_easter_egg_fx()
    except Exception as e:  # noqa: BLE001
        server.EMBEDDED_OPENER = None
        print(f"[webview] 启动失败，改用浏览器模式：{e}")
        return False


def run_browser(url: str, w: int, h: int) -> None:
    # 优先用 Edge 的应用窗口（同样是 Chromium/WebView2 内核，看起来像独立应用）
    edge_paths = [
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    for p in edge_paths:
        if p.exists():
            ex, ey = _centered_window_pos(w, h)
            subprocess.Popen([str(p), f"--app={url}", f"--window-size={w},{h}",
                              f"--window-position={ex},{ey}",
                              "--disable-features=Translate", f"--user-data-dir={config.app_dir() / 'edge-profile'}"])
            return
    import webbrowser

    webbrowser.open(url)


def run_pick_dialog(mode: str, title: str, out_file: str) -> None:
    """供打包后的 EXE 以子进程方式弹出原生 tkinter 选择框，并把结果写入 out_file。"""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    try:
        root.wm_attributes("-topmost", 1)
        root.update()
        root.focus_force()
        if mode == "folder":
            picked = filedialog.askdirectory(title=title)
        else:
            picked = filedialog.askopenfilename(title=title, filetypes=[
                ("zip", "*.zip"), ("all", "*.*")])
    finally:
        try:
            root.destroy()
        except Exception:
            pass
    try:
        Path(out_file).write_text(picked or "", "utf-8")
    except Exception:
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--browser", action="store_true", help="强制使用浏览器窗口")
    ap.add_argument("--serve", action="store_true", help="只跑后台服务，不打开窗口（调试用）")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--settings", action="store_true", help="打开原生设置窗口")
    ap.add_argument("--pick-dialog", nargs=3, metavar=("MODE", "TITLE", "OUT"), help=argparse.SUPPRESS)
    args = ap.parse_args()

    if args.settings:
        from hycraft import native_settings

        native_settings.main()
        return 0
    if args.pick_dialog:
        run_pick_dialog(*args.pick_dialog)
        return 0

    cfg = config.load_config()
    size = _load_launcher_size()
    httpd, url = server.serve(port=args.port)
    print(f"HyCraft 启动器 已启动：{url}")
    print(f"游戏目录：{config.APP_DISPLAY} / config: {config.config_path()}")

    ok = False
    if args.serve:
        print(f"仅服务模式：{url}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        httpd.shutdown()
        return 0
    if not args.browser:
        ok = run_webview(url, *size)
    if not ok:
        run_browser(url, *size)
        print("已在浏览器窗口打开，关闭该窗口后按 Ctrl+C 结束服务。")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    httpd.shutdown()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        err = traceback.format_exc()
        try:
            logp = config.log_dir() / "launcher-error.log"
            logp.write_text(err, "utf-8")
        except Exception:
            logp = None
        try:
            import ctypes

            msg = "HyCraft 启动器发生错误：\n\n" + err[-1500:]
            if logp:
                msg += f"\n\n错误日志：{logp}"
            ctypes.windll.user32.MessageBoxW(None, msg, "HyCraft 启动器", 0x10)
        except Exception:
            pass
        sys.exit(1)