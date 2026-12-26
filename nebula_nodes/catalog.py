"""Dynamic cloud model catalog with local cache & curated built-in fallbacks."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .client import NebulaClient
from .config import PACKAGE_ROOT, resolve_config

CACHE_FILE = PACKAGE_ROOT / "models_cache.json"
CACHE_TTL_SEC = 300  # 5 minutes soft TTL
_LOCK = threading.RLock()

# Curated fallback list matching Nebula AI Studio's default catalog so ComfyUI boots cleanly
# even before the user configures an API key.
BUILTIN_FALLBACK_MODELS: List[Dict[str, Any]] = [
    {
        "model_code": "gemini-nano-banana-3",
        "name": "Nano Banana 3 (香蕉 3 全能旗舰)",
        "series": "Nano Banana",
        "media_type": "image",
        "badge": "8K · 旗舰",
        "capabilities": {
            "modes": ["t2i", "i2i", "inpaint", "layer_split", "cutout", "svg", "v2i"],
            "aspect_ratios": ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9", "1:4", "4:1", "1:8", "8:1"],
            "resolutions": ["1K", "2K", "4K", "8K"],
            "allow_custom_size": True,
            "max_ref_images": 14,
            "support_mask": True,
            "support_svg": True,
        },
        "billing_rules": {"base_points": 15, "resolution_prices": {"1K": 15, "2K": 25, "4K": 45, "8K": 80}},
    },
    {
        "model_code": "gemini-nano-banana-2.1",
        "name": "Nano Banana 2.1 (Gemini 动态档位)",
        "series": "Nano Banana",
        "media_type": "image",
        "badge": "HOT",
        "capabilities": {
            "modes": ["t2i", "i2i"],
            "aspect_ratios": ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9", "1:4", "4:1", "1:8", "8:1"],
            "resolutions": ["1K", "2K", "4K"],
            "max_ref_images": 14,
        },
        "billing_rules": {"base_points": 12, "resolution_prices": {"1K": 12, "2K": 20, "4K": 36}},
    },
    {
        "model_code": "gemini-3-pro-image",
        "name": "Gemini 3 Pro Image (香蕉 Pro)",
        "series": "Nano Banana",
        "media_type": "image",
        "badge": "PRO",
        "capabilities": {
            "modes": ["t2i", "i2i"],
            "aspect_ratios": ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9"],
            "resolutions": ["1K", "2K", "4K"],
            "max_ref_images": 14,
        },
        "billing_rules": {"base_points": 15},
    },
    {
        "model_code": "gemini-3.1-flash-image",
        "name": "Gemini 3.1 Flash Image (香蕉 2 极速)",
        "series": "Nano Banana",
        "media_type": "image",
        "badge": "FAST",
        "capabilities": {
            "modes": ["t2i", "i2i"],
            "aspect_ratios": ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9", "1:4", "4:1", "1:8", "8:1"],
            "resolutions": ["1K", "2K", "4K"],
            "max_ref_images": 14,
        },
        "billing_rules": {"base_points": 8},
    },
    {
        "model_code": "gpt-image-2.6",
        "name": "GPT Image 2.6 (1K 标准)",
        "series": "GPT Image",
        "media_type": "image",
        "badge": "NEW",
        "capabilities": {
            "modes": ["t2i", "i2i", "inpaint"],
            "aspect_ratios": ["auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "5:4", "4:5", "21:9"],
            "fixed_resolution": "1K",
            "max_ref_images": 8,
            "support_mask": True,
        },
        "billing_rules": {"base_points": 15},
    },
    {
        "model_code": "gpt-image-2.6-2K",
        "name": "GPT Image 2.6 (2K 高清)",
        "series": "GPT Image",
        "media_type": "image",
        "badge": "2K",
        "capabilities": {"modes": ["t2i", "i2i"], "fixed_resolution": "2K", "max_ref_images": 8},
        "billing_rules": {"base_points": 25},
    },
    {
        "model_code": "gpt-image-2.6-4K",
        "name": "GPT Image 2.6 (4K 典藏)",
        "series": "GPT Image",
        "media_type": "image",
        "badge": "4K",
        "capabilities": {"modes": ["t2i", "i2i"], "fixed_resolution": "4K", "max_ref_images": 8},
        "billing_rules": {"base_points": 45},
    },
    {
        "model_code": "gpt-image-2.6-gif",
        "name": "GPT Image 2.6 GIF 动图",
        "series": "GPT Image",
        "media_type": "image",
        "badge": "GIF",
        "capabilities": {"modes": ["t2i", "i2i"], "support_gif": True, "max_ref_images": 8},
        "billing_rules": {"base_points": 25},
    },
    {
        "model_code": "muse-image-2.0",
        "name": "Muse Image 2.0 (多模态文档/蒙版生图)",
        "series": "Muse 图片",
        "media_type": "image",
        "badge": "PDF+蒙版",
        "capabilities": {
            "modes": ["t2i", "i2i", "inpaint"],
            "resolutions": ["auto", "1K", "2K", "4K"],
            "max_ref_images": 10,
            "support_mask": True,
        },
        "billing_rules": {"base_points": 15},
    },
    {
        "model_code": "grok-2-image",
        "name": "Grok Aurora (xAI 图像)",
        "series": "Sub2API 专属",
        "media_type": "image",
        "badge": "xAI",
        "capabilities": {"modes": ["t2i", "i2i"], "max_ref_images": 1},
        "billing_rules": {"base_points": 12},
    },
    # Video models
    {
        "model_code": "veo_3_1-lite-hd",
        "name": "Google Veo 3.1 Lite HD (1080p)",
        "series": "Veo 视频",
        "media_type": "video",
        "badge": "1080P",
        "capabilities": {"modes": ["t2v", "i2v"], "size_presets": ["1920x1080", "1080x1920"], "max_ref_images": 3},
        "billing_rules": {"base_points": 60},
    },
    {
        "model_code": "veo_3_1-lite-hd-fl",
        "name": "Google Veo 3.1 Lite HD (1080p 首尾帧)",
        "series": "Veo 视频",
        "media_type": "video",
        "badge": "首尾帧",
        "capabilities": {"modes": ["flf2v"], "size_presets": ["1920x1080", "1080x1920"], "max_ref_images": 2},
        "billing_rules": {"base_points": 60},
    },
    {
        "model_code": "veo_3_1-lite",
        "name": "Google Veo 3.1 Lite (720p 极速)",
        "series": "Veo 视频",
        "media_type": "video",
        "badge": "720P",
        "capabilities": {"modes": ["t2v", "i2v"], "size_presets": ["1280x720", "720x1280"], "max_ref_images": 3},
        "billing_rules": {"base_points": 40},
    },
    {
        "model_code": "muse-video-v2",
        "name": "Muse Video v2 (图·视·音全模态长视频)",
        "series": "Muse 视频",
        "media_type": "video",
        "badge": "60S · 多模态",
        "capabilities": {
            "modes": ["t2v", "multi_ref", "flf2v"],
            "aspect_ratios": ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"],
            "resolutions": ["720p", "1080p"],
            "seconds_options": [3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 45, 60],
            "default_seconds": 6,
            "max_ref_images": 20,
            "max_ref_videos": 5,
            "max_ref_audios": 5,
        },
        "billing_rules": {"base_points": 6, "per_second": True},
    },
    {
        "model_code": "muse-video-v2-fl",
        "name": "Muse Video v2 首尾帧专用",
        "series": "Muse 视频",
        "media_type": "video",
        "badge": "首尾帧",
        "capabilities": {
            "modes": ["flf2v"],
            "resolutions": ["720p", "1080p"],
            "seconds_options": [3, 5, 6, 8, 10, 15, 20, 30, 45, 60],
            "default_seconds": 6,
            "max_ref_images": 2,
        },
        "billing_rules": {"base_points": 6, "per_second": True},
    },
    {
        "model_code": "omni_flash",
        "name": "Omni Flash (3~15秒全能广告视频)",
        "series": "Omni 视频",
        "media_type": "video",
        "badge": "广告利器",
        "capabilities": {
            "modes": ["t2v", "i2v", "flf2v", "multi_ref"],
            "aspect_ratios": ["9:16", "16:9"],
            "resolutions": ["720p"],
            "seconds_options": [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
            "default_seconds": 5,
            "max_ref_images": 7,
            "max_ref_videos": 1,
        },
        "billing_rules": {"base_points": 5, "per_second": True},
    },
    {
        "model_code": "minimax-h3-max",
        "name": "MiniMax H3 Max (多模态动作增强)",
        "series": "MiniMax 视频",
        "media_type": "video",
        "badge": "MAX · 武戏",
        "capabilities": {
            "modes": ["t2v", "flf2v", "multi_ref"],
            "resolutions": ["480p", "768p"],
            "seconds_options": [4, 5, 6, 8, 10, 12, 15, 20, 25],
            "default_seconds": 6,
            "max_ref_images": 5,
        },
        "billing_rules": {"base_points": 6, "per_second": True},
    },
    {
        "model_code": "seedance-video",
        "name": "Seedance 视频 (豆包有声视频)",
        "series": "Sub2API 专属",
        "media_type": "video",
        "badge": "Sub2API",
        "capabilities": {
            "modes": ["t2v", "i2v"],
            "resolutions": ["720p", "1080p"],
            "seconds_options": [5, 10],
            "default_seconds": 5,
            "max_ref_images": 2,
        },
        "billing_rules": {"base_points": 45},
    },
]


def _read_cache_payload(cache_path: Optional[Path] = None) -> Dict[str, Any]:
    path = cache_path or CACHE_FILE
    with _LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def _write_cache_payload(models: List[Dict[str, Any]], base_url: str, cache_path: Optional[Path] = None) -> None:
    path = cache_path or CACHE_FILE
    payload = {
        "fetched_at": int(time.time()),
        "base_url": base_url,
        "models": models,
    }
    with _LOCK:
        try:
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass


def refresh_models_from_cloud(
    *,
    override: Optional[Dict[str, Any]] = None,
    cache_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Fetch live enabled models from Nebula Open API and update local cache."""
    cfg = resolve_config(override=override)
    client = NebulaClient(cfg)
    models = client.list_models()
    if models:
        _write_cache_payload(models, cfg.base_url, cache_path=cache_path)
    return models


def get_cached_models(
    *,
    media_type: str = "",
    allow_network: bool = False,
    cache_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Return models from disk cache (or cloud if allowed & stale), falling back to built-ins."""
    payload = _read_cache_payload(cache_path)
    models = payload.get("models") if isinstance(payload.get("models"), list) else []
    fetched_at = int(payload.get("fetched_at") or 0)
    is_stale = (time.time() - fetched_at) > CACHE_TTL_SEC

    if allow_network and (not models or is_stale):
        cfg = resolve_config()
        if cfg.api_key and cfg.auto_refresh_models:
            try:
                live = refresh_models_from_cloud(cache_path=cache_path)
                if live:
                    models = live
            except Exception:
                pass

    source = models if models else BUILTIN_FALLBACK_MODELS
    if media_type:
        filtered = [m for m in source if str(m.get("media_type") or "").lower() == media_type.lower()]
        if filtered:
            return filtered
    return list(source)


def get_model_codes(media_type: str = "") -> List[str]:
    """Return ordered unique model_code list for ComfyUI COMBO widgets."""
    models = get_cached_models(media_type=media_type, allow_network=False)
    codes: List[str] = []
    seen = set()
    for m in models:
        code = str(m.get("model_code") or "").strip()
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes or (["gemini-nano-banana-3"] if media_type != "video" else ["veo_3_1-lite-hd"])
