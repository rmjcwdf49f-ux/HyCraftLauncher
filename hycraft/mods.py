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

UA = {"User-Agent": "HyCraftLauncher/1.1 (contact: local)"}

MODRINTH_API = "https://api.modrinth.com"
MCIM_BASE = "https://mod.mcimirror.top"
MCIM_MODRINTH = MCIM_BASE + "/modrinth"
MCIM_CURSEFORGE = MCIM_BASE + "/curseforge"

CURSEFORGE_BASE = "https://api.curseforge.com"
CURSEFORGE_CLASS_MOD = 6
CURSEFORGE_GAME_MC = 432
CF_LOADER = {"forge": 1, "cauldron": 2, "liteloader": 3, "fabric": 4, "quilt": 5, "neoforge": 6}


def _mirror_cdn(url: str) -> str:
    if not url:
        return url
    return (url.replace("https://cdn.modrinth.com", MCIM_BASE)
               .replace("http://cdn.modrinth.com", MCIM_BASE)
               .replace("https://edge.forgecdn.net", MCIM_BASE)
               .replace("http://edge.forgecdn.net", MCIM_BASE))


def _cf_base(api_key: str):
    """有 API Key 用官方 CurseForge；没有 Key 自动走 MCIM 国内镜像（无需 Key）。"""
    if api_key:
        return CURSEFORGE_BASE, {**UA, "x-api-key": api_key}
    return MCIM_CURSEFORGE, dict(UA)


def _download_urls(urls: List[str], target: Path) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    last: Any = None
    for u in urls:
        if not u:
            continue
        try:
            r = requests.get(u, headers=UA, timeout=180, stream=True, allow_redirects=True)
            if r.status_code >= 400:
                last = f"HTTP {r.status_code}"
                r.close()
                continue
            with open(tmp, "wb") as fh:
                for chunk in r.iter_content(65536):
                    if chunk:
                        fh.write(chunk)
            r.close()
            if tmp.stat().st_size <= 0:
                last = "文件为空"
                tmp.unlink(missing_ok=True)
                continue
            if target.exists():
                target.unlink()
            tmp.replace(target)
            return u
        except Exception as e:  # noqa: BLE001
            last = e
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
    raise ValueError(f"下载失败：{last}")

MODRINTH_LOADER = {"forge": "forge", "fabric": "fabric", "quilt": "quilt", "neoforge": "neoforge",
                   "liteloader": "liteloader", "optifine": "optifine", "vanilla": ""}


def game_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    root = Path(root)
    # 反编译/解包工作区：原目录就是游戏目录；绝不能在它下面创建 versions/<id>
    try:
        if versions.is_standalone_workspace(root, vid):
            return root
    except Exception:
        pass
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
                    limit: int = 24, sort: str = "downloads", category: str = "",
                    base: str = MODRINTH_API, source: str = "modrinth") -> Dict[str, Any]:
    params = {
        "query": query or "",
        "facets": _modrinth_facets(mc, loader, category),
        "limit": limit, "offset": offset,
        "index": {"downloads": "downloads", "relevance": "relevance", "follows": "follows",
                  "newest": "newest", "updated": "updated"}.get(sort, "downloads"),
    }
    r = requests.get(f"{base}/v2/search", params=params, headers=UA, timeout=20)
    r.raise_for_status()
    d = r.json()
    hits = []
    for h in d.get("hits", []):
        hits.append({
            "source": source, "id": h.get("project_id"), "slug": h.get("slug"),
            "title": h.get("title"), "description": h.get("description"),
            "author": h.get("author"), "downloads": h.get("downloads", 0),
            "follows": h.get("follows", 0), "icon": h.get("icon_url") or "",
            "categories": (h.get("categories") or [])[:4],
            "versions": (h.get("versions") or [])[-3:],
            "url": f"https://modrinth.com/mod/{h.get('slug')}",
        })
    return {"source": source, "hits": hits, "total": d.get("total_hits", len(hits))}


def modrinth_versions(project_id: str, mc: str = "", loader: str = "",
                      base: str = MODRINTH_API, source: str = "modrinth") -> List[Dict[str, Any]]:
    params = {}
    if mc:
        params["game_versions"] = json.dumps([mc])
    ldr = MODRINTH_LOADER.get((loader or "").lower(), loader or "")
    if ldr:
        params["loaders"] = json.dumps([ldr])
    r = requests.get(f"{base}/v2/project/{project_id}/version",
                     params=params, headers=UA, timeout=20)
    if r.status_code >= 400:
        raise ValueError("获取 Modrinth 文件列表失败")
    out = []
    for v in r.json():
        files = v.get("files") or []
        primary = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not primary:
            continue
        url = primary.get("url") or ""
        out.append({
            "id": v.get("id", ""),
            "name": v.get("name"), "versionNumber": v.get("version_number"),
            "versionType": v.get("version_type", "release"),
            "gameVersions": v.get("game_versions", []), "loaders": v.get("loaders", []),
            "url": url, "mirrorUrl": _mirror_cdn(url), "filename": primary.get("filename"),
            "size": primary.get("size", 0), "downloads": v.get("downloads", 0),
            "deps": [d for d in (v.get("dependencies") or []) if d.get("dependency_type") == "required"],
            "date": v.get("date_published", ""),
        })
    return out


def install_from_modrinth(project_id: str, mc: str, loader: str, dest: Path,
                          version: Optional[Dict[str, Any]] = None,
                          prefer_mirror: bool = False, base: str = MODRINTH_API) -> Dict[str, Any]:
    v = None
    if version:
        # 用户明确选择的版本：优先按 version id 取最新信息，否则直接用列表里的 url/filename
        vid = version.get("id")
        if vid:
            try:
                r = requests.get(f"{base}/v2/version/{vid}", headers=UA, timeout=20)
                if r.status_code < 400:
                    vv = r.json()
                    files = vv.get("files") or []
                    primary = next((f for f in files if f.get("primary")), files[0] if files else None)
                    if primary:
                        url = primary.get("url") or ""
                        v = {
                            "name": vv.get("name"), "versionNumber": vv.get("version_number"),
                            "url": url, "mirrorUrl": _mirror_cdn(url),
                            "filename": primary.get("filename"),
                            "size": primary.get("size", 0),
                            "deps": [d for d in (vv.get("dependencies") or [])
                                     if d.get("dependency_type") == "required"],
                        }
            except Exception:
                v = None
        if v is None and version.get("url") and version.get("filename"):
            v = dict(version)
            v.setdefault("mirrorUrl", _mirror_cdn(v.get("url", "")))
    if v is None:
        vers = modrinth_versions(project_id, mc, loader, base=base)
        if not vers:
            vers = modrinth_versions(project_id, "", "", base=base)
        if not vers:
            raise ValueError("没有找到可下载的文件")
        v = vers[0]
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / (v.get("filename") or f"{project_id}.jar")
    urls = [v.get("mirrorUrl"), v.get("url")] if prefer_mirror else [v.get("url"), v.get("mirrorUrl")]
    used = _download_urls([u for u in urls if u], target)
    return {"file": str(target), "name": target.name, "size": target.stat().st_size,
            "version": v.get("versionNumber", ""), "deps": v.get("deps", []), "url": used}


# ------------------------------------------------------------------ CurseForge
def search_curseforge(api_key: str, query: str = "", mc: str = "", loader: str = "",
                      offset: int = 0, limit: int = 24, sort: str = "downloads") -> Dict[str, Any]:
    base, headers = _cf_base(api_key)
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
    r = requests.get(f"{base}/v1/mods/search", params=params, headers=headers, timeout=20)
    if r.status_code == 403:
        raise ValueError("CurseForge API Key 无效（可清空 Key 使用国内镜像）")
    if r.status_code >= 400:
        raise ValueError(f"CurseForge 搜索失败：{r.status_code}")
    d = r.json()
    rows = d.get("data", [])
    if not rows and loader:
        # 国内镜像/资源包有时没标加载器过滤，退回不限加载器再试一次
        params.pop("modLoaderType", None)
        r = requests.get(f"{base}/v1/mods/search", params=params, headers=headers, timeout=20)
        if r.status_code < 400:
            d = r.json()
            rows = d.get("data", [])
    hits = []
    for m in rows:
        hits.append({
            "source": "curseforge", "id": m.get("id"), "slug": m.get("slug"),
            "title": m.get("name"), "description": (m.get("summary") or "")[:200],
            "author": (m.get("authors") or [{}])[0].get("name", ""),
            "downloads": m.get("downloadCount", 0), "follows": 0,
            "icon": (m.get("logo") or {}).get("thumbnailUrl") or "",
            "categories": [c.get("name") for c in (m.get("categories") or [])][:4],
            "versions": [(x.get("gameVersion") or "") if isinstance(x, dict) else str(x)
                         for x in (m.get("latestFilesIndexes") or [])][:3],
            "url": (m.get("links") or {}).get("websiteUrl", ""),
        })
    return {"source": "curseforge", "hits": hits,
            "total": (d.get("pagination") or {}).get("totalCount", len(hits)),
            "mirror": base == MCIM_CURSEFORGE}


CF_LOADER_REV = {v: k for k, v in CF_LOADER.items()}


def curseforge_versions(api_key: str, mod_id: int, mc: str = "", loader: str = "") -> List[Dict[str, Any]]:
    """列出 CurseForge 模组的可下载文件（版本）。"""
    base, headers = _cf_base(api_key)
    params: Dict[str, Any] = {}
    if mc:
        params["gameVersion"] = mc
    cf_l = CF_LOADER.get((loader or "").lower())
    if cf_l:
        params["modLoaderType"] = cf_l
    r = requests.get(f"{base}/v1/mods/{mod_id}/files", params=params, headers=headers, timeout=20)
    if r.status_code == 403:
        raise ValueError("CurseForge API Key 无效（可清空 Key 使用国内镜像）")
    if r.status_code >= 400:
        raise ValueError(f"获取 CurseForge 文件列表失败：{r.status_code}")
    files = r.json().get("data") or []
    if not files and params:
        r = requests.get(f"{base}/v1/mods/{mod_id}/files", headers=headers, timeout=20)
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
            "url": url, "mirrorUrl": _mirror_cdn(url),
            "filename": f.get("fileName") or f"{fid}.jar",
            "size": f.get("fileLength", 0),
            "downloads": f.get("downloadCount", 0),
            "deps": [],
            "date": f.get("fileDate", ""),
        })
    out.sort(key=lambda x: x.get("date") or "", reverse=True)
    return out


def install_from_curseforge(api_key: str, mod_id: int, mc: str, loader: str, dest: Path,
                            file_id: Optional[Any] = None,
                            prefer_mirror: bool = False) -> Dict[str, Any]:
    base, headers = _cf_base(api_key)
    f0 = None
    if file_id not in (None, ""):
        r = requests.get(f"{base}/v1/mods/{mod_id}/files/{int(file_id)}",
                         headers=headers, timeout=20)
        if r.status_code < 400:
            f0 = r.json().get("data")
        if not f0:
            raise ValueError("找不到所选版本文件")
    else:
        params: Dict[str, Any] = {"gameVersion": mc} if mc else {}
        cf_l = CF_LOADER.get((loader or "").lower())
        if cf_l:
            params["modLoaderType"] = cf_l
        r = requests.get(f"{base}/v1/mods/{mod_id}/files", params=params,
                         headers=headers, timeout=20)
        if r.status_code >= 400:
            raise ValueError("获取 CurseForge 文件失败")
        files = r.json().get("data") or []
        if not files:
            r = requests.get(f"{base}/v1/mods/{mod_id}/files",
                             headers=headers, timeout=20)
            files = r.json().get("data") or []
        if not files:
            raise ValueError("该模组没有可用文件")
        f0 = files[0]
    url = f0.get("downloadUrl") or f"https://edge.forgecdn.net/files/{f0['id'] // 1000}/{f0['id'] % 1000}/{f0['fileName']}"
    mirror = _mirror_cdn(url)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / f0["fileName"]
    urls = [mirror, url] if prefer_mirror else [url, mirror]
    used = _download_urls([u for u in urls if u], target)
    return {"file": str(target), "name": target.name, "size": target.stat().st_size,
            "version": f0.get("displayName", ""), "url": used}