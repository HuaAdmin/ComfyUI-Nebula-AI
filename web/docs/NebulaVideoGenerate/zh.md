# 🎬 Nebula AI 视频生成 (`NebulaVideoGenerate`)

支持 **Google Veo 3.1**、**Muse Video v2 (图视音多模态)**、**Omni Flash**、**MiniMax H3 Max**、**Seedance** 等视频大模型。

## 常见连线方式
- **文生视频 (`t2v`)**：什么图都不连，直接写提示词即可。
- **图生视频 (`i2v`)**：把图片连到 `first_frame`（上传文件名自动清洗为纯 ASCII，避免 Muse Video 等上游因中文文件名报 400）。
- **首尾帧平滑过渡 (`flf2v`)**：同时连入 `first_frame` 和 `last_frame`（推荐选择 `veo_3_1-lite-hd-fl` 或 `muse-video-v2-fl`）。
- **超 10 秒分段续拍串联**：可将本节点输出的 **`last_frame`（末帧图像）** 直接连入下一个 `NebulaVideoGenerate` 节点的 `first_frame`，实现多段无缝续拍与角色/场景一致锁定。
- **导演提示词分流优化**：开启 `optimize_prompt` 后可通过 `prompt_tier` 选择 `micro_realism`（微生理近景档）或 `strong_motion`（强动词动态档），并自动传入 `enable_audio` 与参考素材数量。
- **保存与播放**：节点执行完成后会**直接在节点下方内嵌播放**，同时已自动保存 `.mp4` 到 ComfyUI 的 `output/nebula_video/` 目录，并可把 `video` 输出端直接连给 ComfyUI 原生 `SaveVideo` 节点！
