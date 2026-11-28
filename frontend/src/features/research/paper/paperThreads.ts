import type { ChatItem } from '@lingnet/apiClient'

/** 引用提问：读论文时选中原文点「引用」再提问，发出去的消息是「> 原文 / > —— 出处」引用块 + 问题（ChatView.quoteBlock）。
 *  从会话记录里认出这样的提问和其后的 AI 回复，正文里按原文找回位置、标上对话图标（PaperHtml）。 */
export interface QuoteThread { ai: string; session: string; title: string; quotes: { text: string; source: string }[]; question: string; reply: string; ts?: number }

/** 拆出消息开头的引用块（空行分隔多条），剩下的是问题；不以引用开头的返回 null */
export function splitQuotes(text: string): { quotes: { text: string; source: string }[]; question: string } | null {
  const lines = text.split('\n')
  if (!lines[0]?.startsWith('> ')) return null
  const quotes: { text: string; source: string }[] = []
  let cur: string[] = [], source = '', i = 0
  const flush = () => { if (cur.length) quotes.push({ text: cur.join('\n').trim(), source }); cur = []; source = '' }
  for (; i < lines.length; i++) {
    const l = lines[i]!
    if (l.startsWith('> —— ')) source = l.slice(5).trim()
    else if (l.startsWith('> ')) { if (source) flush(); cur.push(l.slice(2)) }
    else if (!l.trim()) { flush(); if (!lines[i + 1]?.startsWith('> ')) { i++; break } }
    else break
  }
  flush()
  return quotes.length ? { quotes, question: lines.slice(i).join('\n').trim() } : null
}

/** 一个会话的全部记录里的引用提问；回复是这条提问之后、下一条提问之前 AI 说的话（不含思考和工具调用） */
export function threadsOf(ai: string, session: string, title: string, items: ChatItem[]): QuoteThread[] {
  const out: QuoteThread[] = []
  let open: QuoteThread | null = null
  for (const it of items) {
    if (it.kind === 'user') {
      const q = splitQuotes(it.text)
      open = q ? { ai, session, title, ...q, reply: '', ts: it.ts } : null
      if (open) out.push(open)
    } else if (it.kind === 'text' && open) {
      open.reply = open.reply ? `${open.reply}\n\n${it.text}` : it.text
    }
  }
  return out
}

/** 比对用：去掉空白和常见标点差异 */
export const squash = (s: string) => s.replace(/<[^>]+>/g, '').replace(/&[a-z#0-9]+;/gi, '').replace(/[\s​]+/g, '')
