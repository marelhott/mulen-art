import React, { useEffect, useRef, useState } from "react";
import { Maximize2, Minus, Plus, X } from "lucide-react";
import { Label } from "./controls";
import { PROMPTS } from "../promptSet";
import { thumbFor } from "../shared";
import { buildImageUrl } from "../api";

// One contact sheet is drawn as a single 2K image: every prompt has its own numbered cell (the number is the prompt's place
// in the stored set, so number 3 is the same prompt on every sheet). Empty cells stay dark and show only their number.
const WIDTH = 2048;
const COLUMNS = 5;
const CELL = Math.floor(WIDTH / COLUMNS);
const HEIGHT = Math.ceil(PROMPTS.length / COLUMNS) * CELL;

function draw(canvas, cells, images, selectedId) {
  const context = canvas.getContext("2d");
  context.fillStyle = "#0b0c0a";
  context.fillRect(0, 0, WIDTH, HEIGHT);
  const byNumber = new Map(cells.map(cell => [cell.number, cell]));
  for (let number = 1; number <= PROMPTS.length; number += 1) {
    const x = ((number - 1) % COLUMNS) * CELL;
    const y = Math.floor((number - 1) / COLUMNS) * CELL;
    context.fillStyle = "#121610";
    context.fillRect(x + 4, y + 4, CELL - 8, CELL - 8);
    const cell = byNumber.get(number);
    const image = cell && images.get(cell.item.id);
    if (image) {
      const scale = Math.min((CELL - 8) / image.width, (CELL - 8) / image.height);
      const w = image.width * scale, h = image.height * scale;
      context.drawImage(image, x + (CELL - w) / 2, y + (CELL - h) / 2, w, h);
    }
    context.fillStyle = cell ? "rgba(11,12,10,0.82)" : "rgba(11,12,10,0.5)";
    context.fillRect(x + 4, y + 4, 92, 64);
    context.fillStyle = cell ? "#f2f4ec" : "#828877";
    context.font = "700 44px sans-serif";
    context.textBaseline = "middle";
    context.textAlign = "center";
    context.fillText(String(number), x + 50, y + 37);
    if (cell && cell.item.id === selectedId) {
      context.strokeStyle = "#a8bf8f";
      context.lineWidth = 8;
      context.strokeRect(x + 8, y + 8, CELL - 16, CELL - 16);
    }
  }
}

function cellAt(event, cells) {
  const rect = event.currentTarget.getBoundingClientRect();
  const column = Math.floor(((event.clientX - rect.left) / rect.width) * COLUMNS);
  const row = Math.floor(((event.clientY - rect.top) / rect.height) * (HEIGHT / CELL));
  const number = row * COLUMNS + column + 1;
  return cells.find(cell => cell.number === number) || null;
}

// The canvas itself; `images` are loaded once per sheet and shared with the zoomed copy.
function SheetCanvas({group, images, selectedId, onSelect, onOpen, style}) {
  const ref = useRef(null);
  useEffect(() => { if (ref.current) draw(ref.current, group.cells, images, selectedId); }, [group, images, selectedId]);
  return <canvas ref={ref} width={WIDTH} height={HEIGHT} style={style} role="img"
    aria-label={`Přehled ${group.source}, ${group.model}, ${group.cells.length} z ${PROMPTS.length} obrázků`}
    onClick={event => { const cell = cellAt(event, group.cells); if (cell) onSelect(cell.item); }}
    onDoubleClick={event => { const cell = cellAt(event, group.cells); if (cell) onOpen(cell.item); }} />;
}

function useSheetImages(group) {
  const [images, setImages] = useState(() => new Map());
  useEffect(() => {
    let cancelled = false;
    const loaded = new Map();
    for (const {item} of group.cells) {
      const image = new Image();
      image.onload = () => { if (!cancelled) { loaded.set(item.id, image); setImages(new Map(loaded)); } };
      image.src = buildImageUrl(thumbFor(item));
    }
    return () => { cancelled = true; };
  }, [group]);
  return images;
}

export function ContactSheet({group, selectedId, onSelect, onOpen}) {
  const images = useSheetImages(group);
  const [zoomOpen, setZoomOpen] = useState(false);
  const [zoom, setZoom] = useState(1.5);
  const [typed, setTyped] = useState("");
  useEffect(() => {
    if (!zoomOpen) return undefined;
    const onKey = event => { if (event.key === "Escape") setZoomOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [zoomOpen]);
  const pick = () => {
    const cell = group.cells.find(entry => entry.number === Number(typed));
    if (cell) { onSelect(cell.item); setTyped(""); }
  };
  return <section className="contact-sheet" aria-label={`Přehled ${group.source} · ${group.model}`}>
    <div className="sheet-bar">
      <div><Label>{group.source} · {group.model}</Label><span className="help-text">{group.cells.length} z {PROMPTS.length} promptů · klik vybere, dvojklik zvětší obrázek</span></div>
      <div className="sheet-actions">
        <label className="sheet-number"><span>Číslo</span>
          <input type="number" min="1" max={PROMPTS.length} value={typed} onChange={event => setTyped(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter") pick(); }} />
        </label>
        <button className="toolbar-button" onClick={pick} disabled={!typed}>Vybrat</button>
        <button className="toolbar-button" onClick={() => setZoomOpen(true)}><Maximize2 size={13} /> Zvětšit přehled</button>
      </div>
    </div>
    <SheetCanvas group={group} images={images} selectedId={selectedId} onSelect={onSelect} onOpen={onOpen} style={{width: "100%", display: "block"}} />
    {zoomOpen && <div className="sheet-overlay" role="dialog" aria-modal="true" aria-label={`Přehled ${group.source} · ${group.model}`}>
      <div className="sheet-overlay-bar">
        <strong>{group.source} · {group.model}</strong>
        <div className="sheet-actions">
          <button className="toolbar-button" aria-label="Oddálit" onClick={() => setZoom(value => Math.max(1, +(value - 0.5).toFixed(1)))}><Minus size={13} /></button>
          <span>{Math.round(zoom * 100)} %</span>
          <button className="toolbar-button" aria-label="Přiblížit" onClick={() => setZoom(value => Math.min(4, +(value + 0.5).toFixed(1)))}><Plus size={13} /></button>
          <button className="toolbar-button" aria-label="Zavřít přehled" onClick={() => setZoomOpen(false)}><X size={13} /> Zavřít</button>
        </div>
      </div>
      <div className="sheet-overlay-scroll">
        <SheetCanvas group={group} images={images} selectedId={selectedId} onSelect={onSelect} onOpen={item => { setZoomOpen(false); onOpen(item); }} style={{width: `${zoom * 100}%`, display: "block"}} />
      </div>
    </div>}
  </section>;
}
