import React, { useState } from "react";
import { Check, Info, Maximize2, ScrollText } from "lucide-react";
import { Label } from "./controls";
import { ModelPicker } from "./Nano";
import { activePrompts, forPromptTab, pickPrompts, promptNumber, promptOf } from "../promptSet";
import { thumbFor } from "../shared";
import { buildImageUrl } from "../api";
import { usableModels } from "../nanoTools";

// Left panel of the Reduce tab: inputs, the stored prompts to tick (each with an example of what it did in the tests), generate.
export function PromptControls({value, update, marks, scores, examples, onOpenExample, peek, models, inputCount, generating, onGenerate, inputBlock, showModels = true, isLight = false}) {
  const [inspectId, setInspectId] = useState(null);
  const available = models.filter(forPromptTab);
  const picked = usableModels(value.models, available).length;
  const active = activePrompts(marks);
  const selected = new Set(value.selected || []);
  const count = pickPrompts(marks, value.selected).length;
  const total = inputCount * picked * count;
  const toggle = id => update({selected: selected.has(id) ? [...selected].filter(entry => entry !== id) : [...selected, id]});
  const hint = !inputCount ? "Přidej jeden nebo víc obrázků." : !picked ? "Vyber alespoň jeden model." : !count ? "Zaškrtni aspoň jeden prompt." : `${inputCount} × ${picked} × ${count} = ${total} obrázků`;
  const inspected = inspectId ? active.find(item => item.id === inspectId) : null;
  return <>
    <button className="primary-button generate" disabled={!inputCount || !picked || !count} onClick={onGenerate}>
      <ScrollText size={16} /><span className="cta-text">{generating ? "PŘIDAT DO FRONTY" : "GENEROVAT"}</span>
    </button>
    <span className="help-text" aria-live="polite">{hint}</span>
    {inputBlock}
    <div className="control-block prompt-pick">
      <div className="label-row"><Label>PROMPTY</Label><span>{count} z {active.length}</span></div>
      <div className="segmented" role="group" aria-label="Rychlý výběr promptů">
        <button onClick={() => update({selected: active.map(item => item.id)})}>Všechny</button>
        <button onClick={() => update({selected: active.filter(item => marks?.prompts?.[item.id] === "proven").map(item => item.id)})}>Osvědčené</button>
        <button onClick={() => update({selected: []})}>Žádný</button>
      </div>
      {isLight ? (
        <>
          <div className="prompt-swatch-grid" role="group" aria-label="Výběr promptů">
            {active.map(item => {
              const example = examples?.[item.id];
              const score = scores?.[item.id];
              const proven = marks?.prompts?.[item.id] === "proven";
              const isOn = selected.has(item.id);
              return (
                <div
                  key={item.id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isOn}
                  className={`prompt-swatch ${isOn ? "on" : ""} ${inspectId === item.id ? "inspecting" : ""}`}
                  title={`${promptNumber(item.id)} ${item.id}${score ? ` · ${score.good}× dobrý, ${score.bad}× mimo` : ""} — klik vybere, dvojklik zvětší ukázku`}
                  onClick={() => toggle(item.id)}
                  onDoubleClick={() => example && onOpenExample(example)}
                  onKeyDown={(e) => {
                    if (e.key === " " || e.key === "Enter") { e.preventDefault(); toggle(item.id); }
                  }}
                >
                  {example ? (
                    <img src={buildImageUrl(thumbFor(example))} loading="lazy" decoding="async" alt="" />
                  ) : (
                    <span className="prompt-swatch-empty">{item.id}</span>
                  )}
                  <span className="prompt-swatch-id">
                    <b>{promptNumber(item.id)}</b> {item.id}
                  </span>
                  {isOn && (
                    <span className="prompt-swatch-check" aria-hidden="true">
                      <Check size={11} strokeWidth={2.8} />
                    </span>
                  )}
                  {(proven || (score && score.good > 0)) && (
                    <span className={`prompt-swatch-score ${proven ? "proven" : ""}`}>
                      {score?.good || 0}×
                    </span>
                  )}
                  <button
                    type="button"
                    className="prompt-swatch-info"
                    aria-label={`Zobrazit text promptu ${item.id}`}
                    onClick={(e) => { e.stopPropagation(); setInspectId(cur => cur === item.id ? null : item.id); }}
                  >
                    <Info size={11} />
                  </button>
                </div>
              );
            })}
          </div>
          {inspected && (
            <div className="prompt-inspect-card">
              <div className="prompt-inspect-head">
                <strong>{promptNumber(inspected.id)} · {inspected.id}</strong>
                <span>
                  {scores?.[inspected.id] ? `${scores[inspected.id].good}× dobrý, ${scores[inspected.id].bad}× mimo` : "bez hodnocení"}
                </span>
                {examples?.[inspected.id] && (
                  <button type="button" className="prompt-inspect-open" onClick={() => onOpenExample(examples[inspected.id])} title="Zvětšit ukázku">
                    <Maximize2 size={11} />
                  </button>
                )}
              </div>
              <p>{inspected.text.replace(" Output one image.", "")}</p>
            </div>
          )}
        </>
      ) : (
        <ul className="prompt-pick-list">
          {active.map(item => {
            const example = examples?.[item.id];
            const score = scores?.[item.id];
            const proven = marks?.prompts?.[item.id] === "proven";
            return <li key={item.id} className={selected.has(item.id) ? "on" : ""}>
              {example
                ? <button className="prompt-thumb" onClick={() => onOpenExample(example)} aria-label={`Zvětšit ukázku promptu ${promptNumber(item.id)}`}>
                  <img src={buildImageUrl(thumbFor(example))} loading="lazy" alt="" />
                </button>
                : <span className="prompt-thumb empty">bez ukázky</span>}
              <div className="prompt-pick-body">
                <label>
                  <input type="checkbox" checked={selected.has(item.id)} onChange={() => toggle(item.id)} />
                  <strong>{promptNumber(item.id)}</strong> <span>{item.id}{proven ? " · osvědčený" : ""}</span>
                </label>
                <small>{score ? `${score.good}× dobrý, ${score.bad}× mimo` : "zatím bez hodnocení"}</small>
              </div>
              <details><summary>Text</summary><p>{item.text.replace(" Output one image.", "")}</p></details>
            </li>;
          })}
        </ul>
      )}
    </div>
    {showModels && <ModelPicker models={available} value={value.models} update={update} />}
    <p className="help-text">Každý zaškrtnutý prompt dá samostatný obrázek ve 2K. Klikni na obrázek ve výsledcích a uvidíš tady jeho prompt, dvojklik obrázek zvětší.</p>
    {peek}
  </>;
}

// Left panel of the Prompt tab: the prompt behind the clicked image (it stays until another one is clicked),
// with a rating for this image and the state of the prompt itself.
export function PromptPeek({item, modelName, marks, score, onRate, onState, onDelete}) {
  const info = promptOf(item);
  const rating = item ? marks?.ratings?.[item.id] : null;
  const state = info?.id ? marks?.prompts?.[info.id] : null;
  const toggle = value => onRate(item.id, rating === value ? null : value);
  const set = value => onState(info.id, state === value ? null : value);
  return <section className="control-block prompt-peek" aria-label="Prompt obrázku">
    <div className="label-row"><Label>PROMPT OBRÁZKU</Label>{info?.id && <span>{info.id}{state === "proven" ? " · osvědčený" : state === "excluded" ? " · vyřazený" : ""}</span>}</div>
    {info
      ? <>
        {modelName && <span className="help-text">{modelName}</span>}
        <p className="prompt-peek-text" tabIndex={0}>{info.text}</p>
        <div className="segmented" role="group" aria-label="Hodnocení obrázku">
          <button aria-pressed={rating === "good"} onClick={() => toggle("good")}>Dobrý, do knihovny</button>
          <button aria-pressed={rating === "bad"} onClick={() => toggle("bad")}>Mimo</button>
        </div>
        {!info.id && <div className="segmented" role="group" aria-label="Smazání obrázku"><button onClick={() => onDelete(item)}>Smazat obrázek</button></div>}
        {info.id && <>
          <span className="help-text" aria-live="polite">{score ? `Tenhle prompt: ${score.good}× dobrý, ${score.bad}× mimo, na ${score.photos} ${score.photos === 1 ? "fotce" : "fotkách"}` : "Tenhle prompt zatím nemá žádné hodnocení."}</span>
          {state === "excluded"
            ? <div className="segmented" role="group" aria-label="Vyřazený prompt">
              <button onClick={() => onDelete(item)}>Smazat obrázek</button>
              <button onClick={() => set("excluded")}>Vrátit do sady</button>
            </div>
            : <div className="segmented" role="group" aria-label="Stav promptu">
              <button aria-pressed={state === "proven"} onClick={() => set("proven")}>Osvědčený</button>
              <button onClick={() => set("excluded")}>Vyřadit a smazat obrázek</button>
            </div>}
          {state === "excluded" && <span className="help-text">Vyřazený prompt se už nespouští. Obrázky z něj, které zůstaly, smažeš tlačítkem výše.</span>}
        </>}
      </>
      : <span className="help-text">{item ? "Tenhle obrázek vznikl bez vlastního promptu." : "Klikni na obrázek (dvojklik ho zvětší) a uvidíš prompt, ze kterého vznikl."}</span>}
  </section>;
}
