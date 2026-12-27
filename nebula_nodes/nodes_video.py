"""AI video generation node supporting Veo 3.1, Muse Video v2, Omni Flash, MiniMax H3, and Seedance."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from .catalog import get_model_codes
from .client import NebulaAPIError, NebulaClient, build_idempotency_key
from .media import (
    audio_dict_to_wav_bytes,
    extract_video_boundary_frames,
    get_comfy_output_dir,
    pil_to_png_bytes,
    resolve_video_input_to_bytes,
    tensor_image_to_pil_list,
    wrap_comfy_video,
)

VIDEO_MODES = ["auto", "t2v", "i2v", "flf2v", "multi_ref"]
VIDEO_ASPECT_RATIOS = ["auto", "16:9", "9:16", "1:1", "4:3", "3:4", "2:3", "3:2", "21:9"]
VIDEO_RESOLUTIONS = ["auto", "480p", "720p", "768p", "1080p"]
VIDEO_SIZE_PRESETS = ["auto", "1920x1080", "1080x1920", "1280x720", "720x1280"]


class NebulaVideoGenerate:
    """All-in-one Nebula AI video generation node with native SaveVideo compatibility & inline preview."""

    CATEGORY = "Nebula AI 🌌/核心创作"
    FUNCTION = "generate_video"
    RETURN_TYPES = ("VIDEO", "IMAGE", "STRING", "STRING", "STRING", "IMAGE")
    RETURN_NAMES = ("video", "preview_frame", "video_path", "video_url", "task_info", "last_frame")
    OUTPUT_NODE = True
    DESCRIPTION = (
        "调用 Nebula AI Studio 全系列视频模型（Google Veo 3.1、Muse Video v2、Omni Flash、MiniMax H3、Seedance），"
        "支持文生视频、图生视频、首尾帧平滑过渡与图/视/音多模态参考；输出原生 VIDEO（可直连 SaveVideo）并自动保存到 output/nebula_video/。"
    )
    SEARCH_ALIASES = [
        "nebula video",
        "视频生成",
        "文生视频",
        "图生视频",
        "首尾帧",
        "veo",
        "muse video",
        "omni flash",
        "minimax",
        "seedance",
    ]

    @classmethod
    def INPUT_TYPES(cls):
        video_models = get_model_codes("video")
        return {
            "required": {
                "model": (
                    video_models,
                    {
                        "default": video_models[0],
                        "tooltip": "选择视频模型（首尾帧请选带 -fl 或支持 flf2v 的型号；长视频多模态推荐 muse-video-v2）",
                    },
                ),
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "placeholder": "描述运镜、主体动作与光影变化，例如：缓慢推进镜头，雨夜赛博霓虹街道上一辆复古跑车缓缓驶过水洼溅起水花，电影级 35mm 质感",
                        "tooltip": "视频导演提示词（可先用「Nebula AI 提示词优化」节点生成分镜脚本）",
                    },
                ),
                "task_mode": (
                    VIDEO_MODES,
                    {
                        "default": "auto",
                        "tooltip": "auto 会根据连入素材自动判断 t2v / i2v / flf2v / multi_ref",
                    },
                ),
                "aspect_ratio": (
                    VIDEO_ASPECT_RATIOS,
                    {"default": "16:9", "tooltip": "画幅比例（16:9 横屏 / 9:16 竖屏短视频 / 1:1 方形）"},
                ),
                "resolution": (
                    VIDEO_RESOLUTIONS,
                    {"default": "auto", "tooltip": "清晰度档位（Veo 建议配合下方 size_preset 使用）"},
                ),
                "seconds": (
                    "INT",
                    {
                        "default": 5,
                        "min": 3,
                        "max": 60,
                        "step": 1,
                        "tooltip": "视频时长（秒）：Muse Video v2 支持 3~60s，Omni Flash 支持 3~15s，MiniMax 支持 4~25s，Seedance 支持 5/10s",
                    },
                ),
                "seed": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 0xFFFFFFFFFFFFFFFF,
                        "tooltip": "固定 seed 可复用 ComfyUI 缓存防止重复扣分；需要重新生成请修改 seed",
                    },
                ),
            },
            "optional": {
                "first_frame": ("IMAGE", {"tooltip": "可选起始首帧图片（连入后用于 i2v 或首尾帧过渡）"}),
                "last_frame": ("IMAGE", {"tooltip": "可选结束尾帧图片（与 first_frame 同时连入自动启用首尾帧 flf2v）"}),
                "ref_images": ("IMAGE", {"tooltip": "可选多参考图批次"}),
                "image_pack": ("NEBULA_IMAGE_LIST", {"forceInput": True, "tooltip": "可选多尺寸参考图包"}),
                "ref_video_path": (
                    "STRING",
                    {"default": "", "placeholder": "可选：本地参考视频 .mp4 路径", "tooltip": "用于视频动作/运镜参考或续拍"},
                ),
                "ref_audio": ("AUDIO", {"tooltip": "可选：ComfyUI AUDIO 音轨（自动转 WAV 上传供 Muse/MiniMax 参考）"}),
                "size_preset": (
                    VIDEO_SIZE_PRESETS,
                    {"default": "auto", "tooltip": "Veo 3.1 专用尺寸预设（1920x1080 / 1080x1920 / 1280x720 / 720x1280）"},
                ),
                "enable_audio": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "label_on": "开启原生音轨",
                        "label_off": "静音画面",
                        "tooltip": "适用于支持原生音轨的模型（如 Muse Video v2 / Seedance）",
                    },
                ),
                "optimize_prompt": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "自动优化导演提示词",
                        "label_off": "原样使用提示词",
                        "tooltip": "开启后自动调用 Nebula 电影导演模型升级运镜、微生理/强动词分流与时间轴分镜",
                    },
                ),
                "prompt_tier": (
                    ["auto", "micro_realism", "strong_motion"],
                    {
                        "default": "auto",
                        "tooltip": "仅在开启「自动优化导演提示词」时生效：auto=自动分流 | micro_realism=微生理近景档 | strong_motion=强动词动态档",
                    },
                ),
                "save_prefix": ("STRING", {"default": "NebulaVideo", "tooltip": "本地保存 MP4 文件名前缀"}),
                "extra_json": (
                    "STRING",
                    {
                        "default": "",
                        "placeholder": '可选扩展参数 JSON，例如 {"minimax_speed": 3, "minimax_combat": true}',
                        "tooltip": "高级扩展参数（muse_style / muse_video_mode / minimax_speed / minimax_combat 等）",
                    },
                ),
                "config": ("NEBULA_CONFIG", {"forceInput": True}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, **kwargs):
        return True

    def generate_video(
        self,
        model: str,
        prompt: str,
        task_mode: str = "auto",
        aspect_ratio: str = "16:9",
        resolution: str = "auto",
        seconds: int = 5,
        seed: int = 0,
        first_frame=None,
        last_frame=None,
        ref_images=None,
        image_pack=None,
        ref_video_path: str = "",
        ref_audio=None,
        size_preset: str = "auto",
        enable_audio: bool = True,
        optimize_prompt: bool = False,
        prompt_tier: str = "auto",
        save_prefix: str = "NebulaVideo",
        extra_json: str = "",
        config: Optional[Dict[str, Any]] = None,
    ):
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("视频提示词 (prompt) 不能为空。")

        client = NebulaClient(override=config)

        # Collect ordered images: [first_frame, last_frame, ...other refs]
        uploaded_images: List[str] = []
        first_url = ""
        last_url = ""

        if first_frame is not None:
            pils = tensor_image_to_pil_list(first_frame)
            if pils:
                first_url = client.upload_bytes(
                    pil_to_png_bytes(pils[0]),
                    filename="first_frame.png",
                    mime_type="image/png",
                    asset_type="image",
                )
                uploaded_images.append(first_url)

        if last_frame is not None:
            pils = tensor_image_to_pil_list(last_frame)
            if pils:
                last_url = client.upload_bytes(
                    pil_to_png_bytes(pils[0]),
                    filename="last_frame.png",
                    mime_type="image/png",
                    asset_type="image",
                )
                uploaded_images.append(last_url)

        extra_pils: List[Any] = []
        if ref_images is not None:
            extra_pils.extend(tensor_image_to_pil_list(ref_images))
        if isinstance(image_pack, list):
            for item in image_pack:
                if hasattr(item, "save"):
                    extra_pils.append(item)
                elif item is not None:
                    extra_pils.extend(tensor_image_to_pil_list(item))
        for idx, pil_img in enumerate(extra_pils):
            u = client.upload_bytes(
                pil_to_png_bytes(pil_img),
                filename=f"video_ref_{idx + 1}.png",
                mime_type="image/png",
                asset_type="image",
            )
            uploaded_images.append(u)

        uploaded_videos: List[str] = []
        if ref_video_path and ref_video_path.strip():
            v_bytes, v_name = resolve_video_input_to_bytes(ref_video_path.strip())
            if v_bytes:
                v_url = client.upload_bytes(
                    v_bytes,
                    filename=v_name or "ref_video.mp4",
                    mime_type="video/mp4",
                    asset_type="video",
                    duration_sec=float(seconds),
                )
                uploaded_videos.append(v_url)

        uploaded_audios: List[str] = []
        if ref_audio is not None:
            wav_bytes, dur = audio_dict_to_wav_bytes(ref_audio)
            a_url = client.upload_bytes(
                wav_bytes,
                filename="ref_audio.wav",
                mime_type="audio/wav",
                asset_type="audio",
                duration_sec=dur,
            )
            uploaded_audios.append(a_url)

        effective_mode = task_mode
        if effective_mode == "auto":
            if first_url and last_url:
                effective_mode = "flf2v"
            elif uploaded_videos or uploaded_audios or len(uploaded_images) > 1:
                effective_mode = "multi_ref"
            elif uploaded_images:
                effective_mode = "flf2v" if model.endswith("-fl") else "i2v"
            else:
                effective_mode = "t2v"

        used_prompt = clean_prompt
        if optimize_prompt:
            director_params: Dict[str, Any] = {"audio": bool(enable_audio)}
            if prompt_tier and prompt_tier != "auto":
                director_params["prompt_tier"] = prompt_tier
            opt_payload: Dict[str, Any] = {
                "studio_type": "video",
                "prompt": clean_prompt,
                "model_code": model,
                "task_mode": effective_mode,
                "seconds": seconds,
                "director_params": director_params,
            }
            if aspect_ratio != "auto":
                opt_payload["aspect_ratio"] = aspect_ratio
            if resolution != "auto":
                opt_payload["resolution"] = resolution
            if first_url:
                opt_payload["first_frame_url"] = first_url
            if last_url:
                opt_payload["last_frame_url"] = last_url
            if uploaded_images:
                opt_payload["images"] = uploaded_images[:4]
            if uploaded_videos:
                opt_payload["ref_video_count"] = len(uploaded_videos)
            if uploaded_audios:
                opt_payload["ref_audio_count"] = len(uploaded_audios)
            opt_res = client.optimize_prompt(opt_payload)
            if opt_res.get("optimized_prompt"):
                used_prompt = str(opt_res["optimized_prompt"]).strip()

        extra: Dict[str, Any] = {}
        if extra_json and extra_json.strip():
            try:
                parsed = json.loads(extra_json)
                if isinstance(parsed, dict):
                    extra.update(parsed)
            except Exception as exc:
                raise ValueError(f"extra_json 格式不是合法 JSON：{exc}") from exc

        if "muse" in model.lower():
            extra.setdefault("muse_audio", bool(enable_audio))
        if "seedance" in model.lower():
            extra.setdefault("seedance_audio", bool(enable_audio))

        params: Dict[str, Any] = {
            "task_mode": effective_mode,
            "seconds": int(seconds),
        }
        if aspect_ratio != "auto":
            params["aspect_ratio"] = aspect_ratio
        if resolution != "auto":
            params["resolution"] = resolution
        if size_preset != "auto":
            params["custom_size"] = size_preset
        if effective_mode == "flf2v" or (first_url and last_url):
            params["first_last_frame"] = True
        if uploaded_images:
            params["images"] = uploaded_images
        if uploaded_videos:
            params["videos"] = uploaded_videos
        if uploaded_audios:
            params["audios"] = uploaded_audios
        if extra:
            params["extra"] = extra

        idem_key = build_idempotency_key(
            "vid",
            {"model": model, "prompt": used_prompt, "params": params, "seed": seed},
        )

        # Video tasks can take several minutes; allow at least 600s if user left default shorter.
        video_timeout = max(600, client.timeout_sec)
        tasks, meta = client.submit_and_wait_tasks(
            model_code=model,
            prompt=used_prompt,
            count=1,
            params=params,
            idempotency_key=idem_key,
            poll_interval_sec=3.0,
            timeout_sec=video_timeout,
        )

        task = tasks[0]
        outputs = task.get("outputs") if isinstance(task.get("outputs"), list) else []
        video_url = ""
        for out in outputs:
            if isinstance(out, dict) and out.get("public_url"):
                video_url = client.absolutize_url(str(out["public_url"]))
                break
        if not video_url:
            raise NebulaAPIError(f"视频任务 {task.get('task_no')} 已完成，但未返回可下载的视频地址。")

        raw_video, mime = client.download_bytes(video_url, timeout=240.0)
        ext = "webm" if "webm" in mime else "mp4"

        out_dir = get_comfy_output_dir("nebula_video")
        safe_prefix = "".join(ch for ch in (save_prefix or "NebulaVideo") if ch.isalnum() or ch in ("-", "_")) or "NebulaVideo"
        task_no = str(task.get("task_no") or time.strftime("%Y%m%d_%H%M%S"))
        filename = f"{safe_prefix}_{task_no}.{ext}"
        dest_path = out_dir / filename
        dest_path.write_bytes(raw_video)

        video_obj = wrap_comfy_video(str(dest_path))
        preview_frame, last_frame_tensor = extract_video_boundary_frames(str(dest_path))

        cost = int(task.get("cost_points") or 0)
        balance = meta.get("points_balance")
        bal_text = f" | 剩余积分: {balance}" if balance is not None else ""
        banner = f"🎬 视频已保存 ({filename}) | 消耗 {cost} 积分{bal_text}"

        info_json = json.dumps(
            {
                "task_no": task_no,
                "model_code": model,
                "task_mode": effective_mode,
                "cost_points": cost,
                "points_balance": balance,
                "video_path": str(dest_path),
                "video_url": video_url,
                "prompt": used_prompt,
            },
            ensure_ascii=False,
            indent=2,
        )

        return {
            "ui": {
                "nebula_status": [banner],
                "nebula_video": [
                    {
                        "filename": filename,
                        "subfolder": "nebula_video",
                        "type": "output",
                        "format": f"video/{ext}",
                    }
                ],
            },
            "result": (video_obj, preview_frame, str(dest_path), video_url, info_json, last_frame_tensor),
        }
