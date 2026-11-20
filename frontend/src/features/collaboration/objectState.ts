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
/** Key order is not content when comparing field values. */
const stable = (value: any): string => Array.isArray(value) ? `[${value.map(stable).join(',')}]`
  : value && typeof value === 'object' ? `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${stable(value[key])}`).join(',')}}`
  : JSON.stringify(value) ?? 'undefined';
const sameField = (a: unknown, b: unknown) => stable(a) === stable(b);
const HISTORY_IGNORED = new Set(['createdAt', 'updatedAt']);
const FIELD_NAMES: Record<string, string> = { text: '标题', collisionBox: '位置/大小', details: '正文', color: '颜色', children: '子对象', uuid: 'ID' };
const PART_NAMES: Record<string, string> = { location: '位置', size: '大小' };
/** ['location', 'size'] when all three boxes are a single rectangle differing only there; else null. */
function rectangleParts(...boxes: any[]): string[] | null {
  const plain = (box: any) => box && Array.isArray(box.shapes) && box.shapes.length === 1 && box.shapes[0]?.location && box.shapes[0]?.size;
  if (!boxes.every(plain)) return null;
  const rest = (box: any) => ({ ...box, shapes: [{ ...box.shapes[0], location: null, size: null }] });
  return boxes.every(box => sameField(rest(box), rest(boxes[0]))) ? ['location', 'size'] : null;
}
/** Undo/redo of one step against `current`: an edit restores only the fields the step changed
 * (timestamps aside), provided each still holds the step's value, so another person's edit of
 * other fields survives. Creations and deletions are whole-object (`matches`). Throws naming
 * the fields changed since. The result goes through `toWire`, so only those fields are sent. */
export function historyInverse(step: Change[], current: Objects, matches: (a: any, b: any) => boolean = equal): Change[] {
  return step.map(change => {
    const now = current[change.id] ?? null, { before, after } = change;
    if (!before || !after) {
      if (!matches(now, after)) throw new Error('对象已被其他人修改，不能直接撤销；当前内容已保留');
      return { id: change.id, before: now, after: before };
    }
    if (!now) throw new Error('对象已被其他人删除，不能直接撤销');
    const fields = [...new Set([...Object.keys(before), ...Object.keys(after)])]
      .filter(key => !HISTORY_IGNORED.has(key) && !sameField(before[key], after[key]));
    const restored = { ...now }, moved: string[] = [];
    for (const key of fields) {
      // A rectangle's position and size are judged apart: undoing a drag restores only the
      // position, so a size someone else's rename produced (text auto-fit) is no conflict.
      const parts = key === 'collisionBox' ? rectangleParts(before[key], after[key], now[key]) : null;
      if (parts) {
        const changedParts = parts.filter(part => !sameField(before[key].shapes[0][part], after[key].shapes[0][part]));
        moved.push(...changedParts.filter(part => !sameField(now[key].shapes[0][part], after[key].shapes[0][part])).map(part => PART_NAMES[part]));
        const box = structuredClone(now[key]);
        for (const part of changedParts) box.shapes[0][part] = structuredClone(before[key].shapes[0][part]);
        restored[key] = box;
      } else if (!sameField(now[key], after[key])) moved.push(FIELD_NAMES[key] ?? key);
      else if (key in before) restored[key] = before[key]; else delete restored[key];
    }
    if (moved.length) throw new Error(`${moved.join('、')} 已被其他人修改，不能直接撤销；当前内容已保留`);
    return { id: change.id, before: now, after: restored };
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
      // Position and size merge apart (a re-measured size never conflicts with a move).
      : key === 'collisionBox' && rectangleParts(base[key], mine[key], theirs[key]) ? mergeRectangle(base[key], mine[key], theirs[key], conflicts)
      : (conflicts.push(key), theirs[key]);
    if (value !== undefined) result[key] = value;
  }
  if (conflicts.length) throw new Error(`对象 ${id} 的字段 ${conflicts.join('、')} 已被其他协作者改成不同的值`);
  return result;
}
/** Rebase one local change on the remote value with a field-level merge. */
function mergeRectangle(base: any, mine: any, theirs: any, conflicts: string[]) {
  const box = structuredClone(theirs);
  for (const part of ['location', 'size']) {
    const b = base.shapes[0][part], m = mine.shapes[0][part], t = theirs.shapes[0][part];
    if (equal(m, t) || equal(b, m)) continue;
    if (equal(b, t)) box.shapes[0][part] = structuredClone(m); else conflicts.push(part === 'location' ? '位置' : '大小');
  }
  return box;
}
export function rebaseChange(change: Change, remote: Objects): Change[] {
  const current = remote[change.id] ?? null;
  if (equal(current, change.after)) return [];
  if (equal(current, change.before)) return [{ ...change, before: current }];
  const after = mergeFields(change.id, change.before, change.after, current);
  return equal(after, current) ? [] : [{ id: change.id, before: current, after }];
}
/** Preserve disjoint edits, field by field; the same field changed differently is a conflict. */
export type Conflict = { id: string; base: Record<string, any> | null; mine: Record<string, any> | null; theirs: Record<string, any> | null; message: string };
/** Rebase change by change: one that cannot merge becomes a conflict (the remote value stays
 * on screen) and every other change still goes through, so a conflict never blocks the page. */
export function rebaseEach(base: Objects, local: Change[], remote: Objects,
  rebase: (base: Objects, local: Change[], remote: Objects) => Change[]): { changes: Change[]; conflicts: Conflict[] } {
  const changes: Change[] = [], conflicts: Conflict[] = [];
  for (const change of local) {
    try { changes.push(...rebase(base, [change], remote)); }
    catch (error) { conflicts.push({ id: change.id, base: change.before, mine: change.after, theirs: remote[change.id] ?? null, message: error instanceof Error ? error.message : String(error) }); }
  }
  return { changes, conflicts };
}
/** "Use mine": the current object with my edited fields (whole object if one side created/deleted it). */
export function resolveMine(conflict: Conflict, current: Record<string, any> | null) {
  const { base, mine } = conflict;
  if (!base || !mine || !current) return mine;
  const result: Record<string, any> = { ...current };
  for (const key of new Set([...Object.keys(base), ...Object.keys(mine)])) {
    if (equal(base[key], mine[key])) continue;
    if (key === 'collisionBox' && rectangleParts(base[key], mine[key], current[key])) {
      const box = structuredClone(current[key]);
      for (const part of ['location', 'size']) if (!equal(base[key].shapes[0][part], mine[key].shapes[0][part])) box.shapes[0][part] = structuredClone(mine[key].shapes[0][part]);
      result[key] = box;
    } else if (key in mine) result[key] = mine[key]; else delete result[key];
  }
  return result;
}
export function rebaseObjects(_base: Objects, local: Change[], remote: Objects): Change[] {
  return local.flatMap(change => rebaseChange(change, remote));
}
