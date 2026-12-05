# Předání: redesign Mulen Art (stav k 5. 12. 2026)

Necommitováno. Repo marelhott/mulen-art je **veřejné**.

## Zadání (potvrzené uživatelem)
- Do **ostré appky** (`frontend/`) přidat dva vzhledy s přepínačem:
  - **světlý = nový vzhled z makety, VÝCHOZÍ**,
  - **tmavý = dnešní ostrá verze beze změny** (barvy, písma, rozložení).
- Commit, push a nasazení na Modal jen na výslovný pokyn.
- Odpovídat česky.

## Maketa (předloha světlého vzhledu)
- `docs/design-ukazka/index.html` (samostatná, `.claude/launch.json` → `design-ukazka`, http://localhost:8010).
- Srovnání s BFL / AI Studio: `docs/design-ukazka/srovnani-bfl-aistudio.md`.
- **Nesmí do webové appky ani do repa:** `docs/design-ukazka/fonts/` (SFCamera od Applu), `sym/` (SF Symbols), `img/` (obrazy uživatele).
  V appce místo nich: systémové písmo (`-apple-system, system-ui`) a ikony Lucide (appka je už má).

## Rozvržení světlého vzhledu
- Sloupce: ikonový pruh 48 px (rozbalený 224) | ovládání 300 | obrázky | pravý panel 300; horní lišta 52 px přes obrázky a pravý panel.
- Pruh (vzor BFL = shadcn Sidebar): položky 32×32, radius 6, ikony 16, tooltip `#2e2e2e` r6 12px, rozbalení .2s cubic-bezier(.4,0,.2,1), skupiny Tvorba / Skládání / Sbírka v rozbaleném stavu sbalitelné. Dole motiv, odhlášení, rozbalit.
- Levý panel = hlavní ovládání. **Vytvořit** nahoře ve výšce první ikony pruhu (52 px od vrchu). Sekce se sbalováním, oddělovač `rgba(28,28,28,.06)`, **pod poslední sekcí (prompt) čára není**.
- Nahrávání: jeden čárkovaný rámeček (plus + „Přetáhni sem obrázky nebo klikni a vyber z Fotek“), pod linkou půlky „Z Fotek | Ze souborů“.
- Pravý panel: jen to, co má pravý panel dnešní appky (stav, modely, průběh úloh, poznámka o Modalu).
- Počet 1–5 a vzdálenost: segmentový přepínač 28 px, vybraná volba vyplněná, bílý text, bez „příjezdu“ po načtení.
- Obrázky: justified mřížka, mezera 16, radius 8, hover scale 1.02. **Jeden klik zvětší, jeden klik zavře.** Výběr Cmd/Shift+klik nebo „Vybrat více“. Bez posuvníku velikosti (jen −/+).
- Zvětšený obrázek: pravý panel ukazuje detail (Detaily/Porovnat, název, datum, rozměr, model, parametry, původní vstup, Použít jako vstup, Zopakovat, Stáhnout, Export 2×). Zavřený panel se na tu dobu otevře.
- Mobil ≤860 px: pruh = spodní lišta, ovládání a pravý panel = vysouvací listy; cíle ≥44 px.

## Barvy a prvky světlého vzhledu
- Plocha obrázků bílá. Panely jen velmi lehce namodralé a průsvitné: pozadí `linear-gradient(165deg,#dce8fa,#f2f5fa 38%,#eef2f8 68%,#dfeafb)`, panel `rgba(250,252,255,.48)`, pruh `rgba(247,250,255,.34)`, blur 30px.
- **Žádná modrá na ovládacích prvcích.** Grafit `#55565a` (tlačítko, vybrané volby, zapnuté přepínače); „černá“ #1c1c1c byla moc tmavá.
- Přepínač 34×20: vypnutý `#f3f3f3` + obrys `#ccc`, jezdec 15 px `#808184`; zapnutý grafit, jezdec bílý.
- Karty: bílé, radius 12, `0 0 0 .5px rgba(28,28,28,.08), 0 2px 8px rgba(0,0,0,.03)`.
- Prompt: `0 0 0 .5px rgba(28,28,28,.08), 0 10px 26px -8px rgba(28,28,28,.067), 0 2px 6px -1px rgba(28,28,28,.035)`.
- Texty `rgba(0,0,0,.847)` / `.498` (vědomě jako Apple, pod AA – uživatel potvrdil).

## Odmítnuté (nevracet)
Hranaté rohy, posuvník velikosti, šedá plocha sidebaru, Inter, verzálky v nadpisech, modré ovládací prvky.

## Postup v ostré appce
(průběžně doplňováno níže)

### Hotovo 5. 12. (v ostré appce, necommitováno, nenasazeno)
- Záloha frontendu před redesignem: `~/.claude/backups/mulen-frontend-pred-redesignem-2026-12-05.tgz` (obsahuje i dřívější necommitované změny).
- `frontend/src/light.css` (nový, vše pod `[data-theme="light"]`), import v `main.jsx` + nastavení motivu před prvním vykreslením.
- `StudioView.jsx`: výchozí motiv light (nový klíč `mulen-theme`), rozbalovací pruh a skupiny, tlačítka −/+, popisek přepínače.
- Tmavý vzhled zůstává jako dřív (nové prvky jsou v něm skryté).
- Ověření: dev server `mulen-nano-ui` (port 8002, demo režim, prázdná galerie).

### Ještě chybí proti maketě
- Justified mřížka a karty s obrázky (neověřeno s daty), detail v pravém panelu se zachovaným levým panelem (v appce je detail přes celé okno, jen přestylovaný, neověřeno).
- Nápisy VERZÁLKAMI jsou v kódu napsané tak (světlý vzhled je zatím přebírá); převést na normální psaní jen pro světlý vzhled.
- Mobil: spodní lišta z makety není; mobil používá dosavadní rozložení ve světlých barvách (neověřeno).
- Světlé barvy pro Ateliér, Reduce, Koláž, Breeder, Knihovnu, Plátno — neprošel jsem je.
- design-critique a accessibility-review.
- Mobil 375 px: dole je vidět vodorovný posuvník uvnitř appky – zjistit příčinu (neověřeno, zda je i v tmavém). Testy frontendu 79/79 prošly.
