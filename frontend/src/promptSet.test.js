import test from "node:test";
import assert from "node:assert/strict";
import { PROMPTS, activePrompts, isPromptItem, isPromptSettings, pickPrompts, planPrompt, promptExamples, promptNumber, promptOf, promptScores, sheetGroups } from "./promptSet.js";
import { splitByMode, tabForSettings } from "./studioTools.js";

const catalogue = [
  {id: "gemini", available: true, max_inputs: 14, title: "Banana"},
  {id: "gpt", available: true, max_inputs: 16, title: "GPT"},
  {id: "qwen-pro", available: true, max_inputs: 10, title: "Qwen"},
  {id: "nano-pro", available: false, max_inputs: 14, title: "Pro"},
];

test("the set holds the 17 surviving prompts, all different and ending in the one-image line", () => {
  assert.equal(PROMPTS.length, 17);
  assert.equal(new Set(PROMPTS.map(item => item.id)).size, PROMPTS.length);
  assert.equal(new Set(PROMPTS.map(item => item.text)).size, PROMPTS.length);
  assert.ok(PROMPTS.every(item => item.text.endsWith("Output one image.")));
});

test("no prompt names what is on the picture", () => {
  const words = /\b(duck|bird|person|man|woman|chair|armchair|curtain|face|portrait|landscape|dog|cat|animal|tree|flower)\b/i;
  for (const item of PROMPTS) assert.ok(!words.test(item.text), `${item.id}: ${item.text.match(words)}`);
});

test("an image made from a stored prompt is on the Prompt tab, other Vari images stay on Vari", () => {
  const mine = {id: "a", settings: {generation_type: "vari", nano_distance: "displace", custom_prompt: PROMPTS[0].text}, created_at: "2026-12-10T10:00:00+00:00"};
  const other = {id: "b", settings: {generation_type: "vari", nano_distance: "displace", custom_prompt: "my own words"}, created_at: "2026-12-10T10:00:00+00:00"};
  const feeds = splitByMode([mine, other, null], ["prompt"]);
  assert.deepEqual(feeds.prompt.map(item => item?.id), ["a", undefined]);
  assert.deepEqual(feeds.vari.map(item => item.id), ["b"]);
  assert.equal(tabForSettings(mine.settings), "prompt");
  assert.equal(tabForSettings(other.settings), "vari");
});

test("the tests of 2 December 2026 (Vari, Posun, custom prompt) move to the Prompt tab, other days do not", () => {
  const make = (created_at, distance = "displace", custom_prompt = "x") => ({settings: {generation_type: "vari", nano_distance: distance, custom_prompt}, created_at});
  assert.ok(isPromptItem(make("2026-12-02T07:25:00.1+00:00")));
  assert.ok(!isPromptItem(make("2026-12-01T23:59:00+00:00")));
  assert.ok(!isPromptItem(make("2026-12-03T00:00:00+00:00")));
  assert.ok(!isPromptItem(make("2026-12-02T07:25:00+00:00", "far")));
  assert.ok(!isPromptItem(make("2026-12-02T07:25:00+00:00", "displace", "")));
  assert.ok(!isPromptItem({settings: {generation_type: "atelier", custom_prompt: "x"}, created_at: "2026-12-02T07:25:00+00:00"}));
});

test("the right panel gets the stored id and the exact text; settings of other tabs are not a stored prompt", () => {
  const item = {settings: {generation_type: "vari", custom_prompt: PROMPTS[3].text}};
  assert.deepEqual(promptOf(item), {id: PROMPTS[3].id, text: PROMPTS[3].text});
  assert.deepEqual(promptOf({settings: {custom_prompt: "my words"}}), {id: "", text: "my words"});
  assert.equal(promptOf({settings: {}}), null);
  assert.ok(isPromptSettings(item.settings));
  assert.ok(!isPromptSettings({generation_type: "collage", custom_prompt: PROMPTS[0].text}));
});

test("scores count good and bad ratings per stored prompt and the different photos they were rated on", () => {
  const make = (id, text, name) => ({id, settings: {generation_type: "vari", custom_prompt: text, source_name: name}});
  const items = [make("a", PROMPTS[0].text, "kachna"), make("b", PROMPTS[0].text, "postava"), make("c", PROMPTS[0].text, "kachna"), make("d", PROMPTS[1].text, "kachna"), null];
  const scores = promptScores(items, {a: "good", b: "good", c: "bad", x: "good"});
  assert.deepEqual(scores[PROMPTS[0].id], {good: 2, bad: 1, photos: 2});
  assert.equal(scores[PROMPTS[1].id], undefined);
});

test("the plan is one full-size request per ticked prompt and usable model, never Qwen or unavailable models", () => {
  const selected = [PROMPTS[0].id, PROMPTS[4].id, "nope"];
  const plan = planPrompt({models: ["gemini", "gpt", "qwen-pro", "nano-pro"], selected}, catalogue);
  assert.equal(plan.length, 4);
  assert.ok(plan.every(item => item.generation_type === "vari" && item.nano_distance === "displace" && item.nano_resolution === "2K" && item.num_images === 1));
  assert.deepEqual(plan.map(item => item.nano_model), ["gemini", "gpt", "gemini", "gpt"]);
  assert.deepEqual(plan.map(item => item.prompt), [PROMPTS[0].text, PROMPTS[0].text, PROMPTS[4].text, PROMPTS[4].text]);
  assert.equal(planPrompt({models: ["gemini"], selected: []}, catalogue).length, 0);
});

test("excluded prompts never run even when ticked, and proven ones come first", () => {
  const marks = {ratings: {}, prompts: {[PROMPTS[0].id]: "excluded", [PROMPTS[7].id]: "proven"}};
  const active = activePrompts(marks);
  assert.equal(active.length, PROMPTS.length - 1);
  assert.equal(active[0].id, PROMPTS[7].id);
  const ids = [PROMPTS[0].id, PROMPTS[2].id, PROMPTS[7].id];
  assert.deepEqual(pickPrompts(marks, ids).map(item => item.id), [PROMPTS[7].id, PROMPTS[2].id]);
});

test("the example of a prompt is its newest result rated good, else its newest result", () => {
  const make = (id, n, at) => ({id, created_at: at, settings: {generation_type: "vari", custom_prompt: PROMPTS[n].text}});
  const items = [make("a", 0, "2026-12-02T10:00:00"), make("b", 0, "2026-12-02T11:00:00"), make("c", 0, "2026-12-02T09:00:00"), make("d", 1, "2026-12-02T08:00:00"), {id: "e", settings: {custom_prompt: "mine"}}];
  const examples = promptExamples(items, {c: "good"});
  assert.equal(examples[PROMPTS[0].id].id, "c");
  assert.equal(examples[PROMPTS[1].id].id, "d");
  assert.equal(examples[PROMPTS[2].id], undefined);
});

test("contact sheets group by photo and model, number cells by prompt and keep the newest result", () => {
  const make = (id, n, source, model, at) => ({id, created_at: at, settings: {generation_type: "vari", custom_prompt: PROMPTS[n].text, source_name: source, model_name: model}});
  const groups = sheetGroups([
    make("a", 2, "kachna", "Banana", "2026-12-03T10:00:00"), make("b", 0, "kachna", "Banana", "2026-12-03T10:01:00"),
    make("c", 2, "kachna", "Banana", "2026-12-03T10:05:00"), make("d", 0, "kachna", "GPT", "2026-12-03T09:00:00"),
    {id: "e", settings: {generation_type: "vari", custom_prompt: "my own", source_name: "kachna", model_name: "Banana"}}, null]);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].model, "Banana");
  assert.deepEqual(groups[0].cells.map(cell => [cell.number, cell.item.id]), [[1, "b"], [3, "c"]]);
  assert.equal(promptNumber(PROMPTS[2].id), 3);
});
