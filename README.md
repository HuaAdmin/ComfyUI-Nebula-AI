# 🌌 ComfyUI-Nebula-AI — Nebula AI 全模态创作工坊官方 ComfyUI 插件

[![GitHub Release](https://img.shields.io/github/v/release/HuaAdmin/ComfyUI-Nebula-AI?color=0ea5e9)](https://github.com/HuaAdmin/ComfyUI-Nebula-AI/releases)
[![npm version](https://img.shields.io/npm/v/comfyui-nebula-ai?color=14b8a6)](https://www.npmjs.com/package/comfyui-nebula-ai)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

[English Documentation](./README_EN.md) · [📘 小白保姆级分步教程](./docs/BEGINNER_GUIDE.md) · [🔑 获取 API Key](https://ainebula.cc/developer)

> **让你的 ComfyUI 无需昂贵本地显存，一键调用全部顶级图像与视频大模型！**  
> 原生支持 **Nano Banana 3 (8K / 透明抠图 / 四图层拆解 / 矢量 SVG)**、**GPT Image 2.6**、**Muse Image 2.0**、**Google Veo 3.1 (1080p & 首尾帧)**、**Muse Video v2 (最高 60 秒图视音多模态)**、**Omni Flash**、**MiniMax H3 Max**、**Seedance** 与 **AI 商业视觉总监/电影导演提示词优化**。

---

## ✨ 为什么 ComfyUI 用户会爱上它？

- **零额外复杂依赖，下载重启就能用**：只使用 ComfyUI 自带的 `torch / numpy / Pillow / requests`，告别 `pip` 报错！
- **API Key 只填一次，分享工作流绝不泄露**：在 ComfyUI 右上角「⚙️ 设置 → Nebula AI 创作工坊」填一次即全局生效，密钥仅保存在本地 `config.json`（不写入工作流 JSON 和图片元数据）。
- **云端模型自动同步**：Nebula 后台上新模型后，右键节点点一下「🔄 刷新云端模型列表」就能直接选，不用改代码。
- **真正懂 ComfyUI 的节点习惯**：
  - 画布右键 `LoadImage` → 打开 **MaskEditor 涂抹蒙版**，直接连入即可精准局部重绘；
  - 专用 **📦 多参考图打包节点** 支持不同分辨率/宽高比图片直接融合（不报尺寸不一致错误、不强行裁切）；
  - **🎬 视频节点** 自动保存 `.mp4`、兼容 ComfyUI 原生 `SaveVideo` 并在**节点里直接播放预览**；
  - 内置 **实时进度条**，点击 ComfyUI 的 **取消 (Cancel)** 按钮可随时中断；
  - 内置 **`seed` 缓存防误扣分**：参数不变重复点运行会直接复用缓存结果，绝不白花积分！
- **开箱即用**：内置 **5 套现成工作流模板**、**全中文界面翻译**与 **节点内嵌帮助面板 (`?`)**。

---

## 🚀 3 分钟极速安装（任选一种你最顺手的方式）

### 第一步：获取 API Key（1 分钟）
1. 打开 **[Nebula AI 开发者中心](https://ainebula.cc/developer)** 并登录账号（新用户自带体验积分）。
2. 点击「创建 API Key」，复制以 `nb_sk_live_` 开头的密钥。

---

### 第二步：安装插件到 ComfyUI（3 种方式任选 1 种）

#### ⭐ 方式 A：NPM 一条命令全自动安装（最省心，顺便帮你配好 Key！）

打开终端（Windows 按 `Win + R` 输入 `powershell` 回车；macOS 打开「终端」），粘贴运行：

```bash
npx -y comfyui-nebula-ai@latest install --api-key "nb_sk_live_你的密钥"
```

> 💡 如果你的 ComfyUI 装在自定义目录（例如 D 盘的秋葉整合包或便携包），加上 `--comfyui-dir` 即可：
> ```bash
> npx -y comfyui-nebula-ai@latest install --comfyui-dir "D:\ComfyUI-aki-v1.4" --api-key "nb_sk_live_你的密钥"
> ```
> 后续想一键升级插件（会自动保留你的 API Key）：
> ```bash
> npx -y comfyui-nebula-ai@latest update
> ```

---

#### 方式 B：通过 ComfyUI-Manager 或 Git 安装（老玩家常用）

- **ComfyUI-Manager**：打开 Manager → **Install via Git URL** → 粘贴下方地址安装后重启：
  ```text
  https://github.com/HuaAdmin/ComfyUI-Nebula-AI
  ```
- **手动 Git Clone**：进入你的 `ComfyUI/custom_nodes/` 目录运行：
  ```bash
  git clone https://github.com/HuaAdmin/ComfyUI-Nebula-AI.git
  ```

---

#### 方式 C：纯小白零命令下载压缩包（完全不用碰黑框！）

1. 打开 **[GitHub Releases 页面](https://github.com/HuaAdmin/ComfyUI-Nebula-AI/releases)**，下载最新版的 `ComfyUI-Nebula-AI.zip`（或点击页面绿色 `Code` → `Download ZIP`）。
2. 解压后，将文件夹重命名为 **`ComfyUI-Nebula-AI`**。
3. 把整个文件夹放进你的 ComfyUI 的 **`custom_nodes`** 目录里，最终路径类似：
   - 官方便携包：`ComfyUI_windows_portable\ComfyUI\custom_nodes\ComfyUI-Nebula-AI\__init__.py`
   - 秋葉整合包：`ComfyUI-aki-v1.4\custom_nodes\ComfyUI-Nebula-AI\__init__.py`
   - ComfyUI Desktop 桌面版：`我的文档\ComfyUI\custom_nodes\ComfyUI-Nebula-AI\__init__.py`

---

### 第三步：重启 ComfyUI 并填入 Key（用方式 A 安装的已自动填好，直接跳到第 2 步！）

1. **重启 ComfyUI** 后，点击右上角 **⚙️ 设置 (Settings)** → 左侧找到 **Nebula AI 创作工坊** → 粘贴你的 `nb_sk_live_...` API Key 即可自动保存。
2. 点击左上角 **工作流 (Workflow) → 浏览模板 (Browse Templates) → ComfyUI-Nebula-AI**，直接打开现成的模板工作流，点击 **运行 (Queue)**！

> 📖 还是不太会找目录或连线？请看我们的 **[📘 零基础小白图文保姆教程](./docs/BEGINNER_GUIDE.md)**！

---

## 🧩 10 个节点速查表（我该用哪个节点？）

在 ComfyUI 画布空白处 **双击鼠标左键**，直接输入 **`nebula`** 或中文关键词（如 `文生图`、`抠图`、`视频`、`提示词`）即可找到全部节点：

| 节点名称 | 适用场景（大白话） | 主要输出 |
| :--- | :--- | :--- |
| **🌌 Nebula 文生图 / 图生图** | 日常画图主力节点：文生图、最多 14 张参考图融合、局部重绘、透明抠图、四图层拆解、矢量 SVG 全支持 | `images`、`masks`、`svg_text`、`task_info` |
| **🎨 Nebula 修图 / 重绘 / 抠图 / 拆图层** | 已有原图想改图、涂抹蒙版换装/去路人、一键抠透明背景或拆 4 个海报图层 | `images`、`masks`、`task_info` |
| **🎬 Nebula AI 视频生成** | 文生视频、图生视频、首尾帧平滑过渡、图视音多模态长视频（内置播放器 + 直连 `SaveVideo`） | `video (VIDEO)`、`preview_frame`、`video_path`、`video_url` |
| **✨ Nebula AI 提示词优化** | 不会写复杂提示词？写一句大白话，AI 视觉总监/电影导演帮你扩写成大片级提示词或时间轴分镜 | `optimized_prompt`、`info` |
| **📦 Nebula 多参考图打包** | 想把 2~14 张**不同大小/横竖屏混搭**的参考图塞给模型又不裁切？用它打包连到 `image_pack`！ | `image_pack`、`count` |
| **🧩 Nebula 四图层拆解分离** | 把 `layer_split` 出来的 4 张图自动拆成：背景层、主体+蒙版、光影装饰+蒙版、文字+蒙版 | 4 组独立图层与透明蒙版 |
| **💾 Nebula 保存矢量 SVG** | 把 SVG 模式生成的矢量代码直接保存成 `.svg` 文件（存到 `output/nebula_svg/`） | `file_path` |
| **💰 Nebula 账户余额查询** | 一键看自己还剩多少积分、多少并发槽位 | `points_balance`、`available_slots`、`summary` |
| **🧮 Nebula 积分费用试算** | 跑大图/长视频前先零扣分算一下要花多少积分 | `total_points`、`can_submit`、`summary` |
| **🔑 Nebula API 配置 (可选覆盖)** | 平时不用！只有你想在某一个工作流里临时换另一个账号或自建站点时才连它 | `config` |

---

## 🎨 5 套内置开箱即用模板工作流

安装重启后，直接在 ComfyUI 菜单 **Workflow → Browse Templates → ComfyUI-Nebula-AI** 打开：

1. `01_Text2Image_Basic.json` — **最简文生图**（2 个节点，新手第一张图首选）
2. `02_PromptOptimize_HD_Image.json` — **AI 提示词优化 → 2K 高清生图**
3. `03_ImageEdit_Inpaint_MultiRef.json` — **LoadImage + MaskEditor 蒙版局部重绘**
4. `04_Cutout_And_4Layer_Split.json` — **海报四图层拆解并自动分离保存**
5. `05_Video_T2V_And_FirstLastFrame.json` — **Veo 3.1 1080p 电影级视频生成**

---

## 💡 高手私藏小技巧

- **右键任意 Nebula 节点**，可以直接：
  - `🔄 刷新 Nebula 云端模型列表`（不用重启 ComfyUI 就能同步后台最新模型）
  - `💰 试算当前节点积分消耗（零扣分）`
  - `🔑 测试 Nebula API 连通性与余额`
  - `🌐 打开 Nebula 开发者中心`
- **命令行随时体检**：在终端运行 `npx -y comfyui-nebula-ai doctor` 可一键检测插件路径、本地配置与积分余额。
- **环境变量支持（Docker / AutoDL / RunPod）**：支持直接配置 `NEBULA_API_KEY` 与 `NEBULA_API_BASE`。

---

## ❓ 常见问题急救箱

<details>
<summary><b>1. 装好重启了，为什么画布搜不到 Nebula 节点？</b></summary>

1. 确认文件夹结构是否正确：必须是 `ComfyUI/custom_nodes/ComfyUI-Nebula-AI/__init__.py`，**不要多嵌套一层**（例如 `ComfyUI-Nebula-AI-main/ComfyUI-Nebula-AI/`）。
2. 检查启动黑框日志里是否有报错，如果提示缺少 `requests`，用 ComfyUI 自带的 Python 安装即可（便携包运行 `python_embeded\python.exe -m pip install requests Pillow`）。
</details>

<details>
<summary><b>2. 报错提示「尚未配置 Nebula API Key」或 401/403 怎么办？</b></summary>

- **401**：在 ComfyUI 右上角「⚙️ 设置 → Nebula AI 创作工坊」检查是否填入了完整的 `nb_sk_live_...`（前后不要有多余空格）。
- **403 (`api_access_not_approved`)**：请先前往 **[开发者中心](https://ainebula.cc/developer)** 提交开放 API 权限申请并等待审核通过。
- **403 (`insufficient_scope`)**：创建 Key 时建议直接勾选「全功能创作」权限模板。
</details>

<details>
<summary><b>3. 为什么点第二次「运行 (Queue)」瞬间完成了，没有重新画一张？</b></summary>

这是插件专门设计的**防误扣分保护**！只要提示词和 `seed` 没变，ComfyUI 会直接复用上次生成的图片，**不会再扣你的积分**。想要重新生成不同效果，把 `seed` 改成随机（`randomize`）或手动改一个数字即可。
</details>

<details>
<summary><b>4. 视频生成报错超时怎么办？</b></summary>

长视频（尤其是 15~60 秒高清视频）渲染耗时较长，可在 ComfyUI 设置面板「Nebula AI → 任务最长等待秒数」调大到 `600` 或 `900`。即使本地等待超时，云端任务也会继续完成并在网站历史记录里保留，**绝不会重复扣分**。
</details>

---

## 📄 开源协议

本项目基于 [MIT License](./LICENSE) 开源。欢迎提交 Issue 或 Pull Request！
