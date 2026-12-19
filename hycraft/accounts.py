# -*- coding: utf-8 -*-
"""账户：离线 / 微软（Live OAuth 授权码）/ LittleSkin（Yggdrasil）。"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import time
import uuid as uuidlib
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlencode

import requests

from . import config

UA = {"User-Agent": "HyCraftLauncher/1.0 (Minecraft Launcher)", "Accept": "application/json"}
TIMEOUT = 20

LITTLESKIN_ROOT = "https://littleskin.cn/api/yggdrasil"
LITTLESKIN_API = "https://littleskin.cn/api/yggdrasil"

# 微软 OAuth（沿用 Minecraft 官方客户端 ID，无需用户申请 Azure 应用）
MS_CLIENT_ID = "00000000402b5328"
MS_REDIRECT_URI = "https://login.live.com/oauth20_desktop.srf"
MS_AUTH_URL = "https://login.live.com/oauth20_authorize.srf"
MS_TOKEN_URL = "https://login.live.com/oauth20_token.srf"

XERR_MSG = {
    "2148916233": "该微软账户还没有 Xbox 档案，请先到 xbox.com 创建角色。",
    "2148916235": "该微软账户所在地区不支持 Xbox Live。",
    "2148916236": "该账户需要完成年龄验证。",
    "2148916237": "该账户需要完成年龄验证。",
    "2148916238": "未成年人账户需要家长在 Microsoft 家庭中允许登录。",
    "2148916227": "该微软账户已被封禁。",
}


def offline_uuid(name: str) -> str:
    """离线模式 UUID（等价 Java 的 UUID.nameUUIDFromBytes）。"""
    h = hashlib.md5(("OfflinePlayer:" + name).encode("utf-8")).digest()
    b = bytearray(h)
    b[6] = (b[6] & 0x0F) | 0x30
    b[8] = (b[8] & 0x3F) | 0x80
    return str(uuidlib.UUID(bytes=bytes(b)))


def new_account_id() -> str:
    return uuidlib.uuid4().hex[:12]


def add_account(acc: Dict[str, Any], select: bool = True) -> Dict[str, Any]:
    data = config.load_accounts()
    acc = dict(acc)
    acc.setdefault("id", new_account_id())
    acc["addedAt"] = config.now_ts()
    lst = [a for a in data["list"] if a.get("id") != acc["id"]]
    # 同类型同名视为更新
    lst = [a for a in lst if not (a.get("type") == acc.get("type") and a.get("name") == acc.get("name"))]
    lst.append(acc)
    data["list"] = lst
    if select:
        data["selected"] = acc["id"]
    config.save_accounts(data)
    return acc


def remove_account(aid: str) -> None:
    data = config.load_accounts()
    data["list"] = [a for a in data["list"] if a.get("id") != aid]
    if data.get("selected") == aid:
        data["selected"] = data["list"][0]["id"] if data["list"] else ""
    config.save_accounts(data)


def select_account(aid: str) -> None:
    data = config.load_accounts()
    if any(a.get("id") == aid for a in data["list"]):
        data["selected"] = aid
        config.save_accounts(data)


def selected_account() -> Optional[Dict[str, Any]]:
    data = config.load_accounts()
    for a in data["list"]:
        if a.get("id") == data.get("selected"):
            return a
    return data["list"][0] if data["list"] else None


def public_account(a: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not a:
        return None
    return {
        "id": a.get("id"),
        "name": a.get("name"),
        "uuid": a.get("uuid", ""),
        "type": a.get("type"),
        "typeLabel": {"offline": "离线登录", "microsoft": "Microsoft 账户",
                      "littleskin": "LittleSkin"}.get(a.get("type"), a.get("type")),
        "avatar": a.get("avatar", ""),
        "skin": a.get("skin", ""),
        "skinModel": a.get("skinModel", "classic"),
        "expires": a.get("expires", 0),
        "yggdrasil": a.get("yggdrasil", ""),
    }


# ------------------------------------------------------------------ 离线
def login_offline(name: str) -> Dict[str, Any]:
    name = (name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", name):
        raise ValueError("离线用户名需为 3-16 位英文、数字或下划线")
    u = offline_uuid(name)
    return add_account({
        "type": "offline", "name": name, "uuid": u.replace("-", ""),
        "accessToken": "0", "avatar": "", "skinModel": "classic",
    })


# ------------------------------------------------------------------ 微软
def ms_auth_url() -> str:
    params = {
        "client_id": MS_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": MS_REDIRECT_URI,
        "scope": "XboxLive.signin offline_access",
    }
    return f"{MS_AUTH_URL}?{urlencode(params)}"


def ms_start(*_args: Any, **_kwargs: Any) -> Dict[str, Any]:
    """返回微软登录页面地址（用户自行在浏览器里完成登录）。"""
    return {"url": ms_auth_url(), "client_id": MS_CLIENT_ID}


def _ms_extract_code(raw: str) -> str:
    """兼容用户粘贴整段回调链接、带 code= 的片段或纯授权码。"""
    s = (raw or "").strip().strip('"').strip("'")
    if not s:
        raise ValueError("请粘贴登录后地址栏里的链接或授权码")
    if "error=" in s and "code=" not in s:
        try:
            qs = parse_qs(s.split("?", 1)[1] if "?" in s else s)
            raise ValueError("微软登录失败：" + (qs.get("error_description") or qs.get("error") or ["未知错误"])[0])
        except ValueError:
            raise
        except Exception:
            raise ValueError("微软登录失败，请重新登录")
    if "code=" in s:
        q = s.split("?", 1)[1] if "?" in s else s
        q = q.split("#", 1)[0]
        vals = parse_qs(q).get("code")
        if vals and vals[0].strip():
            return unquote(vals[0].strip())
        m = re.search(r"(?:^|[?&#])code=([^&#\s]+)", s)
        if m:
            return unquote(m.group(1))
    # 纯 code（常见开头 M.C5... 或 M.R3...）
    return s


def _ms_exchange_code(code: str) -> Dict[str, Any]:
    r = requests.post(
        MS_TOKEN_URL,
        data={
            "client_id": MS_CLIENT_ID,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": MS_REDIRECT_URI,
        },
        headers=UA, timeout=TIMEOUT)
    d = {}
    try:
        d = r.json() if r.content else {}
    except Exception:
        d = {}
    if r.status_code >= 400 or not d.get("access_token"):
        msg = d.get("error_description") or d.get("error") or (r.text[:200] if r.text else f"HTTP {r.status_code}")
        raise ValueError(f"微软授权码换取令牌失败：{msg}")
    return d


def _ms_xbox(ms_access: str) -> Tuple[str, str, str]:
    r = requests.post("https://user.auth.xboxlive.com/user/authenticate", json={
        "Properties": {"AuthMethod": "RPS", "SiteName": "user.auth.xboxlive.com",
                       "RpsTicket": "d=" + ms_access},
        "RelyingParty": "http://auth.xboxlive.com", "TokenType": "JWT",
    }, headers=UA, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise ValueError("Xbox Live 认证失败，请检查网络或账户状态")
    xbl = r.json()
    uhs = xbl["DisplayClaims"]["xui"][0]["uhs"]

    r = requests.post("https://xsts.auth.xboxlive.com/xsts/authorize", json={
        "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl["Token"]]},
        "RelyingParty": "rp://api.minecraftservices.com/", "TokenType": "JWT",
    }, headers=UA, timeout=TIMEOUT)
    if r.status_code == 401:
        try:
            xerr = str(r.json().get("XErr", ""))
        except Exception:
            xerr = ""
        raise ValueError(XERR_MSG.get(xerr, f"XSTS 授权失败（XErr={xerr}）"))
    if r.status_code >= 400:
        raise ValueError("XSTS 授权失败")
    xsts = r.json()
    return xsts["Token"], uhs, xsts["DisplayClaims"]["xui"][0].get("uhs", uhs)


def _ms_minecraft(xsts_token: str, uhs: str) -> Dict[str, Any]:
    r = requests.post("https://api.minecraftservices.com/authentication/login_with_xbox",
                      json={"identityToken": f"XBL3.0 x={uhs};{xsts_token}"},
                      headers=UA, timeout=TIMEOUT)
    if r.status_code == 403:
        raise ValueError("该账户没有 Minecraft: Java 版的所有权")
    if r.status_code >= 400:
        raise ValueError(f"Minecraft 服务认证失败：{r.status_code}")
    return r.json()


def _ms_profile(token: str) -> Dict[str, Any]:
    r = requests.get("https://api.minecraftservices.com/minecraft/profile",
                     headers={**UA, "Authorization": "Bearer " + token}, timeout=TIMEOUT)
    if r.status_code == 404:
        raise ValueError("该账户没有创建 Minecraft 档案（未购买游戏）")
    if r.status_code >= 400:
        raise ValueError("获取 Minecraft 档案失败")
    return r.json()


def ms_finish_code(raw_code: str) -> Dict[str, Any]:
    """用授权码 / 完整回调链接完成微软正版登录。"""
    code = _ms_extract_code(raw_code)
    tok = _ms_exchange_code(code)
    xsts, uhs, _ = _ms_xbox(tok["access_token"])
    mc = _ms_minecraft(xsts, uhs)
    if not mc.get("access_token"):
        raise ValueError("Minecraft 服务未返回访问令牌")
    prof = _ms_profile(mc["access_token"])
    uid = prof.get("id", "")
    skins = prof.get("skins") or []
    acc = add_account({
        "type": "microsoft", "name": prof.get("name", ""), "uuid": uid,
        "accessToken": mc["access_token"],
        "refreshToken": tok.get("refresh_token", ""),
        "clientId": MS_CLIENT_ID,
        "expires": config.now_ts() + int(mc.get("expires_in", 86400)) - 120,
        "avatar": f"https://mc-heads.net/avatar/{uid}/64",
        "skin": (skins[0].get("url", "") if skins else ""),
        "skinModel": "slim" if any(s.get("state") == "ACTIVE" and s.get("variant") == "SLIM"
                                   for s in skins) else "classic",
    })
    return {"status": "ok", "account": public_account(acc)}


def ms_refresh(acc: Dict[str, Any]) -> Dict[str, Any]:
    rt = acc.get("refreshToken") or ""
    if not rt:
        raise ValueError("微软登录已过期，请重新登录")
    r = requests.post(MS_TOKEN_URL, data={
        "client_id": MS_CLIENT_ID,
        "grant_type": "refresh_token",
        "refresh_token": rt,
        "scope": "XboxLive.signin offline_access",
    }, headers=UA, timeout=TIMEOUT)
    if r.status_code >= 400:
        # 部分旧令牌只接受基础参数，去掉 scope/redirect 再试一次
        r = requests.post(MS_TOKEN_URL, data={
            "client_id": MS_CLIENT_ID, "grant_type": "refresh_token",
            "redirect_uri": MS_REDIRECT_URI, "refresh_token": rt,
        }, headers=UA, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise ValueError("微软登录已过期，请重新登录（账户 → 添加账户 → Microsoft）")
    tok = r.json()
    xsts, uhs, _ = _ms_xbox(tok["access_token"])
    mc = _ms_minecraft(xsts, uhs)
    prof = _ms_profile(mc["access_token"]) if mc.get("access_token") else {}
    acc = dict(acc)
    acc["accessToken"] = mc.get("access_token", "")
    acc["refreshToken"] = tok.get("refresh_token", rt)
    acc["clientId"] = MS_CLIENT_ID
    acc["expires"] = config.now_ts() + int(mc.get("expires_in", 86400)) - 120
    if prof:
        acc["name"] = prof.get("name", acc.get("name"))
        acc["uuid"] = prof.get("id", acc.get("uuid"))
        acc["avatar"] = f"https://mc-heads.net/avatar/{acc['uuid']}/64"
    add_account(acc)
    return acc


# ------------------------------------------------------------------ LittleSkin
def login_littleskin(email: str, password: str) -> Dict[str, Any]:
    if not email or not password:
        raise ValueError("请输入 LittleSkin 邮箱与密码")
    client_token = uuidlib.uuid4().hex
    try:
        r = requests.post(f"{LITTLESKIN_API}/authserver/authenticate", json={
            "username": email, "password": password, "clientToken": client_token,
            "agent": {"name": "Minecraft", "version": 1}, "requestUser": False,
        }, headers=UA, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ValueError(f"无法连接 LittleSkin：{e}")
    if r.status_code == 403:
        raise ValueError("邮箱或密码错误")
    if r.status_code >= 400:
        try:
            msg = r.json().get("errorMessage") or r.text
        except Exception:
            msg = r.text
        raise ValueError(f"LittleSkin 登录失败：{msg[:120]}")
    d = r.json()
    prof = d.get("selectedProfile") or (d.get("availableProfiles") or [{}])[0]
    if not prof.get("id"):
        raise ValueError("该 LittleSkin 账户还没有角色，请先在官网创建角色")
    acc = {
        "type": "littleskin", "name": prof.get("name", email), "uuid": prof.get("id", ""),
        "accessToken": d.get("accessToken", ""),
        "clientToken": d.get("clientToken", client_token),
        "yggdrasil": LITTLESKIN_ROOT,
        "avatar": f"https://littleskin.cn/avatar/player/{prof.get('name','')}",
        "skinModel": "classic",
        "expires": config.now_ts() + 86400 * 7,
    }
    acc["skinModel"], acc["skin"] = _littleskin_profile(acc)
    return add_account(acc)


def _littleskin_profile(acc: Dict[str, Any]) -> Tuple[str, str]:
    """返回 (皮肤模型, 皮肤贴图 URL)。"""
    try:
        r = requests.get(
            f"{LITTLESKIN_API}/sessionserver/session/minecraft/profile/{acc['uuid']}",
            headers=UA, timeout=8)
        if r.status_code >= 400:
            return "classic", ""
        for p in r.json().get("properties", []):
            if p.get("name") == "textures":
                raw = base64.b64decode(p.get("value", "")).decode("utf-8", "ignore")
                d = json.loads(raw)
                skins = (d.get("textures") or {}).get("SKIN") or {}
                url = skins.get("url", "")
                model = "slim" if (skins.get("metadata") or {}).get("model") == "slim" else "classic"
                return model, url
    except Exception:
        pass
    return "classic", ""


def _littleskin_skin_model(acc: Dict[str, Any]) -> str:
    return _littleskin_profile(acc)[0]


def littleskin_refresh(acc: Dict[str, Any]) -> Dict[str, Any]:
    try:
        r = requests.post(f"{LITTLESKIN_API}/authserver/refresh", json={
            "accessToken": acc.get("accessToken", ""),
            "clientToken": acc.get("clientToken", ""),
        }, headers=UA, timeout=TIMEOUT)
        if r.status_code < 400:
            d = r.json()
            acc = dict(acc)
            acc["accessToken"] = d.get("accessToken", acc.get("accessToken"))
            acc["expires"] = config.now_ts() + 86400 * 7
            add_account(acc)
    except Exception:
        pass
    return acc


def ensure_valid(acc: Dict[str, Any]) -> Dict[str, Any]:
    """启动前确保 accessToken 可用。"""
    if not acc:
        raise ValueError("请先添加一个账户")
    t = acc.get("type")
    if t == "offline":
        return acc
    if t == "microsoft" and acc.get("expires", 0) < config.now_ts():
        return ms_refresh(acc)
    if t == "littleskin":
        if not acc.get("skin"):
            backfill_skin(acc)
        if acc.get("expires", 0) < config.now_ts():
            return littleskin_refresh(acc)
    return acc


def backfill_skin(acc: Dict[str, Any]) -> Dict[str, Any]:
    """补全皮肤贴图地址（老账户 / 首次登录没取到时）。"""
    try:
        model, skin = _littleskin_profile(acc)
        if skin:
            acc = dict(acc)
            acc["skin"] = skin
            acc["skinModel"] = model
            add_account(acc)
    except Exception:
        pass
    return acc