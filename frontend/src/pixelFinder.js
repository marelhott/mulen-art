import { apiFetch } from "./api.js";

// "Přidat obrázek" on a Mac opens PixelFinder as the picker: the page opens a ticket, PixelFinder uploads
// the chosen photos into it, and the page collects them. The system file dialog stays as a fallback.

export const canUsePixelFinder = (nav = globalThis.navigator) =>
  Boolean(nav) && /^Mac/.test(nav.platform || "") && (nav.maxTouchPoints || 0) < 2;

export const pickerUrl = (origin, token) =>
  `pixelfinder://pick?server=${encodeURIComponent(origin)}&token=${encodeURIComponent(token)}`;

async function ok(response) {
  if (!response.ok) throw new Error("Spojení s PixelFinderem se nepodařilo. Zkus to znovu.");
  return response;
}

export const newToken = () =>
  btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
    .replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");

export async function openTicket(token) {
  await ok(await apiFetch("/api/picker", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
  }));
}

export const dropTicket = (token) => apiFetch(`/api/picker/${token}`, { method: "DELETE" }).catch(() => {});

// Resolves with the picked files, or with null when the choice was cancelled (in the page or in PixelFinder).
export async function collect(token, signal, { interval = 1500, wait = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
  let failures = 0;
  while (!signal.aborted) {
    await wait(interval);
    if (signal.aborted) break;
    let status;
    try {
      const response = await apiFetch(`/api/picker/${token}`, { signal });
      if (response.status === 404) throw Object.assign(new Error("Výběr vypršel. Zkus to znovu."), { final: true });
      status = await (await ok(response)).json();
      failures = 0;
    } catch (error) {
      if (signal.aborted) break;
      if (error.final || ++failures > 5) throw error;
      continue;
    }
    if (status.state === "cancelled") return null;
    if (status.state !== "done") continue;
    return Promise.all(status.files.map(async (file, index) => {
      const blob = await (await ok(await apiFetch(`/api/picker/${token}/files/${index}`, { signal }))).blob();
      return new File([blob], file.name, { type: file.type });
    }));
  }
  return null;
}
