# -*- coding: utf-8 -*-
"""Java 探测与游戏启动（Java 版 / 基岩版 URI 协议）。"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from . import accounts as accounts_mod
from . import config, mcpath, mojang, versions

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# ------------------------------------------------------------------ 内存
def total_ram_mb() -> int:
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return int(m.ullTotalPhys / 1024 / 1024)
    except Exception:
        return 8192


def auto_memory_mb() -> int:
    total = total_ram_mb()
    return max(2048, min(8192, int(total * 0.45 // 512 * 512)))


# ------------------------------------------------------------------ Java 探测
def _java_version(exe: str) -> Tuple[int, str]:
    try:
        out = subprocess.run(
            [exe, "-XshowSettings:properties", "-version"], capture_output=True, text=True,
            timeout=8, encoding="utf-8", errors="ignore",
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
        text = (out.stderr or "") + (out.stdout or "")
        m = re.search(r"java\.specification\.version\s*=\s*(\d+(?:\.\d+)?)", text)
        vm = re.search(r"java\.runtime\.version\s*=\s*([\w.\-+]+)", text)
        if m:
            raw = m.group(1)
            major = int(raw.split(".")[0])
            if major == 1 and "." in raw:      # Java 8 的规范版本是 1.8
                major = 8
            return major, vm.group(1) if vm else ""
        m = re.search(r'version "(\d+)\.?', text)
        if m:
            maj = int(m.group(1))
            return (maj if maj > 1 else 8), m.group(0)
    except Exception:
        pass
    return 0, ""


def _java_supports_instrument(exe: str) -> bool:
    """判断该 Java 是否带有 java.instrument 模块（-javaagent / authlib-injector 依赖）。"""
    try:
        p = Path(exe)
        home = p.parent.parent
        rel = home / "release"
        if rel.is_file():
            text = rel.read_text("utf-8", errors="ignore")
            m = re.search(r'MODULES\s*=\s*"([^"]*)"', text)
            if m:
                return "java.instrument" in m.group(1).split()
            # 没有 MODULES 行（老版本 8/9 的 release 文件只有 JAVA_VERSION）
            return True
        # 没有 release 文件：Java 8 及以前都支持 -javaagent
        v = _java_version(exe)[0]
        return v == 0 or v <= 8
    except Exception:
        return True


def _runtime_javas(root: Path) -> List[str]:
    """扫描 .minecraft/runtime 或反编译工程自带（runtime / jre / jdk / java / bin）的 Java。"""
    out: List[str] = []
    seen = set()
    base = Path(root)
    for sub in ("runtime", "jre", "jdk", "java"):
        try:
            rt = base / sub
            if rt.is_dir():
                for j in rt.rglob("java.exe"):
                    if j.parent.name == "bin":
                        key = str(j).lower()
                        if key not in seen:
                            seen.add(key)
                            out.append(str(j))
        except Exception:
            continue
    try:
        jb = base / "bin" / "java.exe"
        if jb.is_file() and str(jb).lower() not in seen:
            out.append(str(jb))
    except Exception:
        pass
    return out


def _is_standalone_root(root: Path, vid: str) -> bool:
    """root 本身就是反编译/解包工作区目录（不是 .minecraft 容器，也没有 root/versions/vid）。"""
    try:
        return versions.is_standalone_workspace(Path(root), vid)
    except Exception:
        return False


def _common_java_dirs() -> List[str]:
    dirs: List[str] = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        for sub in ("Java", "Eclipse Adoptium", "Eclipse Foundation", "AdoptOpenJDK", "Amazon Corretto",
                    "Zulu", "BellSoft", "Microsoft", r"Programs\Java", r"Programs\Eclipse Adoptium",
                    r".minecraft\runtime", r"Programs\Microsoft\jdk"):
            p = Path(base) / sub
            if p.is_dir():
                dirs.append(str(p))
    for drv in ("C:/", "D:/", "E:/"):
        for sub in ("Program Files/Java", "Program Files/Eclipse Adoptium", "Java", "jdk"):
            p = Path(drv) / sub
            if p.is_dir():
                dirs.append(str(p))
    return dirs


def scan_javas() -> List[Dict[str, Any]]:
    found: Dict[str, Dict[str, Any]] = {}

    def consider(p: Path):
        try:
            rp = str(p.resolve())
        except Exception:
            rp = str(p)
        if rp.lower() in found:
            return
        if not p.exists():
            return
        major, ver = _java_version(rp)
        found[rp.lower()] = {"path": rp, "major": major, "version": ver or "未知",
                             "bits": 64 if "64" in str(p).lower() or True else 32}

    jh = os.environ.get("JAVA_HOME")
    if jh:
        consider(Path(jh) / "bin" / "java.exe")
    for d in _common_java_dirs():
        base = Path(d)
        for name in ("bin/java.exe",):
            consider(base / name)
        try:
            for child in list(base.iterdir())[:60]:
                if child.is_dir():
                    consider(child / "bin" / "java.exe")
        except Exception:
            pass
    # 官方启动器自带的运行时（这个最稳）
    mc = Path(os.environ.get("APPDATA", "")) / ".minecraft" / "runtime"
    if mc.is_dir():
        for p in mc.rglob("java.exe"):
            if "bin" in p.parts:
                consider(p)
    # PATH 里的 java
    try:
        out = subprocess.run(["where", "java"], capture_output=True, text=True, timeout=5,
                             creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
        for line in (out.stdout or "").splitlines():
            line = line.strip()
            if line.lower().endswith("java.exe"):
                consider(Path(line))
    except Exception:
        pass
    res = sorted(found.values(), key=lambda x: (-(x["major"] or 0), x["path"]))
    # 同一版本号只保留一个（排除 javapath 这类转发入口）
    uniq: Dict[str, Dict[str, Any]] = {}
    for j in res:
        key = f"{j['major']}|{j['version']}"
        if key in uniq and "javapath" not in uniq[key]["path"].lower():
            continue
        uniq[key] = j
    return sorted(uniq.values(), key=lambda x: (-(x["major"] or 0), "javapath" in x["path"].lower(), x["path"]))


def pick_java(javas: List[Dict[str, Any]], required: int, prefer: str = "") -> Optional[Dict[str, Any]]:
    if prefer and Path(prefer).exists():
        for j in javas:
            if j["path"].lower() == str(Path(prefer).resolve()).lower():
                return j
        major, ver = _java_version(prefer)
        if major:
            return {"path": prefer, "major": major, "version": ver}
    if not javas:
        return None
    exact = [j for j in javas if j["major"] == required]
    if exact:
        return exact[0]
    higher = [j for j in javas if j["major"] and j["major"] > required]
    if higher:
        return sorted(higher, key=lambda x: x["major"])[0]
    return javas[0]


# ------------------------------------------------------------------ authlib-injector
AUTH_SERVER_LATEST = "https://authlib-injector.yushi.moe/artifact/latest.json"


def ensure_authlib_injector(log: Callable[[str], None]) -> Optional[Path]:
    d = config.app_dir() / "libs"
    d.mkdir(parents=True, exist_ok=True)
    jar = d / "authlib-injector.jar"
    if jar.exists() and jar.stat().st_size > 10000:
        return jar
    try:
        log("下载 authlib-injector（LittleSkin 外置登录需要）…")
        r = requests.get(AUTH_SERVER_LATEST, timeout=20, headers={"User-Agent": "HyCraftLauncher/1.0"})
        r.raise_for_status()
        url = r.json().get("download_url")
        if not url:
            return None
        data = requests.get(url, timeout=60, headers={"User-Agent": "HyCraftLauncher/1.0"}).content
        jar.write_bytes(data)
        log("authlib-injector 就绪")
        return jar
    except Exception as e:  # noqa: BLE001
        log(f"authlib-injector 下载失败：{e}")
        return None


# ------------------------------------------------------------------ 命令构建
def _natives_classifier_jar(root: Path, lib: Dict[str, Any]) -> Optional[Tuple[Path, List[str]]]:
    """旧格式依赖（1.18 以前）：返回 (natives jar 路径, 解压排除前缀)。"""
    nat = (lib.get("natives") or {}).get("windows")
    if not nat:
        return None
    exclude = list((lib.get("extract") or {}).get("exclude") or ["META-INF/"])
    cls = ((lib.get("downloads") or {}).get("classifiers") or {}).get(nat) or {}
    cands: List[Path] = []
    if cls.get("path"):
        cands.append(root / "libraries" / cls["path"])
    name = str(lib.get("name", ""))
    parts = name.split(":")
    if len(parts) >= 3:
        group, art, ver = parts[0], parts[1], parts[2]
        base = root / "libraries" / group.replace(".", "/") / art / ver
        cands.append(base / f"{art}-{ver}-{nat}.jar")
        cands.append(base / f"{art}-{ver}-{nat}.jar".replace(f"-{nat}", ""))
    for c in cands:
        if c.exists() and c.stat().st_size > 512:
            return c, exclude
    return None


def _extract_legacy_natives(root: Path, flat: Dict[str, Any], ndir: Path,
                            log: Optional[Callable[[str], None]] = None) -> None:
    """把旧版 natives 分类 jar 解压到 natives 目录（1.12 / 早期 Forge / LiteLoader 等）。"""
    for lib in flat.get("libraries") or []:
        if not mojang.rules_allow(lib.get("rules")):
            continue
        found = _natives_classifier_jar(root, lib)
        if not found:
            continue
        jar, exclude = found
        try:
            with zipfile.ZipFile(jar) as z:
                for member in z.namelist():
                    if member.endswith("/"):
                        continue
                    if any(member.startswith(e) for e in exclude):
                        continue
                    z.extract(member, ndir)
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"解压 natives {jar.name} 失败：{e}")


def _find_extra_native_dirs(vdir: Path) -> List[str]:
    """反编译/解包工作区：收集所有包含 Windows DLL 的目录（如 libraries/windows/x64/org/lwjgl/*）。"""
    out: List[str] = []

    def add(d: str) -> None:
        if d and d not in out:
            out.append(d)

    def scan(base: Path, max_depth: int = 8) -> None:
        if not base.is_dir():
            return
        try:
            base_s = str(base)
            for dp, dirs, files in os.walk(base):
                depth = dp[len(base_s):].count(os.sep)
                if depth >= max_depth:
                    dirs[:] = []
                if any(f.lower().endswith(".dll") for f in files):
                    add(dp)
        except Exception:
            pass

    libs = vdir / "libraries"
    scan(libs / "windows")
    scan(libs / "com" / "sun" / "jna")
    scan(vdir / "bin")
    if not out:
        scan(libs, max_depth=6)
    return out


def _extract_decompiled_natives(vdir: Path, natives: Path,
                                log: Optional[Callable[[str], None]] = None) -> None:
    """反编译工作区：把 libraries 里带 windows 的 natives jar 解压到 natives 目录（参考启动器思路）。"""
    libdir = vdir / "libraries"
    if not libdir.is_dir():
        return
    try:
        jars = sorted(libdir.rglob("*.jar"))
    except Exception:
        return
    for jar in jars:
        low = jar.name.lower()
        if not ("natives" in low and "windows" in low):
            continue
        try:
            with zipfile.ZipFile(jar) as z:
                for member in z.namelist():
                    if member.endswith("/"):
                        continue
                    mlow = member.lower()
                    if mlow.startswith("meta-inf/"):
                        continue
                    if not mlow.endswith((".dll", ".so", ".dylib")):
                        continue
                    target = natives / Path(member).name
                    if not target.exists():
                        target.write_bytes(z.read(member))
        except Exception as e:  # noqa: BLE001
            if log:
                log(f"解压反编译版 natives {jar.name} 失败：{e}")


def build_command(root: Path, vid: str, cfg: Dict[str, Any], acc: Dict[str, Any],
                  java_path: str, vset: Optional[Dict[str, Any]] = None,
                  log: Optional[Callable[[str], None]] = None,
                  launch_opts: Optional[Dict[str, Any]] = None) -> Tuple[List[str], Dict[str, Any]]:
    log = log or (lambda m: None)
    vset = vset or {}
    launch_opts = launch_opts or {}
    root = Path(root)
    standalone_root = _is_standalone_root(root, vid)
    if standalone_root:
        # 参考反编译启动器：整个工作区目录直接作为游戏目录与 classpath，不需要版本 json
        vdir = root
        try:
            decomp_info = versions._decompiled_info(vdir)
        except Exception:
            decomp_info = {}
        mc_guess = ""
        try:
            mc_guess = str(versions.decompiled_project_entry(vdir).get("mcVersion") or "")
        except Exception:
            mc_guess = ""
        flat = {
            "_hycraftDecompiled": True,
            "mainClass": decomp_info.get("mainClass") or "net.minecraft.client.main.Main",
            "type": "custom",
            "libraries": [],
            "arguments": {},
            "_hycraftMcVersion": mc_guess,
        }
    else:
        flat = versions.flatten(root, vid)
        vdir = mcpath.version_dir(root, vid)
        try:
            decomp_info = versions._decompiled_info(vdir) if vdir.is_dir() else {}
        except Exception:
            decomp_info = {}
    is_decomp = standalone_root or bool(flat.get("_hycraftDecompiled")) or bool(decomp_info.get("decompiled"))
    standalone = standalone_root or bool(is_decomp and (decomp_info.get("libraryDir") or not flat.get("jarPath")))
    if not flat.get("mainClass") and decomp_info.get("decompiled"):
        flat["mainClass"] = decomp_info.get("mainClass") or "net.minecraft.client.main.Main"
    if not flat.get("mainClass"):
        raise ValueError("版本 json 不完整，缺少 mainClass（可能是导入的特殊版需要父版本）")

    mem = vset.get("memoryMB") or 0
    if not mem:
        mem = cfg.get("memoryMB") if cfg.get("memoryMode") == "custom" else auto_memory_mb()
    mem = max(512, min(int(mem), max(1024, total_ram_mb() - 1024)))
    min_mem = max(256, min(int(cfg.get("minMemoryMB") or 512), mem))

    width = vset.get("windowWidth") or cfg.get("windowWidth") or 1280
    height = vset.get("windowHeight") or cfg.get("windowHeight") or 720
    fullscreen = vset.get("fullscreen")
    if fullscreen is None:
        fullscreen = bool(cfg.get("fullscreen"))

    if standalone:
        if standalone_root:
            game_dir = root
        else:
            vdir.mkdir(parents=True, exist_ok=True)
            game_dir = vdir
    else:
        game_dir = mcpath.isolated_game_dir(root, vid, bool(vset.get("isolation") or cfg.get("versionIsolation")))
    if standalone_root:
        # natives 解压到启动器数据目录，不在原游戏文件夹里新建 versions/<id>/natives
        try:
            nhash = hashlib.md5(str(root).lower().encode("utf-8")).hexdigest()[:10]
        except Exception:
            nhash = "project"
        natives = config.app_dir() / "natives" / f"proj_{nhash}"
    else:
        natives = mcpath.version_dir(root, vid) / "natives"
    natives.mkdir(parents=True, exist_ok=True)
    for sub in ("java", "jna", "lwjgl", "netty"):
        (natives / sub).mkdir(parents=True, exist_ok=True)
    _extract_legacy_natives(root, flat, natives, log)
    extra_native_dirs: List[str] = []
    if standalone:
        _extract_decompiled_natives(vdir, natives, log)
        native_cands: List[str] = []
        for nd in (vdir / "natives", vdir / "bin" / "natives"):
            try:
                if nd.is_dir():
                    native_cands.append(str(nd))
            except Exception:
                pass
        native_cands += _find_extra_native_dirs(vdir)
        for s_nd in native_cands:
            try:
                if Path(s_nd).resolve() != natives.resolve() and s_nd not in extra_native_dirs:
                    extra_native_dirs.append(s_nd)
            except Exception:
                pass
    natives_dir_value = ";".join(extra_native_dirs + [str(natives)]) if extra_native_dirs else str(natives)

    # ---- classpath
    cp: List[str] = []
    if standalone:
        # 参考启动器方式：反编译工作区的 libraries 目录 / 类目录直接作为 classpath
        for cd in decomp_info.get("classDirs") or []:
            try:
                if Path(cd).is_dir():
                    s_cd = str(Path(cd).resolve())
                    if s_cd not in cp:
                        cp.append(s_cd)
            except Exception:
                continue
        libdir = vdir / "libraries"
        if libdir.is_dir():
            try:
                for j in sorted(libdir.rglob("*.jar")):
                    s_j = str(j)
                    if s_j not in cp:
                        cp.append(s_j)
            except Exception:
                pass
        log("检测到反编译版（libraries/类目录），将作为独立 classpath 启动")
    for lib in flat.get("libraries") or []:
        if not mojang.rules_allow(lib.get("rules")):
            continue
        p = mojang.lib_path(root, lib)
        if p and p.exists():
            s_p = str(p)
            if s_p not in cp:
                cp.append(s_p)
    jar_path = flat.get("jarPath")
    if not standalone:
        if not jar_path:
            raise ValueError("找不到客户端 jar，请在版本设置里补全父版本或重新下载该版本")
        cp.append(str(jar_path))
    # 继承模式的反编译/解包版：把包含 net/ 或 com/ 包的目录放到 classpath 最前面（覆盖原版 jar 中的类）
    if is_decomp and not standalone:
        try:
            extra_cp: List[str] = []
            for cd in decomp_info.get("classDirs") or []:
                try:
                    if Path(cd).is_dir():
                        s_cand = str(Path(cd).resolve())
                        if s_cand not in extra_cp:
                            extra_cp.append(s_cand)
                except Exception:
                    continue
            if extra_cp:
                cp = [x for x in extra_cp if x not in cp] + cp
                log("检测到反编译/解包版目录，已加入 classpath：" + "；".join(extra_cp))
        except Exception:
            pass
    if not cp:
        raise ValueError("反编译版目录里没有找到可运行的类文件或 libraries 目录（请确认真实反编译工作区内有 libraries/net/minecraft/... 或 classes）")

    def sub(s: str) -> str:
        return s

    # ---- 直接进入世界 / 服务器（Quick Play，1.20+；旧版本服务器回退 --server）
    quick_world = str(launch_opts.get("world") or "").strip()
    quick_server = str(launch_opts.get("server") or "").strip()
    quick_mode = "singleplayer" if quick_world else ("multiplayer" if quick_server else "")
    quick_supported = False
    if quick_mode:
        mc_ver = ""
        try:
            if standalone:
                mc_ver = str(flat.get("_hycraftMcVersion") or "")
            else:
                mc_ver = str(versions.resolve_mc_version(root, vid) or "")
        except Exception:
            mc_ver = ""
        if not mc_ver:
            try:
                mc_ver = str(flat.get("id") or flat.get("inheritsFrom") or vid)
            except Exception:
                mc_ver = str(vid)
        mver = re.match(r"^(\d+)\.(\d+)", mc_ver.strip())
        quick_supported = bool(mver and (int(mver.group(1)), int(mver.group(2))) >= (1, 20))
        if quick_mode == "singleplayer" and not quick_supported:
            raise ValueError(f"该版本（MC {mc_ver or '未知'}）不支持从启动器直接进入单人世界，需要 Minecraft 1.20 或更高版本；可正常启动后在游戏内打开世界")
    quick_world_arg = quick_world if (quick_world and quick_supported) else ""
    quick_server_arg = quick_server if (quick_server and quick_supported) else ""
    quick_feature = bool(quick_world_arg or quick_server_arg)

    features = {"is_demo_user": False, "has_custom_resolution": True,
                "has_quick_plays_support": quick_feature,
                "is_quick_play_singleplayer": bool(quick_world_arg),
                "is_quick_play_multiplayer": bool(quick_server_arg),
                "is_quick_play_realms": False}

    # ---- 变量表
    offline = acc.get("type") == "offline"
    token = "0" if offline else acc.get("accessToken", "0")
    user_type = {"microsoft": "msa", "littleskin": "mojang", "offline": "legacy"}.get(acc.get("type"), "legacy")
    asset_index = (flat.get("assetIndex") or {}).get("id") or flat.get("assets") or "legacy"
    repl = {
        "auth_player_name": acc.get("name", "Player"),
        "version_name": vid,
        "game_directory": str(game_dir),
        "assets_root": str(root / "assets"),
        "game_assets": str(root / "assets" / "virtual" / "legacy"),
        "assets_index_name": asset_index,
        "auth_uuid": (acc.get("uuid") or "").replace("-", ""),
        "auth_access_token": token,
        "auth_session": f"token:{token}:{(acc.get('uuid') or '').replace('-', '')}",
        "user_type": user_type,
        "version_type": flat.get("type") or "release",
        "user_properties": "{}",
        "clientid": "",
        "auth_xuid": "",
        "launcher_name": "HyCraftLauncher",
        "launcher_version": config.APP_VERSION,
        "resolution_width": str(width),
        "resolution_height": str(height),
        "classpath": ";".join(cp),
        "natives_directory": natives_dir_value,
        "library_directory": str(root / "libraries"),
        "classpath_separator": ";",
        "quickPlaySingleplayer": quick_world_arg,
        "quickPlayMultiplayer": quick_server_arg,
        "quickPlayRealms": "",
    }

    def fill(s: str) -> str:
        def rep(m):
            return repl.get(m.group(1), m.group(0))
        return re.sub(r"\$\{([^}]+)\}", rep, s)

    # ---- 启动参数
    game_args: List[str] = []
    if standalone:
        # 反编译工作区没有 version json 的参数模板：按原版 Main 的参数格式拼装（对齐参考启动器）
        version_label = str(flat.get("_hycraftMcVersion") or "")
        if not version_label:
            try:
                version_label = versions._run_script_info(vdir).get("version") or ""
            except Exception:
                version_label = ""
        if not version_label:
            mver = re.match(r"^(\d+(?:\.\d+){1,2})", vid)
            version_label = mver.group(1) if mver else "1.20.1"
        game_args = [
            "--gameDir", repl["game_directory"],
            "--version", version_label,
            "--username", repl["auth_player_name"],
            "--uuid", repl["auth_uuid"],
            "--accessToken", repl["auth_access_token"],
            "--userType", repl["user_type"],
            "--versionType", "release",
        ]
        def _valid_assets(c: Path) -> bool:
            try:
                if not c.is_dir():
                    return False
                if (c / "minecraft").is_dir():
                    return True
                idxd = c / "indexes"
                if idxd.is_dir() and any(idxd.glob("*.json")):
                    return True
            except Exception:
                pass
            return False

        assets_dir: Optional[Path] = None
        for cand in (root / "assets", vdir / "libraries" / "assets",
                     vdir / "assets", vdir / "resources"):
            if _valid_assets(cand):
                assets_dir = cand
                break
        if assets_dir is None and standalone_root:
            for cand in (root.parent / "assets", root.parent.parent / "assets"):
                if _valid_assets(cand):
                    assets_dir = cand
                    break
        if assets_dir is None and (vdir / "assets").is_dir():
            assets_dir = vdir / "assets"
        if assets_dir is not None:
            game_args += ["--assetsDir", str(assets_dir)]
            idx_name = str(flat.get("_hycraftAssetIndex") or "")
            if not idx_name:
                try:
                    idx_name = versions._run_script_info(vdir).get("assetIndex") or ""
                except Exception:
                    idx_name = ""
            base_id = flat.get("inheritsFrom") or ""
            if not idx_name and base_id:
                bj = versions.read_json(versions.version_json_path(root, base_id)) or {}
                idx_name = str((bj.get("assetIndex") or {}).get("id") or "")
            if not idx_name:
                # 从已安装的同版本（含 Forge/Fabric 变体）版本 json 里找 assetIndex
                try:
                    for c in sorted((root / "versions").iterdir(), key=lambda x: x.name.lower()):
                        if not c.is_dir():
                            continue
                        if not (c.name == version_label or c.name.startswith(version_label + "-")
                                or c.name.startswith(version_label + "_")):
                            continue
                        d = versions.read_json(versions.version_json_path(root, c.name)) or {}
                        maybe = str((d.get("assetIndex") or {}).get("id") or "")
                        if maybe:
                            idx_name = maybe
                            break
                except Exception:
                    pass
            if not idx_name:
                idx_dir = assets_dir / "indexes"
                if idx_dir.is_dir():
                    if (idx_dir / f"{version_label}.json").exists():
                        idx_name = version_label
                    else:
                        try:
                            idxs = list(idx_dir.glob("*.json"))
                            if len(idxs) == 1:
                                idx_name = idxs[0].stem
                        except Exception:
                            pass
            if idx_name:
                idx_dir = assets_dir / "indexes"
                idx_ok = (not idx_dir.is_dir()) or (idx_dir / f"{idx_name}.json").exists()
                if idx_ok:
                    game_args += ["--assetIndex", idx_name]
        else:
            log("反编译版：没有找到 assets / resources 目录，将不带资源目录启动")
    elif flat.get("arguments"):
        for item in flat["arguments"].get("game") or []:
            if isinstance(item, str):
                game_args.append(fill(item))
            elif isinstance(item, dict):
                if mojang.rules_allow(item.get("rules"), features):
                    v = item.get("value")
                    if isinstance(v, list):
                        game_args.extend(fill(x) for x in v)
                    elif isinstance(v, str):
                        game_args.append(fill(v))
    else:
        legacy = flat.get("minecraftArguments") or ""
        for tok in legacy.split():
            game_args.append(fill(tok))

    # 分辨率兜底
    if "--width" not in game_args:
        game_args += ["--width", str(width), "--height", str(height)]
    if fullscreen and "--fullscreen" not in game_args:
        game_args.append("--fullscreen")

    # Quick Play 兜底：部分整合包/精简版本 json 没有写 quickPlay 参数模板
    if quick_supported and quick_mode == "singleplayer" and "--quickPlaySingleplayer" not in game_args:
        game_args += ["--quickPlaySingleplayer", quick_world_arg]
    if quick_supported and quick_mode == "multiplayer" and "--quickPlayMultiplayer" not in game_args:
        game_args += ["--quickPlayMultiplayer", quick_server_arg]

    extra = (vset.get("gameArgsExtra") or cfg.get("gameArgsExtra") or "").strip()
    if extra:
        game_args += shlex.split(extra, posix=False)

    if quick_mode == "multiplayer" and quick_supported:
        server = ""
    elif quick_mode == "singleplayer" and quick_supported:
        server = ""
    else:
        server = (str(launch_opts.get("server") or "").strip()
                  or vset.get("autoJoinServer") or cfg.get("serverToJoin") or "").strip()
    if server:
        if ":" in server:
            ip, port = server.rsplit(":", 1)
            if port.isdigit():
                game_args += ["--server", ip, "--port", port]
        else:
            game_args += ["--server", server]

    # ---- JVM 参数：完整走一遍版本 json 的 arguments.jvm（含 --add-exports / natives 子目录 / logging 等）

    def expand(items):
        res: List[str] = []
        for item in items or []:
            if isinstance(item, str):
                res.append(fill(item))
            elif isinstance(item, dict) and mojang.rules_allow(item.get("rules"), features):
                v = item.get("value")
                if isinstance(v, list):
                    res.extend(fill(str(x)) for x in v)
                elif isinstance(v, str):
                    res.append(fill(v))
        return res

    jargs = flat.get("arguments") or {}
    jvm_json: List[str] = expand(jargs.get("jvm")) if jargs else []
    if not any(a in ("-cp", "-classpath") for a in jvm_json):
        # 老版本（minecraftArguments 时代）没有 arguments.jvm，用默认 JVM 参数
        jvm_json = [
            "-Djava.library.path=${natives_directory}",
            "-Dminecraft.launcher.brand=${launcher_name}",
            "-Dminecraft.launcher.version=${launcher_version}",
            "-cp", "${classpath}",
        ]
        jvm_json = [fill(x) for x in jvm_json]

    jvm: List[str] = [java_path, f"-Xmx{mem}M", f"-Xms{min_mem}M"]
    skip_next = False
    for a in jvm_json:
        if skip_next:
            skip_next = False
            continue
        if a in ("-Xmx", "-Xms"):
            skip_next = True
            continue
        if a.startswith("-Xmx") or a.startswith("-Xms"):
            continue
        jvm.append(a)

    # 编码统一
    if not any(a.lower().startswith("-dfile.encoding") for a in jvm):
        jvm.append("-Dfile.encoding=UTF-8")

    base_args = (cfg.get("javaArgs") or "").strip()
    if base_args:
        jvm += shlex.split(base_args, posix=False)
    vj = (vset.get("jvmArgsExtra") or cfg.get("jvmArgsExtra") or "").strip()
    if vj:
        jvm += shlex.split(vj, posix=False)

    # LittleSkin：外置登录
    if acc.get("type") == "littleskin" and acc.get("yggdrasil"):
        jar = ensure_authlib_injector(log) if _java_supports_instrument(java_path) else None
        if not _java_supports_instrument(java_path):
            log("警告：当前 Java 运行时缺少 java.instrument 模块，无法加载外置登录代理，将以普通方式启动")
        if jar:
            jvm.append(f"-javaagent:{jar}={acc['yggdrasil']}")
            try:
                meta = requests.get(acc["yggdrasil"], timeout=10,
                                    headers={"User-Agent": "HyCraftLauncher/1.0"}).content
                jvm.append("-Dauthlibinjector.yggdrasil.prefetched="
                           + base64.b64encode(meta).decode())
            except Exception:
                pass

    cmd = jvm + [flat["mainClass"]] + game_args
    info = {"memory": mem, "gameDir": str(game_dir), "java": java_path,
            "natives": natives_dir_value, "classpathCount": len(cp),
            "mainClass": flat["mainClass"], "width": width, "height": height,
            "decompiled": standalone,
            "quickPlaySingleplayer": quick_world_arg,
            "quickPlayMultiplayer": quick_server_arg}
    return cmd, info


def java_major_for_version(root: Path, vid: str) -> int:
    root = Path(root)
    if _is_standalone_root(root, vid):
        try:
            mc_ver = str(versions.decompiled_project_entry(root).get("mcVersion") or "")
        except Exception:
            mc_ver = ""
        try:
            return versions.java_major_for_mc(mc_ver) or 0
        except Exception:
            return 0
    flat = versions.flatten(root, vid)
    jv = flat.get("javaVersion") or {}
    try:
        major = int(jv.get("majorVersion") or 0)
    except Exception:
        major = 0
    if major:
        return major
    mc_ver = str(flat.get("_hycraftMcVersion") or "")
    if not mc_ver or not re.search(r"\d", mc_ver):
        try:
            sinfo = versions._run_script_info(mcpath.version_dir(root, vid))
            if sinfo.get("version"):
                mc_ver = sinfo["version"]
        except Exception:
            pass
    if not mc_ver:
        try:
            mc_ver = versions.resolve_mc_version(root, vid)
        except Exception:
            mc_ver = ""
    try:
        return versions.java_major_for_mc(mc_ver)
    except Exception:
        return 0


def build_full_command(cfg: Dict[str, Any], vid: str, log: Callable[[str], None],
                       root: Optional[Path] = None,
                       launch_opts: Optional[Dict[str, Any]] = None) -> Tuple[List[str], Dict[str, Any], Dict[str, Any]]:
    root = Path(root) if root else mcpath.resolve_mc_folder(cfg)
    acc = accounts_mod.ensure_valid(accounts_mod.selected_account() or {})
    vset = versions.get_version_settings(cfg, vid)
    need = java_major_for_version(root, vid) or 8
    javas = scan_javas()
    for extra in _runtime_javas(root):
        if not any(j["path"].lower() == str(Path(extra).resolve()).lower() for j in javas):
            maj, ver = _java_version(extra)
            if maj:
                javas.append({"path": str(Path(extra).resolve()), "major": maj, "version": ver or "未知", "bits": 64})
    jp = vset.get("javaPath") or cfg.get("javaPath") or ""
    bundled_java = ""
    try:
        vdir_j = Path(root) if _is_standalone_root(Path(root), vid) else mcpath.version_dir(root, vid)
        for rel in ("runtime/bin/java.exe", "jre/bin/java.exe", "jdk/bin/java.exe",
                    "java/bin/java.exe", "bin/java.exe"):
            cand_j = vdir_j / rel
            if cand_j.is_file():
                bundled_java = str(cand_j)
                break
    except Exception:
        bundled_java = ""
    needs_agent = acc.get("type") == "littleskin" and bool(acc.get("yggdrasil"))
    fallback_prefer = jp or bundled_java
    prefer = fallback_prefer
    if prefer and needs_agent and not _java_supports_instrument(prefer):
        log(f"版本 Java 缺少 java.instrument 模块，无法加载 LittleSkin 登录代理（{Path(prefer).name}），正在改用其它 Java…")
        prefer = ""
    chosen = pick_java(javas, need, prefer) if cfg.get("autoSelectJava", True) else None
    if not chosen:
        if fallback_prefer and Path(fallback_prefer).exists():
            chosen = {"path": fallback_prefer, "major": _java_version(fallback_prefer)[0], "version": ""}
        else:
            raise ValueError("没有找到可用的 Java，请在设置里手动指定 java.exe 路径")
    if chosen["major"] and need and chosen["major"] < need:
        log(f"警告：该版本建议 Java {need}，当前 Java {chosen['major']}，可能无法启动")
    if needs_agent and not _java_supports_instrument(chosen["path"]):
        # 重新挑一个带 java.instrument 且版本 >= 需要的 Java
        cands = [j for j in javas if j["major"] and j["major"] >= need and _java_supports_instrument(j["path"])]
        if cands:
            cands.sort(key=lambda j: (j["major"] != need, abs(j["major"] - need), "javapath" in j["path"].lower()))
            chosen = cands[0]
            log(f"已切换到支持外置登录代理的 Java {chosen['major']}：{chosen['path']}")
        else:
            log("警告：没有找到带 java.instrument 模块的 Java，将跳过外置登录代理启动")
    cmd, info = build_command(root, vid, cfg, acc, chosen["path"], vset, log, launch_opts=launch_opts)
    return cmd, info, acc


# ------------------------------------------------------------------ 启动 Java 版
class _DirectWorldExitWatcher:
    """判断“从启动器直接进入单人世界”后退出世界何时可以安全关闭游戏。

    MC 不同版本退出世界时的日志顺序不完全相同：
    - 有的先输出 `Stopping singleplayer server` 再输出 `Stopping server` / `Saving players` / `Saving worlds`；
    - 有的先输出 `Stopping server` / `Saving players`，最后才输出 `Stopping singleplayer server`。
    旧实现只认退出信号之后出现的 `saving players`，一旦顺序反过来就会错过保存日志，
    只能等满 5 秒超时，导致已经回到主菜单后还过几秒才关闭。
    这里改为：任一退出信号触发后，跟踪保存日志与各维度 `Saving chunks for level`，
    在最后一个维度开始保存后短暂等待即关闭；同时提供短兜底，不再干等 5 秒。
    """

    ALL_DIMS = ("overworld", "the_nether", "the_end")
    EXIT_MARKERS = (
        "stopping singleplayer server",
        "stopped singleplayer server",
        "singleplayer server stopped",
        "stopping server",
    )
    SAVE_MARKERS = (
        "saving players",
        "saving worlds",
        "saving chunks for level",
        "saving chunks",
        "saved the game",
        "all dimensions are saved",
        "chunks are saved",
        "saved and quit",
    )
    SAVE_DONE_MARKERS = (
        "all dimensions are saved",
        "all chunks are saved",
        "chunks are saved",
        "saved the game",
        "saved and quit",
    )

    def __init__(self) -> None:
        self.signaled = False
        self.exit_time = 0.0
        self.last_save = 0.0
        self.save_seen = False
        self.save_done = False
        self.dims = set()

    def feed(self, line: str, now: float) -> bool:
        """输入一行游戏日志；第一次检测到退出世界信号时返回 True。"""
        low = (line or "").lower()
        if not self.signaled:
            if any(m in low for m in self.EXIT_MARKERS):
                self.signaled = True
                self.exit_time = now
                self.last_save = now
                self.dims.clear()
                self.save_seen = False
                self.save_done = False
                return True
            return False

        if any(m in low for m in self.SAVE_MARKERS):
            self.save_seen = True
            self.last_save = now
        if "saving chunks for level" in low:
            for d in self.ALL_DIMS:
                if f"/minecraft:{d}" in low:
                    self.dims.add(d)
        if any(m in low for m in self.SAVE_DONE_MARKERS):
            self.save_seen = True
            self.save_done = True
            self.last_save = now
        return False

    def should_close(self, now: float) -> bool:
        if not self.signaled:
            return False
        elapsed = now - self.exit_time
        quiet = now - self.last_save
        # 出现明确的“保存完成”日志：稍等落盘后关闭
        if self.save_done and quiet >= 0.12:
            return True
        # 原版世界会依次保存主世界 / 末地 / 下界；全部维度都开始保存后，等最后一条日志静默片刻再关
        if self.dims.issuperset(self.ALL_DIMS) and quiet >= 0.18:
            return True
        # 没有任何保存日志（某些版本不输出）：短暂等待后兜底关闭
        if not self.save_seen and elapsed >= 0.55:
            return True
        # 有保存日志但版本没有输出三维度信息（整合包/旧版本）：静默 2 秒后关闭，避免干等很久
        if self.save_seen and quiet >= 2.0:
            return True
        # 最终兜底
        if elapsed >= 10.0:
            return True
        return False


def launch_java(cfg: Dict[str, Any], vid: str,
                on_log: Optional[Callable[[str], None]] = None,
                on_exit: Optional[Callable[[int], None]] = None,
                root: Optional[Path] = None,
                launch_opts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    logs: List[str] = []
    lock = threading.Lock()

    def log(msg: str):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        with lock:
            logs.append(line)
            if len(logs) > 800:
                del logs[:200]
        if on_log:
            on_log(line)

    root = Path(root) if root else mcpath.resolve_mc_folder(cfg)
    if cfg.get("checkAssets", True) and not _is_standalone_root(root, vid):
        flat = versions.flatten(root, vid)
        mojang.repair_for_launch(root, flat, cfg.get("downloadSource", "official"),
                                 int(cfg.get("downloadThreads") or 16),
                                 say=log)
    cmd, info, acc = build_full_command(cfg, vid, log, root=root, launch_opts=launch_opts)
    log(f"账户：{acc.get('name')}（{acc.get('type')}）")
    log(f"分配内存：{info['memory']} MB，Java：{info['java']}")
    log(f"游戏目录：{info['gameDir']}")
    if info.get("quickPlaySingleplayer"):
        log(f"直接进入单人世界：{info['quickPlaySingleplayer']}")
    elif info.get("quickPlayMultiplayer"):
        log(f"直接连接服务器：{info['quickPlayMultiplayer']}")
    log("启动命令：" + " ".join(f'"{c}"' if " " in c else c for c in cmd[:12]) + " …")

    safe_vid = re.sub(r'[\\/:*?"<>|\s]+', "_", str(vid or "version")).strip("._") or "version"
    logfile = config.log_dir() / f"game-{safe_vid}-{time.strftime('%Y%m%d-%H%M%S')}.log"
    f = open(logfile, "w", encoding="utf-8", errors="ignore")
    f.write(" ".join(cmd) + "\n\n")
    f.flush()
    env = dict(os.environ)
    env.pop("JAVA_TOOL_OPTIONS", None)
    env.pop("_JAVA_OPTIONS", None)
    try:
        proc = subprocess.Popen(
            cmd, cwd=info["gameDir"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="ignore",
            bufsize=1, creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0, env=env)
    except OSError as e:
        f.close()
        raise ValueError(f"无法启动 Java：{e}")

    def pump():
        # 仿网易版：仅当本次是从版本详情「直接启动单人世界」时，退出世界并保存完成后自动关闭游戏。
        # 直接进入多人服务器不自动关闭（断线后停留在主菜单，由玩家自行退出）；普通启动也不受影响。
        direct_world = bool((launch_opts or {}).get("world"))
        auto_close = bool(cfg.get("exitWorldCloseGame", False)) and direct_world
        watcher = _DirectWorldExitWatcher()
        close_started = threading.Event()

        def schedule_auto_close():
            if close_started.is_set():
                return
            close_started.set()
            log("检测到已退出直接启动的世界，等待存档保存完成后自动关闭游戏（仿网易版）…")

            def closer():
                # 轮询保存进度：在最后一个维度开始保存并短暂静默后立刻关闭，
                # 避免等超时后游戏已经回到主菜单才退出。
                while proc.poll() is None:
                    if watcher.should_close(time.monotonic()):
                        log("存档已保存，正在自动关闭游戏进程（仿网易版）…")
                        try:
                            if os.name == "nt":
                                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                                               capture_output=True, creationflags=0x08000000)
                            else:
                                proc.terminate()
                        except Exception:
                            try:
                                proc.terminate()
                            except Exception:
                                pass
                        return
                    time.sleep(0.05)

            threading.Thread(target=closer, daemon=True).start()

        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                f.write(line)
                f.flush()
                s = line.rstrip()
                if s:
                    log(s)
                if not auto_close:
                    continue
                if watcher.feed(s, time.monotonic()):
                    schedule_auto_close()
        except Exception:
            pass
        code = proc.wait()
        f.close()
        log(f"游戏进程已退出（代码 {code}），日志：{logfile.name}")
        if on_exit:
            on_exit(code)

    threading.Thread(target=pump, daemon=True).start()
    return {"pid": proc.pid, "logFile": str(logfile), "logs": logs, "info": info,
            "version": vid, "account": acc.get("name")}


# ------------------------------------------------------------------ 基岩版
BEDROCK_MODES = [
    {"id": "normal", "label": "普通启动", "uri": "minecraft://", "desc": "直接打开基岩版主界面"},
    {"id": "editor", "label": "编辑器模式", "uri": "minecraft://?editor=true",
     "desc": "打开 Bedrock 编辑器（需已安装编辑器组件）"},
    {"id": "store", "label": "商店页面", "uri": "minecraft://?showStoreOffer=true",
     "desc": "打开游戏内 Marketplace"},
    {"id": "server", "label": "添加并进入服务器", "uri": "minecraft://?addExternalServer={name}|{addr}",
     "desc": "自定义服务器名与地址，例如 MyServer|127.0.0.1:19132"},
    {"id": "custom", "label": "自定义参数", "uri": "minecraft://?{params}",
     "desc": "直接拼接 query 参数，例如 editor=true&showStoreOffer=false"},
]


def launch_bedrock(cfg: Dict[str, Any], mode: str = "normal", params: str = "",
                   label: str = "", package: str = "auto") -> Dict[str, Any]:
    pkgs = mcpath.bedrock_packages()
    scheme = "minecraft://"
    appid = "Microsoft.MinecraftUWP_8wekyb3d8bbwe!App"
    if package != "auto":
        for p in pkgs:
            if p["package"] == package:
                scheme, appid = p["scheme"], p["appid"]
    elif pkgs:
        scheme, appid = pkgs[0]["scheme"], pkgs[0]["appid"]

    mode = mode or "normal"
    params = (params or "").strip()
    if mode == "normal":
        uri = scheme
    elif mode == "editor":
        uri = scheme + "?editor=true"
    elif mode == "store":
        uri = scheme + "?showStoreOffer=true"
    elif mode == "server":
        name = (label or "HyCraft服务器").strip()
        addr = params
        if not addr:
            raise ValueError("请填写服务器地址，例如 127.0.0.1:19132")
        uri = scheme + f"?addExternalServer={name}|{addr}"
    else:
        uri = scheme + "?" + params.lstrip("?")
    if params and mode in ("editor", "store") and "=" in params:
        uri += "&" + params.lstrip("?")

    errors = []
    if os.name == "nt":
        try:
            os.startfile(uri)  # noqa: S606
            return {"uri": uri, "ok": True, "installed": bool(pkgs), "packages": pkgs}
        except OSError as e:
            errors.append(str(e))
        try:
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{appid}"],
                             creationflags=CREATE_NO_WINDOW)
            return {"uri": f"shell:AppsFolder\\{appid}", "ok": True, "installed": bool(pkgs),
                    "packages": pkgs, "fallback": True}
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
    raise ValueError("无法唤起基岩版：" + "；".join(errors) + "（请确认已安装 Minecraft for Windows）")


def detect_bedrock_state() -> Dict[str, Any]:
    pkgs = mcpath.bedrock_packages()
    return {"installed": bool(pkgs), "packages": pkgs, "modes": BEDROCK_MODES}