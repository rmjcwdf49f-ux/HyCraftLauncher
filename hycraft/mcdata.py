# -*- coding: utf-8 -*-
"""Minecraft 本地数据：世界列表（saves/*/level.dat）与服务器列表（servers.dat）。

不依赖第三方 NBT 库，自带一个小型 Big-Endian NBT 读写器，用于原样保留 servers.dat
里已有服务器的图标等附加字段。
"""
from __future__ import annotations

import base64
import gzip
import os
import struct
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12


class Tag:
    __slots__ = ("type", "value")

    def __init__(self, tag_type: int, value: Any):
        self.type = tag_type
        self.value = value

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"Tag({self.type}, {self.value!r})"


def _read_exact(f, n: int) -> bytes:
    data = f.read(n)
    if len(data) != n:
        raise ValueError("NBT 数据不完整")
    return data


def _read_payload(f, tag_type: int) -> Any:
    if tag_type == TAG_BYTE:
        return struct.unpack(">b", _read_exact(f, 1))[0]
    if tag_type == TAG_SHORT:
        return struct.unpack(">h", _read_exact(f, 2))[0]
    if tag_type == TAG_INT:
        return struct.unpack(">i", _read_exact(f, 4))[0]
    if tag_type == TAG_LONG:
        return struct.unpack(">q", _read_exact(f, 8))[0]
    if tag_type == TAG_FLOAT:
        return struct.unpack(">f", _read_exact(f, 4))[0]
    if tag_type == TAG_DOUBLE:
        return struct.unpack(">d", _read_exact(f, 8))[0]
    if tag_type == TAG_BYTE_ARRAY:
        n = struct.unpack(">i", _read_exact(f, 4))[0]
        if n < 0 or n > 64 * 1024 * 1024:
            raise ValueError("NBT 字节数组长度异常")
        return _read_exact(f, n)
    if tag_type == TAG_STRING:
        n = struct.unpack(">H", _read_exact(f, 2))[0]
        return _read_exact(f, n).decode("utf-8", "replace")
    if tag_type == TAG_LIST:
        elem_type = struct.unpack(">b", _read_exact(f, 1))[0]
        n = struct.unpack(">i", _read_exact(f, 4))[0]
        if n < 0 or n > 2_000_000:
            raise ValueError("NBT 列表长度异常")
        items: List[Tag] = []
        for _ in range(n):
            items.append(Tag(elem_type, _read_payload(f, elem_type)))
        return (elem_type, items)
    if tag_type == TAG_COMPOUND:
        out: Dict[str, Tag] = {}
        while True:
            t = struct.unpack(">b", _read_exact(f, 1))[0]
            if t == TAG_END:
                break
            n = struct.unpack(">H", _read_exact(f, 2))[0]
            name = _read_exact(f, n).decode("utf-8", "replace")
            out[name] = Tag(t, _read_payload(f, t))
        return out
    if tag_type == TAG_INT_ARRAY:
        n = struct.unpack(">i", _read_exact(f, 4))[0]
        if n < 0 or n > 16_000_000:
            raise ValueError("NBT 整型数组长度异常")
        return list(struct.unpack(f">{n}i", _read_exact(f, 4 * n))) if n else []
    if tag_type == TAG_LONG_ARRAY:
        n = struct.unpack(">i", _read_exact(f, 4))[0]
        if n < 0 or n > 8_000_000:
            raise ValueError("NBT 长整型数组长度异常")
        return list(struct.unpack(f">{n}q", _read_exact(f, 8 * n))) if n else []
    raise ValueError(f"未知 NBT 标签类型：{tag_type}")


def _write_payload(f, tag_type: int, value: Any) -> None:
    if tag_type == TAG_BYTE:
        f.write(struct.pack(">b", int(value)))
    elif tag_type == TAG_SHORT:
        f.write(struct.pack(">h", int(value)))
    elif tag_type == TAG_INT:
        f.write(struct.pack(">i", int(value)))
    elif tag_type == TAG_LONG:
        f.write(struct.pack(">q", int(value)))
    elif tag_type == TAG_FLOAT:
        f.write(struct.pack(">f", float(value)))
    elif tag_type == TAG_DOUBLE:
        f.write(struct.pack(">d", float(value)))
    elif tag_type == TAG_BYTE_ARRAY:
        raw = bytes(value)
        f.write(struct.pack(">i", len(raw)))
        f.write(raw)
    elif tag_type == TAG_STRING:
        raw = str(value).encode("utf-8")
        if len(raw) > 65535:
            raw = raw[:65535]
        f.write(struct.pack(">H", len(raw)))
        f.write(raw)
    elif tag_type == TAG_LIST:
        elem_type, items = value
        f.write(struct.pack(">bi", int(elem_type), len(items)))
        for item in items:
            _write_payload(f, elem_type, item.value if isinstance(item, Tag) else item)
    elif tag_type == TAG_COMPOUND:
        for name, tag in value.items():
            f.write(struct.pack(">b", tag.type))
            raw = str(name).encode("utf-8")
            f.write(struct.pack(">H", len(raw)))
            f.write(raw)
            _write_payload(f, tag.type, tag.value)
        f.write(struct.pack(">b", TAG_END))
    elif tag_type == TAG_INT_ARRAY:
        vals = list(value)
        f.write(struct.pack(">i", len(vals)))
        if vals:
            f.write(struct.pack(f">{len(vals)}i", *[int(x) for x in vals]))
    elif tag_type == TAG_LONG_ARRAY:
        vals = list(value)
        f.write(struct.pack(">i", len(vals)))
        if vals:
            f.write(struct.pack(f">{len(vals)}q", *[int(x) for x in vals]))
    else:
        raise ValueError(f"无法写入 NBT 标签类型：{tag_type}")


def read_nbt_file(path: Path) -> Tag:
    path = Path(path)
    opener = gzip.open if path.suffix.lower() == ".dat" or _is_gzip(path) else open
    try:
        with opener(path, "rb") as f:
            tag_type = struct.unpack(">b", _read_exact(f, 1))[0]
            if tag_type != TAG_COMPOUND:
                raise ValueError("NBT 根标签不是 Compound")
            n = struct.unpack(">H", _read_exact(f, 2))[0]
            name = _read_exact(f, n).decode("utf-8", "replace")
            return Tag(TAG_COMPOUND, _read_payload(f, TAG_COMPOUND))
    except gzip.BadGzipFile:
        # 少数文件可能没压缩，回退按未压缩读取
        with open(path, "rb") as f:
            tag_type = struct.unpack(">b", _read_exact(f, 1))[0]
            if tag_type != TAG_COMPOUND:
                raise ValueError("NBT 根标签不是 Compound")
            n = struct.unpack(">H", _read_exact(f, 2))[0]
            _read_exact(f, n)
            return Tag(TAG_COMPOUND, _read_payload(f, TAG_COMPOUND))


def _is_gzip(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"\x1f\x8b"
    except Exception:
        return False


def write_nbt_gzip(path: Path, root: Tag) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wb") as f:
        f.write(struct.pack(">b", TAG_COMPOUND))
        f.write(struct.pack(">H", 0))
        _write_payload(f, TAG_COMPOUND, root.value)
    os.replace(tmp, path)


def _py(tag: Any) -> Any:
    if not isinstance(tag, Tag):
        return tag
    if tag.type == TAG_COMPOUND:
        return {k: _py(v) for k, v in tag.value.items()}
    if tag.type == TAG_LIST:
        return [_py(x) for x in tag.value[1]]
    if tag.type in (TAG_BYTE, TAG_BYTE_ARRAY):
        return tag.value
    return tag.value


def _get(tag: Tag | None, *names: str, default: Any = None) -> Any:
    cur = tag
    for name in names:
        if not isinstance(cur, Tag) or cur.type != TAG_COMPOUND:
            return default
        cur = cur.value.get(name)
        if cur is None:
            return default
    return cur.value if isinstance(cur, Tag) else default


# ------------------------------------------------------------------ 世界
GAMETYPE_CN = {0: "生存", 1: "创造", 2: "冒险", 3: "旁观"}


def list_worlds(game_dir: Path) -> List[Dict[str, Any]]:
    saves = Path(game_dir) / "saves"
    out: List[Dict[str, Any]] = []
    if not saves.is_dir():
        return out
    try:
        dirs = [p for p in saves.iterdir() if p.is_dir()]
    except Exception:
        return out
    for d in dirs:
        name = d.name
        last_played = 0
        game_type = -1
        hardcore = False
        version_name = ""
        lvl = d / "level.dat"
        if lvl.is_file():
            try:
                root = read_nbt_file(lvl)
                data = root.value.get("Data") if root.type == TAG_COMPOUND else None
                if isinstance(data, Tag) and data.type == TAG_COMPOUND:
                    lm = data.value.get("LevelName")
                    if isinstance(lm, Tag) and lm.type == TAG_STRING and str(lm.value).strip():
                        name = str(lm.value)
                    lp = data.value.get("LastPlayed")
                    if isinstance(lp, Tag) and lp.type == TAG_LONG:
                        last_played = int(lp.value)
                    gt = data.value.get("GameType")
                    if isinstance(gt, Tag) and gt.type in (TAG_INT, TAG_BYTE):
                        game_type = int(gt.value)
                    hc = data.value.get("hardcore")
                    if isinstance(hc, Tag) and hc.type == TAG_BYTE:
                        hardcore = bool(hc.value)
                    ver = data.value.get("Version")
                    if isinstance(ver, Tag) and ver.type == TAG_COMPOUND:
                        vn = ver.value.get("Name")
                        if isinstance(vn, Tag) and vn.type == TAG_STRING:
                            version_name = str(vn.value)
            except Exception:
                pass
        out.append({
            "id": d.name,
            "folder": d.name,
            "name": name,
            "lastPlayed": last_played,
            "gameType": game_type,
            "gameTypeLabel": GAMETYPE_CN.get(game_type, "未知"),
            "hardcore": hardcore,
            "version": version_name,
            "path": str(d),
        })
    out.sort(key=lambda x: (-int(x.get("lastPlayed") or 0), str(x.get("name", "")).lower()))
    return out


# ------------------------------------------------------------------ 服务器
def _servers_root(path: Path) -> Tag:
    if path.is_file():
        try:
            root = read_nbt_file(path)
            if root.type == TAG_COMPOUND and isinstance(root.value.get("servers"), Tag):
                lst = root.value["servers"]
                if lst.type == TAG_LIST:
                    return root
        except Exception:
            pass
    return Tag(TAG_COMPOUND, {
        "servers": Tag(TAG_LIST, (TAG_COMPOUND, [])),
    })


def list_servers(game_dir: Path) -> List[Dict[str, Any]]:
    path = Path(game_dir) / "servers.dat"
    out: List[Dict[str, Any]] = []
    if not path.is_file():
        return out
    try:
        root = _servers_root(path)
    except Exception:
        return out
    lst = root.value.get("servers")
    if not isinstance(lst, Tag) or lst.type != TAG_LIST:
        return out
    for i, item in enumerate(lst.value[1]):
        if not isinstance(item, Tag) or item.type != TAG_COMPOUND:
            continue
        comp = item.value
        ip = comp.get("ip")
        name = comp.get("name")
        icon = comp.get("icon")
        addr = str(ip.value) if isinstance(ip, Tag) and ip.type == TAG_STRING else ""
        sname = str(name.value) if isinstance(name, Tag) and name.type == TAG_STRING else addr
        has_icon = isinstance(icon, Tag) and icon.type == TAG_STRING and bool(str(icon.value).strip())
        out.append({"index": i, "name": sname, "ip": addr, "hasIcon": has_icon})
    return out


def add_server(game_dir: Path, name: str, address: str) -> Dict[str, Any]:
    name = (name or "").strip()
    address = (address or "").strip()
    if not address:
        raise ValueError("请填写服务器地址")
    for prefix in ("minecraft://", "http://", "https://"):
        if address.lower().startswith(prefix):
            address = address[len(prefix):]
    address = address.strip().strip("/")
    if not address or any(ch.isspace() for ch in address):
        raise ValueError("服务器地址格式不正确，例如 play.example.com 或 127.0.0.1:25565")
    if not name:
        name = address
    path = Path(game_dir) / "servers.dat"
    root = _servers_root(path)
    lst = root.value["servers"]
    elem_type, items = lst.value
    updated = False
    for item in items:
        if not isinstance(item, Tag) or item.type != TAG_COMPOUND:
            continue
        comp = item.value
        ip_tag = comp.get("ip")
        if isinstance(ip_tag, Tag) and ip_tag.type == TAG_STRING and str(ip_tag.value).lower() == address.lower():
            comp["name"] = Tag(TAG_STRING, name)
            updated = True
            break
    if not updated:
        items.append(Tag(TAG_COMPOUND, {
            "name": Tag(TAG_STRING, name),
            "ip": Tag(TAG_STRING, address),
            "acceptTextures": Tag(TAG_BYTE, 1),
        }))
        lst.value = (elem_type if elem_type == TAG_COMPOUND else TAG_COMPOUND, items)
    try:
        if path.is_file():
            backup = path.with_suffix(".dat.bak")
            if not backup.exists():
                backup.write_bytes(path.read_bytes())
    except Exception:
        pass
    write_nbt_gzip(path, root)
    return {"ok": True, "updated": updated, "servers": list_servers(game_dir)}
