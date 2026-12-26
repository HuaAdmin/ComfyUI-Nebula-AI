# 🌌 Nebula Image Generate (`NebulaImageGenerate`)

All-in-one cloud image generation node connected directly to **Nebula AI Studio** (Nano Banana 3/Pro/Flash, GPT Image 2.6, Muse Image 2.0, Grok, etc.).

## Quick Start (3 Steps)
1. Open ComfyUI **Settings (⚙️) → Nebula AI Studio** and paste your `nb_sk_live_...` API key once.
2. Enter your **prompt**, choose a **model**, **aspect_ratio**, and **resolution**.
3. Connect `images` to **PreviewImage** or **SaveImage**, then press **Queue**.

## Tips
- **Auto mode (`task_mode = auto`)**: Automatically switches between `t2i`, `i2i` (when images are wired), and `inpaint` (when `mask` is wired).
- **Save credits with `seed`**: Keeping `seed` fixed lets ComfyUI reuse cached results without charging again. Change `seed` to generate a fresh variation.
- **Right-click menu**: Refresh live cloud models, run a zero-cost credit estimate, or check your balance anytime.
