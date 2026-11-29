import {IMAGENET_NAMES} from "./breederClasses.js";

export const BREEDER_MAX_CLASSES = 6;
export const BREEDER_MAX_PER_CLASS = 8;
export const BREEDER_CHAOS = {min: 0.2, max: 1, step: 0.05, default: 0.7};

// Quick picks with Czech names: places and things first, the app is after places that do not exist.
export const BREEDER_GROUPS = [
  {name: "Krajina", items: [[980, "Sopka"], [972, "Skalní stěna"], [970, "Horský masiv"], [979, "Údolí"], [975, "Břeh jezera"], [978, "Mořský břeh"], [976, "Mys"], [974, "Gejzír"], [973, "Korálový útes"]]},
  {name: "Stavby", items: [[497, "Kostel"], [483, "Hrad"], [663, "Klášter"], [832, "Stúpa"], [682, "Obelisk"], [649, "Megalit"], [500, "Skalní obydlí"], [821, "Ocelový most"], [525, "Přehrada"], [825, "Kamenná zeď"], [913, "Vrak"]]},
  {name: "Hmoty a tvary", items: [[947, "Houba"], [599, "Plástev"], [815, "Pavučina"], [971, "Bublina"], [562, "Fontána"], [616, "Uzel"], [885, "Samet"], [911, "Vlna (příze)"], [903, "Paruka"], [107, "Medúza"]]},
];

const CZECH = new Map(BREEDER_GROUPS.flatMap(group => group.items));
export const className = index => CZECH.get(index) || IMAGENET_NAMES[index] || `kategorie ${index}`;

// All 1000 categories can be searched by their English name, the quick picks also by the Czech one.
export function searchClasses(text, limit = 12) {
  const plain = value => value.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "");
  const needle = plain(text.trim());
  if (needle.length < 2) return [];
  const found = [];
  for (let index = 0; index < IMAGENET_NAMES.length && found.length < limit; index++)
    if (plain(`${IMAGENET_NAMES[index]} ${CZECH.get(index) || ""}`).includes(needle)) found.push(index);
  return found;
}

export const DEFAULT_BREEDER = {mode: "class", classes: [980], count: 4, chaos: BREEDER_CHAOS.default, seed: "-1"};

export function toggleClass(classes, index) {
  if (classes.includes(index)) return classes.filter(item => item !== index);
  return classes.length >= BREEDER_MAX_CLASSES ? classes : [...classes, index];
}

const targets = b => (b.mode === "free" ? [-1] : b.classes);
const clampCount = count => Math.min(BREEDER_MAX_PER_CLASS, Math.max(1, Math.round(Number(count) || 1)));

export const breederTotal = (b, inputs) => inputs * targets(b).length * clampCount(b.count);

// The requests for ONE input image: one job per category. All share the seed, so categories can be compared.
export function planBreeder(b, seed) {
  return targets(b).map(breeder_class => ({generation_type: "breeder", breeder_class, breeder_chaos: Number(b.chaos), num_images: clampCount(b.count), seed}));
}

// "Zopakovat": the settings of one stored image back into the controls (one picture, its own seed).
export function breederFromSettings(settings, current) {
  const index = Number(settings.breeder_class ?? -1);
  return {...current, mode: index < 0 ? "free" : "class", classes: index < 0 ? current.classes : [index],
    chaos: settings.breeder_chaos ?? current.chaos, seed: String(settings.seed ?? "-1"), count: 1};
}
