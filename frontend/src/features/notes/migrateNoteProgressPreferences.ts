/** Convert saved v2 note filters once when opening the workspace. */
export function migrateNoteProgressPreferences(value: unknown): unknown {
  const states: Record<string, string> = {
    idea: 'note', todo: 'idea', doing: 'todo', done: 'ratio', predone: 'ratio', delete: 'discarded',
  };
  const state = (old: unknown) => typeof old === 'string' && Object.prototype.hasOwnProperty.call(states, old) ? states[old] : old;
  const visit = (input: unknown): unknown => {
    if (Array.isArray(input)) return input.map(visit);
    if (!input || typeof input !== 'object') return input;
    const out = Object.fromEntries(Object.entries(input).map(([key, item]) => [key, visit(item)]));
    if (out.field === 'lifecycle_stage' || out.field === 'node_status') {
      out.field = 'progress_state';
      if ('value' in out) out.value = state(out.value);
      if (Array.isArray(out.values)) out.values = out.values.map(state);
    }
    if ('lifecycleStage' in out || 'nodeStatus' in out) {
      out.progressState = state(out.lifecycleStage ?? out.nodeStatus);
      delete out.lifecycleStage;
      delete out.nodeStatus;
    }
    return out;
  };
  return visit(value);
}
