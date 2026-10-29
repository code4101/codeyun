/** Canvas look of a graph todo node (field `todo`, see backend project_graph/todos.py):
 * unfinished (todo/doing) keeps its colours very faint, paused turns grey, done
 * and ordinary nodes render unchanged. */
export type TodoAppearance = { alpha: number; filter?: string } | null;

export function todoAppearance(node: { todo?: unknown }): TodoAppearance {
  const status = node && typeof node.todo === 'object' && node.todo ? (node.todo as { status?: unknown }).status : undefined;
  if (status === 'todo' || status === 'doing') return { alpha: 0.35 };
  if (status === 'shelved' || status === 'paused' || status === 'merged' || status === 'dropped') return { alpha: 0.6, filter: 'grayscale(1)' };
  return null;
}
