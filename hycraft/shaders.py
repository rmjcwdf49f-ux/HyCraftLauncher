# -*- coding: utf-8 -*-
"""光影包（Shader Packs）：Modrinth / CurseForge / MCIM 国内镜像 搜索下载 + 本地光影管理。"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from . import mcpath, resourcepacks as _rp, versions

CURSEFORGE_CLASS_SHADER = 6552


def game_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    return _rp.game_dir(root, vid, cfg)


def shaderpacks_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    d = game_dir(root, vid, cfg) / "shaderpacks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _looks_shader_zip(p: Path) -> Dict[str, Any]:
    desc = ""
    ok = False
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            ok = any(n.startswith("shaders/") for n in names)
            for cand in ("shaders/shaders.properties", "shaders.txt", "README.txt"):
                if cand in names and not desc:
                    try:
                        txt = z.read(cand).decode("utf-8", "ignore")
                        if cand.endswith(".properties"):
                            m = next((ln.split("=", 1)[1].strip() for ln in txt.splitlines()
                                      if ln.strip().lower().startswith("profile.") and "=" in ln), "")
                            desc = m or ""
                        else:
                            desc = " ".join(txt.split())[:160]
                    except Exception:
                        pass
    except Exception:
        pass
    return {"desc": desc, "ok": ok}


def list_shaderpacks(root: Path, vid: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    d = shaderpacks_dir(root, vid, cfg)
    items: List[Dict[str, Any]] = []
    try:
        entries = sorted(d.iterdir(), key=lambda x: x.name.lower())
    except Exception:
        entries = []
    for p in entries:
        if p.is_file() and p.suffix.lower() in (".zip", ".mcpack"):
            meta = _looks_shader_zip(p)
            items.append({
                "file": p.name, "path": str(p), "name": p.stem, "desc": meta["desc"],
                "size": round(p.stat().st_size / 1024, 1),
                "mb": round(p.stat().st_size / 1048576, 2),
                "kind": "zip", "enabled": True, "shader": bool(meta["ok"]),
            })
        elif p.is_dir() and ((p / "shaders").is_dir() or (p / "shaders.txt").exists()):
            items.append({
                "file": p.name, "path": str(p), "name": p.name, "desc": "",
                "size": 0, "mb": 0, "kind": "dir", "enabled": True, "shader": True,
            })
    return {"dir": str(d), "items": items, "total": len(items), "enabled": len(items)}


def delete_shaderpack(path: str) -> None:
    p = Path(path)
    if not p.exists():
        return
    if p.is_file() and p.suffix.lower() in (".zip", ".mcpack"):
        p.unlink()
    elif p.is_dir() and ((p / "shaders").is_dir() or (p / "shaders.txt").exists()):
        shutil.rmtree(p, ignore_errors=True)


def search_modrinth(query: str = "", mc: str = "", offset: int = 0, limit: int = 24,
                    sort: str = "downloads", category: str = "",
                    base: str = _rp.MODRINTH_API, source: str = "modrinth") -> Dict[str, Any]:
    return _rp.search_modrinth(query, mc, offset, limit, sort, category, base, source,
                               project_type="shader")


def modrinth_versions(project_id: str, mc: str = "", base: str = _rp.MODRINTH_API,
                      source: str = "modrinth") -> List[Dict[str, Any]]:
    return _rp.modrinth_versions(project_id, mc, base, source)


def search_curseforge(api_key: str, query: str = "", mc: str = "", offset: int = 0,
                      limit: int = 24, sort: str = "downloads",
                      force_mirror: bool = False) -> Dict[str, Any]:
    return _rp.search_curseforge(api_key, query, mc, offset, limit, sort, force_mirror,
                                 class_id=CURSEFORGE_CLASS_SHADER)


def curseforge_versions(api_key: str, mod_id: int, mc: str = "",
                        force_mirror: bool = False) -> List[Dict[str, Any]]:
    return _rp.curseforge_versions(api_key, mod_id, mc, force_mirror)


def install_from_modrinth(project_id: str, mc: str, dest: Path, version=None,
                          prefer_mirror: bool = False,
                          base: str = _rp.MODRINTH_API) -> Dict[str, Any]:
    return _rp.install_from_modrinth(project_id, mc, dest, version=version,
                                     prefer_mirror=prefer_mirror, base=base)


def install_from_curseforge(api_key: str, mod_id: int, mc: str, dest: Path,
                            file_id=None, force_mirror: bool = False) -> Dict[str, Any]:
    return _rp.install_from_curseforge(api_key, mod_id, mc, dest, file_id=file_id,
                                       force_mirror=force_mirror)