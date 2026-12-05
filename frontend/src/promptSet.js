// The "Prompt" tab: a hidden, ordered set of universal prompts (none names what is in the picture) that are run on the
// input images. The texts are not shown in the controls; each result shows the prompt it was made with in the right panel.
// The prompts that survived the first tests: all of them run on every input image. Every text ends with "Output one image."
import { usableModels } from "./nanoTools.js";

const ONE = " Output one image.";
const p = (id, text) => ({id, text: text + ONE});

export const PROMPTS = [
  p("U02", "Erase the most identifying parts of this picture first, then the next most identifying, until it can barely be told what it shows. Paint them out with the colour of their surroundings, never outline them. Do not add anything new."),
  p("U06", "Dissolve this image: detail is washed away from the edges inward until only a few dull patches of colour survive in the middle, with faint traces around them. Nothing is sharpened and nothing is added."),
  p("U12", "Make a rough, wrong, partial version of this image: parts are missing, parts have slid out of place, edges are lost, and nothing is corrected. It should look like a study abandoned after a few minutes, with large areas of untouched ground."),
  p("U07", "Scrape this picture back almost to the bare surface. Leave stains, drips and scraped marks where the strongest masses were. The rest is worn, thin and empty."),
  p("Q1", "Reduce this to a torso of itself. Of the whole picture keep only a few smudged marks of colour and one or two broken lines in the right places, so that it can only barely be told what was once there. The viewer should have to guess. No details, no faces, no rendered texture, most of the canvas left bare. Keep the position and main colours. Do not make it neat, readable or realistic."),
  p("R3", "Wipe the picture out with a wet cloth. What is left are faint stains where the darkest masses stood, one dry smudge of the strongest colour and a few barely visible scratches. The sheet is mostly empty. Nothing is outlined and nothing is drawn anew."),
  p("U01", "Remove most of what is in this image. Keep only what is needed to feel its weight and direction, and let everything else fall away into the ground. Leave large empty areas. Do not redraw, sharpen or tidy anything."),
  p("U04", "Paint over this image with thin pale paint and leave uncovered only the places that carried the most colour and weight. Keep it matte and uneven; do not clean the edges."),
  p("U05", "Redraw this from memory after many years, with most details forgotten. Keep only the colour mood and the rough placement of the main masses. It should feel half-forgotten and unfinished, not neat."),
  p("U11", "Paint this image with a wide loaded brush in five gestures or fewer. Do not follow outlines or fill shapes; the gestures only carry the main direction, weight and colour. Everything else is left unpainted."),
  p("P3", "Treat this as a finished painting that the painter then scraped back and wiped down. Large areas are rubbed to a thin stain and the bare ground, a few passages stay resolved, edges are lost and found again. Nothing is added; everything that remains comes from the original. Keep the composition and colours. Do not beautify or make it realistic."),
  p("P2", "Take away until it is almost too little. Remove detail, secondary shapes, texture and background one layer at a time, and stop one step before the subject stops being recognisable. What remains should feel like something remembered, not something simplified. Keep the composition and the colours; keep it a painting, with visible paint and an uneven surface. Do not beautify or make it realistic."),
  p("P4", "Leave exactly one passage fully resolved, the part that carries the most weight, and let everything else fall back to loose, unfinished indication: a wipe, a patch of colour, a few lines. The contrast between the one resolved place and the rest is the picture. Keep the composition and colours. Do not add anything. Do not beautify or make it realistic."),
  p("P1", "Redraw this as an artist's shorthand. Keep only what is needed to recognise the weight and gesture of the subject and state each part with one decisive mark. Leave out everything else: no texture, no detail, no fixing. Bare ground and unresolved areas are part of the picture. Keep the composition and the main colours. Do not beautify or make it realistic."),
  p("Q2", "Imagine the painter kept going until almost nothing was left: a ghost of the subject, a few dry-brushed patches of its colours and the faint trace of its outline, floating on bare ground. Only the weight and position of the subject survive. Someone seeing it for the first time should not be sure what it was. Keep the composition and palette. Never make it neat, decorative or realistic."),
  p("Q3", "Abstraction by subtraction: erase the subject down to a fragment. Keep roughly ten percent of the picture: two or three colour patches and a trace of line at their original places; the rest is untouched empty ground. No outline tracing the whole figure, no complete shapes. It is recognisable only vaguely, like a memory of it. Do not beautify."),
  p("E1", "A painter is taking this picture apart. Find the single feature that most gives away what is depicted and paint it out completely, into the neighbouring mass or into the ground. Then merge two neighbouring shapes into one, and let the remaining masses slip, lean or sag from their places as if their support had been removed. There must be clearly fewer shapes than before. Keep the weight, the tilt and the relations of colour. Do not redraw, repair, sharpen, outline or complete anything, do not turn the remains into any other object, do not isolate them as a cut-out on white. Matte worn paint, uneven edges."),
];

// `selected` holds the ids of the stored prompts ticked in the left panel (none at first: every tick costs images).
export const DEFAULT_PROMPT_TAB = {models: ["gemini", "gpt"], selected: []};

// Qwen editors get their own short instruction instead of the prompt, so they cannot run this set.
export const forPromptTab = item => !String(item.id || "").startsWith("qwen");

const BY_TEXT = new Map(PROMPTS.map(item => [item.text, item]));

export const EMPTY_MARKS = {ratings: {}, prompts: {}};

// Prompts that may run: the excluded ones never do, the proven ones come first, the rest keep their order.
export function activePrompts(marks) {
  const states = marks?.prompts || {};
  const open = PROMPTS.filter(item => states[item.id] !== "excluded");
  return [...open.filter(item => states[item.id] === "proven"), ...open.filter(item => states[item.id] !== "proven")];
}

// The ticked prompts that may still run (proven ones first, excluded ones never), the same for every model and input.
export const pickPrompts = (marks, selected = []) => activePrompts(marks).filter(item => selected.includes(item.id));

// Old contact-sheet requests (one image holding a grid) are still recognised so their results stay on this tab.
export const GRID_MARKER = "Make ONE single image: a numbered contact sheet of reductions of the attached picture.";

// One full-size request per ticked prompt and usable model (prompt-major, so the first prompts finish first).
export function planPrompt(state, catalogue, marks) {
  const models = usableModels(state.models, catalogue.filter(forPromptTab));
  const base = {generation_type: "vari", nano_distance: "displace", nano_resolution: "2K", num_images: 1};
  return pickPrompts(marks, state.selected).flatMap(item => models.map(model => ({...base, nano_model: model.id, prompt: item.text})));
}

// An example of what each stored prompt did in the tests: a result rated good (the newest), else the newest result.
export function promptExamples(items, ratings) {
  const examples = {};
  for (const item of items) {
    const id = item && promptOf(item)?.id;
    if (!id) continue;
    const rank = (ratings?.[item.id] === "good" ? "1" : "0") + String(item.created_at || "");
    if (!examples[id] || rank > examples[id].rank) examples[id] = {rank, item};
  }
  return Object.fromEntries(Object.entries(examples).map(([id, entry]) => [id, entry.item]));
}

// The tests made on 2 December 2026, before this tab existed, were run through Vari with the same kind of prompts.
// They belong here too; this is decided when listing, nothing stored is changed.
const LEGACY_FROM = "2026-12-02T00:00:00";
const LEGACY_TO = "2026-12-03T00:00:00";

export function isPromptSettings(settings) {
  const text = String(settings?.custom_prompt || "").trim();
  return settings?.generation_type === "vari" && (BY_TEXT.has(text) || text.startsWith(GRID_MARKER));
}

export function isPromptItem(item) {
  const settings = item?.settings;
  if (!settings) return false;
  if (isPromptSettings(settings)) return true;
  const created = String(item.created_at || "");
  return settings.generation_type === "vari" && settings.nano_distance === "displace" && Boolean(String(settings.custom_prompt || "").trim())
    && created >= LEGACY_FROM && created < LEGACY_TO;
}

// What the right panel shows for an image: the id of the stored prompt (if it is one) and the exact text used.
export function promptOf(item) {
  const text = String(item?.settings?.custom_prompt || "").trim();
  if (!text) return null;
  return {id: BY_TEXT.get(text)?.id || "", text};
}

// Per stored prompt: how many rated images came out good / bad, and on how many different photos they were rated.
export function promptScores(items, ratings) {
  const scores = {};
  for (const item of items) {
    const rating = item && ratings?.[item.id];
    const info = item && promptOf(item);
    if (!rating || !info?.id) continue;
    const score = scores[info.id] ||= {good: 0, bad: 0, photos: new Set()};
    score[rating === "good" ? "good" : "bad"] += 1;
    score.photos.add(item.settings?.source_name || item.source_name || item.settings?.source_url || "?");
  }
  return Object.fromEntries(Object.entries(scores).map(([id, score]) => [id, {good: score.good, bad: score.bad, photos: score.photos.size}]));
}

// The stable number of a stored prompt (its place in the set), the same on every contact sheet.
export const promptNumber = id => PROMPTS.findIndex(item => item.id === id) + 1;

// Contact sheets: one per input photo and model, holding that run's results by prompt number (the newest wins).
export function sheetGroups(items) {
  const groups = new Map();
  for (const item of items) {
    const info = item && promptOf(item);
    const number = info?.id ? promptNumber(info.id) : 0;
    if (!number) continue;
    const source = item.settings?.source_name || item.source_name || "?";
    const model = item.settings?.model_name || item.settings?.nano_model || "?";
    const key = `${source}|${model}`;
    const group = groups.get(key) || {key, source, model, cells: new Map(), latest: ""};
    const current = group.cells.get(number);
    if (!current || String(item.created_at || "") > String(current.created_at || "")) group.cells.set(number, item);
    if (String(item.created_at || "") > group.latest) group.latest = String(item.created_at || "");
    groups.set(key, group);
  }
  return [...groups.values()].sort((a, b) => b.latest.localeCompare(a.latest)).map(group => ({...group, cells: [...group.cells].sort((x, y) => x[0] - y[0]).map(([number, item]) => ({number, item}))}));
}
