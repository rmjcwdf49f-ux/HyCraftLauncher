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

from hycraft import config, server  # noqa: E402

APP_ID = "HyCraftLauncher.Desktop.1"


def _set_dark_titlebar(win, dark: bool = True) -> None:
    try:
        import ctypes

        hwnd = ctypes.windll.user32.FindWindowW(None, "HyCraft 启动器")
        if hwnd:
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(ctypes.c_int(1 if dark else 0)), 4)
    except Exception:
        pass


def run_webview(url: str, w: int, h: int) -> bool:
    try:
        import webview  # type: ignore
    except Exception as e:  # noqa: BLE001
        print(f"[webview] 未安装 pywebview：{e}")
        return False
    try:
        window = webview.create_window(
            "HyCraft 启动器", url,
            width=w, height=h, min_size=(1120, 700),
            background_color="#11131a", text_select=False, confirm_close=False,
        )

        def on_start():
            time.sleep(1.2)
            try:
                dark = config.load_config().get("appearance") != "light"
                _set_dark_titlebar(window, dark)
            except Exception:
                pass

        webview.start(on_start, gui="edgechromium", private_mode=False, storage_path=str(config.app_dir() / "webview"))
        return True
    except Exception as e:  # noqa: BLE001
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
            subprocess.Popen([str(p), f"--app={url}", f"--window-size={w},{h}",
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
    size = (1280, 820)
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