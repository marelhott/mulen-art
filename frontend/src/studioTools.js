import { TEXT } from "./texts.js";
import { isPromptItem, isPromptSettings } from "./promptSet.js";

// Library/canvas filter: by model and by free text over prompt, subject, source name and seed.
export function filterItems(items, { modelId = "", text = "" } = {}) {
  const needle = text.trim().toLowerCase();
  if (!modelId && !needle) return items;
  return items.filter((item) => {
    if (!item) return false;
    const settings = item.settings || {};
    if (modelId && (item.model_id || settings.model_id) !== modelId) return false;
    if (!needle) return true;
    return [settings.prompt, settings.subject_title, settings.source_name, settings.seed, item.filename]
      .some((field) => field !== undefined && field !== null && String(field).toLowerCase().includes(needle));
  });
}

// Real per-job GPU seconds from finished images; the first image of a job is the cleanest sample.
export function averageWorkerSeconds(items, limit = 30) {
  const samples = items
    .map((item) => item?.settings?.worker_seconds)
    .filter((value) => Number.isFinite(value) && value > 0)
    .slice(0, limit);
  return samples.length ? samples.reduce((sum, value) => sum + value, 0) / samples.length : null;
}

export function etaSeconds({ remainingJobs, parallel = 10, averageSeconds }) {
  if (!averageSeconds || remainingJobs <= 0) return null;
  return Math.ceil(remainingJobs / parallel) * averageSeconds;
}

export function formatEta(seconds) {
  if (seconds < 90) return `${Math.max(5, Math.round(seconds / 5) * 5)} s`;
  return `${Math.round(seconds / 60)} min`;
}

export function etaLabel(args) {
  const seconds = etaSeconds(args);
  return seconds === null ? "" : TEXT.eta(formatEta(seconds));
}

export function usageLabel(usage) {
  if (!usage || usage.spent_usd === null || usage.spent_usd === undefined) return "";
  return usage.budget_usd ? TEXT.budget(usage.spent_usd, usage.budget_usd) : TEXT.spentOnly(usage.spent_usd);
}

// Maps a stored image's generation settings back onto the studio controls ("repeat with these settings").
export function controlsFromSettings(settings = {}) {
  const has = (value) => value !== undefined && value !== null;
  const engine = {};
  const copy = [["mode", "render_mode"], ["conditioningMode", "conditioning_mode"], ["sampler", "sampler"],
    ["schedule", "schedule"], ["prompt", "prompt"], ["negativePrompt", "negative_prompt"], ["maxSide", "max_side"],
    ["detailStrength", "detail_strength"], ["detailSteps", "detail_steps"]];
  for (const [target, source] of copy) if (has(settings[source])) engine[target] = settings[source];
  if (has(settings.seed)) engine.seed = String(settings.seed);
  const controls = { engine };
  if (settings.model_id) controls.modelId = settings.model_id;
  if (settings.lora_id) controls.loraId = settings.lora_id;
  if (has(settings.lora_strength)) controls.loraStrength = settings.lora_strength;
  if (has(settings.denoise)) controls.denoise = settings.denoise;
  const cfg = settings.cfg ?? settings.guidance_scale;
  if (has(cfg)) controls.cfg = cfg;
  if (has(settings.steps)) controls.steps = settings.steps;
  return controls;
}

const ATELIER_MODES = { noise: "Volná studie", subject: "Automatický námět", photo: "Foto → malba", archive: "Archiv → fúze" };

// How an output was made: one of the four Atelier modes, or empty for ordinary img2img results.
export function creationMode(item) {
  const settings = item?.settings || {};
  return settings.generation_type === "atelier" ? ATELIER_MODES[settings.atelier_mode] || "Ateliér" : "";
}

// Delays before re-requesting an image that failed to load (a fresh output may not be visible yet).
export const RETRY_DELAYS_MS = [800, 2000, 5000, 10000, 20000, 30000];

export function retryUrl(src, attempt) {
  if (!src || attempt === 0 || /^(data:|blob:)/.test(src)) return src;
  return `${src}${src.includes("?") ? "&" : "?"}retry=${attempt}`;
}

// ---- Checkpoint mixes -------------------------------------------------------------------------
// A mix is addressed by its id alone ("mix:mulen_mara=60,tuymans_modal_2400=40"), so every place that
// takes a model id (canvas, Atelier modes, presets, comparison) accepts it without special handling.
export const MIX_MIN = 2;
export const MIX_MAX = 4;
const MIX_ID = /^mix:[a-z0-9_]+=\d{1,3}(,[a-z0-9_]+=\d{1,3}){1,3}$/;

export const isMixId = (id) => typeof id === "string" && id.startsWith("mix:");

export function parseMixId(id) {
  if (!MIX_ID.test(id || "")) return null;
  const parts = id.slice(4).split(",").map((part) => {
    const [partId, weight] = part.split("=");
    return { id: partId, weight: Number(weight) };
  });
  const total = parts.reduce((sum, part) => sum + part.weight, 0);
  const distinct = new Set(parts.map((part) => part.id)).size === parts.length;
  return total === 100 && distinct && parts.every((part) => part.weight >= 1) ? parts : null;
}

// Raw slider values -> whole percents that sum to exactly 100 (largest remainder, never below 1).
export function normalizeWeights(raw) {
  const total = raw.reduce((sum, value) => sum + value, 0);
  if (!raw.length || total <= 0) return raw.map(() => 0);
  const exact = raw.map((value) => (value * 100) / total);
  const result = exact.map((value) => Math.max(1, Math.floor(value)));
  let missing = 100 - result.reduce((sum, value) => sum + value, 0);
  const order = exact.map((value, index) => ({ index, rest: value - Math.floor(value) })).sort((a, b) => b.rest - a.rest);
  for (let i = 0; missing > 0; i = (i + 1) % order.length, missing -= 1) result[order[i].index] += 1;
  for (; missing < 0; missing += 1) {
    const biggest = result.indexOf(Math.max(...result));
    result[biggest] -= 1;
  }
  return result;
}

export function buildMixId(parts) {
  const weights = normalizeWeights(parts.map((part) => part.weight));
  return `mix:${parts.map((part, index) => `${part.id}=${weights[index]}`).join(",")}`;
}

// Selector entry for a mix, or null when it refers to a checkpoint this server does not have.
export function mixEntry(id, models) {
  const parts = parseMixId(id);
  if (!parts) return null;
  const named = parts.map((part) => ({ ...part, name: models.find((model) => model.id === part.id && model.kind !== "base")?.name }));
  if (named.some((part) => !part.name)) return null;
  return { id, name: `Fúze: ${named.map((part) => `${part.name} ${part.weight} %`).join(" + ")}`, kind: "mix", parts: named };
}

export function mixName(parts, models) {
  return parts.map((part) => `${models.find((model) => model.id === part.id)?.name || part.id} ${part.weight} %`).join(" + ");
}

export const MIX_STORAGE_KEY = "img2img-mixes-v1";

// Plain checkpoints and fusions are two exclusive ways of choosing models: the picker shows one source
// at a time and generation uses only the ids that belong to the active source.
export const sourceOf = (id) => (isMixId(id) ? "mix" : "single");
export const idsForSource = (ids, source) => ids.filter((id) => sourceOf(id) === source);

// ---- Variants (siblings of one input), ported from Mulen Nano's "Varianty" -----------------------------
// Nano makes siblings of an image with a general prompt and a distance (near .. weird). Here a sibling also
// differs in what SDXL actually exposes: the seed, denoise, CFG, LoRA strength and the weights of a checkpoint
// fusion, all moved within a band set by the distance and a "spread" slider. Fully deterministic per seed.
export const VARIANT_DISTANCES = [
  { id: "near", label: "Blíž", hint: "Skoro stejná kompozice, jen jiný úhel" },
  { id: "middle", label: "Střed", hint: "Jemná výchozí variace, zachovává předlohu" },
  { id: "far", label: "Dál", hint: "Silně jiná póza a kompozice" },
  { id: "weird", label: "Divně", hint: "Podivný, snový posun, stále stejná ruka" },
];
const VARIANT_DENOISE_FACTOR = { near: 0.4, middle: 0.65, far: 1.35, weird: 1.65 };
const VARIANT_SUFFIX = {
  near: "same pose, slightly different camera angle",
  middle: "",
  far: "different pose and composition",
  weird: "surreal, dreamlike, uncanny, distorted space",
};
const VARIANT_DIRECTIVES = {
  near: ["camera a few degrees to the left", "slightly tighter crop", "head tilted slightly", "camera a little to the right and higher", "relaxed pose"],
  middle: ["seen from the left side at eye level", "closer view from a slightly lower angle", "turned toward the camera", "wider view from the right side", "higher viewpoint looking slightly down"],
  far: ["low angle from the side, different poses", "seen from behind and above", "wide shot from far away", "tight close-up, different pose", "viewpoint rotated about 90 degrees"],
  weird: ["distorted proportions, dreamlike scale", "stretched perspective, one impossible detail", "floating figures leaning at impossible angles", "a faint ghost-like double in the background", "a vast unreal room"],
};
export const DEFAULT_VARIANTS = { enabled: false, distance: "middle", prompt: "", negative: "", spread: 0.5 };
export const VARIANTS_STORAGE_KEY = "img2img-variants-v1";

function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
const clampTo = (value, min, max) => Math.min(max, Math.max(min, value));

export function planVariants({ count, distance, spread = 0.5, prompt = "", negativePrompt = "", base, seed }) {
  const band = VARIANT_DISTANCES.some((item) => item.id === distance) ? distance : "middle";
  const wobble = clampTo(spread, 0, 1);
  const rng = mulberry32(seed);
  const signed = () => rng() * 2 - 1;
  const mix = parseMixId(base.modelId);
  const plan = [];
  for (let index = 0; index < count; index += 1) {
    const [rDenoise, rCfg, rLora] = [signed(), signed(), signed()];
    const rWeights = mix ? mix.map(() => signed()) : [];
    // Cover the settings band instead of allowing random samples to cluster or round alike.
    // Even zero extra spread retains a small sweep when several siblings are requested.
    const sweep = count > 1 ? (index / (count - 1)) * 2 - 1 : rDenoise;
    const settingSpread = count > 1 ? Math.max(0.25, wobble) : wobble;
    const modelId = mix
      ? buildMixId(mix.map((part, i) => ({ id: part.id, weight: Math.max(0.01, part.weight * Math.exp(wobble * 1.2 * rWeights[i])) })))
      : base.modelId;
    const directive = VARIANT_DIRECTIVES[band][index % VARIANT_DIRECTIVES[band].length];
    plan.push({
      index,
      modelId,
      seed: (seed + index) % 4294967296,
      denoise: Number(clampTo(base.denoise * VARIANT_DENOISE_FACTOR[band] * (1 + settingSpread * 0.25 * sweep), 0.05, 0.95).toFixed(2)),
      cfg: Number(clampTo(base.cfg * (1 + settingSpread * 0.2 * (count > 1 ? -sweep : rCfg)), 0.5, 20).toFixed(1)),
      loraStrength: Number(clampTo(base.loraStrength * (1 + wobble * 0.25 * rLora), 0, 2).toFixed(2)),
      prompt: [prompt.trim(), VARIANT_SUFFIX[band], directive].filter(Boolean).join(", "),
      negativePrompt: negativePrompt.trim(),
      directive,
    });
  }
  return plan;
}

export function describeVariant(variant, models) {
  const parts = [`denoise ${variant.denoise.toFixed(2)}`, `CFG ${variant.cfg.toFixed(1)}`];
  const mix = parseMixId(variant.modelId);
  if (mix) parts.push(`váhy ${mix.map((part) => part.weight).join(" / ")}`);
  const name = mix ? mix.map((part) => models.find((model) => model.id === part.id)?.name || part.id).join(" + ") : "";
  return { text: parts.join(" · "), name };
}

export const EXPIRED_NOTICE = "Starší úlohy už vypršely a byly vynechány. Uložené obrázky zůstávají v knihovně.";

// Jobs whose cloud record is gone must not be restored again on the next load (that replayed the same
// "expired" errors and empty cards forever); the images themselves stay in the library.
export function keepUnexpired(jobs, records) {
  return jobs.filter((_, index) => !records[index]?.expired);
}

// The set of ids this browser treats as deleted only ever grew, and it is stored in the gallery snapshot, so an
// image restored on the server stayed hidden here for good. A fresh server listing is authoritative: an id the
// server lists as live is no longer deleted, and the server's own deleted list is added.
export function reconcileDeleted(current, serverDeleted, liveIds) {
  const next = new Set(current);
  const server = new Set(serverDeleted || []);
  for (const id of liveIds) if (!server.has(id)) next.delete(id);
  for (const id of server) next.add(id);
  return next;
}


// ---- "Zopakovat" -------------------------------------------------------------------------------
// The tab an output was made on.
export const tabForSettings = (settings) =>
  isPromptSettings(settings) ? "prompt" : ["atelier", "reimagine", "vari", "collage"].includes(settings?.generation_type) ? settings.generation_type : "results";

// The stored input images of an output, in the order they were used (a fused collage has several).
export const sourceUrls = (item) => {
  const first = item?.settings?.source_url || item?.source_url;
  return first ? [first, ...(item.settings?.extra_source_urls || [])] : [];
};

// The server derives each study's seed as base + index + offset(model) (plan_atelier), so repeating one study
// means typing the base seed: the stored seed minus that offset.
export async function atelierBaseSeed(seed, modelId) {
  const digest = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(modelId));
  const offset = new DataView(digest).getUint32(0);
  return (((Number(seed) - offset) % 4294967296) + 4294967296) % 4294967296;
}

// Back from a stored Ateliér study to the Ateliér controls: one study of one checkpoint.
export function atelierFromSettings(settings, current) {
  const next = {...current, mode: settings.atelier_mode || current.mode, count: 1,
    glitch: settings.glitch || "", glitchUntil: settings.glitch_until ?? current.glitchUntil};
  const take = (key, value) => { if (value !== undefined && value !== null) next[key] = value; };
  if (settings.model_id) {
    next.modelIds = [settings.model_id];
    next.source = sourceOf(settings.model_id);
  }
  take("theme", settings.atelier_theme);
  take("framing", settings.atelier_framing);
  take("steps", settings.steps);
  take("cfg", settings.requested_cfg ?? settings.cfg);  // the stored cfg may be the boosted colour-phase value
  take("sampler", settings.sampler);
  take("schedule", settings.schedule);
  take("scale", settings.scale);
  take("denoise", settings.denoise);
  take("restormerMode", settings.restormer_mode);
  if (settings.upscaler) {
    next.useRealEsrgan = settings.upscaler.startsWith("realesrgan");
    next.useRealsrgan = settings.upscaler.startsWith("swinir");
  }
  if (next.mode === "noise" || next.mode === "subject") {
    take("colorLevel", settings.color_level);  // the other modes always store 0
    if (settings.generation_width && settings.generation_height)
      Object.assign(next, {ratio: "fixed", width: settings.generation_width, height: settings.generation_height});
  }
  if (next.mode === "archive") take("archive", settings.atelier_archive);
  if (next.mode === "photo" && settings.photo_source) {
    next.photoSource = settings.photo_source;
    take("photoCollection", settings.photo_collection);
    next.photoId = settings.photo_id || "";
  }
  return next;
}

// The library's model filter: the checkpoints, plus every other model that actually made one of the items
// (Vari, Koláž and unCLIP outputs are not in the checkpoint list).
export function modelOptions(items, models) {
  const options = new Map(models.map((model) => [model.id, model.name]));
  for (const item of items) {
    const id = item?.model_id || item?.settings?.model_id;
    if (id && !options.has(id)) options.set(id, item.settings?.model_name || id);
  }
  return [...options].map(([id, name]) => ({ id, name }));
}

export const FEEDS = ["prompt", "atelier", "reimagine", "vari", "collage", "breeder", "results"];

// Splits the canvas results into one feed per tab. A null is a pending (or unfinished) slot; `pendingModes` names
// the tab of each null, in order.
export function splitByMode(results, pendingModes = []) {
  const feeds = Object.fromEntries(FEEDS.map((name) => [name, []]));
  let pending = 0;
  for (const item of results) {
    // A Vari image made from the stored prompt set (or the first tests) lives on the Prompt tab.
    const type = item ? (isPromptItem(item) ? "prompt" : item.settings?.generation_type) : pendingModes[pending++];
    feeds[FEEDS.includes(type) ? type : "results"].push(item);
  }
  return feeds;
}
