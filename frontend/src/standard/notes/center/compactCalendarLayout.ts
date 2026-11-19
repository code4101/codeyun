/** Calendar-only presentation: ordered packing and optical progress, never stored data. */
export interface CompactItem { id: string; title: string; height: number; fontSize: number; badge: boolean; weight?: number }
export interface CompactPlacement { id: string; x: number; y: number; width: number; height: number }
interface Plan { height: number; weekHeight: number; compressed: number; items: CompactPlacement[] }
const GAP = 3;
const COMFORTABLE_DAY_HEIGHT = 230;
const MIN_WEEK_HEIGHT_RATIO = .55;
const MAX_ROW_ITEMS = 6;
const MAX_HEIGHT_CHOICES = 64;

interface Row { widths: number[]; height: number }
interface Step {
  height: number;
  loss: number;
  compressed: number;
  row?: Row;
  next?: Step;
}

const EMPTY_STEP: Step = { height: 0, loss: 0, compressed: 0 };
const compareReadability = (a: Step, b: Step) => a.loss - b.loss || a.compressed - b.compressed;

function limitHeightChoices(frontier: Step[]): Step[] {
  if (frontier.length <= MAX_HEIGHT_CHOICES) return frontier;
  // Exact for normal days. For crowded days preserve both extremes and keep
  // the most readable plan in each height band to bound resize work.
  const shortest = frontier[0];
  const tallest = frontier[frontier.length - 1];
  const bandWidth = (tallest.height - shortest.height) / (MAX_HEIGHT_CHOICES - 2);
  const bands = new Map<number, Step>();
  for (let i = 1; i < frontier.length - 1; i++) {
    const step = frontier[i];
    bands.set(Math.min(MAX_HEIGHT_CHOICES - 3, Math.floor((step.height - shortest.height) / bandWidth)), step);
  }
  return [shortest, ...bands.values(), tallest];
}

/** Logarithmic compensation keeps a small fill visible as its track gets narrower. */
export function compactProgress(ratio: number, widthFraction: number): number {
  const p = Math.max(0, Math.min(1, ratio));
  const s = Math.max(.05, Math.min(1, widthFraction));
  const k = 1 / (s * s) - 1;
  return k < 1e-6 ? p : Math.log1p(k * p) / Math.log1p(k);
}

/** Keep only alternatives that trade less height for more title truncation. */
function planDay(items: CompactItem[], width: number, maxRowItems: number): Step[] {
  const metrics = items.map(item => {
    const inset = 10 + (item.badge ? 17 : 0);
    const titleWidth = Array.from(item.title).reduce((n, char) => n +
      item.fontSize * (/[^\u0000-\u00ff]/.test(char) ? 1 : .58), 0);
    const readableWidth = Math.max(item.fontSize, Math.min(titleWidth, 2 * item.fontSize));
    const minimum = Math.min(width, Math.max(24, inset + readableWidth));
    return { minimum, desired: Math.min(width, Math.max(minimum, titleWidth + inset)),
      importance: Math.min(2, Math.max(.3, item.height / 20)) };
  });
  // A row only looks ahead up to maxRowItems. Chosen steps keep their own tails.
  const steps: Step[][] = Array.from({ length: maxRowItems + 1 }, () => []);
  steps[items.length % steps.length] = [EMPTY_STEP];
  for (let i = items.length - 1; i >= 0; i--) {
    const bestByHeight = new Map<number, Step>();
    let minimum = 0, desired = 0, rowHeight = 0;
    for (let count = 1; count <= Math.min(maxRowItems, items.length - i); count++) {
      const last = i + count - 1;
      if (count > 1 && ((items[i].weight ?? 0) > 0 || (items[last].weight ?? 0) > 0)) break;
      minimum += metrics[last].minimum;
      desired += metrics[last].desired;
      rowHeight = Math.max(rowHeight, items[last].height);
      const group = metrics.slice(i, i + count);
      const available = width - GAP * (count - 1);
      if (minimum > available + .01) break;
      const shrink = desired > available ? (available - minimum) / Math.max(1, desired - minimum) : 1;
      const widths = count === 1 ? [width] : group.map(item => item.minimum + (item.desired - item.minimum) * shrink);
      const loss = count === 1 ? 0 : group.reduce((sum, item, j) => {
        const lost = 1 - widths[j] / Math.max(1, item.desired);
        return sum + lost * (.6 + 1.4 * lost) * items[i + j].height * item.importance * 2 + .4;
      }, 0);
      const row = { widths, height: rowHeight };
      for (const next of steps[(i + count) % steps.length]) {
        const height = rowHeight + GAP + next.height;
        const totalLoss = loss + next.loss;
        const compressed = (count > 1 ? count : 0) + next.compressed;
        const existing = bestByHeight.get(height);
        if (!existing || totalLoss < existing.loss || (totalLoss === existing.loss && compressed < existing.compressed)) {
          bestByHeight.set(height, { height, loss: totalLoss, compressed, row, next });
        }
      }
    }
    const frontier: Step[] = [];
    for (const step of [...bestByHeight.values()].sort((a, b) => a.height - b.height)) {
      const previous = frontier.at(-1);
      if (!previous || compareReadability(step, previous) < 0) frontier.push(step);
    }
    steps[i % steps.length] = limitHeightChoices(frontier);
  }
  return steps[0];
}

function placeDay(items: CompactItem[], plan: Step, weekHeight: number): Plan {
  const placed: CompactPlacement[] = [];
  let y = 0, i = 0;
  for (let step: Step | undefined = plan; step?.row; step = step.next) {
    let x = 0;
    for (const width of step.row.widths) {
      placed.push({ id: items[i].id, x, y, width, height: items[i].height });
      i++;
      x += width + GAP;
    }
    y += step.row.height + GAP;
  }
  return { height: Math.max(0, y - GAP), weekHeight, compressed: plan.compressed, items: placed };
}

/** Set the height from note density, then preserve as much text as that height allows. */
export function compactCalendarWeek(days: CompactItem[][], width: number): Plan[] {
  width = Math.max(1, width);
  const fullHeights = days.map(items => items.reduce((height, item) => height + item.height + GAP, 0));
  const fullHeight = Math.max(0, ...fullHeights);
  const preferredHeight = Math.min(fullHeight, Math.max(COMFORTABLE_DAY_HEIGHT, Math.ceil(fullHeight * MIN_WEEK_HEIGHT_RATIO)));
  const options = days.map((items, day) => planDay(items, width, fullHeights[day] > preferredHeight ? MAX_ROW_ITEMS : 1));
  // At narrow widths some rows may no longer fit side by side. Their minimum
  // possible height can only stay put or fall as the columns get wider.
  const budget = Math.max(preferredHeight, ...options.map(plans => plans[0].height));
  const weekHeight = Math.max(0, budget - GAP);
  return options.map((plans, day) => {
    let index = plans.length - 1;
    while (plans[index].height > budget) index--;
    return placeDay(days[day], plans[index], weekHeight);
  });
}
