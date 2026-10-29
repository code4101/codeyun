/** Node fields the upstream canvas does not model (today: `todo`) travel inside
 * each stage object like node times. The canvas entities lose unknown fields on
 * native undo/rehydration, so the values are kept per node UUID and merged back
 * on every capture: web edits, undo, saves and collaboration commits keep them.
 * Objects that carry a node define its extras (absent = cleared); a deleted node
 * is not captured, so its extras leave the document with it. */
export const NODE_EXTRAS = ['todo', 'todoLog'] as const;
type Extras = Partial<Record<(typeof NODE_EXTRAS)[number], unknown>>;
export type ExtraStore = Map<string, Extras>;

/** Adopt the extras of the given objects for the nodes currently on stage, and
 * mirror them onto the entities so a native save serializes them. */
export function adoptExtras(store: ExtraStore, stage: { uuid: string }[], objects: Record<string, any>) {
  for (const node of stage) {
    const value = objects[node.uuid];
    if (value && !String(node.uuid).startsWith('@')) {
      const extras: Extras = {};
      for (const key of NODE_EXTRAS) if (value[key] !== undefined) extras[key] = structuredClone(value[key]);
      if (Object.keys(extras).length) store.set(node.uuid, extras); else store.delete(node.uuid);
    }
    const target = node as any, extras = store.get(node.uuid);
    for (const key of NODE_EXTRAS) { if (extras?.[key] === undefined) delete target[key]; else target[key] = extras[key]; }
  }
}

/** Captured stage objects with each node's extras merged back in. */
export function withExtras(store: ExtraStore, objects: Record<string, any>): Record<string, any> {
  const result = { ...objects };
  for (const [id, value] of Object.entries(objects)) {
    if (id.startsWith('@') || !value || typeof value !== 'object') continue;
    const extras = store.get(id), next = { ...value };
    for (const key of NODE_EXTRAS) { if (extras?.[key] === undefined) delete next[key]; else next[key] = structuredClone(extras[key]); }
    result[id] = next;
  }
  return result;
}

/** The upstream serializer writes only its declared fields, so a native save
 * drops the extras. Put them back on the top-level stage items before the PRG
 * is written (returns the same array when nothing changes). */
export function injectExtras(stage: any[], captured: Record<string, any>): any[] {
  let changed = false;
  const result = stage.map(item => {
    const value = item && typeof item === 'object' ? captured[item.uuid] : undefined;
    if (!value) return item;
    const next = { ...item };
    for (const key of NODE_EXTRAS) {
      if (value[key] === undefined) { if (key in next) { delete next[key]; changed = true; } }
      else if (JSON.stringify(next[key]) !== JSON.stringify(value[key])) { next[key] = structuredClone(value[key]); changed = true; }
    }
    return next;
  });
  return changed ? result : stage;
}
