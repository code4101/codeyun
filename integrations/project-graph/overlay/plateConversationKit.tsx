import { createContext, type ReactNode, useContext, useEffect, useId, useRef, useState, useSyncExternalStore } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { ChevronDown, ChevronRight, CornerDownRight, MessageSquarePlus, Send } from 'lucide-react';
import { ElementApi, NodeApi, PathApi, RangeApi, type TElement } from 'platejs';
import { createPlatePlugin, PlateElement, type PlateElementProps, type PlateEditor, useEditorRef, useEditorReadOnly } from 'platejs/react';
import { ToolbarButton } from '@/components/ui/toolbar';
import { draftHasContent, entryMarkerLength, newConversation, roundSessionHint, roundState, roundStatusLabel, type AgentStatus, type DraftSubmission, type Executor, type SessionMode } from './plateConversationModel';
import './plateConversation.css';

export const CONVERSATION = 'codeyun-conversation';
const TURN = 'codeyun-conversation-turn', QUESTION = 'codeyun-conversation-question';
const ANSWER = 'codeyun-conversation-answer', DRAFT = 'codeyun-conversation-draft';
type ConversationElement = TElement & { conversationId: string; title: string; collapsed?: boolean };
const ActiveRound = createContext('');
type RoundContentTab = 'question' | 'answer';
const ActiveRoundContent = createContext<RoundContentTab>('question');

/** Host bridge state (plateEntry.tsx). Statuses and capability are
 * presentation only: they never enter the document value or its history. */
let agentStatuses: AgentStatus[] = [];
/** null: not answered yet; 'unavailable': the check failed (offer retry, never a denial). */
let canSubmit: boolean | 'unavailable' | null = null;
let host: { requestCapability: () => void; submit: (draft: DraftSubmission) => Promise<{ notice?: string } | void> } | null = null;
/** Drafts with a submit in flight: frozen, so the old draft cannot change
 * (or be saved back) while the server turns it into a round + fresh draft. */
const pendingDrafts = new Set<string>();
let hostVersion = 0;
const hostListeners = new Set<() => void>();
const notify = () => { hostVersion += 1; for (const listener of hostListeners) listener(); };
export function publishConversationStatuses(value: AgentStatus[]) { agentStatuses = value; notify(); }
export function publishAgentCapability(value: boolean | null) { canSubmit = value === null ? 'unavailable' : value; notify(); }
export function connectConversationHost(value: typeof host) { host = value; }
function useHostState() {
  return useSyncExternalStore(listener => { hostListeners.add(listener); return () => { hostListeners.delete(listener); }; }, () => hostVersion);
}
let capabilityRequested = false;
function requestCapability(retry = false) {
  if (!retry && (capabilityRequested || canSubmit !== null)) return;
  capabilityRequested = true;
  if (retry) { canSubmit = null; notify(); }
  host?.requestCapability();
}

const mention = /(?<![\p{L}\p{N}_@/])@(cc|cx|claude|codex|opencode)(?![\p{L}\p{N}_])/iu;
// `1、` / `+、` only split entries before folding; headers and tabs hide them.
// Legacy titles may still contain a mention; it is display noise, never a trigger.
const entryMarkers = /^\s*(?:(?:\d+|\+)、\s*)+/u;
const plainTitle = (value: string) => value.replace(mention, '').replace(entryMarkers, '').trim();
const paragraph = () => ({ type: 'p', children: [{ text: '' }] });
function rounds(element: TElement) { return element.children.filter(child => child.type === TURN) as TElement[]; }
function question(turn: TElement) { return turn.children.find(child => child.type === QUESTION) as TElement | undefined; }
function remember(key: string, value: object) { try { sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* View state is optional. */ } }
function exitConversation(editor: PlateEditor, element: TElement) {
  const at = editor.api.findPath(element);
  if (!at) return;
  const next = PathApi.next(at);
  editor.tf.withNewBatch(() => {
    const following = editor.api.node(next)?.[0];
    if (!following || following.type !== 'p' || NodeApi.string(following) !== '') editor.tf.insertNodes(paragraph(), { at: next });
    editor.tf.select(editor.api.start(next)!);
  });
  editor.tf.focus();
}

/** Insert an empty native conversation (title + editable draft, no rounds)
 * after the current top-level block. Nothing is submitted or queued. */
export function insertConversation(editor: PlateEditor) {
  const top = editor.selection ? editor.selection.anchor.path[0] : editor.children.length - 1;
  const current = editor.children[top] as TElement | undefined;
  const empty = current?.type === 'p' && NodeApi.string(current) === '' && !(current.children as TElement[]).some(ElementApi.isElement);
  const at = current ? (empty ? [top] : [top + 1]) : [0];
  const node = newConversation(crypto.randomUUID());
  editor.tf.withNewBatch(() => {
    if (empty) editor.tf.removeNodes({ at });
    editor.tf.insertNodes(node as never, { at });
  });
  // Conversation > draft > first paragraph.
  const draftPath = [...at, node.children.length - 1, 0];
  if (editor.api.hasPath(draftPath)) editor.tf.focus({ at: editor.api.start(draftPath)! });
  requestAnimationFrame(() => editor.api.toDOMNode(editor.api.node(at)?.[0] as TElement)?.scrollIntoView({ block: 'nearest' }));
}
export function ConversationButton() {
  const editor = useEditorRef();
  const readOnly = useEditorReadOnly();
  if (readOnly) return null;
  return <ToolbarButton tooltip="新建对话：编辑问题后点“提交”交给 Claude Code 或 Codex" aria-label="新建对话"
    onMouseDown={event => event.preventDefault()} onClick={() => insertConversation(editor)}><MessageSquarePlus /><span>对话</span></ToolbarButton>;
}

/** Only tab selection is browser view state. The Plate tree always retains
 * every turn and draft, so tabs never become persistence or execution scopes. */
function ConversationBlock(props: PlateElementProps<ConversationElement>) {
  const editor = useEditorRef(), readOnly = useEditorReadOnly();
  const items = rounds(props.element), latest = String(items.at(-1)?.roundId ?? '');
  const key = 'codeyun:gai:round:' + (props.element.conversationId || props.element.id);
  const [selected, setSelected] = useState(() => {
    try {
      const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
      if (saved?.selected === saved?.latest && saved?.count < items.length) return latest;
      if (items.some(turn => turn.roundId === saved?.selected)) return saved.selected as string;
    } catch { /* Start on the latest round. */ }
    return latest;
  });
  const [readingClosed, setReadingClosed] = useState<boolean | null>(null);
  useHostState();
  useEffect(() => { if (!readOnly) requestCapability(); }, [readOnly]);
  const closed = readOnly && readingClosed !== null ? readingClosed : !!props.element.collapsed;
  const active = items.some(turn => turn.roundId === selected) ? selected : latest;
  // A newly submitted round becomes the latest; follow it when the reader was on the latest.
  useEffect(() => { remember(key, { selected: active, latest, count: items.length }); }, [key, active, latest, items.length]);
  function choose(id: string) {
    // Changing views must never leave a caret in a now-hidden historical turn.
    editor.tf.deselectDOM();
    setSelected(id);
  }
  return <PlateElement {...props} className={'codeyun-conversation' + (items.length ? '' : ' is-new')}>
    <header className="codeyun-conversation-heading" contentEditable={false}>
      <button type="button" aria-label={closed ? '展开整个问题' : '收起整个问题'} aria-expanded={!closed}
        onMouseDown={event => event.preventDefault()} onClick={() => {
          if (readOnly) setReadingClosed(!closed);
          else { const at = editor.api.findPath(props.element); if (at) editor.tf.setNodes({ collapsed: !closed }, { at }); }
          if (!closed) editor.tf.deselectDOM();
        }}>{closed ? <ChevronRight size={17} /> : <ChevronDown size={17} />}</button>
      <span className="codeyun-conversation-title">{plainTitle(props.element.title || '') || (items.length ? '对话' : '新对话')}</span>
      {items.length > 0 && <span className="codeyun-conversation-count">{items.length} 轮</span>}
      {!readOnly && <button type="button" aria-label="在问题后继续" title="在问题后继续（Ctrl+Enter）"
        onMouseDown={event => event.preventDefault()} onClick={() => exitConversation(editor, props.element)}><CornerDownRight size={16} /></button>}
    </header>
    <ActiveRound.Provider value={active}>
      <div className="codeyun-conversation-body" style={{ display: closed ? 'none' : undefined }}>
        {items.length > 0 && <nav className="codeyun-conversation-rounds" role="tablist" aria-label="本问题的对话轮次" aria-orientation="vertical" contentEditable={false}>
          {items.map((turn, index) => {
            const id = String(turn.roundId), text = plainTitle(NodeApi.string(question(turn) ?? paragraph()));
            const answered = turn.children.some(child => child.type === ANSWER);
            const status = roundStatusLabel(agentStatuses, props.element.conversationId, id, answered);
            return <button key={id} id={'tab-' + id} type="button" role="tab" aria-selected={active === id} aria-controls={'panel-' + id}
              data-state={roundState(agentStatuses, props.element.conversationId, id, answered)} aria-description={status || undefined}
              title={[status, text.slice(0, 80), roundSessionHint(turn.children as never)].filter(Boolean).join('\n') || undefined}
              onMouseDown={event => event.preventDefault()} onClick={() => choose(id)}
              onKeyDown={event => {
                if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const target = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
                choose(String(items[target].roundId));
                requestAnimationFrame(() => document.getElementById('tab-' + items[target].roundId)?.focus());
              }}>
              <span className="codeyun-conversation-dot" aria-hidden="true" />
              <span>{String(index + 1).padStart(2, '0')}　{index ? '追问' : '初问'}</span>
            </button>;
          })}
        </nav>}
        <div className="codeyun-conversation-blocks">{props.children}</div>
      </div>
    </ActiveRound.Provider>
  </PlateElement>;
}
function TurnBlock(props: PlateElementProps) {
  const editor = useEditorRef();
  const selected = useContext(ActiveRound);
  const [contentTab, setContentTab] = useState<RoundContentTab>('question');
  const id = String(props.element.roundId);
  const answered = props.element.children.some(child => child.type === ANSWER);
  function choose(tab: RoundContentTab) {
    editor.tf.deselectDOM();
    setContentTab(tab);
  }
  return <PlateElement {...props} className="codeyun-conversation-turn"
    attributes={{ ...props.attributes, id: 'panel-' + props.element.roundId, role: 'tabpanel', 'aria-labelledby': 'tab-' + props.element.roundId }}
    style={{ display: selected === props.element.roundId ? undefined : 'none' }}>
    <nav className="codeyun-conversation-content-tabs" role="tablist" aria-label="本轮内容" contentEditable={false}>
      {(['question', 'answer'] as const).map(tab => <button key={tab} type="button" role="tab"
        id={`content-tab-${id}-${tab}`} aria-selected={contentTab === tab} tabIndex={contentTab === tab ? 0 : -1}
        aria-controls={`content-panel-${id}`} onMouseDown={event => event.preventDefault()} onClick={() => choose(tab)}
        onKeyDown={event => {
          if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
          event.preventDefault();
          const next = event.key === 'Home' ? 'question' : event.key === 'End' ? 'answer' : tab === 'question' ? 'answer' : 'question';
          choose(next);
          document.getElementById(`content-tab-${id}-${next}`)?.focus();
        }}>{tab === 'question' ? '提问' : 'AI 回复'}</button>)}
    </nav>
    <div className="codeyun-conversation-content-panel" role="tabpanel" id={`content-panel-${id}`} aria-labelledby={`content-tab-${id}-${contentTab}`}>
      <ActiveRoundContent.Provider value={contentTab}>{props.children}</ActiveRoundContent.Provider>
      {contentTab === 'answer' && !answered && <div className="codeyun-conversation-empty" contentEditable={false}>暂无 AI 回复</div>}
    </div>
  </PlateElement>;
}
/** Submitted questions and answers stay editable as the user's own notes: the
 * task keeps its immutable input, writeback addresses rounds by ID, and a
 * follow-up resumes the recorded agent session instead of resending this text. */
function QuestionBlock(props: PlateElementProps) {
  const contentTab = useContext(ActiveRoundContent);
  const singleCollapse = props.element.children.length === 1 && props.element.children[0].type === 'codeyun-collapse';
  return <PlateElement {...props} className={'codeyun-conversation-question' + (singleCollapse ? ' source-collapse' : '')}
    style={{ display: contentTab === 'question' ? undefined : 'none' }}>{props.children}</PlateElement>;
}
function AnswerBlock(props: PlateElementProps) {
  const contentTab = useContext(ActiveRoundContent);
  return <PlateElement {...props} className="codeyun-conversation-answer" style={{ display: contentTab === 'answer' ? undefined : 'none' }}>{props.children}</PlateElement>;
}
const EXECUTORS: readonly { id: Executor; label: string }[] = [
  { id: 'cc', label: 'Claude Code' },
  { id: 'codex', label: 'Codex' },
];
function DraftBlock(props: PlateElementProps) {
  const editor = useEditorRef(), readOnly = useEditorReadOnly();
  useHostState();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [menu, setMenu] = useState(false);
  const [executorMenu, setExecutorMenu] = useState(false);
  const executorMenuId = useId();
  const executorPicker = useRef<HTMLSpanElement>(null);
  const executorButton = useRef<HTMLButtonElement>(null);
  const executor: Executor = props.element.executor === 'codex' ? 'codex' : 'cc';
  const executorLabel = EXECUTORS.find(option => option.id === executor)?.label ?? 'Claude Code';
  const path = editor.api.findPath(props.element);
  const conversation = path && path.length > 1 ? editor.api.node(PathApi.parent(path))?.[0] as ConversationElement | undefined : undefined;
  const followUp = conversation?.type === CONVERSATION && rounds(conversation).length > 0;
  useEffect(() => {
    if (!executorMenu) return;
    const dismiss = (event: PointerEvent) => {
      if (!executorPicker.current?.contains(event.target as Node)) setExecutorMenu(false);
    };
    const close = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setExecutorMenu(false);
      executorButton.current?.focus();
    };
    document.addEventListener('pointerdown', dismiss, true);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('pointerdown', dismiss, true);
      document.removeEventListener('keydown', close);
    };
  }, [executorMenu]);
  function focusExecutor(value: Executor) {
    requestAnimationFrame(() => document.getElementById(`${executorMenuId}-${value}`)?.focus());
  }
  function onExecutorMenuKeyDown(event: ReactKeyboardEvent<HTMLSpanElement>) {
    if (event.key === 'Escape') {
      event.preventDefault(); setExecutorMenu(false); executorButton.current?.focus(); return;
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const options = Array.from(executorPicker.current?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]') ?? []);
    if (!options.length) return;
    const current = options.indexOf(document.activeElement as HTMLButtonElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1
      : (current + (event.key === 'ArrowUp' ? -1 : 1) + options.length) % options.length;
    options[next]?.focus();
  }
  function chooseExecutor(value: Executor) {
    const at = editor.api.findPath(props.element);
    if (at) editor.tf.setNodes({ executor: value }, { at });
    setExecutorMenu(false);
    executorButton.current?.focus();
  }
  async function submit(session: SessionMode = 'resume') {
    setMenu(false);
    setExecutorMenu(false);
    if (busy) return;
    setError(''); setNotice('');
    const at = editor.api.findPath(props.element);
    const parent = at && editor.api.node(PathApi.parent(at))?.[0] as ConversationElement | undefined;
    if (!at || !parent?.conversationId) { setError('对话结构无效，无法提交'); return; }
    let draft = editor.api.node(at)![0] as TElement;
    if (!draftHasContent(draft.children)) { setError('请先填写问题'); return; }
    if (!draft.id) {
      // The draft id is the stable submission key; it must be stored before submitting.
      editor.tf.setNodes({ id: 'draft-' + crypto.randomUUID() }, { at });
      draft = editor.api.node(at)![0] as TElement;
    }
    if (!host) { setError('编辑器未连接到文档'); return; }
    const draftId = String(draft.id);
    // Freeze first: move a caret out of the draft so no keystroke lands
    // between capturing the blocks and the host's save.
    if (editor.selection && [editor.selection.anchor.path, editor.selection.focus.path].some(point => PathApi.isAncestor(at, point) || PathApi.equals(at, point))) editor.tf.deselect();
    pendingDrafts.add(draftId);
    setBusy(true);
    try {
      const result = await host.submit({ conversationId: parent.conversationId, draftId, executor,
        blocks: JSON.parse(JSON.stringify(draft.children)), ...(session === 'new' ? { session } : {}) });
      if (result?.notice) setNotice(result.notice);
    } catch (reason) { setError(reason instanceof Error ? reason.message : String(reason)); }
    finally { pendingDrafts.delete(draftId); setBusy(false); }
  }
  const allowed = canSubmit === true;
  const empty = !draftHasContent(props.element.children);
  return <PlateElement {...props} className={'codeyun-conversation-draft' + (busy ? ' is-pending' : '') + (empty ? ' is-empty' : '')} style={{ display: readOnly ? 'none' : undefined }}
    attributes={{ ...props.attributes, contentEditable: busy ? false : undefined, 'aria-busy': busy || undefined }}>
    <div className="codeyun-conversation-draft-content" data-placeholder={followUp ? '追问…' : '提问…'}>{props.children}</div>
    <div className="codeyun-conversation-submit" contentEditable={false}>
      <span ref={executorPicker} className="codeyun-executor-picker" onKeyDown={onExecutorMenuKeyDown}>
        <button ref={executorButton} type="button" className="codeyun-executor-trigger" aria-label="执行者" title="选择执行者"
          aria-haspopup="menu" aria-expanded={executorMenu} aria-controls={executorMenu ? executorMenuId : undefined} disabled={busy}
          onMouseDown={event => event.preventDefault()}
          onClick={() => setExecutorMenu(open => !open)}
          onKeyDown={event => {
            if (!['ArrowDown', 'ArrowUp'].includes(event.key)) return;
            event.preventDefault(); setExecutorMenu(true); focusExecutor(executor);
          }}>
          <span>{executorLabel}</span><ChevronDown size={12} aria-hidden="true" />
        </button>
        {executorMenu && <span id={executorMenuId} className="codeyun-executor-menu" role="menu" aria-label="选择执行者">
          {EXECUTORS.map(option => <button key={option.id} id={`${executorMenuId}-${option.id}`} type="button"
            className="codeyun-executor-option" role="menuitemradio" aria-checked={option.id === executor}
            onMouseDown={event => event.preventDefault()} onClick={() => chooseExecutor(option.id)}>
            <span className="codeyun-executor-check" aria-hidden="true">{option.id === executor ? '✓' : ''}</span>{option.label}
          </button>)}
        </span>}
      </span>
      <span className="codeyun-conversation-split">
        <button type="button" disabled={busy || !allowed} onMouseDown={event => event.preventDefault()} onClick={() => void submit()}
          title={allowed ? (followUp ? '在上一轮的会话上续跑' : '保存当前正文并加入任务队列') : '仅本机管理员可提交给本机 Agent'}>
          <Send size={14} />{busy ? '正在提交…' : followUp ? '提交追问' : '提交'}
        </button>
        {followUp && <button type="button" className="codeyun-conversation-more" aria-label="更多提交方式" aria-haspopup="menu" aria-expanded={menu}
          disabled={busy || !allowed} onMouseDown={event => event.preventDefault()} onClick={() => setMenu(!menu)}><ChevronDown size={14} /></button>}
        {menu && <span className="codeyun-conversation-menu" role="menu" onMouseLeave={() => setMenu(false)}>
          <button type="button" role="menuitem" onMouseDown={event => event.preventDefault()} onClick={() => void submit('new')}
            title="原会话不可用时：新开会话，附上旧会话 ID 与本块之前各轮的提问和回复">新会话提交</button>
        </span>}
      </span>
      {error ? <span role="alert">{error}</span>
        : notice ? <span role="status">{notice}</span>
        : canSubmit === false ? <span className="muted">当前账号不能调用本机 Agent，草稿可照常编辑保存</span>
        : canSubmit === 'unavailable' ? <span className="muted">暂时无法确认执行权限 <button type="button" onMouseDown={event => event.preventDefault()} onClick={() => requestCapability(true)}>重试</button></span>
        : canSubmit === null ? <span className="muted">正在确认执行权限…</span> : null}
    </div>
  </PlateElement>;
}
const historyKeys = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Home', 'End', 'PageUp', 'PageDown', 'Tab', 'Escape', 'Shift', 'Control', 'Meta', 'Alt']);
const components = [[CONVERSATION, ConversationBlock], [TURN, TurnBlock], [QUESTION, QuestionBlock], [ANSWER, AnswerBlock], [DRAFT, DraftBlock]] as const;
/** Entry markers ("+、", optionally with an adjacent "1、") only split a draft into
 * entries; inside submitted questions they are hidden by a decoration, never removed from the
 * stored text (task claims verify the question against its exact source). */
const MARKER = 'codeyun-entry-marker';
function MarkerLeaf(props: { attributes: Record<string, unknown>; children: ReactNode }) {
  return <span {...props.attributes} className="codeyun-entry-marker">{props.children}</span>;
}
const EntryMarkerPlugin = createPlatePlugin({
  key: MARKER, node: { isLeaf: true, component: MarkerLeaf as never },
  decorate: ({ editor, entry: [node, path] }) => {
    if (!ElementApi.isElement(node) || !('text' in (node.children[0] ?? {}))) return [];
    // Answers are AI content: their numbered lists always show.
    if (!editor.api.above({ at: path, match: n => n.type === QUESTION })) return [];
    const length = entryMarkerLength(String((node.children[0] as { text: string }).text));
    return length ? [{ anchor: { path: [...path, 0], offset: 0 }, focus: { path: [...path, 0], offset: length }, [MARKER]: true }] : [];
  },
});
const ConversationElements = components.map(([key, component]) => createPlatePlugin({
  key, node: { isElement: true, component },
  handlers: key === CONVERSATION ? { onKeyDown: ({ editor, event }) => {
    if (event.nativeEvent.isComposing) return;
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      const entry = editor.api.above({ match: node => node.type === CONVERSATION });
      if (entry) { event.preventDefault(); exitConversation(editor, entry[0] as TElement); return true; }
    }
    if (!editor.selection) return;
    // A draft being submitted is immutable; only navigation, select-all and copy pass.
    if (editor.api.above({ match: node => node.type === DRAFT && pendingDrafts.has(String(node.id)) })
      && !historyKeys.has(event.key) && !((event.ctrlKey || event.metaKey) && ['a', 'c'].includes(event.key.toLowerCase()))) {
      event.preventDefault(); return true;
    }
    if (!RangeApi.isCollapsed(editor.selection)) return;
    const container = editor.api.above({ match: node => [DRAFT].includes(String(node.type)) });
    if (container && ((event.key === 'Backspace' && editor.api.isStart(editor.selection.anchor, container[1]))
      || (event.key === 'Delete' && editor.api.isEnd(editor.selection.anchor, container[1])))) {
      event.preventDefault(); return true;
    }
  } } : undefined,
}).overrideEditor(({ editor, tf: { normalizeNode } }) => ({
  transforms: { normalizeNode(entry) {
    const [node, path] = entry;
    if (ElementApi.isElement(node) && [CONVERSATION, TURN, QUESTION, ANSWER, DRAFT].includes(String(node.type)) && !node.children.length) {
      editor.tf.insertNodes(paragraph(), { at: [...path, 0] }); return;
    }
    normalizeNode(entry);
  } },
})));
export const ConversationKit = [...ConversationElements, EntryMarkerPlugin];
