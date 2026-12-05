import React, { useCallback, useEffect, useRef, useState } from "react";
import { BookmarkCheck, BookmarkPlus, Download, GitFork, Layers3, Maximize2, Minus, Plus, Upload, X } from "lucide-react";
import { API_URL, apiFetch, buildImageUrl, readJson } from "../api";
import { canUsePixelFinder, collect, dropTicket, newToken, openTicket, pickerUrl } from "../pixelFinder";
import { useModal } from "../useModal";
import { RetryImage } from "./RetryImage";
import {
  BREEDER_PENDING_KEY, BREEDER_STATE_KEY, DEFAULT_SETTINGS, MAX_PARENTS, TAKES,
  addRound, parentShares, requestBody, restoreState, withParent,
} from "../breederTools";

function readStored(storage, key) {
  try { return JSON.parse(window[storage].getItem(key) || "null"); } catch { return null; }
}
function writeStored(storage, key, value) {
  try {
    if (value === null) window[storage].removeItem(key);
    else window[storage].setItem(key, JSON.stringify(value));
  } catch { /* storage may be disabled */ }
}
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
function terminalError(message) {
  const error = new Error(message);
  error.terminal = true;
  return error;
}

async function waitForJob(jobId, onPhase, deadline, alive) {
  for (;;) {
    if (!alive()) throw new Error("");
    if (Date.now() > deadline) throw terminalError("Úloha běží příliš dlouho. Zkus to znovu.");
    let response;
    try { response = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}`, { cache: "no-store" }); }
    catch { onPhase("Spojení vypadlo, zkouším znovu"); await pause(5000); continue; }
    if (response.status === 404) throw terminalError("Úloha už není dostupná.");
    const job = await readJson(response, "Stav úlohy nelze načíst.");
    if (job.status === "completed") return job.result;
    if (job.status === "cancelled") throw terminalError("Zrušeno.");
    if (job.status === "failed") throw terminalError(job.error?.detail || "Generování selhalo. Zkus to znovu.");
    onPhase(job.status === "queued" ? "Čeká na grafickou kartu" : "Model pracuje");
    await pause(1500);
  }
}

const readAsBase64 = (file) => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(String(reader.result).split(",")[1]);
  reader.onerror = () => reject(new Error("Obrázek se nepodařilo načíst."));
  reader.readAsDataURL(file);
});

function Elapsed({ since }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const seconds = Math.max(0, Math.round((now - since) / 1000));
  return (
    <>
      <span className="breeder-elapsed">{seconds} s</span>
      {seconds >= 12 && <span className="help-text">Po pauze se grafická karta nejdřív spouští, to může trvat i přes minutu.</span>}
    </>
  );
}

function GenePicker({ genes, error, selected, onToggle, onClose }) {
  const ref = useRef(null);
  const [query, setQuery] = useState("");
  useModal(ref, true, onClose);
  const needle = query.trim().toLocaleLowerCase();
  const matches = genes.filter((gene) => gene.album.toLocaleLowerCase().includes(needle));
  return (
    <div className="breeder-backdrop" onClick={onClose}>
      <div ref={ref} className="breeder-dialog" role="dialog" aria-modal="true" aria-labelledby="gene-title" onClick={(event) => event.stopPropagation()}>
        <header>
          <div>
            <h2 id="gene-title">Posunout k albu</h2>
            <p>Gen posune obrazy směrem k tomu, co mají obrázky z alba společného. Je to odhad, ne přesná kopie stylu.</p>
          </div>
          <button type="button" className="icon-button" aria-label="Zavřít" onClick={onClose}><X size={16} /></button>
        </header>
        <input type="search" className="breeder-search" aria-label="Hledat album" placeholder="Hledat album" value={query} onChange={(event) => setQuery(event.target.value)} />
        {error && <p role="alert" className="breeder-error">{error}</p>}
        {!error && !matches.length && <p className="help-text">{genes.length ? "Žádné album neodpovídá hledání." : "Načítám alba…"}</p>}
        <div className="breeder-gene-grid">
          {matches.map((gene) => (
            <button type="button" key={gene.id} aria-pressed={selected.has(gene.id)} onClick={() => onToggle(gene.id)}>
              <img src={`data:image/jpeg;base64,${gene.thumbnail}`} alt="" loading="lazy" />
              <span>{gene.name}</span>
            </button>
          ))}
        </div>
        <footer>
          <span className="help-text">Vybráno: {selected.size}</span>
          <button type="button" className="primary-button" onClick={onClose}>Hotovo</button>
        </footer>
      </div>
    </div>
  );
}

function LargeView({ image, onUse, onClose }) {
  const ref = useRef(null);
  useModal(ref, true, onClose);
  return (
    <div className="breeder-backdrop" onClick={onClose}>
      <div ref={ref} className="breeder-large" role="dialog" aria-modal="true" aria-label="Zvětšený obraz" onClick={(event) => event.stopPropagation()}>
        <RetryImage src={buildImageUrl(image.url)} alt="Zvětšený obraz" />
        <button type="button" className="icon-button" aria-label="Zavřít" onClick={onClose}><X size={18} /></button>
        <div className="breeder-large-actions">
          <a href={buildImageUrl(image.url)} download={`${image.id}.png`}><Download size={15} aria-hidden="true" /> Stáhnout</a>
          <button type="button" onClick={() => { onClose(); onUse(image); }}><Layers3 size={15} aria-hidden="true" /> Použít ve Vari</button>
        </div>
        <p className="help-text">Model kreslí v rozlišení 256 × 256 px.</p>
      </div>
    </div>
  );
}

export function Breeder({ active, inputItems = [], savedIds, onSave, onUseImage, onStatusChange, onComplete }) {
  const [initial] = useState(() => restoreState(readStored("localStorage", BREEDER_STATE_KEY)));
  const [settings, setSettings] = useState(initial.settings);
  const [rounds, setRounds] = useState(initial.rounds);
  const [currentKey, setCurrentKey] = useState(initial.currentKey);
  const [job, setJob] = useState(null); // {id, operation, phase, since, count}
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [genes, setGenes] = useState([]);
  const [geneError, setGeneError] = useState("");
  const [picking, setPicking] = useState(false);
  const [enlarged, setEnlarged] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [pickingPhotos, setPickingPhotos] = useState(false);
  const pickerRef = useRef(null);
  const fileInputRef = useRef(null);
  const addFileRef = useRef(null);
  const stopPhotoPick = () => {
    const current = pickerRef.current;
    pickerRef.current = null;
    setPickingPhotos(false);
    if (!current) return;
    current.controller.abort();
    if (current.token) dropTicket(current.token);
  };
  useEffect(() => () => pickerRef.current?.controller.abort(), []);
  async function pickFromPixelFinder() {
    if (!canUsePixelFinder()) { fileInputRef.current?.click(); return; }
    stopPhotoPick();
    const token = newToken();
    const mine = { controller: new AbortController(), token };
    pickerRef.current = mine;
    setPickingPhotos(true);
    try {
      window.location.href = pickerUrl(API_URL || window.location.origin, token);
      await openTicket(token);
      if (pickerRef.current !== mine) { dropTicket(token); return; }
      const files = await collect(token, mine.controller.signal);
      if (pickerRef.current !== mine) return;
      if (files?.length) addFileRef.current?.(files[0]);
    } catch (err) {
      if (pickerRef.current !== mine) return;
      setError(err.message);
    }
    stopPhotoPick();
  }
  const [cancelling, setCancelling] = useState(false);
  const running = useRef(false);
  const alive = useRef(true);
  const closePicker = useCallback(() => setPicking(false), []);
  const closeLarge = useCallback(() => setEnlarged(null), []);

  const round = rounds.find((item) => item.key === currentKey) || rounds.at(-1);
  const busy = Boolean(job);
  const full = settings.parents.length >= MAX_PARENTS;
  const shares = parentShares(settings.parents);
  const update = (patch) => setSettings((current) => ({ ...current, ...patch }));
  const updateParent = (id, patch) => setSettings((current) => ({ ...current, parents: current.parents.map((parent) => parent.id === id ? { ...parent, ...patch } : parent) }));
  const updateGene = (id, strength) => setSettings((current) => ({ ...current, genes: current.genes.map((gene) => gene.id === id ? { ...gene, strength: Math.max(-2, Math.min(2, Math.round(strength * 10) / 10)) } : gene) }));

  const phase = job?.phase || "";
  useEffect(() => { onStatusChange(phase); }, [phase, onStatusChange]);
  useEffect(() => { writeStored("localStorage", BREEDER_STATE_KEY, { settings, rounds, currentKey }); }, [settings, rounds, currentKey]);

  // Album thumbnails are large, so they are fetched only once the tab is opened.
  const wantsGenes = active && !genes.length;
  useEffect(() => {
    if (!wantsGenes) return undefined;
    let current = true;
    setGeneError("");
    apiFetch("/api/breeder/genes").then((response) => readJson(response, "Alba se nepodařilo načíst.")).then((data) => {
      if (current) setGenes(Array.isArray(data.genes) ? data.genes : []);
    }).catch((reason) => { if (current) setGeneError(reason.message); });
    return () => { current = false; };
  }, [wantsGenes]);

  function applyResult(result, pending) {
    if (pending.operation === "project") {
      if (!result?.id || !result?.url) throw new Error("Server nevrátil převedený obrázek.");
      setSettings((current) => withParent(current, { id: result.id, url: result.url, source: pending.source }));
      setNotice("Obrázek je mezi rodiči. Takhle ho vidí model.");
    } else {
      const images = (result?.images || []).filter((image) => image?.id && image?.url).map(({ id, url }) => ({ id, url }));
      if (!images.length) throw new Error("Server nevrátil žádné obrazy.");
      const key = pending.jobId;
      setRounds((current) => addRound(current, { key, images, settings: pending.settings }));
      setCurrentKey(key);
    }
    Promise.resolve(onComplete?.()).catch(() => {});
  }

  async function follow(pending) {
    setJob({ id: pending.jobId, operation: pending.operation, phase: "Čeká na grafickou kartu", since: pending.since, count: pending.count });
    const result = await waitForJob(pending.jobId,
      (next) => setJob((current) => current && { ...current, phase: next }), pending.deadline, () => alive.current);
    writeStored("sessionStorage", BREEDER_PENDING_KEY, null);
    applyResult(result, pending);
  }

  async function run(operation, endpoint, body, extra) {
    if (running.current) return;
    running.current = true;
    setError("");
    setNotice("");
    const since = Date.now();
    setJob({ id: "", operation, phase: "Odesílám zadání", since, count: extra.count });
    try {
      const response = await apiFetch(endpoint, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      const { job_id: jobId } = await readJson(response, "Zadání se nepodařilo odeslat.");
      const pending = { ...extra, operation, jobId, since, deadline: since + 4 * 60 * 60 * 1000 };
      writeStored("sessionStorage", BREEDER_PENDING_KEY, pending);
      await follow(pending);
    } catch (reason) {
      if (reason.terminal) writeStored("sessionStorage", BREEDER_PENDING_KEY, null);
      if (reason.message) setError(reason.message);
    } finally {
      running.current = false;
      setJob(null);
    }
  }

  function generate(next = settings) {
    return run("generate", "/api/breeder/generate", requestBody(next), { settings: next, count: next.count });
  }

  function breedFrom(image) {
    const next = { ...settings, parents: [{ id: image.id, url: image.url, weight: 1, take: "all" }] };
    setSettings(next);
    generate(next);
  }

  async function addFile(file) {
    if (!file || full || busy) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type)) { setError("Použij obrázek PNG, JPEG nebo WebP."); return; }
    if (file.size > 8_000_000) { setError("Obrázek může mít nejvýše 8 MB."); return; }
    let image;
    try { image = await readAsBase64(file); }
    catch (reason) { setError(reason.message); return; }
    run("project", "/api/breeder/project", { image_base64: image }, { source: file.name, count: 1 });
  }

  async function cancel() {
    if (!job?.id || cancelling) return;
    setCancelling(true);
    try { await readJson(await apiFetch(`/api/jobs/${encodeURIComponent(job.id)}/cancel`, { method: "POST" }), "Úlohu se nepodařilo zrušit."); }
    catch (reason) { setError(reason.message); }
    finally { setCancelling(false); }
  }

  // A job that was running when the page reloaded is picked up again.
  useEffect(() => {
    alive.current = true;
    const pending = readStored("sessionStorage", BREEDER_PENDING_KEY);
    if (pending?.jobId && pending.deadline > Date.now() && !running.current) {
      running.current = true;
      follow(pending).catch((reason) => {
        if (reason.terminal) writeStored("sessionStorage", BREEDER_PENDING_KEY, null);
        if (reason.message) setError(reason.message);
      }).finally(() => { running.current = false; setJob(null); });
    }
    return () => { alive.current = false; running.current = false; };
  }, []);

  async function save(image) {
    try { await onSave(image.id); }
    catch (reason) { setError(reason.message); }
  }
  async function toVari(image) {
    try { await onUseImage(image); }
    catch (reason) { setError(reason.message || "Obrázek se nepodařilo použít."); }
  }
  // Looking at an earlier round keeps the current parents, so its images can be crossed with them.
  function openRound(item) {
    setCurrentKey(item.key);
    setNotice("");
  }
  function restoreRoundSettings() {
    setSettings(round.settings);
    setNotice(`Nastavení je zpátky tak, jak vzniklo kolo ${round.number}.`);
  }

  const generateLabel = settings.parents.length
    ? (settings.count === 1 ? "Vytvořit potomka" : "Vytvořit 4 potomky")
    : (settings.count === 1 ? "Vytvořit náhodný obraz" : "Vytvořit 4 náhodné obrazy");
  const tileCount = busy && job.operation === "generate" ? job.count : round?.images.length || 0;
  const geneById = new Map(genes.map((gene) => [gene.id, gene]));

  addFileRef.current = addFile;
  return (
    <>
      <aside className="breeder-panel" aria-label="Nastavení Breederu">
        <div className="breeder-action">
          <button type="button" className="primary-button generate" disabled={busy} onClick={() => generate()}>
            {busy ? (job.operation === "project" ? "Převádím obrázek…" : "Vytvářím…") : generateLabel}
          </button>
          <div className="breeder-count segmented" role="group" aria-label="Počet obrazů v kole">
            {[4, 1].map((count) => <button type="button" key={count} aria-pressed={settings.count === count} onClick={() => update({ count })}>{count === 4 ? "4 obrazy" : "1 obraz"}</button>)}
          </div>
        </div>

        <section className="breeder-section">
          <div className="breeder-heading">
            <h2>Rodiče</h2>
            {settings.parents.length > 0 && <button type="button" className="breeder-link" onClick={() => update({ parents: [] })}>Odebrat všechny</button>}
          </div>
          {settings.parents.map((parent, index) => (
            <article className="breeder-parent" key={parent.id}>
              <button type="button" className="breeder-thumb" aria-label={`Zvětšit rodiče ${index + 1}`} onClick={() => setEnlarged(parent)}>
                <RetryImage src={buildImageUrl(parent.url)} alt="" />
              </button>
              <label>
                <span>Převzít</span>
                <select aria-label={`Co převzít z rodiče ${index + 1}`} value={parent.take} onChange={(event) => updateParent(parent.id, { take: event.target.value })}>
                  {TAKES.map((take) => <option key={take.id} value={take.id}>{take.name}</option>)}
                </select>
              </label>
              <button type="button" className="icon-button" aria-label={`Odebrat rodiče ${index + 1}`} onClick={() => setSettings((current) => ({ ...current, parents: current.parents.filter((item) => item.id !== parent.id) }))}><X size={14} /></button>
              {settings.parents.length > 1 && (
                <div className="breeder-share">
                  <input type="range" min="0" max="1" step="0.05" value={parent.weight} aria-label={`Vliv rodiče ${index + 1}`} onChange={(event) => updateParent(parent.id, { weight: Number(event.target.value) })} />
                  <output title="Podíl mezi rodiči, kteří dávají totéž">{shares[index]}</output>
                </div>
              )}
            </article>
          ))}
          {!full && (
            <div className="breeder-upload-wrap">
              <div
                className={`breeder-drop ${dragging ? "over" : ""} ${busy ? "disabled" : ""}`}
                role="button"
                tabIndex={busy ? -1 : 0}
                onClick={() => !busy && (canUsePixelFinder() ? pickFromPixelFinder() : fileInputRef.current?.click())}
                onKeyDown={(event) => {
                  if (!busy && ["Enter", " "].includes(event.key)) {
                    event.preventDefault();
                    canUsePixelFinder() ? pickFromPixelFinder() : fileInputRef.current?.click();
                  }
                }}
                onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => { event.preventDefault(); setDragging(false); addFile(event.dataTransfer.files?.[0]); }}
              >
                <Upload size={15} aria-hidden="true" />
                <span>
                  {canUsePixelFinder() ? "Přidat obrázek z Fotek" : "Přidat vlastní obrázek"}
                  <small>Použije se čtverec ze středu. Převod trvá asi půl minuty.</small>
                </span>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  disabled={busy}
                  onChange={(event) => { const file = event.target.files?.[0]; event.target.value = ""; addFile(file); }}
                />
              </div>
              {pickingPhotos && (
                <div className="picker-wait" role="status">
                  <p>Vyber v okně PixelFinderu.</p>
                  <button type="button" onClick={stopPhotoPick}>Zrušit čekání</button>
                </div>
              )}
              {canUsePixelFinder() && (
                <div className="input-sources">
                  <button type="button" disabled={busy} onClick={pickFromPixelFinder}>Z Fotek</button>
                  <button type="button" disabled={busy} onClick={() => { stopPhotoPick(); fileInputRef.current?.click(); }}>Ze souborů</button>
                </div>
              )}
            </div>
          )}
          {full && <p className="help-text">Nejvýš {MAX_PARENTS} rodičů.</p>}
          {!full && inputItems.length > 0 && (
            <div className="breeder-inputs">
              <span className="help-text">Ze vstupů studia</span>
              {inputItems.map((item) => <button type="button" key={item.id} disabled={busy} onClick={() => addFile(item.file)} aria-label={`Přidat ${item.file.name} jako rodiče`} title={item.file.name}><img src={item.url} alt="" /></button>)}
            </div>
          )}
        </section>

        <section className="breeder-section">
          <div className="breeder-heading">
            <h2 id="variation-label">Odchylka od rodičů</h2>
            <output>{Math.round(settings.variation * 100)} %</output>
          </div>
          <input type="range" min="0" max="1" step="0.05" value={settings.variation} disabled={!settings.parents.length} aria-labelledby="variation-label" onChange={(event) => update({ variation: Number(event.target.value) })} />
          <div className="breeder-scale" aria-hidden="true"><span>jako rodič</span><span>úplně jinam</span></div>
          {!settings.parents.length && <p className="help-text">Bez rodičů vzniká pokaždé nový obraz.</p>}
        </section>

        <section className="breeder-section">
          <div className="breeder-heading">
            <h2>Posun k albu</h2>
            <button type="button" className="breeder-link" onClick={() => setPicking(true)}><Plus size={13} aria-hidden="true" /> Přidat gen</button>
          </div>
          {!settings.genes.length && <p className="help-text">Geny přitáhnou obrazy k povaze některého z tvých alb.</p>}
          {settings.genes.map((selected) => {
            const gene = geneById.get(selected.id);
            const name = gene?.name || selected.id.split("/").at(-1);
            return (
              <div className="breeder-gene" key={selected.id}>
                {gene ? <img src={`data:image/jpeg;base64,${gene.thumbnail}`} alt="" /> : <span />}
                <span className="breeder-gene-name">{name}</span>
                <output>{selected.strength > 0 ? "+" : ""}{selected.strength.toFixed(1)}</output>
                <button type="button" className="icon-button" aria-label={`Odebrat gen ${name}`} onClick={() => update({ genes: settings.genes.filter((item) => item.id !== selected.id) })}><X size={14} /></button>
                <div className="breeder-gene-slider">
                  <button type="button" aria-label={`${name}: méně`} onClick={() => updateGene(selected.id, selected.strength - 0.2)}><Minus size={12} /></button>
                  <input type="range" min="-2" max="2" step="0.1" value={selected.strength} aria-label={`Síla genu ${name}`} onChange={(event) => updateGene(selected.id, Number(event.target.value))} />
                  <button type="button" aria-label={`${name}: více`} onClick={() => updateGene(selected.id, selected.strength + 0.2)}><Plus size={12} /></button>
                </div>
              </div>
            );
          })}
        </section>

        <button type="button" className="breeder-link breeder-reset" disabled={busy} onClick={() => { setSettings(DEFAULT_SETTINGS); setNotice(""); setError(""); }}>Vrátit výchozí nastavení</button>
      </aside>

      <main className="breeder-stage">
        <h1 className="visually-hidden">Breeder</h1>
        <div className="breeder-messages">
          {busy && (
            <div className="breeder-progressline">
              <span role="status">{job.phase}</span>
              <Elapsed since={job.since} />
              {job.id && <button type="button" className="breeder-link" disabled={cancelling} onClick={cancel}>{cancelling ? "Ruším…" : "Zrušit"}</button>}
            </div>
          )}
          {error && <p role="alert" className="breeder-error">{error} <button type="button" className="breeder-link" onClick={() => setError("")}>Zavřít</button></p>}
          {!busy && !error && notice && <p role="status" className="help-text">{notice}</p>}
        </div>

        {tileCount ? (
          <div className={`breeder-grid ${tileCount === 1 ? "single" : ""}`}>
            {Array.from({ length: tileCount }, (_, index) => {
              const image = busy && job.operation === "generate" ? null : round?.images[index];
              if (!image) return <div className="breeder-tile loading" key={`wait-${index}`} aria-hidden="true"><div /></div>;
              const saved = savedIds.has(image.id);
              const isParent = settings.parents.some((parent) => parent.id === image.id);
              return (
                <figure className="breeder-tile" key={image.id}>
                  <button type="button" className="breeder-picture" onClick={() => setEnlarged(image)} aria-label={`Zvětšit obraz ${index + 1}`}>
                    <RetryImage src={buildImageUrl(image.url)} alt={`Obraz ${index + 1}`} />
                    <Maximize2 size={14} aria-hidden="true" />
                  </button>
                  <figcaption>
                    <button type="button" className="breeder-breed" disabled={busy} onClick={() => breedFrom(image)} title="Nahradí rodiče tímto obrazem a hned vytvoří další kolo">
                      <GitFork size={14} aria-hidden="true" /> Dál z tohoto
                    </button>
                    <button type="button" className="icon-button" disabled={full || isParent} aria-label={isParent ? "Už je mezi rodiči" : "Přidat k rodičům"} title={isParent ? "Už je mezi rodiči" : "Přidat k rodičům (křížení)"} onClick={() => setSettings((current) => withParent(current, image))}><Plus size={15} /></button>
                    <button type="button" className={`icon-button ${saved ? "on" : ""}`} disabled={saved} aria-label={saved ? "Uloženo v Knihovně" : "Uložit do Knihovny"} title={saved ? "Uloženo v Knihovně" : "Uložit do Knihovny"} onClick={() => save(image)}>{saved ? <BookmarkCheck size={15} /> : <BookmarkPlus size={15} />}</button>
                  </figcaption>
                </figure>
              );
            })}
          </div>
        ) : (
          <div className="breeder-empty">
            <h2>Začni náhodou, pokračuj výběrem</h2>
            <p>Nech model nakreslit čtyři obrazy. U toho, který tě zaujme, stiskni <strong>Dál z tohoto</strong>. Nebo vlevo přidej vlastní obrázek.</p>
            <button type="button" className="primary-button" disabled={busy} onClick={() => generate()}>{generateLabel}</button>
          </div>
        )}

        {rounds.length > 0 && (
          <section className="breeder-lineage" aria-label="Předchozí kola">
            <div className="breeder-heading">
              <h2>Kola</h2>
              {round && <button type="button" className="breeder-link breeder-restore" disabled={busy} onClick={restoreRoundSettings}>Vrátit nastavení kola {round.number}</button>}
              <button type="button" className="breeder-link" disabled={busy} onClick={() => { setRounds([]); setCurrentKey(""); setNotice("Seznam kol je prázdný. Uložené obrazy zůstaly v Knihovně."); }}>Vyčistit</button>
            </div>
            <ol ref={(node) => { if (node) node.scrollLeft = node.scrollWidth; }} key={rounds.at(-1).key}>
              {rounds.map((item, index) => (
                <li key={item.key}>
                  <button type="button" disabled={busy} aria-current={item.key === round?.key ? "true" : undefined} aria-label={`Kolo ${item.number}`} onClick={() => openRound(item)}>
                    <span className={item.images.length === 1 ? "single" : ""}>{item.images.map((image) => <RetryImage key={image.id} src={buildImageUrl(image.url)} alt="" loading={index < rounds.length - 8 ? "lazy" : undefined} />)}</span>
                    <small>{item.number}</small>
                  </button>
                </li>
              ))}
            </ol>
          </section>
        )}
      </main>

      {active && picking && <GenePicker genes={genes} error={geneError} selected={new Set(settings.genes.map((gene) => gene.id))} onClose={closePicker}
        onToggle={(id) => setSettings((current) => ({ ...current, genes: current.genes.some((gene) => gene.id === id) ? current.genes.filter((gene) => gene.id !== id) : [...current.genes, { id, strength: 1 }] }))} />}
      {active && enlarged && <LargeView image={enlarged} onUse={toVari} onClose={closeLarge} />}
    </>
  );
}
