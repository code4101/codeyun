type StageLike = { uuid: string; isEditing?: boolean; children?: StageLike[] };

/** Leases kept between commits. Selecting an object, or reading its body, keeps
 * nothing: another page can still move, recolour or rename it. Only an object
 * whose title is being typed in place (and its group members) stays leased until
 * the edit ends. Every write still leases what it touches for its own commit:
 * gestures in ObjectCollaboration.pointerDown, body edits in editDetails (inline
 * bodies included) and flushes of captured differences; the lease is released
 * right after the commit lands. */
export function retainedLeaseIds(selected: StageLike[]): string[] {
  const ids = new Set<string>(), seen = new Set<string>();
  const visit = (object: StageLike | undefined) => {
    if (!object || seen.has(object.uuid)) return;
    seen.add(object.uuid); ids.add(object.uuid);
    if (Array.isArray(object.children)) object.children.forEach(visit);
  };
  selected.filter(object => object.isEditing).forEach(visit);
  return [...ids];
}
