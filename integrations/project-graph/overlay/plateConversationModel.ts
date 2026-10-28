/** Pure conversation helpers for the shared Plate body (no Plate/React imports,
 * so frontend tests exercise them directly). Structure matches
 * backend/core/project_graph/conversations.py. */
export type Executor = 'cc' | 'codex';
export type AgentStatus = { conversationId: string; roundId: string; state: string; recoveryScheduled?: boolean };
/** Exactly what the draft holds: full blocks (numbered paragraphs, images,
 * collapses), never text parsed into boundaries. */
export type DraftSubmission = { conversationId: string; draftId: string; executor: Executor; blocks: unknown[]; session?: SessionMode };
/** 'resume' (default) continues the last recorded agent session; 'new' starts one with this block's history. */
export type SessionMode = 'resume' | 'new';
type Block = { type?: string; text?: string; url?: string; children?: Block[]; [key: string]: unknown };

const MEDIA = new Set(['img', 'image', 'video', 'audio', 'file', 'media_embed', 'equation', 'inline_equation', 'table']);

/** A new native conversation: no rounds, one editable draft. Submitting it is a separate explicit act. */
export function newConversation(uuid: string, executor: Executor = 'cc') {
  return {
    type: 'codeyun-conversation', conversationId: 'conv-' + uuid, title: '', collapsed: false,
    children: [{ type: 'codeyun-conversation-draft', id: 'draft-' + uuid, executor, children: [{ type: 'p', children: [{ text: '' }] }] }],
  };
}

export function draftHasContent(blocks: unknown): boolean {
  const visit = (node: Block): boolean => {
    if (!node || typeof node !== 'object') return false;
    if (typeof node.text === 'string') return node.text.trim() !== '';
    if (node.type && MEDIA.has(node.type)) return true;
    return (node.children ?? []).some(visit);
  };
  return Array.isArray(blocks) && (blocks as Block[]).some(visit);
}

const STATE_LABELS: Record<string, string> = {
  planning: '规划中', waiting: '等待中', ready: '待执行', running: '执行中', retry_wait: '等待重试', verifying: '核验中',
  completed: '已完成', failed: '失败', needs_attention: '需要处理', cancelled: '已取消',
};
const RANK = ['needs_attention', 'running', 'verifying', 'retry_wait', 'ready', 'planning', 'waiting', 'failed', 'completed', 'cancelled'];

/** Status of one submitted round from the structured queue; the most urgent task wins. */
export function roundStatusLabel(statuses: AgentStatus[], conversationId: string, roundId: string, answered: boolean) {
  const tasks = statuses.filter(task => task.conversationId === conversationId && task.roundId === roundId);
  const top = tasks.sort((a, b) => (RANK.indexOf(a.state) + 1 || 99) - (RANK.indexOf(b.state) + 1 || 99))[0];
  if (top) return STATE_LABELS[top.state] ?? '处理中';
  return answered ? '已回复' : '';
}

const APP_NAMES: Record<string, string> = { cc: 'Claude Code', claude: 'Claude Code', codex: 'Codex', opencode: 'OpenCode' };
/** Hover hint of a round tab: who answered and in which native session. */
export function roundSessionHint(children: Block[]) {
  return children.filter(child => child?.type === 'codeyun-conversation-answer')
    .map(answer => [APP_NAMES[String(answer.application)] || 'AI', answer.sessionId ? '会话 ' + String(answer.sessionId) : ''].filter(Boolean).join(' · '))
    .join('\n');
}
