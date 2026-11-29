import React, {useState} from "react";
import {Dna, X} from "lucide-react";
import {BREEDER_CHAOS, BREEDER_GROUPS, BREEDER_MAX_CLASSES, BREEDER_MAX_PER_CLASS, breederTotal, className, searchClasses, toggleClass} from "../breederTools";
import {Label, Range} from "./controls";

export function BreederControls({value: b, update, inputCount, generating, onGenerate, inputBlock}) {
  const [query, setQuery] = useState("");
  const free = b.mode === "free";
  const total = breederTotal(b, inputCount);
  const full = b.classes.length >= BREEDER_MAX_CLASSES;
  const found = searchClasses(query);
  const chip = (index, label = className(index)) => {
    const on = b.classes.includes(index);
    return <button type="button" key={index} aria-pressed={on} disabled={!on && full} onClick={() => update({classes: toggleClass(b.classes, index)})}>{label}</button>;
  };
  return <>
    <button className="primary-button generate" disabled={!inputCount || !total} onClick={onGenerate}>
      <Dna size={16} />{generating ? "PŘIDAT DO FRONTY" : "KŘÍŽIT"}
    </button>
    {inputBlock}
    <div className="control-block">
      <Label>{free ? "POČET NA OBRÁZEK" : "POČET NA OBRÁZEK A KATEGORII"}</Label>
      <div className="segmented" role="group" aria-label="Počet obrazů">
        {Array.from({length: BREEDER_MAX_PER_CLASS}, (_, i) => i + 1).map(n =>
          <button key={n} aria-pressed={b.count === n} onClick={() => update({count: n})}>{n}</button>)}
      </div>
      <span className="help-text">{!inputCount ? "Přidej obrázek, který se má proměnit." : !total ? "Vyber aspoň jednu kategorii." : `Vznikne ${total} obrazů. Model vidí jen prostřední čtverec předlohy a tvoří 256 × 256 px.`}</span>
    </div>
    <div className="control-block">
      <Label>CÍL PROMĚNY</Label>
      <div className="segmented" role="group" aria-label="Cíl proměny">
        <button aria-pressed={!free} onClick={() => update({mode: "class"})}>Do kategorie</button>
        <button aria-pressed={free} onClick={() => update({mode: "free"})}>Jen příbuzné</button>
      </div>
      <span className="help-text">{free ? "Model sám vytvoří obrazy příbuzné předloze. Výsledek se od ní může hodně vzdálit." : "Předloha dá hlavně barvy, povrchy a část tvarů, kategorie určí, čím se stanou."}</span>
    </div>
    {!free && <div className="control-block breeder-classes">
      <div className="label-row"><Label>KATEGORIE</Label><span>{b.classes.length} / {BREEDER_MAX_CLASSES}</span></div>
      {b.classes.length > 0 && <ul className="breeder-picked" aria-label="Vybrané kategorie">
        {b.classes.map(index => <li key={index}><button type="button" aria-label={`Odebrat ${className(index)}`} onClick={() => update({classes: toggleClass(b.classes, index)})}>{className(index)}<X size={11} aria-hidden="true" /></button></li>)}
      </ul>}
      <input type="search" aria-label="Hledat v 1000 kategoriích" placeholder="Hledat v 1000 kategoriích (anglicky)" value={query} onChange={event => setQuery(event.target.value)} />
      {query.trim().length >= 2 ? <div className="breeder-chips" role="group" aria-label="Nalezené kategorie" aria-live="polite">
        {found.map(index => chip(index))}
        {!found.length && <span className="help-text">Nic nenalezeno. Zkus anglický název, třeba „lighthouse“ nebo „beacon“.</span>}
      </div> : BREEDER_GROUPS.map(group => <div key={group.name}>
        <span className="breeder-group">{group.name}</span>
        <div className="breeder-chips" role="group" aria-label={group.name}>{group.items.map(([index, label]) => chip(index, label))}</div>
      </div>)}
      {full && <span className="help-text">Nejvýš {BREEDER_MAX_CLASSES} kategorií najednou. Pro další některou odeber.</span>}
    </div>}
    <Range label="CHAOS" min={BREEDER_CHAOS.min} max={BREEDER_CHAOS.max} step={BREEDER_CHAOS.step} value={b.chaos} onChange={chaos => update({chaos})}
      hint="Níž jsou si varianty podobnější, výš se víc rozcházejí. Testy zatím běžely na 0,70." />
    <label className="control-block breeder-seed">
      <Label>SEED</Label>
      <input type="number" aria-label="Seed" min={-1} max={4294967295} step={1} value={b.seed} onChange={event => update({seed: event.target.value})} />
      <span className="help-text">−1 = náhodný. Všechny kategorie dostanou stejný, takže se dají porovnat.</span>
    </label>
    <p className="help-text">IC-GAN (Meta, 2021). Jen pro osobní, nekomerční použití. Výsledek můžeš poslat zpět do vstupů a zvětšit na Plátně.</p>
  </>;
}
