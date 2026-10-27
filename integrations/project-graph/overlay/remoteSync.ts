import { equal, rebaseLocal, references, type Objects } from './graphObjects.ts';
import { reconcileSaved } from './saveMerge.ts';

const EMPTY: Objects = { '@order': { value: [] } };

/** Three-way merge of a remote save into the live canvas. Objects are merged by
 * stable UUID; the drawing order rebases independent inserts/deletes (so both
 * sides' appended nodes survive); same-field edits throw and the draft is kept. */
export function mergeRemote(base: Objects, local: Objects, remote: Objects): Objects {
  const result: Objects = {};
  for (const id of new Set([...Object.keys(base), ...Object.keys(local), ...Object.keys(remote)])) {
    if (id === '@order') continue;
    const b = base[id], l = local[id], r = remote[id];
    let value;
    if (equal(l, b)) value = r;
    else if (equal(r, b) || equal(l, r)) value = l;
    else if (b && l && r) value = reconcileSaved(b, l, r, `/${id}`);
    else throw new Error(`对象 ${id} 已被其他设备修改，当前草稿已保留`);
    if (value) result[id] = value;
  }
  const order = rebaseLocal(base, [{ id: '@order', before: base['@order'] ?? null, after: local['@order'] }], remote)[0]?.after
    ?? remote['@order'];
  result['@order'] = order;
  for (const id of order.value as string[]) if (!result[id]) throw new Error(`对象 ${id} 已被其他设备删除，当前草稿已保留`);
  for (const [id, value] of Object.entries(result)) if (!id.startsWith('@'))
    for (const target of references(value)) if (!result[target]) throw new Error(`对象 ${target} 已被其他设备删除，当前草稿已保留`);
  return result;
}

/** Iframe side of ordinary-mode live sync. The host only probes/reads; the
 * frame decides, applies in place, and only then lets the host advance its
 * revision/base (`remote-accept`). One pull runs at a time and callers must not
 * overlap it with a save (entry.tsx's save waits for `running`). */
export function createRemoteSync(deps: {
  request(type: string, payload: unknown): Promise<any>;
  read(bytes: Uint8Array): Promise<Objects>;
  /** Live canvas objects (may await attachment encoding). */
  local(): Promise<Objects>;
  /** Synchronous content stamp; also used to detect typing during `local()`. */
  version(): string;
  dirty(): boolean;
  /** A native text editor is open: its uncommitted DOM value isn't captured yet,
   * and replacing nodes under it would lose input. Defer the whole apply. */
  busy?(): boolean;
  /** Apply synchronously, then mark clean if the frame had no unsaved edits. */
  apply(current: Objects, next: Objects, clean: boolean): void;
  afterApply?(bytes: Uint8Array): Promise<void>;
  report(message: string): void;
  reopen(message: string): void;
}) {
  let known = 0, running: Promise<void> | null = null, stopped = false;
  const reported = new Set<string>();
  const once = (message: string) => { if (!reported.has(message)) { reported.add(message); deps.report(message); } };
  async function pull() {
    const response = await deps.request('remote-pull', { known });
    if (stopped || !response) return;
    if (response.reopen) { stopped = true; deps.reopen(String(response.reopen)); return; }
    if (!(response.bytes instanceof Uint8Array) || !(response.revision > known)) return;
    const [remote, base] = await Promise.all([deps.read(response.bytes),
      response.baseBytes instanceof Uint8Array && response.baseBytes.length ? deps.read(response.baseBytes) : EMPTY]);
    for (let attempt = 0; ; attempt++) {
      // Re-check after every await: stop/close or a newly opened editor wins.
      if (stopped || deps.busy?.()) return;
      const stamp = deps.version(), clean = !deps.dirty();
      const current = await deps.local();
      if (stopped || deps.busy?.()) return;
      // Typing during capture: retry on a fresh snapshot rather than drop it.
      if (deps.version() !== stamp) { if (attempt < 3) continue; return; }
      let next: Objects;
      // A clean canvas is exactly the host base; don't diff archive normalization.
      try { next = clean ? remote : mergeRemote(base, current, remote); } catch (error) {
        // Keep the live draft untouched; a later save uses the host's server merge.
        known = response.revision; once(error instanceof Error ? error.message : String(error)); return;
      }
      deps.apply(current, next, clean);
      break;
    }
    if (stopped) return;
    await deps.afterApply?.(response.bytes);
    if (stopped) return;
    await deps.request('remote-accept', { revision: response.revision });
    known = Math.max(known, response.revision);
  }
  return {
    pull() {
      if (stopped) return Promise.resolve();
      return running ??= pull().catch(error => { if (!stopped) once(error instanceof Error ? error.message : String(error)); })
        .finally(() => { running = null; });
    },
    get running() { return running; },
    stop() { stopped = true; },
  };
}
