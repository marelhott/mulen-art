import { useEffect, useRef, useState } from "react";
import { AuthError, apiFetch, readJson } from "./api";
import { GALLERY_CACHE_KEY, cacheableItems, readCached, writeCached } from "./galleryCache";
import { reconcileDeleted } from "./studioTools";

// The gallery: the saved library, the generation history (`results`, which also holds in-flight
// placeholders) and the ids the user deleted. It starts from the browser's last snapshot, then
// refreshes from the server.
export function useGallery() {
  const [results, setResults] = useState([]);
  const [libraryItems, setLibraryItems] = useState([]);
  const deletedIds = useRef(new Set());
  const galleryFresh = useRef(false);
  // True until the first snapshot (cached or fresh) or a failure: lets the UI show skeletons instead of "empty".
  const [loading, setLoading] = useState(true);
  // Ids that came from a server history listing: only those may be dropped when a later listing no
  // longer has them. Fresh results of this session are not in any listing yet and must stay.
  const fromHistory = useRef(new Set());
  // How many items the last accepted listing had: a cold server sometimes answers with a partial listing.
  const known = useRef({library: 0, history: 0});

  // Shows a gallery snapshot (cached or fresh): library list, history list and deleted ids.
  function applyGallery(library, history, fresh = false) {
    if (fresh) {
      const live = [...(history?.items || []), ...(library?.items || [])].map((item) => item.id);
      deletedIds.current = reconcileDeleted(deletedIds.current, history?.deleted_ids, live);
    } else for (const id of history?.deleted_ids || []) deletedIds.current.add(id);
    setLoading(false);
    known.current = {library: Math.max(known.current.library, (library?.items || []).length), history: Math.max(known.current.history, (history?.items || []).length)};
    setLibraryItems((library?.items || []).filter((item) => !deletedIds.current.has(item.id)));
    const incoming = history?.items || [];
    const incomingIds = new Set(incoming.map((item) => item.id));
    const gone = fresh ? new Set([...fromHistory.current].filter((id) => !incomingIds.has(id))) : new Set();
    for (const id of incomingIds) fromHistory.current.add(id);
    for (const id of gone) fromHistory.current.delete(id);
    setResults((current) => {
      const kept = current.filter((item) => !item || !gone.has(item.id));
      const ids = new Set(kept.filter(Boolean).map((item) => item.id));
      return [...kept, ...incoming.filter((item) => !ids.has(item.id))].filter((item) => !item || !deletedIds.current.has(item.id));
    });
  }

  async function fetchListings() {
    // Both lists in parallel (they used to run one after the other, doubling the wait).
    const [libraryResponse, historyResponse] = await Promise.all([apiFetch("/api/library"), apiFetch("/api/history")]);
    const library = await readJson(libraryResponse, "Knihovnu se nepodařilo načíst.");
    const history = await readJson(historyResponse, "Historii se nepodařilo načíst.");
    return {library, history};
  }

  // A listing far smaller than what this browser already knows is far more likely a half-woken server than a mass delete.
  const looksPartial = ({library, history}) =>
    (library.items || []).length < known.current.library * 0.7 || (history.items || []).length < known.current.history * 0.7;

  async function loadLibrary() {
    let best = await fetchListings();
    for (const delay of [1500, 4000, 8000]) {
      if (!looksPartial(best)) break;
      await new Promise((resolve) => window.setTimeout(resolve, delay));
      const next = await fetchListings();
      if ((next.library.items || []).length + (next.history.items || []).length >= (best.library.items || []).length + (best.history.items || []).length) best = next;
    }
    const {library, history} = best;
    galleryFresh.current = true;
    applyGallery(library, history, true);
    writeCached(GALLERY_CACHE_KEY, { library: { items: cacheableItems(library.items) }, history: { items: cacheableItems(history.items), deleted_ids: history.deleted_ids || [] }, savedAt: Date.now() });
  }

  // Keep the stored snapshot in step with what the user does (save, delete, new results), debounced.
  useEffect(() => {
    if (!galleryFresh.current) return undefined;
    const timer = window.setTimeout(() => {
      writeCached(GALLERY_CACHE_KEY, {
        library: { items: cacheableItems(libraryItems) },
        history: { items: cacheableItems(results), deleted_ids: [...deletedIds.current] },
        savedAt: Date.now(),
      });
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [libraryItems, results]);

  useEffect(() => {
    // Instant start: show the last known gallery from the browser while the server (possibly cold) answers.
    readCached(GALLERY_CACHE_KEY).then((cached) => {
      if (cached && !galleryFresh.current) applyGallery(cached.library, cached.history);
    });
    // A cold or busy server often answers the first listing with an error: try again a few times before giving up.
    let cancelled = false;
    (async () => {
      for (const delay of [0, 2000, 5000, 10000, 20000]) {
        if (delay) await new Promise((resolve) => window.setTimeout(resolve, delay));
        if (cancelled) return;
        try { await loadLibrary(); return; } catch (error) { if (error instanceof AuthError) break; }
      }
      setLoading(false);
    })();
    return () => { cancelled = true; };
  }, []);

  return { results, setResults, libraryItems, setLibraryItems, deletedIds, loadLibrary, galleryLoading: loading };
}
