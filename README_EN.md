# 🌌 ComfyUI-Nebula-AI — Official ComfyUI Plugin for Nebula AI Studio

[![GitHub Release](https://img.shields.io/github/v/release/HuaAdmin/ComfyUI-Nebula-AI?color=0ea5e9)](https://github.com/HuaAdmin/ComfyUI-Nebula-AI/releases)
[![npm version](https://img.shields.io/npm/v/comfyui-nebula-ai?color=14b8a6)](https://www.npmjs.com/package/comfyui-nebula-ai)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

[简体中文文档](./README.md) · [Get API Key](https://ainebula.cc/developer)

> **Unlock cloud multimodal image & video generation directly inside ComfyUI — no heavy local VRAM required.**  
> Supports **Nano Banana 3 (up to 8K / Cutout / 4-Layer Split / Vector SVG)**, **GPT Image 2.6**, **Muse Image 2.0**, **Google Veo 3.1 (1080p & First-Last Frame)**, **Muse Video v2 (up to 60s image/video/audio multi-ref)**, **Omni Flash**, **MiniMax H3 Max**, **Seedance**, and **Multimodal Prompt Optimization**.

## ✨ Highlights

- **Zero heavy dependencies**: Uses only `requests` and `Pillow` alongside ComfyUI's built-in `torch`/`numpy`.
- **Zero-leak API key management**: Configure once in ComfyUI **Settings (⚙️) → Nebula AI Studio** (stored locally in gitignored `config.json`) — keys are **never** serialized into exported workflow JSON or PNG metadata.
- **Live cloud model sync**: Right-click any Nebula node to refresh newly added backend models or run a zero-cost credit estimate without restarting ComfyUI.
- **Idiomatic ComfyUI integration**:
  - Native `IMAGE` `[B, H, W, 3]`, `MASK` `[B, H, W]` (seamless with built-in **MaskEditor**), `AUDIO`, and `VIDEO` (`VideoFromFile`, directly compatible with built-in **SaveVideo**) + inline video playback;
  - `NebulaImagePack` packs multiple reference images of arbitrary aspect ratios without cropping;
  - Live `ProgressBar` updates & instant ComfyUI Cancel/Interrupt support;
  - Built-in `seed` caching + idempotency keys to prevent accidental double billing;
  - Includes **5 ready-to-run workflow templates** (`Workflow → Browse Templates → ComfyUI-Nebula-AI`), bilingual i18n (`locales/en` & `locales/zh`), and in-app help pages.

## 🚀 Quick Install

### Option 1: One-Command NPM Installer (Recommended — installs & configures API key)
```bash
npx -y comfyui-nebula-ai@latest install --api-key "nb_sk_live_YOUR_API_KEY"
```
Specify a custom ComfyUI path if needed:
```bash
npx -y comfyui-nebula-ai@latest install --comfyui-dir "/path/to/ComfyUI" --api-key "nb_sk_live_YOUR_API_KEY"
```

### Option 2: ComfyUI-Manager / Git Clone
```bash
cd ComfyUI/custom_nodes
git clone https://github.com/HuaAdmin/ComfyUI-Nebula-AI.git
```

### Option 3: Download ZIP Release
Download the latest ZIP from [GitHub Releases](https://github.com/HuaAdmin/ComfyUI-Nebula-AI/releases), extract into `ComfyUI/custom_nodes/ComfyUI-Nebula-AI/`, and restart ComfyUI.

## 🧩 Included Nodes (10 Nodes under `Nebula AI 🌌`)

- `NebulaImageGenerate` — All-in-one T2I / multi-ref I2I / Inpaint / Cutout / 4-Layer Split / SVG
- `NebulaImageEdit` — Streamlined editing node for `LoadImage` + `MaskEditor`
- `NebulaVideoGenerate` — T2V / I2V / First-Last-Frame / Multi-Ref video generation with native `VIDEO` output & inline player
- `NebulaPromptOptimize` — Multimodal commercial visual director & video storyboard prompt optimizer
- `NebulaImagePack` — Pack multiple differently sized reference images into `NEBULA_IMAGE_LIST`
- `NebulaLayerUnpack` — Split 4-layer decomposition output into background, subject, effects, and text sockets
- `NebulaSaveSVG` — Save raw SVG markup to `output/nebula_svg/`
- `NebulaAccountStatus` — Query points balance, frozen points, and available concurrency slots
- `NebulaCostEstimate` — Zero-charge parameter validation & credit estimation
- `NebulaConfig` — Optional per-workflow API Key / Base URL override

## License

[MIT](./LICENSE)
