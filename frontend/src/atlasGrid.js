// Pure layout & continuous zoom helpers ported from Pixel Finder / Atlas
// (JustifiedGrid.pack + GridWheelZoomMonitor.adjusted).

export const ATLAS_MIN_ROW_HEIGHT = 96;
export const ATLAS_MAX_ROW_HEIGHT = 400;

export function clampAspectRatio(ratio) {
  const value = Number.isFinite(ratio) && ratio > 0 ? ratio : 0.8;
  return Math.min(4, Math.max(0.25, value));
}

export function aspectRatioOf(item) {
  const w = Number(item?.width);
  const h = Number(item?.height);
  if (w > 0 && h > 0) return clampAspectRatio(w / h);
  return 0.8;
}

/**
 * Packs items into equal-height rows justified exactly to `containerWidth`.
 * The trailing incomplete row keeps `targetRowHeight` so 1–2 final images
 * never stretch awkwardly across the full width.
 */
export function packJustifiedRows(items, containerWidth, targetRowHeight, spacing = 12) {
  if (!items?.length || containerWidth <= 0 || targetRowHeight <= 0) return [];
  const rows = [];
  let start = 0;
  let ratioSum = 0;

  const pushRow = (end, justified) => {
    if (end <= start) return;
    const gaps = spacing * (end - start - 1);
    const exactHeight = Math.max(48, (containerWidth - gaps) / Math.max(0.001, ratioSum));
    const height = justified ? exactHeight : Math.min(targetRowHeight, exactHeight);
    const cells = [];
    for (let i = start; i < end; i++) {
      const ratio = aspectRatioOf(items[i]);
      cells.push({
        index: i,
        item: items[i],
        width: Math.max(40, Math.round(ratio * height)),
        height: Math.round(height),
      });
    }
    rows.push({ start, end, height: Math.round(height), cells });
    start = end;
    ratioSum = 0;
  };

  for (let i = 0; i < items.length; i++) {
    ratioSum += aspectRatioOf(items[i]);
    const naturalWidth = ratioSum * targetRowHeight + spacing * (i - start);
    if (naturalWidth >= containerWidth) {
      pushRow(i + 1, true);
    }
  }
  pushRow(items.length, false);
  return rows;
}

/**
 * Continuous wheel/trackpad zoom step (ported from GridWheelZoomMonitor.swift):
 * small trackpad deltas stay genuinely smooth while mouse-wheel notches remain responsive.
 */
export function adjustedGridZoom(
  current,
  wheelDelta,
  min = ATLAS_MIN_ROW_HEIGHT,
  max = ATLAS_MAX_ROW_HEIGHT,
) {
  if (!wheelDelta) return current;
  const step = Math.max(0.65, Math.min(12, Math.abs(wheelDelta) * 0.45));
  const next = current + (wheelDelta > 0 ? step : -step);
  return Math.round(Math.min(max, Math.max(min, next)));
}
