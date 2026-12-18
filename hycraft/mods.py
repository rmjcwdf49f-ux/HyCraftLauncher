# -*- coding: utf-8 -*-
"""模组：Modrinth / CurseForge 搜索下载 + 本地模组管理。"""
from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from . import mcpath, versions

UA = {"User-Agent": "HyCraftLauncher/1.0 (contact: local)"}

CURSEFORGE_BASE = "https://api.curseforge.com/v1"
CURSEFORGE_CLASS_MOD = 6
CURSEFORGE_GAME_MC = 432
CF_LOADER = {"forge": 1, "cauldron": 2, "liteloader": 3, "fabric": 4, "quilt": 5, "neoforge": 6}

MODRINTH_LOADER = {"forge": "forge", "fabric": "fabric", "quilt": "quilt", "neoforge": "neoforge",
                   "liteloader": "liteloader", "optifine": "optifine", "vanilla": ""}


def game_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    vset = versions.get_version_settings(cfg, vid)
    return mcpath.isolated_game_dir(root, vid, bool(vset.get("isolation") or cfg.get("versionIsolation")))


def mods_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    d = game_dir(root, vid, cfg) / "mods"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read_mod_meta(p: Path) -> Dict[str, Any]:
    meta = {"name": p.stem, "version": "", "id": ""}
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
            if "fabric.mod.json" in names:
                d = json.loads(z.read("fabric.mod.json").decode("utf-8", "ignore"))
                meta["name"] = d.get("name") or d.get("id") or meta["name"]
                meta["version"] = str(d.get("version", ""))
                meta["id"] = d.get("id", "")
            elif "META-INF/mods.toml" in names or "META-INF/neoforge.mods.toml" in names:
                key = "META-INF/mods.toml" if "META-INF/mods.toml" in names else "META-INF/neoforge.mods.toml"
                txt = z.read(key).decode("utf-8", "ignore")
                m = re.search(r'modId\s*=\s*"([^"]+)"', txt)
                if m:
                    meta["id"] = m.group(1)
                m = re.search(r'displayName\s*=\s*"([^"]+)"', txt)
                if m:
                    meta["name"] = m.group(1)
                m = re.search(r'version\s*=\s*"([^"]+)"', txt)
                if m:
                    meta["version"] = m.group(1)
            elif "META-INF/MANIFEST.MF" in names:
                txt = z.read("META-INF/MANIFEST.MF").decode("utf-8", "ignore")
                m = re.search(r"Implementation-Version:\s*(.+)", txt)
                if m:
                    meta["version"] = m.group(1).strip()
    except Exception:
        pass
    return meta


def list_mods(root: Path, vid: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    d = mods_dir(root, vid, cfg)
    items = []
    for p in sorted(d.glob("*.jar*"), key=lambda x: x.name.lower()):
        if p.suffix.lower() not in (".jar", ".disabled", ".zip"):
            continue
        disabled = p.name.endswith(".disabled")
        meta = _read_mod_meta(p) if p.suffix.lower() in (".jar", ".zip") else {
            "name": p.name.replace(".jar.disabled", ""), "version": "", "id": ""}
        items.append({
            "file": p.name, "path": str(p), "name": meta["name"], "version": meta["version"],
            "id": meta["id"], "enabled": not disabled,
            "size": round(p.stat().st_size / 1024, 1), "mb": round(p.stat().st_size / 1048576, 2),
        })
    return {"dir": str(d), "items": items, "enabled": sum(1 for i in items if i["enabled"]),
            "total": len(items)}


def toggle_mod(path: str, enable: bool) -> Dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ValueError("文件不存在")
    name = p.name
    if enable:
        if name.endswith(".disabled"):
            target = p.with_name(name[: -len(".disabled")])
            p.rename(target)
            return {"path": str(target), "enabled": True}
        return {"path": str(p), "enabled": True}
    if name.endswith(".jar"):
        target = p.with_name(name + ".disabled")
        p.rename(target)
        return {"path": str(target), "enabled": False}
    return {"path": str(p), "enabled": False}


def delete_mod(path: str) -> None:
    p = Path(path)
    if p.exists() and p.suffix.lower() in (".jar", ".disabled", ".zip"):
        p.unlink()


# ------------------------------------------------------------------ Modrinth
def _modrinth_facets(mc: str, loader: str, category: str) -> str:
    facets: List[List[str]] = [["project_type:mod"]]
    if mc:
        facets.append([f"versions:{mc}"])
    ldr = MODRINTH_LOADER.get((loader or "").lower(), loader or "")
    if ldr:
        facets.append([f"categories:{ldr}"])
    if category and category != "all":
        facets.append([f"categories:{category}"])
    return json.dumps(facets)


def search_modrinth(query: str = "", mc: str = "", loader: str = "", offset: int = 0,
                    limit: int = 24, sort: str = "downloads", category: str = "") -> Dict[str, Any]:
    params = {
        "query": query or "",
        "facets": _modrinth_facets(mc, loader, category),
        "limit": limit, "offset": offset,
        "index": {"downloads": "downloads", "relevance": "relevance", "follows": "follows",
                  "newest": "newest", "updated": "updated"}.get(sort, "downloads"),
    }
    r = requests.get("https://api.modrinth.com/v2/search", params=params, headers=UA, timeout=20)
    r.raise_for_status()
    d = r.json()
    hits = []
    for h in d.get("hits", []):
        hits.append({
            "source": "modrinth", "id": h.get("project_id"), "slug": h.get("slug"),
            "title": h.get("title"), "description": h.get("description"),
            "author": h.get("author"), "downloads": h.get("downloads", 0),
            "follows": h.get("follows", 0), "icon": h.get("icon_url") or "",
            "categories": (h.get("categories") or [])[:4],
            "versions": (h.get("versions") or [])[-3:],
            "url": f"https://modrinth.com/mod/{h.get('slug')}",
        })
    return {"source": "modrinth", "hits": hits, "total": d.get("total_hits", len(hits))}


def modrinth_versions(project_id: str, mc: str = "", loader: str = "") -> List[Dict[str, Any]]:
    params = {}
    if mc:
        params["game_versions"] = json.dumps([mc])
    ldr = MODRINTH_LOADER.get((loader or "").lower(), loader or "")
    if ldr:
        params["loaders"] = json.dumps([ldr])
    r = requests.get(f"https://api.modrinth.com/v2/project/{project_id}/version",
                     params=params, headers=UA, timeout=20)
    if r.status_code >= 400:
        raise ValueError("获取 Modrinth 文件列表失败")
    out = []
    for v in r.json():
        files = v.get("files") or []
        primary = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not primary:
            continue
        out.append({
            "id": v.get("id", ""),
            "name": v.get("name"), "versionNumber": v.get("version_number"),
            "versionType": v.get("version_type", "release"),
            "gameVersions": v.get("game_versions", []), "loaders": v.get("loaders", []),
            "url": primary.get("url"), "filename": primary.get("filename"),
            "size": primary.get("size", 0), "downloads": v.get("downloads", 0),
            "deps": [d for d in (v.get("dependencies") or []) if d.get("dependency_type") == "required"],
            "date": v.get("date_published", ""),
        })
    return out


def install_from_modrinth(project_id: str, mc: str, loader: str, dest: Path,
                          version: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    v = None
    if version:
        # 用户明确选择的版本：优先按 version id 取最新信息，否则直接用列表里的 url/filename
        vid = version.get("id")
        if vid:
            try:
                r = requests.get(f"https://api.modrinth.com/v2/version/{vid}", headers=UA, timeout=20)
                if r.status_code < 400:
                    vv = r.json()
                    files = vv.get("files") or []
                    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
                    if primary:
                        v = {
                            "name": vv.get("name"), "versionNumber": vv.get("version_number"),
                            "url": primary.get("url"), "filename": primary.get("filename"),
                            "size": primary.get("size", 0),
                            "deps": [d for d in (vv.get("dependencies") or [])
                                     if d.get("dependency_type") == "required"],
                        }
            except Exception:
                v = None
        if v is None and version.get("url") and version.get("filename"):
            v = version
    if v is None:
        vers = modrinth_versions(project_id, mc, loader)
        if not vers:
            vers = modrinth_versions(project_id)
        if not vers:
            raise ValueError("没有找到可下载的文件")
        v = vers[0]
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / (v.get("filename") or f"{project_id}.jar")
    r = requests.get(v["url"], headers=UA, timeout=120, stream=True)
    r.raise_for_status()
    with open(target, "wb") as f:
        for chunk in r.iter_content(65536):
            f.write(chunk)
    return {"file": str(target), "name": target.name, "size": target.stat().st_size,
            "version": v.get("versionNumber", ""), "deps": v.get("deps", [])}


# ------------------------------------------------------------------ CurseForge
def search_curseforge(api_key: str, query: str = "", mc: str = "", loader: str = "",
                      offset: int = 0, limit: int = 24, sort: str = "downloads") -> Dict[str, Any]:
    if not api_key:
        raise ValueError("CurseForge 需要 API Key：设置 → 下载 → CurseForge API Key")
    sort_field = {"downloads": 6, "relevance": 2, "follows": 3, "newest": 11, "updated": 12}.get(sort, 6)
    params: Dict[str, Any] = {
        "gameId": CURSEFORGE_GAME_MC, "classId": CURSEFORGE_CLASS_MOD,
        "searchFilter": query or "", "sortField": sort_field, "sortOrder": "desc",
        "index": offset, "pageSize": limit,
    }
    if mc:
        params["gameVersion"] = mc
    cf_l = CF_LOADER.get((loader or "").lower())
    if cf_l:
        params["modLoaderType"] = cf_l
    r = requests.get(f"{CURSEFORGE_BASE}/mods/search", params=params,
                     headers={**UA, "x-api-key": api_key}, timeout=20)
    if r.status_code == 403:
        raise ValueError("CurseForge API Key 无效")
    if r.status_code >= 400:
        raise ValueError(f"CurseForge 搜索失败：{r.status_code}")
    d = r.json()
    hits = []
    for m in d.get("data", []):
        hits.append({
            "source": "curseforge", "id": m.get("id"), "slug": m.get("slug"),
            "title": m.get("name"), "description": (m.get("summary") or "")[:200],
            "author": (m.get("authors") or [{}])[0].get("name", ""),
            "downloads": m.get("downloadCount", 0), "follows": 0,
            "icon": m.get("logo", {}).get("thumbnailUrl") or "",
            "categories": [c.get("name") for c in (m.get("categories") or [])][:4],
            "versions": (m.get("latestFilesIndexes") or [{}])[:3],
            "url": (m.get("links") or {}).get("websiteUrl", ""),
        })
    return {"source": "curseforge", "hits": hits,
            "total": (d.get("pagination") or {}).get("totalCount", len(hits))}


CF_LOADER_REV = {v: k for k, v in CF_LOADER.items()}


def curseforge_versions(api_key: str, mod_id: int, mc: str = "", loader: str = "") -> List[Dict[str, Any]]:
    """列出 CurseForge 模组的可下载文件（版本）。"""
    if not api_key:
        raise ValueError("CurseForge 需要 API Key：设置 → 下载 → CurseForge API Key")
    params: Dict[str, Any] = {}
    if mc:
        params["gameVersion"] = mc
    cf_l = CF_LOADER.get((loader or "").lower())
    if cf_l:
        params["modLoaderType"] = cf_l
    r = requests.get(f"{CURSEFORGE_BASE}/mods/{mod_id}/files", params=params,
                     headers={**UA, "x-api-key": api_key}, timeout=20)
    if r.status_code == 403:
        raise ValueError("CurseForge API Key 无效")
    if r.status_code >= 400:
        raise ValueError(f"获取 CurseForge 文件列表失败：{r.status_code}")
    files = r.json().get("data") or []
    if not files and params:
        r = requests.get(f"{CURSEFORGE_BASE}/mods/{mod_id}/files",
                         headers={**UA, "x-api-key": api_key}, timeout=20)
        if r.status_code < 400:
            files = r.json().get("data") or []
    out = []
    for f in files:
        fid = f.get("id")
        url = f.get("downloadUrl") or (f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{f.get('fileName')}"
                                       if fid and f.get("fileName") else "")
        gvs = [str(x) for x in (f.get("gameVersions") or [])]
        out.append({
            "fileId": fid,
            "name": f.get("displayName") or f.get("fileName") or str(fid),
            "versionNumber": f.get("displayName") or f.get("fileName") or str(fid),
            "versionType": {1: "release", 2: "beta", 3: "alpha"}.get(f.get("releaseType"), "release"),
            "gameVersions": gvs,
            "loaders": [loader] if loader else [],
            "url": url,
            "filename": f.get("fileName") or f"{fid}.jar",
            "size": f.get("fileLength", 0),
            "downloads": f.get("downloadCount", 0),
            "deps": [],
            "date": f.get("fileDate", ""),
        })
    out.sort(key=lambda x: x.get("date") or "", reverse=True)
    return out


def install_from_curseforge(api_key: str, mod_id: int, mc: str, loader: str, dest: Path,
                            file_id: Optional[Any] = None) -> Dict[str, Any]:
    if not api_key:
        raise ValueError("CurseForge 需要 API Key")
    f0 = None
    if file_id not in (None, ""):
        r = requests.get(f"{CURSEFORGE_BASE}/mods/{mod_id}/files/{int(file_id)}",
                         headers={**UA, "x-api-key": api_key}, timeout=20)
        if r.status_code < 400:
            f0 = r.json().get("data")
        if not f0:
            raise ValueError("找不到所选版本文件")
    else:
        params: Dict[str, Any] = {"gameVersion": mc} if mc else {}
        cf_l = CF_LOADER.get((loader or "").lower())
        if cf_l:
            params["modLoaderType"] = cf_l
        r = requests.get(f"{CURSEFORGE_BASE}/mods/{mod_id}/files", params=params,
                         headers={**UA, "x-api-key": api_key}, timeout=20)
        if r.status_code >= 400:
            raise ValueError("获取 CurseForge 文件失败")
        files = r.json().get("data") or []
        if not files:
            r = requests.get(f"{CURSEFORGE_BASE}/mods/{mod_id}/files",
                             headers={**UA, "x-api-key": api_key}, timeout=20)
            files = r.json().get("data") or []
        if not files:
            raise ValueError("该模组没有可用文件")
        f0 = files[0]
    url = f0.get("downloadUrl") or f"https://edge.forgecdn.net/files/{f0['id'] // 1000}/{f0['id'] % 1000}/{f0['fileName']}"
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f0["fileName"]
    resp = requests.get(url, headers=UA, timeout=180, stream=True)
    resp.raise_for_status()
    with open(target, "wb") as fh:
        for chunk in resp.iter_content(65536):
            fh.write(chunk)
    return {"file": str(target), "name": target.name, "size": target.stat().st_size,
            "version": f0.get("displayName", "")}