import { Project, ProjectState } from '@/core/Project';
import { Settings } from '@/core/service/Settings';
import { HistoryManager } from '@/core/stage/stageManager/StageHistoryManager';
import { Vector } from '@graphif/data-structures';
import { toast } from 'sonner';
import { capture, captureStage, applyObjects } from './graphDocument';
import { differences } from './graphObjects';
import { projectNodeEdit } from './nodeTimeline';
import { nodeHistoryMatches } from './nodeTimestamps';
import { changeGallery, type GalleryCommand } from '../../../frontend/src/plugins/modules/project-graph/gallery.ts';
import { rebaseLocal } from './graphObjects';
import { attachmentCache } from './attachmentRefs';
import { bodyWriters, collaborationPanelVisible, peerMarks } from './collaborationPresence';
import { detailsTarget } from './selectionDetails';
import { retainedLeaseIds } from './leaseRetention';
import { ObjectSession, type Credentials } from '../../../frontend/src/features/collaboration/ObjectSession.ts';

/** Own operations are undone with their object preconditions. Native whole-file
 * history is deliberately replaced so undo cannot erase somebody else's edit. */
export class ObjectHistory extends HistoryManager {
  session?: ObjectCollaboration;
  constructor(private readonly graph: Project) { super(graph); }
  override recordStep() { this.graph.emit('stage-commit'); }
  override undo() { void this.session?.undo().catch(error => toast.error(error instanceof Error ? error.message : String(error))); }
  override redo() { void this.session?.redo().catch(error => toast.error(error instanceof Error ? error.message : String(error))); }
}

/** PG adapter: canvas gestures, native history and presence rendering only. */
export class ObjectCollaboration extends ObjectSession {
  private replaying = false;
  private pointerHeld = false;
  private gesture?: { down: PointerEvent; move?: PointerEvent; up?: PointerEvent };
  private lastCursor = 0;
  private cursorPoint: { x: number; y: number } | null = null;
  private sentDetails: string | null = null;
  private panel = document.createElement('div');
  private markers = document.createElement('div');
  private frame = 0;
  constructor(private readonly project: Project, readOnly: boolean,
    credentials: () => Promise<Credentials>, draftKey: string,
    publish: (type: string, payload: any) => void) {
    super(readOnly, credentials, draftKey, publish, {
      // Object storage keeps attachment references: new attachments are uploaded before the commit that uses them.
      capture: () => capture(project, async (blob, name) => {
        const { url, token } = await credentials(), address = new URL(url.replace(/^ws/, 'http'));
        address.pathname = address.pathname.replace(/\/collaboration\/socket$/, '/attachments'); address.search = `name=${encodeURIComponent(name)}`;
        const response = await fetch(address, { method: 'POST', body: blob, headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/octet-stream' } });
        if (!response.ok) throw new Error(`附件上传失败（${response.status}）`);
        return response.json();
      }), apply: (before, after) => applyObjects(project, before, after), rebase: rebaseLocal,
      prepare: objects => attachmentCache.prefetch(objects),
      prepareHistory: (before, next) => projectNodeEdit(project, before, next),
      historyMatches: nodeHistoryMatches,
      isStructuralObject: id => id === '@order',
      setEditable: editable => { Settings.viewerMode = !editable; },
      setSaveState: state => { project.projectState = state === 'saved' ? ProjectState.Saved : ProjectState.Unsaved; },
      // Reconnect replays GET …/ops?since=N (sibling of the socket path) instead of reloading the snapshot.
      operationsSince: async since => {
        const { url, token } = await credentials(), address = new URL(url.replace(/^ws/, 'http'));
        address.pathname = address.pathname.replace(/\/collaboration\/socket$/, '/ops'); address.search = `since=${since}`;
        const response = await fetch(address, { headers: { Authorization: `Bearer ${token}` } });
        return response.ok ? response.json() : { reset: true };
      },
    });
    this.panel.className = 'codeyun-collaboration'; this.panel.setAttribute('role', 'status');
    this.markers.className = 'codeyun-collaborators'; document.body.append(this.panel, this.markers);
    project.disposeService('historyManager'); project.loadService(ObjectHistory);
    (project.historyManager as ObjectHistory).session = this;
    project.canvas.element.addEventListener('pointerdown', this.pointerDown, true);
    project.canvas.element.addEventListener('pointermove', this.pointerMove, true);
    window.addEventListener('pointerup', this.pointerUp, true);
    window.addEventListener('pointercancel', this.pointerCancel, true);
    this.draw(); this.start();
  }
  protected override retainedObjects() { return retainedLeaseIds(this.project.stage.filter(item => item.isSelected) as any); }
  protected override canFlush() { return !this.pointerHeld; }
  private selected(): string[] { return this.project.stage.filter(item => item.isSelected).map(item => item.uuid); }
  private gestureObjects(target?: any): string[] {
    const objects = this.project.stage.filter(item => item.isSelected);
    if (target && !objects.includes(target)) objects.push(target);
    const ids = new Set<string>();
    const visit = (object: any) => { if (!object || ids.has(object.uuid)) return; ids.add(object.uuid); if (Array.isArray(object.children)) object.children.forEach(visit); };
    objects.forEach(visit); return [...ids];
  }
  private pointerDown = (event: PointerEvent) => {
    if (this.replaying || event.pointerType === 'touch' || event.button !== 0 || this.readOnly) return;
    const view = this.project.canvas.clientToView(event.clientX, event.clientY);
    const target = this.project.controllerUtils.getClickedStageObject(this.project.renderer.transformView2World(view));
    const ids = this.gestureObjects(target);
    this.pointerHeld = true;
    if (this.connected && !this.blocked && ids.every(id => this.tokens[id])) return;
    // Cancelling pointerdown also cancels the browser's focus move into this frame; keep it, or
    // keyboard commands (Ctrl+Z, Delete, F2) would still go to the host page after this gesture.
    window.focus();
    event.preventDefault(); event.stopImmediatePropagation();
    const gesture: NonNullable<typeof this.gesture> = this.gesture = { down: event };
    void this.acquire(ids).then(() => {
      if (this.gesture !== gesture) return;
      this.replaying = true;
      const dispatch = (source: PointerEvent) => this.project.canvas.element.dispatchEvent(new PointerEvent(source.type, source));
      dispatch(gesture.down); if (gesture.move) dispatch(gesture.move); if (gesture.up) dispatch(gesture.up);
    }).catch(error => toast.warning(String(error))).finally(() => { this.replaying = false; if (this.gesture === gesture) this.gesture = undefined; });
  };
  private pointerMove = (event: PointerEvent) => {
    if (event.pointerType === 'touch') return;
    if (this.gesture && !this.replaying) { this.gesture.move = event; event.stopImmediatePropagation(); }
    if (performance.now() - this.lastCursor < 100) return;
    this.lastCursor = performance.now();
    const point = this.project.renderer.transformView2World(this.project.canvas.clientToView(event.clientX, event.clientY));
    this.cursorPoint = { x: point.x, y: point.y }; this.sendPresence();
  };
  private sendPresence() {
    this.sentDetails = detailsTarget();
    this.send({ type: 'presence', cursor: this.cursorPoint, selection: this.selected(), detailsOf: this.sentDetails });
  }
  private pointerUp = (event: PointerEvent) => {
    if (this.replaying || event.pointerType === 'touch') return;
    this.pointerHeld = false;
    if (this.gesture) { this.gesture.up = event; event.stopImmediatePropagation(); }
    else queueMicrotask(() => void this.flush().catch(() => {}));
  };
  private pointerCancel = (event: PointerEvent) => {
    if (event.pointerType === 'touch') return;
    this.pointerHeld = false;
    this.gesture = undefined;
  };

  /** Body tool access: editable unless another peer holds the node. Viewing or writing a body never
   * holds the node lease (a linked document saves under its own version; a docId write leases briefly
   * via editDetails), so another page can still move the node meanwhile. */
  detailsAccess(id: string) {
    const access = this.access(id);
    return { ...access, readOnly: this.readOnly || !this.connected || this.blocked || !!access.lockedBy, graphReadOnly: this.readOnly, writers: bodyWriters(this.peers, this.peerId, id) };
  }
  async editDetails(id: string, edit: () => void) { await this.acquire([id]); edit(); await this.flush(); }
  /** Commands such as touch linking declare all affected endpoints before editing. */
  async editObjects(ids: string[], edit: () => void) { await this.acquire(ids); edit(); await this.flush(); }
  /** Clipboard mutations include graph objects, order, tags and new attachments. */
  async editProjection(edit: (before: Awaited<ReturnType<typeof capture>>) => Awaited<ReturnType<typeof capture>>) {
    await this.flush();
    for (let attempt = 0; attempt < 2; attempt++) {
      const before = await capture(this.project), next = edit(before);
      await this.acquire(differences(before, next).map(change => change.id));
    }
    const before = await capture(this.project), next = edit(before);
    await this.acquire(differences(before, next).map(change => change.id));
    // Recompute after every await so a concurrent commit cannot be overwritten.
    const current = await capture(this.project), after = projectNodeEdit(this.project, current, edit(current));
    applyObjects(this.project, current, after);
    this.project.historyManager.recordStep(); this.markDirty(); await this.flush();
  }
  async editGallery(command: GalleryCommand) {
    await this.flush();
    const id = crypto.randomUUID();
    // Recompute after acquiring leases: other peers may have committed while
    // we waited. Never apply a stale whole-stage projection over remote edits.
    let before = captureStage(this.project), next = changeGallery(before, command, id);
    await this.acquire(differences(before, next).map(change => change.id));
    before = captureStage(this.project); next = projectNodeEdit(this.project, before, changeGallery(before, command, id));
    await this.acquire(differences(before, next).map(change => change.id));
    before = captureStage(this.project); next = changeGallery(before, command, id);
    applyObjects(this.project, before, next);
    this.project.historyManager.recordStep(); this.markDirty();
    await this.flush();
  }
  protected override render() {
    this.panel.replaceChildren();
    // Alone and connected: an ordinary-looking file (no presence panel).
    this.panel.style.display = collaborationPanelVisible({ peers: this.peers, peerId: this.peerId, connected: this.connected, blocked: this.blocked }) ? '' : 'none';
    const status = document.createElement('span'); status.textContent = this.message; this.panel.append(status);
    for (const peer of this.peers) {
      const person = document.createElement('span'); person.textContent = peer.name + (peer.id === this.peerId ? '（我）' : '');
      person.style.borderColor = peer.color; person.className = 'collaborator'; this.panel.append(person);
    }
    if (this.blocked) {
      const recover = document.createElement('button'); recover.textContent = '下载草稿并重新同步';
      recover.onclick = async () => {
        this.publish('exported', { bytes: await this.project.getFileContent({ includeThumbnail: false }) });
        this.resetFromServer();
      };
      this.panel.append(recover);
    }
  }
  private drawn = '';
  private draw = () => {
    if (this.disposed) return;
    this.frame = requestAnimationFrame(this.draw);
    // Opening or switching the body tool is announced at once, not on the next pointer move.
    if (this.connected && detailsTarget() !== this.sentDetails) this.sendPresence();
    // Repaint only when someone else is here and presence, locks, commits or the camera changed.
    const others = this.peers.some(peer => peer.id !== this.peerId), camera = this.project.camera as any;
    const key = others || this.conflicts.size ? JSON.stringify([this.peers, this.locks, this.revision, [...this.conflicts.keys()], camera.location?.x, camera.location?.y, camera.currentScale, innerWidth, innerHeight]) : '';
    if (key === this.drawn) return;
    this.drawn = key;
    this.markers.replaceChildren();
    this.drawConflicts();
    if (!others) return;
    const label = (x: number, y: number, text: string, color: string, kind: string) => {
      const point = this.project.canvas.viewToClient(this.project.renderer.transformWorld2View(new Vector(x, y)));
      const item = document.createElement('div'); item.className = kind; item.textContent = text;
      Object.assign(item.style, { left: `${point.x}px`, top: `${point.y}px`, color, borderColor: color }); this.markers.append(item);
    };
    for (const peer of this.peers) if (peer.id !== this.peerId && peer.cursor) label(peer.cursor.x, peer.cursor.y, `↖ ${peer.name}`, peer.color, 'collaboration-cursor');
    // Others' selections: a coloured outline with their names; "在写正文" while their body tool shows it.
    for (const [id, marks] of peerMarks(this.peers, this.peerId)) {
      const shape = this.project.stage.find(item => item.uuid === id)?.collisionBox.shapes[0]?.getRectangle();
      if (!shape) continue;
      const corner = (x: number, y: number) => this.project.canvas.viewToClient(this.project.renderer.transformWorld2View(new Vector(x, y)));
      const start = corner(shape.location.x, shape.location.y), end = corner(shape.location.x + shape.size.x, shape.location.y + shape.size.y);
      const color = marks[0].peer.color, outline = document.createElement('div'); outline.className = 'collaboration-selection';
      Object.assign(outline.style, { left: `${start.x}px`, top: `${start.y}px`, width: `${end.x - start.x}px`, height: `${end.y - start.y}px`, borderColor: color });
      const name = document.createElement('span'); name.style.background = color;
      name.textContent = marks.map(mark => mark.peer.name + (mark.writing ? ' 在写正文' : '')).join('、');
      outline.append(name); this.markers.append(outline);
    }
    for (const [id, lease] of Object.entries(this.locks)) {
      if (lease.peerId === this.peerId) continue;
      const peer = this.peers.find(item => item.id === lease.peerId), object = this.project.stage.find(item => item.uuid === id);
      const shape = object?.collisionBox.shapes[0]?.getRectangle();
      if (peer && shape) label(shape.location.x, shape.location.y, `${peer.name} 正在编辑`, peer.color, 'collaboration-lock');
    }
  };
  /** A conflicted object gets ⚠ (hover: what conflicted) and two icon choices; nothing else blocks. */
  private drawConflicts() {
    for (const [id, conflict] of this.conflicts) {
      const shape = this.project.stage.find(item => item.uuid === id)?.collisionBox.shapes[0]?.getRectangle();
      const at = shape ? this.project.canvas.viewToClient(this.project.renderer.transformWorld2View(new Vector(shape.location.x + shape.size.x, shape.location.y))) : null;
      const box = document.createElement('div'); box.className = 'collaboration-conflict';
      Object.assign(box.style, at ? { left: `${at.x}px`, top: `${at.y}px` } : { right: '12px', top: `${48 + 28 * box.childElementCount}px` });
      const icon = document.createElement('span'); icon.textContent = '⚠'; icon.title = conflict.message.replace(/^对象 \S+ 的/, '');
      const button = (text: string, title: string, choice: 'mine' | 'theirs') => {
        const element = document.createElement('button'); element.textContent = text; element.title = title;
        element.onclick = event => { event.stopPropagation(); void this.resolveConflict(id, choice); };
        return element;
      };
      box.append(icon, button('✎', '用我的修改', 'mine'), button('↺', '用服务器的版本', 'theirs'));
      this.markers.append(box);
    }
  }
  override dispose() {
    super.dispose(); cancelAnimationFrame(this.frame);
    this.project.canvas.element.removeEventListener('pointerdown', this.pointerDown, true);
    this.project.canvas.element.removeEventListener('pointermove', this.pointerMove, true);
    window.removeEventListener('pointerup', this.pointerUp, true);
    window.removeEventListener('pointercancel', this.pointerCancel, true);
    this.panel.remove(); this.markers.remove();
  }
}
