# -*- coding: utf-8 -*-
"""原生 Tkinter 设置窗口（独立进程运行，读写同一份 config.json）。

启动：python -m hycraft.native_settings
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional

from . import config, launch, mcpath

FONT = "Microsoft YaHei UI"

DARK = {
    "bg": "#14161b", "panel": "#1b1e25", "card": "#22252e", "card2": "#262a34",
    "text": "#e8ebf2", "sub": "#98a1b3", "line": "#313644", "input": "#171a21",
    "hover": "#2b3040", "danger": "#e05561",
}
LIGHT = {
    "bg": "#eef1f7", "panel": "#ffffff", "card": "#f7f9fd", "card2": "#eef2f9",
    "text": "#1b1f27", "sub": "#6b7488", "line": "#dbe1ec", "input": "#ffffff",
    "hover": "#e6ecf7", "danger": "#c9404c",
}


def system_is_dark() -> bool:
    try:
        import winreg

        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        return int(v) == 0
    except Exception:
        return True


def resolve_palette(cfg: Dict[str, Any]) -> Dict[str, str]:
    mode = cfg.get("appearance", "system")
    dark = mode == "dark" or (mode == "system" and system_is_dark())
    return dict(DARK if dark else LIGHT)


class Toggle(tk.Canvas):
    """手绘开关，比 ttk.Checkbutton 好看很多。"""

    def __init__(self, master, value: bool, command: Callable[[bool], None], pal, accent):
        super().__init__(master, width=46, height=24, bg=pal["card"], highlightthickness=0, bd=0)
        self.value = bool(value)
        self.command = command
        self.pal = pal
        self.accent = accent
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self._draw(hover=True))
        self.bind("<Leave>", lambda e: self._draw(hover=False))
        self._draw()

    def _round(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
               x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.create_polygon(pts, smooth=True, **kw)

    def _draw(self, hover=False):
        self.delete("all")
        self.configure(bg=self.pal["card"])
        on = self.value
        track = self.accent if on else ("#3a4152" if self.pal is DARK else "#c9d2e2")
        if hover:
            track = track if on else ("#454d61" if self.pal is DARK else "#bcc7da")
        self._round(2, 3, 44, 21, 9, fill=track, outline="")
        knob = 15 if not on else 15
        cx = 11 if not on else 33
        self.create_oval(cx - knob / 2, 12 - knob / 2 + 0, cx + knob / 2, 12 + knob / 2,
                         fill="#ffffff", outline="")

    def _click(self, _e):
        self.value = not self.value
        self.command(self.value)
        self._draw()


class Segmented(tk.Frame):
    def __init__(self, master, options: List[tuple], value: str, command, pal, accent):
        super().__init__(master, bg=pal["card2"], padx=3, pady=3)
        self.pal = pal
        self.accent = accent
        self.command = command
        self.value = value
        self.labels = {}
        for key, text in options:
            lb = tk.Label(self, text=text, font=(FONT, 9), padx=12, pady=4, cursor="hand2")
            lb.grid(row=0, column=len(self.labels), padx=2)
            lb.bind("<Button-1>", lambda e, k=key: self.select(k))
            self.labels[key] = lb
        self._paint()

    def _paint(self):
        for k, lb in self.labels.items():
            active = k == self.value
            lb.configure(bg=self.accent if active else self.pal["card2"],
                         fg="#ffffff" if active else self.pal["sub"])

    def select(self, key):
        self.value = key
        self._paint()
        self.command(key)


NAV_ICONS = {
    "launch": ["..XX....", ".XXXX...", ".XXXXXX.", ".XXXXXXX", ".XXXXXX.", ".XXXX...", "..XX....", "........"],
    "game": ["..XXXX..", ".X....X.", "X..XX..X", "X..XX..X", "X......X", ".X.XX.X.", "..XXXX..", "........"],
    "download": ["...XX...", "...XX...", "...XX...", "X..XX..X", "XX.XX.XX", ".XXXXXX.", "..XXXX..", "........"],
    "ui": ["..XXXX..", ".XXXXXX.", "XX.XX.XX", "XXX..XXX", "XXX..XXX", "XX.XX.XX", ".XXXXXX.", "..XXXX.."],
    "account": ["..XXXX..", "..XXXX..", "...XX...", ".XXXXXX.", "XXXXXXXX", "XXXXXXXX", "XX.XX.XX", "........"],
    "advanced": ["......XX", ".....XXX", "....XXX.", "...XXX..", ".XXXX...", "XXXX....", "XX......", "........"],
    "about": ["...XX...", "........", "...XX...", "...XX...", "...XX...", "...XX...", "...XX...", "........"],
}


def draw_nav_icon(cv: tk.Canvas, kind: str, color: str, bg: str, scale: int = 2):
    cv.delete("all")
    cv.configure(bg=bg)
    rows = NAV_ICONS.get(kind, NAV_ICONS["about"])
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "X":
                cv.create_rectangle(x * scale, y * scale, (x + 1) * scale, (y + 1) * scale,
                                    fill=color, outline="")


class SettingsApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = config.load_config()
        self.pal = resolve_palette(self.cfg)
        self.themes = {t["id"]: t for t in config.theme_meta()}
        self.accent = self.themes.get(self.cfg.get("theme", "classic"), {}).get("accent", "#5dbb3f")
        self.dirty = False
        self.section = "launch"

        root.title("设置 · HyCraft 启动器")
        root.minsize(880, 600)
        root.configure(bg=self.pal["bg"])
        self._center()
        self._style()
        self._dark_titlebar()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Escape>", lambda e: self.on_close())

    # ---------------- 外观
    def _center(self):
        # 只计算一次居中位置并设置 geometry，不做 update_idletasks / 二次移动，打开更快且不会偏移
        w, h = 1000, 680
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _dark_titlebar(self):
        try:
            import ctypes

            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            dark = 1 if self.pal is DARK else 0
            for attr in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(ctypes.c_int(dark)), 4)
        except Exception:
            pass

    def _style(self):
        p = self.pal
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("TCombobox", fieldbackground=p["input"], background=p["card"],
                     foreground=p["text"], arrowcolor=p["text"], bordercolor=p["line"],
                     lightcolor=p["line"], darkcolor=p["line"], padding=5)
        st.map("TCombobox", fieldbackground=[("readonly", p["input"])],
               foreground=[("readonly", p["text"])],
               selectbackground=[("readonly", p["input"])],
               selectforeground=[("readonly", p["text"])])
        self.root.option_add("*TCombobox*Listbox.background", p["card"])
        self.root.option_add("*TCombobox*Listbox.foreground", p["text"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", self.accent)
        self.root.option_add("*TCombobox*Listbox.font", (FONT, 9))
        st.configure("Hy.Horizontal.TScale", background=p["card"], troughcolor=p["card2"],
                     bordercolor=p["card"], lightcolor=self.accent, darkcolor=self.accent,
                     sliderrelief="flat")
        # 滚动条（加宽，方便触屏拖动）
        st.configure("Hy.Vertical.TScrollbar", background=p["panel"], troughcolor=p["bg"],
                     bordercolor=p["bg"], arrowcolor=p["sub"], gripcount=0, arrowsize=12,
                     width=18)

    # ---------------- 布局
    def _build(self):
        p = self.pal
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=1)

        side = tk.Frame(self.root, bg=p["panel"], width=228)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)

        head = tk.Frame(side, bg=p["panel"])
        head.pack(fill="x", padx=22, pady=(24, 6))
        tk.Label(head, text="设置", font=(FONT, 17, "bold"), bg=p["panel"], fg=p["text"]).pack(anchor="w")
        tk.Label(head, text="HyCraft Launcher", font=(FONT, 8), bg=p["panel"],
                 fg=p["sub"]).pack(anchor="w", pady=(2, 0))

        self.nav_items = [
            ("launch", "启动与 Java", "launch"), ("game", "游戏", "game"),
            ("download", "下载", "download"), ("ui", "界面与主题", "ui"),
            ("account", "账户", "account"), ("advanced", "高级", "advanced"),
            ("about", "关于", "about"),
        ]
        navbox = tk.Frame(side, bg=p["panel"])
        navbox.pack(fill="x", padx=14, pady=(18, 0))
        self.nav_widgets = {}
        for key, label, icon in self.nav_items:
            row = tk.Frame(navbox, bg=p["panel"], cursor="hand2")
            row.pack(fill="x", pady=1)
            bar = tk.Frame(row, bg=p["panel"], width=3)
            bar.pack(side="left", fill="y")
            ico = tk.Canvas(row, width=16, height=16, bg=p["panel"], highlightthickness=0)
            ico.pack(side="left", padx=(12, 8), pady=9)
            draw_nav_icon(ico, icon, p["sub"], p["panel"])
            lb = tk.Label(row, text=label, anchor="w", font=(FONT, 10),
                          bg=p["panel"], fg=p["sub"], padx=2, pady=9)
            lb.pack(side="left", fill="x", expand=True)
            for w in (row, lb, ico):
                w.bind("<Button-1>", lambda e, k=key: self.switch(k))
                w.bind("<Enter>", lambda e, k=key: self._nav_hover(k, True))
                w.bind("<Leave>", lambda e, k=key: self._nav_hover(k, False))
            self.nav_widgets[key] = (row, lb, bar, ico)

        foot = tk.Frame(side, bg=p["panel"])
        foot.pack(side="bottom", fill="x", padx=18, pady=18)
        self._flat_button(foot, "恢复默认设置", self.reset_all, ghost=True).pack(fill="x", pady=(0, 8))
        self._flat_button(foot, "保存并关闭", self.on_close, primary=True).pack(fill="x")

        right = tk.Frame(self.root, bg=p["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_rowconfigure(0, weight=1)
        right.grid_columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(right, bg=p["bg"], highlightthickness=0, bd=0,
                                yscrollincrement=20)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        vsb = ttk.Scrollbar(right, orient="vertical", command=self.canvas.yview,
                            style="Hy.Vertical.TScrollbar")
        vsb.grid(row=0, column=1, sticky="ns")
        self.canvas.configure(yscrollcommand=vsb.set)

        self.content = tk.Frame(self.canvas, bg=p["bg"])
        self.win = self.canvas.create_window((0, 0), window=self.content, anchor="nw")
        self.content.bind("<Configure>",
                          lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",
                         lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        # 触屏 / 鼠标按住拖动滚动（普通 Frame / Label 区域）
        self._drag_last_y = None
        self._drag_accum = 0
        self.canvas.bind("<ButtonPress-1>", self._drag_start, add="+")
        self.canvas.bind("<B1-Motion>", self._drag_move, add="+")
        self.canvas.bind("<ButtonRelease-1>", self._drag_end, add="+")

        self.topbar = tk.Frame(right, bg=p["bg"])
        self.topbar.grid(row=0, column=0, sticky="new", padx=(34, 30), pady=(22, 0))
        self.title_lb = tk.Label(self.topbar, text="", font=(FONT, 18, "bold"),
                                 bg=p["bg"], fg=p["text"], anchor="w")
        self.title_lb.pack(side="left")
        self.sub_lb = tk.Label(self.topbar, text="", font=(FONT, 9), bg=p["bg"], fg=p["sub"])
        self.sub_lb.pack(side="left", padx=(12, 0), pady=(6, 0))

        self.switch("launch")

    def _on_wheel(self, e):
        try:
            self.canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except Exception:
            pass

    def _drag_start(self, e):
        self._drag_last_y = e.y_root
        self._drag_accum = 0

    def _drag_end(self, _e=None):
        self._drag_last_y = None
        self._drag_accum = 0

    def _drag_move(self, e):
        if self._drag_last_y is None:
            self._drag_last_y = e.y_root
            return
        dy = self._drag_last_y - e.y_root
        self._drag_last_y = e.y_root
        if not dy:
            return
        self._drag_accum += dy
        steps = int(self._drag_accum / 20)
        if steps:
            self.canvas.yview_scroll(steps, "units")
            self._drag_accum -= steps * 20

    def _bind_touch_scroll(self, widget):
        """给内容区的 Frame / Label 绑定按住拖动滚动，触屏手指滑动也能滚。"""
        if getattr(widget, "_hy_button", False):
            return
        try:
            cls = widget.winfo_class()
        except Exception:
            cls = ""
        if cls in ("Frame", "Labelframe", "TFrame", "Label"):
            widget.bind("<ButtonPress-1>", self._drag_start, add="+")
            widget.bind("<B1-Motion>", self._drag_move, add="+")
            widget.bind("<ButtonRelease-1>", self._drag_end, add="+")
        for child in widget.winfo_children():
            self._bind_touch_scroll(child)

    def _nav_hover(self, key, on):
        row, lb, bar, ico = self.nav_widgets[key]
        if key == self.section:
            return
        fg = self.pal["text"] if on else self.pal["sub"]
        bg = self.pal["hover"] if on else self.pal["panel"]
        lb.configure(fg=fg, bg=bg)
        row.configure(bg=bg)
        ico.configure(bg=bg)
        draw_nav_icon(ico, dict((k, i) for k, _l, i in self.nav_items)[key], fg, bg)

    def _paint_nav(self):
        icon_of = {k: i for k, _l, i in self.nav_items}
        for key, (row, lb, bar, ico) in self.nav_widgets.items():
            active = key == self.section
            bg = self.pal["card"] if active else self.pal["panel"]
            fg = self.pal["text"] if active else self.pal["sub"]
            row.configure(bg=bg)
            lb.configure(bg=bg, fg=fg, font=(FONT, 10, "bold" if active else "normal"))
            bar.configure(bg=self.accent if active else bg)
            ico.configure(bg=bg)
            draw_nav_icon(ico, icon_of[key], self.accent if active else fg, bg)

    def switch(self, key: str):
        self.section = key
        self._paint_nav()
        titles = {
            "launch": ("启动与 Java", "内存、Java 运行时与启动行为"),
            "game": ("游戏", "窗口、版本隔离与启动参数"),
            "download": ("下载", "下载源、并发与模组来源"),
            "ui": ("界面与主题", "配色、深色模式与列表密度"),
            "account": ("账户", "微软登录与第三方皮肤站"),
            "advanced": ("高级", "启动器目录、代理与调试"),
            "about": ("关于", "版本信息与日志"),
        }
        t, s = titles.get(key, ("", ""))
        self.title_lb.configure(text=t)
        self.sub_lb.configure(text=s)
        for w in self.content.winfo_children():
            w.destroy()
        builder = {
            "launch": self.sec_launch, "game": self.sec_game, "download": self.sec_download,
            "ui": self.sec_ui, "account": self.sec_account, "advanced": self.sec_advanced,
            "about": self.sec_about,
        }.get(key)
        if builder:
            builder()
        self._bind_touch_scroll(self.content)
        self.canvas.yview_moveto(0)

    # ---------------- 通用控件
    def card(self, title: str = "", desc: str = "") -> tk.Frame:
        p = self.pal
        outer = tk.Frame(self.content, bg=p["card"], highlightbackground=p["line"],
                         highlightthickness=1)
        outer.pack(fill="x", padx=(34, 30), pady=(0, 14))
        if title:
            hd = tk.Frame(outer, bg=p["card"])
            hd.pack(fill="x", padx=18, pady=(14, 2))
            tk.Label(hd, text=title, font=(FONT, 11, "bold"), bg=p["card"],
                     fg=p["text"]).pack(anchor="w")
            if desc:
                tk.Label(hd, text=desc, font=(FONT, 8), bg=p["card"], fg=p["sub"],
                         justify="left", wraplength=660).pack(anchor="w", pady=(2, 0))
        body = tk.Frame(outer, bg=p["card"])
        body.pack(fill="x", padx=18, pady=(6, 14))
        return body

    def row(self, parent, label: str, desc: str = "") -> tk.Frame:
        p = self.pal
        wrap = tk.Frame(parent, bg=p["card"])
        wrap.pack(fill="x", pady=7)
        left = tk.Frame(wrap, bg=p["card"])
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=label, font=(FONT, 10), bg=p["card"], fg=p["text"],
                 anchor="w").pack(anchor="w")
        if desc:
            tk.Label(left, text=desc, font=(FONT, 8), bg=p["card"], fg=p["sub"],
                     anchor="w", justify="left", wraplength=520).pack(anchor="w")
        right = tk.Frame(wrap, bg=p["card"])
        right.pack(side="right", padx=(16, 0))
        return right

    def toggle_row(self, parent, label: str, key: str, desc: str = ""):
        right = self.row(parent, label, desc)

        def cb(v):
            self.cfg[key] = v
            self.dirty = True

        Toggle(right, bool(self.cfg.get(key)), cb, self.pal, self.accent).pack()

    def entry_row(self, parent, label: str, key: str, desc: str = "", width: int = 34,
                  browse: Optional[str] = None, placeholder: str = ""):
        right = self.row(parent, label, desc)
        var = tk.StringVar(value=str(self.cfg.get(key, "") or ""))
        e = tk.Entry(right, textvariable=var, width=width, font=(FONT, 9),
                     bg=self.pal["input"], fg=self.pal["text"], insertbackground=self.pal["text"],
                     relief="flat", highlightthickness=1, highlightbackground=self.pal["line"],
                     highlightcolor=self.accent)
        e.pack(side="left", ipady=5, ipadx=6)

        def on_change(*_):
            self.cfg[key] = var.get()
            self.dirty = True

        var.trace_add("write", on_change)
        if browse == "folder":
            self._flat_button(right, "浏览…", lambda: self._pick_folder(var), ghost=True).pack(side="left", padx=6)
        elif browse == "file":
            self._flat_button(right, "浏览…", lambda: self._pick_file(var), ghost=True).pack(side="left", padx=6)
        return var

    def combo_row(self, parent, label: str, key: str, values: List[str], desc: str = "",
                  width: int = 26, mapping: Optional[Dict[str, str]] = None):
        right = self.row(parent, label, desc)
        rev = {v: k for k, v in (mapping or {}).items()}
        cur = self.cfg.get(key, "")
        shown = (mapping or {}).get(cur, cur)
        var = tk.StringVar(value=shown)
        cb = ttk.Combobox(right, textvariable=var, values=values, state="readonly", width=width,
                          font=(FONT, 9))
        cb.pack(side="left")
        if shown not in values and values:
            cb.set(shown or values[0])

        def on_sel(*_):
            v = var.get()
            self.cfg[key] = rev.get(v, v)
            self.dirty = True

        cb.bind("<<ComboboxSelected>>", on_sel)
        return cb

    def slider_row(self, parent, label: str, key: str, frm: int, to: int, step: int = 1,
                   desc: str = "", suffix: str = "", allow_zero: bool = False):
        right = self.row(parent, label, desc)
        val_lb = tk.Label(right, text="", font=(FONT, 9, "bold"), bg=self.pal["card"],
                          fg=self.accent, width=9, anchor="e")
        val_lb.pack(side="left", padx=(8, 0))
        var = tk.DoubleVar(value=float(self.cfg.get(key, frm) or 0))

        def fmt(v):
            return f"{int(round(v))}{suffix}"

        def upd(*_):
            v = int(round(var.get() / step) * step)
            self.cfg[key] = v
            self.dirty = True
            val_lb.configure(text=fmt(v))
            if allow_zero and v == 0:
                val_lb.configure(text="跟随全局")

        s = ttk.Scale(right, from_=frm, to=to, orient="horizontal", length=230,
                      style="Hy.Horizontal.TScale", variable=var, command=lambda e: upd())
        s.pack(side="left")
        upd()
        return s

    def _flat_button(self, parent, text: str, command, primary: bool = False, ghost: bool = False,
                     danger: bool = False) -> tk.Frame:
        p = self.pal
        bg = self.accent if primary else (p["danger"] if danger else p["card2"])
        fg = "#ffffff" if primary or danger else p["text"]
        f = tk.Frame(parent, bg=bg, cursor="hand2",
                     highlightbackground=self.accent if ghost else bg, highlightthickness=1 if ghost else 0)
        f._hy_button = True
        lb = tk.Label(f, text=text, bg=bg, fg=fg, font=(FONT, 9, "bold" if primary else "normal"),
                      padx=14, pady=8)
        lb.pack()
        hover_bg = self._shade(bg, -12 if primary else 8)

        def enter(_):
            f.configure(bg=hover_bg)
            lb.configure(bg=hover_bg)

        def leave(_):
            f.configure(bg=bg)
            lb.configure(bg=bg)

        for w in (f, lb):
            w.bind("<Button-1>", lambda e: command())
            w.bind("<Enter>", enter)
            w.bind("<Leave>", leave)
        return f

    @staticmethod
    def _shade(hex_color: str, delta: int) -> str:
        try:
            h = hex_color.lstrip("#")
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            r = max(0, min(255, r + delta))
            g = max(0, min(255, g + delta))
            b = max(0, min(255, b + delta))
            return f"#{r:02x}{g:02x}{b:02x}"
        except Exception:
            return hex_color

    def _pick_folder(self, var: tk.StringVar):
        d = filedialog.askdirectory(title="选择文件夹")
        if d:
            var.set(os.path.normpath(d))

    def _pick_file(self, var: tk.StringVar):
        f = filedialog.askopenfilename(title="选择 java.exe",
                                       filetypes=[("Java 可执行文件", "java.exe"), ("所有文件", "*.*")])
        if f:
            var.set(os.path.normpath(f))

    # ---------------- 各分区
    def sec_launch(self):
        javas = launch.scan_javas()
        body = self.card("Java 运行时", f"已检测到 {len(javas)} 个 Java，内存上限 {launch.total_ram_mb()} MB")
        right = self.row(body, "Java 路径", "留空则按版本需求自动选择（推荐）")
        var = tk.StringVar(value=self.cfg.get("javaPath", ""))
        e = tk.Entry(right, textvariable=var, width=40, font=(FONT, 9), bg=self.pal["input"],
                     fg=self.pal["text"], relief="flat", highlightthickness=1,
                     highlightbackground=self.pal["line"], insertbackground=self.pal["text"])
        e.pack(side="left", ipady=5, ipadx=6)

        def chg(*_):
            self.cfg["javaPath"] = var.get()
            self.dirty = True

        var.trace_add("write", chg)
        self._flat_button(right, "浏览…", lambda: self._pick_file(var), ghost=True).pack(side="left", padx=6)

        if javas:
            lst = tk.Frame(body, bg=self.pal["card"])
            lst.pack(fill="x", pady=(0, 6))
            for j in javas[:6]:
                rowf = tk.Frame(lst, bg=self.pal["card2"])
                rowf.pack(fill="x", pady=1)
                tk.Label(rowf, text=f"Java {j['major'] or '?'}", font=(FONT, 9, "bold"),
                         bg=self.pal["card2"], fg=self.accent, width=9, anchor="w").pack(side="left", padx=8, pady=4)
                tk.Label(rowf, text=j["path"], font=(FONT, 8), bg=self.pal["card2"],
                         fg=self.pal["sub"], anchor="w").pack(side="left", fill="x", expand=True)

        b2 = self.card("内存")
        right = self.row(b2, "自动分配内存", "根据物理内存自动给出（推荐）")
        auto = self.cfg.get("memoryMode") != "custom"
        Toggle(right, auto, lambda v: self._set_automem(v), self.pal, self.accent).pack()
        self.slider_row(b2, "最大内存", "memoryMB", 1024, max(2048, launch.total_ram_mb()), 512,
                        "建议不超过物理内存的一半", " MB")
        self.slider_row(b2, "最小内存", "minMemoryMB", 256, 4096, 256, "Xms", " MB")

        b3 = self.card("启动行为")
        self.toggle_row(b3, "启动前检查并补全资源文件", "checkAssets", "缺失的依赖库 / assets 会自动下载")
        self.toggle_row(b3, "版本隔离", "versionIsolation", "每个版本使用独立的 mods、存档、配置")
        self.toggle_row(b3, "启动后关闭启动器", "closeAfterLaunch")
        self.toggle_row(b3, "在启动器内显示游戏日志", "showGameLog")
        self.entry_row(b3, "JVM 参数", "javaArgs", "内存与 GC 参数之外附加的 JVM 参数", width=52)
        self.entry_row(b3, "额外 JVM 参数", "jvmArgsExtra", "会追加在 JVM 参数之后", width=52)

    def _set_automem(self, v: bool):
        self.cfg["_autoMem"] = v
        self.cfg["memoryMode"] = "auto" if v else "custom"
        self.dirty = True

    def sec_game(self):
        b = self.card("窗口")
        self.slider_row(b, "窗口宽度", "windowWidth", 640, 3840, 10, "像素", " px")
        self.slider_row(b, "窗口高度", "windowHeight", 480, 2160, 10, "像素", " px")
        self.toggle_row(b, "全屏启动", "fullscreen")

        b2 = self.card("游戏参数")
        self.entry_row(b2, "游戏参数", "gameArgsExtra", "例如 --demo / --server 之类的附加参数", width=52)
        self.entry_row(b2, "自动进入服务器", "serverToJoin", "格式 ip:port，留空则不自动进入", width=34)

        b2b = self.card("退出世界后自动关闭游戏（仿网易版）",
                        "仅当从版本详情的世界列表「直接启动世界」时生效；正常启动游戏进入主界面后再进入世界不受影响")
        self.toggle_row(b2b, "退出世界后自动关闭游戏（保存完成后）", "exitWorldCloseGame",
                        "直接启动世界后，检测到退出世界并等待存档保存完成，自动关闭游戏进程（仿网易版）；正常方式启动游戏不受影响")

        b3 = self.card("当前游戏目录")
        row = tk.Frame(b3, bg=self.pal["card"])
        row.pack(fill="x", pady=4)
        path = str(mcpath.resolve_mc_folder(self.cfg))
        var = tk.StringVar(value=self.cfg.get("mcFolder", ""))
        e = tk.Entry(row, textvariable=var, width=52, font=(FONT, 9), bg=self.pal["input"],
                     fg=self.pal["text"], relief="flat", highlightthickness=1,
                     highlightbackground=self.pal["line"], insertbackground=self.pal["text"])
        e.pack(side="left", ipady=5, ipadx=6)

        def chg(*_):
            self.cfg["mcFolder"] = var.get()
            self.dirty = True

        var.trace_add("write", chg)
        self._flat_button(row, "浏览…", lambda: self._pick_folder(var), ghost=True).pack(side="left", padx=6)
        tk.Label(b3, text=f"实际使用：{path}", font=(FONT, 8), bg=self.pal["card"],
                 fg=self.pal["sub"], anchor="w").pack(anchor="w", pady=(4, 0))
        cands = mcpath.candidate_folders()
        if cands:
            tk.Label(b3, text="检测到的目录", font=(FONT, 9, "bold"), bg=self.pal["card"],
                     fg=self.pal["text"]).pack(anchor="w", pady=(10, 2))
            for c in cands[:5]:
                r = tk.Frame(b3, bg=self.pal["card2"])
                r.pack(fill="x", pady=1)
                tk.Label(r, text=c["label"], font=(FONT, 8, "bold"), bg=self.pal["card2"],
                         fg=self.accent, width=14, anchor="w").pack(side="left", padx=8, pady=3)
                tk.Label(r, text=c["path"], font=(FONT, 8), bg=self.pal["card2"],
                         fg=self.pal["sub"], anchor="w").pack(side="left", fill="x", expand=True)
                lb = tk.Label(r, text="使用", font=(FONT, 8), bg=self.pal["card2"],
                              fg=self.accent, cursor="hand2")
                lb.pack(side="right", padx=10)
                lb.bind("<Button-1>", lambda e, pth=c["path"], v=var: v.set(pth))

        b4 = self.card("基岩版")
        self.combo_row(b4, "启动模式", "bedrockMode",
                       ["普通启动", "编辑器模式", "商店页面", "添加并进入服务器", "自定义参数"],
                       "通过 minecraft:// 专属协议唤起，可传不同参数",
                       mapping={"normal": "普通启动", "editor": "编辑器模式", "store": "商店页面",
                                "server": "添加并进入服务器", "custom": "自定义参数"})
        self.entry_row(b4, "附加参数", "bedrockParams",
                       "例如 editor=true 或 127.0.0.1:19132（配合启动模式）", width=44)
        pk = mcpath.bedrock_packages()
        tk.Label(b4, text=("已检测到：" + "、".join(p["label"] for p in pk)) if pk
                 else "未检测到基岩版（Microsoft.MinecraftUWP 包）",
                 font=(FONT, 8), bg=self.pal["card"], fg=self.pal["sub"]).pack(anchor="w", pady=(6, 0))

    def sec_download(self):
        b = self.card("下载源", "官方源慢时可以切换国内镜像（BMCLAPI），失败会自动回退官方")
        right = self.row(b, "版本与资源下载源")
        seg = Segmented(right, [("official", "官方"), ("bmclapi", "国内镜像"),
                                ("mirror", "备用官方")],
                        self.cfg.get("downloadSource", "official"),
                        lambda v: self._set("downloadSource", v), self.pal, self.accent)
        seg.pack()

        b2 = self.card("性能")
        self.slider_row(b2, "并发线程数", "downloadThreads", 4, 64, 4, "线程越多越快，但容易被限速", " 线程")
        self.slider_row(b2, "超时时间", "downloadTimeout", 5, 60, 5, "", " 秒")
        self.slider_row(b2, "重试次数", "downloadRetry", 1, 10, 1, "", " 次")
        self.toggle_row(b2, "下载完成后自动选中该版本", "autoSelectDownloadVersion")

        b3 = self.card("模组与材质来源")
        right = self.row(b3, "默认模组源", "没有 CurseForge API Key 时会自动使用 MCIM 国内镜像")
        Segmented(right, [("modrinth", "Modrinth"), ("curseforge", "CurseForge")],
                  self.cfg.get("modSource", "modrinth"),
                  lambda v: self._set("modSource", v), self.pal, self.accent).pack()
        self.entry_row(b3, "CurseForge API Key", "curseforgeApiKey",
                       "留空则通过 MCIM 国内镜像访问 CurseForge（无需 Key），也可在 console.curseforge.com 免费申请", width=44)

    def _set(self, key, value):
        self.cfg[key] = value
        self.dirty = True

    def sec_ui(self):
        b = self.card("主题", "配色会同时应用到启动器界面与原生设置窗口")
        grid = tk.Frame(b, bg=self.pal["card"])
        grid.pack(fill="x", pady=6)
        for i, t in enumerate(config.theme_meta()):
            cell = tk.Frame(grid, bg=self.pal["card"], cursor="hand2")
            cell.grid(row=i // 5, column=i % 5, padx=4, pady=4, sticky="w")
            sw = tk.Canvas(cell, width=110, height=58, bg=self.pal["card"], highlightthickness=0)
            sw.pack()
            self._theme_swatch(sw, t, t["id"] == self.cfg.get("theme"))
            lb = tk.Label(cell, text=t["name"], font=(FONT, 8), bg=self.pal["card"],
                          fg=self.pal["text"] if t["id"] == self.cfg.get("theme") else self.pal["sub"])
            lb.pack()
            for w in (sw, lb):
                w.bind("<Button-1>", lambda e, tid=t["id"]: self._pick_theme(tid))

        b2 = self.card("外观")
        right = self.row(b2, "深色模式", "跟随系统会读取 Windows 的应用主题设置")
        Segmented(right, [("system", "跟随系统"), ("light", "浅色"), ("dark", "深色")],
                  self.cfg.get("appearance", "system"),
                  lambda v: self._set_appearance(v), self.pal, self.accent).pack()

        b3 = self.card("界面细节")
        self.toggle_row(b3, "动画效果", "animations", "视差、悬浮与页面切换动画")
        self.toggle_row(b3, "像素风标题", "pixelTitle", "标题使用像素阴影描边")
        self.toggle_row(b3, "紧凑版本列表", "compactList")
        self.toggle_row(b3, "版本列表显示快照", "showSnapshots")
        self.toggle_row(b3, "版本列表显示远古版本", "showOldVersions")
        self.toggle_row(b3, "启动时检查更新", "checkUpdate")

    def _theme_swatch(self, cv: tk.Canvas, t: Dict[str, str], active: bool):
        cv.delete("all")
        cv.create_rectangle(1, 1, 109, 57, fill=self.pal["card2"],
                            outline=t["accent"] if active else self.pal["line"],
                            width=2 if active else 1)
        cv.create_rectangle(1, 1, 109, 17, fill=t["accent"], outline="")
        cv.create_rectangle(1, 17, 109, 24, fill=t["accent2"], outline="")
        cv.create_rectangle(9, 32, 41, 50, fill=t["accent"], outline="")
        cv.create_rectangle(45, 32, 81, 50, fill=self.pal["card"], outline="")

    def _pick_theme(self, tid: str):
        self.cfg["theme"] = tid
        self.accent = self.themes.get(tid, {}).get("accent", "#5dbb3f")
        self.dirty = True
        self.save()
        self._repaint_all()

    def _set_appearance(self, v: str):
        self.cfg["appearance"] = v
        self.dirty = True
        self.save()
        self._repaint_all()

    def _repaint_all(self):
        self.pal = resolve_palette(self.cfg)
        self.root.configure(bg=self.pal["bg"])
        for w in self.root.winfo_children():
            w.destroy()
        self._style()
        self._dark_titlebar()
        self._build()

    def sec_account(self):
        b = self.card("微软账户登录", "使用 Minecraft 官方客户端 ID 授权，无需申请 Azure 应用")
        tk.Label(b, text="登录入口：主界面「账户」卡片 → 添加账户 → Microsoft。\n"
                         "点「打开微软登录页面」在浏览器完成登录，再把跳转后的地址栏链接粘贴回来即可。",
                 font=(FONT, 8), bg=self.pal["card"], fg=self.pal["sub"],
                 justify="left").pack(anchor="w", pady=(4, 0))

        b2 = self.card("LittleSkin", "使用 Yggdrasil 外置登录，启动时自动注入 authlib-injector")
        tk.Label(b2, text="认证服务器：https://littleskin.cn/api/yggdrasil\n"
                          "登录入口：主界面「账户」→ 添加账户 → LittleSkin",
                 font=(FONT, 9), bg=self.pal["card"], fg=self.pal["sub"],
                 justify="left").pack(anchor="w", pady=4)

        accs = config.load_accounts()
        b3 = self.card("已保存的账户", f"共 {len(accs.get('list', []))} 个")
        for a in accs.get("list", []):
            r = tk.Frame(b3, bg=self.pal["card2"])
            r.pack(fill="x", pady=1)
            tk.Label(r, text=a.get("name", "?"), font=(FONT, 9, "bold"), bg=self.pal["card2"],
                     fg=self.pal["text"], width=20, anchor="w").pack(side="left", padx=8, pady=4)
            tk.Label(r, text={"offline": "离线", "microsoft": "Microsoft", "littleskin": "LittleSkin"}
                     .get(a.get("type"), a.get("type")), font=(FONT, 8), bg=self.pal["card2"],
                     fg=self.pal["sub"]).pack(side="left")
            if a.get("id") == accs.get("selected"):
                tk.Label(r, text="当前", font=(FONT, 8), bg=self.pal["card2"],
                         fg=self.accent).pack(side="right", padx=10)
        if not accs.get("list"):
            tk.Label(b3, text="还没有账户，去主界面添加一个吧。", font=(FONT, 9), bg=self.pal["card"],
                     fg=self.pal["sub"]).pack(anchor="w")

    def sec_advanced(self):
        b = self.card("目录")
        for label, p in (("启动器数据", config.app_dir()), ("游戏日志", config.log_dir()),
                         ("配置文件", config.config_path())):
            r = tk.Frame(b, bg=self.pal["card"])
            r.pack(fill="x", pady=4)
            tk.Label(r, text=label, font=(FONT, 9, "bold"), bg=self.pal["card"],
                     fg=self.pal["text"], width=10, anchor="w").pack(side="left")
            tk.Label(r, text=str(p), font=(FONT, 8), bg=self.pal["card"], fg=self.pal["sub"],
                     anchor="w").pack(side="left", fill="x", expand=True)
            self._flat_button(r, "打开", lambda pp=p: os.startfile(str(pp.parent if pp.suffix else pp)),
                              ghost=True).pack(side="right")

        b2 = self.card("网络")
        self.entry_row(b2, "HTTP 代理", "proxy", "例如 http://127.0.0.1:7890，留空为直连", width=36)
        self.toggle_row(b2, "调试模式", "debugMode", "输出更详细的日志，便于排查启动失败")
        self.entry_row(b2, "界面语言", "language", "目前提供 zh-CN", width=12)

        b3 = self.card("基岩版协议")
        for line in [
            "minecraft://                          普通启动",
            "minecraft://?editor=true              编辑器模式",
            "minecraft://?showStoreOffer=true      商店页面",
            "minecraft://?addExternalServer=名|ip:端口   添加服务器并进入",
        ]:
            tk.Label(b3, text=line, font=("Consolas", 9), bg=self.pal["card"], fg=self.pal["sub"],
                     anchor="w").pack(anchor="w")

        b4 = self.card("危险操作")
        r = tk.Frame(b4, bg=self.pal["card"])
        r.pack(fill="x")
        tk.Label(r, text="清空下载缓存（不会删除游戏文件）", font=(FONT, 9), bg=self.pal["card"],
                 fg=self.pal["text"]).pack(side="left")
        self._flat_button(r, "清空缓存", self.clear_cache, ghost=True).pack(side="right")

    def clear_cache(self):
        import shutil

        d = config.cache_dir()
        try:
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
            messagebox.showinfo("完成", "缓存已清空")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("失败", str(e))

    def sec_about(self):
        b = self.card("HyCraft 启动器")
        tk.Label(b, text=f"版本 {config.APP_VERSION}", font=(FONT, 13, "bold"),
                 bg=self.pal["card"], fg=self.pal["text"]).pack(anchor="w")
        tk.Label(b, text="Python + WebView2 套壳，界面用 HTML/CSS 绘制，设置窗口使用原生 Tkinter。",
                 font=(FONT, 9), bg=self.pal["card"], fg=self.pal["sub"],
                 wraplength=640, justify="left").pack(anchor="w", pady=(6, 0))
        tk.Label(b, text=f"Python {sys.version.split()[0]} · {launch.total_ram_mb()} MB 内存",
                 font=(FONT, 8), bg=self.pal["card"], fg=self.pal["sub"]).pack(anchor="w", pady=(10, 0))

        b2 = self.card("功能一览")
        feats = [
            "版本列表自动扫描官方 .minecraft，按文件夹分组并支持搜索，反编译版单独分组",
            "支持导入 .minecraft / 单版本文件夹 / 无 json 无反编译文件夹（无 jar 也可）",
            "记住上次窗口大小；连续点击左上角 Logo 10 次可进入开发者选项打开 WebView2 DevTools",
            "离线 / Microsoft / LittleSkin 三种登录方式",
            "Mojang 版本清单下载，官方 / 国内镜像（BMCLAPI）/ 备用官方自动回退",
            "Modrinth / CurseForge / MCIM 国内镜像 模组搜索与一键安装，热门模组排序",
            "材质包 / 光影下载：Modrinth / CurseForge / MCIM 国内镜像，已安装材质与光影管理",
            "基岩版通过 minecraft:// 协议启动，支持编辑器等参数",
            "多主题 + 深色模式（含跟随系统）",
        ]
        for f in feats:
            tk.Label(b2, text="· " + f, font=(FONT, 9), bg=self.pal["card"], fg=self.pal["sub"],
                     wraplength=640, justify="left").pack(anchor="w", pady=1)

    # ---------------- 保存
    def reset_all(self):
        if not messagebox.askyesno("恢复默认", "确定把所有设置恢复为默认值吗？"):
            return
        keep = {"mcFolder": self.cfg.get("mcFolder", ""), "versions": self.cfg.get("versions", {})}
        self.cfg = json_defaults()
        self.cfg.update({k: v for k, v in keep.items() if v})
        self.save()
        self._repaint_all()

    def save(self):
        cfg = {k: v for k, v in self.cfg.items() if not k.startswith("_")}
        config.save_config(cfg)
        self.cfg = cfg
        self.dirty = False

    def on_close(self):
        try:
            self.save()
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("保存失败", str(e))
        self.root.destroy()


def json_defaults() -> Dict[str, Any]:
    import json

    return json.loads(json.dumps(config.DEFAULT_CONFIG))


def main():
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.25)
    except Exception:
        pass
    SettingsApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()