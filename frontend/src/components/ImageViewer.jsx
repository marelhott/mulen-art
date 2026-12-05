import React, { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Columns2,
  ImagePlus,
  Maximize2,
  PanelRight,
  Printer,
  Repeat,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { urlFor, sourceFor, thumbFor, duration, dateFor } from "../shared";
import { IconButton, Label } from "./controls";
import { sourceUrl, buildImageUrl } from "../api";
import { TEXT } from "../texts";
import { RetryImage } from "./RetryImage";

export function ImageViewer({
  image,
  isLight = false,
  index = -1,
  total = 0,
  prevImage = null,
  nextImage = null,
  onClose,
  onNavigate,
  hasPrev,
  hasNext,
  onReuse,
  onRepeat,
  onDownload,
  gpuHourlyUsd,
}) {
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState("");
  useEffect(() => setExportError(""), [image.id]);
  // Fetched rather than linked: a failed export must show a message, not replace the app with the error response.
  async function exportPrint() {
    setExporting(true);
    setExportError("");
    try {
      const response = await fetch(buildImageUrl(`/api/library/${image.id}/export?scale=2`));
      if (!response.ok) throw new Error(response.status === 413 ? "Obrázek je pro export 2× příliš velký." : `Export se nezdařil (${response.status}).`);
      const url = URL.createObjectURL(await response.blob());
      const link = Object.assign(document.createElement("a"), { href: url, download: `${image.id}_print_2x.png` });
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (error) {
      setExportError(error.message);
    } finally {
      setExporting(false);
    }
  }
  const [mode, setMode] = useState("details"),
    [split, setSplit] = useState(50),
    [zoom, setZoom] = useState(1),
    [pan, setPan] = useState({ x: 0, y: 0 }),
    [inspectorOpen, setInspectorOpen] = useState(true),
    [isDragging, setIsDragging] = useState(false),
    [isWheeling, setIsWheeling] = useState(false),
    [fullReady, setFullReady] = useState(false);
  const wheelTimer = useRef(null);
  const pictureRef = useRef(null);
  const zoomLabelRef = useRef(null);
  const zoomSliderRef = useRef(null);
  const liveRef = useRef({ zoom: 1, panX: 0, panY: 0, raf: 0 });
  const stageRef = useRef(null),
    dialogRef = useRef(null),
    closeRef = useRef(null),
    drag = useRef(null),
    pointers = useRef(new Map()),
    pinch = useRef(null);
  const clickStart = useRef(null), moved = useRef(false);
  const source = sourceFor(image),
    settings = image.settings || {},
    src = urlFor(image),
    thumbSrc = thumbFor(image),
    hasDistinctThumb = Boolean(thumbSrc && thumbSrc !== src);

  // Apply GPU transform directly to DOM without React re-render during pan/wheel
  const applyLiveTransform = (nextZoom, nextX, nextY) => {
    liveRef.current.zoom = nextZoom;
    liveRef.current.panX = nextZoom > 1 ? nextX : 0;
    liveRef.current.panY = nextZoom > 1 ? nextY : 0;
    if (liveRef.current.raf) return;
    liveRef.current.raf = window.requestAnimationFrame(() => {
      liveRef.current.raf = 0;
      const { zoom: z, panX: x, panY: y } = liveRef.current;
      const el = pictureRef.current;
      if (el) {
        el.style.transform = `translate3d(${z > 1 ? x : 0}px, ${z > 1 ? y : 0}px, 0) scale(${z})`;
        el.classList.toggle("is-pixelated", z >= 2);
      }
      const pct = Math.round(z * 100);
      if (zoomLabelRef.current) zoomLabelRef.current.textContent = `${pct} %`;
      if (zoomSliderRef.current) zoomSliderRef.current.value = String(Math.min(800, Math.max(100, pct)));
    });
  };

  useEffect(() => {
    liveRef.current.zoom = 1;
    liveRef.current.panX = 0;
    liveRef.current.panY = 0;
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setSplit(50);
    setFullReady(!hasDistinctThumb);
    if (!sourceFor(image)) setMode("details");
  }, [image.id, hasDistinctThumb]);

  // Preload adjacent full-resolution images for instant <- / -> stepping
  useEffect(() => {
    const preload = [prevImage, nextImage]
      .filter(Boolean)
      .map((item) => {
        const img = new Image();
        img.decoding = "async";
        img.src = urlFor(item);
        return img;
      });
    return () => { preload.length = 0; };
  }, [prevImage, nextImage]);

  useEffect(() => () => {
    if (liveRef.current.raf) window.cancelAnimationFrame(liveRef.current.raf);
  }, []);
  useEffect(() => {
    const previous = document.activeElement;
    closeRef.current?.focus();
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = previousOverflow;
      previous?.focus?.();
    };
  }, []);
  useEffect(() => {
    const key = (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
      if (["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName))
        return;
      if (event.key === "ArrowLeft" && hasPrev) onNavigate(-1);
      if (event.key === "ArrowRight" && hasNext) onNavigate(1);
      if (isLight && event.key === "0") {
        event.preventDefault();
        setZoom(1);
        setPan({ x: 0, y: 0 });
      }
      if (isLight && event.key.toLowerCase() === "i") {
        event.preventDefault();
        setInspectorOpen((v) => !v);
      }
      if (isLight && event.key.toLowerCase() === "c" && source) {
        event.preventDefault();
        setMode((m) => (m === "compare" ? "details" : "compare"));
        setZoom(1);
        setPan({ x: 0, y: 0 });
      }
      if (event.key === "Tab") {
        const nodes = [
          ...dialogRef.current.querySelectorAll(
            "button:not(:disabled),input,a[href]",
          ),
        ].filter((node) => node.getClientRects().length);
        if (event.shiftKey && document.activeElement === nodes[0]) {
          event.preventDefault();
          nodes.at(-1)?.focus();
        } else if (!event.shiftKey && document.activeElement === nodes.at(-1)) {
          event.preventDefault();
          nodes[0]?.focus();
        }
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [hasPrev, hasNext, onNavigate, onClose]);
  useEffect(() => {
    const stage = stageRef.current;
    const wheel = (event) => {
      event.preventDefault();
      if (mode === "compare") return;
      const isTrackpad = Math.abs(event.deltaY) < 40 && event.deltaMode === 0;
      const factor = isTrackpad
        ? Math.pow(1.012, -event.deltaY)
        : Math.pow(1.22, event.deltaY < 0 ? 1 : -1);
      const cur = liveRef.current;
      const next = Math.max(1, Math.min(8, cur.zoom * factor));
      let nextX = cur.panX;
      let nextY = cur.panY;
      if (next <= 1.01) {
        nextX = 0;
        nextY = 0;
      } else if (isLight && stage) {
        const rect = stage.getBoundingClientRect();
        const cx = event.clientX - (rect.left + rect.width / 2);
        const cy = event.clientY - (rect.top + rect.height / 2);
        const ratio = next / cur.zoom;
        nextX = cx - (cx - cur.panX) * ratio;
        nextY = cy - (cy - cur.panY) * ratio;
      }
      if (!isWheeling) setIsWheeling(true);
      applyLiveTransform(next <= 1.01 ? 1 : next, nextX, nextY);
      clearTimeout(wheelTimer.current);
      wheelTimer.current = setTimeout(() => {
        setIsWheeling(false);
        setZoom(liveRef.current.zoom);
        setPan({ x: liveRef.current.panX, y: liveRef.current.panY });
      }, 120);
    };
    stage.addEventListener("wheel", wheel, { passive: false });
    return () => {
      stage.removeEventListener("wheel", wheel);
      clearTimeout(wheelTimer.current);
    };
  }, [mode, isLight, isWheeling]);
  const changeZoom = (value) => {
    const clamped = Math.max(1, Math.min(8, value));
    const nextX = clamped <= 1 ? 0 : liveRef.current.panX;
    const nextY = clamped <= 1 ? 0 : liveRef.current.panY;
    liveRef.current.zoom = clamped;
    liveRef.current.panX = nextX;
    liveRef.current.panY = nextY;
    setZoom(clamped);
    if (clamped <= 1) setPan({ x: 0, y: 0 });
  };
  return (
    <div
      className="image-viewer"
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-label={`Detail obrázku ${image.filename || ""}`}
    >
      <div
        className="viewer-stage"
        ref={stageRef}
        onClick={(event) => event.target === event.currentTarget && onClose()}
      >
        <div className="viewer-top-pill">
          <button type="button" onClick={onClose} title="Zpět do mřížky (Esc)">
            <ArrowLeft size={14} />
            <span>Zpět</span>
          </button>
          {index >= 0 && total > 0 && (
            <>
              <span className="viewer-pill-sep" />
              <span>{index + 1} / {total}</span>
            </>
          )}
          <span className="viewer-pill-sep" />
          <span className="viewer-pill-title">
            {image.source_name || settings.source_name || image.filename || "Výsledek"}
          </span>
        </div>
        <div className="viewer-toolbar">
          <IconButton
            label="Zmenšit"
            disabled={zoom <= 1 || mode === "compare"}
            onClick={() => changeZoom(zoom - 0.5)}
          >
            <ZoomOut />
          </IconButton>
          <input
            ref={zoomSliderRef}
            type="range"
            className="viewer-zoom-slider"
            aria-label="Přiblížení obrázku"
            min="100"
            max="800"
            step="5"
            disabled={mode === "compare"}
            value={Math.round(zoom * 100)}
            onChange={(event) => changeZoom(Number(event.target.value) / 100)}
          />
          <button ref={zoomLabelRef} onClick={() => changeZoom(1)}>
            {Math.round(zoom * 100)} %
          </button>
          <IconButton
            label="Zvětšit"
            disabled={zoom >= 8 || mode === "compare"}
            onClick={() => changeZoom(zoom + 0.5)}
          >
            <ZoomIn />
          </IconButton>
          <IconButton
            label="Přizpůsobit obrazovce"
            onClick={() => changeZoom(1)}
          >
            <Maximize2 />
          </IconButton>
          <button
            type="button"
            className={`viewer-inspector-toggle ${inspectorOpen ? "active" : ""}`}
            aria-label={inspectorOpen ? "Skrýt inspektor" : "Zobrazit inspektor"}
            title={inspectorOpen ? "Skrýt inspektor (I)" : "Zobrazit inspektor (I)"}
            onClick={() => setInspectorOpen((v) => !v)}
          >
            <PanelRight size={14} />
          </button>
        </div>
        {hasPrev && (
          <button
            className="viewer-nav previous"
            aria-label="Předchozí obrázek"
            onClick={() => onNavigate(-1)}
          >
            <ChevronLeft />
          </button>
        )}
        {hasNext && (
          <button
            className="viewer-nav next"
            aria-label="Další obrázek"
            onClick={() => onNavigate(1)}
          >
            <ChevronRight />
          </button>
        )}
        <div
          ref={pictureRef}
          className={`viewer-picture ${mode === "compare" && source ? "compare-picture" : ""} ${isDragging ? "is-dragging" : ""} ${isWheeling ? "is-wheeling" : ""} ${zoom >= 2 ? "is-pixelated" : ""}`}
          style={{
            transform: `translate3d(${zoom > 1 ? pan.x : 0}px, ${zoom > 1 ? pan.y : 0}px, 0) scale(${mode === "compare" ? 1 : zoom})`,
            cursor:
              mode === "compare" ? "default" : zoom > 1 ? (isDragging ? "grabbing" : "grab") : "zoom-out",
            touchAction: "none",
          }}
          onDoubleClick={() => {
            if (!isLight || mode === "compare") return;
            if (liveRef.current.zoom < 1.5) changeZoom(2);
            else changeZoom(1);
          }}
          onClick={() => { if (mode !== "compare" && liveRef.current.zoom <= 1 && !moved.current) onClose(); }}
          onPointerDown={(event) => {
            pointers.current.set(event.pointerId, {x: event.clientX, y: event.clientY});
            if (pointers.current.size === 2 && mode !== "compare") {
              const [a, b] = [...pointers.current.values()];
              pinch.current = {distance: Math.hypot(a.x - b.x, a.y - b.y), zoom: liveRef.current.zoom};
              drag.current = null;
              moved.current = true;
              return;
            }
            clickStart.current = {x: event.clientX, y: event.clientY};
            moved.current = false;
            if (liveRef.current.zoom <= 1 || mode === "compare") return;
            drag.current = {
              x: event.clientX - liveRef.current.panX,
              y: event.clientY - liveRef.current.panY,
            };
            setIsDragging(true);
            event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onPointerMove={(event) => {
            if (pointers.current.has(event.pointerId)) pointers.current.set(event.pointerId, {x: event.clientX, y: event.clientY});
            if (pinch.current && pointers.current.size === 2) {
              const [a, b] = [...pointers.current.values()];
              const next = Math.max(1, Math.min(8, pinch.current.zoom * Math.hypot(a.x - b.x, a.y - b.y) / (pinch.current.distance || 1)));
              applyLiveTransform(next, liveRef.current.panX, liveRef.current.panY);
              return;
            }
            if (clickStart.current && Math.hypot(event.clientX - clickStart.current.x, event.clientY - clickStart.current.y) > 4) moved.current = true;
            if (drag.current) {
              applyLiveTransform(
                liveRef.current.zoom,
                event.clientX - drag.current.x,
                event.clientY - drag.current.y,
              );
            }
          }}
          onPointerUp={(event) => {
            pointers.current.delete(event.pointerId);
            if (pointers.current.size < 2) pinch.current = null;
            clickStart.current = null;
            if (drag.current) {
              drag.current = null;
              setIsDragging(false);
              setZoom(liveRef.current.zoom);
              setPan({ x: liveRef.current.panX, y: liveRef.current.panY });
            }
          }}
          onPointerCancel={(event) => {
            pointers.current.delete(event.pointerId);
            pinch.current = null;
            clickStart.current = null;
            moved.current = true;
            drag.current = null;
            setIsDragging(false);
          }}
        >
          {hasDistinctThumb && !fullReady && (
            <img
              className="viewer-thumb-preview"
              src={thumbSrc}
              alt=""
              aria-hidden="true"
              draggable={false}
              decoding="sync"
              style={
                image.width && image.height
                  ? { aspectRatio: `${image.width} / ${image.height}` }
                  : undefined
              }
            />
          )}
          <RetryImage
            key={src}
            className={hasDistinctThumb ? `viewer-full-image ${fullReady ? "is-ready" : ""}` : undefined}
            src={src}
            alt="Zvětšený výsledek"
            draggable={false}
            decoding="async"
            fetchPriority="high"
            onLoad={() => setFullReady(true)}
          />
          {mode === "compare" && source && (
            <>
              <img
                className="comparison-source"
                src={sourceUrl(image)}
                alt="Původní vstup"
                style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
                draggable={false}
              />
              <div className="comparison-line" style={{ left: `${split}%` }}>
                <span>
                  <ChevronLeft size={13} />
                  <ChevronRight size={13} />
                </span>
              </div>
              <div className="comparison-labels">
                <span>VSTUP</span>
                <span>VÝSLEDEK</span>
              </div>
              <input
                className="comparison-slider"
                type="range"
                aria-label="Porovnání vstupu a výsledku"
                min="0"
                max="100"
                value={split}
                onChange={(event) => setSplit(Number(event.target.value))}
              />
            </>
          )}
        </div>
        <p className="viewer-help">
          {mode === "compare"
            ? "Posuvníkem porovnej původní vstup a výsledek"
            : "Kliknutí: zavřít · kolečko / dva prsty: zoom · tažení: posun · ← → obrázky"}
        </p>
      </div>
      <aside className={`viewer-details ${isLight && !inspectorOpen ? "collapsed" : ""}`}>
        <header>
          <div className="viewer-tabs">
            <button
              aria-pressed={mode === "details"}
              onClick={() => setMode("details")}
            >
              DETAILY
            </button>
            <button
              disabled={!source}
              aria-pressed={mode === "compare"}
              onClick={() => {
                setMode("compare");
                changeZoom(1);
              }}
            >
              POROVNAT
            </button>
          </div>
          <button
            ref={closeRef}
            className="icon-button"
            aria-label="Zavřít detail"
            onClick={onClose}
          >
            <X size={18} />
          </button>
        </header>
        <div className="viewer-details-content">
          <div className="detail-topline">
            <IconButton label="Stáhnout obrázek" onClick={onDownload}>
              <ArrowDownToLine />
            </IconButton>
            <time>{dateFor(image.created_at)}</time>
          </div>
          <h2>
            {image.source_name ||
              settings.source_name ||
              image.filename ||
              "Výsledek"}
          </h2>
          <div className="detail-tags">
            {[
              image.width && `${image.width} × ${image.height}`,
              settings.model_name || image.model_id || settings.model_id,
              image.lora_id && image.lora_id !== "none" ? image.lora_id : null,
            ]
              .filter(Boolean)
              .map((tag) => (
                <span key={tag}>{tag}</span>
              ))}
          </div>
          <div className="detail-section">
            <Label>PARAMETRY GENEROVÁNÍ</Label>
            {[
              ["Způsob tvorby", settings.generation_type === "atelier" ? ({noise: "Volná studie", subject: "Automatický námět", photo: "Foto → malba", archive: "Archiv → fúze"}[settings.atelier_mode]) : undefined],
              ["Námět", settings.subject_title],
              ["Zdrojový archiv", settings.archive_name],
              ["Denoise", settings.denoise],
              ["CFG", settings.cfg ?? settings.guidance_scale],
              ["Kroky", settings.steps],
              ["Skutečné kroky", settings.actual_steps],
              ["Režim", settings.render_mode],
              ["Vedení modelu", settings.conditioning_mode],
              ["Kroky dokreslení", settings.actual_detail_steps || undefined],
              ["Denoise dokreslení", settings.render_mode === "detail" ? settings.detail_strength : undefined],
              ["Rozvrh šumu", settings.schedule],
              ["Prompt", settings.prompt || undefined],
              ["Negativní prompt", settings.negative_prompt || undefined],
              ["Síla LoRA", settings.lora_strength],
              ["Sampler", settings.sampler],
              ["Seed", settings.seed],
              // Real server-measured GPU/wall seconds for this job, not an estimate.
              ["Čas na GPU", settings.worker_seconds ? duration(settings.worker_seconds) : undefined],
              ["Odhad ceny", settings.worker_seconds && (settings.gpu_hourly_usd || gpuHourlyUsd) ? `$${(settings.worker_seconds / 3600 * (settings.gpu_hourly_usd || gpuHourlyUsd)).toFixed(4)}` : undefined],
            ]
              .filter(([, value]) => value !== undefined && value !== null)
              .map(([key, value]) => (
                <div key={key} className="detail-value">
                  <span>{key}</span>
                  <strong>{String(value)}</strong>
                </div>
              ))}
          </div>
          {source && (
            <div className="detail-section">
              <Label>PŮVODNÍ VSTUP</Label>
              <button
                className="source-preview"
                onClick={() => setMode("compare")}
              >
                <img
                  src={sourceUrl(image)}
                  alt="Zdrojový obrázek"
                />
                <span>
                  <Columns2 size={14} />
                  Porovnat se vstupem
                </span>
              </button>
            </div>
          )}
        </div>
        {exportError && <p className="help-text" role="alert">{exportError}</p>}
        <footer>
          <button
            className="primary-button"
            disabled={image.context === "input"}
            onClick={onReuse}
          >
            <ImagePlus size={16} />
            <span className="cta-text">POUŽÍT JAKO VSTUP</span>
          </button>
          {onRepeat && image.settings && image.context !== "input" && (
            <button className="toolbar-button" onClick={onRepeat}>
              <Repeat size={14} />
              <span className="cta-text">{TEXT.repeat}</span>
            </button>
          )}
          <button className="toolbar-button" onClick={onDownload}>
            <ArrowDownToLine size={14} />
            <span className="cta-text">STÁHNOUT ORIGINÁL</span>
          </button>
          {image.id && image.url?.startsWith("/library/") && (
            <button className="toolbar-button" disabled={exporting} onClick={exportPrint}>
              <Printer size={14} />
              <span className="cta-text">{exporting ? "PŘIPRAVUJI EXPORT…" : TEXT.exportPrint}</span>
            </button>
          )}
        </footer>
      </aside>
    </div>
  );
}
