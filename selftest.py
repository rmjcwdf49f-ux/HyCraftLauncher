# -*- coding: utf-8 -*-
"""本地自检：启动内置服务并调用关键接口，确认后端可用。

运行：python selftest.py
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from hycraft import accounts, config, launch, mcpath, mojang, mods, server, versions  # noqa: E402


def call(url: str, token: str, method: str, params=None):
    data = json.dumps(params or {}).encode("utf-8")
    req = urllib.request.Request(url + "api/" + method, data=data,
                                 headers={"Content-Type": "application/json", "X-Hy-Token": token})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def main() -> int:
    ok = True
    print("== 模块导入 ==")
    for mod in (config, mcpath, versions, mojang, accounts, launch, mods, server):
        print("  ok", mod.__name__)

    httpd, url = server.serve()
    print("\n== 服务已启动 ==", url)

    # 静态页面
    with urllib.request.urlopen(url, timeout=10) as r:
        html = r.read().decode("utf-8")
    print("  index.html:", len(html), "bytes, token injected:", server.TOKEN in html)

    st = call(url, server.TOKEN, "state")
    print("\n== /api/state ==")
    print("  ok:", st.get("ok"), "| app:", st["app"])
    print("  .minecraft:", st["mcFolder"])
    print("  版本数:", len(st["versions"]))
    for v in st["versions"][:8]:
        print(f"    - {v['id']:<42} loader={v['loader']:<9} mc={v['mcVersion']:<10} "
              f"java={v['javaMajor']:<3} jar={'Y' if v['hasJar'] else 'N'}")
    print("  Java:", [(j["major"], j["path"][-38:]) for j in st["javas"]])
    print("  物理内存:", st["ram"], "MB")
    print("  账户:", (st["account"] or {}).get("name"), "| 基岩版:", st["bedrock"]["installed"])

    print("\n== 离线账户 ==")
    r = call(url, server.TOKEN, "account.offline", {"name": "HyTest"})
    print("  ", r.get("account"))
    if r.get("account", {}).get("uuid"):
        expect = accounts.offline_uuid("HyTest").replace("-", "")
        print("   UUID 与 Java OfflinePlayer 一致:", r["account"]["uuid"] == expect)
        ok = ok and r["account"]["uuid"] == expect
    call(url, server.TOKEN, "account.remove", {"id": r.get("account", {}).get("id")})

    print("\n== 启动命令构建（不实际启动） ==")
    cfg = config.load_config()
    root = mcpath.resolve_mc_folder(cfg)
    built = 0
    for v in st["versions"]:
        if not v["hasJar"] or not v["hasJson"]:
            continue
        try:
            flat = versions.flatten(root, v["id"])
            acc = {"type": "offline", "name": "Steve", "uuid": "0" * 32, "accessToken": "0"}
            cmd, info = launch.build_command(root, v["id"], cfg, acc,
                                             launch.pick_java(st["javas"], v["javaMajor"] or 8)["path"]
                                             if st["javas"] else "java.exe")
            print(f"  {v['id']}: {len(cmd)} 参数, mainClass={info['mainClass']}, 依赖 {info['classpathCount']} 个")
            built += 1
        except Exception as e:  # noqa: BLE001
            print(f"  {v['id']}: 构建失败 -> {e}")
            ok = False
        if built >= 3:
            break
    if not built:
        print("  （本机没有可构建的版本，跳过）")

    print("\n== 配置读写 ==")
    c2 = config.patch_config({"windowWidth": 1280})
    print("  windowWidth:", c2["windowWidth"], "| 配置文件:", config.config_path())

    httpd.shutdown()
    print("\n结果:", "PASS" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())