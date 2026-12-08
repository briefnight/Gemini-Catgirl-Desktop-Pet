<div align="center">

<img src="assets/branding/app_icon.png" alt="JiminaiPet Logo" width="110" />

# ✦ 基米奈桌宠（Gemini-Catgirl-Desktop-Pet）

**Windows 透明无边框星空猫娘桌面宠物 & 本地 AI 辅助助手**

[![Release v1.1.1](https://img.shields.io/badge/Release-v1.1.1-c084fc?style=for-the-badge&logo=github)](https://github.com/briefnight/Gemini-Catgirl-Desktop-Pet/releases/tag/v1.1.1)
[![Platform Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-60a5fa?style=for-the-badge&logo=windows)](https://github.com/briefnight/Gemini-Catgirl-Desktop-Pet/releases/latest)
[![Python 3.14 + PySide6](https://img.shields.io/badge/Python-3.14%20%7C%20PySide6-f472b6?style=for-the-badge&logo=python)](https://github.com/briefnight/Gemini-Catgirl-Desktop-Pet)

<br />

### ⬇️ 一键下载 Windows 安装包（v1.1.1 推荐版）

[![立即下载 JiminaiPet-1.1.1-Setup.exe](https://img.shields.io/badge/%E2%AC%87%EF%B8%8F_%E4%B8%80%E9%94%AE%E4%B8%8B%E8%BD%BD_Windows_%E5%AE%89%E8%A3%85%E5%8C%85_(v1.1.1)-7c3aed?style=for-the-badge&labelColor=1e1b4b)](https://github.com/briefnight/Gemini-Catgirl-Desktop-Pet/releases/download/v1.1.1/JiminaiPet-1.1.1-Setup.exe)

> 👉 **[前往 GitHub Releases 查看发布说明与安装包](https://github.com/briefnight/Gemini-Catgirl-Desktop-Pet/releases/tag/v1.1.1)**
>
> ⚠️ **重要提示：请务必下载 `v1.1.1` 及以上版本！不要下载 `v1.0.0` 与 `v1.1.0`**——旧版存在严重内存占用过高 Bug（会占用数 GB 内存），仅保留用于历史备份，切勿用于日常使用。
>
> 安装向导默认安装至 `%LOCALAPPDATA%\Programs\JiminaiPet\`（**无需管理员权限**，内置全部 21 套 48fps HD + Light 透明动态素材，开箱即用）；个人配置与本地数据库保存在 `%LOCALAPPDATA%\JiminaiPet\`。

</div>

---

## ✨ 角色与形象预览

<div align="center">
  <img src="assets/branding/base_idle.png" alt="基米奈透明立绘" width="240" />
  <img src="assets/reference/three_view.jpg" alt="基米奈三视图设定" width="460" />
</div>

> 💡 **提示**：实机交互截图 / 听歌频谱 GIF / 截图识图演示图可随时补充至 `docs/screenshots/` 并嵌入此处。

---

## 🚀 v1.1.0 核心功能亮点

**基米奈（Jiminai）** 基于 **Python 3.14 + PySide6** 独立开发，全程坚持 **纯本地优先** 的设计原则：

### 1. 21 套 48fps 透明猫娘动画与真实猫咪习性
* **双画质热切换**：内置全套 21 个 48fps 透明动态 WebP 动作（**HD 720px / Light 512px** 控制台实时切换），所有动作均经过精细绿幕抠像与统一发尾色泽处理。
* **灵动物理与手感交互**：
  * **左键单击**：触发「对你喵喵叫」撒娇互动；
  * **左键按住拖拽**：触发「拎小猫后脖颈」悬空效果，松手触发落地缓冲动画；
  * **拖至屏幕左右边缘**：自动触发「贴边探头收纳」，单击或拖出即恢复；
  * **隐藏彩蛋「小猫哈气」**：点击或拖拽时按可调概率触发炸毛哈气 + 双行漫画气泡（`哈! / 内个内个内个`）+ 专属音效。
* **丰富猫咪闲置习性**：按控制台自定义权重自动触发「趴下入睡 / 熟睡 / 揉眼醒来三段式」「像猫一样舔爪子」「打瞌睡小鸡啄米」「吃小鱼干（三段一体）」「钻纸箱发呆」「全屏随机距离散步/小跑」「追鼠标光标」。
* **用户手动优先策略**：手动点击、拖拽、右键菜单测试动作拥有最高优先级，绝不被后台监控或听歌状态突然打断。

### 2. 本地音乐软件联动 + 小音箱唱歌 + 24 段实时音频频谱
* **精准识别本地桌面音乐软件**：采用常驻隐藏 WinRT SMTC 桥（单次轮询约 1.5 ms）+ Win32 窗口标题兜底，支持 **QQ 音乐、网易云音乐、汽水音乐、酷狗、酷我、Spotify、Apple Music、foobar2000、MusicBee、洛雪音乐** 等，**严格排除 Chrome / Edge / Firefox 等浏览器媒体**，内置 1.5 秒切歌/暂停防抖。
* **三段式小音箱唱歌动作（`music_speaker`）**：
  * **入场**：放下猫耳小音箱 → 掏出星星麦克风；
  * **循环**：握麦摇头唱歌，并从两侧间歇飘出纯几何矢量音符（`♪ / ♫ / ♬` + 星光闪点）；
  * **退场**：暂停音乐后优雅收麦 → 闭眼微笑 → 弯腰拎回小音箱 → 眨眼回到待机。
* **脚下双层星空音乐浮窗（点击穿透）**：
  * **上层**：基于 `PyAudioWPatch` 的 **Windows WASAPI Loopback 24 段实时 FFT 频谱**（无需麦克风权限，紫→粉→金霓虹渐变 + 金色下落峰值帽 + 星光舞台基线，静音或设备切换时平滑降级）；
  * **下层**：半透明星空曲目胶囊 **`♪ 正在播放: 歌名  作者名`**（超长自动跑马灯，深/浅主题自适应）。

### 3. 全局快捷键区域截图 + 多模态 AI 识图助手
* **原生 Win32 全局热键**（`RegisterHotKey` + `WM_HOTKEY`）：默认 **`Ctrl + Shift + A`**，可在控制台通过按键录制框自由修改或开关。
* **多屏 HiDPI 区域框选遮罩**：完整适配多显示器与不同系统缩放比，实时显示选区像素尺寸，`ESC` 或右键取消。
* **独立「✦ 基米奈识图助手」浮窗**：支持缩略图放大查看、4 个一键快捷提问（**识别内容 / 提取文字 OCR / 翻译中文 / 排查报错**）、围绕同一张截图多轮连续追问，以及 **「💬 转入控制台」** 一键沉淀到长期会话。

### 4. Antigravity + Codex 双引擎工作监控与 Token / 额度面板
* 自动监听本机 **Antigravity** 与 **Codex** 会话活动：检测到任务执行时猫娘自动切至三段式「用电脑工作（`work_pc`）」，任务结束时优雅合盖提醒。
* 纯本地统计 Antigravity 今日/累计 Token 用量，并支持定时或手动刷新 **Codex 5 小时上限与每周剩余额度百分比**。

### 5. 独立星空客户端控制台（对话 / 记忆 / 设定中心）
* **多模型服务商开箱即用**：
  * **Gemini 原生 REST API**（对话 + 截图识图一体）；
  * **DeepSeek 官方 API**（一键预设 `https://api.deepseek.com` + `deepseek-chat` / `deepseek-reasoner`，推理模型自动放宽超时）；
  * **OpenAI 兼容接口**（中转站 / 硅基流动 / 智谱 / 本地模型）。
* **免手填模型下拉 + 在线拉取**：切换服务商自动联动默认地址与常用模型菜单，支持 **「🔄 拉取可用模型」** 异步获取账号实际可用列表，同时保留手动输入。
* **截图识图独立模型配置（可选）**：主对话使用 DeepSeek 等纯文本模型时，可单独勾选配置 Gemini / Qwen-VL / GLM-4V / GPT-4o 专供截图识图，互不干扰。
* **长期记忆与个性化**：SQLite 本地多会话管理与显式记忆自动提取、深/浅星空双主题、缩放实时预览、PCM16 内存真音量滑块（0~100%）、全屏防打扰策略、Windows 开机自启、动作包热重载。

---

## 🎮 交互与快捷键速查

| 操作 / 快捷键 | 效果 |
|---|---|
| **左键单击猫娘** | 触发「喵喵叫」互动（按概率触发隐藏「小猫哈气」） |
| **左键按住拖拽** | 「拎后脖颈」悬空拖拽，松手播放落地缓冲 |
| **拖至屏幕左/右边缘** | 触发「贴边探头收纳」，单击或拖出即可恢复 |
| **左键双击猫娘** | 打开独立「基米奈客户端控制台」 |
| **右键猫娘 / 系统托盘图标** | 弹出快捷菜单（控制台、截图识图、状态卡、测试动作、退出） |
| **`Ctrl + Shift + A`**（可自定义） | 全局唤起多屏区域截图 + 多模态 AI 识图助手 |
| **`ESC` / 鼠标右键**（截图态） | 取消本次区域截图 |

> **动作状态优先级**：`用户手动操作/拖拽 > Antigravity/Codex 电脑工作态 > 本地听歌唱歌态 > 猫咪闲置习性`（工作态同时听歌时保持 `work_pc` 动作，脚下频谱与曲目条照常显示）。

---

## 🗂️ 项目结构

```text
Gemini-Catgirl-Desktop-Pet/
├─ run_pet.py                     # 应用启动入口
├─ requirements.txt               # Python 依赖清单
├─ src/jiminai_pet/               # 核心源码（21 个模块）
│  ├─ app.py                      # 应用总装配、托盘菜单、热键与多浮窗调度
│  ├─ pet_window.py               # 透明无边框主宠窗口与行为优先级状态机
│  ├─ animation.py                # 48fps 透明 WebP 加载、三段式循环与矢量特效
│  ├─ console_window.py           # 星空客户端控制台（对话 / 记忆 / 设定中心）
│  ├─ music_monitor.py            # WinRT SMTC + Win32 本地音乐软件监听
│  ├─ audio_spectrum.py           # PyAudioWPatch WASAPI 24 段实时 FFT 频谱
│  ├─ music_bar.py                # 脚下点击穿透星空频谱与曲目跑马灯条
│  ├─ hotkey.py / screenshot.py / vision_dialog.py  # 全局截图与多模态识图助手
│  ├─ monitors.py / codex_quota.py / status_card.py # Antigravity + Codex 监控与浮卡
│  ├─ llm_client.py / storage.py / config.py / theme.py / audio.py
├─ packaging/
│  ├─ build_win.py                # PyInstaller + Inno Setup 一键打包脚本
│  └─ installer.iss               # Inno Setup 6 图形化安装向导脚本
├─ tools/                         # 绿幕抠像与透明 WebP 辅助编译工具
├─ tests/test_core.py             # 核心模块单元测试
├─ docs/                          # 项目交接文档与素材生成提示词指南
└─ assets/                        # 图标、品牌素材、音效与动作清单（大体积 WebP 通过 Releases 分发）
```

---

## 🛠️ 源码运行与打包（开发者指南）

> **说明**：为保持 Git 仓库轻量，全套 21 个高帧率动态 WebP 动作（HD 306 MB + Light 204 MB）与原始视频未提交至 Git 仓库，而是直接内置在 [GitHub Releases 安装包（v1.1.1）](https://github.com/briefnight/Gemini-Catgirl-Desktop-Pet/releases/tag/v1.1.1) 中。
> 仅拉取源码运行时，程序会自动使用 `assets/branding/base_idle.png` 透明立绘与程序化微动效正常运行；若需完整 21 套动画素材，可从安装包安装目录的 `_internal/assets/pet/` 复制 `hd/` 与 `light/` 文件夹至源码的 `assets/pet/` 目录即可。

### 1. 环境准备与启动

```powershell
# 创建并激活虚拟环境（推荐 Python 3.12 ~ 3.14，Windows 64-bit）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 启动基米奈桌宠
.\.venv\Scripts\python.exe run_pet.py
```

### 2. 运行单元测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### 3. 打包绿色版与 Windows 安装包

```powershell
# 需确保 assets/pet/hd 与 assets/pet/light 素材已就位
.\.venv\Scripts\python.exe packaging\build_win.py
```

* 先通过 **PyInstaller** 在 `dist/JiminaiPet/` 生成绿色可运行目录；
* 若本机已安装 **Inno Setup 6**（`ISCC.exe`），将自动继续编译图形化安装包 `dist/JiminaiPet-1.1.1-Setup.exe`。

### 4. 自定义 / 新增动作素材

* 可参考 [docs/素材生成提示词指南.md](docs/素材生成提示词指南.md) 制作新的绿幕动作视频，放入 `assets/raw/` 后使用 `tools/process_assets.py` 按单个动作编译，再于控制台「设定中心 → 热重载动作包」生效。
* ⚠️ **注意**：角色设定为左右不对称（粉紫/琥珀金异瞳、右侧大四角星发饰、左侧腿环），制作素材时请勿水平镜像；若已有精调 WebP，切勿全量运行 `--force`。

---

## 📋 更新日志

### v1.1.1（2026-12-08 · 强烈推荐升级）
* ⚡ **动画引擎重构与史诗级内存优化**：彻底修复旧版后台全量预解码导致占用 5~10 GB 内存的严重 Bug！升级为 **「渐进式边解边播 + 动态渲染分辨率 + 自动裁透明边 + 单帧透明 WebP 压缩常驻」** 架构：
  * 整进程内存占用从 **5.5~11 GB 暴降至 ~150~250 MB**（直降 95%+）；
  * 首次触发 685 帧超长动作仅需 **~0.08 秒首帧秒开**；
  * 已播过的动作全部轻量常驻内存（仅 6~24 MB/动作），**再次触发 0.002 秒瞬切零等待**。

### v1.1.0（⚠️ 存在严重内存 Bug，仅用于备份，请勿下载）
* 🎵 **新增本地音乐软件联动与三段式小音箱唱歌动画**（`music_speaker`，685 帧 48fps，支持 `loopSpeed` 节拍控制与几何矢量音符飘出）。
* 📊 **新增脚下 24 段实时 FFT 星空音乐频谱 + 曲目跑马灯条**（基于 `PyAudioWPatch` WASAPI Loopback，零麦克风权限需求）。
* 📷 **新增全局热键区域截图（默认 `Ctrl+Shift+A`）+ 独立多模态 AI 识图助手浮窗**（多屏 HiDPI 适配、4 个快捷提问、连续追问与转入控制台）。
* 🧠 **升级模型配置中心**：内置 Gemini / DeepSeek / OpenAI 兼容三类预设下拉菜单、支持异步拉取可用模型列表，并新增「截图识图独立模型配置」。

### v1.0.0（⚠️ 存在严重内存 Bug，仅用于备份，请勿下载）
* 🐱 完成全套核心透明无边框猫娘桌宠、20 套 48fps 透明动态 WebP 动作（HD/Light 双档）、隐藏「小猫哈气」双行漫画气泡与音效、PCM16 真实音量控制、Antigravity + Codex 双引擎监控与 Codex 额度面板、星空三视图控制台与 Inno Setup 图形化安装包。
