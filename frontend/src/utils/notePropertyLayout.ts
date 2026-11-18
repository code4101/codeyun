/** Prefer one row, then balanced pairs, using intrinsic field widths. */
export function notePropertyColumns(widths: readonly number[], available: number, gap: number): number {
  if (!widths.length) return 1;
  const fits = (columns: number) => {
    const sizes = Array.from({ length: columns }, () => 0);
    widths.forEach((width, index) => { sizes[index % columns] = Math.max(sizes[index % columns], width); });
    return sizes.reduce((sum, value) => sum + value, 0) + gap * (columns - 1) <= available + 0.1;
  };
  if (fits(widths.length)) return widths.length;
  return widths.length > 2 && fits(2) ? 2 : 1;
}
