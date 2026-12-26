"""ComfyUI-Nebula-AI entry point.

Registers 10 custom nodes, frontend extension directory (./web), and PromptServer API routes.
"""

from __future__ import annotations

from .nebula_nodes.nodes_image import NebulaImageEdit, NebulaImageGenerate, NebulaSaveSVG
from .nebula_nodes.nodes_prompt import NebulaPromptOptimize
from .nebula_nodes.nodes_utils import (
    NebulaAccountStatus,
    NebulaConfig,
    NebulaCostEstimate,
    NebulaImagePack,
    NebulaLayerUnpack,
)
from .nebula_nodes.nodes_video import NebulaVideoGenerate
from .nebula_nodes.server_routes import register_server_routes

# Register custom backend HTTP routes when loaded inside ComfyUI.
register_server_routes()

NODE_CLASS_MAPPINGS = {
    "NebulaImageGenerate": NebulaImageGenerate,
    "NebulaImageEdit": NebulaImageEdit,
    "NebulaVideoGenerate": NebulaVideoGenerate,
    "NebulaPromptOptimize": NebulaPromptOptimize,
    "NebulaImagePack": NebulaImagePack,
    "NebulaLayerUnpack": NebulaLayerUnpack,
    "NebulaSaveSVG": NebulaSaveSVG,
    "NebulaConfig": NebulaConfig,
    "NebulaAccountStatus": NebulaAccountStatus,
    "NebulaCostEstimate": NebulaCostEstimate,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "NebulaImageGenerate": "🌌 Nebula 文生图 / 图生图",
    "NebulaImageEdit": "🎨 Nebula 修图 / 重绘 / 抠图 / 拆图层",
    "NebulaVideoGenerate": "🎬 Nebula AI 视频生成",
    "NebulaPromptOptimize": "✨ Nebula AI 提示词优化",
    "NebulaImagePack": "📦 Nebula 多参考图打包",
    "NebulaLayerUnpack": "🧩 Nebula 四图层拆解分离",
    "NebulaSaveSVG": "💾 Nebula 保存矢量 SVG",
    "NebulaConfig": "🔑 Nebula API 配置 (可选覆盖)",
    "NebulaAccountStatus": "💰 Nebula 账户余额查询",
    "NebulaCostEstimate": "🧮 Nebula 积分费用试算",
}

WEB_DIRECTORY = "./web"

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "WEB_DIRECTORY",
]
