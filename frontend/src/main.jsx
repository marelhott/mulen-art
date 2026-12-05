import React from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import "./light.css";
import App from "./App.jsx";

// Set the theme before the first paint, so the dark layout never flashes under the light one (the default).
try {
  const initialTheme = window.localStorage.getItem("mulen-theme") || "light";
  document.documentElement.dataset.theme = initialTheme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", initialTheme === "dark" ? "#0b0c0a" : "#fcfcfc");
} catch {
  document.documentElement.dataset.theme = "light";
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);


// Media cache (thumbnails and images are immutable): see public/sw.js.
if ("serviceWorker" in navigator && import.meta.env.PROD) {
  const register = () => navigator.serviceWorker.register("/sw.js").catch(() => {});
  if (document.readyState === "complete") register();
  else window.addEventListener("load", register);
}

// An installed home-screen app is suspended rather than closed, so it keeps running the code it started with.
// When it comes back to the foreground, compare the running bundle with the published one and reload if they differ
// (never while a generation is being followed: those jobs would otherwise be re-attached from storage mid-run).
if (import.meta.env.PROD) {
  const running = [...document.scripts].map((script) => script.src).find((src) => /\/assets\/index-[\w-]+\.js/.test(src));
  let checking = false;
  document.addEventListener("visibilitychange", async () => {
    if (document.visibilityState !== "visible" || !running || checking) return;
    checking = true;
    try {
      const html = await (await fetch("/", { cache: "no-store", headers: { accept: "text/html" } })).text();
      const published = html.match(/\/assets\/index-[\w-]+\.js/)?.[0];
      let busy = false;
      try {
        busy = JSON.parse(window.localStorage.getItem("img2img-active-jobs") || "[]").length > 0;
        const pending = JSON.parse(window.sessionStorage.getItem("mulen-breeder-pending") || "null");
        if (pending?.jobId && pending.deadline > Date.now()) {
          const response = await fetch(`/api/jobs/${encodeURIComponent(pending.jobId)}`, {cache: "no-store"});
          if (response.status === 404) window.sessionStorage.removeItem("mulen-breeder-pending");
          else if (response.ok && ["completed", "failed", "cancelled"].includes((await response.json()).status)) {
            // Let the always-mounted Breeder consume the result before reloading.
            busy = true;
            if (published && !running.endsWith(published)) setTimeout(() => {
              try { if (!window.sessionStorage.getItem("mulen-breeder-pending") && !JSON.parse(window.localStorage.getItem("img2img-active-jobs") || "[]").length) window.location.reload(); } catch { /* storage unavailable */ }
            }, 5000);
          } else busy = true;
        } else if (pending) window.sessionStorage.removeItem("mulen-breeder-pending");
      } catch { busy = true; }
      if (published && !running.endsWith(published) && !busy) window.location.reload();
    } catch { /* offline or signed out: keep running */ } finally { checking = false; }
  });
}
