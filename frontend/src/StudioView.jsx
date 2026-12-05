import { apiFetch } from "./api";
import { NanoDotLogo } from "./components/AppLauncher";
import { ATLAS_MAX_ROW_HEIGHT, ATLAS_MIN_ROW_HEIGHT, adjustedGridZoom, packJustifiedRows } from "./atlasGrid";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDownToLine,
  ArrowRight,
  Check,
  ChevronRight,
  Grid2X2,
  LogOut,
  Images,
  Layers3,
  Combine,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Columns2,
  Plus,
  Search,
  Shuffle,
  Sparkles,
  Sun,
  Trash2,
  Upload,
  X,
  Dna,
  ScrollText,
} from "lucide-react";
import { API_URL, signOut } from "./api";
import { canUsePixelFinder, collect, dropTicket, newToken, openTicket, pickerUrl } from "./pixelFinder";
import { safeStorage, urlFor } from "./shared";
import { buildImageUrl } from "./api";
import { filterItems, idsForSource, sourceUrls, tabForSettings, modelOptions, splitByMode } from "./studioTools";
import { TEXT } from "./texts";
import { Compare } from "./components/Compare";
import { CheckpointPicker } from "./components/CheckpointPicker";
import { VariantsPanel } from "./components/VariantsPanel";
import { Breeder } from "./components/Breeder";
import { AtelierControls } from "./components/Atelier";
import { ReimagineControls } from "./components/Reimagine";
import { ModelPicker, VariControls, CollageControls } from "./components/Nano";
import { PromptControls, PromptPeek } from "./components/PromptTab";
import { forPromptTab, promptExamples, promptOf, promptScores, sheetGroups } from "./promptSet";
import { ContactSheet } from "./components/ContactSheet";
import { ContextMenu } from "./components/ContextMenu";
import { LibraryDialog } from "./components/LibraryDialog";
import { SettingsPanel } from "./components/SettingsPanel";
import { ImageCard } from "./components/ImageCard";
import { ImageViewer } from "./components/ImageViewer";
import { IconButton, Label, Range, Select } from "./components/controls";

export default function StudioView(p) {
  const [theme, setTheme] = useState(
    () => safeStorage.get("mulen-theme") || "light",
  );
  // On phones the settings panel overlays the canvas, so it starts closed there.
  const [rightOpen, setRightOpen] = useState(() => window.innerWidth >= 900);
  const [progressReset, setProgressReset] = useState(false);
  const [railWide, setRailWide] = useState(false);
  useEffect(() => {
    if (p.isGenerating || p.job.status !== "completed") {setProgressReset(false); return;}
    const timer = setTimeout(() => setProgressReset(true), 2500);
    return () => clearTimeout(timer);
  }, [p.isGenerating, p.job.status, p.job.id]);
  const progressState = progressReset ? {...p, job: {...p.job, status:"idle", progress:0, queue_counts:{}, active_steps:[]}, progressValue:0, readyCount:0, outputCount:0, plannedOutputs:0, submittedOutputs:0} : p;

  const [libraryOpen, setLibraryOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);
  const [filterModel, setFilterModel] = useState("");
  const [filterText, setFilterText] = useState("");
  const [tab, setTab] = useState("vari");
  const [breederStatus, setBreederStatus] = useState("");
  const isAtelier = tab === "atelier";
  const isBreeder = tab === "breeder";
  const isCanvas = tab === "results";
  // Start the GPU worker of the chosen checkpoints while the settings are still being chosen (first job skips the cold start).
  const warmIds = isAtelier ? (p.atelier?.modelIds || []).filter(id => !id.startsWith("mix:")).join(",") : "";
  useEffect(() => {
    if (!warmIds) return undefined;
    let pings = 0;
    const ping = () => { if (document.hidden || pings++ >= 3) return; apiFetch("/api/warm", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({model_ids: warmIds.split(",")})}).catch(() => {}); };
    ping();
    const timer = setInterval(ping, 55000);  // a few keep-alives only (about 3 minutes): an idle open tab must not hold a GPU all day
    return () => clearInterval(timer);
  }, [warmIds]);
  const isReimagine = tab === "reimagine";
  const isVari = tab === "vari";
  const isPrompt = tab === "prompt";
  const [peekId, setPeekId] = useState("");
  const [sheetView, setSheetView] = useState(false);
  const isCollage = tab === "collage";
  const updateAtelier = patch => p.setAtelier(current => ({...current, ...patch}));
  const [thumbSize, setThumbSize] = useState(
    () => Number(safeStorage.get("img2img-thumb-size")) || 0,
  );
  const [selection, setSelection] = useState(new Set());
  const [selecting, setSelecting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportProgress, setExportProgress] = useState("");
  const [dragging, setDragging] = useState(false);
  const [context, setContext] = useState(null);
  const deletingIds = useRef(new Set());
  async function removeImage(item) {
    if (deletingIds.current.has(item.id)) return;
    deletingIds.current.add(item.id);
    setContext(null);
    try {
      await p.deleteLibraryItem(item.id);
      setSelection(
        (current) => new Set([...current].filter((id) => id !== item.id)),
      );
    } catch (error) {
      p.setError(error.message);
    } finally {
      deletingIds.current.delete(item.id);
    }
  }
  async function removeSelectedImages() {
    const targets = (tab === "library" ? p.libraryItems : p.results.filter(Boolean)).filter((item) => selection.has(item.id));
    setSelection(new Set());
    const outcomes = await Promise.allSettled(targets.map((item) => p.deleteLibraryItem(item.id)));
    const errors = outcomes.flatMap((result, index) => result.status === "rejected" ? [`${targets[index].filename}: ${result.reason.message}`] : []);
    if (errors.length) p.setError(errors.join(" · "));
  }

  async function moveLibraryItem(sourceId, targetId) {
    if (sourceId === targetId) return;
    const ordered = [...p.libraryItems];
    const from = ordered.findIndex((item) => item.id === sourceId);
    const to = ordered.findIndex((item) => item.id === targetId);
    if (from < 0 || to < 0) return;
    ordered.splice(to, 0, ordered.splice(from, 1)[0]);
    try {
      await p.reorderLibraryItems(ordered.map((item) => item.id));
    } catch (error) {
      p.setError(error.message);
    }
  }
  // Every result is listed (images load lazily); the old cap of 80 hid most of a large feed.
  const [visible, setVisible] = useState(Infinity);
  const inputRef = useRef(null),
    moreRef = useRef(null);
  const closeLibrary = useCallback(() => setLibraryOpen(false), []);
  // One feed per tab; the library holds them all. A pending placeholder (null) belongs to the tab of its own job.
  const { prompt: promptItems, atelier: atelierItems, reimagine: unclipItems, vari: variItems, collage: collageItems, results: canvasItems } = splitByMode(p.results, p.pendingModes);
  const unfiltered = tab === "library" ? p.libraryItems : isAtelier ? atelierItems : isReimagine ? unclipItems : isVari ? variItems : isPrompt ? promptItems : isCollage ? collageItems : canvasItems;
  // Plátno has no filter bar, so a filter set elsewhere must not silently hide its images.
  const items = filterItems(unfiltered, isCanvas ? { modelId: "", text: "" } : { modelId: filterModel, text: filterText });
  const filtering = !isCanvas && Boolean(filterModel || filterText.trim());
  const modelNameFor = (item) => p.models.find((model) => model.id === (item?.model_id || item?.settings?.model_id))?.name || item?.settings?.model_name;
  const filterOptions = modelOptions(unfiltered, p.models);
  const count = items.length;
  const workspaceRef = useRef(null);
  const [workspaceWidth, setWorkspaceWidth] = useState(600);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) =>
      setWorkspaceWidth(entry.contentRect.width),
    );
    observer.observe(workspaceRef.current);
    return () => observer.disconnect();
  }, []);
  const columns =
    count <= 1
      ? 1
      : count <= 4
        ? 2
        : count <= 9
          ? 3
          : count <= 16
            ? 4
            : count <= 25
              ? 5
              : 6;
  const automatic = Math.max(
    100,
    Math.min(440, Math.floor((workspaceWidth - 20 * (columns - 1)) / columns)),
  );
  const size = thumbSize || automatic;
  const isLight = theme === "light";
  const visibleItems = useMemo(
    () => items.slice(0, Math.min(visible, count)),
    [items, visible, count],
  );
  const atlasRowHeight = Math.min(ATLAS_MAX_ROW_HEIGHT, Math.max(ATLAS_MIN_ROW_HEIGHT, size));
  const atlasRows = useMemo(
    () => (isLight && count ? packJustifiedRows(visibleItems, Math.max(200, workspaceWidth - 36), atlasRowHeight, 12) : []),
    [isLight, count, visibleItems, workspaceWidth, atlasRowHeight],
  );

  // Continuous Cmd/Ctrl + wheel thumbnail zoom in light (Atlas) mode (rAF-coalesced for 60–120fps)
  useEffect(() => {
    if (!isLight) return undefined;
    const node = workspaceRef.current;
    if (!node) return undefined;
    let pendingDelta = 0;
    let rafId = 0;
    const onWheel = (event) => {
      if (!(event.metaKey || event.ctrlKey)) return;
      event.preventDefault();
      if (!event.deltaY) return;
      pendingDelta += -event.deltaY;
      if (rafId) return;
      rafId = window.requestAnimationFrame(() => {
        rafId = 0;
        const delta = pendingDelta;
        pendingDelta = 0;
        setThumbSize((current) => adjustedGridZoom(current || atlasRowHeight, delta));
      });
    };
    node.addEventListener("wheel", onWheel, { passive: false });
    return () => {
      node.removeEventListener("wheel", onWheel);
      if (rafId) window.cancelAnimationFrame(rafId);
    };
  }, [isLight, atlasRowHeight]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    safeStorage.set("mulen-theme", theme);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "dark" ? "#0b0c0a" : "#fcfcfc");
  }, [theme]);
  useEffect(() => {
    safeStorage.set("img2img-thumb-size", String(thumbSize));
  }, [thumbSize]);
  useEffect(() => {
    setVisible(Infinity);
    setSelection(new Set());
    setSelecting(false);
  }, [tab]);
  useEffect(() => {
    if (!moreRef.current) return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) setVisible((n) => n + 80);
      },
      { rootMargin: "400px" },
    );
    observer.observe(moreRef.current);
    return () => observer.disconnect();
  }, [visible, count]);

  // Prompt tab: a click marks a card (the left panel then shows its prompt and rating); a double click opens it.
  const cardOf = (event) => event.target.closest?.("[data-item-id]");
  const markCard = (event) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || selecting) return;
    const card = cardOf(event);
    if (!card || !event.target.closest(".card-image")) return;
    event.stopPropagation();
    setPeekId(card.dataset.itemId);
  };
  const markCardByKey = (event) => {
    if (event.key !== " " || event.target !== event.target.closest(".card-image")) return;
    event.preventDefault();
    event.stopPropagation();
    setPeekId(cardOf(event)?.dataset.itemId);
  };
  const openCard = (event) => {
    const id = event.target.closest?.(".card-image") && cardOf(event)?.dataset.itemId;
    const index = items.findIndex(item => item?.id === id);
    if (index >= 0) open(items[index], index);
  };
  const peekItem = promptItems.find(item => item?.id === peekId) || null;
  const peekInfo = peekItem && promptOf(peekItem);
  const peekNode = <PromptPeek item={peekItem} modelName={peekItem ? modelNameFor(peekItem) : ""} marks={p.promptMarks}
    score={peekInfo?.id ? promptScores(promptItems, p.promptMarks?.ratings)[peekInfo.id] : null}
    onRate={async (id, value) => {
      await p.changePromptMark({rating: {id, value}});
      if (value !== "good") return;
      await p.promoteToLibraryStart(id);
      const promptId = promptOf(peekItem)?.id;
      if (promptId && !p.promptMarks?.prompts?.[promptId]) await p.changePromptMark({prompt: {id: promptId, value: "proven"}});
    }} onState={(id, value) => { p.changePromptMark({prompt: {id, value}}); if (value === "excluded" && peekItem) removeImage(peekItem); }} onDelete={removeImage} />;
  const open = (item, index) =>
    tab === "library"
      ? p.openLibraryImage(item)
      : p.openResultImage(item, index);
  const toggleSelection = (id) =>
    setSelection((current) => {
      const next = new Set(current);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  // A proxy or odd server may label an image "application/octet-stream"; the upload check needs a real type.
  const imageType = (blob) => (/^image\/(png|jpeg|webp)$/.test(blob.type) ? blob.type : "image/png");
  const addFiles = (files) =>
    p.handleFileChange({ target: { files, value: "" } });
  // Photos arrive minutes after the click, so they must go through the handler of the latest render.
  const addFilesRef = useRef(addFiles);
  addFilesRef.current = addFiles;
  const [picking, setPicking] = useState(false);
  const pickingRef = useRef(null);
  function stopPicking() {
    const current = pickingRef.current;
    pickingRef.current = null;
    setPicking(false);
    if (!current) return;
    current.controller.abort();
    if (current.token) dropTicket(current.token);
  }
  useEffect(() => () => pickingRef.current?.controller.abort(), []);
  function useSystemDialog() {
    stopPicking();
    inputRef.current?.click();
  }
  async function addInputs() {
    if (!canUsePixelFinder()) { inputRef.current?.click(); return; }
    stopPicking();
    const token = newToken();
    const mine = { controller: new AbortController(), token };
    pickingRef.current = mine;
    setPicking(true);
    try {
      // Launch first: browsers only open another app shortly after the click, and a cold server answers late.
      window.location.href = pickerUrl(API_URL || window.location.origin, token);
      await openTicket(token);
      if (pickingRef.current !== mine) { dropTicket(token); return; }
      const files = await collect(token, mine.controller.signal);
      if (pickingRef.current !== mine) return;
      if (files?.length) addFilesRef.current(files);
    } catch (error) {
      if (pickingRef.current !== mine) return;
      p.setError(error.message);
    }
    stopPicking();
  }
  async function reuse(item) {
    try {
      const response = await fetch(urlFor(item));
      if (!response.ok) throw new Error("Obrázek se nepodařilo načíst.");
      const blob = await response.blob();
      addFiles([
        new File([blob], item.filename || "vysledek.png", { type: imageType(blob) }),
      ]);
      p.setSelectedImage(null);
      setLibraryOpen(false);
      if (isAtelier) setTab("results");
    } catch (error) {
      p.setError(error.message);
    }
  }
  // Take over the stored settings on the tab that made the image, and bring back its original inputs.
  async function repeat(item) {
    const settings = item.settings || {};
    const target = tabForSettings(settings);
    const show = () => {
      setTab(target);
      p.setSelectedImage(null);
      setLibraryOpen(false);
    };
    await p.applySettings(settings);
    // Ateliér makes its own sources: nothing goes into the shared input list.
    if (target === "atelier") { show(); p.setError(""); return; }
    const sources = sourceUrls(item);
    if (!sources.length) { await reuse(item); show(); return; }
    try {
      const files = await Promise.all(sources.map(async (source, index) => {
        const response = await fetch(buildImageUrl(source));
        if (!response.ok) throw new Error("source unavailable");
        const blob = await response.blob();
        const name = index === 0 ? settings.source_name || "vstup.png" : `vstup-${index + 1}.png`;
        return new File([blob], name, { type: imageType(blob) });
      }));
      p.setInputItems([]);  // repeating replaces the inputs, it does not add to them
      addFiles(files);
      show();
      p.setError("");
    } catch {
      show();
      p.setError("Původní vstupy se nepodařilo načíst. Nastavení je obnovené, vstupy vlož znovu.");
    }
  }
  async function drop(event) {
    event.preventDefault();
    setDragging(false);
    const own = event.dataTransfer.getData("application/x-img2img");
    if (own) {
      try {
        await reuse(JSON.parse(own));
      } catch {
        p.setError("Obrázek nelze přidat.");
      }
    } else addFiles(Array.from(event.dataTransfer.files));
  }
  async function exportImages(selectedOnly = false) {
    setExporting(true);
    try {
      const { default: JSZip } = await import("jszip");
      const zip = new JSZip();
      const chosen = items.filter(
        (item) => item && (!selectedOnly || selection.has(item.id)),
      );
      // Postupně: export velké galerie nezahltí síť souběžnými přenosy.
      for (let index = 0; index < chosen.length; index++) {
        const item = chosen[index],
          response = await fetch(urlFor(item));
        if (!response.ok) throw new Error("Stažení obrázku se nezdařilo.");
        zip.file(
          `${String(index + 1).padStart(3, "0")}-${item.filename || "obrazek.png"}`,
          await response.blob(),
        );
        setExportProgress(`${index + 1} / ${chosen.length}`);
      }
      const blob = await zip.generateAsync({ type: "blob" }, (meta) => setExportProgress(`balím ${Math.round(meta.percent)} %`));
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `mulen-img2img-${Date.now()}.zip`;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch (error) {
      p.setError(error.message);
    } finally {
      setExporting(false);
      setExportProgress("");
    }
  }
  const download = (item) => p.downloadLibraryImage(item);
  // Cards get one stable `actions` object that always calls the latest handlers, so React.memo on the
  // card can skip re-rendering the whole grid on every unrelated state change (progress ticks, typing).
  const latest = useRef(null);
  latest.current = { open, toggleSelection, moveLibraryItem, reuse, removeImage, download, saveLibraryItem: p.saveLibraryItem, setError: p.setError, openLibraryImage: p.openLibraryImage };
  const cardActions = useMemo(() => ({
    open: (item, index) => latest.current.open(item, index),
    select: (item) => latest.current.toggleSelection(item.id),
    download: (item) => latest.current.download(item),
    reuse: (item) => latest.current.reuse(item),
    remove: (item) => latest.current.removeImage(item),
    save: async (item) => {
      try { await latest.current.saveLibraryItem(item.id); } catch (error) { latest.current.setError(error.message); }
    },
    libraryDrop: (sourceId, item) => latest.current.moveLibraryItem(sourceId, item.id),
    context: (event, item) => {
      event.preventDefault();
      if (item) setContext({ item, x: Math.min(event.clientX, window.innerWidth - 210), y: Math.min(event.clientY, window.innerHeight - 180) });
    },
  }), []);
  const libraryActions = useMemo(() => ({
    open: (item) => latest.current.openLibraryImage(item),
    download: (item) => latest.current.download(item),
    reuse: (item) => latest.current.reuse(item),
    remove: (item) => latest.current.removeImage(item),
  }), []);
  const modelNames = useMemo(() => new Map(p.models.map((model) => [model.id, model.name])), [p.models]);
  const savedIds = useMemo(() => new Set(p.libraryItems.map((saved) => saved.id)), [p.libraryItems]);
  const viewerPool =
    p.selectedImage?.context === "library"
      ? p.libraryItems
      : (isAtelier ? atelierItems : isReimagine ? unclipItems : isVari ? variItems : isPrompt ? promptItems : isCollage ? collageItems : canvasItems).filter(Boolean);
  const viewerIndex = viewerPool.findIndex(
    (item) => item.id === p.selectedImage?.id,
  );
  const navigate = (delta) => {
    const item = viewerPool[viewerIndex + delta];
    if (item)
      p.selectedImage.context === "library"
        ? p.openLibraryImage(item)
        : p.openResultImage(item, viewerIndex + delta);
  };

  const inputBlock = (
    <div className="control-block input-block">
      <div className="label-row">
        <Label>VSTUPNÍ OBRÁZKY</Label>
        <span>{p.inputItems.length}</span>
      </div>
      <div
        className={`upload-zone ${dragging ? "drag-over" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false); }}
        onDrop={drop}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept="image/png,image/jpeg,image/webp"
          disabled={false}
          aria-label="Přidat vstupní obrázky"
          onChange={p.handleFileChange}
        />
        {p.inputItems.length ? (
          <div className="input-grid">
            {p.inputItems.map((item, index) => (
              <div className="input-thumb" key={item.id}>
                <button
                  className="input-preview"
                  title={`Zvětšit ${item.file.name}`}
                  onClick={() =>
                    p.setSelectedImage({
                      id: item.id,
                      src: item.url,
                      filename: item.file.name,
                      context: "input",
                    })
                  }
                >
                  <img src={item.url} alt={item.file.name} loading="lazy" />
                </button>
                <button
                  className="thumb-remove"
                  disabled={false}
                  aria-label={`Odebrat ${item.file.name}`}
                  onClick={() =>
                    p.setInputItems((current) =>
                      current.filter((other) => other.id !== item.id),
                    )
                  }
                >
                  <X size={11} />
                </button>
                <span>{index + 1}</span>
              </div>
            ))}
            <button
              className="add-input-tile"
              aria-label="Přidat další obrázky"
              disabled={false}
              onClick={addInputs}
            >
              <Plus size={18} />
            </button>
          </div>
        ) : (
          <button
            className="upload-empty"
            disabled={false}
            onClick={addInputs}
          >
            <Plus size={23} />
            <span>{canUsePixelFinder() ? "Přetáhni sem obrázky nebo klikni a vyber z Fotek" : "Přetáhni obrázky nebo vyber soubory"}</span>
          </button>
        )}
        {picking ? (
          <div className="picker-wait" role="status">
            <p>Vyber v okně „Přidat do Mulen Art“. Dvojklik fotku rovnou přidá.</p>
            <button type="button" onClick={stopPicking}>Zrušit čekání</button>
          </div>
        ) : null}
        {canUsePixelFinder() ? (
          <div className="input-sources">
            <button type="button" onClick={addInputs}>Z Fotek</button>
            <button type="button" onClick={useSystemDialog}>Ze souborů</button>
          </div>
        ) : null}
      </div>
      <p className="help-text">
        Každý obrázek samostatně. Další výběr přidává vstupy.
      </p>
      {p.inputItems.length > 0 && (
        <button
          className="text-button"
          disabled={false}
          onClick={() => p.setInputItems([])}
        >
          Vyprázdnit vstupy
        </button>
      )}
    </div>
  );

  const useInVari = async (image) => {
    const response = await fetch(buildImageUrl(image.url));
    if (!response.ok) throw new Error("Obrázek se nepodařilo načíst.");
    addFiles([new File([await response.blob()], `${image.id}.png`, { type: "image/png" })]);
    setTab("vari");
  };

  return (
    <div className={`studio ${rightOpen ? "" : "right-hidden"} ${isBreeder ? "is-breeder" : ""} ${tab === "library" ? "is-library" : ""} ${railWide ? "rail-wide" : ""}`}>
      <nav className="icon-rail" aria-label="Navigace studia">
        <a href="#" className="brand-symbol" aria-label="Mulen Art">
          {isLight ? (
            <img className="brand-mono-img" src="/icons/brand-mark.png" width="24" height="24" alt="" />
          ) : (
            <img src="/favicon.svg?v=3" width="34" height="34" alt="" />
          )}
        </a>
        <button
          type="button"
          className="app-switch-btn"
          title="Přepnout na Mulen Nano"
          aria-label="Přepnout na Mulen Nano"
          onClick={() => {
            try { window.localStorage.setItem("mulen-active-app", "nano"); } catch { /* ignore storage errors */ }
            window.location.href = "/nano/";
          }}
        >
          <NanoDotLogo size={18} />
          <span data-name="Nano">NANO</span>
        </button>
        <div className="rail-sep" />
        <div className="rail-group">Tvorba</div>
        <button className={isVari ? "active" : ""} onClick={() => setTab("vari")} title="Vari — sourozenci jednoho obrázku přes OpenRouter a Venice">
          <Layers3 /><span data-name="Vari">VARI</span>
        </button>
        <button className={isReimagine ? "active" : ""} onClick={() => setTab("reimagine")} title="unCLIP — varianty z jednoho obrázku (SD 2.1 unCLIP, dříve Clipdrop Reimagine)">
          <Shuffle /><span data-name="unCLIP">UNCLIP</span>
        </button>
        <button className={isPrompt ? "active" : ""} onClick={() => setTab("prompt")} title="Reduce — uložené prompty na redukci a odebírání, použité na vstupní obrázky">
          <ScrollText /><span data-name="Reduce">REDUCE</span>
        </button>
        <button className={isAtelier ? "active" : ""} onClick={() => setTab("atelier")} title="Ateliér — tvorba bez vstupní fotografie">
          <Sparkles /><span data-name="Ateliér">ATELIÉR</span>
        </button>
        <div className="rail-sep" /><div className="rail-group">Skládání</div>
        <button
          className={tab === "results" ? "active" : ""}
          onClick={() => setTab("results")}
          title="Plátno"
        >
          <Grid2X2 />
          <span data-name="Plátno">PLÁTNO</span>
        </button>
        <button className={isCollage ? "active" : ""} onClick={() => setTab("collage")} title="Koláž — splynutí jednoho až deseti obrázků do jednoho díla">
          <Combine /><span data-name="Koláž">KOLÁŽ</span>
        </button>
        <button className={isBreeder ? "active" : ""} onClick={() => setTab("breeder")} title="Breeder — křížení obrazů vlastním modelem">
          <Dna /><span data-name="Breeder">BREEDER</span>
        </button>
        <div className="rail-sep" /><div className="rail-group">Sbírka</div>
        <button
          className={tab === "library" ? "active" : ""}
          onClick={() => setTab("library")}
          title="Knihovna"
        >
          <Images />
          <span data-name="Knihovna">KNIHOVNA</span>
        </button>
        <button type="button" className="rail-expand" aria-expanded={railWide} title={railWide ? "Sbalit popisky" : "Rozbalit popisky"}
          aria-label={railWide ? "Sbalit popisky" : "Rozbalit popisky"} onClick={() => setRailWide(value => !value)}>
          {railWide ? <PanelLeftClose /> : <PanelLeftOpen />}<span data-name="Sbalit">SBALIT</span>
        </button>
        <div className="rail-bottom">
          <span className="online-dot" />
          <span>MODAL</span>
        </div>
      </nav>
      <header className="app-header">
        <div className="brand-wordmark">
          MULEN <span>ART</span>
        </div>
        <div className="header-actions">
          <span className="cloud-status">
            <span className="online-dot" />
            Cloud GPU
          </span>
          {breederStatus && !isBreeder && <button className="breeder-status-link" onClick={() => setTab("breeder")}>Breeder: {breederStatus}</button>}
          {!isBreeder && !(isLight && tab === "library") && <IconButton
            label={rightOpen ? "Skrýt pravý panel" : "Zobrazit pravý panel"}
            onClick={() => setRightOpen(!rightOpen)}
          >
            {rightOpen ? <PanelRightClose /> : <PanelRightOpen />}
          </IconButton>}
          <button
            className="theme-toggle"
            onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          >
            {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
            {theme === "dark" ? "LIGHT" : "Tmavý vzhled"}
          </button>
          <IconButton label="Odhlásit se" onClick={signOut}>
            <LogOut />
          </IconButton>
        </div>
      </header>
      <aside className="left-panel control-panel">
        {isPrompt ? <PromptControls marks={p.promptMarks} scores={promptScores(promptItems, p.promptMarks?.ratings)} examples={promptExamples(promptItems, p.promptMarks?.ratings)} onOpenExample={item => open(item, Math.max(0, items.indexOf(item)))} value={p.promptTab} update={patch => p.setPromptTab(current => ({...current, ...patch}))} models={p.nanoModels || []} inputCount={p.inputItems.length} generating={p.isGenerating} onGenerate={p.handleGeneratePrompt} inputBlock={inputBlock} showModels={!rightOpen} peek={peekNode} isLight={isLight} /> : isAtelier ? <AtelierControls atelier={p.atelier} update={updateAtelier} models={p.models} archives={p.archives} archiveStatus={p.archiveStatus} reloadArchives={p.reloadArchives} generating={p.isGenerating} onGenerate={p.handleGenerateAtelier} onAddMix={p.addMix} onRemoveMix={p.removeMix} isLight={isLight} /> : isVari ? <VariControls value={p.vari} update={patch => p.setVari(current => ({...current, ...patch}))} models={p.nanoModels || []} inputCount={p.inputItems.length} generating={p.isGenerating} onGenerate={p.handleGenerateVari} inputBlock={inputBlock} showModels={!rightOpen} /> : isCollage ? <CollageControls value={p.collage} update={patch => p.setCollage(current => ({...current, ...patch}))} models={p.nanoModels || []} inputCount={p.inputItems.length} generating={p.isGenerating} onGenerate={p.handleGenerateCollage} inputBlock={inputBlock} /> : isReimagine ? <ReimagineControls value={p.reimagine} update={patch => p.setReimagine(current => ({...current, ...patch}))} inputCount={p.inputItems.length} generating={p.isGenerating} onGenerate={p.handleGenerateReimagine} inputBlock={inputBlock} isLight={isLight} /> : <>
        <button
          className="primary-button generate"
          disabled={!p.inputItems.length || (p.generationMode === "checkpoint" && !idsForSource(p.selectedModelIds, p.checkpointSource).length)}
          onClick={() => {
            setTab("results");
            p.handleGenerate();
          }}
        >
          <Sparkles size={16} />
          <span className="cta-text">{p.isGenerating ? "PŘIDAT DO FRONTY" : "GENEROVAT"}</span>
        </button>
        {inputBlock}
        <div className="control-block">
          <div className="label-row">
            <Label>VARIANTY NA VSTUP</Label>
            {!isLight && (
              <span>
                {p.inputItems.length
                  ? `${p.inputItems.length} × ${p.numImages || "—"} × ${p.generationMode === "lora" ? 1 : idsForSource(p.selectedModelIds, p.checkpointSource).length} modelů`
                  : "na každý obrázek"}
              </span>
            )}
          </div>
          {isLight ? (
            <div className="segmented" role="group" aria-label="Počet variant na vstup">
              {[1, 2, 3, 4, 5].map((n) => (
                <button
                  key={n}
                  type="button"
                  aria-pressed={Number(p.numImages) === n}
                  onClick={() => p.setNumImages(n)}
                >
                  {n}
                </button>
              ))}
            </div>
          ) : (
            <>
          <div className="count-control">
            <button
              aria-label="Méně variant"
              disabled={p.numImages <= 1}
              onClick={() => p.setNumImages(Math.max(1, p.numImages - 1))}
            >
              −
            </button>
            <input
              aria-label="Počet variant na vstup"
              type="number"
              min="1"
              step="1"
              value={p.numImages}
              disabled={false}
              onChange={(event) =>
                p.setNumImages(
                  event.target.value === "" ? "" : Number(event.target.value),
                )
              }
            />
            <button
              aria-label="Více variant"
              disabled={false}
              onClick={() => p.setNumImages(Number(p.numImages || 0) + 1)}
            >
              +
            </button>
          </div>
          <div className="count-presets">
            {[1, 2, 3, 4, 5].map((n) => (
              <button
                key={n}
                disabled={false}
                aria-pressed={p.numImages === n}
                onClick={() => p.setNumImages(n)}
              >
                {n}
              </button>
            ))}
            <span>nebo vlastní počet</span>
          </div>
            </>
          )}
        </div>
        <div className="control-block">
          <Label>REŽIM GENEROVÁNÍ</Label>
          <div className="segmented">
            <button
              aria-pressed={p.generationMode === "checkpoint"}
              onClick={() => p.setGenerationMode("checkpoint")}
            >
              CHECKPOINT
            </button>
            <button
              aria-pressed={p.generationMode === "lora"}
              onClick={() => p.setGenerationMode("lora")}
            >
              LoRA + BASE
            </button>
          </div>
        </div>
        {p.generationMode === "checkpoint" ? (
          <CheckpointPicker label="MODELY · VÝBĚR VÍCE" items={p.models.filter(item => item.kind !== "base")}
            selectedIds={p.selectedModelIds} onChange={p.setSelectedModelIds}
            source={p.checkpointSource} onSourceChange={p.setCheckpointSource}
            mixCandidates={p.models.filter(item => item.kind !== "base" && item.kind !== "mix")}
            onAddMix={(id) => p.addMix(id, "canvas")} onRemoveMix={p.removeMix}
            hint="Každý vstup × každý model. Stejný seed; více modelů = více výpočtů." />
        ) : (
          <>
            <div className="base-model">
              <Layers3 size={15} />
              <span>
                SDXL Base 1.0<small>Oficiální základní model</small>
              </span>
              <Check size={13} />
            </div>
            <Select
              label="NAUČENÁ LoRA"
              value={p.loraId}
              onChange={p.setLoraId}
              items={p.loras.filter((item) => item.id !== "none")}
            />
            <Range
              label="SÍLA LoRA"
              value={p.loraStrength}
              min={0}
              max={2}
              step={0.01}
              onChange={p.setLoraStrength}
            />
          </>
        )}
        <VariantsPanel value={p.variants} onChange={p.setVariants} plan={p.variantsPlan} models={p.models} />
        <div className="control-block resolution">
          <Label>VSTUP PŘED GENEROVÁNÍM</Label>
          <Range label="ZVĚTŠENÍ VSTUPU" min={1} max={4} step={0.05} value={p.inputScale} onChange={p.setInputScale}
            hint={`Vstupy pod 1000 px automaticky zvětším nad 1000 px; další zvětšení ${p.inputScale.toFixed(2)}×. Maximum 1536 px.`} />
          <p className="help-text">{p.inputItems.length > 1 ? "Každý vstup se zvětší samostatně." : `${p.imageSize.width} × ${p.imageSize.height} → ${p.generationSize.width} × ${p.generationSize.height} px pro model`}</p>
        </div>
        <div className="control-block resolution">
          <Label>VÝSLEDEK PO GENEROVÁNÍ</Label>
          <div className="resolution-values">
            <span>
              PRO MODEL
              <strong>
                {p.inputItems.length > 1
                  ? "Každý samostatně"
                  : `${p.generationSize.width} × ${p.generationSize.height}`}
              </strong>
            </span>
            <ArrowRight size={15} />
            <span>
              VÝSTUP
              <strong>
                {p.inputItems.length > 1
                  ? `Zvětšení ${p.resizeScale.toFixed(2)}×`
                  : `${p.targetSize.width} × ${p.targetSize.height}`}
              </strong>
            </span>
          </div>
          <Range
            label="ZVĚTŠENÍ VÝSLEDKU"
            min={0.5}
            max={4}
            step={0.05}
            value={p.resizeScale}
            onChange={p.setResizeScale}
            hint={(p.useRealsrgan || p.useRealEsrgan) ? "AI zvětšení použije zvolený cílový rozměr." : "Lanczos s jemným doostřením po SDXL; bez AI dokreslování."}
          />
          <label className="variants-toggle realsr-toggle">
            <input type="checkbox" checked={p.useRealsrgan} onChange={event => {p.setUseRealsrgan(event.target.checked); if (event.target.checked) p.setUseRealEsrgan(false);}} />
            <span><b>Real-SR GAN · SwinIR</b><small>Volitelné AI zvětšení a obnova detailu. Přidává čas výpočtu na GPU.</small></span>
          </label>
          <label className="variants-toggle realsr-toggle">
            <input type="checkbox" checked={p.useRealEsrgan} onChange={event => {p.setUseRealEsrgan(event.target.checked); if (event.target.checked) p.setUseRealsrgan(false);}} />
            <span><b>Real-ESRGAN x4plus</b><small>AI zvětšení a obnova textury. Lze kombinovat s Restormerem.</small></span>
          </label>
          <Select label="RESTORMER · ODSTRANĚNÍ ROZMAZÁNÍ" value={p.restormerMode} onChange={p.setRestormerMode}
            items={[{id:'off',name:'Vypnuto'},{id:'defocus',name:'Rozostření'},{id:'motion',name:'Pohybové rozmazání'}]} />
          <p className="help-text">Restormer se použije před zvětšením; obě volby prodlouží výpočet na GPU.</p>
        </div>
        <button className="library-launch" onClick={() => setLibraryOpen(true)}>
          <Images size={18} />
          <span>
            <span className="cta-text">KNIHOVNA</span><small>Přetáhni výsledek do vstupů</small>
          </span>
          <ChevronRight size={15} />
        </button>
        </>}
      </aside>
      <main className="workspace" ref={workspaceRef}>
        {isLight ? (
          <div className="atlas-top-row">
            <div className="atlas-top-title">
              <h1>
                {tab === "library" ? "Knihovna" : isAtelier ? "Ateliér" : isReimagine ? "unCLIP" : isPrompt ? "Reduce" : isVari ? "Vari" : isCollage ? "Koláž" : "Plátno"}
              </h1>
              <span className="atlas-top-count">
                {tab === "library"
                  ? `${items.length} položek`
                  : p.isGenerating
                    ? `${p.readyCount} / ${p.outputCount} hotovo`
                    : `${unfiltered.filter(Boolean).length} položek`}
              </span>
            </div>
            <div className="atlas-top-actions">
              <div className="density-control">
                <button type="button" className="density-step" aria-label="Menší miniatury" onClick={() => setThumbSize(Math.max(100, Number(size) - 40))}>−</button>
                <button type="button" className="density-step" aria-label="Větší miniatury" onClick={() => setThumbSize(Math.min(440, Number(size) + 40))}>+</button>
                <button
                  className={thumbSize ? "" : "active"}
                  onClick={() => setThumbSize(0)}
                >
                  Auto
                </button>
              </div>
              {isPrompt && (
                <button className={`toolbar-button ${sheetView ? "active" : ""}`} aria-pressed={sheetView} onClick={() => setSheetView(!sheetView)}>
                  <Images size={13} /> {sheetView ? "Jednotlivě" : "Přehled"}
                </button>
              )}
              <button
                className="toolbar-button"
                disabled={!items.some(Boolean) || exporting}
                onClick={() => exportImages()}
              >
                <ArrowDownToLine size={12} />
                {exporting ? `Balím… ${exportProgress}` : "Exportovat vše"}
              </button>
            </div>
          </div>
        ) : (
          <>
        <div className="workspace-toolbar">
          <div>
            <h1>
              <span className="heading-glow" />
              {tab === "library" ? "KNIHOVNA OBRÁZKŮ" : isAtelier ? "ATELIÉR · NOVÉ STUDIE" : isReimagine ? "UNCLIP · VARIANTY Z OBRÁZKU" : isPrompt ? "REDUCE · REDUKCE OBRAZU" : isVari ? "VARI · SOUROZENCI OBRAZU" : isCollage ? "KOLÁŽ · SPLYNUTÍ OBRAZŮ" : "PLÁTNO · HISTORIE GENEROVÁNÍ"}
            </h1>
            <p>
              {tab === "library"
                ? `${items.length} uložených obrázků`
                : p.isGenerating
                  ? `Celá fronta: ${p.readyCount} / ${p.outputCount} hotovo`
                  : isPrompt ? `${promptItems.filter(Boolean).length} obrázků · uložené prompty, vlastní text se nezadává` : isAtelier ? `${atelierItems.length} studií · bez vlastní vstupní fotografie` : isReimagine ? `${unclipItems.filter(Boolean).length} variant · varianty a metamorfózy bez promptu` : isVari ? `${variItems.filter(Boolean).length} variant · modely z Mulen Nano` : isCollage ? `${collageItems.filter(Boolean).length} koláží · modely z Mulen Nano` : `${canvasItems.filter(Boolean).length} vygenerovaných obrázků · historie zůstává na plátně`}
            </p>
          </div>
          <button
            className="toolbar-button"
            disabled={!items.some(Boolean) || exporting}
            onClick={() => exportImages()}
          >
            <ArrowDownToLine size={12} />
            {exporting ? `BALÍM… ${exportProgress}` : "EXPORTOVAT VŠE"}
          </button>
        </div>
        <div className="gallery-tools">
          <div className="segmented tabs">
            <button aria-pressed={isVari} onClick={() => setTab("vari")}>Vari <span>{variItems.filter(Boolean).length}</span></button>
            <button aria-pressed={isReimagine} onClick={() => setTab("reimagine")}>unCLIP <span>{unclipItems.filter(Boolean).length}</span></button>
            <button aria-pressed={isPrompt} onClick={() => setTab("prompt")}>Reduce <span>{promptItems.filter(Boolean).length}</span></button>
            <button aria-pressed={isAtelier} onClick={() => setTab("atelier")}>Ateliér <span>{atelierItems.filter(Boolean).length}</span></button>
            <button
              aria-pressed={tab === "results"}
              onClick={() => setTab("results")}
            >
              Plátno <span>{canvasItems.filter(Boolean).length}</span>
            </button>
            <button aria-pressed={isCollage} onClick={() => setTab("collage")}>Koláž <span>{collageItems.filter(Boolean).length}</span></button>
            <button
              aria-pressed={tab === "library"}
              onClick={() => setTab("library")}
            >
              Knihovna <span>{p.libraryItems.length}</span>
            </button>
          </div>
          <div className="density-control">
            <button type="button" className="density-step" aria-label="Menší miniatury" onClick={() => setThumbSize(Math.max(100, Number(size) - 40))}>−</button>
            <button type="button" className="density-step" aria-label="Větší miniatury" onClick={() => setThumbSize(Math.min(440, Number(size) + 40))}>+</button>
            <Grid2X2 size={13} />
            <input
              type="range"
              aria-label="Velikost miniatur"
              min="100"
              max="440"
              step="10"
              value={size}
              onChange={(event) => setThumbSize(Number(event.target.value))}
            />
            <button
              className={thumbSize ? "" : "active"}
              onClick={() => setThumbSize(0)}
            >
              AUTO
            </button>
          </div>
        </div>
          </>
        )}
        {p.error && (
          <div className="error-banner" role="alert">
            <span>{p.error}</span>
            <button type="button" aria-label="Zavřít hlášení" onClick={() => p.setError("")}><X size={13} /></button>
          </div>
        )}
        {!isLight && !isReimagine && !isCanvas && (
          <div className="canvas-actions">
            <button className={`toolbar-button ${selecting ? "active" : ""}`} aria-pressed={selecting}
              onClick={() => {setSelecting(!selecting); setSelection(new Set());}}>
              <Check size={13} /> {selecting ? "Ukončit výběr" : "Vybrat více"}
            </button>
            {isPrompt && <button className={`toolbar-button ${sheetView ? "active" : ""}`} aria-pressed={sheetView} onClick={() => setSheetView(!sheetView)}>
              <Images size={13} /> {sheetView ? "Jednotlivé obrázky" : "Přehled"}
            </button>}
            <span className="help-text">{isPrompt && sheetView ? "Přehled: jeden obrázek na foto a model, čísla odpovídají promptům" : "Kliknutím zvětšíš · ve výběru označíš rámečkem"}</span>
          </div>
        )}
        {selection.size > 0 && (
          <div className="selection-toolbar">
            <span>
              <Check size={14} />
              Vybráno {selection.size}
            </span>
            <button onClick={() => setSelection(new Set())}>
              Zrušit výběr
            </button>
            <button disabled={exporting} onClick={() => exportImages(true)}>
              Stáhnout výběr
            </button>
            {selection.size >= 2 && (
              <button onClick={() => setCompareOpen(true)}><Columns2 size={13} /> {TEXT.compare}</button>
            )}
            {tab !== "library" && <button onClick={async () => {
              try { for (const item of p.results.filter((item) => item && selection.has(item.id))) await p.saveLibraryItem(item.id); }
              catch (error) { p.setError(error.message); }
            }}><Plus size={13} /> Uložit výběr do knihovny</button>}
            {(
              <button
                className="selection-delete"
                onClick={removeSelectedImages}
              >
                <Trash2 size={13} /> Smazat výběr
              </button>
            )}
          </div>
        )}
        {tab !== "atelier" && !isCanvas && !isReimagine && !isVari && !isCollage && !isPrompt && unfiltered.filter(Boolean).length > 1 && (
          <div className="filter-bar" role="search">
            <select aria-label="Filtrovat podle modelu" value={filterModel} onChange={(event) => setFilterModel(event.target.value)}>
              <option value="">{TEXT.filterModelAll}</option>
              {filterOptions.map((model) => <option key={model.id} value={model.id}>{model.name}</option>)}
            </select>
            <label className="filter-search">
              <Search size={13} aria-hidden="true" />
              <input type="search" aria-label="Hledat ve výstupech" placeholder={TEXT.filterSearch}
                value={filterText} onChange={(event) => setFilterText(event.target.value)} />
            </label>
            {filtering && <span className="help-text">{count} / {unfiltered.filter(Boolean).length}</span>}
          </div>
        )}
        {filtering && !count && <p className="help-text filter-empty">{TEXT.filterEmpty}</p>}
        {isPrompt && sheetView ? (
          <div className="sheet-list">
            {sheetGroups(promptItems).map(group => <ContactSheet key={group.key} group={group} selectedId={peekId}
              onSelect={item => setPeekId(item.id)} onOpen={item => open(item, Math.max(0, items.indexOf(item)))} />)}
            {!sheetGroups(promptItems).length && <p className="help-text">Zatím tu není žádný obrázek z uložené sady promptů.</p>}
          </div>
        ) : count ? (
          isLight ? (
            <div className="results-grid atlas-justified" style={{ "--thumb-size": `${atlasRowHeight}px` }} onClickCapture={isPrompt ? markCard : undefined} onKeyDownCapture={isPrompt ? markCardByKey : undefined} onDoubleClick={isPrompt ? openCard : undefined}>
              {atlasRows.map((row) => (
                <div
                  className="atlas-row"
                  key={`row-${row.start}`}
                  style={{ containIntrinsicSize: `auto ${row.height}px` }}
                >
                  {row.cells.map(({ item, index, width, height }) => (
                    <div key={item?.id || `pending-${index}`} style={{ width: `${width}px`, height: `${height}px`, flex: "none" }}>
                      <ImageCard
                        item={item}
                        modelName={modelNames.get(item?.model_id || item?.settings?.model_id)}
                        index={index}
                        generating={item ? false : p.isGenerating}
                        progress={item ? 0 : p.progressValue}
                        selected={selection.has(item?.id) || (isPrompt && Boolean(item) && item.id === peekId)}
                        isLibrary={tab === "library"}
                        selectMode={selecting}
                        isSaved={savedIds.has(item?.id)}
                        canSave={tab !== "library"}
                        reorderable={tab === "library"}
                        canDelete={true}
                        actions={cardActions}
                      />
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ) : (
            <div className="results-grid" style={{ "--thumb-size": `${size}px` }} onClickCapture={isPrompt ? markCard : undefined} onKeyDownCapture={isPrompt ? markCardByKey : undefined} onDoubleClick={isPrompt ? openCard : undefined}>
              {Array.from({ length: Math.min(visible, count) }, (_, index) => {
                const item = items[index];
                return (
                  <ImageCard
                    key={item?.id || `pending-${index}`}
                    item={item}
                    modelName={modelNames.get(item?.model_id || item?.settings?.model_id)}
                    index={index}
                    generating={item ? false : p.isGenerating}
                    progress={item ? 0 : p.progressValue}
                    selected={selection.has(item?.id) || (isPrompt && Boolean(item) && item.id === peekId)}
                    isLibrary={tab === "library"}
                    selectMode={selecting}
                    isSaved={savedIds.has(item?.id)}
                    canSave={tab !== "library"}
                    reorderable={tab === "library"}
                    canDelete={true}
                    actions={cardActions}
                  />
                );
              })}
            </div>
          )
        ) : p.galleryLoading ? (
          <div className="results-grid skeleton-grid" aria-busy="true" aria-label="Načítám galerii">
            {Array.from({ length: 8 }, (_, index) => <div className="skeleton-card" key={index} />)}
          </div>
        ) : (
          <div className="empty-workspace">
            <div className="empty-orbit">
              <Images size={35} strokeWidth={1} />
            </div>
            <h2>
              Prostor pro <em>nové obrazy.</em>
            </h2>
            <p>
              {isAtelier ? <>Vyber způsob tvorby a checkpoint v levém panelu.<br />Vlastní fotografie ani psaní zadání nejsou potřeba.</> : isReimagine ? <>Přidej obrázek v levém panelu a nastav odchylku.<br />Vznikne z něj varianta nebo metamorfóza, bez psaní promptu.</> : isVari ? <>Přidej obrázek, vyber modely a vzdálenost.<br />Z každého modelu vznikne sourozenec předlohy.</> : isCollage ? <>Přidej jeden až deset obrázků a vyber modely.<br />Obrazy splynou do jednoho organického díla.</> : <>Přidej vstupní obrázky, vyber checkpoint nebo LoRA<br />a nech své modely pracovat v cloudu.</>}
            </p>
            <button
              className="toolbar-button"
              onClick={() => isAtelier ? p.handleGenerateAtelier() : addInputs()}
            >
              <Upload size={14} />
              <span className="cta-text">{isAtelier ? "VYTVOŘIT STUDIE" : "PŘIDAT OBRÁZKY"}</span>
            </button>
          </div>
        )}
        {count > visible && (
          <div ref={moreRef} className="load-more">
            <button onClick={() => setVisible((n) => n + 80)}>
              Zobrazit další · {visible} / {count}
            </button>
          </div>
        )}
        {count > 0 && !(isPrompt && sheetView) && (
          <div className="atlas-float-pill" title="⌘ + kolečko myši pro plynulou změnu velikosti">
            <Grid2X2 size={13} />
            <input
              type="range"
              aria-label="Velikost miniatur"
              min={ATLAS_MIN_ROW_HEIGHT}
              max={ATLAS_MAX_ROW_HEIGHT}
              step="1"
              value={atlasRowHeight}
              onChange={(event) => setThumbSize(Number(event.target.value))}
            />
            <span className="atlas-zoom-readout">{atlasRowHeight} px</span>
            <button
              type="button"
              className={thumbSize ? "" : "active"}
              onClick={() => setThumbSize(0)}
            >
              Auto
            </button>
          </div>
        )}
      </main>
      <SettingsPanel p={p} isAtelier={isAtelier} isReimagine={isReimagine || isVari || isCollage || isPrompt} updateAtelier={updateAtelier} progressState={progressState}>
        {/* Vari keeps its models here; with the panel closed they fall back to the left one so they stay reachable. */}
        {isPrompt && rightOpen && <>
          <ModelPicker models={(p.nanoModels || []).filter(forPromptTab)} value={p.promptTab.models} update={patch => p.setPromptTab(current => ({...current, ...patch}))} />
        </>}
        {isVari && rightOpen && <ModelPicker models={p.nanoModels || []} value={p.vari.models} update={patch => p.setVari(current => ({...current, ...patch}))} />}
      </SettingsPanel>
      <Breeder active={isBreeder} inputItems={p.inputItems} savedIds={savedIds} onSave={p.saveLibraryItem}
        onUseImage={useInVari} onStatusChange={setBreederStatus} onComplete={p.loadLibrary} />
      <LibraryDialog open={libraryOpen} onClose={closeLibrary} suspended={Boolean(p.selectedImage) || compareOpen}
        items={p.libraryItems} models={p.models} actions={libraryActions} />
      {compareOpen && (
        <Compare
          items={unfiltered.filter((item) => item && selection.has(item.id))}
          modelName={modelNameFor}
          onClose={() => setCompareOpen(false)}
        />
      )}
      {p.selectedImage && (
        <ImageViewer
          image={p.selectedImage}
          isLight={isLight}
          index={viewerIndex}
          total={viewerPool.length}
          prevImage={viewerIndex > 0 ? viewerPool[viewerIndex - 1] : null}
          nextImage={viewerIndex >= 0 && viewerIndex < viewerPool.length - 1 ? viewerPool[viewerIndex + 1] : null}
          onClose={() => p.setSelectedImage(null)}
          onNavigate={navigate}
          hasPrev={viewerIndex > 0}
          hasNext={viewerIndex >= 0 && viewerIndex < viewerPool.length - 1}
          onReuse={() => reuse(p.selectedImage)}
          onRepeat={p.selectedImage.settings?.generation_type === "breeder" ? undefined : () => repeat(p.selectedImage)}
          onDownload={p.downloadSelectedImage}
          gpuHourlyUsd={p.gpuHourlyUsd}
        />
      )}
      {context && (
        <ContextMenu
          at={context}
          onClose={() => setContext(null)}
          onOpen={() => open(context.item, items.findIndex((item) => item?.id === context.item.id))}
          onReuse={() => reuse(context.item)}
          onDownload={() => download(context.item)}
          onDelete={() => removeImage(context.item)}
        />
      )}
    </div>
  );
}
