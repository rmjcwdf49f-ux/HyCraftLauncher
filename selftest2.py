# -*- coding: utf-8 -*-
"""更细的功能测试：无 jar 版本导入、下载器、模组元数据解析。"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from hycraft import mojang, versions  # noqa: E402


def test_import_no_jar() -> bool:
    print("== 导入无 jar 的特殊版本 ==")
    tmp = Path(tempfile.mkdtemp(prefix="hy_imp_"))
    src = tmp / "MyDecompiled" / "MyDecompiled"
    src.mkdir(parents=True)
    (src / "MyDecompiled.json").write_text(json.dumps({
        "id": "MyDecompiled",
        "inheritsFrom": "26.3",
        "mainClass": "net.minecraft.client.main.Main",
        "type": "release",
        "libraries": [],
    }), "utf-8")
    (src / "readme.txt").write_text("反编译版说明", "utf-8")
    dest_root = tmp / "mc"
    (dest_root / "versions").mkdir(parents=True)

    r = versions.import_version_folder(str(src), dest_root)
    print("  import ->", r)
    vlist = versions.scan_versions(dest_root)
    print("  scan ->", [(v["id"], v["loader"], v["needsJar"], v["mcVersion"]) for v in vlist])
    ok = bool(vlist) and vlist[0]["id"] == "MyDecompiled" and vlist[0]["needsJar"]
    print("  识别为缺 jar:", ok)

    # zip 方式导入
    zpath = tmp / "pack.zip"
    with zipfile.ZipFile(zpath, "w") as z:
        z.write(src / "MyDecompiled.json", "MyDecompiled/MyDecompiled.json")
        z.write(src / "readme.txt", "MyDecompiled/readme.txt")
    r2 = versions.import_version_folder(str(zpath), dest_root)
    print("  zip import ->", r2)
    ok = ok and r2["id"] == "MyDecompiled"
    shutil.rmtree(tmp, ignore_errors=True)
    return ok


def test_downloader() -> bool:
    print("== 下载器（官方源 + 镜像回退） ==")
    tmp = Path(tempfile.mkdtemp(prefix="hy_dl_"))
    urls = [
        ("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json", tmp / "manifest.json"),
        ("https://libraries.minecraft.net/com/google/code/gson/gson/2.8.9/gson-2.8.9.jar",
         tmp / "gson.jar"),
    ]
    events = []
    d = mojang.Downloader("official", threads=4, timeout=15, retry=2,
                          progress=lambda p: events.append(p["done"]))
    for u, p in urls:
        d.add(u, p)
    res = d.run()
    print("  result:", res)
    ok = True
    for _u, p in urls:
        exists = p.exists() and p.stat().st_size > 100
        print(f"   {p.name}: {p.stat().st_size if p.exists() else 0} bytes -> {exists}")
        ok = ok and exists
    if (tmp / "manifest.json").exists():
        try:
            json.loads((tmp / "manifest.json").read_text("utf-8"))
            print("   manifest JSON 可解析")
        except Exception as e:  # noqa: BLE001
            print("   manifest 解析失败", e)
            ok = False
    shutil.rmtree(tmp, ignore_errors=True)
    return ok


def test_library_rules() -> bool:
    print("== 依赖规则判定 ==")
    lib_win = {"rules": [{"action": "allow", "os": {"name": "windows"}}]}
    lib_mac = {"rules": [{"action": "allow", "os": {"name": "osx"}}]}
    print("  windows lib on win ->", mojang.rules_allow(lib_win.get("rules")))
    print("  mac lib on win     ->", mojang.rules_allow(lib_mac.get("rules")))
    print("  无规则             ->", mojang.rules_allow(None))
    return mojang.rules_allow(lib_win["rules"]) and not mojang.rules_allow(lib_mac["rules"])


def main() -> int:
    results = {
        "import": test_import_no_jar(),
        "downloader": False,
        "rules": test_library_rules(),
    }
    try:
        results["downloader"] = test_downloader()
    except Exception as e:  # noqa: BLE001
        print("  下载器测试跳过（网络）：", e)
    print("\n结果：", results)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())