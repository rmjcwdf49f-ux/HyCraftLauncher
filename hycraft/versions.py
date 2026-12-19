# -*- coding: utf-8 -*-
"""版本扫描：识别原版 / Forge / Fabric / Quilt / NeoForge / OptiFine / 无 Jar 版本。"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import mcpath

LOADER_RULES = [
    ("fabric-loader", "Fabric", r"fabric-loader-([0-9][\w.\-+]*)"),
    ("quilt-loader", "Quilt", r"quilt-loader-([0-9][\w.\-+]*)"),
    ("neoforge", "NeoForge", r"neoforge-([0-9][\w.\-+]*)"),
    ("forge", "Forge", r"forge-([0-9][\w.\-+]*)"),
    ("optifine", "OptiFine", r"OptiFine[_\-]?([0-9][\w.\-]*)"),
    ("liteloader", "LiteLoader", r"liteloader-([0-9][\w.\-]*)"),
]


def version_json_path(root: Path, vid: str) -> Path:
    return mcpath.version_dir(root, vid) / f"{vid}.json"


def version_jar_path(root: Path, vid: str) -> Path:
    return mcpath.version_dir(root, vid) / f"{vid}.jar"


def read_json(p: Path) -> Optional[Dict[str, Any]]:
    try:
        with open(p, "r", encoding="utf-8", errors="ignore") as f:
            return json.load(f)
    except Exception:
        return None


def _lib_version(libs: List[Dict[str, Any]], artifact: str) -> str:
    for l in libs:
        parts = str(l.get("name", "")).split(":")
        if len(parts) >= 3 and parts[1] == artifact:
            return parts[2]
    return ""


def detect_loader(vid: str, data: Dict[str, Any]) -> Dict[str, str]:
    libs = data.get("libraries") or []
    names = " ".join(str(l.get("name", "")) for l in libs)
    main = str(data.get("mainClass", ""))
    blob = f"{vid} {names} {main}".lower()
    for key, label, pat in LOADER_RULES:
        if key in blob:
            ver = ""
            art = {"fabric-loader": "fabric-loader", "quilt-loader": "quilt-loader",
                   "neoforge": "neoforge", "forge": "forge"}.get(key, "")
            if art:
                ver = _lib_version(libs, art)
            if not ver and label == "OptiFine":
                m = re.search(r"OptiFine[_\-]?([0-9][\w.\-]*)", vid, re.IGNORECASE)
                ver = m.group(1) if m else _lib_version(libs, "OptiFine")
            if not ver:
                m = re.search(pat, vid, re.IGNORECASE)
                ver = m.group(1) if m else ""
            return {"loader": label, "loaderVersion": ver}
    if data.get("inheritsFrom"):
        return {"loader": "继承", "loaderVersion": ""}
    return {"loader": "Vanilla", "loaderVersion": ""}


def java_major_for_mc(mc_ver: str) -> int:
    """根据 MC 版本号估算所需 Java 主版本（1.16 及以前=8，1.17~1.20.4=17，1.20.5+/1.21=21，26+ =25）。"""
    v = str(mc_ver or "").strip()
    m = re.match(r"^1\.(\d+)(?:\.(\d+))?", v)
    if m:
        n = int(m.group(1))
        minor = int(m.group(2) or 0)
        if n <= 16:
            return 8
        if n <= 19:
            return 17
        if n == 20:
            return 21 if minor >= 5 else 17
        return 21
    m = re.match(r"^(\d+)\.", v)
    if m:
        n = int(m.group(1))
        if n >= 26:
            return 25
        if n >= 21:
            return 21
    return 0


def resolve_mc_version(root: Path, vid: str) -> str:
    """沿 inheritsFrom 找到真正的原版版本号。"""
    cur, seen = vid, set()
    while cur and cur not in seen:
        seen.add(cur)
        d = read_json(version_json_path(root, cur))
        if not d:
            break
        parent = d.get("inheritsFrom")
        if not parent:
            m = re.match(r"^(\d+(?:\.\d+){1,2})", cur)
            return m.group(1) if m else cur
        cur = parent
    m = re.match(r"^(\d+(?:\.\d+){1,2})", vid)
    return m.group(1) if m else vid


def flatten(root: Path, vid: str, _seen=None) -> Dict[str, Any]:
    """把 inheritsFrom 链压平成一份可用于启动的版本描述。"""
    _seen = _seen or set()
    if vid in _seen:
        return {}
    _seen.add(vid)
    p = version_json_path(root, vid)
    data = read_json(p) or {}
    parent = data.get("inheritsFrom")
    base: Dict[str, Any] = {}
    if parent:
        base = flatten(root, parent, _seen)

    out: Dict[str, Any] = dict(base)
    out["id"] = data.get("id", vid)
    out["versionId"] = vid
    for key in ("mainClass", "assets", "assetIndex", "type", "releaseTime", "time",
                "javaVersion", "logging", "minimumLauncherVersion", "complianceLevel",
                "downloads", "_hycraftDecompiled", "_hycraftMcVersion", "_hycraftAssetIndex"):
        if key in data:
            out[key] = data[key]
    # 兼容 1.6 以前的 minecraftArguments
    if "minecraftArguments" in data:
        out["minecraftArguments"] = data["minecraftArguments"]
    elif "arguments" in data and not base.get("arguments"):
        out["arguments"] = data["arguments"]
    else:
        args = {}
        b_args = base.get("arguments") or {}
        c_args = data.get("arguments") or {}
        for k in ("game", "jvm"):
            merged = list(b_args.get(k) or []) + list(c_args.get(k) or [])
            if merged:
                args[k] = merged
        if args:
            out["arguments"] = args
        if "minecraftArguments" in base and "minecraftArguments" not in data:
            out["minecraftArguments"] = base["minecraftArguments"]

    # libraries：父在前、子覆盖
    libs: List[Dict[str, Any]] = list(base.get("libraries") or [])
    for lib in (data.get("libraries") or []):
        name = lib.get("name")
        replaced = False
        for i, old in enumerate(libs):
            if name and old.get("name") == name:
                libs[i] = lib
                replaced = True
                break
        if not replaced:
            libs.append(lib)
    out["libraries"] = libs

    # jar 来源：本版本有独立 jar 则用本版本的
    if version_jar_path(root, vid).exists():
        out["jarVersion"] = vid
        out["jarPath"] = str(version_jar_path(root, vid))
    else:
        # 父版本的 jar 优先（继承型版本，如 Fabric/Forge/无 jar 特殊版）
        out.setdefault("jarPath", None)
        if not out.get("jarPath"):
            pj = out.get("jarVersion") or parent
            if pj and version_jar_path(root, pj).exists():
                out["jarVersion"] = pj
                out["jarPath"] = str(version_jar_path(root, pj))
        if not out.get("jarPath"):
            # 谁都没有 jar：记下「应该去补哪个版本的 jar」
            out["jarVersion"] = (out.get("jarVersion") or parent or vid)
    out["inheritsFrom"] = parent or ""
    return out


JUNK_JSON = {
    "launcher_profiles.json", "launcher_settings.json", "launcher_accounts.json",
    "launcher_msa_credentials.bin", "options.json", "usercache.json", "realms_persistence.json",
}
SKIP_DIRS = {"natives", "logs", "crash-reports", "__macosx", ".git", "screenshots"}


def _is_version_json(d: Any) -> bool:
    if not isinstance(d, dict):
        return False
    keys = ("mainClass", "inheritsFrom", "minecraftArguments", "libraries", "downloads",
            "assetIndex", "arguments", "javaVersion")
    return any(k in d for k in keys)


def _sanitize_id(vid: str) -> str:
    vid = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", str(vid or "")).strip().strip(".")
    return vid or "imported"


def _pick_version_json(folder: Path):
    """在文件夹顶层找出版本 json。优先 <文件夹名>.json，其次体积最大的合法版本 json。"""
    cands = []
    try:
        files = list(folder.glob("*.json"))
    except Exception:
        return None, None
    for f in files:
        if f.name.lower() in JUNK_JSON or not f.is_file():
            continue
        try:
            if f.stat().st_size > 12 * 1024 * 1024:
                continue
        except Exception:
            continue
        d = read_json(f)
        if _is_version_json(d):
            cands.append((f, d))
    if not cands:
        return None, None
    for f, d in cands:
        if f.stem == folder.name:
            return f, d
    cands.sort(key=lambda x: x[0].stat().st_size, reverse=True)
    return cands[0]


def _version_json_from_jar(jar: Path) -> Optional[Dict[str, Any]]:
    """从 jar 里找 version.json（部分特殊版 / 整合包会把版本描述塞进 jar）。"""
    try:
        with zipfile.ZipFile(jar) as z:
            names = z.namelist()
            pref = [n for n in names if n.lower() == "version.json"]
            pref += [n for n in names if n.lower().endswith("/version.json")]
            pref += [n for n in names if n.lower().endswith("version.json") and n not in pref]
            for n in pref:
                try:
                    d = json.loads(z.read(n).decode("utf-8", "ignore"))
                    if _is_version_json(d):
                        return d
                except Exception:
                    continue
    except Exception:
        pass
    return None


def _jar_info(jar: Path):
    """返回 (是否是客户端 jar, manifest Main-Class)。"""
    is_client, main_cls = False, ""
    try:
        with zipfile.ZipFile(jar) as z:
            names = set(z.namelist())
            if "net/minecraft/client/main/Main.class" in names or "net/minecraft/client/Minecraft.class" in names:
                is_client = True
            for mf in ("META-INF/MANIFEST.MF", "meta-inf/manifest.mf"):
                if mf in names:
                    try:
                        txt = z.read(mf).decode("utf-8", "ignore")
                        m = re.search(r"(?im)^\s*Main-Class\s*:\s*(\S+)", txt)
                        if m:
                            main_cls = m.group(1).strip()
                    except Exception:
                        pass
                    break
    except Exception:
        pass
    return is_client, main_cls


def _guess_version_from_jar(jar: Path) -> str:
    d = _version_json_from_jar(jar)
    return str((d or {}).get("id") or "")


def _jar_files(folder: Path) -> List[Path]:
    out = [x for x in folder.glob("*.jar") if x.is_file() and not x.name.endswith(".part")]
    out.sort(key=lambda x: x.stat().st_size, reverse=True)
    return out


def _safe_extract_zip(zip_path: Path, dst: Path) -> None:
    dst = dst.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename
            if not name or name.endswith("/"):
                continue
            if info.file_size > 4 * 1024 ** 3:
                continue
            target = (dst / name).resolve()
            if not str(target).startswith(str(dst)):
                continue  # 防 zip 目录穿越
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


DECOMP_MAIN_CANDIDATES = [
    "net.minecraft.client.main.Main",
    "net.minecraft.client.Minecraft",
    "com.mojang.minecraft.Minecraft",
]


def _run_script_info(folder: Path) -> Dict[str, str]:
    """从 runclient.bat / .sh 等启动脚本里提取 --version 与 --assetIndex。"""
    out = {"version": "", "assetIndex": ""}
    for name in ("runclient.bat", "runclient.cmd", "runclient.sh", "runclient", "runserver.bat"):
        try:
            p = folder / name
            if not p.is_file() or p.stat().st_size > 2 * 1024 * 1024:
                continue
            txt = p.read_text("utf-8", errors="ignore")
            if not out["version"]:
                m = re.search(r"--version(?:=|\s+)[\"']?([0-9][\w.\-+]*)", txt)
                if not m:
                    m = re.search(r"--version(?:=|\s+)[\"']?([A-Za-z0-9][\w.\-+]*)", txt)
                if m:
                    out["version"] = m.group(1)
            if not out["assetIndex"]:
                m = re.search(r"--assetIndex(?:=|\s+)[\"']?([\w.\-+]+)", txt)
                if m:
                    out["assetIndex"] = m.group(1)
            if out["version"] or out["assetIndex"]:
                break
        except Exception:
            continue
    return out


def _has_libraries_classes(libdir: Path) -> bool:
    """libraries 是否是反编译/解包的类目录（而不是普通版本自带的依赖 library 目录）。"""
    try:
        if not libdir.is_dir():
            return False
        for rel in ("net/minecraft", "com/mojang", "minecraft"):
            if (libdir / rel).is_dir():
                return True
        for mc in DECOMP_MAIN_CANDIDATES:
            r = libdir / mc.replace(".", os.sep)
            if r.with_suffix(".class").exists() or r.with_suffix(".java").exists():
                return True
    except Exception:
        pass
    return False


def _version_from_tree(folder: Path) -> str:
    """从版本标记文件 / 启动脚本 / 资源索引里读取 MC 版本号（MCP 反编译工作区常用 version、mcversion.txt）。"""
    for rel in ("version", "VERSION", "mcversion.txt", ".minecraft/version"):
        try:
            p = folder / rel
            if p.is_file():
                lines = p.read_text("utf-8", errors="ignore").strip().splitlines()
                if lines:
                    line = lines[0].strip()
                    m = re.search(r"\d+\.\d+(?:\.\d+)?(?:[-+][\w.\-]+)?", line)
                    if m:
                        return m.group(0)
                    if 0 < len(line) <= 32:
                        return line
        except Exception:
            continue
    sinfo = _run_script_info(folder)
    if sinfo.get("version") and re.search(r"\d", sinfo["version"]):
        return sinfo["version"]
    for idx_dir in (folder / "assets" / "indexes", folder / "resources" / "indexes"):
        try:
            if idx_dir.is_dir():
                idxs = [x for x in idx_dir.glob("*.json") if re.match(r"^\d+\.\d+", x.stem)]
                if idxs:
                    idxs.sort(key=lambda x: x.stat().st_mtime, reverse=True)
                    return idxs[0].stem
        except Exception:
            continue
    return ""


def _detect_main_class_in_tree(base: Path, scan_jars: bool = True) -> str:
    """在目录或 jars 中寻找常见 Minecraft 主类（参考启动器的候选顺序）。"""
    if not base.is_dir():
        return ""
    for mc in DECOMP_MAIN_CANDIDATES:
        rel = mc.replace(".", os.sep)
        for suf in (".class", ".java"):
            try:
                if (base / (rel + suf)).is_file():
                    return mc
            except Exception:
                pass
    if not scan_jars:
        return ""
    try:
        jars = []
        for dp, dirs, files in os.walk(base):
            depth = dp[len(str(base)):].count(os.sep)
            if depth >= 7:
                dirs[:] = []
            dirs[:] = [d for d in dirs if d.lower() not in ("assets", "saves", "logs", "screenshots")]
            for fn in files:
                if fn.lower().endswith(".jar"):
                    jars.append(os.path.join(dp, fn))
                    if len(jars) >= 400:
                        break
            if len(jars) >= 400:
                break
        for mc in DECOMP_MAIN_CANDIDATES:
            entry = mc.replace(".", "/") + ".class"
            for jp in jars:
                try:
                    with zipfile.ZipFile(jp) as z:
                        if entry in z.namelist():
                            return mc
                except Exception:
                    continue
    except Exception:
        pass
    return ""


def _decompiled_info(folder: Path) -> Dict[str, Any]:
    """识别反编译版 / 解包版 / MCP 工作区：没有版本 json 和客户端 jar，但有 libraries、类文件或游戏目录。"""
    info: Dict[str, Any] = {"decompiled": False, "markers": [], "mainClass": "",
                            "classDirs": [], "libraryDir": False}
    if not folder.is_dir():
        return info
    try:
        entries = list(folder.iterdir())
    except Exception:
        return info

    # 0) 反编译工作区（参考启动器）：顶层有 libraries 目录且其中是解包的游戏类 -> 直接作为 classpath
    libdir = folder / "libraries"
    if _has_libraries_classes(libdir):
        info["libraryDir"] = True
        info["decompiled"] = True
        info["markers"].append("libraries")

    for rel in ("net/minecraft", "com/mojang", "assets/minecraft", "data/minecraft",
                "assets/indexes", "META-INF/MANIFEST.MF", "bin/net/minecraft",
                "classes/net/minecraft", "build/classes/java/main/net/minecraft",
                "resources/minecraft", "src/main/java/net/minecraft",
                "src/net/minecraft", "src/minecraft/net/minecraft", "resources/assets/minecraft"):
        try:
            if (folder / rel).exists():
                info["markers"].append(rel)
                info["decompiled"] = True
        except Exception:
            pass

    candidates: List[Path] = []
    if info["libraryDir"]:
        candidates.append(libdir)
    candidates += [folder, folder / "classes", folder / "bin",
                   folder / "build" / "classes" / "java" / "main",
                   folder / "build" / "classes" / "java" / "client"]
    skip_sub = SKIP_DIRS | {"assets", "data", "libraries", "resources", "saves", "mods",
                            "resourcepacks", "config", "shaderpacks"}
    try:
        for sub in entries:
            if sub.is_dir() and sub.name.lower() not in skip_sub:
                candidates.append(sub)
    except Exception:
        pass
    seen_dirs = set()
    for cd in candidates:
        try:
            if not cd.is_dir():
                continue
            key = str(cd).lower()
            if key in seen_dirs:
                continue
            seen_dirs.add(key)
            has_main = False
            for mc in DECOMP_MAIN_CANDIDATES:
                rel = cd / mc.replace(".", os.sep)
                if rel.with_suffix(".class").exists() or rel.with_suffix(".java").exists():
                    has_main = True
                    break
            has_pkg = ((cd / "net" / "minecraft").is_dir() or (cd / "com" / "mojang").is_dir())
            if has_main or has_pkg:
                info["decompiled"] = True
                if not info["mainClass"]:
                    info["mainClass"] = _detect_main_class_in_tree(cd, scan_jars=False) or "net.minecraft.client.main.Main"
                s_cd = str(cd)
                if s_cd not in info["classDirs"]:
                    info["classDirs"].append(s_cd)
        except Exception:
            continue

    if info["libraryDir"]:
        if not info["mainClass"]:
            info["mainClass"] = _detect_main_class_in_tree(libdir, scan_jars=True) or "net.minecraft.client.main.Main"
        if str(libdir) not in info["classDirs"]:
            info["classDirs"].insert(0, str(libdir))
        if "libraries" not in info["markers"]:
            info["markers"].append("libraries")

    if not info["markers"] and info["classDirs"]:
        info["markers"].append("net/minecraft")
    if not info["decompiled"]:
        # 深处散落的 .class / .java 源码文件也算反编译/源码版
        cnt = 0
        try:
            for dp, dirs, files in os.walk(folder):
                depth = dp[len(str(folder)):].count(os.sep)
                if depth >= 2:
                    dirs[:] = []
                dirs[:] = [d for d in dirs if d.lower() not in ("assets", "libraries", "saves", "logs")]
                for fn in files:
                    if fn.lower().endswith((".class", ".java")):
                        cnt += 1
                        if cnt >= 3:
                            break
                if cnt >= 3:
                    break
        except Exception:
            pass
        if cnt >= 3:
            info["decompiled"] = True
            info["markers"].append("class/java sources")
    return info


def _is_decompiled_project(p: Path) -> bool:
    """判断选中的是不是一个反编译/解包工程根目录（而不是 .minecraft 容器或单个版本）。"""
    if not p.is_dir():
        return False
    try:
        libdir = p / "libraries"
        if _has_libraries_classes(libdir):
            return True
        for rel in ("net/minecraft", "com/mojang", "classes/net/minecraft", "bin/net/minecraft",
                    "src/main/java/net/minecraft", "src/net/minecraft", "src/minecraft/net/minecraft"):
            if (p / rel).is_dir():
                return True
        if (p / "assets" / "minecraft").is_dir() and (p / "data" / "minecraft").is_dir():
            return True
        if (p / "resources" / "minecraft").is_dir() or (p / "resources" / "assets" / "minecraft").is_dir():
            return True
    except Exception:
        pass
    return False


def _is_real_version_dir(vd: Path, vid: str = "") -> bool:
    """判断 versions/<id> 是否是真正的版本目录（含版本 json、jar 或可识别反编译版本）。"""
    try:
        if not vd.is_dir():
            return False
        if vid and (vd / f"{vid}.json").is_file():
            return True
        for x in vd.glob("*.json"):
            if x.name.lower() not in JUNK_JSON:
                return True
        for x in vd.glob("*.jar"):
            try:
                if x.stat().st_size > 1024:
                    return True
            except Exception:
                pass
        if _decompiled_info(vd).get("decompiled"):
            return True
    except Exception:
        pass
    return False


def cleanup_empty_launcher_shell(root: Path, name: str = "") -> None:
    """只清理旧版在反编译工作区误建的空壳目录：versions/<name>（无任何文件，仅空 mods/resourcepacks/shaderpacks）。"""
    try:
        root = Path(root)
        vdir = root / "versions"
        target = vdir / (name or root.name)
        if not vdir.is_dir() or not target.is_dir():
            return
        # 仅在 root 本身确实是反编译/解包工作区时清理
        if not (_is_decompiled_project(root) or _decompiled_info(root).get("libraryDir")):
            return
        allowed = {"mods", "resourcepacks", "shaderpacks"}
        for dp, dirs, files in os.walk(target):
            if files:
                return
            for d in dirs:
                if d.lower() not in allowed:
                    return
        import shutil
        shutil.rmtree(target, ignore_errors=True)
        try:
            if vdir.is_dir() and not any(vdir.iterdir()):
                vdir.rmdir()
        except Exception:
            pass
    except Exception:
        pass


def is_standalone_workspace(root: Path, vid: str = "") -> bool:
    """root 本身是否独立反编译/解包工作区；真实 versions/<vid> 优先按普通版本处理。"""
    try:
        root = Path(root)
        if not root.is_dir() or root.name.lower() == "versions":
            return False
        if vid:
            vd = root / "versions" / vid
            if vd.is_dir():
                if _is_real_version_dir(vd, vid):
                    return False
                # 无 json/jar 且不是反编译版本目录：若只是空壳则清理；清理不掉则保守当作普通容器
                cleanup_empty_launcher_shell(root, vid)
                if vd.exists():
                    return False
        if _is_decompiled_project(root):
            return True
        info = _decompiled_info(root)
        if info.get("decompiled") or info.get("libraryDir"):
            return True
        if root.name.lower() != ".minecraft" and (root / "libraries").is_dir():
            return True
    except Exception:
        return False
    return False


def _find_nested_version_json(folder: Path, max_depth: int = 2):
    """在反编译/解包目录里找嵌套的版本 json（例如 META-INF/version.json、<子目录>/<子目录>.json）。"""
    skip = {"assets", "libraries", "saves", "logs", "mods", "resourcepacks", "screenshots",
            "natives", "crash-reports", "__pycache__", ".git", "config", "data"}
    queue = [(folder, 0)]
    while queue:
        cur, depth = queue.pop(0)
        try:
            entries = list(cur.iterdir())
        except Exception:
            continue
        for e in entries:
            try:
                if e.is_file() and e.suffix.lower() == ".json" and e.name.lower() not in JUNK_JSON:
                    if e.stat().st_size <= 8 * 1024 * 1024:
                        d = read_json(e)
                        if _is_version_json(d):
                            return e, d
                elif e.is_dir() and depth < max_depth and e.name.lower() not in skip:
                    queue.append((e, depth + 1))
            except Exception:
                continue
    return None, None


def _infer_base_version(folder: Path, root: Path) -> str:
    """为没有 json 的反编译版推断 MC 版本号（version 文件 -> 目录名 -> 资源索引）。"""
    existing: List[str] = []
    try:
        vdir = root / "versions"
        if vdir.is_dir():
            for c in vdir.iterdir():
                try:
                    if c.is_dir() and (c / f"{c.name}.json").exists():
                        existing.append(c.name)
                except Exception:
                    continue
    except Exception:
        existing = []

    def match_existing(guess: str) -> Optional[str]:
        if not guess:
            return None
        # 优先精确匹配已安装版本；否则保留推断出的纯版本号（不要把 1.20.1 替换成 1.20.1-Forge_xxx）
        if guess in existing:
            return guess
        return guess

    # 1) 反编译工作区自带的版本标记文件 / assets/indexes
    marker = _version_from_tree(folder)
    if marker:
        m = re.search(r"\d+\.\d+(?:\.\d+)?", marker)
        if m:
            return match_existing(m.group(0)) or marker

    name = folder.name
    # 2) 目录名里直接包含某个已安装版本号（取最长匹配，避免 1.2 命中 1.21）
    for vid in sorted(existing, key=len, reverse=True):
        if len(vid) >= 3 and vid.lower() in name.lower():
            return vid
    # 3) 目录名里的版本号
    m = re.search(r"(?<![\d.])(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?|2\d\.\d{1,2}(?:\.\d{1,2})?)(?![\d.])", name)
    if m:
        return match_existing(m.group(1)) or m.group(1)
    return ""


def decompiled_project_entry(folder: Path, vid: str = "") -> Dict[str, Any]:
    """为任意位置的反编译/解包目录生成一个虚拟版本条目（不写 json、不复制文件）。"""
    folder = Path(folder).resolve()
    try:
        cleanup_empty_launcher_shell(folder, _sanitize_id(vid) if vid else folder.name)
    except Exception:
        pass
    try:
        info = _decompiled_info(folder)
    except Exception:
        info = {}
    name = _sanitize_id(vid or folder.name)
    mc_ver = ""
    try:
        mc_ver = _infer_base_version(folder, folder) or ""
    except Exception:
        mc_ver = ""
    if not mc_ver:
        try:
            mc_ver = _version_from_tree(folder) or ""
        except Exception:
            mc_ver = ""
    m = re.match(r"^(\d+\.\d+(?:\.\d+)?)", str(mc_ver))
    mc_disp = m.group(1) if m else (str(mc_ver) or "1.20.1")
    try:
        jmajor = java_major_for_mc(mc_disp) or 21
    except Exception:
        jmajor = 21
    has_jar = False
    try:
        for f in folder.iterdir():
            if f.is_file() and f.suffix.lower() == ".jar" and f.name.lower() != "authlib-injector.jar":
                has_jar = True
                break
    except Exception:
        pass
    try:
        size_mb = round(sum(f.stat().st_size for f in folder.iterdir() if f.is_file()) / 1048576, 1)
    except Exception:
        size_mb = 0
    mods_n = len(list((folder / "mods").glob("*.jar"))) if (folder / "mods").is_dir() else 0
    return {
        "id": name,
        "name": name,
        "loader": "反编译",
        "loaderVersion": "",
        "mcVersion": mc_disp,
        "hasJar": False,
        "hasJson": False,
        "needsJar": False,
        "jarPath": "",
        "dir": str(folder),
        "root": str(folder),
        "key": f"decompiled::{folder}",
        "javaMajor": jmajor,
        "type": "custom",
        "releaseTime": "",
        "icon": "grass",
        "sizeMB": size_mb,
        "mods": mods_n,
        "mainClass": info.get("mainClass") or "net.minecraft.client.main.Main",
        "decompiled": True,
        "standalone": True,
        "noJson": True,
    }


def _looks_like_version_dir(d: Path) -> bool:
    if not d.is_dir():
        return False
    try:
        jp, _ = _pick_version_json(d)
        if jp is not None:
            return True
        if _jar_files(d):
            return True
    except Exception:
        pass
    try:
        return bool(_decompiled_info(d).get("decompiled"))
    except Exception:
        return False


def scan_versions(root: Path) -> List[Dict[str, Any]]:
    """扫描 versions 目录，返回可直接展示的版本列表。"""
    vdir = root / "versions"
    if not vdir.is_dir():
        return []
    result: List[Dict[str, Any]] = []
    for child in sorted(vdir.iterdir(), key=lambda x: x.name.lower()):
        if not child.is_dir():
            continue
        vid = child.name
        jp = child / f"{vid}.json"
        data = read_json(jp) if jp.exists() else None
        jarp = child / f"{vid}.jar"
        has_json = data is not None
        has_jar = jarp.exists() and jarp.stat().st_size > 1024
        info = {"loader": "未知", "loaderVersion": ""}
        if data:
            info = detect_loader(vid, data)
        is_decomp = bool((data or {}).get("_hycraftDecompiled"))
        if not is_decomp and data and not data.get("downloads") and not (data.get("libraries") or []):
            try:
                if _decompiled_info(child).get("decompiled"):
                    is_decomp = True
            except Exception:
                pass
        # 无 <id>.json 但目录里有版本 json（手工放进来的文件夹）
        if not has_json:
            alt = [x for x in child.glob("*.json")
                   if x.name.lower() not in JUNK_JSON and _is_version_json(read_json(x))]
            if alt:
                data = read_json(alt[0])
                if data:
                    has_json = True
                    info = detect_loader(vid, data)
        if not has_json and not has_jar:
            # 无 json 无 jar 的反编译 / 解包工作区：不生成任何 json，直接作为反编译版条目显示
            try:
                dec_info = _decompiled_info(child)
            except Exception:
                dec_info = {}
            if not dec_info.get("decompiled"):
                continue
            mc_ver = ""
            try:
                mc_ver = _version_from_tree(child) or _infer_base_version(child, root) or ""
            except Exception:
                mc_ver = ""
            m_ver = re.match(r"^(\d+\.\d+(?:\.\d+)?)", str(mc_ver))
            mc_disp = m_ver.group(1) if m_ver else (str(mc_ver) or "1.20.1")
            try:
                jmajor = java_major_for_mc(mc_disp) or 21
            except Exception:
                jmajor = 21
            result.append({
                "id": vid,
                "name": vid,
                "loader": "反编译",
                "loaderVersion": "",
                "mcVersion": mc_disp,
                "hasJar": False,
                "hasJson": False,
                "needsJar": False,
                "jarPath": "",
                "dir": str(child),
                "javaMajor": jmajor,
                "type": "custom",
                "releaseTime": "",
                "icon": "grass",
                "sizeMB": round(sum(f.stat().st_size for f in child.iterdir() if f.is_file()) / 1048576, 1),
                "mods": len(list((child / "mods").glob("*.jar"))) if (child / "mods").is_dir() else 0,
                "mainClass": dec_info.get("mainClass") or "net.minecraft.client.main.Main",
                "decompiled": True,
                "standalone": True,
                "noJson": True,
            })
            continue
        flat = {}
        try:
            flat = flatten(root, vid) if has_json else {}
        except Exception:
            flat = {}
        if is_decomp:
            info = {"loader": "反编译", "loaderVersion": ""}
            mc_ver = str((data or {}).get("_hycraftMcVersion") or "")
            if not mc_ver:
                mc_ver = _version_from_tree(child)
            if not mc_ver or mc_ver == vid:
                mc_ver = resolve_mc_version(root, vid)
        else:
            mc_ver = resolve_mc_version(root, vid)
        java_major = 0
        jv = flat.get("javaVersion") or {}
        if isinstance(jv, dict):
            try:
                java_major = int(jv.get("majorVersion") or 0)
            except Exception:
                java_major = 0
        if not java_major:
            java_major = java_major_for_mc(mc_ver) or 21

        icon = "grass"
        loader = info["loader"]
        icon = {"Fabric": "fabric", "Forge": "anvil", "NeoForge": "anvil", "Quilt": "fabric",
                "OptiFine": "optifine", "LiteLoader": "anvil"}.get(loader, "grass")
        result.append({
            "id": vid,
            "name": vid,
            "loader": loader,
            "loaderVersion": info["loaderVersion"],
            "mcVersion": mc_ver,
            "hasJar": has_jar,
            "hasJson": has_json,
            "needsJar": (not has_jar) and not flat.get("jarPath") and not is_decomp,
            "jarPath": str(jarp) if has_jar else "",
            "dir": str(child),
            "javaMajor": java_major,
            "type": (data or {}).get("type", "custom"),
            "releaseTime": (data or {}).get("releaseTime", ""),
            "icon": icon,
            "sizeMB": round(sum(f.stat().st_size for f in child.iterdir() if f.is_file()) / 1048576, 1),
            "mods": len(list((child / "mods").glob("*.jar"))) if (child / "mods").is_dir() else 0,
            "mainClass": flat.get("mainClass", ""),
        })
    result.sort(key=lambda v: (v["releaseTime"] or "", v["id"]), reverse=True)
    return result


def import_mc_folder(src: str) -> Dict[str, Any]:
    """导入一个 .minecraft 文件夹：仅登记路径（不复制，避免几十 G 的拷贝）。"""
    p = Path(src)
    if not p.is_dir():
        raise ValueError("目录不存在")
    root = p
    # 用户可能选到了包含 .minecraft 的上级目录
    if not (p / "versions").is_dir() and not (p / "libraries").is_dir() and (p / ".minecraft" / "versions").is_dir():
        root = p / ".minecraft"
        p = root
    if not (p / "versions").is_dir() and p.name.lower() != "versions" and _is_decompiled_project(p):
        raise ValueError("这是反编译版/反编译工作区目录，请点「导入版本文件夹」按钮导入")
    if not (p / "versions").is_dir() and not (p / "libraries").is_dir():
        # 用户可能选到了 versions 目录本身，或选到了里面某个版本文件夹
        if p.name.lower() == "versions" and any(_looks_like_version_dir(x) for x in p.iterdir() if x.is_dir()):
            root = p.parent
        elif any(_looks_like_version_dir(x) for x in p.iterdir() if x.is_dir()) and (
                p / "options.txt").exists():
            root = p
        elif _pick_version_json(p)[0] is not None:
            raise ValueError("这看起来是单个版本文件夹，请用「导入版本文件夹」")
        else:
            raise ValueError("这里不像 .minecraft 目录（缺少 versions / libraries 子目录）")
    return {"path": str(root.resolve()), "versions": len(scan_versions(root))}


def _import_one_version(src_dir: Path, root: Path) -> Dict[str, Any]:
    """把一个版本文件夹导入到 root/versions/<id>/，返回结果描述。"""
    src_dir = src_dir.resolve()
    pre_info = _decompiled_info(src_dir)
    force_decomp_libdir = bool(pre_info.get("libraryDir"))
    if force_decomp_libdir:
        # 反编译/解包工作区：忽略旧 json 和顶层杂 jar，统一重新生成带标记的版本 json
        jp, data = None, None
        jars = []
    else:
        jp, data = _pick_version_json(src_dir)
        jars = _jar_files(src_dir)
    from_jar = False
    from_decompiled = False
    decomp_libdir = False
    if data is None:
        # 1) 只有 jar：从 jar 里找 version.json，或合成一份最简 json（特殊版/独立可运行 jar）
        for j in ([] if force_decomp_libdir else jars):
            d = _version_json_from_jar(j)
            if _is_version_json(d):
                data = d
                from_jar = True
                break
        if data is None and jars:
            is_client, main_cls = _jar_info(jars[0])
            if is_client or main_cls:
                data = {
                    "id": jars[0].stem,
                    "type": "custom",
                    "mainClass": main_cls or "net.minecraft.client.main.Main",
                    "libraries": [],
                    "arguments": {"game": [], "jvm": []},
                    "downloads": {},
                }
                from_jar = True
        if data is None:
            try:
                has_any = any(src_dir.iterdir())
            except Exception:
                has_any = False
            if not has_any:
                raise ValueError("文件夹是空的")
            # 2) 反编译版 / 解包版 / 特殊版：没有 json 也没有 jar，只有游戏文件夹/类文件/源码
            ninfo = _decompiled_info(src_dir)
            if force_decomp_libdir:
                njp, ndata = None, None
            else:
                njp, ndata = _find_nested_version_json(src_dir)
            if isinstance(ndata, dict) and _is_version_json(ndata):
                data = ndata
                jp = njp
            else:
                base = _infer_base_version(src_dir, root)
                vid_guess = _sanitize_id(src_dir.name)
                ninfo = ninfo or _decompiled_info(src_dir)
                decomp_libdir = bool(ninfo.get("libraryDir"))
                data = {
                    "id": vid_guess,
                    "type": "custom",
                    "mainClass": ninfo.get("mainClass") or "net.minecraft.client.main.Main",
                    "libraries": [],
                    "arguments": {"game": [], "jvm": []},
                    "_hycraftDecompiled": True,
                }
                if base:
                    m_mc = re.match(r"^(\d+\.\d+(?:\.\d+)?)", base)
                    data["_hycraftMcVersion"] = m_mc.group(1) if m_mc else base
                sinfo = _run_script_info(src_dir)
                if sinfo.get("assetIndex"):
                    data["_hycraftAssetIndex"] = sinfo["assetIndex"]
                base_exists = bool(base and version_json_path(root, base).exists()
                                   and _sanitize_id(base) != vid_guess)
                # 有 libraries 的反编译工作区按参考启动器方式独立启动；
                # 只有类/源码目录且原版存在时继承原版（补全依赖库）。
                if base_exists and not decomp_libdir:
                    data["inheritsFrom"] = base
                from_decompiled = True

    raw_id = str(data.get("id") or (jp.stem if jp is not None else src_dir.name) or src_dir.name)
    vid = _sanitize_id(raw_id)
    dest = mcpath.version_dir(root, vid)

    same = False
    try:
        same = dest.resolve() == src_dir
    except Exception:
        same = False

    if not same:
        dest.mkdir(parents=True, exist_ok=True)
        for child in src_dir.iterdir():
            try:
                low = child.name.lower()
                if child.is_dir():
                    if low in SKIP_DIRS:
                        continue
                    shutil.copytree(child, dest / child.name, dirs_exist_ok=True)
                else:
                    if low in JUNK_JSON or low.endswith(".part"):
                        continue
                    shutil.copy2(child, dest / child.name)
            except Exception:
                continue

    # 保证 dest/<vid>.json 存在且内容正确
    dest_json = dest / f"{vid}.json"
    src_is_dest_json = False
    if jp is not None:
        try:
            src_is_dest_json = jp.resolve() == dest_json.resolve()
        except Exception:
            src_is_dest_json = False
    if not src_is_dest_json and (from_jar or jp is None or jp.name != f"{vid}.json" or not dest_json.exists()):
        if not dest_json.exists() or from_jar or jp is None:
            try:
                out_data = dict(data)
                out_data["id"] = vid
                dest_json.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), "utf-8")
            except Exception:
                pass

    # 保证 dest/<vid>.jar：源目录里若有 jar 但名字不叫 <vid>.jar，复制/改名一份（反编译版不造假 jar）
    dest_jar = dest / f"{vid}.jar"
    if not from_decompiled and not (dest_jar.exists() and dest_jar.stat().st_size > 1024):
        cands = [j for j in _jar_files(dest) if j.name != f"{vid}.jar"]
        if cands:
            try:
                shutil.copy2(cands[0], dest_jar)
            except Exception:
                pass

    has_jar = dest_jar.exists() and dest_jar.stat().st_size > 1024
    note = ""
    if from_decompiled:
        parent = data.get("inheritsFrom") or ""
        base_hint = str(data.get("_hycraftMcVersion") or "")
        base_txt = f"（MC {base_hint}）" if base_hint else ""
        if decomp_libdir:
            note = "反编译版：已生成版本 json，启动时以 libraries/类目录作为 classpath 直接启动" + base_txt
        elif parent and version_json_path(root, parent).exists():
            note = f"反编译/解包版：已生成版本 json，启动时继承原版 {parent}，版本目录已加入 classpath"
        elif ninfo.get("classDirs"):
            note = "反编译/解包版：已生成版本 json，启动时以反编译类目录作为 classpath 直接启动" + base_txt
        elif base_hint:
            note = f"反编译/解包版：已导入，但目录里没有可运行的类文件/libraries（识别到 MC {base_hint}）"
        else:
            note = "反编译/解包版：已生成最简版本 json，未识别到 MC 版本号，可能无法直接启动"
    elif not has_jar:
        parent = data.get("inheritsFrom") or ""
        if parent:
            note = f"无 jar，启动时从父版本 {parent} 补全"
        elif ((data.get("downloads") or {}).get("client") or {}).get("url"):
            note = "无 jar，启动时自动从官方源下载客户端"
        else:
            pj_guess = _sanitize_id(Path(raw_id).name)
            if pj_guess != vid and version_jar_path(root, pj_guess).exists():
                note = f"无 jar，启动时从父版本 {pj_guess} 补全"
            else:
                note = "无 jar，且 json 未提供客户端下载地址"
    return {"id": vid, "hasJar": has_jar, "path": str(dest), "note": note,
            "fromJar": from_jar, "decompiled": from_decompiled,
            "base": data.get("inheritsFrom") or data.get("_hycraftMcVersion") or ""}


def _collect_version_dirs(base: Path) -> List[Path]:
    """从可能包含多个版本的目录里找出候选版本目录（跳过 libraries/assets 等工程内部目录）。"""
    vdir = base / "versions"
    inside_versions = vdir.is_dir()
    search = vdir if inside_versions else base
    skip = SKIP_DIRS | {"assets", "data", "libraries", "resources", "saves", "mods",
                        "resourcepacks", "shaderpacks", "config", "logs", "crash-reports",
                        "natives", "bin", "classes", "build", ".idea", ".vscode", "src"}
    out = []
    try:
        children = [c for c in search.iterdir() if c.is_dir()]
    except Exception:
        children = []
    for c in children:
        if c.name.lower() in skip:
            continue
        if _looks_like_version_dir(c):
            out.append(c)
    return out


def import_version_folder(src: str, dest_root: Path) -> Dict[str, Any]:
    """导入单个版本文件夹 / 多个版本 / .minecraft / zip（支持无 jar 的反编译版、特殊版）。"""
    p = Path(src)
    if not p.exists():
        raise ValueError("路径不存在")
    tmp: Optional[Path] = None
    try:
        if p.is_file():
            if p.suffix.lower() not in (".zip", ".mrpack"):
                raise ValueError("请选择文件夹或 .zip 压缩包")
            tmp = Path(os.environ.get("TEMP", ".")) / f"hycraft_imp_{os.getpid()}_{int(time.time())}"
            tmp.mkdir(parents=True, exist_ok=True)
            try:
                _safe_extract_zip(p, tmp)
            except zipfile.BadZipFile:
                raise ValueError("压缩包已损坏或不是 zip 格式")
            p = tmp
        if not p.is_dir():
            raise ValueError("需要一个文件夹")
        p = p.resolve()

        # 1) 顶层有版本 json -> 单版本
        direct_json, _ = _pick_version_json(p)
        targets: List[Path] = []
        if direct_json is not None:
            targets = [p]
        else:
            # 2) .minecraft / versions 容器（只认 versions 下真正的版本）
            vdir_subs = _collect_version_dirs(p) if (p / "versions").is_dir() else []
            if vdir_subs:
                targets = vdir_subs
            elif _is_decompiled_project(p):
                # 3) 反编译版 / MCP 工作区：整个目录作为一个版本导入
                targets = [p]
            else:
                sub_dirs = _collect_version_dirs(p)
                if sub_dirs:
                    targets = sub_dirs
                    # 扁平结构：base/ 里只有 jar 与其它文件时不算容器
                    if p.name.lower() == "versions" or len(sub_dirs) == 1 and _jar_files(p):
                        targets = [p]
                elif _jar_files(p):
                    targets = [p]
                elif any(p.iterdir()):
                    # 没有 json / jar 的反编译版、解包版或特殊版
                    targets = [p]
                else:
                    raise ValueError("文件夹是空的，里面没有可导入的内容")

        results = []
        errors = []
        for t in targets:
            try:
                results.append(_import_one_version(t, dest_root))
            except Exception as e:  # noqa: BLE001
                errors.append(f"{t.name}: {e}")
        if not results:
            raise ValueError("；".join(errors) or "没有导入任何版本")
        first = results[0]
        ids = [r["id"] for r in results]
        notes = [r["note"] for r in results if r.get("note")]
        return {
            "id": first["id"], "ids": ids, "count": len(results), "hasJar": first["hasJar"],
            "decompiled": bool(first.get("decompiled")), "base": first.get("base") or "",
            "path": first["path"], "note": notes[0] if notes else "",
            "items": [{"id": r["id"], "hasJar": r["hasJar"], "note": r["note"]} for r in results],
            "errors": errors,
        }
    finally:
        if tmp and tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------ 单版本设置
def get_version_settings(cfg: Dict, vid: str) -> Dict[str, Any]:
    from .config import VERSION_DEFAULT

    d = dict(VERSION_DEFAULT)
    d.update((cfg.get("versions") or {}).get(vid) or {})
    return d


def display_name(v: Dict[str, Any]) -> str:
    if v["loader"] in ("Vanilla", "未知", "继承"):
        return v["id"]
    return f"{v.get('mcVersion') or v['id']} · {v['loader']}"