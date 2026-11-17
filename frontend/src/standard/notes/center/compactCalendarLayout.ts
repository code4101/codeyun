/** Calendar-only presentation: ordered packing and optical progress, never stored data. */
export interface CompactItem { id: string; title: string; height: number; fontSize: number; badge: boolean; weight?: number }
export interface CompactPlacement { id: string; x: number; y: number; width: number; height: number }
interface Plan { height: number; loss: number; compressed: number; items: CompactPlacement[] }
const GAP = 3;

/** Logarithmic compensation keeps a small fill visible as its track gets narrower. */
export function compactProgress(ratio: number, widthFraction: number): number {
  const p = Math.max(0, Math.min(1, ratio));
  const s = Math.max(.05, Math.min(1, widthFraction));
  const k = 1 / (s * s) - 1;
  return k < 1e-6 ? p : Math.log1p(k * p) / Math.log1p(k);
}

function packDay(items: CompactItem[], width: number, penalty: number): Plan {
  const metrics = items.map(item => {
    const inset = 10 + (item.badge ? 17 : 0);
    const minimum = Math.min(width, Math.max(24, inset + item.fontSize));
    const titleWidth = Array.from(item.title).reduce((n, char) => n +
      item.fontSize * (/[^\u0000-\u00ff]/.test(char) ? 1 : .58), 0);
    return { minimum, desired: Math.min(width, Math.max(minimum, titleWidth + inset)),
      importance: Math.min(2, Math.max(.3, item.height / 20)) };
  });
  type Step = { height: number; loss: number; count: number; widths: number[]; next: number; score: number };
  const steps: Step[] = new Array(items.length + 1);
  steps[items.length] = { height: 0, loss: 0, count: 0, widths: [], next: items.length, score: 0 };
  for (let i = items.length - 1; i >= 0; i--) {
    let best: Step | undefined;
    for (let count = 1; count <= Math.min(6, items.length - i); count++) {
      if (!Number.isFinite(penalty) && count > 1) break;
      // 有权重的项目保留完整一行；只在相邻的零权重碎片之间合排。
      if (count > 1 && items.slice(i, i + count).some(item => (item.weight ?? 0) > 0)) break;
      const group = metrics.slice(i, i + count);
      const available = width - GAP * (count - 1);
      const minimum = group.reduce((sum, item) => sum + item.minimum, 0);
      if (minimum > available + .01) break;
      const desired = group.reduce((sum, item) => sum + item.desired, 0);
      const shrink = desired > available ? (available - minimum) / Math.max(1, desired - minimum) : 1;
      const widths = count === 1 ? [width] : group.map(item => item.minimum + (item.desired - item.minimum) * shrink);
      // A row of short labels stays short; leftover space goes to truncated titles only.
      const rowHeight = Math.max(...items.slice(i, i + count).map(item => item.height));
      const loss = count === 1 ? 0 : group.reduce((sum, item, j) => {
        const lost = 1 - widths[j] / Math.max(1, item.desired);
        // Severe truncation costs disproportionately more than losing a few characters.
        return sum + lost * (.6 + 1.4 * lost) * items[i + j].height * item.importance * 2 + .4;
      }, 0);
      const tail = steps[i + count];
      const score = rowHeight + GAP + tail.score + (Number.isFinite(penalty) ? penalty * loss : 0);
      if (!best || score < best.score - .01) best = { height: rowHeight, loss, count, widths, next: i + count, score };
    }
    steps[i] = best!;
  }
  const placed: CompactPlacement[] = [];
  let y = 0, loss = 0, compressed = 0;
  for (let i = 0; i < items.length;) {
    const step = steps[i];
    let x = 0;
    step.widths.forEach((w, j) => {
      placed.push({ id: items[i + j].id, x, y, width: w, height: items[i + j].height });
      x += w + GAP;
    });
    y += step.height + GAP;
    loss += step.loss;
    if (step.count > 1) compressed += step.count;
    i = step.next;
  }
  return { height: Math.max(0, y - GAP), loss, compressed, items: placed };
}

/** Only change days whose compaction improves the shared weekly height. */
export function compactCalendarWeek(days: CompactItem[][], width: number): Plan[] {
  width = Math.max(1, width);
  const baseline = days.map(items => packDay(items, width, Infinity));
  const baselineHeight = Math.max(0, ...baseline.map(plan => plan.height));
  const options = days.map((items, index) => [baseline[index],
    ...[.2, .5, 1, 2, 4].map(penalty => packDay(items, width, penalty))]);
  let best = baseline, bestScore = baselineHeight;
  const targets = new Set(options.flat().map(plan => plan.height));
  for (const target of targets) {
    if (baselineHeight - target < Math.max(8, baselineHeight * .05)) continue;
    const selected = options.map(plans => plans.filter(plan => plan.height <= target + .01)
      .sort((a, b) => a.loss - b.loss || a.compressed - b.compressed)[0]);
    if (selected.some(plan => !plan)) continue;
    const score = target + .35 * selected.reduce((sum, plan) => sum + plan.loss, 0);
    if (score < bestScore - .01) { bestScore = score; best = selected; }
  }
  return best;
}
