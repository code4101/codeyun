/** Fit as many fields per row as possible, then use the most balanced track
 * count with the same row total. This keeps all fields on one line when they
 * fit, and keeps the familiar balanced groups when they do not. */
export function notePropertyColumns(widths: readonly number[], available: number, gap: number): number {
  if (!widths.length) return 1;
  const fits = (columns: number) => {
    const sizes = Array.from({ length: columns }, () => 0);
    widths.forEach((width, index) => { sizes[index % columns] = Math.max(sizes[index % columns], width); });
    return sizes.reduce((sum, value) => sum + value, 0) + gap * (columns - 1) <= available + 0.1;
  };
  let maximum = 1;
  for (let columns = widths.length; columns >= 1; columns -= 1) {
    if (!fits(columns)) continue;
    maximum = columns;
    break;
  }
  const rows = Math.ceil(widths.length / maximum);
  for (let columns = 1; columns < maximum; columns += 1) {
    if (fits(columns) && Math.ceil(widths.length / columns) === rows) return columns;
  }
  return maximum;
}
