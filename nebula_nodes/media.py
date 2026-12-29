"""Media & Tensor conversion utilities following ComfyUI official conventions.

Conventions (docs.comfy.org/custom-nodes/backend/images_and_masks):
- IMAGE: torch.Tensor of shape [B, H, W, C], float32 in [0.0, 1.0], C=3 (RGB)
- MASK:  torch.Tensor of shape [B, H, W], float32 in [0.0, 1.0]
         (Note: LoadImage sets mask = 1.0 - alpha, where 1.0 means transparent/masked area)
- AUDIO: dict {"waveform": torch.Tensor [B, C, T], "sample_rate": int}
- VIDEO: comfy_api.input_impl.VideoFromFile(path) when available, else dict/path fallback
"""

from __future__ import annotations

import io
import os
import wave
from pathlib import Path
from typing import Any, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

try:
    import torch
except ImportError:  # pragma: no cover - lightweight shim only for torch-less unit tests
    torch = None  # type: ignore


def _ensure_torch():
    if torch is None:
        raise RuntimeError("当前 Python 环境未安装 PyTorch (torch)，请在 ComfyUI 环境中运行。")
    return torch


def _to_numpy(tensor_or_arr: Any) -> np.ndarray:
    if hasattr(tensor_or_arr, "detach"):
        return tensor_or_arr.detach().cpu().numpy()
    if hasattr(tensor_or_arr, "cpu"):
        return tensor_or_arr.cpu().numpy()
    return np.asarray(tensor_or_arr)


def _from_numpy(arr: np.ndarray) -> Any:
    if torch is not None:
        return torch.from_numpy(arr)
    return arr


def tensor_image_to_pil_list(image_tensor: Any) -> List[Image.Image]:
    """Convert a ComfyUI IMAGE tensor [B, H, W, C] (or [H, W, C]) into a list of PIL Images."""
    if image_tensor is None:
        return []
    arr = _to_numpy(image_tensor)
    if arr.ndim == 3:
        arr = arr[None, ...]
    if arr.ndim != 4:
        raise ValueError(f"无效的 IMAGE 张量维度：{arr.shape}，期望 [B, H, W, C]")

    pil_images: List[Image.Image] = []
    for frame in arr:
        clipped = np.clip(frame * 255.0, 0, 255).astype(np.uint8)
        channels = clipped.shape[-1]
        if channels == 4:
            pil_images.append(Image.fromarray(clipped, mode="RGBA"))
        elif channels == 3:
            pil_images.append(Image.fromarray(clipped, mode="RGB"))
        elif channels == 1:
            pil_images.append(Image.fromarray(clipped[:, :, 0], mode="L").convert("RGB"))
        else:
            pil_images.append(Image.fromarray(clipped[:, :, :3], mode="RGB"))
    return pil_images


def pil_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    if img.mode not in ("RGB", "RGBA", "L"):
        img = img.convert("RGB")
    img.save(buf, format="PNG")
    return buf.getvalue()


def pil_to_upload_bytes(img: Image.Image, *, preserve_alpha: bool = True) -> Tuple[bytes, str, str]:
    """Encode a PIL reference image for fast cloud upload: (bytes, mime_type, ext).

    - Transparent RGBA images (with non-opaque pixels) stay lossless PNG.
    - Opaque large RGB images (> 256K pixels) use high-quality JPEG (q=92) which is
      3-4x faster to encode and 5-10x smaller to upload than PNG with virtually no visual loss.
    - Small opaque images stay PNG for crisp icon/UI fidelity.
    """
    has_real_alpha = False
    if preserve_alpha and img.mode in ("RGBA", "LA"):
        alpha_band = img.getchannel("A")
        extrema = alpha_band.getextrema()
        if extrema and extrema[0] < 255:
            has_real_alpha = True

    if has_real_alpha:
        return pil_to_png_bytes(img), "image/png", "png"

    rgb = img.convert("RGB") if img.mode != "RGB" else img
    if (rgb.width * rgb.height) > 262_144:
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=92, optimize=True)
        return buf.getvalue(), "image/jpeg", "jpg"

    return pil_to_png_bytes(rgb), "image/png", "png"


def tensor_mask_to_png_bytes(mask_tensor: Any, *, invert: bool = False) -> bytes:
    """Convert a ComfyUI MASK tensor ([B, H, W], [H, W], or [B, H, W, 1]) to a B&W PNG.

    In Nebula inpaint protocol: white (255) = area to edit/inpaint, black (0) = area to keep.
    In ComfyUI MaskEditor: 1.0 = painted mask area, 0.0 = unmasked area.
    """
    arr = _to_numpy(mask_tensor).astype(np.float32)
    if arr.ndim == 4:
        arr = arr[0, :, :, 0]
    elif arr.ndim == 3:
        arr = arr[0]
    elif arr.ndim != 2:
        raise ValueError(f"无效的 MASK 张量维度：{arr.shape}")

    if invert:
        arr = 1.0 - arr
    arr = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, mode="L")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def bytes_to_pil_rgb_and_alpha_mask(raw_bytes: bytes) -> Tuple[Image.Image, np.ndarray]:
    """Decode image bytes into RGB PIL Image and ComfyUI-convention float32 mask [H, W].

    ComfyUI LoadImage convention: mask = 1.0 - (alpha / 255.0)
    (so fully opaque = 0.0, fully transparent = 1.0).
    If the source image has no alpha channel, returns an all-zero mask [H, W].
    """
    img = Image.open(io.BytesIO(raw_bytes))
    img = ImageOps.exif_transpose(img)
    if img.mode == "I":
        img = img.point(lambda i: i * (1 / 255))

    has_alpha = "A" in img.getbands()
    if has_alpha:
        rgba = img.convert("RGBA")
        alpha = np.array(rgba.getchannel("A"), dtype=np.float32) / 255.0
        mask = 1.0 - alpha
        rgb = rgba.convert("RGB")
    else:
        rgb = img.convert("RGB")
        mask = np.zeros((rgb.height, rgb.width), dtype=np.float32)

    return rgb, mask


def pil_list_to_comfy_tensors(
    items: List[Tuple[Image.Image, np.ndarray]],
) -> Tuple[Any, Any]:
    """Stack [(RGB PIL Image, mask [H, W]), ...] into ComfyUI IMAGE [B,H,W,3] & MASK [B,H,W].

    If images in a batch have slightly different resolutions, subsequent frames are safely
    resized (LANCZOS) to match the first image so ComfyUI batch stacking never crashes.
    """
    if not items:
        empty_img = np.zeros((1, 64, 64, 3), dtype=np.float32)
        empty_mask = np.zeros((1, 64, 64), dtype=np.float32)
        return _from_numpy(empty_img), _from_numpy(empty_mask)

    target_w, target_h = items[0][0].size
    img_arrays: List[np.ndarray] = []
    mask_arrays: List[np.ndarray] = []

    for rgb, mask in items:
        if rgb.size != (target_w, target_h):
            rgb = rgb.resize((target_w, target_h), Image.Resampling.LANCZOS)
            mask_img = Image.fromarray(np.clip(mask * 255.0, 0, 255).astype(np.uint8), mode="L")
            mask_img = mask_img.resize((target_w, target_h), Image.Resampling.BILINEAR)
            mask = np.array(mask_img, dtype=np.float32) / 255.0

        img_np = np.array(rgb, dtype=np.float32) / 255.0
        img_arrays.append(img_np)
        mask_arrays.append(mask.astype(np.float32))

    batched_img = np.stack(img_arrays, axis=0)
    batched_mask = np.stack(mask_arrays, axis=0)
    return _from_numpy(batched_img), _from_numpy(batched_mask)


def audio_dict_to_wav_bytes(audio: Dict[str, Any]) -> Tuple[bytes, float]:
    """Convert ComfyUI AUDIO dict ({waveform: [B, C, T], sample_rate: int}) to 16-bit PCM WAV bytes."""
    if not isinstance(audio, dict) or "waveform" not in audio:
        raise ValueError("无效的 AUDIO 输入：期望包含 waveform 和 sample_rate 的字典。")
    waveform = _to_numpy(audio["waveform"]).astype(np.float32)
    sample_rate = int(audio.get("sample_rate") or 44100)

    if waveform.ndim == 3:
        waveform = waveform[0]  # [C, T]
    elif waveform.ndim == 1:
        waveform = waveform[None, :]  # [1, T]

    channels, num_samples = waveform.shape[0], waveform.shape[1]
    duration_sec = float(num_samples) / float(max(1, sample_rate))

    # Interleave channels into [T, C] int16
    interleaved = np.clip(waveform.T, -1.0, 1.0)
    pcm = (interleaved * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(int(channels))
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue(), duration_sec


def get_comfy_output_dir(subfolder: str = "nebula") -> Path:
    """Resolve ComfyUI's output directory, falling back to ./output in standalone tests."""
    try:
        import folder_paths  # type: ignore

        base = Path(folder_paths.get_output_directory())
    except Exception:
        base = Path.cwd() / "output"
    target = base / subfolder if subfolder else base
    target.mkdir(parents=True, exist_ok=True)
    return target


def wrap_comfy_video(video_path: str) -> Any:
    """Wrap a local MP4 file path in ComfyUI's native VideoFromFile object when supported."""
    for module_path in (
        "comfy_api.input_impl",
        "comfy_api.latest._input_impl.video_types",
    ):
        try:
            mod = __import__(module_path, fromlist=["VideoFromFile"])
            video_cls = getattr(mod, "VideoFromFile", None)
            if video_cls is not None:
                return video_cls(video_path)
        except Exception:
            continue
    return video_path


def probe_video_duration_sec(video_path: str) -> Optional[float]:
    """Best-effort probe of a local video file's real duration in seconds (PyAV -> OpenCV)."""
    if not video_path or not Path(video_path).exists():
        return None
    try:
        import av  # type: ignore

        with av.open(video_path) as container:
            if container.duration is not None and container.duration > 0:
                return float(container.duration) / float(av.time_base)
            if container.streams.video:
                stream = container.streams.video[0]
                if stream.duration is not None and stream.time_base is not None:
                    dur = float(stream.duration * stream.time_base)
                    if dur > 0:
                        return dur
    except Exception:
        pass

    try:
        import cv2  # type: ignore

        cap = cv2.VideoCapture(video_path)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        cap.release()
        if fps > 0 and frames > 0:
            return frames / fps
    except Exception:
        pass
    return None


def _av_frame_to_float_rgb(frame: Any) -> np.ndarray:
    """Convert a single PyAV VideoFrame to float32 RGB array [H, W, 3] in [0, 1]."""
    if hasattr(frame, "to_ndarray"):
        try:
            return frame.to_ndarray(format="rgb24").astype(np.float32) / 255.0
        except Exception:
            pass
    pil_img = frame.to_image().convert("RGB")
    return np.array(pil_img, dtype=np.float32) / 255.0


def extract_video_preview_frame(video_path: str) -> Any:
    """Best-effort decode of the first frame of an MP4 into a ComfyUI IMAGE [1, H, W, 3]."""
    return extract_video_boundary_frames(video_path)[0]


def extract_video_boundary_frames(video_path: str) -> Tuple[Any, Any]:
    """Decode only the first frame and last frame of an MP4 into ComfyUI IMAGE [1, H, W, 3].

    Performance:
    - Uses PyAV container.seek() near EOF to avoid decoding & converting all intermediate frames
      (on a 60s 1080p video this drops memory from ~40GB transient allocations to ~50MB and
      latency from 15-25s down to <0.1s).
    - Even if seek fails on non-indexed streams, only the first and last VideoFrame objects
      are converted to RGB float32 — intermediate frames are never converted to PIL/numpy.
    """
    first_arr: Optional[np.ndarray] = None
    last_arr: Optional[np.ndarray] = None

    try:
        import av  # type: ignore

        with av.open(video_path) as container:
            first_frame = None
            for frame in container.decode(video=0):
                first_frame = frame
                break

            if first_frame is not None:
                first_arr = _av_frame_to_float_rgb(first_frame)
                last_frame = first_frame

                seek_succeeded = False
                if container.duration is not None and container.duration > 0:
                    try:
                        # Seek to ~1.5s before end so we only decode the trailing GOP.
                        target_ts = max(0, int(container.duration - 1.5 * av.time_base))
                        container.seek(target_ts, any_frame=False, backward=True)
                        tail_last = None
                        for frame in container.decode(video=0):
                            tail_last = frame
                        if tail_last is not None:
                            last_frame = tail_last
                            seek_succeeded = True
                    except Exception:
                        seek_succeeded = False

                if not seek_succeeded:
                    # Fallback sequential scan without converting intermediate frames.
                    for frame in container.decode(video=0):
                        last_frame = frame

                last_arr = first_arr if last_frame is first_frame else _av_frame_to_float_rgb(last_frame)

        if first_arr is not None:
            return _from_numpy(first_arr[None, ...]), _from_numpy((last_arr if last_arr is not None else first_arr)[None, ...])
    except Exception:
        pass

    try:
        import cv2  # type: ignore

        cap = cv2.VideoCapture(video_path)
        ok, bgr = cap.read()
        if ok and bgr is not None:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            first_arr = rgb.astype(np.float32) / 255.0
            last_arr = first_arr
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if frame_count > 1:
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, frame_count - 1))
                ok_last, bgr_last = cap.read()
                if ok_last and bgr_last is not None:
                    last_arr = cv2.cvtColor(bgr_last, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        cap.release()
        if first_arr is not None:
            return _from_numpy(first_arr[None, ...]), _from_numpy((last_arr if last_arr is not None else first_arr)[None, ...])
    except Exception:
        pass

    placeholder = np.zeros((1, 64, 64, 3), dtype=np.float32)
    return _from_numpy(placeholder), _from_numpy(placeholder.copy())


def resolve_video_input_to_bytes(video_input: Any) -> Tuple[Optional[bytes], str]:
    """Read raw video bytes from a ComfyUI VIDEO object or local file path string."""
    if video_input is None:
        return None, ""
    if isinstance(video_input, str):
        path = video_input.strip()
        if not path:
            return None, ""
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"找不到参考视频文件：{path}")
        return p.read_bytes(), p.name

    # ComfyUI VideoFromFile / VideoInput
    if hasattr(video_input, "get_stream_source"):
        src = video_input.get_stream_source()
        if isinstance(src, (str, os.PathLike)):
            p = Path(src)
            return p.read_bytes(), p.name
        if hasattr(src, "read"):
            src.seek(0)
            return src.read(), "reference.mp4"

    return None, ""
