import { equal } from './graphObjects.ts';

const missing = Symbol('missing');
const record = (v: any) => v !== null && typeof v === 'object' && !Array.isArray(v);

/** Reconcile an acknowledged save with typing that continued while it was in
 * flight. Never replace the live canvas with a snapshot from before that typing.
 * This is deliberately conservative: the server owns archive merge semantics. */
export function reconcileSaved(base: any, local: any, saved: any, path = ''): any {
  if (equal(local, base)) return saved;
  if (equal(saved, base) || equal(local, saved)) return local;
  if (record(base) && record(local) && record(saved)) {
    const result: any = {};
    for (const key of new Set([...Object.keys(base), ...Object.keys(local), ...Object.keys(saved)])) {
      const b = key in base ? base[key] : missing, l = key in local ? local[key] : missing, s = key in saved ? saved[key] : missing;
      // Node edit dates are derived from actual edits, rather than authored text.
      const value = key === 'updatedAt' && [b, l, s].every(v => typeof v === 'number')
        ? Math.max(l, s) : reconcileSaved(b, l, s, `${path}/${key}`);
      if (value !== missing) result[key] = value;
    }
    return result;
  }
  // Unchanged shape permits independent paragraph/leaf edits. Structural changes
  // are accepted only by the equality cases above, never aligned by a guess.
  if (Array.isArray(base) && Array.isArray(local) && Array.isArray(saved)
    && base.length === local.length && base.length === saved.length)
    return base.map((item, i) => reconcileSaved(item, local[i], saved[i], `${path}/${i}`));
  if ((typeof base === 'string' && typeof local === 'string' && typeof saved === 'string')
    || (Array.isArray(base) && Array.isArray(local) && Array.isArray(saved))) {
    const span = (value: any) => {
      let start = 0, suffix = 0;
      while (start < base.length && start < value.length && equal(base[start], value[start])) start++;
      while (suffix < base.length - start && suffix < value.length - start && equal(base[base.length - 1 - suffix], value[value.length - 1 - suffix])) suffix++;
      return { start, end: base.length - suffix, value: value.slice(start, value.length - suffix) };
    };
    const a = span(local), b = span(saved);
    // Conservative contiguous spans; ambiguous edits stay in the live draft.
    if ((a.end <= b.start || b.end <= a.start) && !(a.start === a.end && a.start === b.start && b.start === b.end)) {
      const edits = [a, b].sort((x, y) => x.start - y.start || x.end - y.end);
      const pieces = [base.slice(0, edits[0].start), edits[0].value, base.slice(edits[0].end, edits[1].start), edits[1].value, base.slice(edits[1].end)];
      return typeof base === 'string' ? pieces.join('') : pieces.flat();
    }
  }
  throw new Error(`保存期间的修改与合并结果冲突（${path}），当前草稿已保留，请下载文件后处理`);
}
