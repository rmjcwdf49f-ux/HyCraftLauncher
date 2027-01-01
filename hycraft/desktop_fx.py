# -*- coding: utf-8 -*-
"""彩蛋的 Windows 原生桌面特效：全屏反色、整个应用窗口抖动、屏幕上下颠倒。

所有效果都只在当前进程生命周期内生效，窗口关闭 / 进程退出时会恢复：
- 全屏反色：Magnification API `MagSetFullscreenColorEffect`（作用范围为整个桌面）。
- 窗口抖动：`SetWindowPos` 移动启动器主窗口本体，而不是网页内容。
- 屏幕倒置：`ChangeDisplaySettingsExW` 临时切换主屏显示方向 180° 并反复切换，退出时恢复原方向。
"""
from __future__ import annotations

import atexit
import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable, Dict, Optional


# --------------------------------------------------------------------------- Win32 结构 / 常量
class _RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class _DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", wintypes.LONG),
        ("dmPositionY", wintypes.LONG),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", wintypes.SHORT),
        ("dmDuplex", wintypes.SHORT),
        ("dmYResolution", wintypes.SHORT),
        ("dmTTOption", wintypes.SHORT),
        ("dmCollate", wintypes.SHORT),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


class _MAGCOLOREFFECT(ctypes.Structure):
    # C: typedef struct _MAGCOLOREFFECT { FLOAT transform[5][5]; } MAGCOLOREFFECT;
    _fields_ = [("transform", ctypes.c_float * 25)]


ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
DM_DISPLAYORIENTATION = 0x00000080
CDS_TEST = 0x00000002
CDS_RESET = 0x00000004
DISP_CHANGE_SUCCESSFUL = 0

SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SW_RESTORE = 9

# GDI+ 行向量色彩矩阵（微软 Magnification 示例的 MagEffectInvert）：
# 输出 RGB = 1 - 输入 RGB，Alpha 保持不变。
_INVERT_MATRIX = (
    -1.0, 0.0, 0.0, 0.0, 0.0,
     0.0, -1.0, 0.0, 0.0, 0.0,
     0.0, 0.0, -1.0, 0.0, 0.0,
     0.0, 0.0, 0.0, 1.0, 0.0,
     1.0, 1.0, 1.0, 0.0, 1.0,
)
_IDENTITY_MATRIX = (
    1.0, 0.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 0.0, 1.0, 0.0,
    0.0, 0.0, 0.0, 0.0, 1.0,
)


def _make_effect(values) -> _MAGCOLOREFFECT:
    eff = _MAGCOLOREFFECT()
    for i, v in enumerate(values):
        eff.transform[i] = float(v)
    return eff


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.IsWindow.argtypes = [wintypes.HWND]
    u.IsWindow.restype = wintypes.BOOL
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    u.IsZoomed.argtypes = [wintypes.HWND]
    u.IsZoomed.restype = wintypes.BOOL
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.ShowWindow.restype = wintypes.BOOL
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    u.GetWindowRect.restype = wintypes.BOOL
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u.SetWindowPos.restype = wintypes.BOOL
    u.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(_DEVMODEW)]
    u.EnumDisplaySettingsW.restype = wintypes.BOOL
    u.ChangeDisplaySettingsExW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(_DEVMODEW),
                                           wintypes.HWND, wintypes.DWORD, ctypes.c_void_p]
    u.ChangeDisplaySettingsExW.restype = wintypes.LONG
    return u


def _magnification():
    m = ctypes.WinDLL("Magnification.dll")
    m.MagInitialize.argtypes = []
    m.MagInitialize.restype = wintypes.BOOL
    m.MagUninitialize.argtypes = []
    m.MagUninitialize.restype = wintypes.BOOL
    m.MagSetFullscreenColorEffect.argtypes = [ctypes.POINTER(_MAGCOLOREFFECT)]
    m.MagSetFullscreenColorEffect.restype = wintypes.BOOL
    m.MagSetFullscreenTransform.argtypes = [ctypes.c_float, ctypes.c_int, ctypes.c_int]
    m.MagSetFullscreenTransform.restype = wintypes.BOOL
    return m


def _current_display_mode(u) -> Optional[_DEVMODEW]:
    dm = _DEVMODEW()
    dm.dmSize = ctypes.sizeof(_DEVMODEW)
    if not u.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
        return None
    return dm


class EasterEggEffects:
    """持续到窗口关闭的彩蛋特效管理器（线程安全，可重复 start / stop）。"""

    def __init__(self, hwnd_provider: Callable[[], int]):
        self._hwnd_provider = hwnd_provider
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._active = False
        self._status: Dict[str, bool] = {"ok": False, "invert": False, "shake": False, "flip": False}
        self._shake_base: Optional[tuple] = None
        self._color_ready = threading.Event()
        self._shake_ready = threading.Event()
        self._flip_ready = threading.Event()
        self._color_ok = False
        self._shake_ok = False
        self._flip_ok = False
        atexit.register(self.stop)

    # ------------------------------------------------------------------ 对外接口
    def start(self, hwnd: int = 0) -> Dict[str, object]:
        with self._lock:
            if self._active:
                return dict(self._status, ok=True)
            self._stop.clear()
            self._active = True
            self._color_ok = self._shake_ok = self._flip_ok = False
            self._color_ready.clear()
            self._shake_ready.clear()
            self._flip_ready.clear()
            self._threads = []
            if not hwnd:
                try:
                    hwnd = int(self._hwnd_provider() or 0)
                except Exception:
                    hwnd = 0

            t_color = threading.Thread(target=self._color_worker, name="hy-egg-color", daemon=True)
            t_shake = threading.Thread(target=self._shake_worker, args=(hwnd,), name="hy-egg-shake", daemon=True)
            t_flip = threading.Thread(target=self._flip_worker, name="hy-egg-flip", daemon=True)
            self._threads = [t_color, t_shake, t_flip]
            t_color.start()
            t_shake.start()
            t_flip.start()

            # 等待各子线程完成初始化/自检，便于前端拿到真实可用情况
            self._color_ready.wait(1.5)
            self._shake_ready.wait(1.0)
            self._flip_ready.wait(1.5)
            self._status = {
                "ok": bool(self._color_ok or self._shake_ok or self._flip_ok),
                "invert": bool(self._color_ok),
                "shake": bool(self._shake_ok),
                "flip": bool(self._flip_ok),
            }
            return dict(self._status)

    def stop(self) -> None:
        with self._lock:
            if not self._active and not self._threads:
                return
            self._active = False
            self._stop.set()
            threads = list(self._threads)
        for t in threads:
            try:
                if t.is_alive():
                    t.join(timeout=2.5)
            except Exception:
                pass
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            if not self._threads:
                self._threads = []
        self._status = {"ok": False, "invert": False, "shake": False, "flip": False}

    # ------------------------------------------------------------------ 全屏反色（反复翻转）
    def _color_worker(self) -> None:
        initialized = False
        inverted = False
        mag = None
        inv = None
        ident = None
        try:
            mag = _magnification()
            initialized = bool(mag.MagInitialize())
            if not initialized:
                self._color_ready.set()
                return
            inv = _make_effect(_INVERT_MATRIX)
            ident = _make_effect(_IDENTITY_MATRIX)
            ok = bool(mag.MagSetFullscreenColorEffect(ctypes.byref(inv)))
            if not ok:
                # 某些系统需要先激活 100% 全屏放大变换，颜色矩阵才会作用到整个桌面
                try:
                    mag.MagSetFullscreenTransform(1.0, 0, 0)
                except Exception:
                    pass
                ok = bool(mag.MagSetFullscreenColorEffect(ctypes.byref(inv)))
            inverted = ok
            self._color_ok = bool(ok)
            self._color_ready.set()
            if not ok:
                return
            # 反复在反色 / 正常颜色之间切换，持续到窗口关闭
            while not self._stop.wait(0.42):
                inverted = not inverted
                try:
                    mag.MagSetFullscreenColorEffect(ctypes.byref(inv if inverted else ident))
                except Exception:
                    break
        except Exception:
            self._color_ready.set()
        finally:
            if initialized and mag is not None:
                try:
                    # 无论当前停在反色还是正常状态，都先恢复单位矩阵再反初始化
                    ident = ident or _make_effect(_IDENTITY_MATRIX)
                    mag.MagSetFullscreenColorEffect(ctypes.byref(ident))
                    mag.MagUninitialize()
                except Exception:
                    pass
            self._color_ok = False

    # ------------------------------------------------------------------ 主窗口抖动
    def _shake_worker(self, hwnd: int) -> None:
        u = None
        try:
            if not hwnd:
                self._shake_ready.set()
                return
            u = _user32()
            if not u.IsWindow(hwnd):
                self._shake_ready.set()
                return
            # 最大化时窗口位置不会真正移动，先恢复为普通窗口以便看到整个窗口抖动
            if u.IsZoomed(hwnd) or u.IsIconic(hwnd):
                u.ShowWindow(hwnd, SW_RESTORE)
                time.sleep(0.12)
            rc = _RECT()
            if not u.GetWindowRect(hwnd, ctypes.byref(rc)):
                self._shake_ready.set()
                return
            base = (int(rc.left), int(rc.top))
            self._shake_base = base
            self._shake_ok = True
            self._shake_ready.set()

            pattern = (
                (0, 0), (-22, 11), (21, -13), (-18, -15), (24, 9),
                (-13, 17), (19, 13), (-24, -9), (12, -17), (0, 0),
            )
            idx = 0
            while not self._stop.wait(0.045):
                try:
                    if not u.IsWindow(hwnd):
                        break
                    if u.IsIconic(hwnd):
                        continue
                    dx, dy = pattern[idx % len(pattern)]
                    idx += 1
                    u.SetWindowPos(hwnd, None, base[0] + dx, base[1] + dy,
                                   0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
                except Exception:
                    break
        except Exception:
            self._shake_ready.set()
        finally:
            self._shake_ok = False
            try:
                if u is not None and hwnd and self._shake_base and u.IsWindow(hwnd):
                    u.SetWindowPos(hwnd, None, self._shake_base[0], self._shake_base[1],
                                   0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
            except Exception:
                pass
            self._shake_base = None

    # ------------------------------------------------------------------ 屏幕反复上下颠倒
    def _flip_worker(self) -> None:
        u = None
        original: Optional[_DEVMODEW] = None
        changed = False
        try:
            u = _user32()
            original = _current_display_mode(u)
            if original is None:
                self._flip_ready.set()
                return
            flipped = _DEVMODEW.from_buffer_copy(original)
            # 相对原方向旋转 180°（0<->2、1<->3）
            flipped.dmDisplayOrientation = (int(original.dmDisplayOrientation) + 2) % 4
            flipped.dmFields |= DM_DISPLAYORIENTATION
            # 先只测试驱动是否支持该方向，不真正改变屏幕
            test = u.ChangeDisplaySettingsExW(None, ctypes.byref(flipped), None, CDS_TEST, None)
            if int(test) != DISP_CHANGE_SUCCESSFUL:
                self._flip_ready.set()
                return

            use_flipped = True
            rc = u.ChangeDisplaySettingsExW(
                None, ctypes.byref(flipped if use_flipped else original), None, 0, None)
            if int(rc) != DISP_CHANGE_SUCCESSFUL:
                # 少数驱动不接受动态切换，退回 CDS_RESET 再试一次
                rc = u.ChangeDisplaySettingsExW(
                    None, ctypes.byref(flipped), None, CDS_RESET, None)
            if int(rc) != DISP_CHANGE_SUCCESSFUL:
                self._flip_ready.set()
                return
            changed = True
            self._flip_ok = True
            self._flip_ready.set()

            while not self._stop.wait(0.68):
                use_flipped = not use_flipped
                target = flipped if use_flipped else original
                rc = u.ChangeDisplaySettingsExW(None, ctypes.byref(target), None, 0, None)
                if int(rc) != DISP_CHANGE_SUCCESSFUL:
                    rc = u.ChangeDisplaySettingsExW(None, ctypes.byref(target), None, CDS_RESET, None)
                if int(rc) != DISP_CHANGE_SUCCESSFUL:
                    break
        except Exception:
            self._flip_ready.set()
        finally:
            if u is not None and original is not None and changed:
                try:
                    rc = u.ChangeDisplaySettingsExW(None, ctypes.byref(original), None, 0, None)
                    if int(rc) != DISP_CHANGE_SUCCESSFUL:
                        u.ChangeDisplaySettingsExW(None, ctypes.byref(original), None, CDS_RESET, None)
                except Exception:
                    pass
            self._flip_ok = False
