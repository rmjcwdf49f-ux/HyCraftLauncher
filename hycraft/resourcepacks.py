# -*- coding: utf-8 -*-
"""材质包（Resource Packs）：Modrinth / CurseForge / MCIM 国内镜像 搜索下载 + 本地材质管理。"""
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
CURSEFORGE_GAME_MC = 432
CURSEFORGE_CLASS_RESOURCEPACK = 12

# Modrinth 资源包分类 -> 中文名（UI 用 tag 展示原分类）
RP_CATEGORY_CN = {
    "16x": "16x", "32x": "32x", "64x": "64x", "128x": "128x", "256x": "256x", "512x+": "512x+",
    "realistic": "写实", "simplistic": "简约", "themed": "主题", "vanilla-like": "原版风",
    "tweaks": "微调", "audio": "音频", "fonts": "字体", "gui": "界面", "locale": "语言",
    "models": "模型", "modded": "模组支持", "combat": "战斗", "decoration": "装饰",
    "minecraft": "Minecraft", "environment": "环境", "entities": "实体", "blocks": "方块",
}


def game_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    root = Path(root)
    # 反编译/解包工作区：原目录就是游戏目录，不能创建 versions/<id>
    try:
        if versions.is_standalone_workspace(root, vid):
            return root
    except Exception:
        pass
    vset = versions.get_version_settings(cfg, vid)
    return mcpath.isolated_game_dir(root, vid, bool(vset.get("isolation") or cfg.get("versionIsolation")))


def resourcepacks_dir(root: Path, vid: str, cfg: Dict[str, Any]) -> Path:
    d = game_dir(root, vid, cfg) / "resourcepacks"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _pack_description(z: zipfile.ZipFile) -> str:
    try:
        raw = z.read("pack.mcmeta").decode("utf-8", "ignore")
        data = json.loads(raw)
        desc = (data.get("pack") or {}).get("description", "")
        if isinstance(desc, dict):
            desc = desc.get("text") or desc.get("translate") or ""
        desc = re.sub(r"\u00a7.", "", str(desc)).strip()
        return desc[:160]
    except Exception:
        return ""


def list_resourcepacks(root: Path, vid: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
    d = resourcepacks_dir(root, vid, cfg)
    items: List[Dict[str, Any]] = []
    try:
        entries = sorted(d.iterdir(), key=lambda x: x.name.lower())
    except Exception:
        entries = []
    for p in entries:
        if p.is_file() and p.suffix.lower() in (".zip", ".mcpack"):
            desc = ""
            try:
                with zipfile.ZipFile(p) as z:
                    desc = _pack_description(z)
            except Exception:
                pass
            items.append({
                "file": p.name, "path": str(p), "name": p.stem, "desc": desc,
                "size": round(p.stat().st_size / 1024, 1),
                "mb": round(p.stat().st_size / 1048576, 2),
                "kind": "zip", "enabled": True,
            })
        elif p.is_dir() and (p / "pack.mcmeta").exists():
            items.append({
                "file": p.name, "path": str(p), "name": p.name, "desc": "",
                "size": 0, "mb": 0, "kind": "dir", "enabled": True,
            })
    return {"dir": str(d), "items": items, "total": len(items), "enabled": len(items)}


def delete_resourcepack(path: str) -> None:
    p = Path(path)
    if not p.exists():
        return
    if p.is_file() and p.suffix.lower() in (".zip", ".mcpack"):
        p.unlink()
    elif p.is_dir() and (p / "pack.mcmeta").exists():
        import shutil
        shutil.rmtree(p, ignore_errors=True)


def _mirror_cdn(url: str) -> str:
    """把 Modrinth / CurseForge 官方 CDN 地址替换为 MCIM 国内镜像地址。"""
    if not url:
        return url
    return (url.replace("https://cdn.modrinth.com", MCIM_BASE)
               .replace("http://cdn.modrinth.com", MCIM_BASE)
               .replace("https://edge.forgecdn.net", MCIM_BASE)
               .replace("http://edge.forgecdn.net", MCIM_BASE))


# ------------------------------------------------------------------ Modrinth
def _rp_facets(mc: str, category: str, project_type: str = "resourcepack") -> str:
    facets: List[List[str]] = [[f"project_type:{project_type}"]]
    if mc:
        facets.append([f"versions:{mc}"])
    if category and category != "all":
        facets.append([f"categories:{category}"])
    return json.dumps(facets)


def search_modrinth(query: str = "", mc: str = "", offset: int = 0, limit: int = 24,
                    sort: str = "downloads", category: str = "", base: str = MODRINTH_API,
                    source: str = "modrinth", project_type: str = "resourcepack") -> Dict[str, Any]:
    params = {
        "query": query or "",
        "facets": _rp_facets(mc, category, project_type),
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
            "categories": (h.get("categories") or [])[:5],
            "versions": (h.get("versions") or [])[-3:],
            "url": f"https://modrinth.com/{project_type}/{h.get('slug')}",
        })
    return {"source": source, "hits": hits, "total": d.get("total_hits", len(hits))}


def _mirror_url_for_modrinth(project_id: str, version_id: str, filename: str, url: str) -> str:
    if url and "cdn.modrinth.com" in url:
        return _mirror_cdn(url)
    if project_id and version_id and filename:
        return f"{MCIM_BASE}/data/{project_id}/versions/{version_id}/{filename}"
    return ""


def modrinth_versions(project_id: str, mc: str = "", base: str = MODRINTH_API,
                      source: str = "modrinth") -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {}
    if mc:
        params["game_versions"] = json.dumps([mc])
    r = requests.get(f"{base}/v2/project/{project_id}/version", params=params, headers=UA, timeout=20)
    if r.status_code >= 400:
        raise ValueError("获取 Modrinth 材质版本列表失败")
    out = []
    for v in r.json():
        files = v.get("files") or []
        primary = next((f for f in files if f.get("primary")), files[0] if files else None)
        if not primary:
            continue
        url = primary.get("url") or ""
        fname = primary.get("filename") or ""
        out.append({
            "id": v.get("id", ""),
            "name": v.get("name"), "versionNumber": v.get("version_number"),
            "versionType": v.get("version_type", "release"),
            "gameVersions": v.get("game_versions", []), "loaders": [],
            "url": url,
            "mirrorUrl": _mirror_url_for_modrinth(project_id, v.get("id", ""), fname, url),
            "filename": fname, "size": primary.get("size", 0),
            "downloads": v.get("downloads", 0), "date": v.get("date_published", ""),
            "deps": [],
        })
    return out


# ------------------------------------------------------------------ CurseForge
def _cf_base(api_key: str, force_mirror: bool = False):
    """有 API Key 时优先官方；没有 Key 或强制镜像时走 MCIM 国内镜像（无需 Key）。"""
    if api_key and not force_mirror:
        return CURSEFORGE_BASE, {**UA, "x-api-key": api_key}
    return MCIM_CURSEFORGE, dict(UA)


def search_curseforge(api_key: str, query: str = "", mc: str = "", offset: int = 0,
                      limit: int = 24, sort: str = "downloads",
                      force_mirror: bool = False,
                      class_id: int = CURSEFORGE_CLASS_RESOURCEPACK) -> Dict[str, Any]:
    base, headers = _cf_base(api_key, force_mirror)
    sort_field = {"downloads": 6, "relevance": 2, "follows": 3, "newest": 11, "updated": 12}.get(sort, 6)
    params: Dict[str, Any] = {
        "gameId": CURSEFORGE_GAME_MC, "classId": class_id,
        "searchFilter": query or "", "sortField": sort_field, "sortOrder": "desc",
        "index": offset, "pageSize": limit,
    }
    if mc:
        params["gameVersion"] = mc
    r = requests.get(f"{base}/v1/mods/search", params=params, headers=headers, timeout=20)
    if r.status_code == 403:
        raise ValueError("CurseForge API Key 无效（可清空 Key 使用国内镜像）")
    if r.status_code >= 400:
        raise ValueError(f"CurseForge 搜索失败：{r.status_code}")
    d = r.json()
    rows = d.get("data", [])
    if not rows and mc:
        # 材质包有时没有标注过滤的版本，退回不过滤版本再试一次
        params.pop("gameVersion", None)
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
            "categories": [c.get("name") for c in (m.get("categories") or [])][:5],
            "versions": [(x.get("gameVersion") or "") for x in (m.get("latestFilesIndexes") or [])][:3],
            "url": (m.get("links") or {}).get("websiteUrl", ""),
        })
    return {"source": "curseforge", "hits": hits,
            "total": (d.get("pagination") or {}).get("totalCount", len(hits)),
            "mirror": base == MCIM_CURSEFORGE}


def _cf_file_urls(f: Dict[str, Any]) -> tuple:
    fid = f.get("id")
    fname = f.get("fileName") or ""
    official = f.get("downloadUrl") or (
        f"https://edge.forgecdn.net/files/{fid // 1000}/{fid % 1000}/{fname}" if fid and fname else "")
    mirror = ""
    if fid and fname:
        mirror = f"{MCIM_BASE}/files/{fid // 1000}/{fid % 1000}/{fname}"
    elif official:
        mirror = _mirror_cdn(official)
    return official, mirror


def curseforge_versions(api_key: str, mod_id: int, mc: str = "",
                        force_mirror: bool = False) -> List[Dict[str, Any]]:
    base, headers = _cf_base(api_key, force_mirror)
    params: Dict[str, Any] = {}
    if mc:
        params["gameVersion"] = mc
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
        official, mirror = _cf_file_urls(f)
        fname = f.get("fileName") or f"{fid}.zip"
        gvs = [str(x) for x in (f.get("gameVersions") or [])]
        out.append({
            "fileId": fid,
            "name": f.get("displayName") or fname,
            "versionNumber": f.get("displayName") or fname,
            "versionType": {1: "release", 2: "beta", 3: "alpha"}.get(f.get("releaseType"), "release"),
            "gameVersions": gvs, "loaders": [],
            "url": official, "mirrorUrl": mirror,
            "filename": fname, "size": f.get("fileLength", 0),
            "downloads": f.get("downloadCount", 0), "deps": [],
            "date": f.get("fileDate", ""),
        })
    out.sort(key=lambda x: x.get("date") or "", reverse=True)
    return out


# ------------------------------------------------------------------ 下载与安装
def _download(urls: List[str], target: Path, headers: Optional[Dict[str, str]] = None) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".part")
    last = None
    tried = set()
    for u in urls:
        if not u or u in tried:
            continue
        tried.add(u)
        try:
            r = requests.get(u, headers=headers or UA, timeout=180, stream=True, allow_redirects=True)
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
                last = "下载文件为空"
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
    raise ValueError(f"材质包下载失败：{last}")


def install_from_modrinth(project_id: str, mc: str, dest: Path,
                          version: Optional[Dict[str, Any]] = None,
                          prefer_mirror: bool = False,
                          base: str = MODRINTH_API) -> Dict[str, Any]:
    v = None
    if version:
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
                        fname = primary.get("filename") or ""
                        v = {
                            "name": vv.get("name"), "versionNumber": vv.get("version_number"),
                            "url": url, "mirrorUrl": _mirror_url_for_modrinth(project_id, vid, fname, url),
                            "filename": fname, "size": primary.get("size", 0),
                        }
            except Exception:
                v = None
        if v is None and version.get("url") and version.get("filename"):
            v = dict(version)
            if not v.get("mirrorUrl"):
                v["mirrorUrl"] = _mirror_url_for_modrinth(project_id, v.get("id", ""),
                                                          v.get("filename", ""), v.get("url", ""))
    if v is None:
        vers = modrinth_versions(project_id, mc, base=base)
        if not vers:
            vers = modrinth_versions(project_id, "", base=base)
        if not vers:
            raise ValueError("没有找到可下载的材质文件")
        v = vers[0]
    urls = [v.get("mirrorUrl"), v.get("url")] if prefer_mirror else [v.get("url"), v.get("mirrorUrl")]
    target = dest / (v.get("filename") or f"{project_id}.zip")
    used = _download([u for u in urls if u], target)
    return {"file": str(target), "name": target.name, "size": target.stat().st_size,
            "version": v.get("versionNumber", ""), "url": used}


def install_from_curseforge(api_key: str, mod_id: int, mc: str, dest: Path,
                            file_id: Optional[Any] = None,
                            force_mirror: bool = False) -> Dict[str, Any]:
    base, headers = _cf_base(api_key, force_mirror)
    f0 = None
    if file_id not in (None, ""):
        r = requests.get(f"{base}/v1/mods/{mod_id}/files/{int(file_id)}", headers=headers, timeout=20)
        if r.status_code < 400:
            f0 = r.json().get("data")
        if not f0:
            raise ValueError("找不到所选材质版本文件")
    else:
        params: Dict[str, Any] = {"gameVersion": mc} if mc else {}
        r = requests.get(f"{base}/v1/mods/{mod_id}/files", params=params, headers=headers, timeout=20)
        if r.status_code >= 400:
            raise ValueError("获取 CurseForge 文件失败")
        files = r.json().get("data") or []
        if not files:
            r = requests.get(f"{base}/v1/mods/{mod_id}/files", headers=headers, timeout=20)
            files = r.json().get("data") or []
        if not files:
            raise ValueError("该材质包没有可用文件")
        f0 = files[0]
    official, mirror = _cf_file_urls(f0)
    urls = [mirror, official] if force_mirror else [official, mirror]
    fname = f0.get("fileName") or f"{f0.get('id', 'resourcepack')}.zip"
    target = dest / fname
    used = _download([u for u in urls if u], target)
    return {"file": str(target), "name": target.name, "size": target.stat().st_size,
            "version": f0.get("displayName", ""), "url": used}