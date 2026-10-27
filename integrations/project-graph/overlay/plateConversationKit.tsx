import { createContext, useContext, useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, CornerDownRight } from 'lucide-react';
import { ElementApi, NodeApi, PathApi, RangeApi, type TElement } from 'platejs';
import { createPlatePlugin, PlateElement, type PlateElementProps, type PlateEditor, useEditorRef, useEditorReadOnly } from 'platejs/react';
import './plateConversation.css';

export const CONVERSATION = 'codeyun-conversation';
const TURN = 'codeyun-conversation-turn', QUESTION = 'codeyun-conversation-question';
const ANSWER = 'codeyun-conversation-answer', DRAFT = 'codeyun-conversation-draft';
type ConversationElement = TElement & { conversationId: string; title: string; collapsed?: boolean };
const ActiveRound = createContext('');
const TurnAnswered = createContext(false);
type AgentStatus = { conversationId: string; roundId: string; state: string; recoveryScheduled?: boolean };
let agentStatuses: AgentStatus[] = [];
const statusListeners = new Set<() => void>();
export function publishConversationStatuses(value: AgentStatus[]) {
  agentStatuses = value;
  for (const listener of statusListeners) listener();
}
const mention = /(?<![\p{L}\p{N}_@/])@(cc|cx|claude|codex|opencode)(?![\p{L}\p{N}_])/iu;
const paragraph = () => ({ type: 'p', children: [{ text: '' }] });
function rounds(element: TElement) { return element.children.filter(child => child.type === TURN) as TElement[]; }
function question(turn: TElement) { return turn.children.find(child => child.type === QUESTION) as TElement | undefined; }
function executableText(value: any): string {
  if (!value || value.aiTaskId || value.code || ['a', 'link', 'code_block', 'code_line', 'code', 'pre'].includes(value.type)) return '';
  if (typeof value.text === 'string') return value.text;
  return (value.children ?? []).map(executableText).join('');
}
function pending(turn: TElement) { return mention.test(executableText(question(turn))); }
function roundStatus(conversationId: string, turn: TElement) {
  if (!pending(turn)) return '';
  const tasks = agentStatuses.filter(task => task.conversationId === conversationId && task.roundId === turn.roundId);
  const rank = ['blocked', 'conflict', 'running', 'applying', 'retry_wait', 'queued'];
  const active = tasks.filter(task => rank.includes(task.state)).sort((a, b) => rank.indexOf(a.state) - rank.indexOf(b.state))[0];
  if (active?.recoveryScheduled) return '等待恢复';
  const labels: Record<string, string> = { blocked: '执行受阻', conflict: '等待正文确认', running: '处理中', applying: '正在回写', retry_wait: '等待恢复', queued: '待执行' };
  return active ? labels[active.state] : pending(turn) ? '待回复' : '';
}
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
  const [, refreshStatus] = useState(0);
  useEffect(() => {
    const refresh = () => refreshStatus(value => value + 1);
    statusListeners.add(refresh);
    return () => { statusListeners.delete(refresh); };
  }, []);
  const closed = readOnly && readingClosed !== null ? readingClosed : !!props.element.collapsed;
  const active = items.some(turn => turn.roundId === selected) ? selected : latest;
  useEffect(() => { remember(key, { selected: active, latest, count: items.length }); }, [key, active, latest, items.length]);
  function choose(id: string) {
    // Changing views must never leave a caret in a now-hidden historical turn.
    editor.tf.deselectDOM();
    setSelected(id);
  }
  return <PlateElement {...props} className="codeyun-conversation">
    <header className="codeyun-conversation-heading" contentEditable={false}>
      <button type="button" aria-label={closed ? '展开整个问题' : '收起整个问题'} aria-expanded={!closed}
        onMouseDown={event => event.preventDefault()} onClick={() => {
          if (readOnly) setReadingClosed(!closed);
          else { const at = editor.api.findPath(props.element); if (at) editor.tf.setNodes({ collapsed: !closed }, { at }); }
          if (!closed) editor.tf.deselectDOM();
        }}>{closed ? <ChevronRight size={17} /> : <ChevronDown size={17} />}</button>
      <span className="codeyun-conversation-title">{props.element.title || '对话'}</span>
      <span className="codeyun-conversation-count">{items.length} 轮</span>
      {!readOnly && <button type="button" aria-label="在问题后继续" title="在问题后继续（Ctrl+Enter）"
        onMouseDown={event => event.preventDefault()} onClick={() => exitConversation(editor, props.element)}><CornerDownRight size={16} /></button>}
    </header>
    <ActiveRound.Provider value={active}>
      <div className="codeyun-conversation-body" style={{ display: closed ? 'none' : undefined }}>
        <nav className="codeyun-conversation-rounds" role="tablist" aria-label="本问题的对话轮次" aria-orientation="vertical" contentEditable={false}>
          {items.map((turn, index) => {
            const id = String(turn.roundId), text = NodeApi.string(question(turn) ?? paragraph()).replace(mention, '').trim();
            return <button key={id} id={'tab-' + id} type="button" role="tab" aria-selected={active === id} aria-controls={'panel-' + id}
              onMouseDown={event => event.preventDefault()} onClick={() => choose(id)}
              onKeyDown={event => {
                if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return;
                event.preventDefault();
                const target = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
                choose(String(items[target].roundId));
                requestAnimationFrame(() => document.getElementById('tab-' + items[target].roundId)?.focus());
              }}>
              <span>{String(index + 1).padStart(2, '0')}　{index ? '追问' : '初问'}</span>
              <small>{roundStatus(props.element.conversationId, turn) || text.slice(0, 24) || '本轮对话'}</small>
            </button>;
          })}
        </nav>
        <div className="codeyun-conversation-blocks">{props.children}</div>
      </div>
    </ActiveRound.Provider>
  </PlateElement>;
}
function TurnBlock(props: PlateElementProps) {
  const selected = useContext(ActiveRound);
  const hasAnswers = props.element.children.some(child => child.type === ANSWER);
  return <TurnAnswered.Provider value={hasAnswers}><PlateElement {...props} className="codeyun-conversation-turn"
    attributes={{ ...props.attributes, id: 'panel-' + props.element.roundId, role: 'tabpanel', 'aria-labelledby': 'tab-' + props.element.roundId }}
    style={{ display: selected === props.element.roundId ? undefined : 'none' }}>{props.children}</PlateElement></TurnAnswered.Provider>;
}
function QuestionBlock(props: PlateElementProps) {
  const answered = useContext(TurnAnswered);
  const singleCollapse = props.element.children.length === 1 && props.element.children[0].type === 'codeyun-collapse';
  return <PlateElement {...props} className={'codeyun-conversation-question' + (singleCollapse ? ' source-collapse' : '')}
    attributes={{ ...props.attributes, contentEditable: answered ? false : undefined }}>
    <div className="codeyun-conversation-label" contentEditable={false}>我的提问</div>{props.children}
  </PlateElement>;
}
function AnswerBlock(props: PlateElementProps) {
  const names: Record<string, string> = { claude: 'Claude Code', codex: 'Codex', opencode: 'OpenCode' };
  return <PlateElement {...props} className="codeyun-conversation-answer" attributes={{ ...props.attributes, contentEditable: false }}>
    <div className="codeyun-conversation-label" contentEditable={false}>{names[String(props.element.application)] || 'AI'} · 已完成</div>{props.children}
  </PlateElement>;
}
function DraftBlock(props: PlateElementProps) {
  const readOnly = useEditorReadOnly();
  return <PlateElement {...props} className="codeyun-conversation-draft" style={{ display: readOnly ? 'none' : undefined }}>
    <div className="codeyun-conversation-label" contentEditable={false}>继续这个问题 · 照常添加 @cx 或 @cc</div>
    <div className="codeyun-conversation-draft-content">{props.children}</div>
  </PlateElement>;
}
const components = [[CONVERSATION, ConversationBlock], [TURN, TurnBlock], [QUESTION, QuestionBlock], [ANSWER, AnswerBlock], [DRAFT, DraftBlock]] as const;
export const ConversationKit = components.map(([key, component]) => createPlatePlugin({
  key, node: { isElement: true, component },
  handlers: key === CONVERSATION ? { onKeyDown: ({ editor, event }) => {
    if (event.nativeEvent.isComposing) return;
    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
      const entry = editor.api.above({ match: node => node.type === CONVERSATION });
      if (entry) { event.preventDefault(); exitConversation(editor, entry[0] as TElement); return true; }
    }
    if (!editor.selection || !RangeApi.isCollapsed(editor.selection)) return;
    const container = editor.api.above({ match: node => [QUESTION, ANSWER, DRAFT].includes(String(node.type)) });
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
