"""Configuration management for ComfyUI-Nebula-AI.

Priority order (highest to lowest):
1. Explicit per-node NEBULA_CONFIG override (optional NebulaConfig node)
2. Local plugin config.json (saved via ComfyUI Settings Panel or CLI installer; gitignored)
3. Environment variables: NEBULA_API_KEY, NEBULA_API_BASE, NEBULA_TIMEOUT_SEC
4. Built-in defaults (https://ainebula.cc)
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_BASE_URL = "https://ainebula.cc"
DEFAULT_TIMEOUT_SEC = 300
MIN_TIMEOUT_SEC = 30
MAX_TIMEOUT_SEC = 1200

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = PACKAGE_ROOT / "config.json"

_LOCK = threading.RLock()


@dataclass(frozen=True)
class NebulaRuntimeConfig:
    api_key: str
    base_url: str = DEFAULT_BASE_URL
    timeout_sec: int = DEFAULT_TIMEOUT_SEC
    auto_refresh_models: bool = True

    def normalized_base_url(self) -> str:
        url = (self.base_url or DEFAULT_BASE_URL).strip().rstrip("/")
        if not url:
            return DEFAULT_BASE_URL
        if not url.startswith("http://") and not url.startswith("https://"):
            url = "https://" + url
        return url


def mask_api_key(key: str) -> str:
    """Return a safe masked representation of an API key for UI / logs."""
    raw = (key or "").strip()
    if not raw:
        return ""
    if len(raw) <= 10:
        return raw[:2] + "****" + raw[-2:]
    prefix = raw[:12] if raw.startswith("nb_sk_") else raw[:6]
    return f"{prefix}****{raw[-4:]}"


def clamp_timeout(value: Any, default: int = DEFAULT_TIMEOUT_SEC) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(MIN_TIMEOUT_SEC, min(MAX_TIMEOUT_SEC, num))


def load_local_config_file(config_path: Optional[Path] = None) -> Dict[str, Any]:
    path = config_path or CONFIG_FILE
    with _LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def save_local_config_file(
    *,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout_sec: Optional[int] = None,
    auto_refresh_models: Optional[bool] = None,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Merge and persist settings into local config.json with restrictive permissions."""
    path = config_path or CONFIG_FILE
    with _LOCK:
        current = load_local_config_file(path)
        if api_key is not None:
            cleaned_key = api_key.strip()
            # Avoid overwriting a saved real key with a masked placeholder from the UI.
            if cleaned_key == "" or "****" not in cleaned_key:
                current["api_key"] = cleaned_key
        if base_url is not None:
            cleaned_url = base_url.strip().rstrip("/")
            current["base_url"] = cleaned_url or DEFAULT_BASE_URL
        if timeout_sec is not None:
            current["timeout_sec"] = clamp_timeout(timeout_sec)
        if auto_refresh_models is not None:
            current["auto_refresh_models"] = bool(auto_refresh_models)

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(current, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return current


def resolve_config(
    override: Optional[Dict[str, Any]] = None,
    config_path: Optional[Path] = None,
) -> NebulaRuntimeConfig:
    """Resolve effective runtime config by merging defaults, env, file, and node override."""
    file_cfg = load_local_config_file(config_path)

    env_key = os.environ.get("NEBULA_API_KEY", "").strip()
    env_url = os.environ.get("NEBULA_API_BASE", "").strip().rstrip("/")
    env_timeout = os.environ.get("NEBULA_TIMEOUT_SEC", "").strip()

    api_key = str(file_cfg.get("api_key") or "").strip() or env_key
    base_url = str(file_cfg.get("base_url") or "").strip().rstrip("/") or env_url or DEFAULT_BASE_URL
    timeout_sec = clamp_timeout(
        file_cfg.get("timeout_sec") if "timeout_sec" in file_cfg else env_timeout,
        default=DEFAULT_TIMEOUT_SEC,
    )
    auto_refresh = bool(file_cfg.get("auto_refresh_models", True))

    if isinstance(override, dict):
        ov_key = str(override.get("api_key") or "").strip()
        ov_url = str(override.get("base_url") or "").strip().rstrip("/")
        if ov_key and "****" not in ov_key:
            api_key = ov_key
        if ov_url:
            base_url = ov_url
        if "timeout_sec" in override and override["timeout_sec"] is not None:
            timeout_sec = clamp_timeout(override["timeout_sec"], default=timeout_sec)

    cfg = NebulaRuntimeConfig(
        api_key=api_key,
        base_url=base_url,
        timeout_sec=timeout_sec,
        auto_refresh_models=auto_refresh,
    )
    return NebulaRuntimeConfig(
        api_key=cfg.api_key,
        base_url=cfg.normalized_base_url(),
        timeout_sec=cfg.timeout_sec,
        auto_refresh_models=cfg.auto_refresh_models,
    )


def get_public_config_summary(config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Return a UI-safe configuration summary without exposing the raw API key."""
    cfg = resolve_config(config_path=config_path)
    return {
        "has_api_key": bool(cfg.api_key),
        "masked_api_key": mask_api_key(cfg.api_key),
        "base_url": cfg.base_url,
        "timeout_sec": cfg.timeout_sec,
        "auto_refresh_models": cfg.auto_refresh_models,
        "config_file": str(config_path or CONFIG_FILE),
    }
