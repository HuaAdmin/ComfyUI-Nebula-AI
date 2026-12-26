import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const EXTENSION_NAME = "NebulaAI.Studio";
const DEFAULT_BASE_URL = "https://ainebula.cc";

const NEBULA_NODE_CLASSES = new Set([
    "NebulaImageGenerate",
    "NebulaImageEdit",
    "NebulaVideoGenerate",
    "NebulaPromptOptimize",
    "NebulaImagePack",
    "NebulaLayerUnpack",
    "NebulaSaveSVG",
    "NebulaConfig",
    "NebulaAccountStatus",
    "NebulaCostEstimate",
]);

const MODEL_WIDGET_MEDIA = {
    NebulaImageGenerate: "image",
    NebulaImageEdit: "image",
    NebulaVideoGenerate: "video",
    NebulaPromptOptimize: "all_with_auto",
    NebulaCostEstimate: "all",
};

let cachedModels = [];
let hydratedFromBackend = false;
let currentBaseUrl = DEFAULT_BASE_URL;

function notifyUser(summary, detail, severity = "info") {
    try {
        if (app.extensionManager?.toast?.add) {
            app.extensionManager.toast.add({
                severity,
                summary,
                detail,
                life: severity === "error" ? 6000 : 4000,
            });
            return;
        }
    } catch (_) {}
    console.log(`[Nebula AI] ${summary}: ${detail}`);
}

async function fetchJson(path, options = {}) {
    const resp = await api.fetchApi(path, options);
    const data = await resp.json().catch(() => ({}));
    return { ok: resp.ok && data?.ok !== false, status: resp.status, data };
}

async function syncSettingToBackend(payload) {
    if (!hydratedFromBackend) return;
    try {
        await fetchJson("/nebula/config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });
    } catch (err) {
        console.warn("[Nebula AI] 保存配置到后端失败:", err);
    }
}

function getWidget(node, name) {
    return node?.widgets?.find((w) => w.name === name) || null;
}

function applyModelsToNode(node, models) {
    if (!node || !Array.isArray(models) || models.length === 0) return;
    const mode = MODEL_WIDGET_MEDIA[node.comfyClass];
    if (!mode) return;

    const widgetName = node.comfyClass === "NebulaPromptOptimize" ? "target_model" : "model";
    const widget = getWidget(node, widgetName);
    if (!widget || !widget.options) return;

    let filtered = models;
    if (mode === "image") {
        filtered = models.filter((m) => (m.media_type || "").toLowerCase() === "image");
    } else if (mode === "video") {
        filtered = models.filter((m) => (m.media_type || "").toLowerCase() === "video");
    }

    const codes = [];
    if (mode === "all_with_auto") codes.push("auto");
    for (const m of filtered) {
        if (m?.model_code && !codes.includes(m.model_code)) {
            codes.push(m.model_code);
        }
    }
    if (codes.length === 0) return;

    widget.options.values = codes;
    if (!codes.includes(widget.value)) {
        widget.value = codes[0];
    }
    node.setDirtyCanvas?.(true, true);
}

function applyModelsToAllNodes(models) {
    const nodes = app.graph?._nodes || [];
    for (const node of nodes) {
        applyModelsToNode(node, models);
    }
}

async function refreshCloudModels(silent = false) {
    const res = await fetchJson("/nebula/models/refresh", { method: "POST" });
    if (!res.ok) {
        if (!silent) {
            notifyUser("Nebula 模型同步失败", res.data?.error || "请先在设置中配置有效的 API Key", "warn");
        }
        return false;
    }
    cachedModels = res.data?.models || [];
    applyModelsToAllNodes(cachedModels);
    if (!silent) {
        notifyUser("Nebula 云端模型已同步", `已加载 ${cachedModels.length} 个最新可用模型`, "success");
    }
    return true;
}

async function testNebulaConnection() {
    const res = await fetchJson("/nebula/test", { method: "POST" });
    if (!res.ok) {
        notifyUser("Nebula 连接检测失败", res.data?.error || "请检查 API Key 和站点地址", "error");
        return;
    }
    const d = res.data;
    notifyUser(
        "Nebula 连接成功",
        `${d.nickname || "账号"} · 可用积分 ${d.points_balance ?? 0} · 空闲并发 ${d.available_slots ?? 0}/${d.effective_concurrency ?? 1}`,
        "success"
    );
}

async function estimateNodeCost(node) {
    const modelWidget = getWidget(node, "model");
    if (!modelWidget?.value) return;

    const modeWidget = getWidget(node, "task_mode") || getWidget(node, "edit_mode");
    const ratioWidget = getWidget(node, "aspect_ratio");
    const resWidget = getWidget(node, "resolution");
    const countWidget = getWidget(node, "batch_size") || getWidget(node, "count");
    const secWidget = getWidget(node, "seconds");

    const params = {};
    if (modeWidget?.value && modeWidget.value !== "auto") params.task_mode = modeWidget.value;
    if (ratioWidget?.value && ratioWidget.value !== "auto") params.aspect_ratio = ratioWidget.value;
    if (resWidget?.value && resWidget.value !== "auto") params.resolution = resWidget.value;
    if (secWidget?.value) params.seconds = Number(secWidget.value);

    const res = await fetchJson("/nebula/estimate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
            model_code: modelWidget.value,
            count: Number(countWidget?.value || 1),
            params,
        }),
    });
    if (!res.ok) {
        notifyUser("积分试算失败", res.data?.error || "参数校验未通过", "warn");
        return;
    }
    const est = res.data?.estimate || {};
    const statusText = est.can_submit_now ? "余额与并发充足，可直接运行" : est.warning || "当前暂不可提交";
    notifyUser(
        `预计消耗 ${est.total_cost_points ?? 0} 积分`,
        `当前余额 ${est.points_balance ?? 0} 积分 · ${statusText}`,
        est.can_submit_now ? "info" : "warn"
    );
}

function ensureStatusBannerWidget(node) {
    if (node._nebulaStatusEl) return node._nebulaStatusEl;
    const container = document.createElement("div");
    container.style.cssText = [
        "font-size:12px",
        "line-height:1.45",
        "padding:6px 8px",
        "border-radius:6px",
        "background:rgba(15, 23, 42, 0.72)",
        "border:1px solid rgba(56, 189, 248, 0.28)",
        "color:#e2e8f0",
        "white-space:pre-wrap",
        "word-break:break-word",
        "max-height:140px",
        "overflow-y:auto",
        "box-sizing:border-box",
    ].join(";");
    container.textContent = "🌌 就绪 · 右键节点可刷新云端模型或试算积分";

    if (typeof node.addDOMWidget === "function") {
        node.addDOMWidget("nebula_status_box", "nebula_status", container, {
            serialize: false,
            hideOnZoom: false,
        });
        node._nebulaStatusEl = container;
    }
    return container;
}

function ensureVideoPreviewWidget(node, videoMeta) {
    if (!videoMeta || !videoMeta.filename) return;
    if (typeof node.addDOMWidget !== "function") return;

    const params = new URLSearchParams({
        filename: videoMeta.filename,
        subfolder: videoMeta.subfolder || "",
        type: videoMeta.type || "output",
    });
    const src = api.apiURL(`/view?${params.toString()}`);

    if (!node._nebulaVideoEl) {
        const wrapper = document.createElement("div");
        wrapper.style.cssText = "width:100%;padding:4px 0;box-sizing:border-box;";
        const video = document.createElement("video");
        video.controls = true;
        video.loop = true;
        video.muted = true;
        video.autoplay = true;
        video.playsInline = true;
        video.style.cssText = "width:100%;max-height:260px;border-radius:8px;background:#000;display:block;";
        wrapper.appendChild(video);

        node.addDOMWidget("nebula_video_preview", "nebula_video", wrapper, {
            serialize: false,
            hideOnZoom: false,
        });
        node._nebulaVideoEl = video;
    }

    node._nebulaVideoEl.src = src;
    node.setSize?.(node.computeSize());
    node.setDirtyCanvas?.(true, true);
}

app.registerExtension({
    name: EXTENSION_NAME,
    settings: [
        {
            id: "NebulaAI.ApiKey",
            category: ["NebulaAI", "Connection", "ApiKey"],
            name: "Nebula API Key (nb_sk_live_...)",
            tooltip: "在此填写一次即可全局生效，密钥仅保存在本地 config.json 中，分享工作流 JSON 绝不泄露。",
            type: "text",
            defaultValue: "",
            onChange: (newVal) => {
                if (typeof newVal === "string" && !newVal.includes("****")) {
                    syncSettingToBackend({ api_key: newVal.trim() });
                }
            },
        },
        {
            id: "NebulaAI.BaseUrl",
            category: ["NebulaAI", "Connection", "BaseUrl"],
            name: "Nebula 站点地址 (Base URL)",
            tooltip: "默认官方地址为 https://ainebula.cc，自建站点可修改为自己的域名。",
            type: "text",
            defaultValue: DEFAULT_BASE_URL,
            onChange: (newVal) => {
                if (typeof newVal === "string" && newVal.trim()) {
                    currentBaseUrl = newVal.trim().replace(/\/+$/, "");
                    syncSettingToBackend({ base_url: currentBaseUrl });
                }
            },
        },
        {
            id: "NebulaAI.TimeoutSec",
            category: ["NebulaAI", "Advanced", "TimeoutSec"],
            name: "任务等待超时时间 (秒)",
            tooltip: "单次生图/生视频任务最长轮询等待时间（默认 300 秒，长视频推荐 600 秒）。",
            type: "number",
            defaultValue: 300,
            attrs: { min: 30, max: 1200, step: 30 },
            onChange: (newVal) => {
                if (typeof newVal === "number" && !Number.isNaN(newVal)) {
                    syncSettingToBackend({ timeout_sec: newVal });
                }
            },
        },
        {
            id: "NebulaAI.AutoRefreshModels",
            category: ["NebulaAI", "Advanced", "AutoRefreshModels"],
            name: "启动时自动同步云端最新模型",
            tooltip: "开启后每次打开 ComfyUI 会自动拉取 Nebula 后台最新上架的模型列表。",
            type: "boolean",
            defaultValue: true,
            onChange: (newVal) => {
                syncSettingToBackend({ auto_refresh_models: Boolean(newVal) });
            },
        },
    ],

    async setup() {
        // Hydrate settings from local plugin config.json (masked key display for safety).
        try {
            const cfgRes = await fetchJson("/nebula/config");
            if (cfgRes.ok && cfgRes.data?.config) {
                const cfg = cfgRes.data.config;
                currentBaseUrl = cfg.base_url || DEFAULT_BASE_URL;
                const settingMgr = app.extensionManager?.setting;
                if (settingMgr) {
                    if (cfg.base_url) await settingMgr.set("NebulaAI.BaseUrl", cfg.base_url).catch(() => {});
                    if (cfg.masked_api_key && !settingMgr.get("NebulaAI.ApiKey")) {
                        await settingMgr.set("NebulaAI.ApiKey", cfg.masked_api_key).catch(() => {});
                    }
                    if (typeof cfg.timeout_sec === "number") {
                        await settingMgr.set("NebulaAI.TimeoutSec", cfg.timeout_sec).catch(() => {});
                    }
                    if (typeof cfg.auto_refresh_models === "boolean") {
                        await settingMgr.set("NebulaAI.AutoRefreshModels", cfg.auto_refresh_models).catch(() => {});
                    }
                }
            }
        } catch (err) {
            console.warn("[Nebula AI] 读取后端配置失败:", err);
        } finally {
            hydratedFromBackend = true;
        }

        // Load cached/cloud model catalog for dynamic dropdown updates.
        try {
            const autoRefresh = app.extensionManager?.setting?.get("NebulaAI.AutoRefreshModels") ?? true;
            const res = await fetchJson(`/nebula/models?refresh=${autoRefresh ? "1" : "0"}`);
            if (res.ok && Array.isArray(res.data?.models)) {
                cachedModels = res.data.models;
                applyModelsToAllNodes(cachedModels);
            }
        } catch (_) {}

        // Listen for executed UI messages to update node status banners & inline video preview.
        api.addEventListener("executed", (event) => {
            const detail = event?.detail;
            if (!detail?.node || !detail?.output) return;
            const node = app.graph?.getNodeById?.(Number(detail.node)) || app.graph?.getNodeById?.(detail.node);
            if (!node || !NEBULA_NODE_CLASSES.has(node.comfyClass)) return;

            const statusArr = detail.output.nebula_status;
            const textArr = detail.output.nebula_text;
            if (Array.isArray(statusArr) && statusArr.length > 0) {
                const el = ensureStatusBannerWidget(node);
                if (el) {
                    let msg = String(statusArr[0]);
                    if (Array.isArray(textArr) && textArr[0]) {
                        msg += `\n\n${String(textArr[0])}`;
                    }
                    el.textContent = msg;
                }
            }

            const videoArr = detail.output.nebula_video;
            if (Array.isArray(videoArr) && videoArr.length > 0) {
                ensureVideoPreviewWidget(node, videoArr[0]);
            }
        });
    },

    async nodeCreated(node) {
        if (!NEBULA_NODE_CLASSES.has(node?.comfyClass)) return;
        if (cachedModels.length > 0) {
            applyModelsToNode(node, cachedModels);
        }
        if (
            node.comfyClass === "NebulaImageGenerate" ||
            node.comfyClass === "NebulaImageEdit" ||
            node.comfyClass === "NebulaVideoGenerate" ||
            node.comfyClass === "NebulaPromptOptimize" ||
            node.comfyClass === "NebulaAccountStatus" ||
            node.comfyClass === "NebulaCostEstimate"
        ) {
            ensureStatusBannerWidget(node);
        }
    },

    getNodeMenuItems(node) {
        if (!NEBULA_NODE_CLASSES.has(node?.comfyClass)) return [];
        const items = [
            null,
            {
                content: "🔄 刷新 Nebula 云端模型列表",
                callback: async () => {
                    await refreshCloudModels(false);
                },
            },
            {
                content: "🔑 测试 Nebula API 连通性与余额",
                callback: async () => {
                    await testNebulaConnection();
                },
            },
        ];

        if (
            node.comfyClass === "NebulaImageGenerate" ||
            node.comfyClass === "NebulaImageEdit" ||
            node.comfyClass === "NebulaVideoGenerate"
        ) {
            items.push({
                content: "💰 试算当前节点积分消耗（零扣分）",
                callback: async () => {
                    await estimateNodeCost(node);
                },
            });
        }

        items.push({
            content: "🌐 打开 Nebula 开发者中心 (获取 API Key)",
            callback: () => {
                window.open(`${currentBaseUrl}/developer`, "_blank", "noopener,noreferrer");
            },
        });
        return items;
    },
});
