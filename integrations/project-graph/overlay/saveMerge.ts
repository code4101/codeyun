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
  throw new Error(`保存期间的修改与合并结果冲突（${path}），当前草稿已保留，请下载文件后处理`);
}
