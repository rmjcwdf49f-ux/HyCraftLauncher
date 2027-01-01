# -*- coding: utf-8 -*-
"""配置管理：全局设置 / 单版本设置 / 账户存储。

配置文件放在 %APPDATA%\\HyCraftLauncher 下，方便卸载时保留数据。
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict

APP_NAME = "HyCraftLauncher"
APP_DISPLAY = "HyCraft 启动器"
APP_VERSION = "1.2"

_lock = threading.RLock()

# ---------------------------------------------------------------- 全局默认设置
# 说明：字段尽量对齐 PCL2 的“设置 -> 启动 / Java / 游戏 / 下载 / 界面 / 高级”
DEFAULT_CONFIG: Dict[str, Any] = {
    # ---------------- 界面
    "theme": "classic",            # classic lush redstone lapis amethyst nether end gold sakura deepslate
    "appearance": "system",        # system / light / dark
    "animations": True,            # 动画（视差、悬浮、切换）
    "pixelTitle": True,            # 像素风标题
    "compactList": False,          # 紧凑版本列表
    "showSnapshots": True,         # 版本列表显示快照
    "showOldVersions": True,       # 版本列表显示远古版本
    "language": "zh-CN",
    "checkUpdate": True,           # 启动时检查更新
    "launcherWidth": 1280,         # 启动器窗口记忆宽度
    "launcherHeight": 820,         # 启动器窗口记忆高度

    # ---------------- 启动 / java
    "mcFolder": "",                # 为空则自动探测
    "mcFolders": [],               # 额外登记的 .minecraft 目录（版本列表按文件夹分组）
    "decompiledFolders": [],         # 反编译版 / 无 json 独立工作区目录（原位置登记，不生成 json、不复制）
    "javaPath": "",                # 为空则自动选择
    "autoSelectJava": True,
    "javaArgs": "-XX:+UseG1GC -XX:-UseAdaptiveSizePolicy -XX:-OmitStackTraceInFastThrow "
                "-Dfile.encoding=UTF-8 -Dfml.ignoreInvalidMinecraftCertificates=true "
                "-Dfml.ignorePatchDiscrepancies=true -Dlog4j2.formatMsgNoLookups=true",
    "memoryMode": "auto",          # auto / custom
    "memoryMB": 4096,
    "minMemoryMB": 512,
    "jvmArgsExtra": "",

    # ---------------- 游戏
    "windowWidth": 1280,
    "windowHeight": 720,
    "fullscreen": False,
    "gameArgsExtra": "",
    "versionIsolation": False,     # 版本隔离（mods/存档 独立）
    "launchDetached": True,        # 独立进程启动（不随启动器退出）
    "closeAfterLaunch": False,     # 启动后关闭启动器
    "showGameLog": True,
    "checkAssets": True,           # 启动前补全资源文件
    "serverToJoin": "",            # 自动进入服务器 ip:port
    "exitWorldCloseGame": False,   # 从版本详情直接启动世界时，退出世界并保存完成后自动关闭游戏（仿网易版）

    # ---------------- 下载
    "downloadSource": "official",  # official / bmclapi / mirror
    "downloadThreads": 32,
    "downloadTimeout": 15,
    "downloadRetry": 3,
    "autoSelectDownloadVersion": True,   # 下载后自动选中
    "modSource": "modrinth",             # modrinth / curseforge
    "curseforgeApiKey": "",
    "modLoaderFilter": "auto",

    # ---------------- 账户
    "msClientId": "",              # 微软登录的 Azure 应用 ID（用户自填）
    "lastAccountId": "",

    # ---------------- 高级
    "debugMode": False,
    "proxy": "",
    "bedrockMode": "normal",       # normal / editor / server / custom
    "bedrockParams": "",
    "bedrockPackage": "auto",

    # ---------------- 内部
    "versions": {},                # 单版本设置覆盖，形如 {"1.21.4": {...}}
}

VERSION_DEFAULT: Dict[str, Any] = {
    "javaPath": "",
    "memoryMB": 0,                 # 0 = 跟随全局
    "windowWidth": 0,
    "windowHeight": 0,
    "fullscreen": None,
    "gameArgsExtra": "",
    "jvmArgsExtra": "",
    "isolation": False,
    "autoJoinServer": "",
    "note": "",
}


def app_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return app_dir() / "config.json"


def accounts_path() -> Path:
    return app_dir() / "accounts.json"


def log_dir() -> Path:
    d = app_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    d = app_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _merge_defaults(data: Dict[str, Any]) -> Dict[str, Any]:
    out = json.loads(json.dumps(DEFAULT_CONFIG))
    if isinstance(data, dict):
        for k, v in data.items():
            if k == "versions" and isinstance(v, dict):
                out["versions"] = v
            elif isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k].update(v)
            elif k in out or k.startswith("_"):
                out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    with _lock:
        p = config_path()
        if not p.exists():
            cfg = json.loads(json.dumps(DEFAULT_CONFIG))
            save_config(cfg)
            return cfg
        try:
            data = json.loads(p.read_text("utf-8"))
        except Exception:
            # 配置损坏时备份后重建，避免启动器打不开
            try:
                shutil.copy2(p, p.with_suffix(".broken.json"))
            except Exception:
                pass
            data = {}
        cfg = _merge_defaults(data)
        return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    with _lock:
        p = config_path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, p)


def patch_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _lock:
        cfg = load_config()
        for k, v in (patch or {}).items():
            cfg[k] = v
        save_config(cfg)
        return cfg


def theme_meta() -> list:
    """主题列表，前端与原生设置共用。"""
    return [
        {"id": "classic", "name": "草方块", "accent": "#5dbb3f", "accent2": "#8bd94e"},
        {"id": "lush", "name": "繁茂洞穴", "accent": "#2f9e6d", "accent2": "#4fd39a"},
        {"id": "redstone", "name": "红石", "accent": "#d9433f", "accent2": "#ff6b60"},
        {"id": "lapis", "name": "青金石", "accent": "#2f6fd0", "accent2": "#5b9cf5"},
        {"id": "amethyst", "name": "紫水晶", "accent": "#8b5cf6", "accent2": "#b18cff"},
        {"id": "nether", "name": "下界", "accent": "#c2410c", "accent2": "#f97316"},
        {"id": "end", "name": "末地", "accent": "#7c6bd6", "accent2": "#c8b6ff"},
        {"id": "gold", "name": "金锭", "accent": "#d9a520", "accent2": "#ffd45e"},
        {"id": "sakura", "name": "樱花", "accent": "#e0709b", "accent2": "#ff9dc0"},
        {"id": "deepslate", "name": "深板岩", "accent": "#5b6472", "accent2": "#8f9bab"},
    ]


def mask(v: str) -> str:
    if not v:
        return ""
    if len(v) <= 8:
        return "*" * len(v)
    return v[:4] + "*" * (len(v) - 8) + v[-4:]


# ---------------------------------------------------------------- 账户存储
def load_accounts() -> Dict[str, Any]:
    p = accounts_path()
    if not p.exists():
        return {"selected": "", "list": []}
    try:
        d = json.loads(p.read_text("utf-8"))
        d.setdefault("selected", "")
        d.setdefault("list", [])
        return d
    except Exception:
        return {"selected": "", "list": []}


def save_accounts(data: Dict[str, Any]) -> None:
    with _lock:
        p = accounts_path()
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, p)
        try:
            os.chmod(p, 0o600)
        except Exception:
            pass


def now_ts() -> int:
    return int(time.time())