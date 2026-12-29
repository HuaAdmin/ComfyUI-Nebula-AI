"""AI video generation node supporting Veo 3.1, Muse Video v2, Omni Flash, MiniMax H3, and Seedance."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from .catalog import get_model_capabilities, get_model_codes, pick_nearest_option
from .client import NebulaAPIError, NebulaClient, build_idempotency_key
from .media import (
    audio_dict_to_wav_bytes,
    extract_video_boundary_frames,
    get_comfy_output_dir,
    pil_to_upload_bytes,
    probe_video_duration_sec,
    resolve_video_input_to_bytes,
    tensor_image_to_pil_list,
    wrap_comfy_video,
)

VIDEO_MODES = ["auto", "t2v", "i2v", "flf2v", "multi_ref"]
VIDEO_ASPECT_RATIOS = ["auto", "16:9", "9:16", "1:1", "4:3", "3:4", "2:3", "3:2", "21:9"]
VIDEO_RESOLUTIONS = ["auto", "480p", "720p", "768p", "1080p"]
VIDEO_SIZE_PRESETS = ["auto", "1920x1080", "1080x1920", "1280x720", "720x1280"]

# Map legacy/UI extra_fields aliases to the exact keys consumed by Nebula backend providers
# (see backend/internal/provider/zygapi.go, sub2api.go & frontend VideoStudioView.vue).
_EXTRA_KEY_ALIASES: Dict[str, str] = {
    "muse_audio": "audio",
    "muse_style": "style",
    "muse_video_mode": "video_mode",
    "muse_use_preset": "use_preset",
    "seedance_audio": "generate_audio",
    "minimax_speed": "speed",
    "minimax_combat": "combat_enhancement",
    "minimax_optimize_prompt": "optimize_prompt",
    "minimax_include_video_audio": "include_video_audio",
}


def _normalize_video_extra(
    model: str,
    raw_extra: Dict[str, Any],
    enable_audio: bool,
    caps: Dict[str, Any],
) -> Dict[str, Any]:
    """Translate user extra_json aliases into exact backend provider keys and apply audio flag."""
    normalized: Dict[str, Any] = {}
    for k, v in raw_extra.items():
        mapped = _EXTRA_KEY_ALIASES.get(k, k)
        normalized[mapped] = v

    model_lower = model.lower()
    extra_fields = [str(x) for x in (caps.get("extra_fields") or [])]

    supports_muse_audio = "muse_audio" in extra_fields or (not extra_fields and "muse" in model_lower and not model_lower.endswith("-fl"))
    supports_seedance_audio = "seedance_audio" in extra_fields or (not extra_fields and "seedance" in model_lower)

    if supports_muse_audio:
        normalized.setdefault("audio", bool(enable_audio))
    if supports_seedance_audio:
        normalized.setdefault("generate_audio", bool(enable_audio))

    # Strip minimax-h3-max-only key if user selected another minimax variant.
    if "combat_enhancement" in normalized and model_lower != "minimax-h3-max":
        normalized.pop("combat_enhancement", None)

    return normalized


def _validate_and_normalize_video_params(
    *,
    model: str,
    task_mode: str,
    aspect_ratio: str,
    resolution: str,
    size_preset: str,
    seconds: int,
    has_first_frame: bool,
    has_last_frame: bool,
    extra_image_count: int,
    has_ref_video: bool,
    ref_video_real_duration: Optional[float],
    has_ref_audio: bool,
) -> Tuple[str, str, str, str, int, List[str]]:
    """Fast-fail validation & capability normalization BEFORE uploading any video/audio/image assets."""
    caps = get_model_capabilities(model)
    warnings: List[str] = []

    if has_last_frame and not has_first_frame:
        raise ValueError("不能仅连接结束尾帧 (last_frame) 而留空起始首帧 (first_frame)，首尾帧模式必须先连入 first_frame。")

    total_images = (1 if has_first_frame else 0) + (1 if has_last_frame else 0) + extra_image_count

    effective_mode = task_mode
    if effective_mode == "auto":
        if has_first_frame and has_last_frame:
            effective_mode = "flf2v"
        elif has_ref_video or has_ref_audio or total_images > 1:
            effective_mode = "multi_ref"
        elif total_images > 0:
            effective_mode = "flf2v" if model.lower().endswith("-fl") else "i2v"
        else:
            effective_mode = "t2v"

    # If model only supports flf2v (e.g. veo_3_1-lite-hd-fl / muse-video-v2-fl), auto-align mode when possible.
    supported_modes = [str(x).lower() for x in (caps.get("modes") or [])] if caps else []
    if supported_modes and effective_mode not in supported_modes:
        if effective_mode == "i2v" and "multi_ref" in supported_modes:
            effective_mode = "multi_ref"
        elif effective_mode == "i2v" and "flf2v" in supported_modes:
            effective_mode = "flf2v"
        elif effective_mode == "multi_ref" and "i2v" in supported_modes and not has_ref_video and not has_ref_audio:
            effective_mode = "i2v"
        else:
            raise ValueError(
                f"视频模型 [{model}] 不支持 {effective_mode} 模式（仅支持：{', '.join(supported_modes)}）。"
            )

    if effective_mode == "flf2v" and total_images == 0:
        raise ValueError(f"模型 [{model}] 处于首尾帧 (flf2v) 模式，请至少连入一张起始首帧图片 (first_frame)。")

    if caps:
        max_imgs = int(caps.get("max_ref_images") or 0)
        if max_imgs > 0 and total_images > max_imgs:
            raise ValueError(f"视频模型 [{model}] 最多支持 {max_imgs} 张参考图片，当前连入了 {total_images} 张。")

        max_vids = int(caps.get("max_ref_videos") or 0)
        if has_ref_video and max_vids <= 0:
            raise ValueError(f"视频模型 [{model}] 不支持参考视频 (ref_video_path)，请清空或切换为 muse-video-v2 / omni_flash / minimax-h3-max。")

        max_auds = int(caps.get("max_ref_audios") or 0)
        if has_ref_audio and max_auds <= 0:
            raise ValueError(f"视频模型 [{model}] 不支持参考音频 (ref_audio)，请断开或切换为 muse-video-v2 / minimax-h3-max。")

        if effective_mode == "flf2v" and (has_ref_video or has_ref_audio):
            raise ValueError("首尾帧 (flf2v) 模式不支持同时挂载参考视频或参考音频，请切换为 multi_ref 或断开视频/音频输入。")

        max_total = int(caps.get("max_total_refs") or 0)
        if max_total > 0:
            total_refs = total_images + (1 if has_ref_video else 0) + (1 if has_ref_audio else 0)
            if total_refs > max_total:
                raise ValueError(f"视频模型 [{model}] 参考素材合计不能超过 {max_total} 项（当前 {total_refs} 项）。")

    # Seconds validation / clamping
    effective_seconds = int(seconds)
    sec_options = [int(x) for x in (caps.get("seconds_options") or []) if isinstance(x, (int, float))] if caps else []
    if sec_options and effective_seconds not in sec_options:
        nearest = pick_nearest_option(effective_seconds, sec_options)
        raise ValueError(
            f"视频模型 [{model}] 不支持时长 {effective_seconds}s（可选：{', '.join(str(s) + 's' for s in sec_options)}；最接近 {nearest}s）。"
        )

    # Strict reference video duration match check (Omni Flash / MiniMax H3)
    if caps and caps.get("strict_video_sec_match") and has_ref_video and ref_video_real_duration is not None:
        rounded_vid_sec = int(round(ref_video_real_duration))
        if abs(ref_video_real_duration - float(effective_seconds)) > 0.6:
            raise ValueError(
                f"模型 [{model}] 要求参考视频真实时长与生成时长一致：检测到本地视频约 {ref_video_real_duration:.1f}s，"
                f"但当前 seconds={effective_seconds}s（建议将 seconds 改为 {rounded_vid_sec}s 或裁剪参考视频）。"
            )

    # Aspect ratio validation
    effective_ratio = aspect_ratio
    allowed_ratios = [str(x) for x in (caps.get("aspect_ratios") or [])] if caps else []
    if allowed_ratios and effective_ratio != "auto" and effective_ratio not in allowed_ratios:
        raise ValueError(
            f"视频模型 [{model}] 不支持画幅比例 {effective_ratio}（支持：{', '.join(allowed_ratios)}）。"
        )

    # Resolution validation
    effective_res = resolution
    if caps and effective_res != "auto":
        fixed_res = str(caps.get("fixed_resolution") or "").strip()
        allowed_res = [str(x) for x in (caps.get("resolutions") or [])]
        if fixed_res:
            if effective_res.lower() != fixed_res.lower():
                warnings.append(f"模型 {model} 为固定 {fixed_res}，已忽略 resolution={effective_res}")
            effective_res = "auto"
        elif allowed_res:
            lower_map = {r.lower(): r for r in allowed_res}
            if effective_res.lower() not in lower_map:
                raise ValueError(
                    f"视频模型 [{model}] 不支持清晰度 {effective_res}（支持：{', '.join(allowed_res)}）。"
                )
            effective_res = lower_map[effective_res.lower()]
        elif caps.get("size_presets"):
            # Veo uses size_presets instead of resolution
            warnings.append(f"模型 {model} 使用 size_preset 控制尺寸，已忽略 resolution={effective_res}")
            effective_res = "auto"

    # Size preset validation (Veo dedicated)
    effective_size_preset = size_preset
    if effective_size_preset != "auto" and caps:
        allowed_presets = [str(x) for x in (caps.get("size_presets") or [])]
        if not allowed_presets:
            warnings.append(f"模型 {model} 不使用 size_preset，已忽略 {effective_size_preset}")
            effective_size_preset = "auto"
        elif effective_size_preset not in allowed_presets:
            raise ValueError(
                f"视频模型 [{model}] 不支持尺寸预设 {effective_size_preset}（支持：{', '.join(allowed_presets)}）。"
            )

    return effective_mode, effective_ratio, effective_res, effective_size_preset, effective_seconds, warnings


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
                        "tooltip": "选择视频模型（切换模型后画幅/清晰度/时长/音轨等控件会自动按模型能力联动过滤）",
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
                    {"default": "auto", "tooltip": "清晰度档位（Veo 使用下方 size_preset；Muse/Seedance 支持 720p/1080p；MiniMax 支持 480p/768p）"},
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
                "last_frame": ("IMAGE", {"tooltip": "可选结束尾帧图片（需与 first_frame 同时连入自动启用首尾帧 flf2v）"}),
                "ref_images": ("IMAGE", {"tooltip": "可选多参考图批次"}),
                "image_pack": ("NEBULA_IMAGE_LIST", {"forceInput": True, "tooltip": "可选多尺寸参考图包"}),
                "ref_video_path": (
                    "STRING",
                    {"default": "", "placeholder": "可选：本地参考视频 .mp4 路径", "tooltip": "用于视频动作/运镜参考或续拍（Muse/Omni/MiniMax）"},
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
                        "tooltip": "适用于支持原生音轨的模型（Muse Video v2 -> audio；Seedance -> generate_audio）",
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
                        "placeholder": '可选扩展参数 JSON，例如 {"speed": 3, "combat_enhancement": true}',
                        "tooltip": "高级扩展参数（style / video_mode / speed / combat_enhancement / include_video_audio 等，兼容旧别名）",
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

        # Parse extra_json early so invalid JSON fails before uploading large files.
        raw_extra: Dict[str, Any] = {}
        if extra_json and extra_json.strip():
            try:
                parsed = json.loads(extra_json)
                if not isinstance(parsed, dict):
                    raise ValueError("extra_json 必须是 JSON 对象（例如 {\"speed\": 3}）")
                raw_extra.update(parsed)
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(f"extra_json 格式不是合法 JSON：{exc}") from exc

        first_pils = tensor_image_to_pil_list(first_frame) if first_frame is not None else []
        last_pils = tensor_image_to_pil_list(last_frame) if last_frame is not None else []
        extra_pils: List[Any] = []
        if ref_images is not None:
            extra_pils.extend(tensor_image_to_pil_list(ref_images))
        if isinstance(image_pack, list):
            for item in image_pack:
                if hasattr(item, "save"):
                    extra_pils.append(item)
                elif item is not None:
                    extra_pils.extend(tensor_image_to_pil_list(item))

        clean_ref_video = (ref_video_path or "").strip()
        real_video_dur = probe_video_duration_sec(clean_ref_video) if clean_ref_video else None

        # Fast-fail validation & capability normalization BEFORE uploading any assets.
        (
            effective_mode,
            effective_ratio,
            effective_res,
            effective_size_preset,
            effective_seconds,
            warnings,
        ) = _validate_and_normalize_video_params(
            model=model,
            task_mode=task_mode,
            aspect_ratio=aspect_ratio,
            resolution=resolution,
            size_preset=size_preset,
            seconds=int(seconds),
            has_first_frame=bool(first_pils),
            has_last_frame=bool(last_pils),
            extra_image_count=len(extra_pils),
            has_ref_video=bool(clean_ref_video),
            ref_video_real_duration=real_video_dur,
            has_ref_audio=ref_audio is not None,
        )

        client = NebulaClient(override=config)

        # Prepare and concurrently upload all images preserving [first_frame, last_frame, ...extras] order.
        upload_specs: List[Tuple[bytes, str, str, str]] = []
        first_idx = -1
        last_idx = -1

        if first_pils:
            first_idx = len(upload_specs)
            raw, mime, ext = pil_to_upload_bytes(first_pils[0], preserve_alpha=False)
            upload_specs.append((raw, f"first_frame.{ext}", mime, "image"))
        if last_pils:
            last_idx = len(upload_specs)
            raw, mime, ext = pil_to_upload_bytes(last_pils[0], preserve_alpha=False)
            upload_specs.append((raw, f"last_frame.{ext}", mime, "image"))
        for idx, pil_img in enumerate(extra_pils):
            raw, mime, ext = pil_to_upload_bytes(pil_img, preserve_alpha=False)
            upload_specs.append((raw, f"video_ref_{idx + 1}.{ext}", mime, "image"))

        uploaded_images = client.upload_many(upload_specs, max_workers=4) if upload_specs else []
        first_url = uploaded_images[first_idx] if first_idx >= 0 else ""
        last_url = uploaded_images[last_idx] if last_idx >= 0 else ""

        uploaded_videos: List[str] = []
        if clean_ref_video:
            v_bytes, v_name = resolve_video_input_to_bytes(clean_ref_video)
            if v_bytes:
                v_url = client.upload_bytes(
                    v_bytes,
                    filename=v_name or "ref_video.mp4",
                    mime_type="video/mp4",
                    asset_type="video",
                    duration_sec=real_video_dur if real_video_dur else float(effective_seconds),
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

        caps = get_model_capabilities(model)
        extra = _normalize_video_extra(model, raw_extra, enable_audio, caps)

        used_prompt = clean_prompt
        if optimize_prompt:
            director_params: Dict[str, Any] = {"audio": bool(enable_audio)}
            if "generate_audio" in extra:
                director_params["generate_audio"] = bool(extra["generate_audio"])
            if prompt_tier and prompt_tier != "auto":
                director_params["prompt_tier"] = prompt_tier
            opt_payload: Dict[str, Any] = {
                "studio_type": "video",
                "prompt": clean_prompt,
                "model_code": model,
                "task_mode": effective_mode,
                "seconds": effective_seconds,
                "director_params": director_params,
            }
            if effective_ratio != "auto":
                opt_payload["aspect_ratio"] = effective_ratio
            if effective_res != "auto":
                opt_payload["resolution"] = effective_res
            if effective_size_preset != "auto":
                opt_payload["size_preset"] = effective_size_preset
            if first_url:
                opt_payload["first_frame_url"] = first_url
            if last_url:
                opt_payload["last_frame_url"] = last_url
            if uploaded_images:
                opt_payload["images"] = uploaded_images[:4]
            if uploaded_videos:
                opt_payload["ref_video_count"] = len(uploaded_videos)
                if real_video_dur:
                    opt_payload["ref_video_duration"] = round(real_video_dur, 2)
            if uploaded_audios:
                opt_payload["ref_audio_count"] = len(uploaded_audios)
            opt_res = client.optimize_prompt(opt_payload)
            if opt_res.get("optimized_prompt"):
                used_prompt = str(opt_res["optimized_prompt"]).strip()

        params: Dict[str, Any] = {
            "task_mode": effective_mode,
            "seconds": effective_seconds,
        }
        if effective_ratio != "auto":
            params["aspect_ratio"] = effective_ratio
        if effective_res != "auto":
            params["resolution"] = effective_res
        if effective_size_preset != "auto":
            params["custom_size"] = effective_size_preset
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
        mime_hint = ""
        for out in outputs:
            if isinstance(out, dict) and out.get("public_url"):
                video_url = client.absolutize_url(str(out["public_url"]))
                mime_hint = str(out.get("mime_type") or "").lower()
                break
        if not video_url:
            raise NebulaAPIError(f"视频任务 {task.get('task_no')} 已完成，但未返回可下载的视频地址。")

        out_dir = get_comfy_output_dir("nebula_video")
        safe_prefix = "".join(ch for ch in (save_prefix or "NebulaVideo") if ch.isalnum() or ch in ("-", "_")) or "NebulaVideo"
        task_no = str(task.get("task_no") or time.strftime("%Y%m%d_%H%M%S"))
        initial_ext = "webm" if "webm" in mime_hint or video_url.lower().endswith(".webm") else "mp4"
        filename = f"{safe_prefix}_{task_no}.{initial_ext}"
        dest_path = out_dir / filename

        # Stream directly to disk to keep peak RAM low and support cancellation during download.
        actual_mime = client.download_to_file(video_url, dest_path, timeout=240.0)
        final_ext = "webm" if "webm" in actual_mime else initial_ext
        if final_ext != initial_ext:
            new_filename = f"{safe_prefix}_{task_no}.{final_ext}"
            new_path = out_dir / new_filename
            dest_path.replace(new_path)
            dest_path = new_path
            filename = new_filename

        video_obj = wrap_comfy_video(str(dest_path))
        preview_frame, last_frame_tensor = extract_video_boundary_frames(str(dest_path))

        cost = int(task.get("cost_points") or 0)
        balance = meta.get("points_balance")
        bal_text = f" | 剩余积分: {balance}" if balance is not None else ""
        banner_lines = [f"🎬 视频已保存 ({filename}) | 消耗 {cost} 积分{bal_text}"]
        if warnings:
            banner_lines.append("ℹ️ " + "；".join(warnings))
        banner = "\n".join(banner_lines)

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
                "warnings": warnings,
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
                        "format": f"video/{final_ext}",
                    }
                ],
            },
            "result": (video_obj, preview_frame, str(dest_path), video_url, info_json, last_frame_tensor),
        }
