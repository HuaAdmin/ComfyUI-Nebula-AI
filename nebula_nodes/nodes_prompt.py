"""Multimodal commercial prompt optimization node."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from .catalog import get_model_codes
from .client import NebulaClient
from .media import pil_to_upload_bytes, tensor_image_to_pil_list


class NebulaPromptOptimize:
    """Enhance a brief idea into a commercial photography or cinematic storyboard prompt."""

    CATEGORY = "Nebula AI 🌌/提示词与辅助"
    FUNCTION = "optimize"
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("optimized_prompt", "info")
    DESCRIPTION = (
        "调用 Nebula 多模态商业视觉总监 / 电影导演模型，将简短想法（及可选参考图）一键改写为"
        "高出片率的专业提示词或时间轴视频分镜，可直接连入文生图或视频生成节点。"
    )
    SEARCH_ALIASES = [
        "nebula prompt",
        "prompt optimize",
        "提示词优化",
        "扩写提示词",
        "分镜脚本",
    ]

    @classmethod
    def INPUT_TYPES(cls):
        all_models = ["auto"] + get_model_codes()
        return {
            "required": {
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "placeholder": "输入你的简短想法，例如：夕阳下的橘猫在窗台打盹 / 15秒高级香水广告分镜",
                        "tooltip": "原始简短描述（中英文皆可，优化结果默认保持与输入相同语言）",
                    },
                ),
                "studio_type": (
                    ["image", "video"],
                    {"default": "image", "tooltip": "image=商业视觉/摄影生图优化 | video=电影运镜/分镜脚本优化"},
                ),
                "target_model": (
                    all_models,
                    {"default": "auto", "tooltip": "可选：指定目标模型，AI 会针对该模型特性自适应调优语法"},
                ),
                "aspect_ratio": (
                    ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "21:9"],
                    {"default": "auto", "tooltip": "目标画幅（AI 会据此设计横竖屏构图与留白）"},
                ),
                "resolution": (
                    ["auto", "1K", "2K", "4K", "8K", "720p", "1080p"],
                    {"default": "auto"},
                ),
                "seconds": (
                    "INT",
                    {"default": 6, "min": 3, "max": 60, "step": 1, "tooltip": "仅 video 模式生效：用于规划单镜头或时间轴分镜总时长"},
                ),
            },
            "optional": {
                "ref_image_1": ("IMAGE", {"tooltip": "可选参考图 1（开启多模态识图后 AI 将结合画面构图与材质精准扩写）"}),
                "ref_image_2": ("IMAGE", {"tooltip": "可选参考图 2"}),
                "task_mode": (
                    ["auto", "t2i", "i2i", "inpaint", "cutout", "layer_split", "svg", "t2v", "flf2v", "multi_ref"],
                    {"default": "auto"},
                ),
                "video_prompt_tier": (
                    ["auto", "micro_realism", "strong_motion"],
                    {
                        "default": "auto",
                        "tooltip": "仅 video 模式生效：auto=自动分流 | micro_realism=微生理近景档(≤10s近景特写/自拍/微表情) | strong_motion=强动词动态档(全身舞/打斗/变装卡点/多镜快切)",
                    },
                ),
                "enable_audio": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "label_on": "包含声音层设计",
                        "label_off": "纯视觉静音",
                        "tooltip": "仅 video 模式生效：开启后显式规划环境底噪、精确秒数拟音与节拍/无配乐指令",
                    },
                ),
                "config": ("NEBULA_CONFIG", {"forceInput": True}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, **kwargs):
        return True

    def optimize(
        self,
        prompt: str,
        studio_type: str = "image",
        target_model: str = "auto",
        aspect_ratio: str = "auto",
        resolution: str = "auto",
        seconds: int = 6,
        ref_image_1=None,
        ref_image_2=None,
        task_mode: str = "auto",
        video_prompt_tier: str = "auto",
        enable_audio: bool = True,
        config: Optional[Dict[str, Any]] = None,
    ):
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("请输入需要优化的提示词想法 (prompt)。")

        client = NebulaClient(override=config)

        upload_specs: List[Tuple[bytes, str, str, str]] = []
        for idx, img_t in enumerate((ref_image_1, ref_image_2)):
            if img_t is None:
                continue
            pils = tensor_image_to_pil_list(img_t)
            if pils:
                raw, mime, ext = pil_to_upload_bytes(pils[0], preserve_alpha=False)
                upload_specs.append((raw, f"opt_ref_{idx + 1}.{ext}", mime, "image"))

        uploaded_urls = client.upload_many(upload_specs, max_workers=2) if upload_specs else []

        payload: Dict[str, Any] = {
            "studio_type": studio_type,
            "prompt": clean_prompt,
        }
        if target_model != "auto":
            payload["model_code"] = target_model
        if task_mode != "auto":
            payload["task_mode"] = task_mode
        if aspect_ratio != "auto":
            payload["aspect_ratio"] = aspect_ratio
        if resolution != "auto":
            payload["resolution"] = resolution
        if studio_type == "video":
            payload["seconds"] = int(seconds)
            director_params: Dict[str, Any] = {"audio": bool(enable_audio)}
            if video_prompt_tier and video_prompt_tier != "auto":
                director_params["prompt_tier"] = video_prompt_tier
            payload["director_params"] = director_params
        if uploaded_urls:
            payload["images"] = uploaded_urls

        res = client.optimize_prompt(payload)
        optimized = str(res.get("optimized_prompt") or clean_prompt).strip()
        cost = int(res.get("cost_points") or 0)
        balance = res.get("points_balance")
        bal_str = f" | 剩余积分: {balance}" if balance is not None else ""
        banner = f"✨ 提示词优化完成 | 消耗 {cost} 积分{bal_str}"

        info = json.dumps(
            {
                "cost_points": cost,
                "points_balance": balance,
                "used_multimodal": bool(res.get("used_multimodal")),
                "images_attached": int(res.get("images_attached") or 0),
                "model_used": res.get("model_used", ""),
            },
            ensure_ascii=False,
            indent=2,
        )

        return {
            "ui": {
                "nebula_status": [banner],
                "nebula_text": [optimized],
            },
            "result": (optimized, info),
        }
