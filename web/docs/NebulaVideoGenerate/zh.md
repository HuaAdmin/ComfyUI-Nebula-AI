# 🎬 Nebula AI 视频生成 (`NebulaVideoGenerate`)

支持 **Google Veo 3.1**、**Muse Video v2 (最高 60 秒 + 图视音参考)**、**Omni Flash**、**MiniMax H3 Max**、**Seedance** 等视频大模型。

## 常见连线方式
- **文生视频 (`t2v`)**：什么图都不连，直接写提示词即可。
- **图生视频 (`i2v`)**：把图片连到 `first_frame`。
- **首尾帧平滑过渡 (`flf2v`)**：同时连入 `first_frame` 和 `last_frame`（推荐选择 `veo_3_1-lite-hd-fl` 或 `muse-video-v2-fl`）。
- **保存与播放**：节点执行完成后会**直接在节点下方内嵌播放**，同时已自动保存 `.mp4` 到 ComfyUI 的 `output/nebula_video/` 目录，并可把 `video` 输出端直接连给 ComfyUI 原生 `SaveVideo` 节点！
