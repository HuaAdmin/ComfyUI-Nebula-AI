"""Utility, multi-reference packing, 4-layer unpacking, config override, and account nodes."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import numpy as np

from .catalog import get_model_codes
from .client import NebulaClient
from .config import DEFAULT_BASE_URL
from .media import _from_numpy, _to_numpy, tensor_image_to_pil_list


class NebulaImagePack:
    """Pack multiple IMAGE inputs of arbitrary resolutions without cropping or resizing."""

    CATEGORY = "Nebula AI 🌌/提示词与辅助"
    FUNCTION = "pack"
    RETURN_TYPES = ("NEBULA_IMAGE_LIST", "INT")
    RETURN_NAMES = ("image_pack", "count")
    DESCRIPTION = (
        "将多张不同宽高比、不同分辨率的参考图无损打包为 NEBULA_IMAGE_LIST，直接连入生图或视频节点的 image_pack 端口。"
        "支持级联拼接（把上一个 Pack 连入 existing_pack 即可突破 6 张上限，最高支持 14~20 张）。"
    )
    SEARCH_ALIASES = ["nebula pack", "image list", "多参考图", "参考图打包", "多图融合"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "existing_pack": ("NEBULA_IMAGE_LIST", {"forceInput": True, "tooltip": "可选：串联上一个参考图包"}),
                "image_1": ("IMAGE",),
                "image_2": ("IMAGE",),
                "image_3": ("IMAGE",),
                "image_4": ("IMAGE",),
                "image_5": ("IMAGE",),
                "image_6": ("IMAGE",),
            },
        }

    def pack(
        self,
        existing_pack=None,
        image_1=None,
        image_2=None,
        image_3=None,
        image_4=None,
        image_5=None,
        image_6=None,
    ):
        packed: List[Any] = []
        if isinstance(existing_pack, list):
            packed.extend(existing_pack)
        for img_t in (image_1, image_2, image_3, image_4, image_5, image_6):
            if img_t is not None:
                packed.extend(tensor_image_to_pil_list(img_t))
        return (packed, len(packed))


class NebulaLayerUnpack:
    """Split a 4-layer batch output (from layer_split mode) into individual IMAGE + MASK sockets."""

    CATEGORY = "Nebula AI 🌌/提示词与辅助"
    FUNCTION = "unpack"
    RETURN_TYPES = ("IMAGE", "IMAGE", "MASK", "IMAGE", "MASK", "IMAGE", "MASK")
    RETURN_NAMES = (
        "layer1_bg",
        "layer2_subject",
        "layer2_mask",
        "layer3_fx",
        "layer3_mask",
        "layer4_text",
        "layer4_mask",
    )
    OUTPUT_NODE = False
    DESCRIPTION = (
        "专为「四图层拆解 (layer_split)」结果设计：将批量输出的 4 个图层自动拆分成独立的 "
        "背景层、主体层+透明蒙版、光影装饰层+透明蒙版、文字层+透明蒙版，方便分别保存或二次编辑。"
    )
    SEARCH_ALIASES = ["nebula layer", "unpack", "图层拆解", "四图层", "分离图层"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE", {"tooltip": "连入 layer_split 节点的 images 输出"}),
                "masks": ("MASK", {"tooltip": "连入 layer_split 节点的 masks 输出"}),
            }
        }

    def unpack(self, images, masks):
        img_arr = _to_numpy(images)
        mask_arr = _to_numpy(masks)
        if img_arr.ndim == 3:
            img_arr = img_arr[None, ...]
        if mask_arr.ndim == 2:
            mask_arr = mask_arr[None, ...]

        b_img = img_arr.shape[0]
        b_mask = mask_arr.shape[0]
        if b_img < 2:
            raise ValueError(
                f"四图层拆解期望上游输出多图层批次（通常为 4 张），但实际仅收到 {b_img} 张图。"
                "请确认上游选择了 gemini-nano-banana-3 且模式为 layer_split。"
            )
        h, w = img_arr.shape[1], img_arr.shape[2]

        def get_img(idx: int):
            if idx < b_img:
                return _from_numpy(img_arr[idx : idx + 1].copy())
            return _from_numpy(np.zeros((1, h, w, 3), dtype=np.float32))

        def get_mask(idx: int):
            if idx < b_mask:
                return _from_numpy(mask_arr[idx : idx + 1].copy())
            return _from_numpy(np.ones((1, h, w), dtype=np.float32))

        return (
            get_img(0),
            get_img(1),
            get_mask(1),
            get_img(2),
            get_mask(2),
            get_img(3),
            get_mask(3),
        )


class NebulaConfig:
    """Optional per-workflow API configuration override (leave unused to use global Settings)."""

    CATEGORY = "Nebula AI 🌌/账户与配置"
    FUNCTION = "build_config"
    RETURN_TYPES = ("NEBULA_CONFIG",)
    RETURN_NAMES = ("config",)
    DESCRIPTION = (
        "【可选节点】平时建议直接在 ComfyUI 右上角「设置 (⚙️) → Nebula AI」填写一次全局 API Key（更安全，分享工作流不泄露密钥）。"
        "仅当需要在单个工作流中临时切换账号或自建站点地址时再使用此节点。"
    )
    SEARCH_ALIASES = ["nebula config", "api key", "配置", "密钥"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "base_url": (
                    "STRING",
                    {
                        "default": DEFAULT_BASE_URL,
                        "placeholder": DEFAULT_BASE_URL,
                        "tooltip": "Nebula 站点根地址（默认 https://ainebula.cc）",
                    },
                ),
                "api_key": (
                    "STRING",
                    {
                        "default": "",
                        "placeholder": "留空则自动使用 ComfyUI 设置面板中的全局 API Key",
                        "tooltip": "注意：若要分享工作流 JSON 给他人，请务必清空此处密钥！",
                    },
                ),
                "timeout_sec": (
                    "INT",
                    {"default": 300, "min": 30, "max": 1200, "step": 10, "tooltip": "单次任务最长等待秒数"},
                ),
            }
        }

    def build_config(self, base_url: str = DEFAULT_BASE_URL, api_key: str = "", timeout_sec: int = 300):
        return (
            {
                "base_url": (base_url or DEFAULT_BASE_URL).strip().rstrip("/"),
                "api_key": (api_key or "").strip(),
                "timeout_sec": int(timeout_sec),
            },
        )


class NebulaAccountStatus:
    """Query Nebula account points balance, frozen points, and available concurrency slots."""

    CATEGORY = "Nebula AI 🌌/账户与配置"
    FUNCTION = "check_account"
    RETURN_TYPES = ("INT", "INT", "INT", "STRING")
    RETURN_NAMES = ("points_balance", "points_frozen", "available_slots", "summary")
    OUTPUT_NODE = True
    DESCRIPTION = "查询当前 Nebula 账号的可用积分、冻结积分、并发槽位与作品保留天数。"
    SEARCH_ALIASES = ["nebula account", "balance", "积分", "余额", "并发"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "config": ("NEBULA_CONFIG", {"forceInput": True}),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # Always query fresh account status when executed.
        return float("NaN")

    def check_account(self, config: Optional[Dict[str, Any]] = None):
        client = NebulaClient(override=config)
        resp = client.get_account()
        acc = resp.get("account") if isinstance(resp.get("account"), dict) else resp

        balance = int(acc.get("points_balance") or 0)
        frozen = int(acc.get("points_frozen") or 0)
        slots = int(acc.get("available_slots") or 0)
        concurrency = int(acc.get("effective_concurrency") or 1)
        nickname = str(acc.get("nickname") or "Nebula 创作者")

        banner = f"👤 {nickname} | 可用积分: {balance} (冻结 {frozen}) | 空闲并发: {slots}/{concurrency}"
        summary = json.dumps(acc, ensure_ascii=False, indent=2)
        return {
            "ui": {"nebula_status": [banner]},
            "result": (balance, frozen, slots, summary),
        }


class NebulaCostEstimate:
    """Zero-cost preflight check for parameter validation, credit cost, and concurrency slots."""

    CATEGORY = "Nebula AI 🌌/账户与配置"
    FUNCTION = "estimate"
    RETURN_TYPES = ("INT", "BOOLEAN", "STRING")
    RETURN_NAMES = ("total_points", "can_submit", "summary")
    OUTPUT_NODE = True
    DESCRIPTION = "【零扣分预检】在不消耗任何积分的前提下，提前校验模型参数、计算所需积分并检查余额与并发槽位是否充足。"
    SEARCH_ALIASES = ["nebula estimate", "cost", "积分试算", "费用", "预检"]

    @classmethod
    def INPUT_TYPES(cls):
        all_models = get_model_codes()
        return {
            "required": {
                "model": (all_models, {"default": all_models[0]}),
                "task_mode": (["t2i", "i2i", "inpaint", "cutout", "layer_split", "svg", "t2v", "i2v", "flf2v", "multi_ref"], {"default": "t2i"}),
                "aspect_ratio": (["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "21:9"], {"default": "1:1"}),
                "resolution": (["auto", "1K", "2K", "4K", "8K", "480p", "720p", "768p", "1080p"], {"default": "1K"}),
                "count": ("INT", {"default": 1, "min": 1, "max": 8}),
                "seconds": ("INT", {"default": 5, "min": 3, "max": 60}),
            },
            "optional": {
                "custom_size": ("STRING", {"default": "", "placeholder": "可选像素尺寸，如 1920x1080"}),
                "config": ("NEBULA_CONFIG", {"forceInput": True}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, **kwargs):
        return True

    def estimate(
        self,
        model: str,
        task_mode: str = "t2i",
        aspect_ratio: str = "1:1",
        resolution: str = "1K",
        count: int = 1,
        seconds: int = 5,
        custom_size: str = "",
        config: Optional[Dict[str, Any]] = None,
    ):
        client = NebulaClient(override=config)
        params: Dict[str, Any] = {"task_mode": task_mode}
        if aspect_ratio != "auto":
            params["aspect_ratio"] = aspect_ratio
        if resolution != "auto":
            params["resolution"] = resolution
        if custom_size and custom_size.strip():
            params["custom_size"] = custom_size.strip()
        if task_mode in ("t2v", "i2v", "flf2v", "multi_ref"):
            params["seconds"] = int(seconds)
        if task_mode == "flf2v":
            # Backend /tasks/estimate validates flf2v has >= 1 image; pass a dummy placeholder URL
            # for zero-charge cost estimation (never submitted or fetched).
            params["first_last_frame"] = True
            params["images"] = ["https://ainebula.cc/placeholder-frame.png"]

        resp = client.estimate_task(model_code=model, count=count, params=params)
        est = resp.get("estimate") if isinstance(resp.get("estimate"), dict) else resp

        total_points = int(est.get("total_cost_points") or 0)
        can_submit = bool(est.get("can_submit_now", False))
        balance = est.get("points_balance", 0)
        warning = str(est.get("warning") or "")
        status_icon = "✅ 可直接提交" if can_submit else f"⚠️ {warning or '暂不可提交'}"
        banner = f"💰 预计消耗 {total_points} 积分 (余额 {balance}) | {status_icon}"
        summary = json.dumps(est, ensure_ascii=False, indent=2)
        return {
            "ui": {"nebula_status": [banner]},
            "result": (total_points, can_submit, summary),
        }
