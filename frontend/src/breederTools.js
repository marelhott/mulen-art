// Pure state rules of the Breeder tab.
export const BREEDER_STATE_KEY = "mulen-breeder-state";
export const BREEDER_PENDING_KEY = "mulen-breeder-pending";
export const MAX_PARENTS = 8;
export const MAX_ROUNDS = 40;
export const TAKES = [
  { id: "all", name: "Všechno" },
  { id: "composition", name: "Kompozici" },
  { id: "shapes", name: "Tvary" },
  { id: "colors", name: "Barvy a povrch" },
];
export const DEFAULT_SETTINGS = { parents: [], genes: [], variation: 0.2, count: 4 };

export function withParent(settings, image) {
  if (settings.parents.length >= MAX_PARENTS || settings.parents.some((parent) => parent.id === image.id)) return settings;
  const parent = { id: image.id, url: image.url, weight: 1, take: "all" };
  return { ...settings, parents: [...settings.parents, parent] };
}

// Share of each parent among those that supply the same thing, as shown next to its slider.
// A parent that supplies everything is compared with all parents.
export function parentShares(parents) {
  return parents.map((parent) => {
    const rivals = parents.filter((other) => parent.take === "all" || other.take === "all" || other.take === parent.take);
    const total = rivals.reduce((sum, other) => sum + other.weight, 0);
    return total ? `${Math.round((100 * parent.weight) / total)} %` : "0 %";
  });
}

export function requestBody(settings) {
  return {
    count: settings.count,
    variation: settings.variation,
    parents: settings.parents.map(({ id, weight, take }) => ({ image_id: id, weight, take })),
    genes: settings.genes.filter((gene) => gene.strength !== 0),
  };
}

export function addRound(rounds, round) {
  if (rounds.some((item) => item.key === round.key)) return rounds;
  const number = (rounds.at(-1)?.number || 0) + 1;
  return [...rounds, { ...round, number }].slice(-MAX_ROUNDS);
}

const validImage = (image) => typeof image?.id === "string" && typeof image?.url === "string";

function validSettings(raw) {
  return {
    parents: (Array.isArray(raw?.parents) ? raw.parents : []).filter(validImage).slice(0, MAX_PARENTS)
      .map(({ id, url, weight, take }) => ({ id, url, weight: Number.isFinite(weight) ? weight : 1, take: TAKES.some((item) => item.id === take) ? take : "all" })),
    genes: (Array.isArray(raw?.genes) ? raw.genes : []).filter((gene) => typeof gene?.id === "string" && Number.isFinite(gene.strength)),
    variation: Number.isFinite(raw?.variation) ? raw.variation : DEFAULT_SETTINGS.variation,
    count: raw?.count === 1 ? 1 : 4,
  };
}

// Whatever was stored (older version, partial write) must never break the tab.
export function restoreState(raw) {
  const rounds = (Array.isArray(raw?.rounds) ? raw.rounds : [])
    .filter((round) => round?.key && Array.isArray(round.images) && round.images.length && round.images.every(validImage))
    .map((round, index) => ({ ...round, number: round.number || index + 1, settings: validSettings(round.settings) }))
    .slice(-MAX_ROUNDS);
  const currentKey = rounds.some((round) => round.key === raw?.currentKey) ? raw.currentKey : rounds.at(-1)?.key || "";
  return { settings: validSettings(raw?.settings), rounds, currentKey };
}
