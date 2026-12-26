"""Image generation, editing, inpainting, cutout, 4-layer split, and SVG saving nodes."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional, Tuple

from .catalog import get_model_codes
from .client import NebulaAPIError, NebulaClient, build_idempotency_key
from .media import (
    bytes_to_pil_rgb_and_alpha_mask,
    get_comfy_output_dir,
    pil_list_to_comfy_tensors,
    pil_to_png_bytes,
    tensor_image_to_pil_list,
    tensor_mask_to_png_bytes,
)

IMAGE_MODES = ["auto", "t2i", "i2i", "inpaint", "cutout", "layer_split", "svg", "v2i"]
EDIT_MODES = ["i2i", "inpaint", "cutout", "layer_split", "svg"]
ASPECT_RATIOS = [
    "auto",
    "1:1",
    "16:9",
    "9:16",
    "4:3",
    "3:4",
    "3:2",
    "2:3",
    "5:4",
    "4:5",
    "21:9",
    "1:4",
    "4:1",
    "1:8",
    "8:1",
]
IMAGE_RESOLUTIONS = ["auto", "1K", "2K", "4K", "8K"]
OUTPUT_FORMATS = ["auto", "png", "jpeg", "webp", "svg", "gif"]


def _collect_reference_pil_images(
    *,
    single_images: List[Any],
    ref_images_batch: Any = None,
    image_pack: Optional[List[Any]] = None,
) -> List[Any]:
    """Flatten individual IMAGE sockets, batched IMAGE tensors, and NEBULA_IMAGE_LIST packs."""
    pil_list = []
    for img_t in single_images:
        if img_t is not None:
            pil_list.extend(tensor_image_to_pil_list(img_t))
    if ref_images_batch is not None:
        pil_list.extend(tensor_image_to_pil_list(ref_images_batch))
    if isinstance(image_pack, list):
        for item in image_pack:
            if hasattr(item, "save"):  # already PIL.Image
                pil_list.append(item)
            elif item is not None:
                pil_list.extend(tensor_image_to_pil_list(item))
    return pil_list


def _upload_pil_images(client: NebulaClient, pil_images: List[Any]) -> List[str]:
    urls: List[str] = []
    for idx, pil_img in enumerate(pil_images):
        raw = pil_to_png_bytes(pil_img)
        url = client.upload_bytes(
            raw,
            filename=f"comfy_ref_{idx + 1}.png",
            mime_type="image/png",
            asset_type="image",
        )
        urls.append(url)
    return urls


def _download_image_outputs(
    client: NebulaClient,
    tasks: List[Dict[str, Any]],
) -> Tuple[Any, Any, str, List[str]]:
    """Download all completed image/SVG/GIF outputs across 1..N batch tasks."""
    decoded_items = []
    svg_chunks: List[str] = []
    output_urls: List[str] = []

    for task in tasks:
        outputs = task.get("outputs")
        if not isinstance(outputs, list):
            continue
        for out in outputs:
            if not isinstance(out, dict):
                continue
            pub_url = str(out.get("public_url") or "").strip()
            if not pub_url:
                continue
            full_url = client.absolutize_url(pub_url)
            output_urls.append(full_url)
            raw_bytes, content_type = client.download_bytes(full_url)
            mime = str(out.get("mime_type") or content_type or "").lower()
            media_type = str(out.get("media_type") or "").lower()

            if "svg" in mime or media_type == "svg" or raw_bytes.lstrip()[:100].startswith((b"<svg", b"<?xml")):
                svg_chunks.append(raw_bytes.decode("utf-8", errors="replace"))
                continue

            try:
                rgb, mask = bytes_to_pil_rgb_and_alpha_mask(raw_bytes)
                decoded_items.append((rgb, mask))
            except Exception as exc:
                raise NebulaAPIError(f"解码云端输出图片失败 ({full_url})：{exc}") from exc

    images_tensor, masks_tensor = pil_list_to_comfy_tensors(decoded_items)
    svg_text = "\n\n".join(svg_chunks)
    return images_tensor, masks_tensor, svg_text, output_urls


def _build_task_info_json(
    tasks: List[Dict[str, Any]],
    meta: Dict[str, Any],
    output_urls: List[str],
    used_prompt: str,
) -> Tuple[str, str]:
    task_nos = [str(t.get("task_no") or "") for t in tasks]
    total_cost = sum(int(t.get("cost_points") or 0) for t in tasks)
    balance = meta.get("points_balance")
    info = {
        "task_nos": task_nos,
        "model_code": tasks[0].get("model_code") if tasks else "",
        "task_mode": tasks[0].get("task_mode") if tasks else "",
        "cost_points": total_cost,
        "points_balance": balance,
        "output_count": len(output_urls),
        "output_urls": output_urls,
        "prompt": used_prompt,
        "idempotent_replay": meta.get("idempotent_replay", False),
        "storage_warning": meta.get("storage_warning", ""),
    }
    bal_str = f" | 剩余积分: {balance}" if balance is not None else ""
    banner = f"✅ 完成 {len(output_urls)} 项产出 | 消耗 {total_cost} 积分{bal_str} | 任务: {', '.join(task_nos)}"
    return json.dumps(info, ensure_ascii=False, indent=2), banner


class NebulaImageGenerate:
    """All-in-one Nebula AI Studio image generation node (T2I / I2I / Inpaint / Cutout / Layer Split / SVG)."""

    CATEGORY = "Nebula AI 🌌/核心创作"
    FUNCTION = "generate"
    RETURN_TYPES = ("IMAGE", "MASK", "STRING", "STRING")
    RETURN_NAMES = ("images", "masks", "svg_text", "task_info")
    DESCRIPTION = (
        "调用 Nebula AI Studio 全系列图像模型（Nano Banana 3/Pro/Flash、GPT Image 2.6、Muse Image 2.0、Grok 等），"
        "支持文生图、多参考图融合、局部蒙版重绘、透明抠图、四图层拆解与矢量 SVG。"
    )
    SEARCH_ALIASES = [
        "nebula",
        "nebula image",
        "文生图",
        "图生图",
        "nano banana",
        "香蕉",
        "gpt image",
        "muse image",
        "svg",
        "抠图",
        "图层拆解",
    ]

    @classmethod
    def INPUT_TYPES(cls):
        image_models = get_model_codes("image")
        return {
            "required": {
                "model": (
                    image_models,
                    {
                        "default": image_models[0],
                        "tooltip": "选择 Nebula 云端生图模型（右键节点可刷新最新云端模型列表）",
                    },
                ),
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "",
                        "placeholder": "描述你想生成的画面（中英文皆可），例如：极简新中式青瓷茶杯商业棚拍，柔和侧逆光，85mm f/1.8",
                        "tooltip": "画面提示词（支持中英文；开启下方「自动优化提示词」可一键升级为商业大片级提示词）",
                    },
                ),
                "task_mode": (
                    IMAGE_MODES,
                    {
                        "default": "auto",
                        "tooltip": "auto 会根据是否连入参考图/蒙版自动判定 t2i / i2i / inpaint；也可手动指定 cutout(透明抠图) / layer_split(四图层拆解) / svg(矢量)",
                    },
                ),
                "aspect_ratio": (
                    ASPECT_RATIOS,
                    {
                        "default": "auto",
                        "tooltip": "输出画幅比例（auto 自动适配；Nano Banana 系列额外支持 1:4 / 4:1 / 1:8 / 8:1 超长画幅）",
                    },
                ),
                "resolution": (
                    IMAGE_RESOLUTIONS,
                    {
                        "default": "auto",
                        "tooltip": "分辨率档位（1K / 2K / 4K / 8K，选择 auto 时使用模型默认档位）",
                    },
                ),
                "batch_size": (
                    "INT",
                    {
                        "default": 1,
                        "min": 1,
                        "max": 8,
                        "step": 1,
                        "tooltip": "单次批量生成张数（1~8 张，受账号并发上限约束）",
                    },
                ),
                "seed": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 0xFFFFFFFFFFFFFFFF,
                        "tooltip": "控制 ComfyUI 缓存与幂等键：保持固定 seed 不变时 ComfyUI 会直接复用上次结果，避免误触重复扣分！",
                    },
                ),
            },
            "optional": {
                "image_1": ("IMAGE", {"tooltip": "可选参考图 1（连入后 auto 模式自动切为图生图 i2i）"}),
                "image_2": ("IMAGE", {"tooltip": "可选参考图 2"}),
                "image_3": ("IMAGE", {"tooltip": "可选参考图 3"}),
                "image_4": ("IMAGE", {"tooltip": "可选参考图 4"}),
                "ref_images": ("IMAGE", {"tooltip": "可选参考图批次（来自 ImageBatch 等节点）"}),
                "image_pack": (
                    "NEBULA_IMAGE_LIST",
                    {"forceInput": True, "tooltip": "来自「Nebula 多参考图打包」节点的任意多尺寸参考图列表（最多 14 张）"},
                ),
                "mask": ("MASK", {"tooltip": "可选蒙版（可用 LoadImage 右键 MaskEditor 涂抹需要重绘的区域，白色为重绘区）"}),
                "invert_mask": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "反转蒙版",
                        "label_off": "正常蒙版",
                        "tooltip": "反转蒙版黑白区域（当你想保留涂抹区、重绘外部区域时开启）",
                    },
                ),
                "custom_size": (
                    "STRING",
                    {
                        "default": "",
                        "placeholder": "留空自动，例如 1920x1080",
                        "tooltip": "可选自定义像素尺寸（仅支持 AllowCustomSize 的模型，如 Nano Banana 3 / Muse Image 2.0）",
                    },
                ),
                "output_format": (
                    OUTPUT_FORMATS,
                    {
                        "default": "auto",
                        "tooltip": "期望输出格式（auto / png / jpeg / webp / svg / gif）",
                    },
                ),
                "optimize_prompt": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "自动优化提示词",
                        "label_off": "原样使用提示词",
                        "tooltip": "开启后将先调用 Nebula AI 商业视觉总监优化提示词（按站点配置消耗少量积分）再提交生图",
                    },
                ),
                "config": (
                    "NEBULA_CONFIG",
                    {"forceInput": True, "tooltip": "可选：连接「Nebula API 配置」节点覆盖全局 API Key 或站点地址"},
                ),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, **kwargs):
        # Allow dynamically fetched cloud model codes not yet in startup COMBO list.
        return True

    def generate(
        self,
        model: str,
        prompt: str,
        task_mode: str = "auto",
        aspect_ratio: str = "auto",
        resolution: str = "auto",
        batch_size: int = 1,
        seed: int = 0,
        image_1=None,
        image_2=None,
        image_3=None,
        image_4=None,
        ref_images=None,
        image_pack=None,
        mask=None,
        invert_mask: bool = False,
        custom_size: str = "",
        output_format: str = "auto",
        optimize_prompt: bool = False,
        config: Optional[Dict[str, Any]] = None,
    ):
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("提示词 (prompt) 不能为空，请输入你想生成的画面描述。")

        client = NebulaClient(override=config)

        pil_refs = _collect_reference_pil_images(
            single_images=[image_1, image_2, image_3, image_4],
            ref_images_batch=ref_images,
            image_pack=image_pack,
        )
        uploaded_urls = _upload_pil_images(client, pil_refs) if pil_refs else []

        mask_url = ""
        if mask is not None:
            mask_png = tensor_mask_to_png_bytes(mask, invert=invert_mask)
            mask_url = client.upload_bytes(
                mask_png,
                filename="comfy_mask.png",
                mime_type="image/png",
                asset_type="mask",
            )

        effective_mode = task_mode
        if effective_mode == "auto":
            if mask_url:
                effective_mode = "inpaint"
            elif uploaded_urls:
                effective_mode = "i2i"
            else:
                effective_mode = "t2i"

        used_prompt = clean_prompt
        if optimize_prompt:
            opt_payload: Dict[str, Any] = {
                "studio_type": "image",
                "prompt": clean_prompt,
                "model_code": model,
                "task_mode": effective_mode,
            }
            if aspect_ratio != "auto":
                opt_payload["aspect_ratio"] = aspect_ratio
            if resolution != "auto":
                opt_payload["resolution"] = resolution
            if uploaded_urls:
                opt_payload["images"] = uploaded_urls[:4]
            if mask_url:
                opt_payload["has_mask"] = True
            opt_res = client.optimize_prompt(opt_payload)
            if opt_res.get("optimized_prompt"):
                used_prompt = str(opt_res["optimized_prompt"]).strip()

        params: Dict[str, Any] = {"task_mode": effective_mode}
        if aspect_ratio != "auto":
            params["aspect_ratio"] = aspect_ratio
        if resolution != "auto":
            params["resolution"] = resolution
        if custom_size.strip():
            params["custom_size"] = custom_size.strip()
        if output_format != "auto":
            params["output_format"] = output_format
        elif effective_mode == "svg":
            params["output_format"] = "svg"
        if uploaded_urls:
            params["images"] = uploaded_urls
        if mask_url:
            params["mask_url"] = mask_url

        idem_key = build_idempotency_key(
            "img",
            {
                "model": model,
                "prompt": used_prompt,
                "count": batch_size,
                "params": params,
                "seed": seed,
            },
        )

        tasks, meta = client.submit_and_wait_tasks(
            model_code=model,
            prompt=used_prompt,
            count=batch_size,
            params=params,
            idempotency_key=idem_key,
        )

        images_tensor, masks_tensor, svg_text, output_urls = _download_image_outputs(client, tasks)
        task_info, banner = _build_task_info_json(tasks, meta, output_urls, used_prompt)

        return {
            "ui": {"nebula_status": [banner]},
            "result": (images_tensor, masks_tensor, svg_text, task_info),
        }


class NebulaImageEdit:
    """Dedicated shortcut node for I2I, MaskEditor Inpainting, Cutout, and 4-Layer Split."""

    CATEGORY = "Nebula AI 🌌/核心创作"
    FUNCTION = "edit"
    RETURN_TYPES = ("IMAGE", "MASK", "STRING")
    RETURN_NAMES = ("images", "masks", "task_info")
    DESCRIPTION = (
        "专为图像编辑设计的快捷节点：直接连入 LoadImage 图片与 MaskEditor 涂抹蒙版，"
        "一键实现图生图改款 (i2i)、局部重绘 (inpaint)、透明抠图 (cutout) 与四图层拆解 (layer_split)。"
    )
    SEARCH_ALIASES = [
        "nebula edit",
        "inpaint",
        "cutout",
        "layer split",
        "修图",
        "局部重绘",
        "蒙版",
        "透明抠图",
        "拆图层",
    ]

    @classmethod
    def INPUT_TYPES(cls):
        image_models = get_model_codes("image")
        return {
            "required": {
                "image": ("IMAGE", {"tooltip": "需要编辑的原图（直接从 LoadImage 连入）"}),
                "model": (
                    image_models,
                    {
                        "default": image_models[0],
                        "tooltip": "抠图 (cutout) 与四图层拆解 (layer_split) 推荐使用 gemini-nano-banana-3",
                    },
                ),
                "edit_mode": (
                    EDIT_MODES,
                    {
                        "default": "i2i",
                        "tooltip": "i2i=图生图编辑 | inpaint=蒙版局部重绘 | cutout=透明抠图 | layer_split=四图层拆解 | svg=矢量化",
                    },
                ),
                "prompt": (
                    "STRING",
                    {
                        "multiline": True,
                        "default": "保持原图构图与主体比例，精细优化细节",
                        "placeholder": "描述要修改的内容，例如：把人物衣服换成酒红色丝绒礼服，背景保持不变",
                        "tooltip": "编辑指令（透明抠图或拆图层也可保留默认提示词）",
                    },
                ),
                "resolution": (IMAGE_RESOLUTIONS, {"default": "auto"}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF}),
            },
            "optional": {
                "mask": ("MASK", {"tooltip": "可选：在 LoadImage 上右键 Open in MaskEditor 涂抹重绘区域后连入"}),
                "invert_mask": ("BOOLEAN", {"default": False, "label_on": "反转蒙版", "label_off": "正常蒙版"}),
                "extra_ref_image": ("IMAGE", {"tooltip": "可选第二张参考图（例如风格图、服装款式图或产品素材）"}),
                "aspect_ratio": (ASPECT_RATIOS, {"default": "auto"}),
                "config": ("NEBULA_CONFIG", {"forceInput": True}),
            },
        }

    @classmethod
    def VALIDATE_INPUTS(cls, **kwargs):
        return True

    def edit(
        self,
        image,
        model: str,
        edit_mode: str = "i2i",
        prompt: str = "",
        resolution: str = "auto",
        seed: int = 0,
        mask=None,
        invert_mask: bool = False,
        extra_ref_image=None,
        aspect_ratio: str = "auto",
        config: Optional[Dict[str, Any]] = None,
    ):
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            if edit_mode == "cutout":
                clean_prompt = "精准提取画面核心主体，保留发丝和透明边缘细节，输出纯透明背景 PNG"
            elif edit_mode == "layer_split":
                clean_prompt = "将海报精准拆解为完整背景、透明主体、透明光影装饰、透明文字四个对齐图层"
            else:
                raise ValueError("请输入编辑指令 (prompt)。")

        gen = NebulaImageGenerate()
        out = gen.generate(
            model=model,
            prompt=clean_prompt,
            task_mode=edit_mode,
            aspect_ratio=aspect_ratio,
            resolution=resolution,
            batch_size=1,
            seed=seed,
            image_1=image,
            image_2=extra_ref_image,
            mask=mask,
            invert_mask=invert_mask,
            config=config,
        )
        images_t, masks_t, _svg, task_info = out["result"]
        return {
            "ui": out["ui"],
            "result": (images_t, masks_t, task_info),
        }


class NebulaSaveSVG:
    """Save raw SVG markup generated by Nebula SVG mode into ComfyUI's output directory."""

    CATEGORY = "Nebula AI 🌌/提示词与辅助"
    FUNCTION = "save_svg"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("file_path",)
    OUTPUT_NODE = True
    DESCRIPTION = "将 Nebula 矢量模型生成的 svg_text 保存为本地 .svg 矢量文件（存放于 ComfyUI output/nebula_svg/ 目录）。"
    SEARCH_ALIASES = ["nebula svg", "save svg", "矢量", "保存svg"]

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "svg_text": ("STRING", {"forceInput": True, "tooltip": "连入 Nebula 文生图节点的 svg_text 输出端"}),
                "filename_prefix": ("STRING", {"default": "NebulaSVG", "tooltip": "保存文件名前缀"}),
            }
        }

    def save_svg(self, svg_text: str, filename_prefix: str = "NebulaSVG"):
        content = (svg_text or "").strip()
        if not content:
            raise ValueError("svg_text 为空：请确保上游节点选择了支持 SVG 的模型并将 task_mode 设为 svg。")

        out_dir = get_comfy_output_dir("nebula_svg")
        safe_prefix = "".join(ch for ch in (filename_prefix or "NebulaSVG") if ch.isalnum() or ch in ("-", "_")) or "NebulaSVG"
        ts = time.strftime("%Y%m%d_%H%M%S")
        dest = out_dir / f"{safe_prefix}_{ts}.svg"
        counter = 1
        while dest.exists():
            dest = out_dir / f"{safe_prefix}_{ts}_{counter:02d}.svg"
            counter += 1

        dest.write_text(content, encoding="utf-8")
        return {
            "ui": {"nebula_status": [f"💾 SVG 已保存: {dest.name}"]},
            "result": (str(dest),),
        }
