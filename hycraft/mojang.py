# -*- coding: utf-8 -*-
"""Mojang 版本清单与资源下载（含国内镜像回退）。"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from . import mcpath

MANIFEST_URLS = {
    "official": "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json",
    "mirror": "https://launchermeta.mojang.com/mc/game/version_manifest_v2.json",
    "bmclapi": "https://bmclapi2.bangbang93.com/mc/game/version_manifest_v2.json",
}

MIRRORS = [
    ("https://launchermeta.mojang.com", "https://bmclapi2.bangbang93.com"),
    ("https://piston-meta.mojang.com", "https://bmclapi2.bangbang93.com"),
    ("https://libraries.minecraft.net", "https://bmclapi2.bangbang93.com/maven"),
    ("https://resources.download.minecraft.net", "https://bmclapi2.bangbang93.com/assets"),
    ("https://launcher.mojang.com", "https://bmclapi2.bangbang93.com"),
    ("https://piston-data.mojang.com", "https://bmclapi2.bangbang93.com"),
]

UA = {"User-Agent": "HyCraftLauncher/1.0"}


class Mirror:
    def __init__(self, source: str):
        self.source = source or "official"

    def url(self, url: str) -> str:
        if self.source == "official" or not url:
            return url
        out = url
        for src, dst in MIRRORS:
            if out.startswith(src):
                out = dst + out[len(src):]
                break
        return out

    def origin(self, url: str) -> str:
        out = url
        for src, dst in MIRRORS:
            if out.startswith(dst):
                out = src + out[len(dst):]
                break
        return out


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update(UA)
    return s


# ------------------------------------------------------------------ 清单
def fetch_manifest(source: str = "official", timeout: int = 20) -> Dict[str, Any]:
    order = [source] if source in MANIFEST_URLS else ["official"]
    if source == "official":
        order = ["official", "mirror", "bmclapi"]
    last = None
    for key in order:
        try:
            r = requests.get(MANIFEST_URLS[key], headers=UA, timeout=timeout)
            r.raise_for_status()
            d = r.json()
            d["_source"] = key
            return d
        except Exception as e:  # noqa: BLE001
            last = e
    raise ValueError(f"获取版本清单失败：{last}")


def manifest_for_ui(d: Dict[str, Any]) -> Dict[str, Any]:
    vers = []
    for v in d.get("versions", []):
        vers.append({
            "id": v.get("id"),
            "type": v.get("type"),
            "url": v.get("url"),
            "time": v.get("time"),
            "releaseTime": v.get("releaseTime"),
            "sha1": v.get("sha1"),
        })
    return {"latest": d.get("latest", {}), "versions": vers, "source": d.get("_source", "")}


def cached_manifest() -> Optional[Dict[str, Any]]:
    from .config import cache_dir

    p = cache_dir() / "version_manifest_v2.json"
    if p.exists():
        try:
            return json.loads(p.read_text("utf-8"))
        except Exception:
            return None
    return None


def fetch_manifest_cached(source: str = "official") -> Dict[str, Any]:
    from .config import cache_dir

    try:
        d = fetch_manifest(source)
        try:
            (cache_dir() / "version_manifest_v2.json").write_text(
                json.dumps(d, ensure_ascii=False), "utf-8")
        except Exception:
            pass
        return d
    except Exception:
        c = cached_manifest()
        if c:
            c["_source"] = "cache"
            return c
        raise


# ------------------------------------------------------------------ 下载器
class Downloader:
    def __init__(self, source: str, threads: int = 32, timeout: int = 15, retry: int = 3,
                 progress: Optional[Callable[[Dict[str, Any]], None]] = None):
        self.mirror = Mirror(source)
        self.threads = max(1, min(int(threads or 8), 64))
        self.timeout = timeout
        self.retry = max(1, retry)
        self.progress = progress
        self.jobs: List[Tuple[str, Path]] = []
        self.done = 0
        self.failed: List[str] = []
        self.total_bytes = 0
        self.done_bytes = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.t0 = time.time()

    def add(self, url: str, dest: Path, skip_existing: bool = True) -> None:
        if not url:
            return
        dest = Path(dest)
        if skip_existing and dest.exists() and dest.stat().st_size > 0:
            return
        self.jobs.append((url, dest))

    def _emit(self, name: str = "") -> None:
        if not self.progress:
            return
        elapsed = max(0.001, time.time() - self.t0)
        self.progress({
            "done": self.done, "total": len(self.jobs),
            "bytes": self.done_bytes, "totalBytes": self.total_bytes,
            "speed": int(self.done_bytes / elapsed),
            "current": name, "failed": len(self.failed),
        })

    def _one(self, url: str, dest: Path) -> Tuple[bool, int, str]:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tries = [(self.mirror.url(url), True), (self.mirror.origin(url), False)]
        for _ in range(self.retry):
            for u, _is_mirror in tries:
                try:
                    with requests.get(u, headers=UA, timeout=self.timeout, stream=True) as r:
                        if r.status_code >= 400:
                            continue
                        n = 0
                        with open(tmp, "wb") as f:
                            for chunk in r.iter_content(65536):
                                if self._stop.is_set():
                                    raise RuntimeError("cancelled")
                                if chunk:
                                    f.write(chunk)
                                    n += len(chunk)
                        os.replace(tmp, dest)
                        return True, n, ""
                except Exception as e:  # noqa: BLE001
                    last = str(e)
                    try:
                        tmp.unlink(missing_ok=True)
                    except Exception:
                        pass
            time.sleep(0.2)
        return False, 0, f"{dest.name}: {last if 'last' in dir() else '未知错误'}"

    def run(self) -> Dict[str, Any]:
        if not self.jobs:
            return {"done": 0, "total": 0, "failed": 0, "seconds": 0}
        # 估算总大小（仅用于显示）
        self._emit("准备中")
        with ThreadPoolExecutor(max_workers=self.threads) as ex:
            futs = {ex.submit(self._one, u, d): (u, d) for u, d in self.jobs}
            for fut in as_completed(futs):
                ok, n, msg = fut.result()
                with self._lock:
                    self.done += 1
                    if ok:
                        self.done_bytes += n
                    else:
                        self.failed.append(msg)
                self._emit(futs[fut][1].name)
        return {"done": self.done, "total": len(self.jobs), "failed": len(self.failed),
                "seconds": round(time.time() - self.t0, 1)}

    def cancel(self) -> None:
        self._stop.set()


# ------------------------------------------------------------------ 规则
def rules_allow(rules: Optional[List[Dict[str, Any]]], features: Optional[Dict[str, bool]] = None) -> bool:
    if not rules:
        return True
    features = features or {}
    allow = False
    for rule in rules:
        action = rule.get("action", "allow")
        os_rule = rule.get("os") or {}
        ok = True
        if os_rule:
            name = os_rule.get("name")
            if name and name != "windows":
                ok = False
            ver = os_rule.get("version")
            if ok and ver:
                try:
                    if not re.search(ver, "10.0.22631"):
                        ok = False
                except re.error:
                    pass
            arch = os_rule.get("arch")
            if ok and arch and arch != "x86_64":
                pass
        feat = rule.get("features") or {}
        for k, v in feat.items():
            if bool(features.get(k)) != bool(v):
                ok = False
        if ok:
            allow = (action == "allow")
    return allow


def lib_path(root: Path, lib: Dict[str, Any]) -> Optional[Path]:
    dl = (lib.get("downloads") or {}).get("artifact")
    if dl and dl.get("path"):
        return root / "libraries" / dl["path"]
    name = lib.get("name", "")
    parts = name.split(":")
    if len(parts) >= 3:
        group, art, ver = parts[0], parts[1], parts[2]
        cls = parts[3] if len(parts) > 3 else ""
        fn = f"{art}-{ver}" + (f"-{cls}" if cls else "") + ".jar"
        return root / "libraries" / group.replace(".", "/") / art / ver / fn
    return None


def lib_url(lib: Dict[str, Any]) -> Optional[str]:
    dl = (lib.get("downloads") or {}).get("artifact")
    if dl and dl.get("url"):
        return dl["url"]
    name = lib.get("name", "")
    parts = name.split(":")
    if len(parts) >= 3:
        group, art, ver = parts[0], parts[1], parts[2]
        cls = parts[3] if len(parts) > 3 else ""
        fn = f"{art}-{ver}" + (f"-{cls}" if cls else "") + ".jar"
        return f"https://libraries.minecraft.net/{group.replace('.', '/')}/{art}/{ver}/{fn}"
    return None


# ------------------------------------------------------------------ 安装
def install_version(root: Path, version_id: str, version_url: str, source: str = "official",
                    threads: int = 32, timeout: int = 15, retry: int = 3,
                    progress: Optional[Callable[[Dict[str, Any]], None]] = None,
                    log: Optional[Callable[[str], None]] = None,
                    with_assets: bool = True) -> Dict[str, Any]:
    """完整安装一个原版版本：json / client.jar / libraries / natives / assets。"""
    mcpath.ensure_structure(root)
    mirror = Mirror(source)
    t0 = time.time()

    def say(msg: str):
        if log:
            log(msg)

    def emit(stage: str, **kw):
        if progress:
            progress({"stage": stage, **kw})

    say(f"获取版本 json：{version_id}")
    r = requests.get(mirror.url(version_url) if source != "official" else version_url,
                     headers=UA, timeout=timeout)
    if r.status_code >= 400:
        r = requests.get(version_url, headers=UA, timeout=timeout)
    r.raise_for_status()
    vjson = r.json()
    vdir = mcpath.version_dir(root, version_id)
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / f"{version_id}.json").write_text(json.dumps(vjson, ensure_ascii=False, indent=2), "utf-8")

    # 1) 客户端 jar
    dl = Downloader(source, threads, timeout, retry, progress)
    client = (vjson.get("downloads") or {}).get("client") or {}
    if client.get("url"):
        dl.add(client["url"], vdir / f"{version_id}.jar")
    # 2) 日志配置
    logging_cfg = (vjson.get("logging") or {}).get("client") or {}
    log_file = None
    if logging_cfg.get("file", {}).get("url"):
        log_file = root / "assets" / "log_configs" / logging_cfg["file"]["id"]
        dl.add(logging_cfg["file"]["url"], log_file)
    # 3) 库
    natives: List[Dict[str, Any]] = []
    for lib in vjson.get("libraries", []):
        if not rules_allow(lib.get("rules")):
            continue
        p = lib_path(root, lib)
        u = lib_url(lib)
        if p and u:
            dl.add(u, p)
        nat = (lib.get("natives") or {}).get("windows")
        if nat:
            cls = (lib.get("downloads") or {}).get("classifiers", {}).get(nat)
            if cls and cls.get("url"):
                np = root / "libraries" / cls["path"]
                dl.add(cls["url"], np)
                natives.append({"path": np, "exclude": lib.get("extract", {}).get("exclude") or ["META-INF/"]})

    total = len(dl.jobs)
    emit("download", done=0, total=total, phase="客户端与依赖库")
    say(f"需要下载 {total} 个文件（客户端 / 依赖库 / 日志配置）")
    res = dl.run()
    if res["failed"]:
        raise ValueError(f"{res['failed']} 个依赖文件下载失败，请检查网络后重试（可切换下载源）")

    # 4) natives 解压
    ndir = vdir / "natives"
    ndir.mkdir(parents=True, exist_ok=True)
    for n in natives:
        if not Path(n["path"]).exists():
            continue
        try:
            with zipfile.ZipFile(n["path"]) as z:
                for member in z.namelist():
                    if member.endswith("/"):
                        continue
                    if any(member.startswith(ex) for ex in n["exclude"]):
                        continue
                    z.extract(member, ndir)
        except Exception as e:  # noqa: BLE001
            say(f"解压 {Path(n['path']).name} 失败：{e}")

    # 5) assets
    asset_index = vjson.get("assetIndex") or {}
    if with_assets and asset_index.get("url"):
        try:
            install_assets(root, asset_index, source, threads, timeout, retry, progress, say)
        except Exception as e:  # noqa: BLE001
            say(f"资源文件下载未完成：{e}（游戏可能缺少贴图）")

    return {"id": version_id, "path": str(vdir), "seconds": round(time.time() - t0, 1),
            "files": res.get("done", 0)}


def install_assets(root: Path, asset_index: Dict[str, Any], source: str, threads: int,
                   timeout: int, retry: int,
                   progress: Optional[Callable[[Dict[str, Any]], None]],
                   say: Callable[[str], None]) -> None:
    aid = asset_index.get("id") or "legacy"
    idx_path = root / "assets" / "indexes" / f"{aid}.json"
    idx_path.parent.mkdir(parents=True, exist_ok=True)
    if not idx_path.exists() or idx_path.stat().st_size < 10:
        r = requests.get(asset_index["url"], headers=UA, timeout=timeout)
        r.raise_for_status()
        idx_path.write_bytes(r.content)
    data = json.loads(idx_path.read_text("utf-8"))
    objs = data.get("objects") or {}
    dl = Downloader(source, threads, timeout, retry, progress)
    for _name, o in objs.items():
        h = o.get("hash", "")
        if len(h) < 4:
            continue
        dest = root / "assets" / "objects" / h[:2] / h
        dl.add(f"https://resources.download.minecraft.net/{h[:2]}/{h}", dest)
    if dl.jobs:
        say(f"资源文件待下载 {len(dl.jobs)} 个（共 {len(objs)}）")
        res = dl.run()
        if res["failed"]:
            say(f"{res['failed']} 个资源文件失败（游戏仍可启动，但可能缺贴图）")
    say(f"资源文件就绪：{aid}")


def quick_assets_check(root: Path, flat: Dict[str, Any]) -> bool:
    aid = (flat.get("assetIndex") or {}).get("id")
    if not aid:
        return True
    idx = root / "assets" / "indexes" / f"{aid}.json"
    return idx.exists() and idx.stat().st_size > 10


def repair_for_launch(root: Path, flat: Dict[str, Any], source: str, threads: int,
                      progress=None, say=None) -> None:
    """启动前补全缺失的依赖库（无 jar 的版本 / 手工导入版本）。"""
    dl = Downloader(source, threads, 15, 2, progress)
    for lib in flat.get("libraries") or []:
        if not rules_allow(lib.get("rules")):
            continue
        p = lib_path(root, lib)
        u = lib_url(lib)
        if p and u:
            dl.add(u, p)
        # 旧格式 natives 分类 jar（1.18 以前 / 老 Forge）
        nat = (lib.get("natives") or {}).get("windows")
        if nat:
            cls = ((lib.get("downloads") or {}).get("classifiers") or {}).get(nat) or {}
            if cls.get("path") and cls.get("url"):
                dl.add(cls["url"], root / "libraries" / cls["path"])
            else:
                parts = str(lib.get("name", "")).split(":")
                if len(parts) >= 3:
                    g, a, v = parts[0], parts[1], parts[2]
                    base = root / "libraries" / g.replace(".", "/") / a / v
                    dl.add(f"https://libraries.minecraft.net/{g.replace('.', '/')}/{a}/{v}/{a}-{v}-{nat}.jar",
                           base / f"{a}-{v}-{nat}.jar")
    # 版本自身的 client jar（无 jar 的特殊版 / 只带 json 的版本 / 继承链上的父版本）
    jar_version = flat.get("jarVersion") or ""
    if jar_version:
        jdir = mcpath.version_dir(root, jar_version)
        jar = jdir / f"{jar_version}.jar"
        if not (jar.exists() and jar.stat().st_size > 1024):
            pj = jdir / f"{jar_version}.json"
            if pj.exists():
                try:
                    d = json.loads(pj.read_text("utf-8"))
                    cu = ((d.get("downloads") or {}).get("client") or {}).get("url")
                    if cu:
                        if say:
                            say(f"客户端 jar 缺失，自动下载 {jar_version}.jar …")
                        dl.add(cu, jar)
                except Exception:
                    pass
    if dl.jobs:
        if say:
            say(f"补全 {len(dl.jobs)} 个缺失文件…")
        r = dl.run()
        if say and r.get("failed"):
            say(f"警告：{r['failed']} 个文件下载失败（网络/镜像问题）")