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

const ALL_IMAGE_MODES = ["auto", "t2i", "i2i", "inpaint", "cutout", "layer_split", "svg", "v2i"];
const ALL_EDIT_MODES = ["i2i", "inpaint", "cutout", "layer_split"];
const ALL_VIDEO_MODES = ["auto", "t2v", "i2v", "flf2v", "multi_ref"];
const ALL_IMAGE_RATIOS = [
    "auto", "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3",
    "5:4", "4:5", "21:9", "1:4", "4:1", "1:8", "8:1",
];
const ALL_VIDEO_RATIOS = ["auto", "16:9", "9:16", "1:1", "4:3", "3:4", "2:3", "3:2", "21:9"];
const ALL_IMAGE_RESOLUTIONS = ["auto", "1K", "2K", "4K", "8K"];
const ALL_VIDEO_RESOLUTIONS = ["auto", "480p", "720p", "768p", "1080p"];
const ALL_VIDEO_SIZE_PRESETS = ["auto", "1920x1080", "1080x1920", "1280x720", "720x1280"];
const ALL_OUTPUT_FORMATS = ["auto", "png", "jpeg", "webp", "svg", "gif"];

let cachedModels = [];
let cachedModelMap = new Map();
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

function setCachedModels(models) {
    cachedModels = Array.isArray(models) ? models : [];
    cachedModelMap = new Map();
    for (const m of cachedModels) {
        if (m?.model_code) {
            cachedModelMap.set(String(m.model_code).toLowerCase(), m);
        }
    }
}

function getModelInfo(modelCode) {
    if (!modelCode) return null;
    return cachedModelMap.get(String(modelCode).trim().toLowerCase()) || null;
}

function setWidgetVisibility(widget, visible) {
    if (!widget) return;
    if (widget._nebulaOrigType === undefined) {
        widget._nebulaOrigType = widget.type;
        widget._nebulaOrigComputeSize = widget.computeSize;
    }
    if (visible) {
        widget.type = widget._nebulaOrigType;
        widget.hidden = false;
        if (widget._nebulaOrigComputeSize) {
            widget.computeSize = widget._nebulaOrigComputeSize;
        } else {
            delete widget.computeSize;
        }
    } else {
        widget.type = "converted-widget";
        widget.hidden = true;
        widget.computeSize = () => [0, -4];
    }
}

function setComboOptions(widget, values, fallbackValue) {
    if (!widget || !widget.options || !Array.isArray(values) || values.length === 0) return;
    widget.options.values = values;
    if (!values.includes(widget.value)) {
        widget.value = values.includes(fallbackValue) ? fallbackValue : values[0];
    }
}

function nearestInt(val, list) {
    if (!Array.isArray(list) || list.length === 0) return val;
    const num = Number(val);
    let best = Number(list[0]);
    let bestDiff = Math.abs(num - best);
    for (const item of list) {
        const n = Number(item);
        const diff = Math.abs(num - n);
        if (diff < bestDiff) {
            best = n;
            bestDiff = diff;
        }
    }
    return best;
}

function syncNodeCapabilityWidgets(node) {
    if (!node || !NEBULA_NODE_CLASSES.has(node.comfyClass)) return;

    const cls = node.comfyClass;
    if (cls === "NebulaImageGenerate" || cls === "NebulaImageEdit") {
        const modelW = getWidget(node, "model");
        const info = getModelInfo(modelW?.value);
        const caps = info?.capabilities && typeof info.capabilities === "object" ? info.capabilities : null;

        const modeW = getWidget(node, cls === "NebulaImageEdit" ? "edit_mode" : "task_mode");
        const ratioW = getWidget(node, "aspect_ratio");
        const resW = getWidget(node, "resolution");
        const customSizeW = getWidget(node, "custom_size");
        const outFmtW = getWidget(node, "output_format");
        const refVidW = getWidget(node, "ref_video_path");
        const invMaskW = getWidget(node, "invert_mask");

        if (caps) {
            // 1. Filter supported task modes
            const capModes = Array.isArray(caps.modes) ? caps.modes.map((m) => String(m).toLowerCase()) : [];
            if (modeW && capModes.length > 0) {
                if (cls === "NebulaImageEdit") {
                    const allowed = ALL_EDIT_MODES.filter((m) => capModes.includes(m));
                    if (allowed.length > 0) setComboOptions(modeW, allowed, "i2i");
                } else {
                    const allowed = ["auto", ...ALL_IMAGE_MODES.slice(1).filter((m) => capModes.includes(m))];
                    setComboOptions(modeW, allowed, "auto");
                }
            }

            // 2. Filter supported aspect ratios
            const capRatios = Array.isArray(caps.aspect_ratios) ? caps.aspect_ratios : [];
            if (ratioW && capRatios.length > 0) {
                const allowed = capRatios.includes("auto") ? [...capRatios] : ["auto", ...capRatios];
                setComboOptions(ratioW, allowed, "auto");
            } else if (ratioW) {
                setComboOptions(ratioW, ALL_IMAGE_RATIOS, "auto");
            }

            // 3. Resolution: hide for fixed-resolution models, otherwise filter to supported tiers
            const fixedRes = String(caps.fixed_resolution || "").trim();
            const capRes = Array.isArray(caps.resolutions) ? caps.resolutions : [];
            if (resW) {
                if (fixedRes) {
                    setWidgetVisibility(resW, false);
                    resW.value = "auto";
                } else if (capRes.length > 0) {
                    setWidgetVisibility(resW, true);
                    const allowed = capRes.includes("auto") ? [...capRes] : ["auto", ...capRes];
                    setComboOptions(resW, allowed, "auto");
                } else {
                    setWidgetVisibility(resW, true);
                    setComboOptions(resW, ALL_IMAGE_RESOLUTIONS, "auto");
                }
            }

            // 4. Custom size only for AllowCustomSize models
            if (customSizeW) {
                const allowCustom = Boolean(caps.allow_custom_size);
                setWidgetVisibility(customSizeW, allowCustom);
                if (!allowCustom) customSizeW.value = "";
            }

            // 5. Output format: only expose svg/gif when model supports them
            if (outFmtW) {
                const fmts = ["auto", "png", "jpeg", "webp"];
                if (caps.support_svg) fmts.push("svg");
                if (caps.support_gif) fmts.push("gif");
                setComboOptions(outFmtW, fmts, "auto");
            }

            // 6. Video reference input only for models with max_ref_videos > 0 (e.g. Nano Banana 3)
            if (refVidW) {
                const allowRefVid = Number(caps.max_ref_videos || 0) > 0;
                setWidgetVisibility(refVidW, allowRefVid);
                if (!allowRefVid) refVidW.value = "";
            }

            // 7. invert_mask only relevant for models supporting masks
            if (invMaskW) {
                setWidgetVisibility(invMaskW, Boolean(caps.support_mask));
            }
        } else {
            if (resW) setWidgetVisibility(resW, true);
            if (customSizeW) setWidgetVisibility(customSizeW, true);
            if (refVidW) setWidgetVisibility(refVidW, true);
            if (invMaskW) setWidgetVisibility(invMaskW, true);
            if (outFmtW) setComboOptions(outFmtW, ALL_OUTPUT_FORMATS, "auto");
        }
    } else if (cls === "NebulaVideoGenerate") {
        const modelW = getWidget(node, "model");
        const info = getModelInfo(modelW?.value);
        const caps = info?.capabilities && typeof info.capabilities === "object" ? info.capabilities : null;
        const modelLower = String(modelW?.value || "").toLowerCase();

        const modeW = getWidget(node, "task_mode");
        const ratioW = getWidget(node, "aspect_ratio");
        const resW = getWidget(node, "resolution");
        const secW = getWidget(node, "seconds");
        const sizePresetW = getWidget(node, "size_preset");
        const enableAudioW = getWidget(node, "enable_audio");
        const refVidW = getWidget(node, "ref_video_path");
        const optPromptW = getWidget(node, "optimize_prompt");
        const promptTierW = getWidget(node, "prompt_tier");
        const extraJsonW = getWidget(node, "extra_json");

        if (caps) {
            // 1. Task modes
            const capModes = Array.isArray(caps.modes) ? caps.modes.map((m) => String(m).toLowerCase()) : [];
            if (modeW && capModes.length > 0) {
                const allowed = ["auto", ...ALL_VIDEO_MODES.slice(1).filter((m) => capModes.includes(m))];
                setComboOptions(modeW, allowed, "auto");
            }

            // 2. Aspect ratio vs size_preset
            const capRatios = Array.isArray(caps.aspect_ratios) ? caps.aspect_ratios : [];
            const capSizePresets = Array.isArray(caps.size_presets) ? caps.size_presets : [];
            if (ratioW) {
                if (capRatios.length > 0) {
                    setWidgetVisibility(ratioW, true);
                    const allowed = capRatios.includes("auto") ? [...capRatios] : ["auto", ...capRatios];
                    setComboOptions(ratioW, allowed, capRatios.includes("16:9") ? "16:9" : allowed[0]);
                } else if (capSizePresets.length > 0) {
                    // Veo models accept 16:9 / 9:16 when size_preset=auto
                    setWidgetVisibility(ratioW, true);
                    setComboOptions(ratioW, ["auto", "16:9", "9:16"], "16:9");
                } else {
                    setWidgetVisibility(ratioW, true);
                    setComboOptions(ratioW, ALL_VIDEO_RATIOS, "16:9");
                }
            }

            if (sizePresetW) {
                if (capSizePresets.length > 0) {
                    setWidgetVisibility(sizePresetW, true);
                    setComboOptions(sizePresetW, ["auto", ...capSizePresets], "auto");
                } else {
                    setWidgetVisibility(sizePresetW, false);
                    sizePresetW.value = "auto";
                }
            }

            // 3. Resolution
            const fixedRes = String(caps.fixed_resolution || "").trim();
            const capRes = Array.isArray(caps.resolutions) ? caps.resolutions : [];
            if (resW) {
                if (fixedRes || (capRes.length === 0 && capSizePresets.length > 0)) {
                    setWidgetVisibility(resW, false);
                    resW.value = "auto";
                } else if (capRes.length > 0) {
                    setWidgetVisibility(resW, true);
                    const allowed = ["auto", ...capRes];
                    setComboOptions(resW, allowed, "auto");
                } else {
                    setWidgetVisibility(resW, true);
                    setComboOptions(resW, ALL_VIDEO_RESOLUTIONS, "auto");
                }
            }

            // 4. Seconds options & clamping
            const secOpts = Array.isArray(caps.seconds_options) ? caps.seconds_options.map(Number).filter((n) => n > 0) : [];
            if (secW) {
                if (secOpts.length > 0) {
                    setWidgetVisibility(secW, true);
                    const minSec = Math.min(...secOpts);
                    const maxSec = Math.max(...secOpts);
                    if (secW.options) {
                        secW.options.min = minSec;
                        secW.options.max = maxSec;
                    }
                    if (!secOpts.includes(Number(secW.value))) {
                        secW.value = Number(caps.default_seconds) || nearestInt(secW.value, secOpts);
                    }
                } else if (modelLower.startsWith("veo")) {
                    // Veo duration is fixed by upstream; hide slider so user isn't misled.
                    setWidgetVisibility(secW, false);
                } else {
                    setWidgetVisibility(secW, true);
                    if (secW.options) {
                        secW.options.min = 3;
                        secW.options.max = 60;
                    }
                }
            }

            // 5. Native audio toggle only for models with audio extra_fields
            const extraFields = Array.isArray(caps.extra_fields) ? caps.extra_fields : [];
            if (enableAudioW) {
                const supportsAudio = extraFields.includes("muse_audio") || extraFields.includes("seedance_audio");
                setWidgetVisibility(enableAudioW, supportsAudio);
            }

            // 6. Reference video path only when max_ref_videos > 0
            if (refVidW) {
                const supportsRefVid = Number(caps.max_ref_videos || 0) > 0;
                setWidgetVisibility(refVidW, supportsRefVid);
                if (!supportsRefVid) refVidW.value = "";
            }

            // 7. extra_json only when model has extra_fields
            if (extraJsonW) {
                setWidgetVisibility(extraJsonW, extraFields.length > 0);
            }
        }

        // prompt_tier is only effective when optimize_prompt is enabled
        if (promptTierW && optPromptW) {
            setWidgetVisibility(promptTierW, Boolean(optPromptW.value));
        }
    } else if (cls === "NebulaPromptOptimize") {
        const studioW = getWidget(node, "studio_type");
        const isVideo = studioW?.value === "video";
        setWidgetVisibility(getWidget(node, "seconds"), isVideo);
        setWidgetVisibility(getWidget(node, "video_prompt_tier"), isVideo);
        setWidgetVisibility(getWidget(node, "enable_audio"), isVideo);
    } else if (cls === "NebulaCostEstimate") {
        const modelW = getWidget(node, "model");
        const info = getModelInfo(modelW?.value);
        const isVideo = (info?.media_type || "").toLowerCase() === "video";
        const secW = getWidget(node, "seconds");
        const countW = getWidget(node, "count");
        if (secW) setWidgetVisibility(secW, isVideo);
        if (countW && isVideo) countW.value = 1;
    }

    if (typeof node.computeSize === "function" && typeof node.setSize === "function") {
        const minSize = node.computeSize();
        node.setSize([Math.max(node.size?.[0] || 0, minSize[0]), minSize[1]]);
    }
    node.setDirtyCanvas?.(true, true);
}

function attachWidgetWatchers(node) {
    if (!node || node._nebulaWatchersAttached) return;
    node._nebulaWatchersAttached = true;

    const watchedNames = new Set(["model", "target_model", "optimize_prompt", "studio_type"]);
    for (const w of node.widgets || []) {
        if (!watchedNames.has(w.name)) continue;
        const origCallback = w.callback;
        w.callback = function (...args) {
            const ret = origCallback ? origCallback.apply(this, args) : undefined;
            syncNodeCapabilityWidgets(node);
            return ret;
        };
    }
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
    syncNodeCapabilityWidgets(node);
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
    setCachedModels(res.data?.models || []);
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
    const customSizeWidget = getWidget(node, "custom_size");
    const sizePresetWidget = getWidget(node, "size_preset");

    const params = {};
    if (modeWidget?.value && modeWidget.value !== "auto") params.task_mode = modeWidget.value;
    if (ratioWidget?.value && ratioWidget.value !== "auto") params.aspect_ratio = ratioWidget.value;
    if (resWidget?.value && resWidget.value !== "auto" && !resWidget.hidden) params.resolution = resWidget.value;
    if (secWidget?.value && !secWidget.hidden) params.seconds = Number(secWidget.value);
    if (customSizeWidget?.value && String(customSizeWidget.value).trim() && !customSizeWidget.hidden) {
        params.custom_size = String(customSizeWidget.value).trim();
    } else if (sizePresetWidget?.value && sizePresetWidget.value !== "auto" && !sizePresetWidget.hidden) {
        params.custom_size = sizePresetWidget.value;
    }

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
        let hasKey = false;
        try {
            const cfgRes = await fetchJson("/nebula/config");
            if (cfgRes.ok && cfgRes.data?.config) {
                const cfg = cfgRes.data.config;
                hasKey = Boolean(cfg.has_api_key);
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

        // Fast-path: load local/builtin catalog immediately without blocking ComfyUI startup,
        // then silently refresh from cloud in the background if configured.
        try {
            const localRes = await fetchJson("/nebula/models?refresh=0");
            if (localRes.ok && Array.isArray(localRes.data?.models)) {
                setCachedModels(localRes.data.models);
                applyModelsToAllNodes(cachedModels);
            }
        } catch (_) {}

        const autoRefresh = app.extensionManager?.setting?.get("NebulaAI.AutoRefreshModels") ?? true;
        if (autoRefresh && hasKey) {
            fetchJson("/nebula/models?refresh=1")
                .then((res) => {
                    if (res.ok && Array.isArray(res.data?.models)) {
                        setCachedModels(res.data.models);
                        applyModelsToAllNodes(cachedModels);
                    }
                })
                .catch(() => {});
        }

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
        attachWidgetWatchers(node);
        if (cachedModels.length > 0) {
            applyModelsToNode(node, cachedModels);
        } else {
            syncNodeCapabilityWidgets(node);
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

    loadedGraphNode(node) {
        if (!NEBULA_NODE_CLASSES.has(node?.comfyClass)) return;
        attachWidgetWatchers(node);
        syncNodeCapabilityWidgets(node);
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
