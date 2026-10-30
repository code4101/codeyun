/** Format-independent collaboration values. A provider chooses stable object IDs. */
export type Objects = Record<string, Record<string, any>>;
export type Change = { id: string; before: Record<string, any> | null; after: Record<string, any> | null };
export const equal = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
export function differences(before: Objects, after: Objects): Change[] {
  return [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(id => !equal(before[id], after[id]))
    .map(id => ({ id, before: before[id] ?? null, after: after[id] ?? null }));
}
/** Wire form of a change: an edit of an existing object carries only its changed top-level
 * fields (`patch`/`unset`) and their prior values (`base`, absent → null), so the server checks
 * just those fields. Creations and deletions stay whole-object. */
export type FieldPatch = { id: string; patch: Record<string, any>; unset: string[]; base: Record<string, any> };
export type WireChange = Change | FieldPatch;
export function toWire(changes: Change[]): WireChange[] {
  return changes.map(change => {
    const { before, after } = change;
    if (!before || !after) return change;
    const patch: Record<string, any> = {}, unset: string[] = [], base: Record<string, any> = {};
    for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
      if (equal(before[key], after[key])) continue;
      if (key in after) patch[key] = after[key]; else unset.push(key);
      base[key] = key in before ? before[key] : null;
    }
    // Only key order differs (the snapshot comparison sees a change): stay whole-object.
    return unset.length || Object.keys(patch).length ? { id: change.id, patch, unset, base } : change;
  });
}
/** Whole-object changes from either wire form, resolved against the objects they apply to. */
export function fromWire(objects: Objects, changes: WireChange[]): Change[] {
  return changes.map(change => {
    if (!('patch' in change)) return change;
    const before = objects[change.id] ?? null;
    if (!before) throw new Error(`字段补丁指向不存在的对象 ${change.id}`);
    const after = { ...before, ...change.patch };
    for (const key of change.unset ?? []) delete after[key];
    return { id: change.id, before, after };
  });
}
/** True when an edit differs only in key order: nothing to send. */
export function reordersOnly(change: Change) {
  const { before, after } = change;
  return !!before && !!after && Object.keys(before).length === Object.keys(after).length
    && Object.keys(after).every(key => key in before && equal(before[key], after[key]));
}
export function changed(objects: Objects, changes: Change[]): Objects {
  const next = { ...objects };
  for (const change of changes) { if (change.after === null) delete next[change.id]; else next[change.id] = change.after; }
  return next;
}
/** Field-level three-way merge of one object (title, x/y, size, color, docId, parent, todo...):
 * only a field both sides set to different values conflicts, and the error names it.
 * Field values themselves are compared whole. Delete versus edit stays a conflict. */
export function mergeFields(id: string, base: Record<string, any> | null, mine: Record<string, any> | null, theirs: Record<string, any> | null) {
  if (equal(mine, theirs) || equal(base, theirs)) return mine;
  if (equal(base, mine)) return theirs;
  if (!base || !mine || !theirs) throw new Error(`对象 ${id} ${mine && theirs ? '被双方同时创建' : '一方删除、另一方修改'}，不能自动合并`);
  const result: Record<string, any> = {}, conflicts: string[] = [];
  for (const key of new Set([...Object.keys(theirs), ...Object.keys(mine)])) {
    const value = equal(mine[key], theirs[key]) || equal(base[key], theirs[key]) ? mine[key] : equal(base[key], mine[key]) ? theirs[key]
      // Timestamps never conflict (as the server's merge_value): latest edit, earliest creation.
      : key === 'updatedAt' && typeof mine[key] === 'number' && typeof theirs[key] === 'number' ? Math.max(mine[key], theirs[key])
      : key === 'createdAt' && typeof mine[key] === 'number' && typeof theirs[key] === 'number' ? Math.min(mine[key], theirs[key])
      : (conflicts.push(key), theirs[key]);
    if (value !== undefined) result[key] = value;
  }
  if (conflicts.length) throw new Error(`对象 ${id} 的字段 ${conflicts.join('、')} 已被其他协作者改成不同的值`);
  return result;
}
/** Rebase one local change on the remote value with a field-level merge. */
export function rebaseChange(change: Change, remote: Objects): Change[] {
  const current = remote[change.id] ?? null;
  if (equal(current, change.after)) return [];
  if (equal(current, change.before)) return [{ ...change, before: current }];
  const after = mergeFields(change.id, change.before, change.after, current);
  return equal(after, current) ? [] : [{ id: change.id, before: current, after }];
}
/** Preserve disjoint edits, field by field; the same field changed differently is a conflict. */
export function rebaseObjects(_base: Objects, local: Change[], remote: Objects): Change[] {
  return local.flatMap(change => rebaseChange(change, remote));
}
