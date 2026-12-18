/** Calendar-only presentation: ordered packing, never stored data. */
export interface CompactItem { id: string; title: string; height: number; fontSize: number; badge: boolean; weight?: number }
export interface CompactPlacement { id: string; x: number; y: number; width: number; height: number }
export interface CompactDayPlan {
  height: number;
  items: CompactPlacement[];
  hiddenCount: number;
  moreTop?: number;
}

const ROW_GAP = 3;
const COLUMN_GAP = 1.5;
const MORE_HEIGHT = 20;
export const DEFAULT_COMPACT_DAY_ROWS = 7;
export const MAX_COMPACT_DAY_ROWS = 24;
const MAX_ROW_ITEMS = 6;

export function normalizeCompactDayRows(value: number): number {
  return Number.isFinite(value) ? Math.min(MAX_COMPACT_DAY_ROWS, Math.max(1, Math.round(value))) : DEFAULT_COMPACT_DAY_ROWS;
}

interface Row {
  start: number;
  widths: number[];
  height: number;
  maxWeight: number;
  loss: number;
}

/** Plan one ordered day. First minimize the highest weight that must share a
 * row, then minimize title truncation under that limit. Preserve the existing
 * sort order and reserve the last preview row for overflow when necessary.
 * A finite maxHeight caps the collapsed plan so the cell never needs its own scrollbar.
 */
export function compactCalendarDay(allItems: CompactItem[], width: number, expanded = false, maxRows = DEFAULT_COMPACT_DAY_ROWS, maxHeight = Infinity): CompactDayPlan {
  const rowLimit = normalizeCompactDayRows(maxRows);
  width = Math.max(1, width);
  const stackAll = (): CompactDayPlan => {
    let y = 0;
    const items = allItems.map(item => {
      const placement = { id: item.id, x: 0, y, width, height: item.height };
      y += item.height + ROW_GAP;
      return placement;
    });
    return { items, height: Math.max(0, y - ROW_GAP), hiddenCount: 0 };
  };
  if (expanded) return stackAll();
  if (!allItems.length) return { items: [], height: 0, hiddenCount: 0 };

  // The configured row limit is an upper bound; a finite cell height may fit fewer rows.
  let limit = rowLimit;
  if (Number.isFinite(maxHeight)) {
    const smallestRow = Math.max(1, Math.min(...allItems.map(item => item.height)));
    limit = Math.min(limit, Math.max(1, Math.floor((maxHeight + ROW_GAP) / (smallestRow + ROW_GAP))));
  }
  while (true) {
    const plan = compactCalendarDayWithRows(allItems, width, limit);
    if (!Number.isFinite(maxHeight) || plan.height <= maxHeight || limit <= 1) return plan;
    limit -= 1;
  }
}

function compactCalendarDayWithRows(allItems: CompactItem[], width: number, rowLimit: number): CompactDayPlan {
  if (allItems.length <= rowLimit) {
    let y = 0;
    const items = allItems.map(item => {
      const placement = { id: item.id, x: 0, y, width, height: item.height };
      y += item.height + ROW_GAP;
      return placement;
    });
    return { items, height: Math.max(0, y - ROW_GAP), hiddenCount: 0 };
  }

  // No preview can expose more than this prefix, even on an arbitrarily wide grid.
  const items = allItems.slice(0, rowLimit * MAX_ROW_ITEMS);
  const metrics = items.map(item => {
    // Allow 2px beyond the compact card's padding for title measurement.
    const inset = 6 + (item.badge ? 15 : 0);
    const titleWidth = Array.from(item.title).reduce((sum, char) =>
      sum + item.fontSize * (/[^\u0000-\u00ff]/.test(char) ? 1 : .58), 0);
    const minimum = Math.min(width, Math.max(24, inset + Math.max(item.fontSize, Math.min(titleWidth, 2 * item.fontSize))));
    return { minimum, desired: Math.min(width, Math.max(minimum, titleWidth + inset)) };
  });

  const rowsEndingAt: Row[][] = Array.from({ length: items.length + 1 }, () => []);
  for (let start = 0; start < items.length; start++) {
    let minimum = 0, desired = 0, height = 0, maxWeight = 0;
    for (let end = start + 1; end <= Math.min(start + MAX_ROW_ITEMS, items.length); end++) {
      const count = end - start;
      const last = end - 1;
      minimum += metrics[last].minimum;
      desired += metrics[last].desired;
      height = Math.max(height, items[last].height);
      maxWeight = Math.max(maxWeight, items[last].weight ?? 0);
      const available = width - COLUMN_GAP * (count - 1);
      if (minimum > available) break;
      const shrink = desired > available ? (available - minimum) / (desired - minimum) : 1;
      const widths = count === 1 ? [width] : metrics.slice(start, end).map(metric =>
        metric.minimum + (metric.desired - metric.minimum) * shrink);
      const loss = count === 1 ? 0 : widths.reduce((total, actual, i) => {
        const missing = Math.max(0, 1 - actual / metrics[start + i].desired);
        const item = items[start + i];
        return total + .4 + missing * (.6 + 1.4 * missing) * item.height * (1 + Math.max(0, item.weight ?? 0));
      }, 0);
      rowsEndingAt[end].push({ start, widths, height, maxWeight: count === 1 ? 0 : maxWeight, loss });
    }
  }

  const makeTable = () => Array.from({ length: rowLimit + 1 }, () => Array<number>(items.length + 1).fill(Infinity));
  const weightLimits = makeTable();
  weightLimits[0][0] = 0;
  for (let r = 1; r <= rowLimit; r++) {
    for (let end = 1; end <= items.length; end++) {
      for (const row of rowsEndingAt[end]) {
        weightLimits[r][end] = Math.min(weightLimits[r][end], Math.max(row.maxWeight, weightLimits[r - 1][row.start]));
      }
    }
  }
  const bestWeight = (end: number, budget: number) => Math.min(...weightLimits.slice(0, budget + 1).map(row => row[end]));
  const fits = items.length === allItems.length && Number.isFinite(bestWeight(items.length, rowLimit));
  const budget = fits ? rowLimit : rowLimit - 1;
  let visible = items.length;
  while (!Number.isFinite(bestWeight(visible, budget))) visible--;
  const weightLimit = bestWeight(visible, budget);

  const losses = makeTable();
  const choices = Array.from({ length: budget + 1 }, () => Array<Row | undefined>(visible + 1));
  losses[0][0] = 0;
  for (let r = 1; r <= budget; r++) {
    for (let end = 1; end <= visible; end++) {
      for (const row of rowsEndingAt[end]) {
        const loss = losses[r - 1][row.start] + row.loss;
        if (row.maxWeight > weightLimit || loss >= losses[r][end]) continue;
        losses[r][end] = loss;
        choices[r][end] = row;
      }
    }
  }
  let selectedRows = budget;
  for (let r = budget - 1; r > 0; r--) {
    if (losses[r][visible] < losses[selectedRows][visible]) selectedRows = r;
  }
  const rows: Row[] = [];
  for (let end = visible; end > 0; selectedRows--) {
    const row = choices[selectedRows][end]!;
    rows.push(row);
    end = row.start;
  }

  let y = 0;
  const placed: CompactPlacement[] = [];
  for (const row of rows.reverse()) {
    let x = 0;
    row.widths.forEach((itemWidth, i) => {
      const item = items[row.start + i];
      placed.push({ id: item.id, x, y, width: itemWidth, height: item.height });
      x += itemWidth + COLUMN_GAP;
    });
    y += row.height + ROW_GAP;
  }
  const hiddenCount = allItems.length - visible;
  return hiddenCount
    ? { items: placed, hiddenCount, moreTop: y, height: y + MORE_HEIGHT }
    : { items: placed, hiddenCount, height: Math.max(0, y - ROW_GAP) };
}
