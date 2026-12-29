"""Custom PromptServer HTTP routes for ComfyUI-Nebula-AI frontend extension.

Endpoints:
- GET  /nebula/config          -> masked config summary (never exposes raw API key)
- POST /nebula/config          -> save api_key / base_url / timeout_sec / auto_refresh_models to config.json
- POST /nebula/test            -> test connection & return account points/concurrency
- GET  /nebula/models          -> return cached (or refreshed) model catalog
- POST /nebula/models/refresh  -> force refresh live model catalog from Nebula backend
- POST /nebula/estimate        -> non-charging preflight credit estimation for right-click menu
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict

from .catalog import get_cached_models, refresh_models_from_cloud
from .client import NebulaAPIError, NebulaClient
from .config import get_public_config_summary, resolve_config, save_local_config_file

LOGGER = logging.getLogger("ComfyUI-Nebula-AI")
_ROUTES_REGISTERED = False


def register_server_routes() -> bool:
    """Register routes on PromptServer.instance.routes if running inside ComfyUI."""
    global _ROUTES_REGISTERED
    if _ROUTES_REGISTERED:
        return True

    try:
        from aiohttp import web  # type: ignore
        from server import PromptServer  # type: ignore
    except Exception:
        return False

    instance = getattr(PromptServer, "instance", None)
    if instance is None or not hasattr(instance, "routes"):
        return False

    routes = instance.routes

    @routes.get("/nebula/config")
    async def nebula_get_config(request):
        return web.json_response({"ok": True, "config": get_public_config_summary()})

    @routes.post("/nebula/config")
    async def nebula_save_config(request):
        try:
            body: Dict[str, Any] = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "无效的 JSON 请求体"}, status=400)

        save_local_config_file(
            api_key=body.get("api_key") if "api_key" in body else None,
            base_url=body.get("base_url") if "base_url" in body else None,
            timeout_sec=body.get("timeout_sec") if "timeout_sec" in body else None,
            auto_refresh_models=body.get("auto_refresh_models") if "auto_refresh_models" in body else None,
        )
        return web.json_response({"ok": True, "config": get_public_config_summary()})

    @routes.post("/nebula/test")
    async def nebula_test_connection(request):
        body: Dict[str, Any] = {}
        try:
            if request.can_read_body:
                body = await request.json()
        except Exception:
            body = {}

        override = None
        if body.get("api_key") or body.get("base_url"):
            override = {
                "api_key": body.get("api_key", ""),
                "base_url": body.get("base_url", ""),
            }

        def _do_test() -> Dict[str, Any]:
            cfg = resolve_config(override=override)
            client = NebulaClient(cfg)
            account_resp = client.get_account()
            acc = account_resp.get("account") if isinstance(account_resp.get("account"), dict) else account_resp
            return {
                "ok": True,
                "base_url": cfg.base_url,
                "nickname": acc.get("nickname", ""),
                "points_balance": acc.get("points_balance", 0),
                "points_frozen": acc.get("points_frozen", 0),
                "effective_concurrency": acc.get("effective_concurrency", 1),
                "active_tasks_count": acc.get("active_tasks_count", 0),
                "available_slots": acc.get("available_slots", 0),
            }

        try:
            result = await asyncio.to_thread(_do_test)
            return web.json_response(result)
        except NebulaAPIError as exc:
            return web.json_response({"ok": False, "error": str(exc), "code": exc.code}, status=exc.status_code or 400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=500)

    @routes.get("/nebula/models")
    async def nebula_get_models(request):
        media_type = request.query.get("media_type", "")
        allow_net = request.query.get("refresh", "").lower() in ("1", "true", "yes")
        models = await asyncio.to_thread(get_cached_models, media_type=media_type, allow_network=allow_net)
        return web.json_response({"ok": True, "models": models, "total": len(models)})

    @routes.post("/nebula/models/refresh")
    async def nebula_refresh_models(request):
        try:
            models = await asyncio.to_thread(refresh_models_from_cloud)
            return web.json_response({"ok": True, "models": models, "total": len(models)})
        except NebulaAPIError as exc:
            return web.json_response({"ok": False, "error": str(exc), "code": exc.code}, status=exc.status_code or 400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=500)

    @routes.post("/nebula/estimate")
    async def nebula_estimate_cost(request):
        try:
            body: Dict[str, Any] = await request.json()
        except Exception:
            return web.json_response({"ok": False, "error": "无效的 JSON 请求体"}, status=400)

        model_code = str(body.get("model_code") or "").strip()
        count = int(body.get("count") or 1)
        params = dict(body.get("params")) if isinstance(body.get("params"), dict) else {}
        if not model_code:
            return web.json_response({"ok": False, "error": "缺少 model_code"}, status=400)

        # Allow right-click flf2v cost preflight without requiring an uploaded frame URL.
        if (params.get("task_mode") == "flf2v" or params.get("first_last_frame")) and not params.get("images"):
            params["first_last_frame"] = True
            params["images"] = ["https://ainebula.cc/placeholder-frame.png"]

        def _do_est() -> Dict[str, Any]:
            client = NebulaClient()
            return client.estimate_task(model_code=model_code, count=count, params=params)

        try:
            resp = await asyncio.to_thread(_do_est)
            return web.json_response({"ok": True, **resp})
        except NebulaAPIError as exc:
            return web.json_response({"ok": False, "error": str(exc), "code": exc.code}, status=exc.status_code or 400)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=500)

    _ROUTES_REGISTERED = True
    LOGGER.info("[Nebula AI] 已注册 ComfyUI 扩展路由 (/nebula/config, /nebula/test, /nebula/models, /nebula/estimate)")
    return True
