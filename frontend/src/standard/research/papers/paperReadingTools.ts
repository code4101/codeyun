import type { FaqDraft } from '@/features/research/paper/paperFaq'
import type { QuoteThread } from '@/features/research/paper/paperThreads'

export type PaperReadingTarget = 'toc' | 'chat'
export type PaperReadingTargets = Partial<Record<PaperReadingTarget, HTMLDivElement | null>>
export interface PaperChatControls {
  quote(text: string, element: Element): void
  openThread(thread: QuoteThread): void
}

export interface PaperChatState {
  available: boolean
  threads: QuoteThread[]
}

export interface PaperChatEvents {
  onState(state: PaperChatState): void
  onOpen(open: boolean): void
  onSaveFaq(draft: FaqDraft): void
  onAttachment(value: { draft: FaqDraft; dragging: boolean } | null): void
  onAttachmentDragEnd(): void
}
