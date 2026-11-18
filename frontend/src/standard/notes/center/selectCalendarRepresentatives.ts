/** 权重优先；同组溢出时按时间均匀取样，最后按阅读顺序展示。 */
export function selectCalendarRepresentatives<T>(
  candidates: readonly T[], limit: number,
  comparePriority: (a: T, b: T) => number,
  compareDisplayOrder: (a: T, b: T) => number,
  time?: (item: T) => number,
  pageSize = limit,
): T[] {
  const target = Math.min(candidates.length, Math.floor(limit));
  const batchSize = Math.floor(pageSize);
  if (target <= 0 || batchSize <= 0) return [];
  const ranked = [...candidates].sort((a, b) => comparePriority(a, b) || compareDisplayOrder(a, b));
  const selected: T[] = [];
  for (let start = 0; start < ranked.length && selected.length < target;) {
    let end = start + 1;
    while (end < ranked.length && comparePriority(ranked[start], ranked[end]) === 0) end++;
    let group = ranked.slice(start, end);
    while (group.length && selected.length < target) {
      const remaining = Math.min(target - selected.length, batchSize - selected.length % batchSize);
      if (group.length <= remaining) {
        selected.push(...group);
        break;
      }
      const sampled = sampleCalendarGroup(group, remaining, time);
      for (const index of sampled) selected.push(group[index]);
      if (selected.length === target) break;
      const taken = new Set(sampled);
      group = group.filter((_, index) => !taken.has(index));
    }
    start = end;
  }
  return selected.sort(compareDisplayOrder);
}

function sampleCalendarGroup<T>(group: T[], count: number, time?: (item: T) => number): number[] {
  const getTime = time ?? (() => 0);
  const first = getTime(group[0]);
  const last = getTime(group[group.length - 1]);
  const lowerBound = (value: number, start: number, end: number) => {
    while (start < end) {
      const middle = Math.floor((start + end) / 2);
      if (getTime(group[middle]) < value) start = middle + 1;
      else end = middle;
    }
    return start;
  };
  const indices: number[] = [];
  let lower = 0;
  for (let slot = 0; slot < count; slot++) {
    const fraction = count > 1 ? slot / (count - 1) : 0.5;
    const upper = group.length - (count - slot);
    let index: number;
    if (first === last) {
      index = Math.min(upper, Math.max(lower, Math.ceil((group.length - 1) * fraction - 0.5)));
    } else {
      const target = first + (last - first) * fraction;
      index = lowerBound(target, lower, upper + 1);
      if (index > upper || (index > lower && target - getTime(group[index - 1]) <= getTime(group[index]) - target)) {
        index = lowerBound(getTime(group[index - 1]), lower, index);
      }
    }
    indices.push(index);
    lower = index + 1;
  }
  return indices;
}
