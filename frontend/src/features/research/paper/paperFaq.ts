export interface FaqSource {
  ai: string
  session: string
  message_id: string
  question_message_id: string
}
export interface FaqDraft {
  question: string
  answer: string
  evidence: string
  source: FaqSource
  in_faq?: boolean
  anchors?: { block: string; excerpt: string }[]
}
export interface FaqEntry extends FaqDraft {
  id: string
  version: string
  created_at: string
  updated_at: string
}
export const emptyFaq = (): FaqDraft => ({ question: '', answer: '', evidence: '', source: { ai: '', session: '', message_id: '', question_message_id: '' } })

/** 同页各视图保存同一份问答；事件只通知重新读取，不复制内容。 */
export const PAPER_KNOWLEDGE_CHANGED = 'paper-knowledge-changed'
export function knowledgeChanged(paper: string) { window.dispatchEvent(new CustomEvent(PAPER_KNOWLEDGE_CHANGED, { detail: paper })) }
