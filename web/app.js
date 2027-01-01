/* ============================================================
   HyCraft Launcher - 前端逻辑
   ============================================================ */
const TOKEN = "__HY_TOKEN__";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(method, params = {}) {
  const res = await fetch("/api/" + method, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Hy-Token": TOKEN },
    body: JSON.stringify(params || {}),
  });
  let data;
  try { data = await res.json(); } catch (e) { throw new Error("服务无响应（" + res.status + "）"); }
  if (!data.ok) throw new Error(data.error || "操作失败");
  return data;
}

const S = {
  cfg: {}, versions: [], selected: localStorage.getItem("hy.version") || "",
  accounts: [], account: null, javas: [], ram: 8192, bedrock: null,
  manifest: null, dlType: "release", dlQuery: "", dlSource: "official",
  dlInstallRoot: localStorage.getItem("hy.dlInstallRoot") || "",
  modSource: "modrinth", modCat: "", modOffset: 0, modHits: [], modQuery: "", modSelId: "",
  rpSource: "modrinth", rpKind: "rp", rpCat: "", rpOffset: 0, rpHits: [], rpQuery: "", rpSelId: "",
  installed: null, view: "launch", launchTimer: null, lastLaunchRunning: false,
  launchInstances: [], logIid: 0, launchSig: "", logTabsSig: "", _notifiedExit: {},
  wsData: null, wsTab: "worlds", wsLoadError: "",
  verQuery: "", mcFolders: [], foldedGroups: (() => { try { return JSON.parse(localStorage.getItem("hy.collapsedFolders") || "{}"); } catch (e) { return {}; } })(),
  themes: [], folders: [],
};

const LOADER_COLOR = { Fabric: "#c9a227", Forge: "#6b7d8f", NeoForge: "#b5651d", Quilt: "#9b59b6", OptiFine: "#4a90d9", Vanilla: "#5dbb3f", "反编译": "#8e6bc9", "未知": "#7a8699", "继承": "#7a8699" };

/* ============================================================ 像素绘制 */
function paint(cv, size, fn) {
  cv.width = size; cv.height = size;
  const c = cv.getContext("2d");
  c.imageSmoothingEnabled = false;
  const put = (x, y, w, h, color) => { c.fillStyle = color; c.fillRect(x, y, w, h); };
  fn(put, size, c);
}

function drawLogo(cv) {
  paint(cv, 16, (put) => {
    put(0, 0, 16, 5, "#3f8f2c");
    for (let x = 0; x < 16; x += 2) put(x, 2 + (x % 4 === 0 ? 0 : 1), 1, 2, "#63c243");
    put(0, 5, 16, 11, "#8a5a33");
    put(1, 7, 3, 2, "#6d4526"); put(9, 9, 4, 2, "#6d4526");
    put(5, 11, 2, 2, "#9c6b41"); put(12, 6, 3, 3, "#9c6b41");
    put(2, 13, 2, 2, "#6d4526");
    // 高光
    put(0, 5, 16, 1, "#a9784a");
  });
}

function drawBlockIcon(cv, kind) {
  paint(cv, 16, (put) => {
    if (kind === "anvil") {
      put(3, 2, 10, 3, "#5c6672");
      put(4, 2, 8, 1, "#8d99a7");
      put(6, 5, 4, 3, "#4a545f");
      put(2, 8, 12, 3, "#6d7885");
      put(4, 11, 8, 3, "#59636e");
      put(3, 14, 10, 2, "#3d4550");
    } else if (kind === "fabric") {
      put(1, 2, 14, 12, "#b98e5b");
      for (let i = 0; i < 6; i++) { put(2 + i * 2, 3, 1, 10, "#8d6a3f"); }
      for (let i = 0; i < 4; i++) { put(2, 4 + i * 3, 12, 1, "#d8b184"); }
      put(6, 6, 4, 4, "#5dbb3f");
    } else if (kind === "optifine") {
      put(7, 1, 2, 2, "#bfe4ff");
      put(5, 3, 6, 2, "#8fd0ff");
      put(3, 5, 10, 5, "#4aa3e8");
      put(5, 10, 6, 3, "#2d7bb8");
      put(6, 13, 4, 2, "#1f5f91");
      put(6, 4, 2, 3, "#d9f2ff");
    } else if (kind === "bedrock") {
      put(1, 1, 14, 14, "#2f3339");
      const dots = [[2, 3], [6, 2], [11, 4], [4, 7], [9, 8], [13, 11], [3, 12], [7, 13], [12, 6]];
      dots.forEach(([x, y]) => put(x, y, 2, 2, "#565d66"));
      put(5, 5, 3, 3, "#1c1f24");
    } else {
      put(0, 0, 16, 5, "#3f8f2c");
      for (let x = 0; x < 16; x += 2) put(x, 2 + (x % 4 === 0 ? 0 : 1), 1, 2, "#63c243");
      put(0, 5, 16, 11, "#8a5a33");
      put(1, 7, 3, 2, "#6d4526"); put(9, 9, 4, 2, "#6d4526");
      put(5, 11, 2, 2, "#9c6b41"); put(12, 6, 3, 3, "#9c6b41");
      put(0, 5, 16, 1, "#a9784a");
    }
  });
}

function hashStr(s) {
  let h = 2166136261;
  for (let i = 0; i < (s || "").length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return Math.abs(h);
}

function drawProceduralAvatar(c, name) {
  const h = hashStr(name || "steve");
  const skins = ["#e8b48c", "#d99e6e", "#b97b4e", "#f0c8a0", "#8d5a3b"];
  const hairs = ["#3b2a1d", "#6b4a2a", "#1f1a16", "#9a6b3a", "#4a3b2f"];
  const skin = skins[h % skins.length];
  const hair = hairs[(h >> 3) % hairs.length];
  const shirt = ["#3f8f2c", "#2f6fd0", "#d9433f", "#8b5cf6", "#d9a520"][(h >> 6) % 5];
  const tmp = document.createElement("canvas");
  tmp.width = 8; tmp.height = 8;
  const t = tmp.getContext("2d");
  const put = (x, y, w, hh, color) => { t.fillStyle = color; t.fillRect(x, y, w, hh); };
  put(0, 0, 8, 8, skin);
  put(0, 0, 8, 2, hair);
  put(0, 2, 1, 2, hair); put(7, 2, 1, 2, hair);
  put(2, 3, 1, 1, "#ffffff"); put(3, 3, 1, 1, "#2b2b2b");
  put(5, 3, 1, 1, "#2b2b2b"); put(6, 3, 1, 1, "#ffffff");
  put(3, 6, 2, 1, "#8a5a4a");
  put(2, 7, 4, 1, shirt);
  const ctx = c.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  ctx.clearRect(0, 0, c.width, c.height);
  ctx.drawImage(tmp, 0, 0, c.width, c.height);
  c.dataset.procedural = "1";
}

function renderAvatar(host, account, size = 64) {
  if (!host) return;
  host.innerHTML = "";
  const cv = document.createElement("canvas");
  cv.width = size; cv.height = size;
  host.appendChild(cv);
  const acc = account || {};
  const uname = acc.name || "Steve";
  /* 先用确定可用的像素头像打底，网络失败也不会开天窗 */
  drawProceduralAvatar(cv, uname);
  if (!acc.skin) return;

  /* 有皮肤贴图时按 MC 规则裁出头（脸 8,8 + 帽子层 40,8） */
  const ctx = cv.getContext("2d");
  const img = new Image();
  img.referrerPolicy = "no-referrer";
  img.onload = () => {
    const s = img.naturalWidth / 64;
    if (!(s > 0) || img.naturalWidth % 64 !== 0 || img.naturalHeight < 32) return;
    ctx.imageSmoothingEnabled = false;
    ctx.clearRect(0, 0, size, size);
    ctx.drawImage(img, 8 * s, 8 * s, 8 * s, 8 * s, 0, 0, size, size);
    ctx.drawImage(img, 40 * s, 8 * s, 8 * s, 8 * s, 0, 0, size, size);
  };
  img.src = acc.skin;
}

/* ============================================================ 主题 */
let eggActive = false;
let eggTimer = null;
let eggThemeIds = [];

function systemDark() { return window.matchMedia("(prefers-color-scheme: dark)").matches; }

function applyTheme(cfg) {
  if (eggActive) return;
  const root = document.documentElement;
  root.dataset.theme = cfg.theme || "classic";
  const mode = cfg.appearance || "system";
  root.dataset.mode = mode === "system" ? (systemDark() ? "dark" : "light") : mode;
}

window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if ((S.cfg.appearance || "system") === "system") applyTheme(S.cfg);
});

/* ============================================================ 状态 */
async function refreshState() {
  const st = await api("state");
  S.cfg = st.config; S.versions = st.versions; S.accounts = st.accounts;
  S.account = st.account; S.javas = st.javas; S.ram = st.ram;
  S.bedrock = st.bedrock; S.themes = st.themes; S.folders = st.folders;
  S.mcFolder = st.mcFolder; S.mcFolders = st.mcFolders || []; S.launch = st.launch;
  S.launchInstances = (st.launch && st.launch.instances) || S.launchInstances || [];
  applyTheme(S.cfg);
  renderAll();
  return st;
}

function renderAll() {
  renderChips();
  renderVersions();
  renderAccount();
  renderSelection();
  renderVersionSettings();
  renderThemeTiles();
  renderAppearance();
  renderQuickSettings();
  renderModsTarget();
  renderRpTarget();
  renderInstalledSide();
  renderDownloadTarget();
  renderWsPanel();
}

function renderChips() {
  $("#mcFolderText").textContent = (S.mcFolder || ".minecraft").split("\\").filter(Boolean).pop() || ".minecraft";
  $("#chipFolder").title = S.mcFolder || "";
  const java = (S.javas && S.javas[0]) ? `Java ${S.javas[0].major || "?"}` : "未检测到 Java";
  const mem = S.cfg.memoryMode === "custom" ? `${S.cfg.memoryMB} MB` : `自动 (${Math.max(2048, Math.min(8192, Math.floor(S.ram * 0.45 / 512) * 512))} MB)`;
  $("#runtimeText").textContent = `${java} · ${mem}`;
  $("#chipRuntime").title = `物理内存 ${S.ram} MB，已检测 ${S.javas.length} 个 Java`;
  $("#versionCount").textContent = `${S.versions.length} 个 Java 版本`;
}

/* ============================================================ 版本列表 */
function currentVersion() { return S.versions.find((v) => (v.key || v.id) === S.selected) || null; }

function normRootPath(p) {
  return String(p || "").replace(/\//g, "\\").replace(/\\+$/g, "").toLowerCase();
}

function instanceMatchesVersion(inst, v) {
  if (!inst || !v) return false;
  if (String(inst.version || "") !== String(v.id || "")) return false;
  const ir = normRootPath(inst.root || "");
  const vr = normRootPath(v.root || "");
  if (!ir || !vr) return true;
  return ir === vr;
}

function runningInstancesForVersion(v) {
  if (!v) return [];
  return (S.launchInstances || []).filter((x) => x && x.running && instanceMatchesVersion(x, v));
}

function renderVersionsKeepScroll() {
  const el = $("#versionList");
  const top = el ? el.scrollTop : 0;
  renderVersions();
  if (el) el.scrollTop = top;
}

function rootLabel(root) {
  if (!root) return ".minecraft";
  const parts = String(root).replace(/[\\/]+$/, "").split(/[\\/]+/);
  const name = parts[parts.length - 1] || root;
  const parent = parts[parts.length - 2] || "";
  return parent ? `${parent}\\${name}` : name;
}

function toggleVersionGroup(root) {
  S.foldedGroups = S.foldedGroups || {};
  S.foldedGroups[root] = !S.foldedGroups[root];
  try { localStorage.setItem("hy.collapsedFolders", JSON.stringify(S.foldedGroups)); } catch (e) { /* ignore */ }
  renderVersions();
}

function versionRow(v) {
  const item = document.createElement("div");
  item.className = "v-item" + ((v.key || v.id) === S.selected ? " active" : "");
  const loaderTag = v.loader && v.loader !== "Vanilla" && v.loader !== "未知" && v.loader !== "继承"
    ? `<span class="tag loader" style="background:${LOADER_COLOR[v.loader] || "var(--accent)"}">${v.loader}${v.loaderVersion ? " " + v.loaderVersion.slice(0, 10) : ""}</span>`
    : `<span class="tag">原版</span>`;
  const runs = v.id === "__bedrock__" ? [] : runningInstancesForVersion(v);
  item.innerHTML = `
    <div class="v-icon"><canvas width="16" height="16"></canvas></div>
    <div class="v-body">
      <div class="v-name">${escapeHtml(v.name)}</div>
      <div class="v-tags">
        ${loaderTag}
        <span class="tag">MC ${escapeHtml(v.mcVersion || v.id)}</span>
        <span class="tag">Java ${v.javaMajor || "?"}</span>
        ${runs.length ? `<span class="tag run">运行中${runs.length > 1 ? " ×" + runs.length : ""}</span>` : ""}
        ${v.needsJar ? '<span class="tag warn">缺 Jar</span>' : ""}
        ${v.mods ? `<span class="tag">${v.mods} 模组</span>` : ""}
      </div>
    </div>
    <div class="v-right"><button class="v-go">启动</button></div>`;
  drawBlockIcon(item.querySelector("canvas"), v.icon || "grass");
  item.onclick = () => selectVersion(v.key || v.id);
  item.ondblclick = () => { selectVersion(v.key || v.id); doLaunch({ relaunch: true }); };
  item.querySelector(".v-go").onclick = (e) => { e.stopPropagation(); selectVersion(v.key || v.id); doLaunch({ relaunch: true }); };
  return item;
}

function renderVersions() {
  const host = $("#versionList");
  host.innerHTML = "";
  const showSnap = S.cfg.showSnapshots !== false;
  const showOld = S.cfg.showOldVersions !== false;

  /* 基岩版入口 */
  const bd = document.createElement("div");
  bd.className = "v-item bedrock-row" + (S.selected === "__bedrock__" ? " active" : "");
  bd.innerHTML = `
    <div class="v-icon"><canvas width="16" height="16"></canvas></div>
    <div class="v-body">
      <div class="v-name">基岩版 · Minecraft for Windows</div>
      <div class="v-tags"><span class="tag bedrock">BEDROCK</span>
        <span class="tag">${S.bedrock && S.bedrock.installed ? "已安装" : "未检测到"}</span>
        <span class="tag">minecraft:// 协议</span></div>
    </div>`;
  drawBlockIcon(bd.querySelector("canvas"), "bedrock");
  bd.onclick = () => selectVersion("__bedrock__");
  bd.ondblclick = () => { selectVersion("__bedrock__"); openBedrockModal(); };
  host.appendChild(bd);

  const q = (S.verQuery || "").trim().toLowerCase();
  const list = S.versions.filter((v) => {
    const t = (v.type || "").toLowerCase();
    if (!showSnap && t === "snapshot") return false;
    if (!showOld && (t === "old_beta" || t === "old_alpha")) return false;
    if (q) {
      const blob = [v.id, v.name, v.mcVersion, v.loader, v.loaderVersion, v.type, rootLabel(v.root)]
        .join(" ").toLowerCase();
      if (!blob.includes(q)) return false;
    }
    return true;
  });

  if (!list.length) {
    const d = document.createElement("div");
    d.className = "list-empty";
    d.innerHTML = q
      ? `没有匹配「${escapeHtml(S.verQuery.trim())}」的版本，换个关键词试试。`
      : "没有找到 Java 版版本。<br>点左上角「导入 .minecraft」选择游戏目录，<br>或到「下载」页安装一个版本。";
    host.appendChild(d);
    return;
  }

  /* 反编译版单独成组；其余版本按所在 .minecraft 文件夹分组（可折叠） */
  const decompList = list.filter((v) => v.loader === "反编译");
  const normalList = list.filter((v) => v.loader !== "反编译");
  const roots = [];
  normalList.forEach((v) => { const r = v.root || ""; if (!roots.includes(r)) roots.push(r); });
  const multi = roots.length > 1 || (S.mcFolders || []).length > 1;
  const groups = [];
  if (decompList.length) {
    groups.push({
      key: "__decompiled__", root: "__decompiled__", label: "反编译版",
      title: "反编译版（libraries / 类目录解包工作区，独立分组）",
      vs: decompList, decomp: true, removable: false,
    });
  }
  roots.forEach((root) => {
    groups.push({
      key: root, root, label: rootLabel(root), title: root || "当前 .minecraft 目录",
      vs: normalList.filter((v) => (v.root || "") === root), decomp: false, removable: multi,
    });
  });
  groups.forEach((g) => {
    const folded = !q && !!(S.foldedGroups && S.foldedGroups[g.key]);
    const group = document.createElement("div");
    group.className = "v-group" + (folded ? " folded" : "") + (g.decomp ? " decompiled-group" : "");
    group.dataset.root = g.key;
    const head = document.createElement("div");
    head.className = "v-group-head";
    head.title = g.title;
    head.innerHTML = `
      <span class="v-folder-arrow">${folded ? "▸" : "▾"}</span>
      <span class="v-folder-ico">${g.decomp
        ? '<svg viewBox="0 0 16 16" shape-rendering="crispEdges"><path d="M2 2h5v5H2zM9 2h5v5H9zM2 9h5v5H2zM9 9h5v5H9z" fill="currentColor"/></svg>'
        : '<svg viewBox="0 0 16 16" shape-rendering="crispEdges"><path d="M1 3h5l1 2h8v9H1z" fill="currentColor"/></svg>'}</span>
      <span class="v-folder-name">${escapeHtml(g.label)}</span>
      ${g.decomp ? '<span class="v-folder-tag decomp">独立分组</span>' : ""}
      <span class="v-folder-count">${g.vs.length}</span>`;
    if (g.removable) {
      const rm = document.createElement("button");
      rm.className = "v-folder-rm";
      rm.textContent = "✕";
      rm.title = "从列表移除此文件夹（不会删除磁盘文件）";
      rm.onclick = async (e) => {
        e.stopPropagation();
        try { await api("folder.remove", { root: g.root }); await refreshState(); toast("已从列表移除该文件夹", "ok"); }
        catch (err) { toast(err.message, "err"); }
      };
      head.appendChild(rm);
    }
    head.onclick = () => toggleVersionGroup(g.key);
    group.appendChild(head);
    if (!folded) {
      const body = document.createElement("div");
      body.className = "v-group-body";
      g.vs.forEach((v) => body.appendChild(versionRow(v)));
      group.appendChild(body);
    }
    host.appendChild(group);
  });
}

function selectVersion(id) {
  S.selected = id;
  localStorage.setItem("hy.version", id);
  renderVersions();
  renderSelection();
  renderVersionSettings();
  S.wsData = null;
  loadVersionData();
  renderModsTarget();
  renderRpTarget();
  if (S.view === "mods") { S.modOffset = 0; loadInstalled(); loadMods(); }
  if (S.view === "rp") { S.rpOffset = 0; loadInstalledRp(); loadRps(); }
}

function renderSelection() {
  const isBedrock = S.selected === "__bedrock__";
  const v = currentVersion();
  const nameEl = $("#selName"), tagsEl = $("#selTags"), gridEl = $("#selGrid"), iconEl = $("#selIcon");
  iconEl.innerHTML = "";
  const cv = document.createElement("canvas");
  cv.width = 16; cv.height = 16;
  iconEl.appendChild(cv);

  if (isBedrock) {
    drawBlockIcon(cv, "bedrock");
    nameEl.textContent = "基岩版（Bedrock）";
    tagsEl.innerHTML = `<span class="tag bedrock">BEDROCK</span>
      <span class="tag">${S.bedrock && S.bedrock.installed ? "已安装" : "未检测到安装"}</span>
      <span class="tag">URI 协议启动</span>`;
    gridEl.innerHTML = `
      <div class="sel-cell"><div class="k">启动方式</div><div class="v">minecraft://</div></div>
      <div class="sel-cell"><div class="k">模式</div><div class="v">${bedrockModeLabel(S.cfg.bedrockMode)}</div></div>
      <div class="sel-cell"><div class="k">参数</div><div class="v">${escapeHtml(S.cfg.bedrockParams || "—")}</div></div>
      <div class="sel-cell"><div class="k">账户</div><div class="v">Xbox 账户（游戏内）</div></div>`;
    $("#launchLabel").textContent = "启动基岩版";
    $("#launchSub").textContent = "通过专属链接协议唤起";
    const btnB = $("#btnLaunch"); btnB.classList.remove("running"); btnB.disabled = false;
    const btnRelaunchB = $("#btnRelaunch"); if (btnRelaunchB) btnRelaunchB.hidden = true;
    $("#btnVersionSettings").disabled = true;
    return;
  }

  $("#btnVersionSettings").disabled = false;
  if (!v) {
    drawBlockIcon(cv, "grass");
    nameEl.textContent = "未选择版本";
    tagsEl.innerHTML = `<span class="tag">请从左侧列表选择</span>`;
    gridEl.innerHTML = `
      <div class="sel-cell"><div class="k">内存</div><div class="v">跟随全局</div></div>
      <div class="sel-cell"><div class="k">Java</div><div class="v">自动选择</div></div>
      <div class="sel-cell"><div class="k">隔离</div><div class="v">${S.cfg.versionIsolation ? "开启" : "关闭"}</div></div>
      <div class="sel-cell"><div class="k">账户</div><div class="v">${S.account ? escapeHtml(S.account.name) : "未登录"}</div></div>`;
    $("#launchLabel").textContent = "启动游戏";
    $("#launchSub").textContent = "选择版本后可启动";
    const btnN = $("#btnLaunch"); btnN.classList.remove("running"); btnN.disabled = false;
    const btnRelaunchN = $("#btnRelaunch"); if (btnRelaunchN) btnRelaunchN.hidden = true;
    return;
  }

  drawBlockIcon(cv, v.icon || "grass");
  nameEl.textContent = v.name;
  const loaderTag = `<span class="tag loader" style="background:${LOADER_COLOR[v.loader] || "var(--accent)"}">${v.loader === "Vanilla" ? "原版" : v.loader}</span>`;
  tagsEl.innerHTML = `${loaderTag}<span class="tag">MC ${escapeHtml(v.mcVersion || v.id)}</span>
    ${v.needsJar ? '<span class="tag warn">缺 Jar</span>' : ""}`;
  const vset = (S.cfg.versions || {})[v.id] || {};
  const mem = vset.memoryMB ? `${vset.memoryMB} MB` : (S.cfg.memoryMode === "custom" ? `${S.cfg.memoryMB} MB` : "自动");
  const iso = (vset.isolation !== undefined ? vset.isolation : S.cfg.versionIsolation) ? "开启" : "关闭";
  gridEl.innerHTML = `
    <div class="sel-cell"><div class="k">内存</div><div class="v">${mem}</div></div>
    <div class="sel-cell"><div class="k">需要 Java</div><div class="v">Java ${v.javaMajor || "?"}</div></div>
    <div class="sel-cell"><div class="k">版本隔离</div><div class="v">${iso}</div></div>
    <div class="sel-cell"><div class="k">账户</div><div class="v">${S.account ? escapeHtml(S.account.name) : "未登录"}</div></div>
    <div class="sel-cell"><div class="k">模组</div><div class="v">${v.mods || 0} 个</div></div>
    <div class="sel-cell"><div class="k">占用</div><div class="v">${v.sizeMB || 0} MB</div></div>`;
  const runs = runningInstancesForVersion(v);
  const btnLaunch = $("#btnLaunch");
  const btnRelaunch = $("#btnRelaunch");
  if (runs.length) {
    btnLaunch.classList.add("running");
    $("#launchLabel").textContent = "查看日志";
    $("#launchSub").textContent = `运行中 ${runs.length} 个实例 · 点击查看日志`;
    if (btnRelaunch) {
      btnRelaunch.hidden = false;
      btnRelaunch.textContent = runs.length > 1 ? `再次启动（已有 ${runs.length} 个实例）` : "再次启动";
    }
  } else {
    btnLaunch.classList.remove("running");
    $("#launchLabel").textContent = "启动游戏";
    $("#launchSub").textContent = S.account ? `使用 ${S.account.name} 登录` : "未登录账户，将以离线玩家启动";
    if (btnRelaunch) btnRelaunch.hidden = true;
  }
}

function bedrockModeLabel(m) {
  return { normal: "普通启动", editor: "编辑器模式", store: "商店页面", server: "添加并进入服务器", custom: "自定义参数" }[m] || "普通启动";
}

/* ============================================================ 账户 */
function renderAccount() {
  const a = S.account;
  renderAvatar($("#accAvatar"), a, 64);
  renderAvatar($("#railAvatar"), a, 32);
  if (!a) {
    $("#accName").textContent = "未登录";
    $("#accType").textContent = "点击「添加账户」开始";
    $("#accUuid").textContent = "";
    $("#accBadge").textContent = "离线";
    $("#railAccName").textContent = "未登录";
    return;
  }
  $("#accName").textContent = a.name;
  $("#accType").textContent = a.typeLabel || a.type;
  $("#accUuid").textContent = a.uuid ? `UUID ${a.uuid}` : "";
  $("#accBadge").textContent = { offline: "离线", microsoft: "MSA", littleskin: "LS" }[a.type] || "账户";
  $("#railAccName").textContent = a.name;
}

function msgError(id) { const el = $("#" + id); if (el) el.textContent = ""; }

async function openAccountModal(tab = "offline") {
  const accs = S.accounts || [];
  const tabsHtml = `
    <div class="tabs">
      <button class="tab ${tab === "offline" ? "active" : ""}" data-tab="offline">离线登录</button>
      <button class="tab ${tab === "microsoft" ? "active" : ""}" data-tab="microsoft">Microsoft</button>
      <button class="tab ${tab === "littleskin" ? "active" : ""}" data-tab="littleskin">LittleSkin</button>
    </div>`;
  const accList = accs.length ? `
    <div class="field"><label>已保存的账户</label>
      <div class="acc-list" id="accList">
        ${accs.map((x) => `
          <div class="acc-item ${S.account && x.id === S.account.id ? "active" : ""}" data-acc="${x.id}">
            <div class="av" data-av="${x.id}"></div>
            <div class="meta"><b>${escapeHtml(x.name)}</b><span>${escapeHtml(x.typeLabel || x.type)}</span></div>
            <button class="mini-btn" data-del="${x.id}" title="删除">✕</button>
          </div>`).join("")}
      </div>
    </div>` : "";

  let body = tabsHtml + accList + `<div id="accForm"></div>`;
  const m = openModal({ title: "账户", body, footer: `<button class="mc-btn ghost" data-close>关闭</button>`, width: 520 });

  const form = $("#accForm", m);
  const renderForm = (t) => {
    m.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
    if (t === "offline") {
      form.innerHTML = `
        <div class="field"><label>玩家名</label>
          <input id="offName" maxlength="16" placeholder="3-16 位英文、数字或下划线" value="${escapeHtml(localStorage.getItem("hy.offlineName") || "")}">
          <div class="hint">离线登录使用离线 UUID，可进入离线服务器；正版服务器需要微软 / 外置登录。</div></div>
        <button class="mc-btn" id="btnOffline">使用该名称登录</button>`;
      $("#btnOffline", form).onclick = async () => {
        try {
          const name = $("#offName", form).value.trim();
          localStorage.setItem("hy.offlineName", name);
          await api("account.offline", { name });
          toast("已登录：" + name, "ok");
          closeModal(); await refreshState();
        } catch (e) { toast(e.message, "err"); }
      };
    } else if (t === "microsoft") {
      form.innerHTML = `
        <div class="hint-banner">使用 Minecraft 官方客户端 ID 登录 Microsoft 正版账号，<b>无需申请 Azure 应用</b>。<br>
        1. 点「打开微软登录页面」在默认浏览器里登录 Microsoft 账号；<br>
        2. 登录后浏览器会跳到一个空白页，复制地址栏里的<b>整段链接</b>（或 <b>code=</b> 后面的内容）；<br>
        3. 粘贴到下面，点「完成登录」即可。</div>
        <div class="field"><label>登录回调链接 / 授权码</label>
          <input id="msCode" placeholder="粘贴地址栏链接，例如 https://login.live.com/oauth20_desktop.srf?code=..." autocomplete="off" spellcheck="false"></div>
        <div class="native-actions" style="margin-top:2px">
          <button class="mc-btn primary" id="btnMsOpen">打开微软登录页面</button>
          <button class="mc-btn" id="btnMsFinish">完成登录</button>
        </div>
        <div class="hint" id="msMsg" style="margin-top:8px"></div>`;
      const msFinish = async () => {
        const code = $("#msCode", form).value.trim();
        const btn = $("#btnMsFinish", form);
        if (!code) { toast("请粘贴登录后地址栏里的链接或授权码", "err"); return; }
        btn.disabled = true;
        $("#msMsg", form).textContent = "正在验证授权码并获取 Minecraft 档案…";
        try {
          const r = await api("account.ms_finish", { code });
          toast("微软账户登录成功：" + (r.account ? r.account.name : ""), "ok");
          closeModal(); await refreshState();
        } catch (e) {
          $("#msMsg", form).textContent = "登录失败：" + e.message;
          toast("微软登录失败：" + e.message, "err");
        } finally { btn.disabled = false; }
      };
      $("#btnMsOpen", form).onclick = async () => {
        try {
          const r = await api("account.ms_start", {});
          await api("open.url", { url: r.url });
          $("#msMsg", form).textContent = "已打开微软登录页面，登录完成后把跳转地址粘贴到上面。";
        } catch (e) { toast(e.message, "err"); }
      };
      $("#btnMsFinish", form).onclick = msFinish;
      $("#msCode", form).addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); msFinish(); } });
    } else {
      form.innerHTML = `
        <div class="hint-banner">LittleSkin 使用 Yggdrasil 外置登录（https://littleskin.cn）。启动时会自动注入 authlib-injector，皮肤与角色从皮肤站加载。</div>
        <div class="field"><label>邮箱</label><input id="lsEmail" placeholder="you@example.com"></div>
        <div class="field"><label>密码</label><input id="lsPass" type="password" placeholder="LittleSkin 密码"></div>
        <button class="mc-btn" id="btnLs">登录</button>`;
      $("#btnLs", form).onclick = async () => {
        try {
          await api("account.littleskin", { email: $("#lsEmail", form).value.trim(), password: $("#lsPass", form).value });
          toast("LittleSkin 登录成功", "ok");
          closeModal(); await refreshState();
        } catch (e) { toast(e.message, "err"); }
      };
    }
  };
  renderForm(tab);
  m.querySelectorAll(".tab").forEach((b) => (b.onclick = () => renderForm(b.dataset.tab)));

  /* 填充小头像 */
  accs.forEach((x) => {
    const holder = m.querySelector(`[data-av="${x.id}"]`);
    if (holder) renderAvatar(holder, x, 32);
  });
  m.querySelectorAll("[data-acc]").forEach((el) => {
    el.onclick = async (ev) => {
      if (ev.target.dataset.del) return;
      await api("account.select", { id: el.dataset.acc });
      await refreshState(); closeModal();
      toast("已切换账户： " + ($("#accName").textContent || ""), "ok");
    };
  });
  m.querySelectorAll("[data-del]").forEach((el) => {
    el.onclick = async (ev) => {
      ev.stopPropagation();
      await api("account.remove", { id: el.dataset.del });
      await refreshState(); closeModal();
      toast("账户已删除", "ok");
    };
  });
}

/* ============================================================ 启动（支持多开） */
async function doLaunch(opts = {}) {
  const o = opts || {};
  const targetWorld = o.world || "";
  const targetServer = o.server || "";
  const relaunch = !!o.relaunch;
  const targeted = !!(targetWorld || targetServer);
  if (S.selected === "__bedrock__") { openBedrockModal(); return; }
  if (!S.selected) { toast("请先在左侧选择一个版本", "err"); return; }
  if (!S.account) { toast("还没有账户，先添加一个（离线登录即可）", "err"); openAccountModal("offline"); return; }
  const v = currentVersion();
  if (!v) { toast("版本不存在，请重新扫描", "err"); return; }

  const runs = runningInstancesForVersion(v);
  // 当前选中版本已有实例：主按钮=查看日志；再次启动由下面的文字按钮/双击/列表启动触发
  if (!targeted && !relaunch && runs.length) {
    openLogDrawer(runs[runs.length - 1].iid);
    return;
  }
  const btnLaunch = $("#btnLaunch");
  const mainStarting = !targeted && !relaunch && !runs.length;
  if (mainStarting) {
    btnLaunch.disabled = true;
    $("#launchLabel").textContent = "正在启动…";
    $("#launchSub").textContent = "检查依赖库与资源文件";
  }
  try {
    const payload = { id: v.id, root: v.root || "", key: v.key || "" };
    if (targetWorld) payload.world = targetWorld;
    if (targetServer) payload.server = targetServer;
    const r = await api("launch.java", payload);
    api("config.set", { patch: { lastVersion: v.id } }).catch(() => {});
    S.logIid = r.iid || 0;
    S.lastLaunchRunning = true;
    openLogDrawer(S.logIid);
    startLaunchPolling();
    toast(targetWorld ? `正在启动世界：${v.name}` : targetServer ? `正在连接服务器：${targetServer}` : "正在启动 " + v.name, "ok");
  } catch (e) {
    toast("启动失败：" + e.message, "err");
  } finally {
    btnLaunch.disabled = false;
    renderSelection();
  }
}

function startLaunchPolling() {
  if (S.launchTimer) clearInterval(S.launchTimer);
  S.launchTimer = setInterval(pollLaunch, 900);
  pollLaunch();
}

function renderLogInstances(st) {
  const host = $("#logInstances");
  if (!host) return;
  const insts = (st && st.instances) || S.launchInstances || [];
  const show = insts.filter((x) => x.running || x.iid === S.logIid);
  if (!show.length) { host.innerHTML = ""; return; }
  host.innerHTML = show.map((x) => `
    <button class="log-tab ${x.iid === S.logIid ? "active" : ""} ${x.running ? "" : "exited"}" data-log-iid="${x.iid}" title="切换到该实例的日志">
      <span class="dot"></span>${escapeHtml(x.version)}${x.pid ? " · PID " + x.pid : ""}${x.running ? "" : (x.status === "error" ? " · 启动失败" : " · 已退出")}
    </button>`).join("");
  host.querySelectorAll("[data-log-iid]").forEach((b) => {
    b.onclick = () => { S.logIid = Number(b.dataset.logIid) || 0; pollLaunch(); };
  });
}

async function pollLaunch() {
  let st;
  try { st = await api("launch.status", { iid: S.logIid || 0 }); } catch (e) { return; }
  const insts = st.instances || [];
  const prev = S._prevInstances || [];

  S.launch = st;
  S.launchInstances = insts;
  if (st.iid) S.logIid = st.iid;
  const body = $("#logBody");
  if (body) {
    const nearBottom = body.scrollTop + body.clientHeight >= body.scrollHeight - 40;
    body.textContent = (st.logs || []).join("\n");
    if (nearBottom) body.scrollTop = body.scrollHeight;
  }

  const cur = insts.find((x) => x.iid === st.iid) || null;
  const stateEl = $("#logState");
  if (stateEl) {
    if (cur && cur.running) {
      stateEl.textContent = cur.pid ? `运行中 · PID ${cur.pid}` : "启动中…";
      stateEl.classList.add("running");
    } else if (cur && cur.status === "error") {
      stateEl.textContent = "启动失败";
      stateEl.classList.remove("running");
    } else if (cur) {
      stateEl.textContent = cur.exitCode !== null && cur.exitCode !== undefined ? `已退出 (${cur.exitCode})` : "已退出";
      stateEl.classList.remove("running");
    } else {
      stateEl.textContent = "未运行";
      stateEl.classList.remove("running");
    }
  }
  const titleEl = $("#logTitle");
  if (titleEl) {
    titleEl.textContent = "游戏日志" + (cur ? ` · ${cur.version}${cur.pid ? " · PID " + cur.pid : ""}` : "");
  }
  const killBtn = $("#btnKillGame");
  if (killBtn) killBtn.disabled = !(cur && cur.running && cur.pid);

  const sig = insts.map((x) => `${x.iid}:${x.running ? 1 : 0}:${x.pid}:${x.status}`).join("|");
  const tabsSig = `${st.iid}|${sig}`;
  if (tabsSig !== S.logTabsSig) {
    S.logTabsSig = tabsSig;
    renderLogInstances(st);
  }
  if (sig !== S.launchSig) {
    const prevMap = {};
    prev.forEach((x) => { if (x.running) prevMap[x.iid] = x; });
    insts.forEach((x) => {
      if (x.running) return;
      if (S._notifiedExit[x.iid]) return;
      const was = !!prevMap[x.iid];
      const nowEnded = !x.running;
      if (was || (x.status === "error" && nowEnded)) {
        S._notifiedExit[x.iid] = true;
        if (x.status === "error") toast(`启动失败：${x.version}${x.error ? " · " + x.error : ""}`, "err");
        else toast(`游戏已退出：${x.version}`, "ok");
      }
    });
    S._prevInstances = insts.map((x) => ({ ...x }));
    S.launchSig = sig;
    renderSelection();
    renderVersionsKeepScroll();
    if (st.running) $("#logDrawer").classList.add("show");
  } else if (!insts.some((x) => x.running) && S.launchSig) {
    // 保持日志实例条显示当前/已退出状态
  }
  if (!st.running && S.launchTimer) {
    clearInterval(S.launchTimer);
    S.launchTimer = null;
  }
  if (st.running) renderSelection();
}

function openLogDrawer(iid) {
  if (iid !== undefined && iid !== null && iid !== 0) S.logIid = Number(iid) || 0;
  if (!S.logIid) {
    const selRuns = S.selected !== "__bedrock__" ? runningInstancesForVersion(currentVersion()) : [];
    const allRuns = (S.launchInstances || []).filter((x) => x.running);
    const pick = selRuns.length ? selRuns[selRuns.length - 1] : allRuns[allRuns.length - 1];
    if (pick) S.logIid = pick.iid;
  }
  $("#logDrawer").classList.add("show");
  if (!S.launchTimer) startLaunchPolling();
}

/* ============================================================ 基岩版 */
async function openBedrockModal() {
  const installed = S.bedrock && S.bedrock.installed;
  const pkgs = (S.bedrock && S.bedrock.packages) || [];
  const modes = (S.bedrock && S.bedrock.modes) || [
    { id: "normal", label: "普通启动", desc: "直接打开基岩版主界面" },
    { id: "editor", label: "编辑器模式", desc: "minecraft://?editor=true" },
    { id: "store", label: "商店页面", desc: "minecraft://?showStoreOffer=true" },
    { id: "server", label: "添加并进入服务器", desc: "addExternalServer=名|地址" },
    { id: "custom", label: "自定义参数", desc: "自行拼接 query" },
  ];
  const body = `
    <div class="hint-banner">${installed
      ? "已检测到：" + pkgs.map((p) => escapeHtml(p.label)).join("、") + "。启动时会调用系统注册的 minecraft:// 协议。"
      : "未检测到基岩版安装（Microsoft.MinecraftUWP）。安装后可在这里通过专属协议拉起。"}</div>
    <div class="field"><label>启动模式</label>
      <select id="bdMode" class="mc-select" style="width:100%">
        ${modes.map((x) => `<option value="${x.id}" ${S.cfg.bedrockMode === x.id ? "selected" : ""}>${x.label} — ${x.desc}</option>`).join("")}
      </select></div>
    <div class="field"><label>服务器名称（仅“添加并进入服务器”）</label>
      <input id="bdName" placeholder="我的服务器"></div>
    <div class="field"><label>参数</label>
      <input id="bdParams" placeholder="例如 127.0.0.1:19132 或 editor=true" value="${escapeHtml(S.cfg.bedrockParams || "")}">
      <div class="hint">普通/编辑器/商店模式留空即可；编辑器模式会拼成 minecraft://?editor=true。</div></div>
    ${pkgs.length > 1 ? `<div class="field"><label>启动的版本</label>
      <select id="bdPkg" class="mc-select" style="width:100%">
        <option value="auto">自动</option>
        ${pkgs.map((p) => `<option value="${p.package}">${escapeHtml(p.label)}</option>`).join("")}
      </select></div>` : ""}`;

  const m = openModal({
    title: "基岩版启动",
    body,
    footer: `<button class="mc-btn ghost" data-close>取消</button><button class="mc-btn" id="bdGo">启动</button>`,
    width: 520,
  });
  $("#bdGo", m).onclick = async () => {
    const mode = $("#bdMode", m).value;
    const params = $("#bdParams", m).value.trim();
    const label = $("#bdName", m).value.trim();
    const pkg = $("#bdPkg", m) ? $("#bdPkg", m).value : "auto";
    try {
      const r = await api("launch.bedrock", { mode, params, label, package: pkg });
      await api("config.set", { patch: { bedrockMode: mode, bedrockParams: params } });
      S.cfg.bedrockMode = mode; S.cfg.bedrockParams = params;
      toast("已唤起基岩版：" + (r.uri || ""), "ok");
      closeModal();
      renderSelection();
    } catch (e) { toast(e.message, "err"); }
  };
}

/* ============================================================ 版本设置 */
function renderVersionSettings() {
  const host = $("#vsBody");
  const v = currentVersion();
  if (!v) { host.innerHTML = `<div class="list-empty">选择版本后可单独设置</div>`; $("#vsHint").textContent = "仅作用于当前版本"; return; }
  $("#vsHint").textContent = v.id;
  const vs = (S.cfg.versions || {})[v.id] || {};
  const javas = S.javas.map((j) => `<option value="${escapeHtml(j.path)}" ${vs.javaPath === j.path ? "selected" : ""}>Java ${j.major || "?"} · ${escapeHtml(j.path.split("\\").slice(-3).join("\\"))}</option>`).join("");
  host.innerHTML = `
    <div class="vs-line">
      <div class="name">单独内存<small>留空 = 跟随全局</small></div>
      <input class="vs-input" id="vsMem" type="number" min="0" step="512" placeholder="自动" value="${vs.memoryMB || ""}">
    </div>
    <div class="vs-line">
      <div class="name">Java 运行时</div>
      <select class="mc-select" id="vsJava" style="max-width:190px">
        <option value="">自动选择</option>${javas}
      </select>
    </div>
    <div class="vs-line">
      <div class="name">窗口尺寸</div>
      <div style="display:flex;gap:5px;align-items:center">
        <input class="vs-input" id="vsW" type="number" style="width:64px" placeholder="自动" value="${vs.windowWidth || ""}">
        <span style="color:var(--sub)">×</span>
        <input class="vs-input" id="vsH" type="number" style="width:64px" placeholder="自动" value="${vs.windowHeight || ""}">
      </div>
    </div>
    <div class="vs-line">
      <div class="name">版本隔离<small>mods / 存档独立</small></div>
      <div class="switch ${vs.isolation ? "on" : ""}" id="vsIso"></div>
    </div>
    <div class="vs-line">
      <div class="name">自动进入服务器</div>
      <input class="vs-input" id="vsServer" placeholder="ip:port" value="${escapeHtml(vs.autoJoinServer || "")}">
    </div>
    <div class="vs-line">
      <div class="name">附加游戏参数</div>
      <input class="vs-input" id="vsArgs" style="width:150px" value="${escapeHtml(vs.gameArgsExtra || "")}">
    </div>
    <div class="vs-save">
      <button class="mc-btn tiny" id="vsSaveBtn">保存版本设置</button>
      <button class="mc-btn tiny ghost" id="vsFolderBtn">打开目录</button>
    </div>`;

  let iso = !!vs.isolation;
  $("#vsIso", host).onclick = (e) => { iso = !iso; e.currentTarget.classList.toggle("on", iso); };
  $("#vsSaveBtn", host).onclick = async () => {
    const patch = {
      memoryMB: Number($("#vsMem", host).value) || 0,
      javaPath: $("#vsJava", host).value,
      windowWidth: Number($("#vsW", host).value) || 0,
      windowHeight: Number($("#vsH", host).value) || 0,
      isolation: iso,
      autoJoinServer: $("#vsServer", host).value.trim(),
      gameArgsExtra: $("#vsArgs", host).value.trim(),
    };
    try {
      await api("version.settings", { id: v.id, patch });
      S.cfg.versions = S.cfg.versions || {};
      S.cfg.versions[v.id] = Object.assign({}, S.cfg.versions[v.id] || {}, patch);
      toast("已保存 " + v.id + " 的独立设置", "ok");
      renderSelection();
    } catch (e) { toast(e.message, "err"); }
  };
  $("#vsFolderBtn", host).onclick = () => api("folder.open", { kind: "version", id: v.id, root: v.root || "" }).catch((e) => toast(e.message, "err"));
}

/* ============================================================ 世界与服务器 */
function fmtPlayed(ms) {
  const n = Number(ms) || 0;
  if (!n) return "从未";
  const d = new Date(n);
  if (Number.isNaN(d.getTime())) return "未知";
  const p = (x) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

async function loadVersionData() {
  const v = currentVersion();
  if (!v || S.selected === "__bedrock__") {
    S.wsData = null; S.wsLoadError = "";
    renderWsPanel();
    return;
  }
  const keyNow = v.key || v.id;
  S.wsLoadError = "";
  try {
    const r = await api("version.data", { id: v.id, root: v.root || "" });
    const cur = currentVersion();
    if (!cur || (cur.key || cur.id) !== keyNow) return;
    S.wsData = r;
  } catch (e) {
    const cur = currentVersion();
    if (!cur || (cur.key || cur.id) !== keyNow) return;
    S.wsData = null;
    S.wsLoadError = e.message || "读取失败";
  }
  renderWsPanel();
}

function renderWsPanel() {
  const host = $("#wsList");
  if (!host) return;
  const v = currentVersion();
  const isJava = !!v && S.selected !== "__bedrock__";
  const hint = $("#wsDirHint");
  const wc = $("#wsWorldCount"), sc = $("#wsServerCount");
  const data = S.wsData || { worlds: [], servers: [], gameDir: "" };
  const worlds = data.worlds || [], servers = data.servers || [];
  if (wc) wc.textContent = isJava ? worlds.length : 0;
  if (sc) sc.textContent = isJava ? servers.length : 0;
  if (hint) { hint.textContent = isJava ? (data.gameDir || "") : ""; hint.title = isJava ? (data.gameDir || "") : ""; }
  $$(".ws-tab").forEach((b) => b.classList.toggle("active", b.dataset.ws === S.wsTab));

  if (!isJava) {
    host.innerHTML = `<div class="list-empty">选择 Java 版本后显示该版本的世界与服务器</div>`;
    return;
  }
  if (S.wsLoadError) {
    host.innerHTML = `<div class="list-empty">读取世界与服务器失败：${escapeHtml(S.wsLoadError)}</div>`;
    return;
  }
  if (S.wsTab === "worlds") {
    if (!worlds.length) {
      host.innerHTML = `<div class="list-empty">该版本还没有单人世界（saves 文件夹为空）。<br>启动一次游戏并创建世界后会显示在这里。</div>`;
      return;
    }
    host.innerHTML = worlds.map((w) => `
      <div class="ws-row" data-world="${escapeHtml(w.id)}">
        <div class="ws-ico"><canvas width="16" height="16"></canvas></div>
        <div class="ws-main">
          <div class="ws-name" title="${escapeHtml(w.name)}">${escapeHtml(w.name)}</div>
          <div class="ws-meta">${escapeHtml(w.gameTypeLabel || "未知")}${w.hardcore ? " · 极限" : ""} · 上次游玩 ${escapeHtml(fmtPlayed(w.lastPlayed))}${w.version ? " · " + escapeHtml(w.version) : ""}</div>
          <div class="ws-path" title="${escapeHtml(w.path || "")}">saves\\${escapeHtml(w.folder || w.id)}</div>
        </div>
        <button class="mc-btn tiny" data-ws-world="${escapeHtml(w.id)}" title="直接启动这个单人世界（需要 MC 1.20+）">启动世界</button>
      </div>`).join("");
    host.querySelectorAll(".ws-row").forEach((row, i) => {
      drawBlockIcon(row.querySelector("canvas"), i % 3 === 0 ? "grass" : (i % 3 === 1 ? "anvil" : "fabric"));
      const btn = row.querySelector("[data-ws-world]");
      btn.onclick = () => {
        const wid = row.dataset.world;
        toast("正在启动世界：" + (worlds.find((x) => x.id === wid)?.name || wid), "ok");
        doLaunch({ world: wid });
      };
    });
  } else {
    if (!servers.length) {
      host.innerHTML = `<div class="list-empty">该版本还没有保存的服务器。<br>点上方「添加服务器」写入 servers.dat，添加后会显示在这里。</div>`;
      return;
    }
    host.innerHTML = servers.map((s) => `
      <div class="ws-row" data-server="${escapeHtml(s.ip)}">
        <div class="ws-ico"><canvas width="16" height="16"></canvas></div>
        <div class="ws-main">
          <div class="ws-name" title="${escapeHtml(s.name)}">${escapeHtml(s.name)}</div>
          <div class="ws-meta">${escapeHtml(s.ip)}</div>
        </div>
        <button class="mc-btn tiny" data-ws-server="${escapeHtml(s.ip)}" title="直接连接这个服务器">连接</button>
      </div>`).join("");
    host.querySelectorAll(".ws-row").forEach((row) => {
      drawBlockIcon(row.querySelector("canvas"), "bedrock");
      row.querySelector("[data-ws-server]").onclick = () => {
        const ip = row.dataset.server;
        toast("正在连接服务器：" + ip, "ok");
        doLaunch({ server: ip });
      };
    });
  }
}

function openAddServerModal() {
  const v = currentVersion();
  if (!v || S.selected === "__bedrock__") { toast("请先选择一个 Java 版本", "err"); return; }
  const body = `
    <div class="hint-banner">服务器会保存到该版本的 <b>servers.dat</b>，与游戏内「多人游戏 → 添加服务器」显示在同一列表。</div>
    <div class="field"><label>服务器名称（可留空）</label>
      <input id="srvName" placeholder="例如 我的生存服"></div>
    <div class="field"><label>服务器地址</label>
      <input id="srvAddr" placeholder="例如 play.example.com 或 127.0.0.1:25565" autocomplete="off" spellcheck="false">
      <div class="hint">支持域名、IP、带端口（默认 25565）。</div></div>`;
  const m = openModal({
    title: "添加服务器 · " + v.name,
    body,
    footer: `<button class="mc-btn ghost" data-close>取消</button><button class="mc-btn primary" id="srvSave">添加</button>`,
    width: 500,
  });
  const doSave = async () => {
    const name = $("#srvName", m).value.trim();
    const address = $("#srvAddr", m).value.trim();
    if (!address) { toast("请填写服务器地址", "err"); $("#srvAddr", m).focus(); return; }
    const btn = $("#srvSave", m);
    btn.disabled = true;
    try {
      const r = await api("server.add", { id: v.id, root: v.root || "", name, address });
      S.wsData = S.wsData || { worlds: [], servers: [], gameDir: r.gameDir || "" };
      S.wsData.servers = r.servers || [];
      S.wsData.gameDir = r.gameDir || S.wsData.gameDir || "";
      S.wsTab = "servers";
      renderWsPanel();
      closeModal();
      toast(r.updated ? "已更新服务器名称" : "已添加服务器：" + address, "ok");
    } catch (e) {
      toast(e.message, "err");
    } finally { btn.disabled = false; }
  };
  $("#srvSave", m).onclick = doSave;
  $("#srvAddr", m).addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); doSave(); } });
}

/* ============================================================ 下载 */
function renderDownloadTarget() {
  const sel = $("#dlTargetSel");
  if (!sel) return;
  const roots = [];
  const add = (p) => {
    if (!p) return;
    const s = String(p);
    if (!roots.some((x) => normRootPath(x) === normRootPath(s))) roots.push(s);
  };
  add(S.mcFolder);
  (S.mcFolders || []).forEach(add);
  add(S.dlInstallRoot);
  if (!S.dlInstallRoot && S.mcFolder) S.dlInstallRoot = S.mcFolder;
  if (!roots.length) roots.push(S.mcFolder || ".minecraft");
  sel.innerHTML = roots.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}${normRootPath(r) === normRootPath(S.mcFolder) ? "（默认）" : ""}</option>`).join("");
  const hit = roots.find((r) => normRootPath(r) === normRootPath(S.dlInstallRoot)) || roots[0];
  sel.value = hit;
  S.dlInstallRoot = hit;
  const pathEl = $("#dlTargetPath");
  if (pathEl) { pathEl.textContent = "目标：" + hit; pathEl.title = hit; }
}

function downloadTargetInstalledIds() {
  const tr = normRootPath(S.dlInstallRoot || S.mcFolder);
  const set = new Set();
  (S.versions || []).forEach((v) => {
    if (!v || !v.id) return;
    const vr = normRootPath(v.root || S.mcFolder);
    if (!tr || !v.root || vr === tr) set.add(v.id);
  });
  return set;
}

async function loadManifest(force = false) {
  const host = $("#dlList");
  if (S.manifest && !force) { renderDownloadList(); return; }
  host.innerHTML = `<div class="list-empty">正在从 Mojang 获取版本清单…</div>`;
  try {
    const r = await api("download.manifest", { source: $("#dlSource").value || S.cfg.downloadSource });
    S.manifest = r;
    $("#dlNote").textContent = `共 ${r.versions.length} 个版本 · 数据源：${r.source === "cache" ? "本地缓存" : r.source} · 最新正式版 ${r.latest.release}`;
    renderDownloadList();
  } catch (e) {
    host.innerHTML = `<div class="list-empty">获取版本清单失败：${escapeHtml(e.message)}<br>可以切换下载源后重试。</div>`;
  }
}

function renderDownloadList() {
  const host = $("#dlList");
  if (!S.manifest) return;
  const installed = downloadTargetInstalledIds();
  const type = S.dlType;
  const q = (S.dlQuery || "").toLowerCase();
  const list = S.manifest.versions.filter((v) => {
    if (type === "release" && v.type !== "release") return false;
    if (type === "snapshot" && v.type !== "snapshot") return false;
    if (type === "old" && !["old_beta", "old_alpha"].includes(v.type)) return false;
    if (q && !v.id.toLowerCase().includes(q)) return false;
    return true;
  });
  if (!list.length) { host.innerHTML = `<div class="list-empty">没有匹配的版本</div>`; return; }
  host.innerHTML = list.slice(0, 400).map((v) => `
    <div class="dl-row" data-id="${escapeHtml(v.id)}">
      <div class="dl-name"><span class="dot"></span><span>${escapeHtml(v.id)}</span></div>
      <div class="dl-type">${({ release: "正式版", snapshot: "快照", old_beta: "远古 Beta", old_alpha: "远古 Alpha" })[v.type] || v.type}</div>
      <div class="dl-date">${(v.releaseTime || "").slice(0, 10)}</div>
      <div class="dl-action">
        ${installed.has(v.id) ? '<span class="dl-installed">已安装</span>' : ""}
        <button class="mc-btn tiny" data-install="${escapeHtml(v.id)}">安装</button>
      </div>
    </div>`).join("");

  host.querySelectorAll("[data-install]").forEach((btn) => {
    btn.onclick = () => installVersion(btn.dataset.install, btn);
  });
}

async function installVersion(id, btn) {
  const v = (S.manifest.versions || []).find((x) => x.id === id);
  if (!v) return;
  const targetRoot = S.dlInstallRoot || S.mcFolder || "";
  const row = btn.closest(".dl-action");
  btn.disabled = true;
  btn.textContent = "准备中";
  row.innerHTML = `<div style="flex:1"><div class="progress"><i></i></div>
    <div style="font-size:9.5px;color:var(--sub);margin-top:3px" class="pl">0%</div></div>`;
  const bar = row.querySelector(".progress > i");
  const label = row.querySelector(".pl");
  try {
    const r = await api("download.start", { id: v.id, url: v.url, root: targetRoot });
    let done = false;
    while (!done) {
      await sleep(700);
      const t = (await api("task.get", { id: r.task.id })).task;
      const p = t.progress || {};
      const pct = p.total ? Math.min(100, Math.round((p.done / p.total) * 100)) : 0;
      bar.style.width = pct + "%";
      label.textContent = `${pct}% · ${p.phase || p.stage || ""} ${p.done || 0}/${p.total || 0}` + (p.speed ? ` · ${fmtSpeed(p.speed)}` : "");
      if (t.status !== "running") {
        done = true;
        if (t.status === "error") throw new Error(t.error);
        const doneRoot = (t.result && t.result.root) || r.root || targetRoot;
        toast(`已安装 ${v.id} 到 ${doneRoot}`, "ok");
        await refreshState();
        row.innerHTML = `<span class="dl-installed">已安装</span>`;
        if (S.cfg.autoSelectDownloadVersion) {
          const hit = (S.versions || []).find((x) => x.id === v.id && normRootPath(x.root) === normRootPath(doneRoot)) || (S.versions || []).find((x) => x.id === v.id);
          if (hit) selectVersion(hit.key || hit.id);
        }
      }
    }
  } catch (e) {
    toast("安装失败：" + e.message, "err");
    row.innerHTML = `<button class="mc-btn tiny" data-retry="${escapeHtml(v.id)}">重试</button>`;
    row.querySelector("[data-retry]").onclick = (ev) => installVersion(v.id, ev.currentTarget);
  }
}

/* ============================================================ 模组 */
function modTargetInfo() {
  const v = currentVersion();
  if (!v) return { mc: "", loader: "" };
  const loaderKey = { Fabric: "fabric", Forge: "forge", NeoForge: "neoforge", Quilt: "quilt", OptiFine: "optifine" }[v.loader] || "";
  return { mc: v.mcVersion || v.id, loader: loaderKey };
}

function renderModsTarget() {
  const t = modTargetInfo();
  const v = currentVersion();
  const label = $("#modTarget");
  if (label) label.textContent = v ? `目标版本：${v.name}（MC ${t.mc}${t.loader ? " · " + t.loader : ""}）` : "目标版本：请先选择版本";
  const sel = $("#modTargetSel");
  if (!sel) return;
  const list = (S.versions || []).filter((x) => x.id !== "__bedrock__");
  if (!list.length) {
    sel.innerHTML = `<option value="">（暂无 Java 版本）</option>`;
    sel.disabled = true;
    sel.onchange = null;
    return;
  }
  sel.disabled = false;
  sel.innerHTML = list.map((x) => {
    const k = x.key || x.id;
    return `<option value="${escapeHtml(k)}">${escapeHtml(x.name)} · MC ${escapeHtml(x.mcVersion || x.id)}${x.loader && x.loader !== "Vanilla" && x.loader !== "未知" && x.loader !== "继承" ? " · " + escapeHtml(x.loader) : ""}</option>`;
  }).join("");
  if (list.some((x) => (x.key || x.id) === S.selected)) sel.value = S.selected;
  else sel.selectedIndex = -1;
  sel.onchange = () => { if (sel.value) selectVersion(sel.value); };
}

async function loadMods() {
  const host = $("#modsList");
  const t = modTargetInfo();
  host.innerHTML = `<div class="list-empty" style="grid-column:1/-1">正在获取热门模组…</div>`;
  try {
    const r = await api("mods.search", {
      source: S.modSource, q: S.modQuery, mc: t.mc, loader: t.loader,
      offset: S.modOffset, limit: 24, sort: $("#modSort").value, category: S.modCat,
    });
    S.modHits = r.hits;
    if (!r.hits.length) {
      host.innerHTML = `<div class="list-empty" style="grid-column:1/-1">没有找到匹配的模组${t.mc ? "（目标版本 " + escapeHtml(t.mc) + "）" : ""}。</div>`;
      return;
    }
    host.innerHTML = r.hits.map((h) => `
      <div class="mod-card${String(h.id) === String(S.modSelId || "") ? " selected" : ""}" data-mod="${escapeHtml(String(h.id))}" tabindex="0" title="点击选择版本并安装">
        <div class="mod-top">
          <div class="mod-icon">${h.icon ? `<img src="${escapeHtml(h.icon)}" onerror="this.style.display='none';this.parentNode.innerHTML='<span class=ph>${escapeHtml((h.title || "?")[0])}</span>'">` : `<span class="ph">${escapeHtml((h.title || "?")[0])}</span>`}</div>
          <div style="min-width:0">
            <div class="mod-title">${escapeHtml(h.title)}</div>
            <div class="mod-author">${escapeHtml(h.author || "")}</div>
          </div>
        </div>
        <div class="mod-desc">${escapeHtml(h.description || "")}</div>
        <div class="mod-tags">${(h.categories || []).slice(0, 3).map((c) => `<span class="tag">${escapeHtml(c)}</span>`).join("")}</div>
        <div class="mod-foot">
          <span class="mod-dl">↓ ${fmtNum(h.downloads)}</span>
          <button class="mc-btn tiny" data-mod-btn="${escapeHtml(String(h.id))}">选择版本</button>
        </div>
      </div>`).join("");

    host.querySelectorAll(".mod-card").forEach((card) => {
      const id = card.dataset.mod;
      const open = (e) => { if (e) e.stopPropagation(); openModModal(id); };
      card.onclick = open;
      card.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(e); } };
    });
  } catch (e) {
    host.innerHTML = `<div class="list-empty" style="grid-column:1/-1">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

/* 点击模组 → 选择具体文件版本 → 安装到目标版本 */
async function openModModal(id) {
  const hit = S.modHits.find((h) => String(h.id) === String(id));
  if (!hit) { toast("找不到该模组信息，请刷新列表", "err"); return; }
  S.modSelId = String(hit.id);
  document.querySelectorAll("#modsList .mod-card").forEach((c) => c.classList.toggle("selected", c.dataset.mod === String(hit.id)));
  const source = hit.source || S.modSource;
  let targetV = currentVersion();
  let t = modTargetInfo();
  const state = { items: [], sel: null, all: false, q: "" };

  const body = `
    <div class="mv-head">
      <div class="mod-icon">${hit.icon ? `<img src="${escapeHtml(hit.icon)}" onerror="this.style.display='none';this.parentNode.innerHTML='<span class=ph>${escapeHtml((hit.title || "?")[0])}</span>'">` : `<span class="ph">${escapeHtml((hit.title || "?")[0])}</span>`}</div>
      <div style="min-width:0;flex:1">
        <div class="mv-title">${escapeHtml(hit.title)}</div>
        <div class="mod-author">${escapeHtml(hit.author || "")} · ↓ ${fmtNum(hit.downloads)} · ${source === "curseforge" ? "CurseForge" : source === "mcim" ? "国内镜像 · MCIM" : "Modrinth"}</div>
      </div>
    </div>
    <div class="mv-desc">${escapeHtml(hit.description || "")}</div>
    <div class="mv-target-row">
      <span>安装到版本</span>
      <select class="mc-select" id="mvTargetSel" title="选择要把模组安装到哪个游戏版本"></select>
    </div>
    <div class="mv-note" id="mvNote"></div>
    <div class="mv-tools">
      <input class="mv-filter" id="mvFilter" placeholder="筛选版本，例如 1.20.1 / Fabric / 2.5">
      <label class="mv-all"><input type="checkbox" id="mvAll"> 显示全部版本</label>
    </div>
    <div class="mv-list" id="mvList"><div class="list-empty">正在获取版本列表…</div></div>`;
  const footer = `<span class="mv-target" id="mvTarget">${targetV ? `安装到：${escapeHtml(targetV.name)}` : "未选择目标版本"}</span>
    <button class="mc-btn ghost" data-close>取消</button>
    <button class="mc-btn primary" id="mvInstall" disabled>请选择一个版本</button>`;
  const m = openModal({ title: "选择模组版本", body, footer, width: 720 });

  const note = $("#mvNote", m);
  const tgtSel = $("#mvTargetSel", m);
  const javaVers = (S.versions || []).filter((x) => x.id !== "__bedrock__");
  if (!javaVers.length) {
    tgtSel.innerHTML = `<option value="">（暂无 Java 版本，请先下载或导入）</option>`;
    tgtSel.disabled = true;
  } else {
    tgtSel.innerHTML = javaVers.map((x) => `<option value="${escapeHtml(x.key || x.id)}">${escapeHtml(x.name)} · MC ${escapeHtml(x.mcVersion || x.id)}${x.loader && x.loader !== "Vanilla" && x.loader !== "未知" && x.loader !== "继承" ? " · " + escapeHtml(x.loader) : ""}</option>`).join("");
    const curK = javaVers.some((x) => (x.key || x.id) === S.selected) ? S.selected : (javaVers[0].key || javaVers[0].id);
    tgtSel.value = curK;
  }
  function renderNote() {
    if (!targetV) {
      note.innerHTML = `还没有选择目标版本，请在上方下拉框中选择一个 Java 版本（需 Fabric / Forge / NeoForge / Quilt 等加载器版本才能加载模组）。`;
      return;
    }
    note.innerHTML = `目标：<b>${escapeHtml(targetV.name)}</b>（MC ${escapeHtml(t.mc || "?")}${t.loader ? " · " + escapeHtml(t.loader) : " · 原版/未识别加载器"}）。点击下方任意一行选中文件版本，再按右下角「安装所选版本」。`;
  }
  renderNote();
  tgtSel.onchange = () => {
    if (!tgtSel.value) return;
    selectVersion(tgtSel.value);
    targetV = currentVersion();
    t = modTargetInfo();
    renderNote();
    updateBtn();
    loadVers();
  };

  function updateBtn() {
    const btn = $("#mvInstall", m);
    if (!btn) return;
    const ready = state.sel !== null && !!targetV;
    btn.disabled = !ready;
    btn.textContent = state.sel === null ? "请选择一个版本" : "安装所选版本";
    const tgt = $("#mvTarget", m);
    if (!tgt) return;
    if (!targetV) tgt.textContent = "未选择目标版本";
    else if (state.sel === null) tgt.textContent = `安装到：${targetV.name}`;
    else {
      const v = state.items[state.sel];
      tgt.textContent = `安装 ${v.versionNumber || v.name} → ${targetV.name}`;
    }
  }

  function renderVers() {
    const list = $("#mvList", m);
    if (!list) return;
    const q = state.q.trim().toLowerCase();
    let items = state.items;
    if (q) {
      items = items.filter((v) => [v.name, v.versionNumber, v.filename, ...(v.gameVersions || []), ...(v.loaders || [])]
        .join(" ").toLowerCase().includes(q));
    }
    if (!items.length) {
      list.innerHTML = `<div class="list-empty">${state.items.length ? "没有符合筛选的版本" : "没有找到可下载的版本"}</div>`;
      return;
    }
    list.innerHTML = items.map((v) => {
      const idx = state.items.indexOf(v);
      const type = (v.versionType || "release").toLowerCase();
      const size = v.size ? (v.size > 1048576 ? (v.size / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(v.size / 1024)) + " KB") : "";
      const gv = (v.gameVersions || []).slice(0, 5).map((g) => `<span class="tag">${escapeHtml(g)}</span>`).join("");
      const ld = (v.loaders || []).slice(0, 3).map((g) => `<span class="tag loader">${escapeHtml(g)}</span>`).join("");
      const typeLabel = type === "release" ? "正式" : type === "beta" ? "Beta" : type === "alpha" ? "Alpha" : escapeHtml(type);
      return `<div class="mv-row${state.sel === idx ? " selected" : ""}" data-idx="${idx}" tabindex="0">
        <div class="mv-radio">${state.sel === idx ? "◉" : "○"}</div>
        <div class="mv-main">
          <div class="mv-name">${escapeHtml(v.versionNumber || v.name || "")}<span class="tag t-${escapeHtml(type)}">${typeLabel}</span></div>
          <div class="mv-sub">${escapeHtml(v.name && v.name !== v.versionNumber ? v.name : (v.filename || ""))}</div>
          <div class="mv-tags">${gv}${ld}</div>
        </div>
        <div class="mv-side"><div>${escapeHtml((v.date || "").slice(0, 10))}</div><div>${size}</div></div>
      </div>`;
    }).join("");
    list.querySelectorAll(".mv-row").forEach((row) => {
      const pick = () => {
        state.sel = Number(row.dataset.idx);
        list.querySelectorAll(".mv-row").forEach((x) => {
          const on = Number(x.dataset.idx) === state.sel;
          x.classList.toggle("selected", on);
          const r = x.querySelector(".mv-radio"); if (r) r.textContent = on ? "◉" : "○";
        });
        updateBtn();
      };
      row.onclick = pick;
      row.ondblclick = () => { pick(); doInstall(); };
      row.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
  }

  async function doInstall() {
    const v = currentVersion();
    if (!v) { toast("请先选择要安装到的版本", "err"); return; }
    if (v.id === "__bedrock__") { toast("基岩版不支持安装 Java 模组", "err"); return; }
    if (state.sel === null) { toast("请先点击选择一个版本", "err"); return; }
    const chosen = state.items[state.sel];
    const btn = $("#mvInstall", m);
    if (btn) { btn.disabled = true; btn.textContent = "下载中…"; }
    try {
      const payload = { id: hit.id, source, mc: t.mc, loader: t.loader, vid: v.id, root: v.root || "", title: hit.title };
      if (source === "curseforge") payload.fileId = chosen.fileId; else payload.version = chosen;
      const r = await api("mods.install", payload);
      let task;
      for (;;) {
        await sleep(500);
        task = (await api("task.get", { id: r.task.id })).task;
        if (task.status !== "running") break;
      }
      if (task.status === "error") throw new Error(task.error || "下载失败");
      if (btn) { btn.textContent = "已安装"; btn.className = "mc-btn"; }
      toast(`已安装 ${hit.title}（${chosen.versionNumber || chosen.name}）→ ${v.name}`, "ok");
      loadInstalled();
      const cardBtn = document.querySelector(`#modsList .mod-card[data-mod="${CSS.escape(String(hit.id))}"] [data-mod-btn]`);
      if (cardBtn) { cardBtn.textContent = "已安装"; cardBtn.classList.add("ghost"); }
    } catch (e) {
      if (btn) { btn.disabled = false; btn.textContent = "重试安装所选版本"; }
      toast("安装失败：" + e.message, "err");
    }
  }

  async function loadVers() {
    const list = $("#mvList", m);
    if (!list) return;
    list.innerHTML = `<div class="list-empty">正在获取版本列表…</div>`;
    state.sel = null;
    const btn = $("#mvInstall", m);
    if (btn) { btn.disabled = true; btn.textContent = "请选择一个版本"; }
    try {
      const r = await api("mods.versions", { source, id: hit.id, mc: t.mc, loader: t.loader, all: state.all });
      state.items = r.items || [];
      renderVers();
    } catch (e) {
      list.innerHTML = `<div class="list-empty">加载失败：${escapeHtml(e.message)}</div>`;
    }
  }

  const filterEl = $("#mvFilter", m);
  filterEl.oninput = () => { state.q = filterEl.value || ""; renderVers(); };
  const allEl = $("#mvAll", m);
  allEl.onchange = () => { state.all = allEl.checked; loadVers(); };
  const installBtn = $("#mvInstall", m);
  installBtn.onclick = (e) => { e.preventDefault(); doInstall(); };
  loadVers();
}

async function loadInstalled() {
  const v = currentVersion();
  const host = $("#installedList");
  if (!v) { host.innerHTML = `<div class="list-empty">选择版本后显示</div>`; $("#installedCount").textContent = "0"; return; }
  try {
    const r = await api("mods.list", { id: v.id, root: v.root || "" });
    S.installed = r;
    $("#installedCount").textContent = r.total;
    $("#modsDirHint").textContent = r.total ? `${r.enabled}/${r.total} 启用` : "";
    if (!r.items.length) { host.innerHTML = `<div class="list-empty">该版本还没有安装模组</div>`; return; }
    host.innerHTML = r.items.map((m) => `
      <div class="inst-row ${m.enabled ? "" : "disabled"}" data-path="${escapeHtml(m.path)}">
        <span class="nm" title="${escapeHtml(m.name)}">${escapeHtml(m.name)}</span>
        <span class="sz">${m.mb}M</span>
        <button class="mini-btn" data-tog="${m.enabled ? 1 : 0}" title="${m.enabled ? "禁用" : "启用"}">${m.enabled ? "◉" : "○"}</button>
        <button class="mini-btn" data-del="1" title="删除">✕</button>
      </div>`).join("");
    host.querySelectorAll("[data-path]").forEach((row) => {
      const path = row.dataset.path;
      const tog = row.querySelector("[data-tog]");
      tog.onclick = async () => {
        try {
          await api("mods.toggle", { path, enable: tog.dataset.tog === "0" });
          loadInstalled();
        } catch (e) { toast(e.message, "err"); }
      };
      row.querySelector("[data-del]").onclick = async () => {
        if (!confirm("确定删除这个模组文件吗？")) return;
        try { await api("mods.delete", { path }); loadInstalled(); toast("已删除", "ok"); }
        catch (e) { toast(e.message, "err"); }
      };
    });
  } catch (e) {
    host.innerHTML = `<div class="list-empty">读取失败：${escapeHtml(e.message)}</div>`;
  }
}

function renderInstalledSide() {
  if (S.view === "mods") loadInstalled();
  if (S.view === "rp") loadInstalledRp();
}

/* ============================================================ 材质包 / 光影 */
function rpIsShader() { return S.rpKind === "shader"; }
function rpApi(op) { return (rpIsShader() ? "sh." : "rp.") + op; }
function rpTerm() { return rpIsShader() ? "光影" : "材质包"; }
function rpSubdir() { return rpIsShader() ? "shaderpacks" : "resourcepacks"; }

function applyRpKindUI() {
  const isSh = rpIsShader();
  const term = rpTerm();
  const searchEl = $("#rpSearch");
  if (searchEl) searchEl.placeholder = isSh ? "搜索光影，例如 Complementary / 写实" : "搜索材质包，例如 Fresh Animations / 原版风";
  const sideTitle = $("#rpSide .panel-title span:first-child");
  if (sideTitle) sideTitle.textContent = `已安装${term}`;
  const btn = $("#btnInstalledRp");
  if (btn) btn.innerHTML = `已安装${term} <span id="rpInstalledCount">0</span>`;
  const cats = isSh
    ? [["", "热门"], ["realistic", "写实"], ["fantasy", "奇幻"], ["vanilla-like", "原版风"], ["atmosphere", "氛围"], ["potato", "低配"]]
    : [["", "热门"], ["16x", "16x"], ["32x", "32x"], ["realistic", "写实"], ["simplistic", "简约"], ["themed", "主题"], ["vanilla-like", "原版风"]];
  const host = $("#rpCats");
  if (host) {
    host.innerHTML = cats.map(([c, label]) =>
      `<button class="pill${c === S.rpCat ? " active" : ""}" data-cat="${c}">${label}</button>`).join("");
    $$("#rpCats .pill").forEach((b) => (b.onclick = () => {
      $$("#rpCats .pill").forEach((x) => x.classList.toggle("active", x === b));
      S.rpCat = b.dataset.cat; S.rpOffset = 0; loadRps();
    }));
  }
  $$("#rpKindSeg .seg-item").forEach((x) => x.classList.toggle("active", x.dataset.kind === S.rpKind));
}

function renderRpTarget() {
  const t = modTargetInfo();
  const v = currentVersion();
  const label = $("#rpTarget");
  if (label) label.textContent = v ? `目标版本：${v.name}（MC ${t.mc}）` : "目标版本：请先选择版本";
  const sel = $("#rpTargetSel");
  if (!sel) return;
  const list = (S.versions || []).filter((x) => x.id !== "__bedrock__");
  if (!list.length) {
    sel.innerHTML = `<option value="">（暂无 Java 版本）</option>`;
    sel.disabled = true;
    sel.onchange = null;
    return;
  }
  sel.disabled = false;
  sel.innerHTML = list.map((x) => {
    const k = x.key || x.id;
    return `<option value="${escapeHtml(k)}">${escapeHtml(x.name)} · MC ${escapeHtml(x.mcVersion || x.id)}</option>`;
  }).join("");
  if (list.some((x) => (x.key || x.id) === S.selected)) sel.value = S.selected;
  else sel.selectedIndex = -1;
  sel.onchange = () => { if (sel.value) selectVersion(sel.value); };
}

async function loadRps() {
  const host = $("#rpList");
  if (!host) return;
  const t = modTargetInfo();
  host.innerHTML = `<div class="list-empty" style="grid-column:1/-1">正在获取热门${rpTerm()}…</div>`;
  try {
    const r = await api(rpApi("search"), {
      source: S.rpSource, q: S.rpQuery, mc: t.mc,
      offset: S.rpOffset, limit: 24, sort: $("#rpSort").value, category: S.rpCat,
    });
    S.rpHits = r.hits || [];
    if (!S.rpHits.length) {
      host.innerHTML = `<div class="list-empty" style="grid-column:1/-1">没有找到匹配的${rpTerm()}${t.mc ? "（目标版本 " + escapeHtml(t.mc) + "）" : ""}。</div>`;
      return;
    }
    host.innerHTML = S.rpHits.map((h) => `
      <div class="mod-card${String(h.id) === String(S.rpSelId || "") ? " selected" : ""}" data-rp="${escapeHtml(String(h.id))}" tabindex="0" title="点击选择版本并安装">
        <div class="mod-top">
          <div class="mod-icon">${h.icon ? `<img src="${escapeHtml(h.icon)}" onerror="this.style.display='none';this.parentNode.innerHTML='<span class=ph>${escapeHtml((h.title || "?")[0])}</span>'">` : `<span class="ph">${escapeHtml((h.title || "?")[0])}</span>`}</div>
          <div style="min-width:0">
            <div class="mod-title">${escapeHtml(h.title)}</div>
            <div class="mod-author">${escapeHtml(h.author || "")}</div>
          </div>
        </div>
        <div class="mod-desc">${escapeHtml(h.description || "")}</div>
        <div class="mod-tags">${(h.categories || []).slice(0, 4).map((c) => `<span class="tag">${escapeHtml(c)}</span>`).join("")}</div>
        <div class="mod-foot">
          <span class="mod-dl">↓ ${fmtNum(h.downloads)}</span>
          <button class="mc-btn tiny" data-rp-btn="${escapeHtml(String(h.id))}">选择版本</button>
        </div>
      </div>`).join("");

    host.querySelectorAll(".mod-card").forEach((card) => {
      const id = card.dataset.rp;
      const open = (e) => { if (e) e.stopPropagation(); openRpModal(id); };
      card.onclick = open;
      card.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(e); } };
    });
  } catch (e) {
    host.innerHTML = `<div class="list-empty" style="grid-column:1/-1">加载失败：${escapeHtml(e.message)}</div>`;
  }
}

async function openRpModal(id) {
  const hit = S.rpHits.find((h) => String(h.id) === String(id));
  const term = rpTerm();
  const apiP = rpIsShader() ? "sh" : "rp";
  const subdir = rpSubdir();
  if (!hit) { toast(`找不到该${term}信息，请刷新列表`, "err"); return; }
  S.rpSelId = String(hit.id);
  document.querySelectorAll("#rpList .mod-card").forEach((c) => c.classList.toggle("selected", c.dataset.rp === String(hit.id)));
  const source = hit.source || S.rpSource;
  let targetV = currentVersion();
  let t = modTargetInfo();
  const state = { items: [], sel: null, all: false, q: "" };

  const sourceLabel = source === "curseforge" ? "CurseForge" : source === "mcim" ? "国内镜像 · MCIM" : "Modrinth";
  const body = `
    <div class="mv-head">
      <div class="mod-icon">${hit.icon ? `<img src="${escapeHtml(hit.icon)}" onerror="this.style.display='none';this.parentNode.innerHTML='<span class=ph>${escapeHtml((hit.title || "?")[0])}</span>'">` : `<span class="ph">${escapeHtml((hit.title || "?")[0])}</span>`}</div>
      <div style="min-width:0;flex:1">
        <div class="mv-title">${escapeHtml(hit.title)}</div>
        <div class="mod-author">${escapeHtml(hit.author || "")} · ↓ ${fmtNum(hit.downloads)} · ${sourceLabel}</div>
      </div>
    </div>
    <div class="mv-desc">${escapeHtml(hit.description || "")}</div>
    <div class="mv-target-row">
      <span>安装到版本</span>
      <select class="mc-select" id="mvTargetSel" title="选择要把${term}安装到哪个游戏版本"></select>
    </div>
    <div class="mv-note" id="mvNote"></div>
    <div class="mv-tools">
      <input class="mv-filter" id="mvFilter" placeholder="筛选版本，例如 1.20.1 / 32x / 2.0">
      <label class="mv-all"><input type="checkbox" id="mvAll"> 显示全部版本</label>
    </div>
    <div class="mv-list" id="mvList"><div class="list-empty">正在获取版本列表…</div></div>`;
  const footer = `<span class="mv-target" id="mvTarget">${targetV ? `安装到：${escapeHtml(targetV.name)}` : "未选择目标版本"}</span>
    <button class="mc-btn ghost" data-close>取消</button>
    <button class="mc-btn primary" id="mvInstall" disabled>请选择一个版本</button>`;
  const m = openModal({ title: `选择${term}版本`, body, footer, width: 720 });

  const note = $("#mvNote", m);
  const tgtSel = $("#mvTargetSel", m);
  const javaVers = (S.versions || []).filter((x) => x.id !== "__bedrock__");
  if (!javaVers.length) {
    tgtSel.innerHTML = `<option value="">（暂无 Java 版本，请先下载或导入）</option>`;
    tgtSel.disabled = true;
  } else {
    tgtSel.innerHTML = javaVers.map((x) => `<option value="${escapeHtml(x.key || x.id)}">${escapeHtml(x.name)} · MC ${escapeHtml(x.mcVersion || x.id)}</option>`).join("");
    const curK = javaVers.some((x) => (x.key || x.id) === S.selected) ? S.selected : (javaVers[0].key || javaVers[0].id);
    tgtSel.value = curK;
  }
  function renderNote() {
    if (!targetV) {
      note.innerHTML = `还没有选择目标版本，请在上方下拉框中选择一个 Java 游戏版本（${term}放到该版本的 ${subdir} 文件夹）。`;
      return;
    }
    note.innerHTML = `目标：<b>${escapeHtml(targetV.name)}</b>（MC ${escapeHtml(t.mc || "?")}）。点击下方任意一行选中${term}文件版本，再按右下角「安装所选版本」。`;
  }
  renderNote();
  tgtSel.onchange = () => {
    if (!tgtSel.value) return;
    selectVersion(tgtSel.value);
    targetV = currentVersion();
    t = modTargetInfo();
    renderNote();
    updateBtn();
    loadVers();
  };

  function updateBtn() {
    const btn = $("#mvInstall", m);
    if (!btn) return;
    const ready = state.sel !== null && !!targetV;
    btn.disabled = !ready;
    btn.textContent = state.sel === null ? "请选择一个版本" : "安装所选版本";
    const tgt = $("#mvTarget", m);
    if (!tgt) return;
    if (!targetV) tgt.textContent = "未选择目标版本";
    else if (state.sel === null) tgt.textContent = `安装到：${targetV.name}`;
    else {
      const v = state.items[state.sel];
      tgt.textContent = `安装 ${v.versionNumber || v.name} → ${targetV.name}`;
    }
  }

  function renderVers() {
    const list = $("#mvList", m);
    if (!list) return;
    const q = state.q.trim().toLowerCase();
    let items = state.items;
    if (q) {
      items = items.filter((v) => [v.name, v.versionNumber, v.filename, ...(v.gameVersions || [])]
        .join(" ").toLowerCase().includes(q));
    }
    if (!items.length) {
      list.innerHTML = `<div class="list-empty">${state.items.length ? "没有符合筛选的版本" : "没有找到可下载的版本"}</div>`;
      return;
    }
    list.innerHTML = items.map((v) => {
      const idx = state.items.indexOf(v);
      const type = (v.versionType || "release").toLowerCase();
      const size = v.size ? (v.size > 1048576 ? (v.size / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(v.size / 1024)) + " KB") : "";
      const gv = (v.gameVersions || []).slice(0, 6).map((g) => `<span class="tag">${escapeHtml(g)}</span>`).join("");
      const typeLabel = type === "release" ? "正式" : type === "beta" ? "Beta" : type === "alpha" ? "Alpha" : escapeHtml(type);
      return `<div class="mv-row${state.sel === idx ? " selected" : ""}" data-idx="${idx}" tabindex="0">
        <div class="mv-radio">${state.sel === idx ? "◉" : "○"}</div>
        <div class="mv-main">
          <div class="mv-name">${escapeHtml(v.versionNumber || v.name || "")}<span class="tag t-${escapeHtml(type)}">${typeLabel}</span></div>
          <div class="mv-sub">${escapeHtml(v.name && v.name !== v.versionNumber ? v.name : (v.filename || ""))}</div>
          <div class="mv-tags">${gv}</div>
        </div>
        <div class="mv-side"><div>${escapeHtml((v.date || "").slice(0, 10))}</div><div>${size}</div></div>
      </div>`;
    }).join("");
    list.querySelectorAll(".mv-row").forEach((row) => {
      const pick = () => {
        state.sel = Number(row.dataset.idx);
        list.querySelectorAll(".mv-row").forEach((x) => {
          const on = Number(x.dataset.idx) === state.sel;
          x.classList.toggle("selected", on);
          const r = x.querySelector(".mv-radio"); if (r) r.textContent = on ? "◉" : "○";
        });
        updateBtn();
      };
      row.onclick = pick;
      row.ondblclick = () => { pick(); doInstall(); };
      row.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    });
  }

  async function doInstall() {
    const v = currentVersion();
    if (!v) { toast("请先选择要安装到的版本", "err"); return; }
    if (v.id === "__bedrock__") { toast(`基岩版不支持安装 Java ${term}`, "err"); return; }
    if (state.sel === null) { toast("请先点击选择一个版本", "err"); return; }
    const chosen = state.items[state.sel];
    const btn = $("#mvInstall", m);
    if (btn) { btn.disabled = true; btn.textContent = "下载中…"; }
    try {
      const payload = { id: hit.id, source, mc: t.mc, vid: v.id, root: v.root || "", title: hit.title };
      if (source === "curseforge") payload.fileId = chosen.fileId; else payload.version = chosen;
      const r = await api(apiP + ".install", payload);
      let task;
      for (;;) {
        await sleep(500);
        task = (await api("task.get", { id: r.task.id })).task;
        if (task.status !== "running") break;
      }
      if (task.status === "error") throw new Error(task.error || "下载失败");
      if (btn) { btn.textContent = "已安装"; btn.className = "mc-btn"; }
      toast(`已安装${term} ${hit.title}（${chosen.versionNumber || chosen.name}）→ ${v.name}`, "ok");
      loadInstalledRp();
      const cardBtn = document.querySelector(`#rpList .mod-card[data-rp="${CSS.escape(String(hit.id))}"] [data-rp-btn]`);
      if (cardBtn) { cardBtn.textContent = "已安装"; cardBtn.classList.add("ghost"); }
    } catch (e) {
      if (btn) { btn.disabled = false; btn.textContent = "重试安装所选版本"; }
      toast("安装失败：" + e.message, "err");
    }
  }

  async function loadVers() {
    const list = $("#mvList", m);
    if (!list) return;
    list.innerHTML = `<div class="list-empty">正在获取版本列表…</div>`;
    state.sel = null;
    const btn = $("#mvInstall", m);
    if (btn) { btn.disabled = true; btn.textContent = "请选择一个版本"; }
    try {
      const r = await api(apiP + ".versions", { source, id: hit.id, mc: t.mc, all: state.all });
      state.items = r.items || [];
      renderVers();
    } catch (e) {
      list.innerHTML = `<div class="list-empty">加载失败：${escapeHtml(e.message)}</div>`;
    }
  }

  const filterEl = $("#mvFilter", m);
  filterEl.oninput = () => { state.q = filterEl.value || ""; renderVers(); };
  const allEl = $("#mvAll", m);
  allEl.onchange = () => { state.all = allEl.checked; loadVers(); };
  const installBtn = $("#mvInstall", m);
  installBtn.onclick = (e) => { e.preventDefault(); doInstall(); };
  loadVers();
}

async function loadInstalledRp() {
  const v = currentVersion();
  const host = $("#rpInstalledList");
  if (!host) return;
  if (!v || v.id === "__bedrock__") {
    host.innerHTML = `<div class="list-empty">选择 Java 版本后显示</div>`;
    const c0 = $("#rpInstalledCount"); if (c0) c0.textContent = "0";
    return;
  }
  const term = rpTerm();
  const apiP = rpIsShader() ? "sh" : "rp";
  try {
    const r = await api(apiP + ".list", { id: v.id, root: v.root || "" });
    const c = $("#rpInstalledCount"); if (c) c.textContent = r.total;
    const hint = $("#rpDirHint"); if (hint) hint.textContent = r.total ? `${r.total} 个` : "";
    if (!r.items.length) { host.innerHTML = `<div class="list-empty">该版本还没有安装${term}</div>`; return; }
    host.innerHTML = r.items.map((m) => `
      <div class="inst-row" data-path="${escapeHtml(m.path)}">
        <span class="nm" title="${escapeHtml(m.desc || m.name)}">${escapeHtml(m.name)}</span>
        <span class="sz">${m.mb > 0 ? m.mb + "M" : "目录"}</span>
        <button class="mini-btn" data-del="1" title="删除${term}">✕</button>
      </div>`).join("");
    host.querySelectorAll("[data-path]").forEach((row) => {
      const path = row.dataset.path;
      row.querySelector("[data-del]").onclick = async () => {
        if (!confirm(`确定删除这个${term}吗？`)) return;
        try { await api(apiP + ".delete", { path }); loadInstalledRp(); toast(`已删除${term}`, "ok"); }
        catch (e) { toast(e.message, "err"); }
      };
    });
  } catch (e) {
    host.innerHTML = `<div class="list-empty">读取失败：${escapeHtml(e.message)}</div>`;
  }
}

/* ============================================================ 设置视图 */
function renderThemeTiles() {
  const host = $("#themeGrid");
  if (!host || !S.themes.length) return;
  host.innerHTML = S.themes.map((t) => `
    <div class="theme-tile ${S.cfg.theme === t.id ? "active" : ""}" data-theme-id="${t.id}">
      <div class="bar" style="background:${t.accent}"></div>
      <div class="bar2" style="background:${t.accent2}"></div>
      <div class="body"><div class="sq" style="background:${t.accent}"></div><div class="ln"></div></div>
      <div class="nm">${escapeHtml(t.name)}</div>
    </div>`).join("");
  host.querySelectorAll("[data-theme-id]").forEach((el) => {
    el.onclick = async () => {
      const id = el.dataset.themeId;
      S.cfg.theme = id; applyTheme(S.cfg); renderThemeTiles();
      try { await api("config.set", { patch: { theme: id } }); toast("主题已切换", "ok"); }
      catch (e) { toast(e.message, "err"); }
    };
  });
}

function renderAppearance() {
  const seg = $("#appearanceSeg");
  if (!seg) return;
  seg.querySelectorAll(".seg-item").forEach((b) => b.classList.toggle("active", b.dataset.mode === (S.cfg.appearance || "system")));
  $("#appearanceInfo").innerHTML = `
    <div class="ln"><span>当前模式</span><span>${{ system: "跟随系统", light: "浅色", dark: "深色" }[S.cfg.appearance || "system"]}（实际：${document.documentElement.dataset.mode === "dark" ? "深色" : "浅色"}）</span></div>
    <div class="ln"><span>主题</span><span>${escapeHtml((S.themes.find((t) => t.id === S.cfg.theme) || {}).name || "草方块")}</span></div>
    <div class="ln"><span>动画</span><span>${S.cfg.animations ? "开启" : "关闭"}</span></div>`;
}

function renderQuickSettings() {
  const host = $("#quickSettings");
  if (!host) return;
  const defs = [
    { k: "animations", n: "动画效果", d: "视差与悬浮动画" },
    { k: "versionIsolation", n: "版本隔离", d: "各版本独立 mods/存档" },
    { k: "exitWorldCloseGame", n: "退出世界后自动关闭游戏", d: "直接启动世界时生效，退出并保存后自动关闭（仿网易版）" },
    { k: "closeAfterLaunch", n: "启动后关闭启动器", d: "" },
    { k: "checkAssets", n: "启动前补全资源", d: "自动下载缺失依赖" },
    { k: "showSnapshots", n: "显示快照", d: "" },
    { k: "fullscreen", n: "全屏启动", d: "" },
    { k: "autoSelectJava", n: "自动选择 Java", d: "" },
    { k: "autoSelectDownloadVersion", n: "下载后自动选中", d: "" },
  ];
  host.innerHTML = defs.map((x) => `
    <div class="q-row">
      <div class="q-name">${x.n}${x.d ? `<small>${x.d}</small>` : ""}</div>
      <div class="switch ${S.cfg[x.k] ? "on" : ""}" data-q="${x.k}"></div>
    </div>`).join("");
  host.querySelectorAll("[data-q]").forEach((el) => {
    el.onclick = async () => {
      const k = el.dataset.q;
      const nv = !S.cfg[k];
      S.cfg[k] = nv;
      el.classList.toggle("on", nv);
      try {
        await api("config.set", { patch: { [k]: nv } });
        renderVersions(); renderSelection(); renderChips(); renderWsPanel();
      } catch (e) { toast(e.message, "err"); }
    };
  });
}

/* ============================================================ 视图切换 */
const VIEW_META = {
  launch: ["启动游戏", "选择一个版本，然后按下启动按钮"],
  download: ["下载游戏", "从 Mojang 官方源拉取版本清单，一键安装客户端与资源"],
  mods: ["模组", "从 Modrinth / CurseForge / 国内镜像（MCIM）获取热门模组并安装到所选版本"],
  rp: ["材质包 / 光影", "从 Modrinth / CurseForge / 国内镜像（MCIM）获取热门材质包与光影包，分别安装到所选版本的 resourcepacks / shaderpacks"],
  settings: ["设置", "全局设置使用原生 Python 窗口，配色与主界面同步"],
};

function switchView(name) {
  S.view = name;
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
  $$(".rail-btn[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  const meta = VIEW_META[name] || ["", ""];
  $("#viewTitle").textContent = meta[0];
  $("#viewSub").textContent = meta[1];
  if (name === "download") loadManifest();
  if (name === "mods") { renderModsTarget(); loadMods(); loadInstalled(); }
  if (name === "rp") { applyRpKindUI(); renderRpTarget(); loadRps(); loadInstalledRp(); }
  if (name === "settings") { renderThemeTiles(); renderAppearance(); renderQuickSettings(); }
  try { history.replaceState(null, "", "#" + name); } catch (e) { /* ignore */ }
}

/* ============================================================ 模态框 / Toast */
function openModal({ title, body, footer = "", width = 540 }) {
  const host = $("#modalHost");
  host.innerHTML = `<div class="modal" style="width:min(${width}px,94vw)">
      <div class="modal-head"><h3>${escapeHtml(title)}</h3><button class="icon-btn ghost" data-close>✕</button></div>
      <div class="modal-body">${body}</div>
      ${footer ? `<div class="modal-foot">${footer}</div>` : ""}
    </div>`;
  host.classList.add("show");
  host.querySelectorAll("[data-close]").forEach((b) => (b.onclick = closeModal));
  host.onclick = (e) => { if (e.target === host) closeModal(); };
  return host.querySelector(".modal");
}

function closeModal() {
  const host = $("#modalHost");
  host.classList.remove("show");
  host.innerHTML = "";
}

let toastTimer = [];
function toast(msg, type = "") {
  const host = $("#toastHost");
  const el = document.createElement("div");
  el.className = "toast " + type;
  el.textContent = msg;
  host.appendChild(el);
  const t = setTimeout(() => {
    el.style.transition = "opacity .2s, transform .2s";
    el.style.opacity = "0";
    el.style.transform = "translateX(16px)";
    setTimeout(() => el.remove(), 220);
  }, 3200);
  toastTimer.push(t);
  if (host.children.length > 4) host.firstChild.remove();
}

/* ============================================================ 工具 */
function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmtNum(n) {
  n = Number(n) || 0;
  if (n >= 1e8) return (n / 1e8).toFixed(1) + "亿";
  if (n >= 1e4) return (n / 1e4).toFixed(1) + "万";
  return String(n);
}
function fmtSpeed(bps) {
  bps = Number(bps) || 0;
  if (bps > 1048576) return (bps / 1048576).toFixed(1) + " MB/s";
  if (bps > 1024) return (bps / 1024).toFixed(0) + " KB/s";
  return bps + " B/s";
}

/* 开发者选项确认框（左上角 Logo 连点 10 下） */
function openDevModeConfirm() {
  const m = openModal({
    title: "进入开发者选项",
    width: 480,
    body: `<div class="hint-banner">你已连续点击启动器左上角 Logo 10 次。</div>
           <div class="hint">是否进入 <span class="dev-egg-word" data-egg-word="1">开发者选项</span> 并打开当前界面的 WebView2 开发者工具（DevTools）？</div>`,
    footer: `<button class="mc-btn" id="devModeNo">否</button><button class="mc-btn primary" id="devModeYes">是</button>`,
  });
  // 标题里的“开发者选项”也可以点击计数
  const h3 = m.querySelector(".modal-head h3");
  if (h3) h3.innerHTML = `进入<span class="dev-egg-word" data-egg-word="1">开发者选项</span>`;
  let eggClicks = 0;
  let eggClickTimer = null;
  m.querySelectorAll("[data-egg-word]").forEach((el) => {
    el.onclick = (ev) => {
      ev.stopPropagation();
      eggClicks += 1;
      clearTimeout(eggClickTimer);
      eggClickTimer = setTimeout(() => { eggClicks = 0; }, 1600);
      if (eggClicks >= 8) {
        eggClicks = 0;
        clearTimeout(eggClickTimer);
        openEggWarning();
      }
    };
  });
  const no = m.querySelector("#devModeNo"), yes = m.querySelector("#devModeYes");
  if (no) no.onclick = closeModal;
  if (yes) yes.onclick = async () => {
    closeModal();
    try {
      const r = await api("app.devtools");
      if (r && r.opened === false) toast("未能打开开发者工具，请确认以 WebView2 窗口模式运行", "err");
      else toast("已进入开发者选项：DevTools 已弹出", "ok");
    } catch (e) { toast(e.message, "err"); }
  };
}

/* 彩蛋前的光敏性警告 */
function openEggWarning() {
  const m = openModal({
    title: "光敏性警告",
    width: 520,
    body: `<div class="egg-warn-box">
             <div class="egg-warn-title">⚠ 光敏性癫痫 / 闪烁画面警告</div>
             <div class="hint">接下来触发的彩蛋包含<strong>快速连续变化的主题颜色</strong>、<strong>整个启动器应用窗口在屏幕上持续抖动</strong>、<strong>整个电脑屏幕颜色反复反转</strong>以及<strong>屏幕画面反复上下颠倒</strong>效果，可能会引起光敏性癫痫发作、眩晕或眼睛不适。</div>
             <div class="hint">如果你有癫痫病史、光敏病史，或对闪烁、快速变化、抖动或翻转的画面敏感，请不要继续，立即点击「取消」。</div>
             <div class="hint">触发后的效果会一直持续，直到关闭启动器窗口为止；关闭后会自动恢复屏幕颜色与方向。</div>
           </div>`,
    footer: `<button class="mc-btn" id="eggWarnCancel">取消</button><button class="mc-btn danger" id="eggWarnGo">我已知晓风险，继续</button>`,
  });
  const cancel = m.querySelector("#eggWarnCancel");
  const go = m.querySelector("#eggWarnGo");
  if (cancel) cancel.onclick = closeModal;
  if (go) go.onclick = () => {
    closeModal();
    startEasterEgg();
  };
}

/* 彩蛋本体：主题循环切换 + 整个桌面反色 + 整个应用窗口抖动 + 屏幕反复上下颠倒，持续到窗口关闭 */
function startEasterEgg() {
  if (eggActive) return;
  eggActive = true;
  const root = document.documentElement;
  const builtin = ["classic", "lush", "redstone", "lapis", "amethyst", "nether", "end", "gold", "sakura", "deepslate"];
  let ids = (S.themes || []).map((t) => t && t.id).filter(Boolean);
  if (!ids.length) ids = builtin.slice();
  // 只保留主题面板里实际存在的自带主题
  const cur = root.dataset.theme || "classic";
  let idx = Math.max(0, ids.indexOf(cur));
  eggThemeIds = ids;

  const applyEggTheme = () => {
    root.dataset.theme = eggThemeIds[idx % eggThemeIds.length];
    idx += 1;
  };
  applyEggTheme();
  if (eggTimer) clearInterval(eggTimer);
  eggTimer = setInterval(applyEggTheme, 320);

  // 原生特效：全屏反色、移动真实应用窗口、旋转主屏方向（仅 WebView2 窗口模式可用）
  api("app.egg_start").then((r) => {
    if (!eggActive) return;
    const fx = [];
    if (r.invert) fx.push("整个桌面颜色反复反转");
    if (r.shake) fx.push("应用窗口抖动");
    if (r.flip) fx.push("屏幕反复上下颠倒");
    toast("彩蛋已触发——主题循环" + (fx.length ? "、" + fx.join("、") : "") + "会持续到关闭窗口", "ok");
  }).catch(() => {
    if (!eggActive) return;
    // 浏览器模式无原生窗口/桌面权限时的降级效果（仅影响页面内容）
    root.classList.add("egg-invert");
    document.body.classList.add("egg-shake");
    toast("彩蛋已触发（浏览器降级模式）——主题循环、窗口抽搐与反色会持续到关闭窗口", "ok");
  });
}

/* ============================================================ 事件绑定 */
function bind() {
  drawLogo($("#logoCanvas"));

  $$(".rail-btn[data-view]").forEach((b) => (b.onclick = () => switchView(b.dataset.view)));
  $("#railAccount").onclick = () => openAccountModal("offline");

  $("#btnLaunch").onclick = () => doLaunch();
  const relaunchEl = $("#btnRelaunch");
  if (relaunchEl) relaunchEl.onclick = () => doLaunch({ relaunch: true });
  $$(".ws-tab").forEach((b) => (b.onclick = () => { S.wsTab = b.dataset.ws || "worlds"; renderWsPanel(); }));
  const wsRefreshEl = $("#btnWsRefresh");
  if (wsRefreshEl) wsRefreshEl.onclick = () => loadVersionData();
  const addServerEl = $("#btnAddServer");
  if (addServerEl) addServerEl.onclick = openAddServerModal;
  $("#btnAddAccount").onclick = () => openAccountModal("offline");
  $("#btnSwitchAccount").onclick = () => openAccountModal("offline");
  $("#btnAccountMenu").onclick = () => openAccountModal("offline");
  $("#btnGlobalSettings").onclick = openNativeSettings;
  $("#btnVersionSettings").onclick = () => {
    $("#vsPanel").classList.remove("collapsed");
    $("#vsPanel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  };
  $("#vsToggle").onclick = () => $("#vsPanel").classList.toggle("collapsed");
  $("#btnVersionFolder").onclick = () => {
    if (S.selected === "__bedrock__") { api("folder.open", { kind: "app" }).catch((e) => toast(e.message, "err")); return; }
    if (!S.selected) { toast("请先选择版本", "err"); return; }
    const v = currentVersion();
    if (!v) { toast("版本不存在，请重新扫描", "err"); return; }
    api("folder.open", { kind: "version", id: v.id, root: v.root || "" })
      .catch((e) => toast(e.message, "err"));
  };
  $("#btnOpenFolder").onclick = () => api("folder.open", { kind: "minecraft" }).catch((e) => toast(e.message, "err"));
  $("#btnBedrockPanel").onclick = openBedrockModal;

  /* 左上角 Logo 连续点击 10 下 → 开发者选项 */
  let logoTaps = 0, logoTimer = null;
  const logoEl = $("#launcherLogo") || $(".rail-logo");
  if (logoEl) {
    logoEl.onclick = () => {
      clearTimeout(logoTimer);
      logoTaps += 1;
      logoTimer = setTimeout(() => { logoTaps = 0; }, 1800);
      if (logoTaps >= 10) {
        logoTaps = 0;
        clearTimeout(logoTimer);
        openDevModeConfirm();
      }
    };
  }

  /* 导入通用：显示导入中提示，避免大目录复制时看起来“点了没反应” */
  const showImportBusy = (text) => openModal({
    title: "正在导入",
    width: 480,
    body: `<div class="hint-banner">${escapeHtml(text)}</div>
           <div class="hint">正在解析版本目录…<br>反编译版 / 无 jar 版本会直接在原位置登记到「反编译版」分组，不生成 json、不复制、不迁移文件。</div>`,
  });
  const finishVersionImport = async (r) => {
    toast(`已导入版本 ${r.id}${r.note ? "：" + r.note : ""}`, "ok");
    await refreshState();
    selectVersion(r.key || r.id);
  };

  $("#btnImportMc").onclick = async () => {
    let busy = false;
    try {
      const p = await api("pick", { mode: "folder", title: "选择 .minecraft 或反编译版文件夹" });
      if (!p.path) return;
      showImportBusy("正在导入 .minecraft / 版本文件夹…");
      busy = true;
      const r = await api("import.mc", { path: p.path });
      closeModal(); busy = false;
      if (r.kind === "version") { await finishVersionImport(r); return; }
      toast(`已导入 .minecraft（${r.versions} 个版本）`, "ok");
      await refreshState();
      if (r.versions === 0) toast("该目录里没有 versions/<版本>/<版本>.json", "err");
    } catch (e) {
      if (busy) closeModal();
      toast(e.message, "err");
    }
  };
  $("#btnImportVersion").onclick = async () => {
    let busy = false;
    try {
      const p = await api("pick", { mode: "folder", title: "选择版本文件夹（含版本 json，或只有游戏文件夹的反编译/解包版，可无 jar）" });
      if (!p.path) return;
      showImportBusy("正在导入版本文件夹…");
      busy = true;
      const r = await api("import.version", { path: p.path });
      closeModal(); busy = false;
      await finishVersionImport(r);
    } catch (e) {
      if (busy) closeModal();
      toast(e.message, "err");
    }
  };
  $("#btnRescan").onclick = async () => { await refreshState(); toast("已重新扫描版本", "ok"); };
  const verSearchEl = $("#verSearch");
  const verClearEl = $("#verSearchClear");
  if (verSearchEl) {
    verSearchEl.oninput = () => {
      S.verQuery = verSearchEl.value || "";
      if (verClearEl) verClearEl.hidden = !S.verQuery;
      renderVersions();
    };
    if (verClearEl) verClearEl.onclick = () => {
      verSearchEl.value = ""; S.verQuery = ""; verClearEl.hidden = true;
      renderVersions(); verSearchEl.focus();
    };
  }

  /* 下载页 */
  $$("#dlTypeSeg .seg-item").forEach((b) => (b.onclick = () => {
    $$("#dlTypeSeg .seg-item").forEach((x) => x.classList.toggle("active", x === b));
    S.dlType = b.dataset.type;
    renderDownloadList();
  }));
  let dlTimer = null;
  $("#dlSearch").oninput = (e) => {
    clearTimeout(dlTimer);
    dlTimer = setTimeout(() => { S.dlQuery = e.target.value.trim(); renderDownloadList(); }, 200);
  };
  $("#dlSource").value = S.cfg.downloadSource || "official";
  $("#dlSource").onchange = (e) => { S.dlSource = e.target.value; loadManifest(true); };
  $("#btnRefreshDl").onclick = () => loadManifest(true);
  const dlTargetSel = $("#dlTargetSel");
  if (dlTargetSel) dlTargetSel.onchange = (e) => {
    S.dlInstallRoot = e.target.value || S.mcFolder || "";
    localStorage.setItem("hy.dlInstallRoot", S.dlInstallRoot);
    const pathEl = $("#dlTargetPath");
    if (pathEl) { pathEl.textContent = "目标：" + S.dlInstallRoot; pathEl.title = S.dlInstallRoot; }
    renderDownloadList();
  };
  const btnDlPick = $("#btnDlPickFolder");
  if (btnDlPick) btnDlPick.onclick = async () => {
    try {
      const r = await api("pick", {
        mode: "folder",
        title: "选择安装到的游戏文件夹（.minecraft 根目录）",
        initial: S.dlInstallRoot || S.mcFolder || "",
      });
      if (r && r.path) {
        S.dlInstallRoot = r.path;
        localStorage.setItem("hy.dlInstallRoot", S.dlInstallRoot);
        renderDownloadTarget();
        renderDownloadList();
        toast("安装文件夹已切换为：" + S.dlInstallRoot, "ok");
      }
    } catch (e) { toast("选择文件夹失败：" + e.message, "err"); }
  };
  const btnDlReset = $("#btnDlResetFolder");
  if (btnDlReset) btnDlReset.onclick = () => {
    S.dlInstallRoot = S.mcFolder || "";
    localStorage.setItem("hy.dlInstallRoot", S.dlInstallRoot);
    renderDownloadTarget();
    renderDownloadList();
    toast("已恢复默认安装文件夹", "ok");
  };

  /* 模组页 */
  $$("#modSourceSeg .seg-item").forEach((b) => (b.onclick = () => {
    $$("#modSourceSeg .seg-item").forEach((x) => x.classList.toggle("active", x === b));
    S.modSource = b.dataset.source; S.modOffset = 0; loadMods();
  }));
  $$("#modCats .pill").forEach((b) => (b.onclick = () => {
    $$("#modCats .pill").forEach((x) => x.classList.toggle("active", x === b));
    S.modCat = b.dataset.cat; S.modOffset = 0; loadMods();
  }));
  let modTimer = null;
  $("#modSearch").oninput = (e) => {
    clearTimeout(modTimer);
    modTimer = setTimeout(() => { S.modQuery = e.target.value.trim(); loadMods(); }, 350);
  };
  $("#modSort").onchange = () => { S.modOffset = 0; loadMods(); };
  $("#btnInstalledMods").onclick = () => { loadInstalled(); $("#modsSide").scrollTop = 0; };

  /* 材质包页 */
  $$("#rpKindSeg .seg-item").forEach((b) => (b.onclick = () => {
    if (S.rpKind === b.dataset.kind) return;
    S.rpKind = b.dataset.kind; S.rpCat = ""; S.rpOffset = 0; S.rpHits = []; S.rpSelId = "";
    applyRpKindUI(); renderRpTarget(); loadRps(); loadInstalledRp();
  }));
  $$("#rpSourceSeg .seg-item").forEach((b) => (b.onclick = () => {
    $$("#rpSourceSeg .seg-item").forEach((x) => x.classList.toggle("active", x === b));
    S.rpSource = b.dataset.source; S.rpOffset = 0; loadRps();
  }));
  $$("#rpCats .pill").forEach((b) => (b.onclick = () => {
    $$("#rpCats .pill").forEach((x) => x.classList.toggle("active", x === b));
    S.rpCat = b.dataset.cat; S.rpOffset = 0; loadRps();
  }));
  let rpTimer = null;
  const rpSearchEl = $("#rpSearch");
  if (rpSearchEl) rpSearchEl.oninput = (e) => {
    clearTimeout(rpTimer);
    rpTimer = setTimeout(() => { S.rpQuery = e.target.value.trim(); S.rpOffset = 0; loadRps(); }, 350);
  };
  const rpSortEl = $("#rpSort");
  if (rpSortEl) rpSortEl.onchange = () => { S.rpOffset = 0; loadRps(); };
  const btnRpInstalled = $("#btnInstalledRp");
  if (btnRpInstalled) btnRpInstalled.onclick = () => { loadInstalledRp(); const side = $("#rpSide"); if (side) side.scrollTop = 0; };

  /* 设置页 */
  $$("#appearanceSeg .seg-item").forEach((b) => (b.onclick = async () => {
    const mode = b.dataset.mode;
    S.cfg.appearance = mode; applyTheme(S.cfg); renderAppearance();
    try { await api("config.set", { patch: { appearance: mode } }); toast("外观模式：" + b.textContent, "ok"); }
    catch (e) { toast(e.message, "err"); }
  }));
  $("#btnOpenNativeSettings").onclick = openNativeSettings;
  $("#btnOpenConfigFile").onclick = () => api("folder.open", { kind: "app" }).catch((e) => toast(e.message, "err"));
  $("#btnOpenLogFolder").onclick = () => api("folder.open", { kind: "logs" }).catch((e) => toast(e.message, "err"));
  const openAppLink = async (key) => {
    try {
      const r = await api("link.open", { key });
      if (r.mode === "external") toast("当前环境不支持内嵌窗口，已在默认浏览器打开", "ok");
    } catch (e) { toast(e.message, "err"); }
  };
  const _btnWeb = $("#btnLinkWebsite"); if (_btnWeb) _btnWeb.onclick = () => openAppLink("website");
  const _btnGh = $("#btnLinkGithub"); if (_btnGh) _btnGh.onclick = () => openAppLink("github");
  const _btnBrowser = $("#btnOpenInBrowser");
  if (_btnBrowser) _btnBrowser.onclick = async () => {
    try { await api("app.open_browser", {}); toast("已用默认浏览器打开当前界面", "ok"); }
    catch (e) { toast(e.message, "err"); }
  };

  /* 日志抽屉 */
  $("#btnCloseLog").onclick = () => $("#logDrawer").classList.remove("show");
  $("#btnCopyLog").onclick = async () => {
    try { await navigator.clipboard.writeText($("#logBody").textContent); toast("日志已复制", "ok"); }
    catch (e) { toast("复制失败", "err"); }
  };
  $("#btnKillGame").onclick = async () => {
    try {
      const iid = S.logIid || 0;
      await api("launch.stop", iid ? { iid } : {});
      toast("已结束当前游戏实例", "ok");
      pollLaunch();
    } catch (e) { toast(e.message, "err"); }
  };

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { closeModal(); $("#logDrawer").classList.remove("show"); }
  });

  /* 从原生设置窗口回来后刷新 */
  window.addEventListener("focus", async () => {
    try {
      const before = JSON.stringify({ t: S.cfg.theme, a: S.cfg.appearance, v: S.cfg.versionIsolation,
        e: S.cfg.exitWorldCloseGame });
      const st = await api("state");
      S.cfg = st.config; S.versions = st.versions; S.accounts = st.accounts; S.account = st.account;
      S.javas = st.javas; S.ram = st.ram; S.bedrock = st.bedrock; S.mcFolder = st.mcFolder; S.mcFolders = st.mcFolders || [];
      S.launch = st.launch; S.launchInstances = (st.launch && st.launch.instances) || S.launchInstances || [];
      applyTheme(S.cfg);
      const after = JSON.stringify({ t: S.cfg.theme, a: S.cfg.appearance, v: S.cfg.versionIsolation, e: S.cfg.exitWorldCloseGame });
      renderAll();
      loadVersionData();
      if (before !== after) toast("设置已更新", "ok");
    } catch (e) { /* 忽略 */ }
  });
}

async function openNativeSettings() {
  try {
    await api("settings.open");
    toast("已打开原生设置窗口，保存后回到这里会自动刷新", "ok");
  } catch (e) { toast(e.message, "err"); }
}

/* ============================================================ 启动 */
(async function init() {
  bind();
  try { await refreshState(); } catch (e) { toast("初始化失败：" + e.message, "err"); }
  if (S.selected && S.selected !== "__bedrock__") {
    const hit0 = S.versions.find((v) => (v.key || v.id) === S.selected) || S.versions.find((v) => v.id === S.selected);
    if (hit0) S.selected = hit0.key || hit0.id;
  }
  if (!S.selected || (S.selected !== "__bedrock__" && !currentVersion())) {
    const last = localStorage.getItem("hy.version") || "";
    const hit = S.versions.find((v) => (v.key || v.id) === last) || S.versions.find((v) => v.id === last) || S.versions[0];
    S.selected = hit ? (hit.key || hit.id) : "";
    if (S.selected) localStorage.setItem("hy.version", S.selected);
  }
  renderVersions(); renderSelection(); renderVersionSettings(); loadVersionData();
  const st = await api("launch.status").catch(() => null);
  if (st) {
    S.launch = st;
    S.launchInstances = st.instances || [];
    S._prevInstances = (st.instances || []).map((x) => ({ ...x }));
    S.launchSig = (st.instances || []).map((x) => `${x.iid}:${x.running ? 1 : 0}:${x.pid}:${x.status}`).join("|");
    renderSelection(); renderVersionsKeepScroll();
    if (st.running) {
      S.lastLaunchRunning = true;
      S.logIid = (st.instances || []).filter((x) => x.running).slice(-1)[0]?.iid || st.iid || 0;
      openLogDrawer(S.logIid);
      startLaunchPolling();
    }
  }
  const h = (location.hash || "").replace("#", "");
  if (h && VIEW_META[h]) switchView(h);
})();