# 🌌 Nebula 文生图 / 图生图 (`NebulaImageGenerate`)

全能型云端生图节点，直接对接 **Nebula AI 全模态创作工坊**，无需本地高配显卡即可调用 Nano Banana 3/Pro/Flash、GPT Image 2.6、Muse Image 2.0、Grok 等模型。

## 小白 3 步快速用法
1. 点击 ComfyUI 右上角 **⚙️ 设置 → Nebula AI 创作工坊**，填入你的 `nb_sk_live_...` API Key（只需填一次）。
2. 在本节点输入中文或英文 **画面提示词**，选好 **生图模型**、**画幅比例** 与 **清晰度**。
3. 把 `images` 输出端连到 **保存图像 (`SaveImage`)** 或 **预览图像 (`PreviewImage`)**，点击 **运行 (Queue)**！

## 进阶玩法
- **图生图 / 多图融合**：把 `LoadImage` 直接连到 `image_1`~`image_4`，保持 `task_mode = auto` 即可自动切换为图生图。需要超过 4 张不同尺寸参考图时，配合 **📦 Nebula 多参考图打包** 连入 `image_pack`。
- **局部重绘**：右键 `LoadImage` → **在遮罩编辑器中打开 (MaskEditor)** 涂抹要修改的区域，将 `IMAGE` 连到 `image_1`、`MASK` 连到 `mask`，即自动进入局部重绘。
- **防止误扣分**：只要 `seed` 保持不变，ComfyUI 会自动复用缓存结果，不会重复提交扣分；想重新生成一张时把 `seed` 改一个数字（或设为随机）即可。
- **右键快捷键**：在节点上点鼠标右键可随时「🔄 刷新云端模型」「💰 零扣分试算积分」「🔑 查余额」。
