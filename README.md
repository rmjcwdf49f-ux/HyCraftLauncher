# HyCraft Launcher v1.1

Python + HTML + **WebView2** 套壳的 Minecraft 启动器，界面仿 MC 风格：左侧图标栏 + 版本列表 + 右侧账户/启动面板。
全局设置使用**原生 Tkinter 窗口**，配色与主界面同步。

```
双击 run.bat   →   首次会自动装依赖，然后弹出启动器窗口
或：py -3 main.py
调试：py -3 main.py --serve --port 52060   （只开服务不弹窗，浏览器访问日志里的地址）
```

> 需要 Windows 10/11、Python 3.10+、WebView2 运行时（Win11 自带；Win10 若缺失请装 Microsoft Edge WebView2 Runtime）。
> 没有 pywebview 或 WebView2 时会自动退化为 Edge 应用窗口（同一内核），功能一致。

### 单文件 EXE（免 Python 环境）

Release 中的 `HyCraftLauncher.exe` 是 PyInstaller 打包的单文件版本，双击即可运行（Win10/11 x64，需要 WebView2 运行时）。
自己重新打包：

```
双击 build_exe.bat
或：py -3 -m PyInstaller --noconfirm --clean --onefile --windowed --name HyCraftLauncher ^
      --add-data "web;web" --collect-all webview --collect-all clr_loader --collect-all pythonnet ^
      --hidden-import clr --hidden-import hycraft.native_settings main.py
产物：dist\HyCraftLauncher.exe
```

---

## 1. 界面结构

```
┌────┬──────────────────────────────────────────────────────────┐
│ 图 │ 标题 / 当前 .minecraft / Java·内存                       │
│ 标 ├───────────────────────────────┬──────────────────────────┤
│ 栏 │ 版本列表                      │ 账户卡片（头像/名字/方式）│
│    │  · 导入 .minecraft            │ 选中版本详情             │
│ 启动│  · 导入版本文件夹（可无 jar） │ [ 启动游戏 ] 大按钮       │
│ 下载│  · 基岩版入口                 │ 设置 / 版本设置 / 目录    │
│ 模组│  · 扫描到的所有版本           │ 版本独立设置（可折叠）    │
│ 材质│                               │                          │
│ 设置│                               │                          │
└────┴───────────────────────────────┴──────────────────────────┘
```

* **版本列表**：自动扫描官方启动器的 `.minecraft\versions`（含无 json 无 jar 的反编译工作区，不生成 json），按所属 `.minecraft` 文件夹分组，反编译版单独分组（紫色），支持不区分大小写的搜索；识别原版 / Fabric / Forge / NeoForge / Quilt / OptiFine，
  显示 MC 版本、所需 Java、模组数量；没有 `<版本>.jar` 的会标「缺 Jar」，启动前自动从父版本补全。
* **右侧**：头像（有皮肤就按 MC 规则裁出头部，没有则用名字哈希生成像素头像）、用户名、登录方式；下面是启动按钮和设置入口。
* **主题**：10 套 MC 配色（草方块 / 繁茂洞穴 / 红石 / 青金石 / 紫水晶 / 下界 / 末地 / 金锭 / 樱花 / 深板岩），
  深色、浅色、跟随系统三档。

## 2. 功能

| 模块 | 说明 |
| --- | --- |
| 启动 Java 版 | 完整还原官方启动参数：`inheritsFrom` 合并、依赖库规则判定、natives 解压、assets 索引、logging 配置、JVM/游戏参数变量替换、版本隔离、自动选 Java |
| 版本导入 | ①导入 `.minecraft` 文件夹（只登记路径，不复制几十 G；误选反编译/单版本文件夹会自动转为版本导入）②导入单版本文件夹 / zip（反编译版、无 jar 特殊版均可）；**反编译版/无 json 工作区直接在原目录登记**（存于 `config.json` 的 `decompiledFolders`，显示在紫色「反编译版」分组），不生成任何 json、不复制、不迁移文件；启动时按参考反编译启动器方式把原目录作为 `--gameDir` 与 `--classpath`，并支持目录自带的 runtime/jre/jdk/java/bin |
| 下载游戏 | 从 Mojang `version_manifest_v2` 拉取版本清单（支持官方 / 国内镜像 BMCLAPI / 备用源，失败自动回退），安装前可在页面选择已登记的 `.minecraft` 或通过原生文件夹选择框指定自定义安装文件夹（安装完成后自动登记到版本列表），一键安装客户端、依赖库、资源文件，带进度与日志 |
| 模组 | Modrinth、CurseForge、MCIM 国内镜像三源；默认按下载量展示**热门模组**，可按目标版本 + 加载器过滤、按分类筛选、一键安装到所选版本；本地模组启用/禁用/删除 |
| 材质包 / 光影 | 左侧「材质」页内切换「材质包 / 光影」：均支持 Modrinth、CurseForge、MCIM 国内镜像三源，按目标版本筛选热门项目，点击可选择具体文件版本并安装到该版本的 `resourcepacks` / `shaderpacks`；右侧管理已安装项目（删除）。CurseForge 无 API Key 时自动走 MCIM 国内镜像；Modrinth 镜像下载失败自动回退官方 CDN |
| 账户 | 离线登录（UUID 与 Java `OfflinePlayer` 完全一致）、Microsoft 设备码 OAuth、LittleSkin（Yggdrasil 外置登录，自动下载 authlib-injector 并注入） |
| 基岩版 | 通过 `minecraft://` 专属协议启动，支持普通 / 编辑器 / 商店 / 添加服务器 / 自定义参数，可指定正式版或预览版包 |
| 设置 | 原生 Tkinter 窗口：启动与 Java、游戏、下载、界面与主题、账户、高级、关于七个分区；包含官网 / GitHub（WebView2 内嵌）与默认浏览器打开当前界面 |
| 其他 | 游戏日志实时抽屉、结束进程、日志复制、启动前补全依赖、自动进服、全屏、关闭启动器后继续运行；窗口大小记忆（恢复上次尺寸）；**主窗口**黑色标题栏；官网 / GitHub 等内嵌网页子窗口保持系统默认（非黑色）标题栏，且开启右键菜单、快捷键与下载；连续点击左上角 Logo 10 下进入开发者选项并打开 WebView2 DevTools |

## 3. 全局设置（对齐 PCL）

* **启动与 Java**：Java 路径 + 已检测列表、自动分配内存、最大/最小内存、启动前补全资源、版本隔离、启动后关闭启动器、显示日志、JVM 参数
* **游戏**：窗口宽高、全屏、附加游戏参数、自动进入服务器、游戏目录（含自动探测到的候选目录）
* **下载**：下载源、并发线程数、超时、重试次数、下载后自动选中、模组源、CurseForge API Key
* **界面**：10 套主题、深色/浅色/跟随系统、动画、像素标题、紧凑列表、显示快照/远古版本、启动检查更新
* **账户**：离线登录、Microsoft 正版（内置官方客户端 ID，无需申请 Azure）、LittleSkin 外置登录、已保存账户列表
* **高级**：启动器数据目录 / 日志目录 / 配置文件直达、HTTP 代理、调试模式、基岩版协议参数表、清空缓存

**版本独立设置**（右侧「版本设置」）：单独内存、Java、窗口尺寸、版本隔离、自动进服、附加参数，保存在 `config.json` 的 `versions.<版本号>` 下，不污染版本目录。

## 4. 目录结构

```
HyCraftLauncher/
├─ run.bat                 一键启动（自动装依赖）
├─ build_exe.bat           一键打包单文件 EXE（PyInstaller）
├─ main.py                 入口：内置 HTTP 服务 + WebView2 窗口，失败自动降级浏览器
├─ requirements.txt        pywebview, requests
├─ selftest.py             后端自检（服务/API/版本扫描/启动命令构建）
├─ selftest2.py            导入、下载器、依赖规则测试
├─ hycraft/
│  ├─ config.py            全局配置、版本配置、账户存储、主题表
│  ├─ mcpath.py            .minecraft 探测、结构补全、基岩版包探测
│  ├─ versions.py          版本扫描、inheritsFrom 压平、加载器识别、文件夹导入
│  ├─ mojang.py            版本清单、多线程下载器（镜像回退）、完整安装
│  ├─ launch.py            Java 探测、启动命令构建、进程管理、基岩版协议
│  ├─ accounts.py          离线 / 微软 / LittleSkin 登录与刷新
│  ├─ mods.py              Modrinth / CurseForge / MCIM 镜像搜索安装、本地模组管理
│  ├─ resourcepacks.py     材质包搜索 / 版本列表 / 下载安装 / 本地材质管理
│  ├─ shaders.py           光影包搜索 / 版本列表 / 下载安装 / 本地光影管理
│  ├─ server.py            本地 HTTP API（127.0.0.1 + 随机 token）
│  ├─ tasks.py             后台任务与进度
│  └─ native_settings.py   原生 Tkinter 设置窗口（手绘开关/图标/分区）
└─ web/
   ├─ index.html           界面骨架
   ├─ style.css            MC 风格样式（像素边框、按钮斜面、10 套主题）
   └─ app.js              交互逻辑（版本/账户/下载/模组/主题/日志）
```

数据目录：`%APPDATA%\HyCraftLauncher\`
`config.json`（设置）/ `accounts.json`（账户令牌，权限 600）/ `logs\`（游戏日志）/ `libs\`（authlib-injector）/ `webview\`（WebView2 缓存）

## 5. 账户说明

**离线**：直接填名字，随时可用。

**LittleSkin**：填邮箱 + 密码即可。启动时自动下载 `authlib-injector.jar` 并加入
`-javaagent:...=https://littleskin.cn/api/yggdrasil`，皮肤来自皮肤站。

**Microsoft**：无需申请 Azure 应用，启动器已内置 Minecraft 官方客户端 ID：
1. 主界面「账户」→ 添加账户 → **Microsoft**；
2. 点「打开微软登录页面」在默认浏览器登录 Microsoft 账号；
3. 登录后浏览器会跳转到 `login.live.com/oauth20_desktop.srf?code=...`，复制地址栏整段链接（或 `code=` 后面的内容）；
4. 粘贴回启动器，点「完成登录」即可。

> 启动器不会上传任何数据；令牌只存在本机 `accounts.json`。

## 6. 基岩版协议

| 模式 | URI |
| --- | --- |
| 普通启动 | `minecraft://` |
| 编辑器模式 | `minecraft://?editor=true` |
| 商店页面 | `minecraft://?showStoreOffer=true` |
| 添加服务器 | `minecraft://?addExternalServer=名称\|ip:端口` |
| 自定义 | `minecraft://?<你填的 query>` |

调用 `minecraft://` 打开时由系统注册的 Minecraft UWP 接管；若协议未注册会自动退回
`explorer.exe shell:AppsFolder\Microsoft.MinecraftUWP_8wekyb3d8bbwe!App`。

## 7. 自检

```bash
py -3 selftest.py     # 服务 + API + 版本扫描 + 启动命令构建（不会真的启动游戏）
py -3 selftest2.py    # 无 jar 版本导入 / 下载器 / 依赖规则
```

## 8. 已知限制

* 只做「启动」链路：不内置 Forge/Fabric 安装器（用官方或 PCL 装好后被本启动器扫描即可）。
* 反编译/解包工作区不会再创建 `versions` 目录；若旧版曾误建只含空 `mods/resourcepacks/shaderpacks` 的 `versions\<id>` 空壳，会自动清理（非空目录绝不删除）；普通版本始终优先按 `versions\<版本>` 正常启动。
* 资源文件首次需下载约 300 MB；下载慢可在下载页切到国内镜像（BMCLAPI）。
* CurseForge 官方 API 需要自带 Key；留空时启动器会自动通过 MCIM 国内镜像访问 CurseForge（无需 Key）。Modrinth 国内镜像（MCIM）部分文件 CDN 可能触发人机验证，此时会自动回退官方 CDN 下载。
* 微软登录使用 Minecraft 官方客户端 ID 的公开 OAuth 授权码流程，无需用户自备 Azure 应用 ID。