// Shared note editing state. Hosts supply presentation inputs and handle UI messages.

import type { NoteNode } from '@/api/noteRepository';
import type { InheritedNoteField } from './components/NoteCustomFields';
import type { SharedNoteEditorViewModel } from './components/SharedNoteEditorView';
import type { NodeTypeItem } from './nodeConfig';
import type { NoteBodyEditKind, SharedNoteBodyProps } from './body-tools/SharedNoteBody';
import { readPlateContent, writePlateContent } from '@/components/rich-text/plateDocument';
import type { PlateEditorHandle } from '@/components/rich-text/plateFrameController';
import {
  applyEditableNoteSnapshot,
  cloneEditableNoteSnapshot,
  convertNoteCustomFieldValue,
  createEditableNoteSnapshot,
  createNoteCustomFieldItem,
  noteCustomFieldItemsToList,
  noteCustomFieldsToItems,
  normalizeNoteCustomFieldType,
  type EditableNotePatch,
  type EditableNoteExpectedFields,
  type EditableNoteSnapshot,
  type EditableNoteSaveResult,
  type NoteCustomFieldItem,
  type NoteCustomFieldType
} from '@/features/notes/noteAutoSave';
import {
  evaluateCompletionProgressExpr,
  getCompletionProgressExprFromCustomFields,
  mergeEditableCustomFieldsWithSystemFields,
  normalizeCompletionProgressExpr,
  stripNoteSystemCustomFields,
} from '@/features/notes/noteProgress';
import { NOTE_WEIGHT_DEFAULT, normalizeNoteWeight } from '@/features/notes/noteWeight';
import type { NoteEditorHeaderTargets, NoteEditorToolTargets } from '@/features/notes/noteEditorHeader';
import { createNoteEditorPersistence, NOTE_CONTENT_SAVE_DELAY_MS, type NoteConflictRequest } from '@/features/notes/noteEditorPersistence';
import { adoptSubmittedConversation, requestErrorText, type AgentTask, type PlateDraftSubmission, type SubmitDraftBody } from '../agent-tasks/agentTaskModel';
import {
  derivePrimaryCategory,
  deriveLegacySemanticsFromTaxonomy,
  deriveNoteTaxonomyFromLegacy,
  NOTE_CATEGORY_DEFAULT,
  NOTE_FORM_DEFAULT,
  NOTE_SCENE_DEFAULT,
  normalizeNoteCategories
} from '@/features/notes/noteSemantics';

export interface NoteEditorOptions {
  modelValue?: NoteNode;
  headerTargets?: NoteEditorHeaderTargets;
  toolTargets?: NoteEditorToolTargets;
  loading?: boolean;
  readonly?: boolean;
  emptyText?: string;
  showPrivateToggle?: boolean;
  lockTitle?: boolean;
  lockNodeType?: boolean;
  lockNoteForm?: boolean;
  readonlyPresentation?: boolean;
  /** Host-controlled reading view. The original note data stays untouched while
   * the body is presented as a tool; switching this off mounts the real editor. */
  bodyReading?: boolean;
  /** Embedded presentation (e.g. a pgraph body panel): body only, the host owns the title;
   * metadata, custom fields and history stay on the standalone document page. */
  compact?: boolean;
  editorLayout?: 'fill' | 'flow';
  editorMinHeight?: number;
  draftStorageKey?: string | null;
  /** Independent document identity (/api/note-docs ref) for explicit
   * conversation submission. Hosts without it never offer local agent runs. */
  agentDocumentId?: string | null;
  onSave?: (note: NoteNode, patch?: EditableNotePatch, expectedFields?: EditableNoteExpectedFields) => Promise<EditableNoteSaveResult>;
  onSaveKeepalive?: (note: NoteNode, patch?: EditableNotePatch, expectedFields?: EditableNoteExpectedFields) => void;
}
interface NoteEditorEvents {
  onUpdate(note: NoteNode): void
  onSaved(note: NoteNode): void
  onDraft(note: NoteNode): void
  onDirty(dirty: boolean): void
  onEditBody(): void
  onViewChange(): void
  notice: SharedNoteBodyProps['onNotice']
  chooseConflict(request: NoteConflictRequest, format?: string): Promise<boolean>
  agent?: {
    connect(documentId: string): {
      capability(): Promise<boolean | null>
      submitted(task: AgentTask): void
      release(): void
    }
    submit(body: SubmitDraftBody): Promise<{ task: AgentTask | null; document: NoteNode | null }>
  }
}

interface NoteEditorViewOptions {
  categories: readonly NodeTypeItem[]
  onCategoryOpen(): void
  onCategoryHelp(): void
  onCategoryManage(): void
}

interface LocalNoteHistoryEntry {
  snapshot: EditableNoteSnapshot;
  key: string;
  reason: string;
  createdAt: number;
}

const META_SAVE_DELAY_MS = 500;
const LOCAL_NOTE_UNDO_STACK_LIMIT = 40;
const CUSTOM_FIELDS_COLLAPSED_KEY = 'codeyun.note-editor.custom-fields-collapsed.v1';
const CUSTOM_FIELDS_COLLAPSED_EVENT = 'codeyun:note-editor-custom-fields-collapsed';

export function createNoteEditorSession(props: Readonly<NoteEditorOptions>, events: NoteEditorEvents) {
  let disposed = false;
  let documentGeneration = 0;
  const effectiveEditorLayout = () => props.editorLayout || 'fill';
  let currentNote: NoteNode | undefined;
  let showHistory = false;
  const effectiveReadonly = () => Boolean(props.readonly) || currentNote?.can_edit === false;
  const titleReadonly = () => effectiveReadonly() || Boolean(props.lockTitle);
  const nodeTypeReadonly = () => effectiveReadonly() || Boolean(props.lockNodeType);
  const formReadonly = () => effectiveReadonly() || Boolean(props.lockNoteForm);
  const resolvedShowPrivateToggle = () => Boolean(props.showPrivateToggle);
  const readonlyPresentationActive = () => Boolean(props.readonlyPresentation) && effectiveReadonly();
  const bodyReadingActive = () => Boolean(props.bodyReading);
  const detailedHeaderActive = () => !readonlyPresentationActive() && !props.compact;
  const isReady = () => !!currentNote && currentNote.content !== undefined;
  const isOneNoteImportedNote = () => {
    const source = String(getStoredCustomFieldValue(currentNote?.custom_fields, 'source') ?? '');
    const sourceKind = String(getStoredCustomFieldValue(currentNote?.custom_fields, 'source_kind') ?? '');
    return source.startsWith('onenote') || sourceKind === 'onenote_page';
  };
  const showSourceHtmlEditor = () => (
    currentNote?.format_type !== 'plate'
    && isOneNoteImportedNote()
    && !bodyReadingActive()
    && !readonlyPresentationActive()
    && Boolean(currentNote?.content)
  );

  let customFieldsList: NoteCustomFieldItem[] = [];
  let localUndoStack: LocalNoteHistoryEntry[] = [];
  let localRedoStack: LocalNoteHistoryEntry[] = [];
  let customFieldsCollapsed = readCustomFieldsCollapsed();
  let inheritedDirectFields: Record<string, InheritedNoteField> = {};
  let inheritedAncestorFields: Record<string, InheritedNoteField> = {};
  let inheritedFieldSource: NoteNode['inherited_fields'] | null = null;
  let suppressLocalHistory = false;
  let activeLocalEditHistoryEntry: LocalNoteHistoryEntry | null = null;
  let activeLocalEditHistoryCommitted = false;

  function readCustomFieldsCollapsed() {
    try { return typeof window !== 'undefined' && window.localStorage.getItem(CUSTOM_FIELDS_COLLAPSED_KEY) === '1'; }
    catch { return false; }
  }

  const setCustomFieldsCollapsed = (collapsed: boolean, options: { broadcast?: boolean } = {}) => {
    customFieldsCollapsed = collapsed;
    if (typeof window === 'undefined') return;
    try { window.localStorage.setItem(CUSTOM_FIELDS_COLLAPSED_KEY, collapsed ? '1' : '0'); }
    catch { /* The open editor still retains the preference. */ }
    if (options.broadcast !== false) {
      window.dispatchEvent(new CustomEvent(CUSTOM_FIELDS_COLLAPSED_EVENT, { detail: { collapsed } }));
    }
  };

  const toggleCustomFieldsCollapsed = () => {
    setCustomFieldsCollapsed(!customFieldsCollapsed);
  };

  const handleCustomFieldsCollapsedStorage = (event: StorageEvent) => {
    if (event.key !== CUSTOM_FIELDS_COLLAPSED_KEY || event.newValue == null) return;
    syncCollapsedPreference(event.newValue === '1');
  };

  const handleCustomFieldsCollapsedEvent = (event: Event) => {
    const collapsed = (event as CustomEvent<{ collapsed?: unknown }>).detail?.collapsed;
    if (typeof collapsed === 'boolean') syncCollapsedPreference(collapsed);
  };

  function syncCollapsedPreference(collapsed: boolean) {
    if (disposed || customFieldsCollapsed === collapsed) return;
    customFieldsCollapsed = collapsed;
    events.onViewChange();
  }

  const completionProgressExpr = () => normalizeCompletionProgressExpr(currentNote?.completion_progress_expr);
  const customFieldsTotalCount = () => (
    customFieldsList.length + Object.keys(inheritedDirectFields).length + Object.keys(inheritedAncestorFields).length
  );

  const getStoredCustomFieldValue = (fields: unknown, key: string): unknown => {
    if (!Array.isArray(fields)) return undefined;
    for (const item of fields) {
      if (Array.isArray(item) && item[0] === key) return item[2];
      if (item && typeof item === 'object') {
        const record = item as Record<string, unknown>;
        if ((record.key === key || record.name === key) && 'value' in record) return record.value;
      }
    }
    return undefined;
  };

  const onStartChange = (value: number, part: 'date' | 'time') => {
    if (!currentNote || effectiveReadonly() || currentNote.start_at === value) return;
    pushLocalUndoSnapshot(`start-${part}`);
    currentNote.start_at = value;
    queueMetaAutoSave();
  };

  const buildStoredCustomFields = () => mergeEditableCustomFieldsWithSystemFields(
    currentNote?.custom_fields,
    noteCustomFieldItemsToList(customFieldsList),
    currentNote?.completion_progress_expr ?? null
  );

  const syncCompletionProgressState = (
    customFields: unknown,
    source?: Partial<NoteNode> | null
  ) => {
    if (!currentNote) return;
    const expr = normalizeCompletionProgressExpr(
      source?.completion_progress_expr ?? getCompletionProgressExprFromCustomFields(customFields)
    );
    currentNote.completion_progress_expr = expr || null;
    currentNote.completion_progress = evaluateCompletionProgressExpr(expr);
  };

  const buildCurrentSnapshot = (): EditableNoteSnapshot | null => createEditableNoteSnapshot(currentNote, buildStoredCustomFields());

  const getLocalHistorySnapshotKey = (snapshot: EditableNoteSnapshot) => JSON.stringify(snapshot);

  const trimLocalHistoryStack = (stack: LocalNoteHistoryEntry[]) => {
    while (stack.length > LOCAL_NOTE_UNDO_STACK_LIMIT) {
      stack.shift();
    }
  };

  const createLocalHistoryEntry = (reason: string): LocalNoteHistoryEntry | null => {
    if (suppressLocalHistory || effectiveReadonly()) return null;
    const snapshot = buildCurrentSnapshot();
    if (!snapshot) return null;
    const clonedSnapshot = cloneEditableNoteSnapshot(snapshot);
    return {
      snapshot: clonedSnapshot,
      key: getLocalHistorySnapshotKey(clonedSnapshot),
      reason,
      createdAt: Date.now()
    };
  };

  const pushLocalUndoEntry = (
    entry: LocalNoteHistoryEntry | null | undefined,
    options: { skipCurrentCompare?: boolean } = {}
  ) => {
    if (!entry || suppressLocalHistory) return;
    const currentSnapshot = buildCurrentSnapshot();
    if (!currentSnapshot) return;
    if (!options.skipCurrentCompare && getLocalHistorySnapshotKey(currentSnapshot) === entry.key) return;
    const lastEntry = localUndoStack[localUndoStack.length - 1];
    if (lastEntry?.key === entry.key) return;
    localUndoStack.push(entry);
    trimLocalHistoryStack(localUndoStack);
    localRedoStack = [];
  };

  const pushLocalUndoSnapshot = (reason: string) => {
    pushLocalUndoEntry(createLocalHistoryEntry(reason), { skipCurrentCompare: true });
  };

  const resetLocalUndoHistory = () => {
    localUndoStack = [];
    localRedoStack = [];
    activeLocalEditHistoryEntry = null;
    activeLocalEditHistoryCommitted = false;
  };

  const beginLocalEditHistory = (reason: string) => {
    if (effectiveReadonly()) return;
    activeLocalEditHistoryEntry = createLocalHistoryEntry(reason);
    activeLocalEditHistoryCommitted = false;
  };

  const recordLocalEditHistory = (reason: string) => {
    if (activeLocalEditHistoryCommitted) return;
    if (!activeLocalEditHistoryEntry) {
      activeLocalEditHistoryEntry = createLocalHistoryEntry(reason);
    }
    pushLocalUndoEntry(activeLocalEditHistoryEntry);
    activeLocalEditHistoryCommitted = true;
  };

  const endLocalEditHistory = () => {
    activeLocalEditHistoryEntry = null;
    activeLocalEditHistoryCommitted = false;
  };

  const restoreLocalHistorySnapshot = (snapshot: EditableNoteSnapshot) => {
    if (!currentNote) return;
    suppressLocalHistory = true;
    try {
      syncCurrentNoteFromSnapshot(cloneEditableNoteSnapshot(snapshot), currentNote);
      if (currentNote) {
        events.onSaved(currentNote);
      }
    } finally {
      suppressLocalHistory = false;
    }
    queueAutoSave({ immediate: true, delayMs: 0 });
  };

  const undoLocalNoteChange = () => {
    const entry = localUndoStack.pop();
    if (!entry) return false;
    const currentEntry = createLocalHistoryEntry('redo');
    if (currentEntry) {
      localRedoStack.push(currentEntry);
      trimLocalHistoryStack(localRedoStack);
    }
    restoreLocalHistorySnapshot(entry.snapshot);
    return true;
  };

  const redoLocalNoteChange = () => {
    const entry = localRedoStack.pop();
    if (!entry) return false;
    const currentEntry = createLocalHistoryEntry('undo');
    if (currentEntry) {
      localUndoStack.push(currentEntry);
      trimLocalHistoryStack(localUndoStack);
    }
    restoreLocalHistorySnapshot(entry.snapshot);
    return true;
  };

  const isUndoShortcut = (event: KeyboardEvent) => (
    (event.ctrlKey || event.metaKey)
    && !event.altKey
    && event.key.toLowerCase() === 'z'
    && !event.shiftKey
  );

  const isRedoShortcut = (event: KeyboardEvent) => (
    (event.ctrlKey || event.metaKey)
    && !event.altKey
    && (
      event.key.toLowerCase() === 'y'
      || (event.key.toLowerCase() === 'z' && event.shiftKey)
    )
  );

  const shouldLetFocusedEditorHandleUndoRedo = (target: EventTarget | null) => {
    if (!(target instanceof HTMLElement)) return false;
    if (target.closest('[data-slate-editor]')) return true;
    if (target.closest('.field-richtext-editor')) return true;
    if (target.closest('.title-input, .field-key, .field-value, .progress-expr-input, .source-html-preview')) {
      return true;
    }
    const tagName = target.tagName.toLowerCase();
    if (tagName === 'input' || tagName === 'textarea' || target.isContentEditable) return true;
    return false;
  };

  const handleLocalUndoRedoKeydown = (event: KeyboardEvent) => {
    if (effectiveReadonly() || event.defaultPrevented) return;
    if (!isUndoShortcut(event) && !isRedoShortcut(event)) return;
    if (shouldLetFocusedEditorHandleUndoRedo(event.target)) return;

    const handled = isUndoShortcut(event)
      ? undoLocalNoteChange()
      : redoLocalNoteChange();
    if (!handled) return;
    event.preventDefault();
    event.stopPropagation();
  };

  const normalizeIncomingNote = (note: NoteNode) => {
    const cloned = JSON.parse(JSON.stringify(note)) as NoteNode;
    if (cloned.start_at && cloned.start_at < 10000000000) cloned.start_at *= 1000;
    if (cloned.updated_at && cloned.updated_at < 10000000000) cloned.updated_at *= 1000;
    if (cloned.created_at && cloned.created_at < 10000000000) cloned.created_at *= 1000;
    const hasExplicitCategories = Array.isArray(cloned.note_categories);
    const hasLegacyCategoryInput = (Array.isArray(cloned.note_types) && cloned.note_types.length > 0)
      || (typeof cloned.node_type === 'string' && cloned.node_type.trim() && !['note', 'doc', 'memo'].includes(cloned.node_type.trim()));
    const taxonomy: ReturnType<typeof deriveNoteTaxonomyFromLegacy> & Partial<Pick<NoteNode, 'note_types' | 'node_type' | 'note_kind'>> =
      Array.isArray(cloned.note_categories) || cloned.primary_category
      ? deriveLegacySemanticsFromTaxonomy(
        cloned.note_categories,
        cloned.primary_category ?? (hasExplicitCategories ? null : NOTE_CATEGORY_DEFAULT),
        cloned.note_form ?? NOTE_FORM_DEFAULT,
        cloned.note_scene ?? cloned.note_kind ?? NOTE_SCENE_DEFAULT,
      )
      : (cloned.note_form || cloned.note_scene) && !hasLegacyCategoryInput
        ? deriveLegacySemanticsFromTaxonomy(
          [],
          null,
          cloned.note_form ?? NOTE_FORM_DEFAULT,
          cloned.note_scene ?? cloned.note_kind ?? NOTE_SCENE_DEFAULT,
        )
      : deriveNoteTaxonomyFromLegacy(
        cloned.note_types,
        cloned.node_type ?? 'note',
        cloned.note_kind ?? NOTE_SCENE_DEFAULT,
      );
    cloned.note_categories = taxonomy.note_categories;
    cloned.primary_category = taxonomy.primary_category;
    cloned.note_form = taxonomy.note_form;
    cloned.note_scene = taxonomy.note_scene;
    cloned.note_types = taxonomy.note_types ?? cloned.note_types;
    cloned.node_type = taxonomy.node_type ?? cloned.node_type;
    cloned.note_kind = taxonomy.note_kind ?? cloned.note_kind;
    cloned.can_edit = Boolean(cloned.can_edit);
    return cloned;
  };

  const cloneInheritedFieldSource = (source: NoteNode['inherited_fields'] | null | undefined) => (
    source ? JSON.parse(JSON.stringify(source)) as NoteNode['inherited_fields'] : null
  );

  const assignInheritedField = (
    target: Record<string, InheritedNoteField>,
    ownKeys: Set<string>,
    seenInheritedKeys: Set<string>,
    key: unknown,
    type: unknown,
    value: unknown
  ) => {
    if (typeof key !== 'string') return;
    const normalizedKey = key.trim();
    if (!normalizedKey || ownKeys.has(normalizedKey) || seenInheritedKeys.has(normalizedKey)) return;
    target[normalizedKey] = {
      type: normalizeNoteCustomFieldType(type),
      value: typeof value === 'boolean' || typeof value === 'number' ? value : String(value ?? '')
    };
    seenInheritedKeys.add(normalizedKey);
  };

  const refreshInheritedFields = (source?: Partial<NoteNode> | null) => {
    inheritedDirectFields = Object.create(null);
    inheritedAncestorFields = Object.create(null);
    if (source?.inherited_fields) {
      inheritedFieldSource = cloneInheritedFieldSource(source.inherited_fields);
    }

    const inheritedFields = source?.inherited_fields || inheritedFieldSource;
    if (!inheritedFields) return;

    const ownKeys = new Set(customFieldsList.map(item => item.key.trim()).filter(Boolean));
    const seenInheritedKeys = new Set<string>();
    const appendFields = (target: Record<string, InheritedNoteField>, list: unknown) => {
      if (!Array.isArray(list)) return;
      list.forEach(item => {
        if (Array.isArray(item) && item.length >= 3) {
          assignInheritedField(target, ownKeys, seenInheritedKeys, item[0], item[1], item[2]);
        }
      });
    };

    appendFields(inheritedDirectFields, inheritedFields.direct);
    appendFields(inheritedAncestorFields, inheritedFields.ancestors);
  };

  const syncCurrentNoteFromSnapshot = (snapshot: EditableNoteSnapshot, source?: NoteNode | null) => {
    const note = source ? { ...currentNote, ...source } : currentNote;
    if (!note) return;
    currentNote = applyEditableNoteSnapshot(note, snapshot);
    syncCompletionProgressState(snapshot.custom_fields, source);
    customFieldsList = noteCustomFieldsToItems(stripNoteSystemCustomFields(snapshot.custom_fields));
    refreshInheritedFields(source ?? currentNote);
    events.onViewChange();
    if (currentNote) events.onUpdate(currentNote);
  };

  let plateEditorRef: PlateEditorHandle | null = null;

  const persistence = createNoteEditorPersistence({
    getSnapshot: buildCurrentSnapshot,
    getNote: () => currentNote,
    normalize: normalizeIncomingNote,
    apply: syncCurrentNoteFromSnapshot,
    onSwitch(note) {
      documentGeneration += 1;
      resetLocalUndoHistory();
      showHistory = false;
      inheritedFieldSource = null;
      if (note) return;
      currentNote = undefined;
      customFieldsList = [];
      refreshInheritedFields(null);
      events.onViewChange();
    },
    onSaved: () => { if (currentNote) events.onSaved(currentNote); },
    onDraft: note => events.onDraft(note),
    onDirty: events.onDirty,
    onCleanLoad: () => { showHistory = false; events.onViewChange(); },
    captureBody: () => plateEditorRef?.captureSnapshot(),
    chooseConflict: request => events.chooseConflict(request, currentNote?.format_type),
    onExpiredDraft: () => events.notice({ kind: 'info', message: '发现过期本地草稿，已忽略' }),
    onServerChosen: () => events.notice({ kind: 'info', message: '已使用服务器版本' }),
    onError: error => console.error(error),
  });

  /** Persist everything typed so far: pull the Plate frame's final keystroke,
   * then save through the regular autosave (drafts and conflicts included).
   * Hosts call this before switching documents or leaving edit mode. */
  async function flush(): Promise<boolean> {
    await plateEditorRef?.flush();
    // False: still unsaved (retrying); the local draft keeps the edits.
    return persistence.hasUnsavedChanges() ? persistence.flush() : true;
  }

  async function organize() {
    if (effectiveReadonly() || currentNote?.format_type !== 'plate' || !plateEditorRef) throw new Error('请先切换到 Plate 正文编辑模式');
    const result = await plateEditorRef.organize();
    if (!await flush()) throw new Error('整理已保留为本地草稿，尚未保存，请重试保存');
    return result;
  }
  /** Caret into the Plate body; false while it is not mounted yet. */
  const focus = () => { if (!plateEditorRef) return false; plateEditorRef.focus(); return true; };

  // Conversation submit: the server verifies the stored draft, so save first,
  // then adopt the returned document in place (only this body reloads).
  let agentTasks: ReturnType<NonNullable<NoteEditorEvents['agent']>['connect']> | null = null;

  const agentDocumentActive = () => Boolean(agentTasks) && !effectiveReadonly();
  const agentCapability = () => agentTasks?.capability() ?? Promise.resolve(false);
  async function submitPlateDraft(submission: PlateDraftSubmission): Promise<{ notice?: string }> {
    const documentId = props.agentDocumentId;
    const noteId = currentNote?.id;
    const tasks = agentTasks;
    const agent = events.agent;
    const stillCurrent = () => !disposed && props.agentDocumentId === documentId && currentNote?.id === noteId && agentTasks === tasks;
    if (!documentId || !agent || !stillCurrent() || effectiveReadonly() || !tasks) throw new Error('当前文档不可提交');
    if (!await flush()) throw new Error('正文尚未保存，草稿已保留；请稍后再提交');
    if (!stillCurrent() || effectiveReadonly()) throw new Error('当前文档不可提交');
    let result;
    try {
      result = await agent.submit({ documentId, ...submission, submissionKey: submission.draftId });
    } catch (error) { throw new Error(requestErrorText(error, '提交失败，草稿已保留', { submit: true })); }
    if (!stillCurrent() || effectiveReadonly()) return {};
    if (result.task) tasks.submitted(result.task);
    // An idempotent replay may find the document unreadable; the task still exists.
    if (!result.document) return { notice: '任务已存在，但文档暂时无法读取；草稿保留，刷新后可查看新一轮' };
    adoptSubmittedNote(result.document, submission.conversationId);
    return {};
  }
  function adoptSubmittedNote(document: NoteNode, conversationId: string) {
    const note = normalizeIncomingNote(document);
    const serverSnapshot = createEditableNoteSnapshot(note);
    if (!serverSnapshot || !currentNote || String(note.id) !== String(currentNote.id)) return;
    if (persistence.hasUnsavedChanges()) {
      // Edits elsewhere during the request: rebase them onto the submitted
      // version. Only the submitted conversation comes from the server (its
      // draft was frozen), so the old draft can never be saved back.
      const live = buildCurrentSnapshot();
      let merged: unknown[] | null = null;
      try { if (live) merged = adoptSubmittedConversation(readPlateContent(live.content), readPlateContent(serverSnapshot.content), conversationId); } catch { merged = null; }
      if (!live || !merged) {
        events.notice({ kind: 'warning', message: '已提交；提交期间的编辑与新版本无法自动合并，保存时请确认' });
        return;
      }
      persistence.loadClean(serverSnapshot);
      syncCurrentNoteFromSnapshot({ ...live, content: writePlateContent(merged) }, note);
      events.onSaved(currentNote!);
      queueAutoSave();
      return;
    }
    const snapshot = persistence.loadClean(serverSnapshot);
    syncCurrentNoteFromSnapshot(snapshot ?? serverSnapshot, note);
    events.onSaved(currentNote!);
  }

  const queueAutoSave = (options: { immediate?: boolean; delayMs?: number } = {}) => {
    const note = currentNote;
    if (!note || !isReady() || effectiveReadonly()) return;
    const snapshot = buildCurrentSnapshot();
    if (!snapshot) return;
    note.custom_fields = snapshot.custom_fields;
    persistence.markDirty(snapshot, options);
    if (options.immediate) void persistence.flush();
    events.onDraft(applyEditableNoteSnapshot(note, snapshot));
  };

  const queueMetaAutoSave = (options: { immediate?: boolean } = {}) => {
    const immediate = options.immediate ?? false;
    queueAutoSave({ immediate, delayMs: immediate ? 0 : META_SAVE_DELAY_MS });
  };

  const handleTitleInput = (title: string) => {
    if (!currentNote || titleReadonly() || currentNote.title === title) return;
    currentNote.title = title;
    recordLocalEditHistory('title');
    queueMetaAutoSave();
  };

  const handleBodyChange = (html: string, kind: NoteBodyEditKind) => {
    if (!currentNote || effectiveReadonly() || currentNote.content === html) return;
    if (kind === 'source-image') pushLocalUndoSnapshot('source-image');
    currentNote.content = html;
    if (kind === 'source-input') recordLocalEditHistory('content');
    queueAutoSave({ immediate: false, delayMs: NOTE_CONTENT_SAVE_DELAY_MS });
  };

  const syncCustomFields = (options: { immediate?: boolean } = {}) => {
    if (!currentNote) return;
    currentNote.custom_fields = buildStoredCustomFields();
    syncCompletionProgressState(currentNote.custom_fields, currentNote);
    refreshInheritedFields(currentNote);
    queueMetaAutoSave(options);
  };

  const onWeightChange = (value: number | undefined) => {
    if (!currentNote || effectiveReadonly()) return;
    const baseline = persistence.getBaselineSnapshot();
    if (value == null || Number.isNaN(value)) {
      const nextWeight = baseline ? normalizeNoteWeight(baseline.weight) : NOTE_WEIGHT_DEFAULT;
      if (currentNote.weight !== nextWeight) {
        pushLocalUndoSnapshot('weight');
        currentNote.weight = nextWeight;
      }
      return;
    }
    const nextWeight = normalizeNoteWeight(value);
    const hasChangedFromBaseline = baseline
      ? nextWeight !== normalizeNoteWeight(baseline.weight)
      : currentNote.weight !== nextWeight;
    if (currentNote.weight !== nextWeight) {
      pushLocalUndoSnapshot('weight');
      currentNote.weight = nextWeight;
    }
    if (hasChangedFromBaseline) queueMetaAutoSave();
  };


  const normalizePrivateLevel = (value: number) => Math.max(0, Math.trunc(value));

  const onPrivateLevelChange = (value: number | undefined) => {
    if (!currentNote || effectiveReadonly()) return;
    const baseline = persistence.getBaselineSnapshot();
    if (value == null || Number.isNaN(value)) {
      const nextPrivateLevel = baseline ? normalizePrivateLevel(baseline.private_level) : 0;
      if (currentNote.private_level !== nextPrivateLevel) {
        pushLocalUndoSnapshot('private-level');
        currentNote.private_level = nextPrivateLevel;
      }
      return;
    }
    const nextPrivateLevel = normalizePrivateLevel(value);
    const hasChangedFromBaseline = baseline
      ? nextPrivateLevel !== normalizePrivateLevel(baseline.private_level)
      : currentNote.private_level !== nextPrivateLevel;
    if (currentNote.private_level !== nextPrivateLevel) {
      pushLocalUndoSnapshot('private-level');
      currentNote.private_level = nextPrivateLevel;
    }
    if (hasChangedFromBaseline) queueMetaAutoSave({ immediate: true });
  };


  const syncLegacyFieldsFromTaxonomy = () => {
    if (!currentNote) return;
    const legacy = deriveLegacySemanticsFromTaxonomy(
      currentNote.note_categories,
      currentNote.primary_category ?? (currentNote.note_categories?.length ? NOTE_CATEGORY_DEFAULT : null),
      currentNote.note_form ?? NOTE_FORM_DEFAULT,
      currentNote.note_scene ?? currentNote.note_kind ?? NOTE_SCENE_DEFAULT,
    );
    currentNote.note_categories = legacy.note_categories;
    currentNote.primary_category = legacy.primary_category;
    currentNote.note_form = legacy.note_form;
    currentNote.note_scene = legacy.note_scene;
    currentNote.note_types = legacy.note_types;
    currentNote.node_type = legacy.node_type;
    currentNote.note_kind = legacy.note_kind;
  };

  const handleNoteCategoriesChange = (value: unknown) => {
    if (!currentNote || nodeTypeReadonly()) return;
    const hasIncomingCategories = Array.isArray(value) && value.length > 0;
    const nextNoteCategories = normalizeNoteCategories(
      value,
      hasIncomingCategories ? (currentNote.primary_category ?? NOTE_CATEGORY_DEFAULT) : null
    );
    if (JSON.stringify(nextNoteCategories) === JSON.stringify(currentNote.note_categories ?? [])) return;
    pushLocalUndoSnapshot('note-categories');
    currentNote.note_categories = nextNoteCategories;
    currentNote.primary_category = nextNoteCategories.length
      ? derivePrimaryCategory(nextNoteCategories, currentNote.primary_category ?? NOTE_CATEGORY_DEFAULT)
      : null;
    syncLegacyFieldsFromTaxonomy();
    queueMetaAutoSave({ immediate: true });
  };

  const handleNoteFormChange = (value: string) => {
    if (!currentNote || effectiveReadonly()) return;
    const nextNoteForm = value || NOTE_FORM_DEFAULT;
    if (currentNote.note_form === nextNoteForm) return;
    pushLocalUndoSnapshot('note-form');
    currentNote.note_form = nextNoteForm;
    syncLegacyFieldsFromTaxonomy();
    queueMetaAutoSave({ immediate: true });
  };

  const handleCompletionProgressExprChange = (value: string | number) => {
    if (!currentNote || effectiveReadonly()) return;
    const expr = normalizeCompletionProgressExpr(value);
    if ((currentNote.completion_progress_expr ?? null) === (expr || null)) return;
    currentNote.completion_progress_expr = expr || null;
    currentNote.completion_progress = evaluateCompletionProgressExpr(expr);
    recordLocalEditHistory('completion-progress');
    syncCustomFields();
  };

  const handleCompletionProgressExprBlur = () => {
    if (!currentNote || effectiveReadonly()) return;
    const normalizedExpr = normalizeCompletionProgressExpr(currentNote.completion_progress_expr);
    if ((currentNote.completion_progress_expr ?? null) !== (normalizedExpr || null)) {
      currentNote.completion_progress_expr = normalizedExpr || null;
      currentNote.completion_progress = evaluateCompletionProgressExpr(normalizedExpr);
      recordLocalEditHistory('completion-progress');
      syncCustomFields({ immediate: true });
      return;
    }
    currentNote.completion_progress_expr = normalizedExpr || null;
    currentNote.completion_progress = evaluateCompletionProgressExpr(normalizedExpr);
    syncCustomFields({ immediate: true });
  };

  const commitProgressValue = (value: string) => {
    handleCompletionProgressExprChange(value);
    handleCompletionProgressExprBlur();
    endLocalEditHistory();
  };
  const chooseProgressPreset = (value: string) => {
    if (effectiveReadonly() || completionProgressExpr() === value) return;
    beginLocalEditHistory('completion-progress');
    commitProgressValue(value);
  };

  const addCustomField = () => {
    if (effectiveReadonly()) return;
    pushLocalUndoSnapshot('custom-field');
    setCustomFieldsCollapsed(false);
    customFieldsList.push(createNoteCustomFieldItem());
  };

  const adoptInheritedField = (key: string) => {
    if (effectiveReadonly()) return;
    const field = inheritedDirectFields[key] ?? inheritedAncestorFields[key];
    if (!field) return;
    pushLocalUndoSnapshot('custom-field');
    customFieldsList.push(createNoteCustomFieldItem(key, field.type, field.value));
    syncCustomFields();
  };

  const removeCustomField = (id: string) => {
    if (effectiveReadonly()) return;
    const index = customFieldsList.findIndex(item => item.localId === id);
    if (index < 0) return;
    pushLocalUndoSnapshot('custom-field');
    customFieldsList.splice(index, 1);
    syncCustomFields();
  };

  const renameCustomField = (id: string, key: string) => {
    if (effectiveReadonly()) return;
    const item = customFieldsList.find(item => item.localId === id);
    if (!item || item.key === key) return;
    if (!activeLocalEditHistoryEntry) pushLocalUndoSnapshot('custom-field');
    item.key = key;
    if (activeLocalEditHistoryEntry) recordLocalEditHistory('custom-field');
    syncCustomFields();
  };

  const changeCustomFieldType = (id: string, type: NoteCustomFieldType) => {
    if (effectiveReadonly()) return;
    const item = customFieldsList.find(item => item.localId === id);
    if (!item || item.type === type) return;
    pushLocalUndoSnapshot('custom-field');
    item.type = type;
    item.value = convertNoteCustomFieldValue(type, item.value);
    syncCustomFields({ immediate: true });
  };

  const changeCustomFieldValue = (id: string, value: string | boolean) => {
    if (effectiveReadonly()) return;
    const item = customFieldsList.find(item => item.localId === id);
    if (!item || (item.type === 'boolean') !== (typeof value === 'boolean') || item.value === value) return;
    if (!activeLocalEditHistoryEntry || typeof value === 'boolean') pushLocalUndoSnapshot('custom-field');
    item.value = value;
    if (activeLocalEditHistoryEntry && typeof value !== 'boolean') recordLocalEditHistory('custom-field');
    syncCustomFields();
  };

  const reorderCustomField = (fromId: string, toId: string) => {
    if (effectiveReadonly() || fromId === toId) return;
    const from = customFieldsList.findIndex(item => item.localId === fromId);
    const to = customFieldsList.findIndex(item => item.localId === toId);
    if (from < 0 || to < 0) return;
    const reordered = [...customFieldsList];
    const [moved] = reordered.splice(from, 1);
    if (!moved) return;
    pushLocalUndoSnapshot('custom-field-reorder');
    reordered.splice(to, 0, moved);
    customFieldsList = reordered;
    syncCustomFields();
  };

  function getView(presentation: NoteEditorViewOptions): SharedNoteEditorViewModel {
    const view: SharedNoteEditorViewModel = {
      loading: Boolean(props.loading), emptyText: props.emptyText, layout: effectiveEditorLayout(),
      presentation: readonlyPresentationActive(), reading: bodyReadingActive(),
      headerTargets: props.headerTargets, toolTargets: props.toolTargets,
      handleShortcut: handleLocalUndoRedoKeydown,
    };
    const note = currentNote;
    if (view.loading || !note) return view;

    const { id, title, content, format_type, version, updated_at } = note;
    const identity = String(id);
    const generation = documentGeneration;
    // A delayed event from an unmounted input must never apply to the next note.
    const isCurrent = () => !disposed && !props.loading && documentGeneration === generation;
    const canEdit = () => isCurrent() && !effectiveReadonly();
    const currentBody = () => isCurrent() && currentNote?.format_type === format_type;
    const canEditBody = () => currentBody() && canEdit() && !bodyReadingActive();
    const when = <Args extends unknown[]>(allowed: () => boolean, action: (...args: Args) => unknown) =>
      (...args: Args) => {
        if (!allowed()) return;
        action(...args);
        events.onViewChange();
      };
    const writable = effectiveReadonly() === false;

    view.body = {
      note: { id, title, content, format_type, version, updated_at },
      readonly: !writable, reading: view.reading, sourceHtml: showSourceHtmlEditor(),
      layout: view.layout, embedded: Boolean(props.headerTargets), showToolbar: !view.presentation,
      minHeight: props.editorMinHeight,
      submitDraft: agentDocumentActive() ? submitPlateDraft : undefined,
      agentCapability: agentDocumentActive() ? agentCapability : undefined,
      bindPlate, save: when(canEditBody, flush),
      editBody: when(() => currentBody() && canEdit(), events.onEditBody),
      beginSourceEdit: when(canEditBody, () => beginLocalEditHistory('content')),
      endSourceEdit: when(currentBody, endLocalEditHistory),
      onChange: when(canEditBody, handleBodyChange),
      onNotice: when(currentBody, events.notice),
    };
    if (props.compact) return view;

    view.title = {
      identity, value: title, updatedAt: updated_at, readonly: titleReadonly(),
      docked: Boolean(props.headerTargets?.title), presentation: view.presentation || view.reading,
      onEdit: when(() => canEdit() && !titleReadonly(), () => beginLocalEditHistory('title')),
      onEndEdit: when(isCurrent, endLocalEditHistory),
      onChange: when(() => canEdit() && !titleReadonly(), handleTitleInput),
    };
    if (detailedHeaderActive()) {
      view.properties = {
        scalar: {
          identity, start: note.start_at, weight: note.weight ?? 0, readonly: !writable,
          privacy: resolvedShowPrivateToggle() ? note.private_level ?? 0 : undefined,
          onStart: when(canEdit, onStartChange), onWeight: when(canEdit, onWeightChange),
          onPrivacy: when(canEdit, onPrivateLevelChange),
        },
        category: {
          value: note.note_categories?.map(category => ({ ...category })),
          categories: presentation.categories, appearance: 'inline', showLabel: true, showHelpIcon: true,
          disabled: nodeTypeReadonly(), onOpen: when(isCurrent, presentation.onCategoryOpen),
          onChange: when(() => canEdit() && !nodeTypeReadonly(), handleNoteCategoriesChange),
          onHelp: when(isCurrent, presentation.onCategoryHelp),
          onManage: when(() => canEdit() && !nodeTypeReadonly(), presentation.onCategoryManage),
        },
        form: {
          value: note.note_form, appearance: 'inline', showLabel: true, disabled: formReadonly(),
          onChange: when(() => canEdit() && !formReadonly(), handleNoteFormChange),
        },
        progress: {
          value: completionProgressExpr(), identity, readonly: !writable,
          onEdit: when(canEdit, () => beginLocalEditHistory('completion-progress')),
          onCancel: when(isCurrent, endLocalEditHistory), onCommit: when(canEdit, commitProgressValue),
          onPreset: when(canEdit, chooseProgressPreset),
        },
        addField: customFieldsTotalCount() === 0 && writable ? when(canEdit, addCustomField) : undefined,
      };
      if (customFieldsTotalCount() > 0 || (!props.toolTargets && writable)) {
        view.customFields = {
          identity, items: customFieldsList.map(field => ({ ...field })),
          direct: { ...inheritedDirectFields }, ancestors: { ...inheritedAncestorFields },
          readonly: !writable, collapsed: customFieldsCollapsed,
          showHistory: !props.toolTargets, historyOpen: showHistory,
          add: when(canEdit, addCustomField), toggle: when(isCurrent, toggleCustomFieldsCollapsed),
          toggleHistory: when(isCurrent, () => { showHistory = !showHistory; }),
          beginEdit: when(canEdit, () => beginLocalEditHistory('custom-field')),
          endEdit: when(isCurrent, endLocalEditHistory), rename: when(canEdit, renameCustomField),
          setType: when(canEdit, changeCustomFieldType), setValue: when(canEdit, changeCustomFieldValue),
          remove: when(canEdit, removeCustomField), adopt: when(canEdit, adoptInheritedField),
          reorder: when(canEdit, reorderCustomField),
        };
      }
    }
    if (props.toolTargets ? props.toolTargets.utilities : detailedHeaderActive() && showHistory) {
      view.history = note.history?.map(entry => ({ ...entry })) ?? [];
    }
    return view;
  }

  function bindPlate(value: PlateEditorHandle | null) {
    if (!disposed) plateEditorRef = value;
  }

  function receive() {
    return persistence.receive(props.modelValue, {
      readonly: props.readonly, draftStorageKey: props.draftStorageKey,
      save: props.onSave, keepalive: props.onSaveKeepalive,
    });
  }

  function connectAgentDocument(id: string) {
    agentTasks?.release();
    agentTasks = id && !disposed && events.agent ? events.agent.connect(id) : null;
    events.onViewChange();
  }

  function mount() {
    if (disposed || typeof window === 'undefined') return;
    syncCollapsedPreference(readCustomFieldsCollapsed());
    window.addEventListener('storage', handleCustomFieldsCollapsedStorage);
    window.addEventListener(CUSTOM_FIELDS_COLLAPSED_EVENT, handleCustomFieldsCollapsedEvent);
  }

  function dispose() {
    if (disposed) return;
    persistence.dispose();
    disposed = true;
    agentTasks?.release();
    agentTasks = null;
    plateEditorRef = null;
    if (typeof window === 'undefined') return;
    window.removeEventListener('storage', handleCustomFieldsCollapsedStorage);
    window.removeEventListener(CUSTOM_FIELDS_COLLAPSED_EVENT, handleCustomFieldsCollapsedEvent);
  }

  return {
    mount, dispose, receive, connectAgentDocument, getView, flush, organize, focus,
    setOptions(next: Readonly<NoteEditorOptions>) { props = next; },
    get note() { return currentNote; },
    get readonly() { return effectiveReadonly(); },
    get hasProperties() { return detailedHeaderActive(); },
    get lockCategory() { return nodeTypeReadonly(); },
  };
}
