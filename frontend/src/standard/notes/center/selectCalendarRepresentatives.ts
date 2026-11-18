/** 权重优先；同组溢出时按时间均匀取样，最后按阅读顺序展示。 */
export function selectCalendarRepresentatives<T>(
  candidates: readonly T[], limit: number,
  comparePriority: (a: T, b: T) => number,
  compareDisplayOrder: (a: T, b: T) => number,
  time?: (item: T) => number,
): T[] {
  const ranked = [...candidates].sort(comparePriority);
  const selected: T[] = [];
  for (let start = 0; start < ranked.length && selected.length < limit;) {
    let end = start + 1;
    while (end < ranked.length && comparePriority(ranked[start], ranked[end]) === 0) end++;
    const group = ranked.slice(start, end).sort(compareDisplayOrder);
    const remaining = Math.max(0, Math.floor(limit) - selected.length);
    if (!remaining) break;
    if (group.length <= remaining) selected.push(...group);
    else {
      const first = time ? time(group[0]) : 0;
      const last = time ? time(group[group.length - 1]) : group.length - 1;
      let lower = 0;
      for (let slot = 0; slot < remaining; slot++) {
        const fraction = remaining > 1 ? slot / (remaining - 1) : 0.5;
        const target = first + (last - first) * fraction;
        const upper = group.length - (remaining - slot);
        let best = lower, distance = Infinity;
        for (let i = lower; i <= upper; i++) {
          const delta = Math.abs(last > first ? (time ? time(group[i]) : i) - target : i - (group.length - 1) * fraction);
          if (delta < distance) { best = i; distance = delta; }
        }
        selected.push(group[best]);
        lower = best + 1;
      }
    }
    start = end;
  }
  return selected.sort(compareDisplayOrder);
}
