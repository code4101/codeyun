/** A workspace may host the editor's live title and actions in its Tool title bar. */
export interface NoteEditorHeaderTargets {
  title: HTMLElement | null;
  actions: HTMLElement | null;
}

/** Optional live destinations for auxiliary note tools. A null target means closed,
 * not inline: the editor remains the sole owner of drafts, actions and history. */
export interface NoteEditorToolTargets {
  utilities: HTMLElement | null;
}
