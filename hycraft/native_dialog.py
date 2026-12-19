# -*- coding: utf-8 -*-
"""Windows 原生文件/文件夹选择框（IFileOpenDialog）。

用 ctypes 直接调 COM，不依赖 tkinter 子进程：
  * 归属到启动器窗口（owner HWND），不会被主窗口挡在后面
  * 模态，选择完成或取消后返回
  * 任何环节失败返回 None，由调用方回退其它方案
"""
from __future__ import annotations

import ctypes
import os
from ctypes import POINTER, Structure, byref, c_int, c_uint, c_void_p, c_wchar_p, cast, WINFUNCTYPE
from ctypes import wintypes

CLSID_FileOpenDialog = "{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}"
IID_IFileOpenDialog = "{D57C7288-D4AD-4768-BE02-9D969532D960}"
IID_IShellItem = "{43826D1E-E718-42EE-BC55-A1E261C37BFE}"

FOS_PICKFOLDERS = 0x00000020
FOS_FORCEFILESYSTEM = 0x00000040
FOS_NOCHANGEDIR = 0x00000008
FOS_PATHMUSTEXIST = 0x00000800
FOS_FILEMUSTEXIST = 0x00001000
FOS_DONTADDTORECENT = 0x02000000
SIGDN_FILESYSPATH = 0x80058000

COINIT_APARTMENTTHREADED = 0x2
CLSCTX_INPROC_SERVER = 0x1
HRESULT = ctypes.c_long

if os.name == "nt":
    _ole32 = ctypes.OleDLL("ole32")
    _shell32 = ctypes.OleDLL("shell32")
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
else:  # pragma: no cover
    _ole32 = _shell32 = _user32 = None


class GUID(Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


class COMDLG_FILTERSPEC(Structure):
    _fields_ = [("pszName", c_wchar_p), ("pszSpec", c_wchar_p)]


def _guid(text: str) -> GUID:
    g = GUID()
    hr = _ole32.CLSIDFromString(ctypes.create_unicode_buffer(text), byref(g))
    if hr != 0:
        raise OSError(hr, "CLSIDFromString failed")
    return g


def _call(ptr, index: int, restype, argtypes, *args):
    vtbl = cast(ptr, POINTER(POINTER(c_void_p))).contents
    proto = WINFUNCTYPE(restype, c_void_p, *argtypes)
    return proto(vtbl[index])(ptr, *args)


def _release(ptr) -> None:
    if ptr:
        try:
            _call(ptr, 2, wintypes.ULONG, ())
        except Exception:
            pass


def _owner_hwnd() -> int:
    try:
        hwnd = _user32.FindWindowW(None, "HyCraft 启动器")
        if hwnd:
            return int(hwnd)
        return int(_user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _set_folder(dialog, path: str) -> None:
    if not path:
        return
    try:
        if not os.path.isdir(path):
            parent = os.path.dirname(path)
            if not os.path.isdir(parent):
                return
            path = parent
        item = c_void_p()
        hr = _shell32.SHCreateItemFromParsingName(
            c_wchar_p(path), None, byref(_guid(IID_IShellItem)), byref(item))
        if hr == 0 and item:
            try:
                _call(dialog, 12, HRESULT, (c_void_p,), item)  # IFileDialog::SetFolder
            finally:
                _release(item)
    except Exception:
        pass


def pick(kind: str = "folder", title: str = "请选择", initial: str = "",
         file_filter: str = "") -> str | None:
    """弹出原生选择框。kind: folder | file。返回路径，取消返回 ""，失败返回 None。"""
    if os.name != "nt":
        return None
    dialog = c_void_p()
    try:
        _ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    except Exception:
        pass
    try:
        hr = _ole32.CoCreateInstance(
            byref(_guid(CLSID_FileOpenDialog)), None, CLSCTX_INPROC_SERVER,
            byref(_guid(IID_IFileOpenDialog)), byref(dialog))
        if hr != 0 or not dialog:
            return None

        opts = wintypes.DWORD(0)
        if _call(dialog, 10, HRESULT, (POINTER(wintypes.DWORD),), byref(opts)) != 0:
            opts.value = 0
        opts.value |= FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_NOCHANGEDIR | FOS_DONTADDTORECENT
        if kind == "folder":
            opts.value |= FOS_PICKFOLDERS
            opts.value &= ~FOS_FILEMUSTEXIST
        else:
            opts.value |= FOS_FILEMUSTEXIST
            opts.value &= ~FOS_PICKFOLDERS
        _call(dialog, 9, HRESULT, (wintypes.DWORD,), opts.value)

        if title:
            _call(dialog, 17, HRESULT, (wintypes.LPCWSTR,), title)
        if kind == "file" and file_filter:
            spec = COMDLG_FILTERSPEC(file_filter.split("|")[0], file_filter.split("|")[1]
                                      if "|" in file_filter else "*.*")
            arr = (COMDLG_FILTERSPEC * 1)(spec)
            _call(dialog, 4, HRESULT, (c_uint, POINTER(COMDLG_FILTERSPEC)), 1, arr)
        _set_folder(dialog, initial)

        owner = _owner_hwnd()
        hr = _call(dialog, 3, HRESULT, (wintypes.HWND,), owner)  # Show
        if hr != 0:
            return ""  # 用户取消（ERROR_CANCELLED = 0x800704C7）或关闭
        item = c_void_p()
        if _call(dialog, 20, HRESULT, (POINTER(c_void_p),), byref(item)) != 0 or not item:
            return ""
        try:
            buf = c_void_p()
            if _call(item, 5, HRESULT, (c_int, POINTER(c_void_p)), SIGDN_FILESYSPATH, byref(buf)) == 0 and buf.value:
                try:
                    return ctypes.wstring_at(buf.value)
                finally:
                    _ole32.CoTaskMemFree(buf)
            return ""
        finally:
            _release(item)
    except Exception:
        return None
    finally:
        _release(dialog)


if __name__ == "__main__":
    # 手动测试：python -m hycraft.native_dialog
    print(repr(pick("folder", "测试：选择文件夹", os.path.expanduser("~"))))