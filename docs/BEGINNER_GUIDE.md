# 📘 ComfyUI-Nebula-AI 零基础小白保姆级教程

哪怕你今天是**第一次打开 ComfyUI**，照着下面这 4 步也能在 5 分钟内跑出你的第一张高清大图和 AI 视频！

---

## 第一步：找到你的 `ComfyUI` 安装目录

不知道自己的 ComfyUI 装在哪？对照下面这张表：

| 你用的版本 | 常见插件目录 (`custom_nodes`) 位置 |
| :--- | :--- |
| **ComfyUI Desktop 官方桌面版 (Windows)** | `我的文档\ComfyUI\custom_nodes\` |
| **ComfyUI 官方便携包 (Windows)** | `ComfyUI_windows_portable\ComfyUI\custom_nodes\` |
| **秋葉绘世整合包 (Windows)** | `ComfyUI-aki-v1.x\custom_nodes\`（可在启动器右侧点「打开根目录」） |
| **macOS 桌面版 / 本地版** | `~/Documents/ComfyUI/custom_nodes/` 或 `~/ComfyUI/custom_nodes/` |
| **AutoDL / 云端算力主机 (Linux)** | `/root/ComfyUI/custom_nodes/` 或 `/root/autodl-tmp/ComfyUI/custom_nodes/` |

---

## 第二步：装上插件并重启 ComfyUI

### 最简单的方法（推荐 · 自动帮你填好 API Key）
1. 打开 [https://ainebula.cc/developer](https://ainebula.cc/developer) 创建一个 API Key（`nb_sk_live_...`）。
2. 打开命令行（Windows 按 `Win + R` 输入 `powershell` 回车），把下面命令里的路径和密钥换成你的，回车执行：
   ```bash
   npx -y comfyui-nebula-ai@latest install --comfyui-dir "你的ComfyUI路径" --api-key "nb_sk_live_你的密钥"
   ```
3. 看到 `🎉 安装成功！` 后，**完全关闭并重新打开 ComfyUI**。

### 不想用命令行的方法（纯鼠标操作）
1. 在 GitHub Releases 下载 `ComfyUI-Nebula-AI.zip` 并解压。
2. 把整个 `ComfyUI-Nebula-AI` 文件夹拖进上面找到的 `custom_nodes` 文件夹里。
   - ✅ 正确路径：`custom_nodes/ComfyUI-Nebula-AI/__init__.py`
   - ❌ 错误路径：`custom_nodes/ComfyUI-Nebula-AI/ComfyUI-Nebula-AI/__init__.py`（多套了一层文件夹会找不到节点！）
3. **重启 ComfyUI**。
4. 点击界面右上角的 **⚙️ 设置图标** → 左侧点击 **Nebula AI 创作工坊** → 把 `nb_sk_live_...` 粘贴进 **Nebula API 密钥** 框里即可自动生效。

---

## 第三步：5 个最常见玩法手把手教学

> 💡 **懒人捷径**：以下 5 种玩法我们都已经做成现成模板！在 ComfyUI 左上角点 **工作流 (Workflow) → 浏览模板 (Browse Templates) → ComfyUI-Nebula-AI** 就能一键载入。

### 玩法 1：文生图（30 秒出第一张 2K/4K 大片）
1. 打开模板 `01_Text2Image_Basic.json`。
2. 在 **🌌 Nebula 文生图 / 图生图** 节点的文本框里写下你想画的内容（直接写中文就行！）。
3. 选好 `aspect_ratio`（比如 `3:4` 竖版海报 / `16:9` 横屏壁纸）和 `resolution`（`2K` 或 `4K`）。
4. 点击蓝色 **运行 (Queue)** 按钮，等进度条跑完，右侧 `SaveImage` 就会显示成图并自动保存到你的 `output` 文件夹！

### 玩法 2：不会写提示词？让 AI 视觉总监帮你扩写
1. 打开模板 `02_PromptOptimize_HD_Image.json`。
2. 在左侧 **✨ Nebula AI 提示词优化** 里只写一句大白话（比如「极简高端咖啡海报，冰美式，光影高级」）。
3. 点击运行，优化后的商业大片级提示词会自动传给右侧生图节点，直接出图！
   - 也可以只在生图节点里把 **`自动优化提示词`** 开关拨成开启，连一个节点都不用多加！

### 玩法 3：局部涂抹重绘（给人物换衣服 / P 掉路人）
1. 打开模板 `03_ImageEdit_Inpaint_MultiRef.json`。
2. 在左侧 `LoadImage` 节点上传你的照片。
3. 在照片上 **点鼠标右键 → 在遮罩编辑器中打开 (Open in MaskEditor)**，用画笔涂抹你想修改的位置，点保存。
4. 在 **🎨 Nebula 修图 / 重绘 / 抠图 / 拆图层** 里把 `edit_mode` 保持为 `inpaint`，写上你想改的内容（比如「把衣服换成白色亚麻衬衫」），点击运行即可！

### 玩法 4：透明主体抠图 & 海报四图层拆解
- **透明抠图**：在 **🎨 Nebula 修图** 节点中选模型 `gemini-nano-banana-3`，`edit_mode` 选 `cutout`，直接运行即可得到带透明通道蒙版 `masks` 的主体图。
- **海报四图层拆解**：打开模板 `04_Cutout_And_4Layer_Split.json`，上传一张海报，运行后会自动拆成 **背景层、透明主体层、透明光影层、透明文字层** 并分别保存！

### 玩法 5：生成 1080p AI 视频 & 首尾帧平滑过渡
1. 打开模板 `05_Video_T2V_And_FirstLastFrame.json`。
2. **文生视频**：直接写运镜和动作描述，点运行。
3. **首尾帧过渡**：拖入两个 `LoadImage` 分别连到 `first_frame`（起始画面）和 `last_frame`（结束画面），模型选 `veo_3_1-lite-hd-fl` 或 `muse-video-v2-fl`，点击运行。
4. 完成后，**节点下方会直接出现视频播放器**，并且 `.mp4` 已经自动保存到 `ComfyUI/output/nebula_video/`！

---

## 第四步：省积分 & 排错小贴士

1. **先试算再跑图**：在任意 Nebula 节点上 **点鼠标右键 → `💰 试算当前节点积分消耗（零扣分）`**，提前看要花多少积分、余额够不够。
2. **随时查余额**：右键节点 → `🔑 测试 Nebula API 连通性与余额`。
3. **遇到报错看不懂？**：插件会把所有英文接口错误翻译成带排查建议的中文提示；如果仍解决不了，可以运行：
   ```bash
   npx -y comfyui-nebula-ai@latest doctor
   ```
   把输出结果发到 GitHub Issues，我们会第一时间帮你排查！
