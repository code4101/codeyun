import { documentRefOf } from '../../../frontend/src/plugins/modules/project-graph/documentRefs.ts';

type StageLike = { uuid: string; details?: unknown; children?: StageLike[] };

/** Leases kept while objects stay selected (and their group members).
 * A node whose body is an independent document is not kept: its body is saved
 * by the document's own versioned API, so selecting or reading it must not
 * stop others from moving, recolouring or renaming the node. Legacy inline
 * bodies are graph edits and keep the lease as before. Gestures still acquire
 * every touched object (ObjectCollaboration.pointerDown). */
export function retainedLeaseIds(selected: StageLike[]): string[] {
  const ids = new Set<string>(), seen = new Set<string>();
  const visit = (object: StageLike | undefined) => {
    if (!object || seen.has(object.uuid)) return;
    seen.add(object.uuid);
    if (!documentRefOf(object.details)) ids.add(object.uuid);
    if (Array.isArray(object.children)) object.children.forEach(visit);
  };
  selected.forEach(visit);
  return [...ids];
}
