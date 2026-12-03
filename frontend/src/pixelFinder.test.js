import { test } from "node:test";
import assert from "node:assert/strict";
import { canUsePixelFinder, collect, newToken, pickerUrl } from "./pixelFinder.js";

test("only a Mac without a touch screen offers PixelFinder", () => {
  assert.equal(canUsePixelFinder({ platform: "MacIntel", maxTouchPoints: 0 }), true);
  assert.equal(canUsePixelFinder({ platform: "MacIntel", maxTouchPoints: 5 }), false); // iPad
  assert.equal(canUsePixelFinder({ platform: "Win32" }), false);
});

test("the app link carries the server and the token", () => {
  const url = new URL(pickerUrl("https://studio.example", "a_b-c"));
  assert.equal(url.searchParams.get("server"), "https://studio.example");
  assert.equal(url.searchParams.get("token"), "a_b-c");
});

test("collect waits for done and returns the files", async (t) => {
  const answers = [{ state: "waiting", files: [] }, { state: "done", files: [{ name: "a.jpg", type: "image/jpeg" }] }];
  t.mock.method(globalThis, "fetch", async (url) =>
    url.includes("/files/") ? new Response("x") : Response.json(answers.shift()));
  const files = await collect("t", new AbortController().signal, { wait: async () => {} });
  assert.deepEqual(files.map((file) => [file.name, file.type]), [["a.jpg", "image/jpeg"]]);
});

test("collect returns null when cancelled", async (t) => {
  t.mock.method(globalThis, "fetch", async () => Response.json({ state: "cancelled", files: [] }));
  assert.equal(await collect("t", new AbortController().signal, { wait: async () => {} }), null);
});

test("tokens are long, url safe and different", () => {
  assert.match(newToken(), /^[A-Za-z0-9_-]{43}$/);
  assert.notEqual(newToken(), newToken());
});
