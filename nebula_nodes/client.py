"""HTTP client for Nebula AI Studio Open API v1 (/api/open/v1/*).

Performance & reliability highlights:
- Shared keep-alive `requests.Session` pool per (base_url, api_key)
- In-memory SHA256 -> public_url upload cache (10 min TTL) to avoid re-uploading unchanged images/videos
- Interruptible retries (0.25s slices) on network / 5xx / 429 errors for JSON, upload, and download
- Event-driven SSE (/api/open/v1/tasks/stream) task waiting with automatic concurrent polling fallback
- Streaming download to disk (`download_to_file`) for large MP4/WebM videos
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

try:
    import requests
    from requests.adapters import HTTPAdapter
except ImportError:  # pragma: no cover - fallback if user hasn't installed requests
    requests = None
    HTTPAdapter = None  # type: ignore

from .config import NebulaRuntimeConfig, resolve_config

CLIENT_VERSION = "1.2.0"

_SESSION_LOCK = threading.RLock()
_SHARED_SESSIONS: Dict[str, Any] = {}
_MAX_SHARED_SESSIONS = 16

_UPLOAD_CACHE_LOCK = threading.RLock()
# key: (base_url, key_hash, asset_type, content_sha256) -> (expires_monotonic, public_url)
_UPLOAD_CACHE: Dict[Tuple[str, str, str, str], Tuple[float, str]] = {}
_UPLOAD_CACHE_TTL_SEC = 600.0
_UPLOAD_CACHE_MAX_ITEMS = 256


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


def _interruptible_sleep(seconds: float) -> None:
    """Sleep in <=0.25s slices so ComfyUI Cancel interrupts promptly."""
    remaining = max(0.0, float(seconds))
    while remaining > 0:
        _check_comfy_interrupt()
        step = min(0.25, remaining)
        time.sleep(step)
        remaining -= step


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


def _get_shared_session(base_url: str) -> Any:
    """Return a pooled thread-safe requests.Session for keep-alive connection reuse."""
    if requests is None:
        raise RuntimeError("缺少 Python 依赖 requests，请运行: pip install requests")
    with _SESSION_LOCK:
        sess = _SHARED_SESSIONS.get(base_url)
        if sess is not None:
            return sess
        if len(_SHARED_SESSIONS) >= _MAX_SHARED_SESSIONS:
            oldest_key = next(iter(_SHARED_SESSIONS))
            old = _SHARED_SESSIONS.pop(oldest_key, None)
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
        sess = requests.Session()
        if HTTPAdapter is not None:
            adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16)
            sess.mount("http://", adapter)
            sess.mount("https://", adapter)
        _SHARED_SESSIONS[base_url] = sess
        return sess


def clear_upload_cache() -> None:
    """Clear the process-wide SHA256 -> public_url upload cache (primarily for tests)."""
    with _UPLOAD_CACHE_LOCK:
        _UPLOAD_CACHE.clear()


def _lookup_upload_cache(cache_key: Tuple[str, str, str, str]) -> str:
    now = time.monotonic()
    with _UPLOAD_CACHE_LOCK:
        entry = _UPLOAD_CACHE.get(cache_key)
        if entry is None:
            return ""
        expires_at, url = entry
        if now >= expires_at:
            _UPLOAD_CACHE.pop(cache_key, None)
            return ""
        return url


def _store_upload_cache(cache_key: Tuple[str, str, str, str], public_url: str) -> None:
    now = time.monotonic()
    with _UPLOAD_CACHE_LOCK:
        if len(_UPLOAD_CACHE) >= _UPLOAD_CACHE_MAX_ITEMS:
            # Prune expired entries first, then evict oldest.
            expired = [k for k, (exp, _) in _UPLOAD_CACHE.items() if now >= exp]
            for k in expired:
                _UPLOAD_CACHE.pop(k, None)
            if len(_UPLOAD_CACHE) >= _UPLOAD_CACHE_MAX_ITEMS:
                _UPLOAD_CACHE.pop(next(iter(_UPLOAD_CACHE)), None)
        _UPLOAD_CACHE[cache_key] = (now + _UPLOAD_CACHE_TTL_SEC, public_url)


class NebulaClient:
    """Synchronous client for Nebula AI Studio Open API v1."""

    def __init__(
        self,
        config: Optional[NebulaRuntimeConfig] = None,
        *,
        override: Optional[Dict[str, Any]] = None,
        session: Any = None,
        use_upload_cache: bool = True,
    ) -> None:
        self.config = config or resolve_config(override=override)
        self.base_url = self.config.normalized_base_url()
        self.api_key = self.config.api_key.strip()
        self.timeout_sec = self.config.timeout_sec
        self._use_upload_cache = use_upload_cache
        self._custom_session = session is not None
        if session is not None:
            self._session = session
        else:
            self._session = _get_shared_session(self.base_url)

    def _api_key_hash(self) -> str:
        if not self.api_key:
            return ""
        return hashlib.sha256(self.api_key.encode("utf-8")).hexdigest()[:16]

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
            "User-Agent": f"ComfyUI-Nebula-AI/{CLIENT_VERSION}",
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
                    _interruptible_sleep(min(4.0, 1.0 * (attempt + 1)))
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
                _interruptible_sleep(sleep_sec)
                continue
            raise api_err

        raise NebulaAPIError(f"请求失败：{last_err}", retryable=True)

    # --- Discovery & Account ---

    def get_meta(self) -> Dict[str, Any]:
        return self.request_json("GET", "/api/open/v1/meta", require_auth=False, timeout=15.0, max_retries=1)

    def get_account(self) -> Dict[str, Any]:
        return self.request_json("GET", "/api/open/v1/account", timeout=20.0)

    def list_models(
        self,
        *,
        media_type: str = "",
        series: str = "",
        mode: str = "",
        timeout: float = 20.0,
        max_retries: int = 1,
    ) -> List[Dict[str, Any]]:
        data = self.request_json(
            "GET",
            "/api/open/v1/models",
            params={"media_type": media_type, "series": series, "mode": mode},
            timeout=timeout,
            max_retries=max_retries,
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
        max_retries: int = 2,
    ) -> str:
        """Upload raw binary content via multipart/form-data and return its public_url.

        Uses an in-memory SHA256 cache (10 min TTL) so repeated runs with the same
        reference image/video skip re-uploading completely.
        """
        self.require_api_key()

        content_sha = hashlib.sha256(raw_bytes).hexdigest()
        cache_key = (self.base_url, self._api_key_hash(), asset_type, content_sha)
        if self._use_upload_cache:
            cached_url = _lookup_upload_cache(cache_key)
            if cached_url:
                return cached_url

        url = self.base_url + "/api/open/v1/assets/upload"
        form_data: Dict[str, Any] = {"asset_type": asset_type}
        if duration_sec is not None and duration_sec > 0:
            form_data["duration_sec"] = str(round(float(duration_sec), 3))
        safe_filename = _sanitize_ascii_filename(filename, f"nebula_{asset_type}.bin")
        upload_timeout = max(60.0, min(180.0, float(self.timeout_sec)))

        last_err: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            _check_comfy_interrupt()
            files = {"file": (safe_filename, raw_bytes, mime_type)}
            try:
                resp = self._session.post(
                    url,
                    headers=self._headers(),
                    data=form_data,
                    files=files,
                    timeout=upload_timeout,
                )
            except Exception as exc:
                last_err = exc
                if attempt < max_retries:
                    _interruptible_sleep(min(4.0, 1.0 * (attempt + 1)))
                    continue
                raise NebulaAPIError(f"上传参考素材失败：{exc}", retryable=True) from exc

            try:
                data = resp.json() if resp.content else {}
            except Exception:
                data = {"message": resp.text[:400]}

            if 200 <= resp.status_code < 300:
                asset = data.get("asset") if isinstance(data, dict) else None
                public_url = ""
                if isinstance(asset, dict):
                    public_url = str(asset.get("public_url") or "")
                if not public_url and isinstance(data, dict):
                    public_url = str(data.get("public_url") or "")
                if not public_url:
                    raise NebulaAPIError("上传素材成功但服务端未返回 public_url。")
                full_url = self.absolutize_url(public_url)
                if self._use_upload_cache:
                    _store_upload_cache(cache_key, full_url)
                return full_url

            api_err = format_api_error(resp.status_code, data)
            if api_err.retryable and attempt < max_retries:
                _interruptible_sleep(min(6.0, 1.5 * (attempt + 1)))
                continue
            raise api_err

        raise NebulaAPIError(f"上传参考素材失败：{last_err}", retryable=True)

    def upload_many(
        self,
        items: List[Tuple[bytes, str, str, str]],
        *,
        max_workers: int = 4,
    ) -> List[str]:
        """Concurrently upload [(raw_bytes, filename, mime_type, asset_type), ...] preserving order."""
        if not items:
            return []
        if len(items) == 1 or max_workers <= 1:
            return [
                self.upload_bytes(raw, filename=fn, mime_type=mime, asset_type=atype)
                for raw, fn, mime, atype in items
            ]

        results: List[Optional[str]] = [None] * len(items)
        workers = min(max_workers, len(items))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fut_to_idx = {
                pool.submit(self.upload_bytes, raw, filename=fn, mime_type=mime, asset_type=atype): idx
                for idx, (raw, fn, mime, atype) in enumerate(items)
            }
            for fut in as_completed(fut_to_idx):
                idx = fut_to_idx[fut]
                results[idx] = fut.result()
        return [u or "" for u in results]

    def absolutize_url(self, raw_url: str) -> str:
        url = (raw_url or "").strip()
        if not url or url.startswith("http://") or url.startswith("https://") or url.startswith("data:"):
            return url
        if url.startswith("/"):
            return self.base_url + url
        return self.base_url + "/" + url

    # --- Task Submission & Event-Driven SSE / Concurrent Polling ---

    def _poll_pending_tasks_once(
        self,
        pending_nos: List[str],
        latest_by_no: Dict[str, Dict[str, Any]],
    ) -> None:
        if not pending_nos:
            return
        if len(pending_nos) == 1:
            no = pending_nos[0]
            detail = self.request_json("GET", f"/api/open/v1/tasks/{no}", timeout=30.0)
            if isinstance(detail.get("task"), dict):
                latest_by_no[no] = detail["task"]
            return

        workers = min(4, len(pending_nos))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            fut_to_no = {
                pool.submit(self.request_json, "GET", f"/api/open/v1/tasks/{no}", timeout=30.0): no
                for no in pending_nos
            }
            for fut in as_completed(fut_to_no):
                no = fut_to_no[fut]
                detail = fut.result()
                if isinstance(detail.get("task"), dict):
                    latest_by_no[no] = detail["task"]

    def _try_wait_via_sse(
        self,
        task_nos: List[str],
        latest_by_no: Dict[str, Dict[str, Any]],
        deadline: float,
        pbar: _SafeProgressBar,
        progress_callback: Optional[Callable[[int, str], None]],
    ) -> bool:
        """Listen to /api/open/v1/tasks/stream for zero-latency completion notifications.

        Returns True if all tasks reached terminal states and full task details were fetched,
        or False if SSE is unavailable / disconnected (caller falls back to polling).
        """
        # Skip SSE for custom mock sessions that do not implement streaming responses.
        if self._custom_session:
            return False

        watch_set = set(task_nos)
        stop_evt = threading.Event()
        sse_done = threading.Event()
        state_lock = threading.Lock()
        sse_error: List[Exception] = []
        resp_holder: List[Any] = []

        def _reader() -> None:
            url = self.base_url + "/api/open/v1/tasks/stream"
            headers = self._headers({"Accept": "text/event-stream", "Cache-Control": "no-cache"})
            try:
                resp = self._session.get(url, headers=headers, stream=True, timeout=(10.0, 25.0))
                resp_holder.append(resp)
                if not (200 <= resp.status_code < 300):
                    sse_error.append(RuntimeError(f"SSE HTTP {resp.status_code}"))
                    return

                for raw_line in resp.iter_lines(chunk_size=1, decode_unicode=True):
                    if stop_evt.is_set():
                        break
                    if not raw_line or not raw_line.startswith("data:"):
                        continue
                    payload_str = raw_line[5:].strip()
                    if not payload_str or payload_str[0] != "{":
                        continue
                    try:
                        evt = json.loads(payload_str)
                    except Exception:
                        continue
                    if not isinstance(evt, dict):
                        continue
                    t_no = str(evt.get("task_no") or "")
                    if t_no not in watch_set:
                        continue
                    with state_lock:
                        cur = dict(latest_by_no.get(t_no) or {})
                        if "status" in evt and evt["status"]:
                            cur["status"] = evt["status"]
                        if "progress" in evt and evt["progress"] is not None:
                            cur["progress"] = evt["progress"]
                        latest_by_no[t_no] = cur
            except Exception as exc:
                sse_error.append(exc)
            finally:
                sse_done.set()

        reader_thread = threading.Thread(target=_reader, name="nebula-sse-wait", daemon=True)
        reader_thread.start()

        # Perform one immediate poll shortly after connecting so fast/sync completions are not missed.
        last_sync_poll = time.monotonic() - 9.0
        try:
            while True:
                _check_comfy_interrupt()
                now = time.monotonic()

                with state_lock:
                    total_prog = 0
                    all_terminal = True
                    for no in task_nos:
                        t = latest_by_no.get(no) or {}
                        st = str(t.get("status") or "")
                        if st not in ("completed", "failed"):
                            all_terminal = False
                        prog = 100 if st in ("completed", "failed") else int(t.get("progress") or 0)
                        total_prog += max(0, min(100, prog))

                if all_terminal:
                    # Fetch full outputs once for all tasks.
                    self._poll_pending_tasks_once(list(task_nos), latest_by_no)
                    still_pending = [
                        no for no in task_nos
                        if str((latest_by_no.get(no) or {}).get("status") or "") not in ("completed", "failed")
                    ]
                    if not still_pending:
                        pbar.update_absolute(100)
                        if progress_callback:
                            progress_callback(100, "云端生成完成")
                        return True

                avg_prog = max(8, min(98, total_prog // max(1, len(task_nos))))
                pbar.update_absolute(avg_prog)
                if progress_callback:
                    progress_callback(avg_prog, f"云端生成中 ({avg_prog}%)...")

                if now >= deadline:
                    return False

                if sse_done.is_set() and sse_error:
                    return False

                # Periodic safety reconciliation poll every 10s in case an SSE event was dropped.
                if (now - last_sync_poll) >= 10.0:
                    last_sync_poll = now
                    with state_lock:
                        pending = [
                            no for no in task_nos
                            if str((latest_by_no.get(no) or {}).get("status") or "") not in ("completed", "failed")
                        ]
                    if pending:
                        try:
                            temp_map: Dict[str, Dict[str, Any]] = {}
                            self._poll_pending_tasks_once(pending, temp_map)
                            with state_lock:
                                latest_by_no.update(temp_map)
                        except Exception:
                            pass

                time.sleep(0.25)
        finally:
            stop_evt.set()
            for r in resp_holder:
                try:
                    r.close()
                except Exception:
                    pass
            reader_thread.join(timeout=1.0)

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
        use_sse: bool = True,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Submit task(s) asynchronously and wait via SSE (with concurrent polling fallback)."""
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

        already_terminal = all(
            str((latest_by_no.get(no) or {}).get("status") or "") in ("completed", "failed")
            for no in task_nos
        )

        sse_completed = False
        if not already_terminal and use_sse:
            sse_completed = self._try_wait_via_sse(task_nos, latest_by_no, deadline, pbar, progress_callback)

        if not already_terminal and not sse_completed:
            current_interval = max(1.0, float(poll_interval_sec))
            while True:
                _check_comfy_interrupt()

                pending = [
                    no for no in task_nos
                    if str((latest_by_no.get(no) or {}).get("status") or "") not in ("completed", "failed")
                ]
                if pending:
                    self._poll_pending_tasks_once(pending, latest_by_no)

                total_progress = 0
                all_terminal = True
                for no in task_nos:
                    t = latest_by_no.get(no) or {}
                    status = str(t.get("status") or "")
                    if status not in ("completed", "failed"):
                        all_terminal = False
                    prog = 100 if status in ("completed", "failed") else int(t.get("progress") or 0)
                    total_progress += max(0, min(100, prog))

                if all_terminal:
                    pbar.update_absolute(100)
                    if progress_callback:
                        progress_callback(100, "云端生成完成")
                    break

                avg_progress = max(8, min(98, total_progress // max(1, len(task_nos))))
                pbar.update_absolute(avg_progress)
                if progress_callback:
                    progress_callback(avg_progress, f"云端生成中 ({avg_progress}%)...")

                if time.monotonic() >= deadline:
                    raise NebulaAPIError(
                        f"等待任务超时（超过 {int(max_wait)} 秒，任务号：{', '.join(task_nos)}）。"
                        f"云端任务仍在后台运行且不会重复扣费，可稍后在 Nebula 网站历史记录查看或在设置中调大超时时间。",
                        retryable=True,
                    )

                _interruptible_sleep(current_interval)
                # Gentle backoff up to 4s to stay friendly with Open API rate limits.
                current_interval = min(4.0, current_interval + 0.25)
        elif already_terminal:
            pbar.update_absolute(100)
            if progress_callback:
                progress_callback(100, "云端生成完成")

        final_tasks = [latest_by_no[no] for no in task_nos]
        failed = [t for t in final_tasks if str(t.get("status") or "") == "failed"]
        succeeded = [t for t in final_tasks if str(t.get("status") or "") == "completed"]
        if not succeeded and failed:
            err_msg = str(failed[0].get("error_message") or failed[0].get("error_code") or "生成失败")
            raise NebulaAPIError(f"云端生成失败（任务 {failed[0].get('task_no')}）：{err_msg}")

        failed_reasons = [
            str(t.get("error_message") or t.get("error_code") or "生成失败")
            for t in failed
        ]

        meta_summary = {
            "points_balance": submit_resp.get("points_balance"),
            "points_frozen": submit_resp.get("points_frozen"),
            "idempotent_replay": bool(submit_resp.get("idempotent_replay")),
            "storage_warning": submit_resp.get("storage_warning", ""),
            "failed_count": len(failed),
            "succeeded_count": len(succeeded),
            "failed_reasons": failed_reasons,
        }
        return final_tasks, meta_summary

    def download_bytes(self, url: str, *, timeout: float = 120.0, max_retries: int = 2) -> Tuple[bytes, str]:
        """Download a generated output file (image, SVG, GIF) into memory with retries."""
        full_url = self.absolutize_url(url)
        last_err: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            _check_comfy_interrupt()
            try:
                resp = self._session.get(full_url, timeout=timeout)
            except Exception as exc:
                last_err = exc
                if attempt < max_retries:
                    _interruptible_sleep(min(4.0, 1.0 * (attempt + 1)))
                    continue
                raise NebulaAPIError(f"下载生成结果失败 ({full_url})：{exc}", retryable=True) from exc

            if 200 <= resp.status_code < 300:
                content_type = str(resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                return resp.content, content_type

            if resp.status_code in (429, 502, 503, 504) and attempt < max_retries:
                _interruptible_sleep(min(6.0, 1.5 * (attempt + 1)))
                continue
            raise NebulaAPIError(f"下载生成结果失败：HTTP {resp.status_code} ({full_url})", status_code=resp.status_code)

        raise NebulaAPIError(f"下载生成结果失败 ({full_url})：{last_err}", retryable=True)

    def download_to_file(
        self,
        url: str,
        dest_path: Path,
        *,
        timeout: float = 240.0,
        max_retries: int = 2,
    ) -> str:
        """Stream a potentially large output (e.g. MP4/WebM video) directly to disk with retries."""
        full_url = self.absolutize_url(url)
        tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
        last_err: Optional[Exception] = None

        for attempt in range(max_retries + 1):
            _check_comfy_interrupt()
            try:
                if self._custom_session:
                    resp = self._session.get(full_url, timeout=timeout)
                else:
                    resp = self._session.get(full_url, timeout=timeout, stream=True)
            except Exception as exc:
                last_err = exc
                if attempt < max_retries:
                    _interruptible_sleep(min(4.0, 1.0 * (attempt + 1)))
                    continue
                raise NebulaAPIError(f"下载生成结果失败 ({full_url})：{exc}", retryable=True) from exc

            try:
                if not (200 <= resp.status_code < 300):
                    status = resp.status_code
                    if status in (429, 502, 503, 504) and attempt < max_retries:
                        _interruptible_sleep(min(6.0, 1.5 * (attempt + 1)))
                        continue
                    raise NebulaAPIError(f"下载生成结果失败：HTTP {status} ({full_url})", status_code=status)

                content_type = str(resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                with tmp_path.open("wb") as fh:
                    if hasattr(resp, "iter_content") and not self._custom_session:
                        for chunk in resp.iter_content(chunk_size=256 * 1024):
                            _check_comfy_interrupt()
                            if chunk:
                                fh.write(chunk)
                    else:
                        fh.write(resp.content)
                tmp_path.replace(dest_path)
                return content_type
            except NebulaAPIError:
                tmp_path.unlink(missing_ok=True)
                raise
            except Exception as exc:
                tmp_path.unlink(missing_ok=True)
                last_err = exc
                if attempt < max_retries:
                    _interruptible_sleep(min(4.0, 1.0 * (attempt + 1)))
                    continue
                raise NebulaAPIError(f"保存生成结果失败 ({full_url})：{exc}", retryable=True) from exc
            finally:
                if hasattr(resp, "close"):
                    try:
                        resp.close()
                    except Exception:
                        pass

        raise NebulaAPIError(f"下载生成结果失败 ({full_url})：{last_err}", retryable=True)
