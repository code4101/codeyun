/** CodeYun protocol 1 client. No editor, rendering or document-format dependency.
 * Providers own capture/apply/rebase and choose lease granularity. The shared
 * session owns authentication refresh, receipts, reconnect drafts and safe undo.
 * Browser drafts are recovery assistance, not a guarantee against tab/device loss.
 */
import { createDraftStore, tabId } from './draftStore.ts';
import { changed, differences, equal, fromWire, historyInverse, rebaseEach, rebaseObjects, reordersOnly, resolveMine, toWire, type Objects, type Change, type Conflict } from './objectState.ts';
import { createUuid } from '@/utils/randomId';
export type Credentials = { url: string; token: string };
type Peer = { id: string; userId: number; name: string; color: string; cursor?: { x: number; y: number }; selection: string[]; detailsOf?: string | null };
type Commit = { type: 'commit'; mutationId: string; changes: Change[]; tokens: Record<string, string> };
type Draft = { base: Objects; working: Objects; pending?: Commit };


export interface ObjectDocument {
  capture(): Promise<Objects>;
  apply(before: Objects, after: Objects): void;
  /** Load external assets referenced by `objects` (e.g. attachment references) before `apply`. */
  prepare?(objects: Objects): Promise<void>;
  /** Domain metadata follows undo/redo. Must preserve the affected object IDs. */
  prepareHistory?(before: Objects, after: Objects): Objects;
  /** Ignore provider-managed audit metadata only; authored content remains guarded. */
  historyMatches?(current: Record<string, any> | null, expected: Record<string, any> | null): boolean;
  rebase?(base: Objects, local: Change[], remote: Objects): Change[];
  isStructuralObject?(id: string): boolean;
  setEditable(editable: boolean): void;
  setSaveState(state: 'saved' | 'unsaved'): void;
  /** Durable log after `since` (GET …/ops?since=N). Lets a reconnect replay
   * missed commits through the same incremental path instead of the snapshot;
   * `reset` (gap, non-collaborative, hidden history) falls back to the snapshot. */
  operationsSince?(since: number): Promise<OperationsPage>;
}
/** The server takes at most 500 objects per lease/commit (MAX_BATCH); a larger flush (e.g. the
 * first save of an agent-built graph whose nodes the canvas re-measures) goes in batches: the
 * remainder keeps the session dirty and the flush loop commits it next. */
const MAX_COMMIT_OBJECTS = 400;
/** Canvas-derived re-measuring (only a rectangle's size, nothing the user leased) is saved
 * in the background: small batches, at most every DERIVED_INTERVAL_MS, never as an undo step,
 * and always after the user's own edits. */
const DERIVED_BATCH = 100, DERIVED_INTERVAL_MS = 1500;
function sizeOnly(change: Change) {
  const { before, after } = change;
  if (!before || !after) return false;
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(key => !equal(before[key], after[key]));
  if (keys.some(key => key !== 'collisionBox' && key !== 'updatedAt')) return false;
  if (!keys.includes('collisionBox')) return true;  // a timestamp the node timeline re-stamped after re-measuring
  const a = before.collisionBox?.shapes, b = after.collisionBox?.shapes;
  return Array.isArray(a) && Array.isArray(b) && a.length === 1 && b.length === 1 && equal(a[0]?.location, b[0]?.location);
}
export type CommitEntry = { revision: number; mutationId: string; changes: Change[] };
export type OperationsPage = { reset: boolean; revision?: number | null; hasMore?: boolean; operations?: CommitEntry[] };

export class ObjectSession {
  protected socket?: WebSocket;
  protected disposed = false;
  protected connected = false;
  protected blocked = false;
  protected peerId = '';
  protected revision = 0;
  protected base: Objects = {};
  protected tokens: Record<string, string> = {};
  protected peers: Peer[] = [];
  /** Objects whose local edit could not merge; resolved one by one (resolveConflict). */
  protected conflicts = new Map<string, Conflict>();
  protected locks: Record<string, { peerId: string; expiresIn: number }> = {};
  protected queue = Promise.resolve();
  protected saving?: Promise<void>;
  protected pending?: Commit;
  protected draft?: Draft;
  private drafts?: ReturnType<typeof createDraftStore>;
  protected undoStack: Change[][] = [];
  protected redoStack: Change[][] = [];
  protected requests = new Map<string, { resolve: (value: any) => void; reject: (reason: Error) => void; timer: ReturnType<typeof setTimeout> }>();
  protected interval!: ReturnType<typeof setInterval>;
  protected heartbeat!: ReturnType<typeof setInterval>;
  protected retry?: ReturnType<typeof setTimeout>;
  protected message = '正在连接协作服务…';
  protected dirty = false;
  protected restoringHistory = false;
  private derivedFollowUp = false;
  private initialized = false;
  private resetting = false;
  private snapshotNext = false;
  private settleFirst?: { resolve: () => void; reject: (error: Error) => void };
  /** Settles once: the first joined snapshot, or the first failure before it (refused, closed, no credentials). */
  readonly firstSnapshot = new Promise<void>((resolve, reject) => { this.settleFirst = { resolve, reject }; });
  get hasUnsaved() { return this.dirty || !!this.pending || this.blocked; }
  markDirty() { if (!this.readOnly) { this.dirty = true; void this.preserve().catch(error => this.fail(error)); } }


  constructor(protected readonly readOnly: boolean,
    private readonly credentials: () => Promise<Credentials>, draftKey: string,
    protected readonly publish: (type: string, payload: any) => void,
    private readonly document: ObjectDocument) {
    try {
      this.drafts = createDraftStore(draftKey, tabId(sessionStorage), localStorage);
      this.draft = this.drafts.read<Draft>() ?? JSON.parse(sessionStorage.getItem(draftKey) || 'null') ?? undefined;  // older tabs kept it per session
      sessionStorage.removeItem(draftKey); this.pending = this.draft?.pending;
    }
    catch { this.message = '本地草稿读取失败，请保留当前页面并下载文件'; this.blocked = true; }
    this.firstSnapshot.catch(() => {});
    this.document.setEditable(false);
  }
  /** Call after the provider's UI has initialized; dispose when the document closes. */
  start() {
    window.addEventListener('offline', this.offline);
    // Autosave only follows a reported edit (markDirty): an idle editor never captures the whole document.
    this.interval = setInterval(() => { this.render(); if (this.dirty && this.canFlush()) void this.flush(true).catch(() => {}); }, 300);
    window.addEventListener('pagehide', this.leave);
    this.heartbeat = setInterval(() => {
      this.drafts?.heartbeat();
      if (this.connected && !this.readOnly) void this.request({ type: 'renew', tokens: this.tokens }).then(result => {
        this.tokens = result.tokens; this.publishAccess();
      }).catch(() => {});
    }, 4000);
    void this.connect();
  }
  protected render() {}
  protected retainedObjects(): string[] { return []; }
  protected canFlush() { return true; }
  protected rebase(base: Objects, local: Change[], remote: Objects) {
    return (this.document.rebase ?? rebaseObjects)(base, local, remote);
  }
  access(id: string) {
    const lock = this.locks[id], owner = this.peers.find(peer => peer.id === lock?.peerId);
    return { readOnly: this.readOnly || !this.connected || this.blocked || !this.tokens[id],
      lockedBy: owner && owner.id !== this.peerId ? owner.name : undefined };
  }
  protected publishAccess() { this.publish('collaboration-access', { connected: this.connected, blocked: this.blocked }); }
  private async connect() {
    if (this.disposed) return;
    if (!navigator.onLine) { this.retry = setTimeout(() => void this.connect(), 1500); return; }
    try {
      const credentials = await this.credentials();
      if (this.disposed) return;
      const socket = this.socket = new WebSocket(credentials.url);
      socket.onopen = () => socket.send(JSON.stringify({ type: 'auth', token: credentials.token,
        pendingMutationIds: this.pending ? [this.pending.mutationId] : [],
        // Reconnect: ask for the operations after our revision instead of a full snapshot.
        ...(this.initialized && !this.snapshotNext ? { since: this.revision } : {}) }));
      socket.onmessage = event => {
        this.queue = this.queue.then(() => this.receive(JSON.parse(event.data))).catch(error => this.fail(error));
      };
      socket.onclose = () => {
        if (this.socket !== socket) return;
        this.connected = false; this.tokens = {}; this.document.setEditable(false);
        this.message = '连接已断开，编辑已暂停；正在重连…';
        for (const item of this.requests.values()) { clearTimeout(item.timer); item.reject(new Error('协作连接中断，本地修改已保留')); }
        this.requests.clear(); if (!this.resetting) void this.preserve(); this.publishAccess(); this.render();
        if (!this.initialized) this.settleFirst?.reject(new Error('协作连接未建立'));
        if (!this.disposed) this.retry = setTimeout(() => void this.connect(), 1500);
      };
    } catch (error) {
      this.message = String(error); this.render();
      if (!this.initialized) this.settleFirst?.reject(error instanceof Error ? error : new Error(String(error)));
      if (!this.disposed) this.retry = setTimeout(() => void this.connect(), 3000);
    }
  }

  /** A capture that differs from the server copy only in key order is adopted locally, never committed. */
  private withoutReorders(changes: Change[]) {
    const reorders = changes.filter(reordersOnly);
    if (reorders.length) this.base = changed(this.base, reorders);
    return changes.filter(change => !reordersOnly(change));
  }
  /** Edits travel as field patches; the pending mutation keeps whole changes for drafts and undo. */
  private wire(commit: Commit) { return { ...commit, changes: toWire(commit.changes) }; }
  /** The one incremental path for live WS commits and replayed log entries:
   * only the changed objects are applied (camera/selection untouched); our own
   * pending mutation is acknowledged, not reapplied. False on a revision gap. */
  protected async applyCommit(entry: CommitEntry): Promise<boolean> {
    if (entry.revision <= this.revision) return true;
    if (entry.revision !== this.revision + 1) return false;
    entry = { ...entry, changes: fromWire(this.base, entry.changes) };  // Live commits and replays may carry field patches.
    const own = this.pending?.mutationId === entry.mutationId;
    if (!own && !this.blocked) await this.document.prepare?.(Object.fromEntries(entry.changes.filter(change => change.after).map(change => [change.id, change.after!])));
    if (!own && !this.blocked) {
      const current = await this.document.capture(), local = differences(this.base, current);
      const remote = changed(this.base, entry.changes);
      try {
        const merged = rebaseEach(this.base, local, remote, (base, part, theirs) => this.rebase(base, part, theirs));
        for (const conflict of merged.conflicts) this.conflicts.set(conflict.id, conflict);
        this.document.apply(current, changed(remote, merged.changes));
        if (merged.conflicts.length) this.render();
        // The stage may derive fields from a remote edit (e.g. a renamed node resizes to its text).
        // Committing that is not this user's step: keep it off the undo stack.
        if (!local.length && differences(remote, await this.document.capture()).length) this.derivedFollowUp = true;
      }
      catch {
        await this.fail(new Error('远端修改与本地草稿冲突，请下载草稿后重新同步'));
      }
    }
    this.base = changed(this.base, entry.changes); this.revision = entry.revision;
    if (own) this.pending = undefined;
    return true;
  }
  /** Reconnect without a snapshot reload: replay the log since our revision.
   * Only for a clean, initialized session; any reset, gap, error or a result
   * that differs from the server snapshot falls back to the snapshot path. */
  private async resume(message: any): Promise<boolean> {
    if (!this.initialized || !this.document.operationsSince || this.pending || this.blocked || this.dirty
      || !(message.revision >= this.revision)) return false;
    if (differences(this.base, await this.document.capture()).length) return false;
    try {
      for (let page = 0; page < 20 && this.revision < message.revision; page++) {
        const result = await this.document.operationsSince(this.revision);
        if (result.reset) return false;
        for (const entry of result.operations ?? []) if (!await this.applyCommit(entry)) return false;
        if (!result.hasMore) break;
      }
    } catch { return false; }
    return this.revision === message.revision && equal(this.base, message.objects);
  }

  private async catchUp(target: number) {
    if (!this.document.operationsSince) return false;
    try {
      for (let page = 0; page < 40 && this.revision < target; page++) {
        const result = await this.document.operationsSince(this.revision);
        if (result.reset) return false;
        for (const entry of result.operations ?? []) if (!await this.applyCommit(entry)) return false;
        if (!result.hasMore) break;
      }
    } catch { return false; }
    return this.revision >= target;
  }

  private async receive(message: any) {
    if (message.type === 'joined' && message.resumed) {
      // Incremental join: the server's log was contiguous after our revision.
      this.peerId = message.peerId;
      for (const entry of message.operations ?? []) if (!await this.applyCommit(entry)) {
        this.snapshotNext = true; this.socket?.close(); return;
      }
      // A long gap arrives in pages: pull the rest from the log (any reset or gap → snapshot).
      if (message.hasMore && !await this.catchUp(message.revision)) { this.snapshotNext = true; this.socket?.close(); return; }
      if (this.pending) { this.pending = undefined; this.dirty = true; }  // Not committed: recommit from the working document.
      this.connected = true; this.resetting = false; this.snapshotNext = false;
      this.document.setEditable(!this.readOnly && !this.blocked);
      if (!this.blocked) this.message = this.readOnly ? '只读 · 已连接协作' : '协作已连接';
      await this.preserve(); this.publishAccess(); this.render();
    } else if (message.type === 'joined' && await this.resume(message)) {
      this.peerId = message.peerId; this.connected = true; this.resetting = false;
      this.document.setEditable(!this.readOnly && !this.blocked);
      if (!this.blocked) this.message = this.readOnly ? '只读 · 已连接协作' : '协作已连接';
      await this.preserve(); this.publishAccess(); this.render();
    } else if (message.type === 'joined') {
      this.peerId = message.peerId; this.revision = message.revision;
      await this.document.prepare?.(message.objects as Objects);
      const current = await this.document.capture(), server = message.objects as Objects;
      let projection = server;
      if (this.draft) {
        const baseline = this.draft.pending && message.accepted?.includes(this.draft.pending.mutationId)
          ? changed(this.draft.base, this.draft.pending.changes) : this.draft.base;
        try {
          const merged = rebaseEach(baseline, differences(baseline, this.draft.working), server, (base, part, theirs) => this.rebase(base, part, theirs));
          for (const conflict of merged.conflicts) this.conflicts.set(conflict.id, conflict);
          projection = changed(server, merged.changes);
        }
        catch {
          this.blocked = true; projection = this.draft.working;
          this.message = '重连后发现对象冲突。本地草稿已保留，请下载草稿后重新同步。';
        }
      }
      this.document.apply( current, projection);
      // A restored draft is an unsaved edit: autosave must pick it up without another event.
      if (differences(server, projection).length) this.dirty = true;
      this.base = server; this.pending = undefined; this.connected = true; this.initialized = true; this.resetting = false;
      this.document.setEditable(!this.readOnly && !this.blocked);
      if (!this.blocked) this.message = this.readOnly ? '只读 · 已连接协作' : '协作已连接';
      await this.preserve(); this.publishAccess(); this.render(); this.settleFirst?.resolve();
    } else if (message.type === 'presence') {
      this.peers = message.peers; this.locks = message.locks; this.render();
    } else if (message.type === 'cursor') {
      const peer = this.peers.find(item => item.id === message.peerId);
      if (peer) { peer.cursor = message.cursor; peer.selection = message.selection; peer.detailsOf = message.detailsOf ?? null; }
    } else if (message.type === 'commit' && message.revision > this.revision) {
      if (!await this.applyCommit(message)) { this.socket?.close(); return; }
    }
    const request = this.requests.get(message.id);
    if (request && ['locked', 'renewed', 'commit', 'error'].includes(message.type)) {
      clearTimeout(request.timer); this.requests.delete(message.id);
      message.type === 'error' ? request.reject(Object.assign(new Error(typeof message.detail === 'string' ? message.detail : message.detail?.message ?? '协作操作失败'),
        { code: message.code, objectId: message.detail?.objectId })) : request.resolve(message);
    } else if (message.type === 'error') {
      this.message = typeof message.detail === 'string' ? message.detail : '协作操作失败'; this.render();
    }
  }

  private request(payload: Record<string, any>): Promise<any> {
    if (!this.connected || this.socket?.readyState !== WebSocket.OPEN) return Promise.reject(new Error('协作连接尚未恢复'));
    const id = createUuid();
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { this.requests.delete(id); reject(new Error('协作响应超时，正在重新同步')); this.socket?.close(); }, 30_000);
      this.requests.set(id, { resolve, reject, timer }); this.socket!.send(JSON.stringify({ ...payload, id }));
    });
  }
  protected send(payload: Record<string, any>) {
    if (this.connected && this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(payload));
  }
  async acquire(ids: string[]) {
    if (this.readOnly || this.blocked || !this.connected) throw new Error('当前无法编辑，请等待协作连接恢复');
    const missing = [...new Set(ids)].filter(id => !this.tokens[id]);
    if (missing.length) {
      for (let attempt = 0; ; attempt++) {
        try { Object.assign(this.tokens, (await this.request({ type: 'acquire', objects: missing })).tokens); break; }
        catch (error) {
          const conflict = error as Error & { code?: number; objectId?: string };
          if (conflict.code !== 423 || !conflict.objectId || !this.document.isStructuralObject?.(conflict.objectId) || attempt >= 40) throw error;
          await new Promise(resolve => setTimeout(resolve, 50));
        }
      }
    }
    this.publishAccess();
  }
  /** `background` (the autosave tick and pointer-up) may hold derived re-measuring back; every
   * other caller (undo, edit commands, navigation) first saves everything, derived included. */
  async flush(background = false) {
    this.backgroundFlush = background;
    // A navigation flush must include edits made while its first ACK was in
    // flight. Autosave and host navigation share the same serialized writer.
    this.derivedWaiting = false;
    do { await this.flushOnce(); }
    while (this.dirty && this.connected && !this.blocked && !this.readOnly && !this.saving && !this.derivedWaiting);
  }
  private derivedWaiting = false;
  private backgroundFlush = false;
  private nextDerived = 0;
  private derived(change: Change) { return !this.tokens[change.id] && sizeOnly(change); }
  /** The user's edits first (all of them, up to the batch limit); derived re-measuring only alone, in small batches. */
  private prioritized(all: Change[], derived = (change: Change) => this.derived(change)) {
    const changes = this.withoutReorders(all), own = changes.filter(change => !derived(change));
    return own.length ? own.slice(0, MAX_COMMIT_OBJECTS) : changes.slice(0, DERIVED_BATCH);
  }
  private async flushOnce() {
    if (this.saving) return this.saving;
    if (this.readOnly) return;
    if (!this.connected || this.blocked) {
      if (this.hasUnsaved) throw new Error('协作尚未同步，本地修改已保留，请重连或下载草稿');
      return;
    }
    this.saving = (async () => {
      let current = await this.document.capture(), changes = this.prioritized(differences(this.base, current));
      if (!changes.length) { this.dirty = false; this.releaseUnselected(); return; }
      // Classified before leasing: once acquired, a re-measured object holds a token like a gesture.
      const derivedIds = new Set(this.withoutReorders(differences(this.base, current)).filter(change => this.derived(change)).map(change => change.id));
      const isDerived = (change: Change) => derivedIds.has(change.id) && sizeOnly(change);
      let derivedOnly = changes.every(isDerived);
      if (derivedOnly && this.backgroundFlush && performance.now() < this.nextDerived) { this.derivedWaiting = true; return; }
      await this.preserve(current);
      if (this.blocked) throw new Error(this.message);
      this.publish('status', { state: 'saving' });
      await this.acquire(changes.map(change => change.id));
      // While awaiting a short structural lease, remote disjoint insertions may
      // have been rebased into the working document. Use those new preconditions.
      current = await this.document.capture(); changes = this.prioritized(differences(this.base, current), isDerived);
      if (!changes.length) { this.dirty = false; this.releaseUnselected(); return; }
      derivedOnly = changes.every(isDerived);
      if (derivedOnly) this.nextDerived = performance.now() + DERIVED_INTERVAL_MS;
      await this.acquire(changes.map(change => change.id));
      this.pending = { type: 'commit', mutationId: createUuid(), changes, tokens: { ...this.tokens } };
      await this.preserve(current);
      try { await this.request(this.wire(this.pending)); }
      catch (error) {
        // Pages re-measuring the same nodes race; a derived batch that lost is dropped, not a
        // conflict: the winner's sizes arrive as a commit and nothing of the user's is involved.
        if (!derivedOnly || (error as { code?: number }).code !== 409) throw error;
        this.pending = undefined; this.nextDerived = performance.now() + DERIVED_INTERVAL_MS;
        await this.preserve(); this.releaseUnselected(); return;
      }
      if (this.derivedFollowUp || derivedOnly) this.derivedFollowUp = false; else { this.undoStack.push(changes); this.redoStack = []; }
      await this.preserve(); this.releaseUnselected();
      this.dirty = differences(this.base, await this.document.capture()).length > 0;
      this.document.setSaveState(this.dirty ? 'unsaved' : 'saved');
      this.publish('status', { state: this.dirty ? 'unsaved' : 'saved' });
    })().catch(async error => { if (this.connected) await this.fail(error); throw error; }).finally(() => { this.saving = undefined; });
    return this.saving;
  }
  private releaseUnselected() {
    const selected = new Set(this.retainedObjects());
    const keys = Object.keys(this.tokens).filter(key => !selected.has(key));
    if (keys.length) { this.send({ type: 'release', objects: keys }); keys.forEach(key => delete this.tokens[key]); }
  }
  protected async preserve(working?: Objects) {
    if (!this.initialized || this.readOnly || this.resetting) return;
    working ??= await this.document.capture();
    // Canvas-derived re-measuring alone is no user edit: nothing worth a recovery draft.
    if (!this.blocked && !this.pending && !differences(this.base, working).some(change => !sizeOnly(change))) {
      this.drafts?.remove(); this.draft = undefined; return;
    }
    this.draft = { base: this.base, working, pending: this.pending };
    try { this.drafts?.write(this.draft); }
    catch { this.message = '浏览器草稿空间不足，请立即下载当前文件'; this.blocked = true; this.document.setEditable(false); this.render(); }
  }
  private async fail(error: unknown) {
    this.blocked = true; this.document.setEditable(false); this.message = String(error);
    await this.preserve(); this.publishAccess(); this.publish('error', { message: this.message }); this.render();
  }
  private async history(from: Change[][], to: Change[][]) {
    if (this.restoringHistory) return;
    this.restoringHistory = true;
    try {
    await this.flush(); const previous = from[from.length - 1]; if (!previous) return;
    const action = (async () => {
    // Field level: only the fields this step changed must still hold its values.
    const matches = this.document.historyMatches ?? equal;
    const inverse = historyInverse(previous, this.base, matches);
    await this.acquire(inverse.map(change => change.id));
    try { historyInverse(previous, this.base, matches); }
    catch (error) { throw new Error(`获取编辑锁时对象已更新，撤销未执行：${error instanceof Error ? error.message : error}`); }
    const current = await this.document.capture();
    const restored = changed(current, historyInverse(previous, current, matches));
    const next = this.document.prepareHistory?.(current, restored) ?? restored;
    if (differences(current, next).some(change => !inverse.some(item => item.id === change.id))) throw new Error('撤销元数据超出已锁定对象');
    this.document.apply(current, next);
    // Commit the stage's own serialization of the restored objects (geometry and the node timeline
    // may normalize them); committing `next` left a phantom diff that autosave recorded as a new
    // step, clearing redo.
    const changes = differences(current, await this.document.capture());
    if (changes.some(change => !inverse.some(item => item.id === change.id))) throw new Error('撤销元数据超出已锁定对象');
      this.pending = { type: 'commit', mutationId: createUuid(), changes, tokens: { ...this.tokens } };
    await this.preserve(); await this.request(this.wire(this.pending)); from.pop(); to.push(changes); await this.preserve();
    })();
    this.saving = action;
    try { await action; }
    catch (error) { if (this.pending && this.connected) await this.fail(error); throw error; }
    finally { this.saving = undefined; }
    } finally { this.restoringHistory = false; }
  }
  /** Settle one conflict: keep the server's object, or put my edited fields back on it (then saved as usual). */
  async resolveConflict(id: string, choice: 'mine' | 'theirs') {
    const conflict = this.conflicts.get(id);
    if (!conflict) return;
    this.conflicts.delete(id);
    if (choice === 'mine') {
      const current = await this.document.capture(), mine = resolveMine(conflict, current[id] ?? null);
      const next = { ...current }; if (mine) next[id] = mine; else delete next[id];
      this.document.apply(current, next); this.dirty = true;
      void this.flush().catch(() => {});
    }
    this.render();
  }
  undo() { return this.history(this.undoStack, this.redoStack); }
  redo() { return this.history(this.redoStack, this.undoStack); }
  private offline = () => { this.socket?.close(); };
  private leave = () => { this.drafts?.leave(); };


  /** The provider must export/preserve the working copy before discarding it. */
  protected resetFromServer() {
    this.resetting = true;
    this.draft = undefined; this.pending = undefined; this.blocked = false;
    this.drafts?.remove(); this.socket?.close();
  }
  dispose() {
    this.disposed = true; clearInterval(this.interval); clearInterval(this.heartbeat); clearTimeout(this.retry);
    window.removeEventListener('offline', this.offline);
    window.removeEventListener('pagehide', this.leave); this.leave();
    void this.preserve(); this.socket?.close();
  }
}
