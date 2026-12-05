import test from "node:test";
import assert from "node:assert/strict";
import { DEFAULT_SETTINGS, MAX_PARENTS, MAX_ROUNDS, addRound, parentShares, requestBody, restoreState, withParent } from "./breederTools.js";

const image = (id) => ({ id, url: `/library/${id}.png` });

test("a parent is added once and the list is capped", () => {
  let settings = DEFAULT_SETTINGS;
  for (let i = 0; i < MAX_PARENTS + 2; i += 1) settings = withParent(settings, image(`p${i}`));
  assert.equal(settings.parents.length, MAX_PARENTS);
  assert.equal(withParent(settings, image("p0")), settings);
});

test("shares compare only parents that supply the same thing", () => {
  assert.deepEqual(parentShares([{ weight: 1, take: "composition" }, { weight: 1, take: "colors" }]), ["100 %", "100 %"]);
  assert.deepEqual(parentShares([{ weight: 1, take: "all" }, { weight: 0.5, take: "all" }]), ["67 %", "33 %"]);
});

test("the request sends parent ids only and drops genes without effect", () => {
  const body = requestBody({ ...DEFAULT_SETTINGS, parents: [{ ...image("a"), weight: 1, take: "shapes" }], genes: [{ id: "x", strength: 0 }, { id: "y", strength: 1 }] });
  assert.deepEqual(body.parents, [{ image_id: "a", weight: 1, take: "shapes" }]);
  assert.deepEqual(body.genes, [{ id: "y", strength: 1 }]);
});

test("rounds are numbered on, never duplicated, and capped", () => {
  let rounds = [];
  for (let i = 0; i < MAX_ROUNDS + 3; i += 1) rounds = addRound(rounds, { key: `k${i}`, images: [image("a")], settings: DEFAULT_SETTINGS });
  assert.equal(rounds.length, MAX_ROUNDS);
  assert.equal(rounds.at(-1).number, MAX_ROUNDS + 3);
  assert.equal(addRound(rounds, rounds.at(-1)), rounds);
});

test("broken stored state falls back to safe defaults", () => {
  assert.deepEqual(restoreState(null), { settings: DEFAULT_SETTINGS, rounds: [], currentKey: "" });
  const state = restoreState({ settings: { parents: [{ latent: [] }], genes: "x", count: 9 }, rounds: [{ key: "a", images: [] }] });
  assert.deepEqual(state.settings, DEFAULT_SETTINGS);
  assert.equal(state.rounds.length, 0);
});
