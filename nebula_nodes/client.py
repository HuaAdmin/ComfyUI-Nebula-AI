"""HTTP client for Nebula AI Studio Open API v1 (/api/open/v1/*)."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

try:
    import requests
except ImportError:  # pragma: no cover - fallback if user hasn't installed requests
    requests = None

from .config import NebulaRuntimeConfig, resolve_config


class NebulaAPIError(RuntimeError):
    """Structured error raised when Nebula API returns a non-2xx or task fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 0,
        code: str = "",
        retryable: bool = False,
        request_id: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.retryable = retryable
        self.request_id = request_id


_FRIENDLY_ERROR_HINTS: Dict[str, str] = {
    "unauthorized": "未检测到有效 API Key，请在 ComfyUI 右上角「设置 → Nebula AI」中填写 nb_sk_live_ 密钥。",
    "invalid_api_key": "API Key 无效、已过期或已吊销，请前往 Nebula 开发者中心重新创建。",
    "insufficient_scope": "当前 API Key 权限不足，请在开发者中心勾选对应权限（建议选择「全功能创作」模板）。",
    "api_access_not_approved": "当前账号尚未开通开放 API 权限，请前往网站「开发者中心」提交申请。",
    "api_access_pending": "你的开放 API 权限申请正在审核中，请耐心等待管理员通过。",
    "api_access_rejected": "开放 API 权限申请未通过，请前往网站「开发者中心」查看原因。",
    "api_access_revoked": "开放 API 权限已被收回，请联系站点管理员。",
    "email_bind_required": "请先在 Nebula 网站个人中心绑定电子邮箱后再开始创作。",
    "model_not_found": "所选模型不存在或已下架，请右键节点点击「🔄 刷新云端模型列表」后重选。",
    "rate_limited": "请求频率触发限流，插件将自动退避重试；若频繁出现请稍降低并发。",
    "maintenance_mode": "Nebula 开放 API 当前处于维护模式，请稍后再试。",
}


def format_api_error(status_code: int, payload: Any) -> NebulaAPIError:
    err_obj = payload.get("error") if isinstance(payload, dict) else None
    code = ""
    raw_msg = ""
    retryable = status_code in (429, 502, 503, 504)
    request_id = ""

    if isinstance(err_obj, dict):
        code = str(err_obj.get("code") or "")
        raw_msg = str(err_obj.get("message") or "")
        if "retryable" in err_obj:
            retryable = bool(err_obj["retryable"])
        request_id = str(err_obj.get("request_id") or "")
    elif isinstance(err_obj, str):
        raw_msg = err_obj
    elif isinstance(payload, dict):
        raw_msg = str(payload.get("message") or "")

    hint = _FRIENDLY_ERROR_HINTS.get(code, "")
    parts = [f"[Nebula API {status_code}]"]
    if raw_msg:
        parts.append(raw_msg)
    elif code:
        parts.append(code)
    else:
        parts.append("请求失败")
    if hint and hint not in raw_msg:
        parts.append(f"（建议：{hint}）")
    if request_id:
        parts.append(f"[req: {request_id}]")

    return NebulaAPIError(
        " ".join(parts),
        status_code=status_code,
        code=code,
        retryable=retryable,
        request_id=request_id,
    )


def _check_comfy_interrupt() -> None:
    """Allow immediate cancellation when the user clicks Cancel in ComfyUI."""
    try:
        import comfy.model_management as mm  # type: ignore

        mm.throw_exception_if_processing_interrupted()
    except ImportError:
        pass


class _SafeProgressBar:
    """Wrapper around comfy.utils.ProgressBar that degrades cleanly in unit tests."""

    def __init__(self, total: int = 100) -> None:
        self.total = max(1, int(total))
        self.current = 0
        self._pbar = None
        try:
            from comfy.utils import ProgressBar  # type: ignore

            self._pbar = ProgressBar(self.total)
        except Exception:
            self._pbar = None

    def update_absolute(self, value: int) -> None:
        clamped = max(0, min(self.total, int(value)))
        if clamped < self.current:
            return
        self.current = clamped
        if self._pbar is not None:
            try:
                self._pbar.update_absolute(clamped, self.total)
            except Exception:
                pass


def build_idempotency_key(prefix: str, payload: Dict[str, Any]) -> str:
    """Build a stable, <= 64 char idempotency key to prevent duplicate billing on retries."""
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return f"comfy_{prefix}_{digest}"[:64]


def _sanitize_ascii_filename(raw_name: str, fallback: str) -> str:
    """Force upload filenames to pure ASCII letters/digits/underscore/dot.

    Upstream video models (notably Meta Muse Video) reject multipart uploads whose
    reference filename contains CJK or non-ASCII characters with HTTP 400.
    """
    name = (raw_name or "").strip().replace("\\", "/").split("/")[-1]
    if "." in name:
        stem, ext = name.rsplit(".", 1)
        clean_ext = "".join(ch for ch in ext.lower() if ch.isascii() and ch.isalnum())[:8]
    else:
        stem, clean_ext = name, ""
    clean_stem = "".join(ch if (ch.isascii() and (ch.isalnum() or ch in ("_", "-"))) else "_" for ch in stem)
    clean_stem = "_".join(part for part in clean_stem.split("_") if part)[:48]
    if not clean_stem:
        return fallback
    if not clean_ext:
        fallback_ext = fallback.rsplit(".", 1)[1] if "." in fallback else "bin"
        clean_ext = fallback_ext
    return f"{clean_stem}.{clean_ext}"


class NebulaClient:
    """Synchronous client for Nebula AI Studio Open API v1."""

    def __init__(
        self,
        config: Optional[NebulaRuntimeConfig] = None,
        *,
        override: Optional[Dict[str, Any]] = None,
        session: Any = None,
    ) -> None:
        self.config = config or resolve_config(override=override)
        self.base_url = self.config.normalized_base_url()
        self.api_key = self.config.api_key.strip()
        self.timeout_sec = self.config.timeout_sec
        if session is not None:
            self._session = session
        elif requests is not None:
            self._session = requests.Session()
        else:
            raise RuntimeError("缺少 Python 依赖 requests，请运行: pip install requests")

    def require_api_key(self) -> None:
        if not self.api_key or "YOUR_API_KEY" in self.api_key:
            raise NebulaAPIError(
                "尚未配置 Nebula API Key！请点击 ComfyUI 右上角「设置 (⚙️) → Nebula AI」填写 nb_sk_live_... 密钥，或接入 Nebula API 配置节点。",
                status_code=401,
                code="unauthorized",
            )

    def _headers(self, extra: Optional[Dict[str, str]] = None, include_auth: bool = True) -> Dict[str, str]:
        headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": "ComfyUI-Nebula-AI/1.1.0",
        }
        if include_auth and self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if extra:
            headers.update(extra)
        return headers

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        require_auth: bool = True,
        timeout: Optional[float] = None,
        max_retries: int = 2,
    ) -> Dict[str, Any]:
        if require_auth:
            self.require_api_key()

        url = self.base_url + path
        if params:
            clean_params = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean_params:
                url = f"{url}?{urlencode(clean_params)}"

        headers = self._headers(extra_headers, include_auth=require_auth)
        if json_body is not None:
            headers.setdefault("Content-Type", "application/json")

        req_timeout = timeout or min(60.0, float(self.timeout_sec))
        last_err: Optional[Exception] = None

        for attempt in range(max_retries + 1):
            _check_comfy_interrupt()
            try:
                resp = self._session.request(
                    method=method.upper(),
                    url=url,
                    headers=headers,
                    json=json_body,
                    timeout=req_timeout,
                )
            except Exception as exc:
                last_err = exc
                if attempt < max_retries:
                    time.sleep(min(4.0, 1.0 * (attempt + 1)))
                    continue
                raise NebulaAPIError(
                    f"无法连接 Nebula 服务器 ({self.base_url})：{exc}。请检查网络、代理或站点地址是否正确。",
                    retryable=True,
                ) from exc

            try:
                data = resp.json() if resp.content else {}
            except Exception:
                data = {"message": resp.text[:400]}

            if 200 <= resp.status_code < 300:
                return data if isinstance(data, dict) else {"data": data}

            api_err = format_api_error(resp.status_code, data)
            if api_err.retryable and attempt < max_retries:
                retry_after = 0.0
                try:
                    retry_after = float(resp.headers.get("Retry-After", "0") or 0)
                except ValueError:
                    retry_after = 0.0
                sleep_sec = max(retry_after, min(6.0, 1.5 * (attempt + 1)))
                time.sleep(sleep_sec)
                continue
            raise api_err

        raise NebulaAPIError(f"请求失败：{last_err}", retryable=True)

    # --- Discovery & Account ---

    def get_meta(self) -> Dict[str, Any]:
        return self.request_json("GET", "/api/open/v1/meta", require_auth=False, timeout=20.0)

    def get_account(self) -> Dict[str, Any]:
        return self.request_json("GET", "/api/open/v1/account", timeout=20.0)

    def list_models(
        self,
        *,
        media_type: str = "",
        series: str = "",
        mode: str = "",
    ) -> List[Dict[str, Any]]:
        data = self.request_json(
            "GET",
            "/api/open/v1/models",
            params={"media_type": media_type, "series": series, "mode": mode},
            timeout=25.0,
        )
        models = data.get("models")
        return models if isinstance(models, list) else []

    def estimate_task(
        self,
        *,
        model_code: str,
        count: int = 1,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {
            "model_code": model_code,
            "count": max(1, int(count)),
            "params": params or {},
        }
        return self.request_json("POST", "/api/open/v1/tasks/estimate", json_body=body, timeout=25.0)

    # --- Prompt Optimization ---

    def optimize_prompt(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return self.request_json("POST", "/api/open/v1/prompt/optimize", json_body=payload, timeout=90.0)

    # --- Reference Asset Upload ---

    def upload_bytes(
        self,
        raw_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        asset_type: str = "image",
        duration_sec: Optional[float] = None,
    ) -> str:
        """Upload raw binary content via multipart/form-data and return its public_url."""
        self.require_api_key()
        url = self.base_url + "/api/open/v1/assets/upload"
        form_data: Dict[str, Any] = {"asset_type": asset_type}
        if duration_sec is not None and duration_sec > 0:
            form_data["duration_sec"] = str(duration_sec)
        safe_filename = _sanitize_ascii_filename(filename, f"nebula_{asset_type}.bin")
        files = {"file": (safe_filename, raw_bytes, mime_type)}

        _check_comfy_interrupt()
        try:
            resp = self._session.post(
                url,
                headers=self._headers(),
                data=form_data,
                files=files,
                timeout=max(60.0, min(180.0, float(self.timeout_sec))),
            )
        except Exception as exc:
            raise NebulaAPIError(f"上传参考素材失败：{exc}", retryable=True) from exc

        try:
            data = resp.json() if resp.content else {}
        except Exception:
            data = {"message": resp.text[:400]}

        if not (200 <= resp.status_code < 300):
            raise format_api_error(resp.status_code, data)

        asset = data.get("asset") if isinstance(data, dict) else None
        public_url = ""
        if isinstance(asset, dict):
            public_url = str(asset.get("public_url") or "")
        if not public_url and isinstance(data, dict):
            public_url = str(data.get("public_url") or "")
        if not public_url:
            raise NebulaAPIError("上传素材成功但服务端未返回 public_url。")
        return self.absolutize_url(public_url)

    def absolutize_url(self, raw_url: str) -> str:
        url = (raw_url or "").strip()
        if not url or url.startswith("http://") or url.startswith("https://") or url.startswith("data:"):
            return url
        if url.startswith("/"):
            return self.base_url + url
        return self.base_url + "/" + url

    # --- Task Submission & Interruptible Progress Polling ---

    def submit_and_wait_tasks(
        self,
        *,
        model_code: str,
        prompt: str,
        count: int = 1,
        params: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        poll_interval_sec: float = 2.0,
        timeout_sec: Optional[int] = None,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Submit task(s) asynchronously and poll with ComfyUI progress + cancellation support."""
        body: Dict[str, Any] = {
            "model_code": model_code,
            "prompt": prompt,
            "count": max(1, int(count)),
            "params": params or {},
            "wait": False,
        }
        extra_headers: Dict[str, str] = {}
        if idempotency_key:
            body["idempotency_key"] = idempotency_key
            extra_headers["Idempotency-Key"] = idempotency_key

        pbar = _SafeProgressBar(100)
        pbar.update_absolute(5)
        if progress_callback:
            progress_callback(5, "正在提交任务到 Nebula 云端...")

        submit_resp = self.request_json(
            "POST",
            "/api/open/v1/tasks",
            json_body=body,
            extra_headers=extra_headers,
            timeout=60.0,
            max_retries=1,
        )

        tasks = submit_resp.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            single = submit_resp.get("task")
            tasks = [single] if isinstance(single, dict) else []
        if not tasks:
            raise NebulaAPIError("服务端提交成功但未返回任务编号。")

        task_nos = [str(t.get("task_no") or "") for t in tasks if t.get("task_no")]
        if not task_nos:
            raise NebulaAPIError("返回任务缺少 task_no。")

        max_wait = float(timeout_sec or self.timeout_sec)
        deadline = time.monotonic() + max_wait
        latest_by_no: Dict[str, Dict[str, Any]] = {str(t["task_no"]): t for t in tasks if t.get("task_no")}

        while True:
            _check_comfy_interrupt()

            all_done = True
            total_progress = 0
            for no in task_nos:
                t = latest_by_no.get(no) or {}
                status = str(t.get("status") or "")
                if status not in ("completed", "failed"):
                    all_done = False
                    detail = self.request_json("GET", f"/api/open/v1/tasks/{no}", timeout=30.0)
                    t = detail.get("task") if isinstance(detail.get("task"), dict) else t
                    latest_by_no[no] = t
                    status = str(t.get("status") or "")
                prog = int(t.get("progress") or 0)
                if status in ("completed", "failed"):
                    prog = 100
                total_progress += max(0, min(100, prog))

            avg_progress = max(8, min(98, total_progress // max(1, len(task_nos))))
            all_terminal = all(
                str((latest_by_no.get(no) or {}).get("status") or "") in ("completed", "failed")
                for no in task_nos
            )
            if all_terminal:
                pbar.update_absolute(100)
                if progress_callback:
                    progress_callback(100, "云端生成完成")
                break

            pbar.update_absolute(avg_progress)
            if progress_callback:
                progress_callback(avg_progress, f"云端生成中 ({avg_progress}%)...")

            if time.monotonic() >= deadline:
                raise NebulaAPIError(
                    f"等待任务超时（超过 {int(max_wait)} 秒，任务号：{', '.join(task_nos)}）。"
                    f"云端任务仍在后台运行且不会重复扣费，可稍后在 Nebula 网站历史记录查看或在设置中调大超时时间。",
                    retryable=True,
                )

            # Sleep in short slices so ComfyUI Cancel reacts within 0.25s.
            remaining_sleep = poll_interval_sec
            while remaining_sleep > 0:
                _check_comfy_interrupt()
                step = min(0.25, remaining_sleep)
                time.sleep(step)
                remaining_sleep -= step

        final_tasks = [latest_by_no[no] for no in task_nos]
        failed = [t for t in final_tasks if str(t.get("status") or "") == "failed"]
        succeeded = [t for t in final_tasks if str(t.get("status") or "") == "completed"]
        if not succeeded and failed:
            err_msg = str(failed[0].get("error_message") or failed[0].get("error_code") or "生成失败")
            raise NebulaAPIError(f"云端生成失败（任务 {failed[0].get('task_no')}）：{err_msg}")

        meta_summary = {
            "points_balance": submit_resp.get("points_balance"),
            "points_frozen": submit_resp.get("points_frozen"),
            "idempotent_replay": bool(submit_resp.get("idempotent_replay")),
            "storage_warning": submit_resp.get("storage_warning", ""),
            "failed_count": len(failed),
            "succeeded_count": len(succeeded),
        }
        return final_tasks, meta_summary

    def download_bytes(self, url: str, *, timeout: float = 120.0) -> Tuple[bytes, str]:
        """Download a generated output file (image, SVG, GIF, MP4) into memory."""
        full_url = self.absolutize_url(url)
        _check_comfy_interrupt()
        try:
            resp = self._session.get(full_url, timeout=timeout)
        except Exception as exc:
            raise NebulaAPIError(f"下载生成结果失败 ({full_url})：{exc}", retryable=True) from exc
        if not (200 <= resp.status_code < 300):
            raise NebulaAPIError(f"下载生成结果失败：HTTP {resp.status_code} ({full_url})", status_code=resp.status_code)
        content_type = str(resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        return resp.content, content_type
