import test from "node:test";
import assert from "node:assert/strict";
import {IMAGENET_NAMES} from "./breederClasses.js";
import {BREEDER_GROUPS, BREEDER_MAX_CLASSES, DEFAULT_BREEDER, breederFromSettings, breederTotal, className, planBreeder, searchClasses, toggleClass} from "./breederTools.js";
import {FEEDS, splitByMode, tabForSettings} from "./studioTools.js";

test("all 1000 categories, and the quick picks point at the right ones", () => {
  assert.equal(IMAGENET_NAMES.length, 1000);
  const expected = {980: "volcano", 972: "cliff", 970: "alp", 975: "lakeside", 497: "church", 483: "castle", 663: "monastery", 832: "stupa", 682: "obelisk", 649: "megalith", 500: "cliff dwelling", 913: "wreck", 947: "mushroom", 903: "wig", 107: "jellyfish", 911: "wool", 616: "knot", 885: "velvet"};
  for (const [index, name] of Object.entries(expected)) assert.equal(IMAGENET_NAMES[index], name);
  const picks = BREEDER_GROUPS.flatMap(group => group.items.map(item => item[0]));
  assert.equal(new Set(picks).size, picks.length);
});

test("one request per category with a shared seed; free mode has no category", () => {
  const b = {...DEFAULT_BREEDER, classes: [980, 497], count: 3};
  assert.deepEqual(planBreeder(b, 7).map(r => [r.breeder_class, r.num_images, r.seed]), [[980, 3, 7], [497, 3, 7]]);
  assert.equal(breederTotal(b, 2), 12);
  assert.deepEqual(planBreeder({...b, mode: "free", count: 99}, 1).map(r => [r.breeder_class, r.num_images]), [[-1, 8]]);
  assert.equal(breederTotal({...b, classes: []}, 2), 0);
});

test("the number of categories is limited and a second click removes one", () => {
  const full = Array.from({length: BREEDER_MAX_CLASSES}, (_, i) => i);
  assert.equal(toggleClass(full, 999), full);
  assert.deepEqual(toggleClass([1, 2], 1), [2]);
});

test("search finds English names and Czech quick picks without accents", () => {
  assert.ok(searchClasses("volcan").includes(980));
  assert.ok(searchClasses("stupa").includes(832));
  assert.ok(searchClasses("plastev").includes(599));
  assert.deepEqual(searchClasses("a"), []);
  assert.equal(className(980), "Sopka");
  assert.equal(className(437), "beacon");
});

test("Breeder outputs have their own tab and can be repeated", () => {
  assert.equal(tabForSettings({generation_type: "breeder"}), "breeder");
  assert.ok(FEEDS.includes("breeder"));
  assert.equal(splitByMode([{settings: {generation_type: "breeder"}}, null], ["breeder"]).breeder.length, 2);
  const repeated = breederFromSettings({breeder_class: 497, breeder_chaos: 0.4, seed: 5}, DEFAULT_BREEDER);
  assert.deepEqual([repeated.mode, repeated.classes, repeated.chaos, repeated.seed, repeated.count], ["class", [497], 0.4, "5", 1]);
  assert.equal(breederFromSettings({breeder_class: -1}, DEFAULT_BREEDER).mode, "free");
});
