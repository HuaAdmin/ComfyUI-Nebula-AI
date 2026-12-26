# 🎨 Nebula 修图 / 重绘 / 抠图 / 拆图层 (`NebulaImageEdit`)

专为常见修图工作流精简的快捷节点，连上 `LoadImage` 就能直接跑：
- **`i2i`（图生图改款）**：换服装、换背景、换风格、产品精修。
- **`inpaint`（蒙版局部重绘）**：在 `LoadImage` 上右键打开 **MaskEditor** 涂抹需要修改的位置，连入 `mask` 即可精准局部替换。
- **`cutout`（透明主体抠图）**：推荐使用 `gemini-nano-banana-3`，自动输出 RGB 图像与透明 Alpha `masks`。
- **`layer_split`（海报四图层拆解）**：推荐使用 `gemini-nano-banana-3`，配合 **🧩 Nebula 四图层拆解分离** 一键得到背景、主体、光影装饰、文字 4 个独立图层！
