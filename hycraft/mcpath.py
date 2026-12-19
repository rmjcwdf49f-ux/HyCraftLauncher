# -*- coding: utf-8 -*-
"""游戏目录探测 / 结构补全。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Dict, List, Optional


def _appdata() -> Path:
    return Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))


def _localappdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def candidate_folders() -> List[Dict[str, str]]:
    """返回可能存在的 .minecraft 目录（含来源说明）。"""
    out: List[Dict[str, str]] = []
    seen = set()

    def add(p: Optional[Path], label: str):
        if not p:
            return
        try:
            rp = str(Path(p).resolve())
        except Exception:
            rp = str(p)
        if rp.lower() in seen:
            return
        if Path(rp).is_dir():
            seen.add(rp.lower())
            out.append({"path": rp, "label": label})

    add(_appdata() / ".minecraft", "官方启动器")
    # 官方启动器若改过路径，会在 launcher_profiles.json 里留痕
    prof = _appdata() / ".minecraft" / "launcher_profiles.json"
    if prof.exists():
        try:
            import json

            data = json.loads(prof.read_text("utf-8", errors="ignore"))
            for k, v in (data.get("profiles") or {}).items():
                gd = v.get("gameDir")
                if gd:
                    add(Path(gd), f"官方配置：{k}")
        except Exception:
            pass
    add(Path.home() / ".minecraft", "用户目录")
    add(Path.home() / "Desktop" / ".minecraft", "桌面")
    add(Path("C:/Minecraft/.minecraft"), "C 盘根目录")
    add(Path("D:/Minecraft/.minecraft"), "D 盘")
    add(Path("E:/Minecraft/.minecraft"), "E 盘")
    for drv in "DEFGH":
        p = Path(f"{drv}:/")
        if p.exists():
            try:
                for child in p.iterdir():
                    if child.is_dir() and child.name.lower() in (".minecraft", "minecraft"):
                        add(child, f"{drv} 盘")
            except Exception:
                pass
    return out


def detect_default_folder() -> str:
    cands = candidate_folders()
    for c in cands:
        if c["label"] == "官方启动器":
            return c["path"]
    return cands[0]["path"] if cands else str(_appdata() / ".minecraft")


def resolve_mc_folder(cfg: Dict) -> Path:
    raw = (cfg.get("mcFolder") or "").strip()
    p = Path(raw) if raw else Path(detect_default_folder())
    return p


def normalize_root(raw: str) -> str:
    try:
        return str(Path(raw).resolve())
    except Exception:
        return str(raw)


def list_mc_folders(cfg: Dict) -> List[Path]:
    """主目录 + 额外登记的 .minecraft 目录（去重、只保留存在的目录）。"""
    out: List[Path] = []
    seen = set()
    cands = [resolve_mc_folder(cfg)] + [Path(x) for x in (cfg.get("mcFolders") or []) if x]
    for p in cands:
        rp = normalize_root(str(p))
        if rp.lower() in seen or not Path(rp).is_dir():
            continue
        seen.add(rp.lower())
        out.append(Path(rp))
    return out


def ensure_structure(root: Path) -> None:
    for name in ("versions", "libraries", "assets", "assets/indexes", "assets/objects", "mods", "logs"):
        try:
            (root / name).mkdir(parents=True, exist_ok=True)
        except Exception:
            pass


def version_dir(root: Path, version_id: str) -> Path:
    return root / "versions" / version_id


def isolated_game_dir(root: Path, version_id: str, isolation: bool) -> Path:
    if isolation:
        d = version_dir(root, version_id)
        d.mkdir(parents=True, exist_ok=True)
        return d
    return root


def dir_size_mb(p: Path) -> float:
    total = 0
    try:
        for dirpath, _dirs, files in os.walk(p):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(dirpath, f))
                except OSError:
                    pass
    except Exception:
        return 0.0
    return round(total / 1024 / 1024, 1)


def open_in_explorer(p: Path) -> None:
    # normpath 归一化斜杠，避免 root 末尾带 \ 时拼出双斜杠
    p = Path(os.path.normpath(str(p)))
    if not p.exists():
        p.mkdir(parents=True, exist_ok=True)
    os.startfile(str(p))  # noqa: S606 - Windows 桌面应用


def bedrock_packages() -> List[Dict[str, str]]:
    """探测基岩版（UWP）安装情况。"""
    res = []
    base = _localappdata() / "Packages"
    mapping = [
        ("Microsoft.MinecraftUWP_8wekyb3d8bbwe", "基岩版 正式版", "minecraft://",
         "Microsoft.MinecraftUWP_8wekyb3d8bbwe!App"),
        ("Microsoft.MinecraftWindowsBeta_8wekyb3d8bbwe", "基岩版 预览版", "minecraft-preview://",
         "Microsoft.MinecraftWindowsBeta_8wekyb3d8bbwe!App"),
        ("Microsoft.MinecraftEducationEdition_8wekyb3d8bbwe", "教育版", "minecraftedu://",
         "Microsoft.MinecraftEducationEdition_8wekyb3d8bbwe!App"),
    ]
    for pkg, label, scheme, appid in mapping:
        d = base / pkg
        if d.is_dir():
            res.append({"package": pkg, "label": label, "scheme": scheme, "appid": appid,
                        "installed": True, "path": str(d)})
    return res