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
}
export interface FaqEntry extends FaqDraft {
  id: string
  version: string
  created_at: string
  updated_at: string
}
export const emptyFaq = (): FaqDraft => ({ question: '', answer: '', evidence: '', source: { ai: '', session: '', message_id: '', question_message_id: '' } })
