"""Unit tests for ComfyUI-Nebula-AI nodes, media conversions, config, validation, caching, and API client."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT.parent))


def _load_plugin_package():
    """Import comfyui-nebula-ai as a Python package just like ComfyUI does."""
    pkg_name = "comfyui_nebula_ai_pkg"
    if pkg_name in sys.modules:
        return sys.modules[pkg_name]
    spec = importlib.util.spec_from_file_location(
        pkg_name,
        REPO_ROOT / "__init__.py",
        submodule_search_locations=[str(REPO_ROOT)],
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[pkg_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_png_bytes(width: int = 32, height: int = 24, rgba: bool = False) -> bytes:
    mode = "RGBA" if rgba else "RGB"
    color = (200, 100, 50, 128) if rgba else (200, 100, 50)
    img = Image.new(mode, (width, height), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class FakeResponse:
    def __init__(self, status_code: int = 200, json_data=None, content: bytes = b"", headers=None):
        self.status_code = status_code
        self._json_data = json_data
        self.headers = headers or {"Content-Type": "application/json"}
        if content:
            self.content = content
        elif json_data is not None:
            self.content = json.dumps(json_data).encode("utf-8")
        else:
            self.content = b""
        self.text = self.content.decode("utf-8", errors="replace")

    def json(self):
        return self._json_data

    def close(self):
        pass


class FakeSession:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def request(self, method, url, headers=None, json=None, timeout=None):
        self.calls.append((method, url, json, headers))
        return self.handler(method, url, json, headers)

    def post(self, url, headers=None, data=None, files=None, timeout=None):
        self.calls.append(("POST_MULTIPART", url, data, list((files or {}).keys())))
        return self.handler("POST_MULTIPART", url, data, headers)

    def get(self, url, headers=None, timeout=None, stream=False):
        self.calls.append(("GET_RAW", url, None, headers))
        return self.handler("GET_RAW", url, None, headers)


def _count_expected_widgets(node_cls) -> int:
    """Count ComfyUI serialized widgets_values slots for a node class (accounting for seed control_after_generate)."""
    schema = node_cls.INPUT_TYPES()
    count = 0
    for section in ("required", "optional"):
        for name, spec in (schema.get(section) or {}).items():
            inp_type = spec[0]
            opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            if opts.get("forceInput"):
                continue
            is_widget = isinstance(inp_type, list) or inp_type in ("STRING", "INT", "FLOAT", "BOOLEAN")
            if is_widget:
                count += 1
                if name == "seed" and inp_type == "INT":
                    count += 1  # ComfyUI auto-appends control_after_generate widget
    return count


class TestComfyUINebulaPlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg = _load_plugin_package()
        cls.cfg_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.config"]
        cls.media_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.media"]
        cls.client_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.client"]
        cls.img_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.nodes_image"]
        cls.vid_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.nodes_video"]
        cls.prompt_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.nodes_prompt"]
        cls.utils_mod = sys.modules["comfyui_nebula_ai_pkg.nebula_nodes.nodes_utils"]

    def setUp(self):
        self.client_mod.clear_upload_cache()

    def test_comfyui_exports_and_node_contracts(self):
        self.assertEqual(self.pkg.WEB_DIRECTORY, "./web")
        mappings = self.pkg.NODE_CLASS_MAPPINGS
        displays = self.pkg.NODE_DISPLAY_NAME_MAPPINGS
        self.assertEqual(len(mappings), 10)
        self.assertEqual(set(mappings.keys()), set(displays.keys()))

        for name, cls in mappings.items():
            schema = cls.INPUT_TYPES()
            self.assertIn("required", schema, f"{name} missing required key")
            self.assertIsInstance(cls.RETURN_TYPES, tuple, f"{name} RETURN_TYPES must be tuple")
            self.assertIsInstance(cls.RETURN_NAMES, tuple, f"{name} RETURN_NAMES must be tuple")
            self.assertEqual(len(cls.RETURN_TYPES), len(cls.RETURN_NAMES), f"{name} return length mismatch")
            self.assertTrue(hasattr(cls, cls.FUNCTION), f"{name} missing method {cls.FUNCTION}")
            self.assertTrue(cls.CATEGORY.startswith("Nebula AI"), f"{name} unexpected category {cls.CATEGORY}")

    def test_config_priority_and_masking(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            self.cfg_mod.save_local_config_file(
                api_key="nb_sk_live_1234567890abcdef",
                base_url="https://ainebula.cc/",
                timeout_sec=420,
                config_path=cfg_path,
            )
            # Masked value must not overwrite saved real key
            self.cfg_mod.save_local_config_file(
                api_key="nb_sk_live_1****cdef",
                config_path=cfg_path,
            )
            resolved = self.cfg_mod.resolve_config(config_path=cfg_path)
            self.assertEqual(resolved.api_key, "nb_sk_live_1234567890abcdef")
            self.assertEqual(resolved.base_url, "https://ainebula.cc")
            self.assertEqual(resolved.timeout_sec, 420)

            # Node override wins over file config
            overridden = self.cfg_mod.resolve_config(
                override={"api_key": "nb_sk_live_override_key_9999", "base_url": "https://custom.example.com/"},
                config_path=cfg_path,
            )
            self.assertEqual(overridden.api_key, "nb_sk_live_override_key_9999")
            self.assertEqual(overridden.base_url, "https://custom.example.com")

            summary = self.cfg_mod.get_public_config_summary(config_path=cfg_path)
            self.assertTrue(summary["has_api_key"])
            self.assertIn("****", summary["masked_api_key"])
            self.assertNotIn("1234567890", summary["masked_api_key"])

    def test_media_image_mask_upload_encoding_and_rgba_roundtrip(self):
        # RGBA PNG -> RGB [1, H, W, 3] + Mask [1, H, W] (1.0 - alpha)
        rgba_bytes = _make_png_bytes(40, 20, rgba=True)
        rgb, mask = self.media_mod.bytes_to_pil_rgb_and_alpha_mask(rgba_bytes)
        self.assertEqual(rgb.size, (40, 20))
        self.assertEqual(mask.shape, (20, 40))
        self.assertAlmostEqual(float(mask[0, 0]), 1.0 - 128.0 / 255.0, places=2)

        # Smart upload encoding: large opaque RGB -> JPEG, transparent RGBA -> PNG
        large_rgb = Image.new("RGB", (1024, 1024), (100, 150, 200))
        _, mime_jpg, ext_jpg = self.media_mod.pil_to_upload_bytes(large_rgb)
        self.assertEqual(mime_jpg, "image/jpeg")
        self.assertEqual(ext_jpg, "jpg")

        trans_rgba = Image.new("RGBA", (1024, 1024), (100, 150, 200, 120))
        _, mime_png, ext_png = self.media_mod.pil_to_upload_bytes(trans_rgba)
        self.assertEqual(mime_png, "image/png")
        self.assertEqual(ext_png, "png")

        # Mixed resolution stacking must not crash
        rgb2, mask2 = self.media_mod.bytes_to_pil_rgb_and_alpha_mask(_make_png_bytes(80, 60, rgba=False))
        imgs, masks = self.media_mod.pil_list_to_comfy_tensors([(rgb, mask), (rgb2, mask2)])
        self.assertEqual(tuple(imgs.shape), (2, 20, 40, 3))
        self.assertEqual(tuple(masks.shape), (2, 20, 40))

        # Mask tensor [H, W] & [B, H, W] -> PNG with invert flag
        m = np.zeros((16, 16), dtype=np.float32)
        m[0:8, :] = 1.0
        png_normal = self.media_mod.tensor_mask_to_png_bytes(m, invert=False)
        png_inv = self.media_mod.tensor_mask_to_png_bytes(m, invert=True)
        img_n = Image.open(io.BytesIO(png_normal))
        img_i = Image.open(io.BytesIO(png_inv))
        self.assertEqual(img_n.getpixel((0, 0)), 255)
        self.assertEqual(img_n.getpixel((0, 12)), 0)
        self.assertEqual(img_i.getpixel((0, 0)), 0)
        self.assertEqual(img_i.getpixel((0, 12)), 255)

    def test_pack_and_unpack_nodes(self):
        img_a = np.zeros((1, 16, 32, 3), dtype=np.float32)
        img_b = np.ones((1, 48, 24, 3), dtype=np.float32)
        pack_node = self.utils_mod.NebulaImagePack()
        packed, count = pack_node.pack(image_1=img_a, image_2=img_b)
        self.assertEqual(count, 2)
        self.assertEqual(packed[0].size, (32, 16))
        self.assertEqual(packed[1].size, (24, 48))

        # Layer unpack with 4 layers
        imgs4 = np.zeros((4, 10, 12, 3), dtype=np.float32)
        imgs4[1] = 0.5
        masks4 = np.zeros((4, 10, 12), dtype=np.float32)
        masks4[2] = 0.75
        unpack_node = self.utils_mod.NebulaLayerUnpack()
        res = unpack_node.unpack(imgs4, masks4)
        self.assertEqual(len(res), 7)
        self.assertAlmostEqual(float(res[1][0, 0, 0, 0]), 0.5, places=3)
        self.assertAlmostEqual(float(res[4][0, 0, 0]), 0.75, places=3)

        # Unpacking a single image must raise a helpful error instead of silent black layers
        imgs1 = np.zeros((1, 10, 12, 3), dtype=np.float32)
        masks1 = np.zeros((1, 10, 12), dtype=np.float32)
        with self.assertRaises(ValueError):
            unpack_node.unpack(imgs1, masks1)

    def test_upload_sha256_cache_skips_duplicate_uploads(self):
        upload_calls = []

        def handler(method, url, body, headers):
            if method == "POST_MULTIPART" and url.endswith("/api/open/v1/assets/upload"):
                upload_calls.append(url)
                return FakeResponse(200, {"asset": {"public_url": f"/uploads/ref_{len(upload_calls)}.png"}})
            return FakeResponse(404, {"error": {"message": url}})

        sess = FakeSession(handler)
        client = self.client_mod.NebulaClient(
            override={"api_key": "nb_sk_live_cache_test", "base_url": "https://ainebula.cc"},
            session=sess,
        )
        raw = _make_png_bytes(16, 16)
        u1 = client.upload_bytes(raw, filename="a.png", mime_type="image/png", asset_type="image")
        u2 = client.upload_bytes(raw, filename="b.png", mime_type="image/png", asset_type="image")
        self.assertEqual(u1, u2)
        self.assertEqual(len(upload_calls), 1)

    def test_image_preflight_validation_blocks_invalid_combos_before_upload(self):
        node = self.img_mod.NebulaImageGenerate()
        dummy_cfg = {"api_key": "nb_sk_live_test_key_0001", "base_url": "https://ainebula.cc"}
        img = np.ones((1, 16, 16, 3), dtype=np.float32) * 0.5
        mask = np.ones((1, 16, 16), dtype=np.float32)

        # 1. v2i without ref_video_path must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="gemini-nano-banana-3", prompt="hi", task_mode="v2i", config=dummy_cfg)

        # 2. Unsupported aspect ratio 1:8 on gpt-image-2.6 must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="gpt-image-2.6", prompt="hi", aspect_ratio="1:8", config=dummy_cfg)

        # 3. 8K on gemini-3-pro-image (only supports 1K/2K/4K) must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="gemini-3-pro-image", prompt="hi", resolution="8K", config=dummy_cfg)

        # 4. Mask without image_1 must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="gemini-nano-banana-3", prompt="hi", mask=mask, config=dummy_cfg)

        # 5. Mask on non-mask model (grok-2-image) must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="grok-2-image", prompt="hi", image_1=img, mask=mask, config=dummy_cfg)

        # 6. Exceeding max_ref_images on grok-2-image (max 1) must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="grok-2-image", prompt="hi", image_1=img, image_2=img, config=dummy_cfg)

        # 7. output_format=svg on gpt-image-2.6 must fail fast
        with self.assertRaises(ValueError):
            node.generate(model="gpt-image-2.6", prompt="hi", output_format="svg", config=dummy_cfg)

        # 8. NebulaImageEdit svg mode must reject with actionable guidance
        edit_node = self.img_mod.NebulaImageEdit()
        with self.assertRaises(ValueError):
            edit_node.edit(image=img, model="gemini-nano-banana-3", edit_mode="svg", prompt="logo", config=dummy_cfg)

    def test_video_preflight_validation_and_extra_key_mapping(self):
        vnode = self.vid_mod.NebulaVideoGenerate()
        dummy_cfg = {"api_key": "nb_sk_live_test_key_0001", "base_url": "https://ainebula.cc"}
        img = np.ones((1, 16, 16, 3), dtype=np.float32) * 0.5

        # 1. flf2v-only model without first_frame fails fast
        with self.assertRaises(ValueError):
            vnode.generate_video(model="veo_3_1-lite-hd-fl", prompt="fly", config=dummy_cfg)

        # 2. last_frame without first_frame fails fast
        with self.assertRaises(ValueError):
            vnode.generate_video(model="muse-video-v2", prompt="fly", last_frame=img, config=dummy_cfg)

        # 3. Invalid seconds for omni_flash (max 15s) fails fast
        with self.assertRaises(ValueError):
            vnode.generate_video(model="omni_flash", prompt="ad", seconds=30, config=dummy_cfg)

        # 4. Invalid resolution for minimax-h3-max (only 480p/768p) fails fast
        with self.assertRaises(ValueError):
            vnode.generate_video(model="minimax-h3-max", prompt="fight", resolution="1080p", seconds=6, config=dummy_cfg)

        # 5. Extra key alias translation for Muse, Seedance, and MiniMax
        muse_caps = self.pkg.nebula_nodes.catalog.get_model_capabilities("muse-video-v2")
        muse_extra = self.vid_mod._normalize_video_extra(
            "muse-video-v2", {"muse_style": "ecommerce", "muse_video_mode": "first_frame"}, False, muse_caps
        )
        self.assertEqual(muse_extra["audio"], False)
        self.assertEqual(muse_extra["style"], "ecommerce")
        self.assertEqual(muse_extra["video_mode"], "first_frame")
        self.assertNotIn("muse_audio", muse_extra)

        seed_caps = self.pkg.nebula_nodes.catalog.get_model_capabilities("seedance-video")
        seed_extra = self.vid_mod._normalize_video_extra("seedance-video", {}, True, seed_caps)
        self.assertEqual(seed_extra["generate_audio"], True)
        self.assertNotIn("seedance_audio", seed_extra)

        mm_max_caps = self.pkg.nebula_nodes.catalog.get_model_capabilities("minimax-h3-max")
        mm_max_extra = self.vid_mod._normalize_video_extra(
            "minimax-h3-max", {"minimax_speed": 3, "minimax_combat": True}, True, mm_max_caps
        )
        self.assertEqual(mm_max_extra["speed"], 3)
        self.assertEqual(mm_max_extra["combat_enhancement"], True)

        mm_fast_caps = self.pkg.nebula_nodes.catalog.get_model_capabilities("minimax-h3-fast")
        mm_fast_extra = self.vid_mod._normalize_video_extra(
            "minimax-h3-fast", {"minimax_speed": 2, "minimax_combat": True}, True, mm_fast_caps
        )
        self.assertEqual(mm_fast_extra["speed"], 2)
        self.assertNotIn("combat_enhancement", mm_fast_extra)

    def test_image_generate_end_to_end_mocked(self):
        png_out = _make_png_bytes(32, 32, rgba=True)

        def handler(method, url, body, headers):
            if method == "POST_MULTIPART" and url.endswith("/api/open/v1/assets/upload"):
                return FakeResponse(200, {"asset": {"public_url": "https://ainebula.cc/uploads/ref1.png"}})
            if method == "POST" and url.endswith("/api/open/v1/tasks"):
                return FakeResponse(
                    200,
                    {
                        "task": {"task_no": "TSK_TEST_001", "status": "queued", "progress": 10},
                        "tasks": [{"task_no": "TSK_TEST_001", "status": "queued", "progress": 10}],
                        "points_balance": 985,
                    },
                )
            if method == "GET" and url.endswith("/api/open/v1/tasks/TSK_TEST_001"):
                return FakeResponse(
                    200,
                    {
                        "task": {
                            "task_no": "TSK_TEST_001",
                            "model_code": "gemini-nano-banana-3",
                            "task_mode": "i2i",
                            "status": "completed",
                            "progress": 100,
                            "cost_points": 15,
                            "outputs": [
                                {
                                    "media_type": "image",
                                    "mime_type": "image/png",
                                    "public_url": "https://ainebula.cc/uploads/out1.png",
                                }
                            ],
                        }
                    },
                )
            if method == "GET_RAW" and url.endswith("/uploads/out1.png"):
                return FakeResponse(200, content=png_out, headers={"Content-Type": "image/png"})
            return FakeResponse(404, {"error": {"code": "not_found", "message": url}})

        fake_session = FakeSession(handler)
        orig_cls = self.img_mod.NebulaClient

        def _client_factory(*args, **kwargs):
            kwargs["session"] = fake_session
            return orig_cls(*args, **kwargs)

        with patch.object(self.img_mod, "NebulaClient", side_effect=_client_factory):
            node = self.img_mod.NebulaImageGenerate()
            ref_img = np.ones((1, 16, 16, 3), dtype=np.float32) * 0.4
            out = node.generate(
                model="gemini-nano-banana-3",
                prompt="studio tea cup",
                task_mode="auto",
                aspect_ratio="1:1",
                resolution="2K",
                batch_size=1,
                seed=7,
                image_1=ref_img,
                config={"api_key": "nb_sk_live_test_key_0001", "base_url": "https://ainebula.cc"},
            )
            images_t, masks_t, svg_text, task_info = out["result"]
            self.assertEqual(tuple(images_t.shape), (1, 32, 32, 3))
            self.assertEqual(tuple(masks_t.shape), (1, 32, 32))
            self.assertEqual(svg_text, "")
            parsed = json.loads(task_info)
            self.assertEqual(parsed["task_nos"], ["TSK_TEST_001"])
            self.assertEqual(parsed["cost_points"], 15)
            self.assertEqual(parsed["points_balance"], 985)

    def test_video_generate_and_save_svg(self):
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"

        def handler(method, url, body, headers):
            if method == "POST" and url.endswith("/api/open/v1/tasks"):
                return FakeResponse(
                    200,
                    {
                        "tasks": [
                            {
                                "task_no": "TSK_VID_001",
                                "status": "completed",
                                "progress": 100,
                                "cost_points": 60,
                                "outputs": [
                                    {
                                        "media_type": "video",
                                        "mime_type": "video/mp4",
                                        "public_url": "/uploads/demo.mp4",
                                    }
                                ],
                            }
                        ],
                        "points_balance": 925,
                    },
                )
            if method == "GET_RAW" and url.endswith("/uploads/demo.mp4"):
                return FakeResponse(200, content=fake_mp4, headers={"Content-Type": "video/mp4"})
            return FakeResponse(404, {"error": {"message": url}})

        fake_session = FakeSession(handler)
        orig_cls = self.vid_mod.NebulaClient

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(self.vid_mod, "NebulaClient", side_effect=lambda *a, **kw: orig_cls(*a, session=fake_session, **kw)):
                with patch.object(self.vid_mod, "get_comfy_output_dir", return_value=Path(tmp)):
                    vnode = self.vid_mod.NebulaVideoGenerate()
                    out = vnode.generate_video(
                        model="veo_3_1-lite-hd",
                        prompt="cinematic sunrise",
                        config={"api_key": "nb_sk_live_test_key_0001", "base_url": "https://ainebula.cc"},
                    )
                    video_obj, preview_frame, video_path, video_url, info_json, last_frame = out["result"]
                    self.assertTrue(Path(video_path).exists())
                    self.assertEqual(Path(video_path).read_bytes(), fake_mp4)
                    self.assertEqual(video_url, "https://ainebula.cc/uploads/demo.mp4")
                    self.assertEqual(tuple(preview_frame.shape), (1, 64, 64, 3))
                    self.assertEqual(tuple(last_frame.shape), (1, 64, 64, 3))
                    self.assertIn("nebula_video", out["ui"])

            with patch.object(self.img_mod, "get_comfy_output_dir", return_value=Path(tmp)):
                snode = self.img_mod.NebulaSaveSVG()
                sout = snode.save_svg('<svg xmlns="http://www.w3.org/2000/svg"></svg>', "LogoTest")
                svg_path = Path(sout["result"][0])
                self.assertTrue(svg_path.exists())
                self.assertTrue(svg_path.name.endswith(".svg"))

    def test_cost_estimate_flf2v_and_custom_size(self):
        captured = {}

        def handler(method, url, body, headers):
            if method == "POST" and url.endswith("/api/open/v1/tasks/estimate"):
                captured["body"] = body
                return FakeResponse(
                    200,
                    {
                        "estimate": {
                            "total_cost_points": 60,
                            "points_balance": 500,
                            "can_submit_now": True,
                        }
                    },
                )
            return FakeResponse(404, {"error": {"message": url}})

        fake_session = FakeSession(handler)
        orig_cls = self.utils_mod.NebulaClient
        with patch.object(self.utils_mod, "NebulaClient", side_effect=lambda *a, **kw: orig_cls(*a, session=fake_session, **kw)):
            est_node = self.utils_mod.NebulaCostEstimate()
            pts, can_sub, _ = est_node.estimate(
                model="veo_3_1-lite-hd-fl",
                task_mode="flf2v",
                custom_size="1920x1080",
                config={"api_key": "nb_sk_live_test_key_0001", "base_url": "https://ainebula.cc"},
            )["result"]
            self.assertEqual(pts, 60)
            self.assertTrue(can_sub)
            self.assertEqual(captured["body"]["params"]["custom_size"], "1920x1080")
            self.assertTrue(captured["body"]["params"]["first_last_frame"])
            self.assertTrue(len(captured["body"]["params"]["images"]) >= 1)

    def test_ascii_filename_sanitization_and_video_prompt_tier(self):
        sanitize = self.client_mod._sanitize_ascii_filename
        self.assertEqual(sanitize("旗袍热舞首帧.png", "first_frame.png"), "first_frame.png")
        self.assertEqual(sanitize("v01_中文_首帧.MP4", "ref_video.mp4"), "v01.mp4")
        self.assertEqual(sanitize("folder/sub/clean_clip-02.mp4", "ref_video.mp4"), "clean_clip-02.mp4")

        captured = {}

        def handler(method, url, body, headers):
            if method == "POST" and url.endswith("/api/open/v1/prompt/optimize"):
                captured["body"] = body
                return FakeResponse(200, {"optimized_prompt": "0.00-6.00s strong motion shot", "cost_points": 2, "points_balance": 98})
            return FakeResponse(404, {"error": {"message": url}})

        fake_session = FakeSession(handler)
        orig_cls = self.prompt_mod.NebulaClient
        with patch.object(self.prompt_mod, "NebulaClient", side_effect=lambda *a, **kw: orig_cls(*a, session=fake_session, **kw)):
            pnode = self.prompt_mod.NebulaPromptOptimize()
            out = pnode.optimize(
                prompt="6秒变装热舞",
                studio_type="video",
                target_model="muse-video-v2",
                seconds=6,
                video_prompt_tier="strong_motion",
                enable_audio=True,
                config={"api_key": "nb_sk_live_test_key_0001", "base_url": "https://ainebula.cc"},
            )
            self.assertEqual(out["result"][0], "0.00-6.00s strong motion shot")
            self.assertEqual(captured["body"]["director_params"]["prompt_tier"], "strong_motion")
            self.assertEqual(captured["body"]["director_params"]["audio"], True)

    def test_locales_and_example_workflows_are_valid_and_aligned(self):
        mappings = self.pkg.NODE_CLASS_MAPPINGS
        for loc_file in (REPO_ROOT / "locales").rglob("*.json"):
            data = json.loads(loc_file.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict, f"Invalid locale JSON: {loc_file}")

        wf_files = list((REPO_ROOT / "example_workflows").glob("*.json"))
        self.assertGreaterEqual(len(wf_files), 5)
        for wf in wf_files:
            data = json.loads(wf.read_text(encoding="utf-8"))
            self.assertIn("nodes", data)
            for node in data["nodes"]:
                t = node.get("type", "")
                if t.startswith("Nebula"):
                    self.assertIn(t, mappings, f"Workflow {wf.name} references unknown node {t}")
                    cls = mappings[t]
                    expected_widgets = _count_expected_widgets(cls)
                    actual_widgets = len(node.get("widgets_values") or [])
                    self.assertEqual(
                        actual_widgets,
                        expected_widgets,
                        f"Workflow {wf.name} node {t} widgets_values count mismatch: got {actual_widgets}, expected {expected_widgets}",
                    )
                    expected_outputs = len(cls.RETURN_TYPES)
                    actual_outputs = len(node.get("outputs") or [])
                    self.assertEqual(
                        actual_outputs,
                        expected_outputs,
                        f"Workflow {wf.name} node {t} outputs count mismatch: got {actual_outputs}, expected {expected_outputs}",
                    )


if __name__ == "__main__":
    unittest.main()
