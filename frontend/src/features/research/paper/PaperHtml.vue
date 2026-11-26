<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import PaperArticle from './PaperArticle'
import type { PaperArticleProps } from './paperArticleController'
import type { FaqSource } from './paperFaq'
import type { QuoteThread } from './paperThreads'
import { usePaperReactHost } from './usePaperReactHost'

const props = defineProps<{
  paper: string
  meta?: PaperArticleProps['meta']
  pdfUrl?: string
  canQuote?: boolean
  refBase?: string
  tocTo?: HTMLElement | null
  threads?: QuoteThread[]
  attachmentDraft?: PaperArticleProps['attachmentDraft']
  attachmentDragging?: boolean
}>()
const emit = defineEmits<{
  quote: [text: string, element: Element]; openThread: [thread: QuoteThread]; ready: []; attachmentDone: []; openSource: [source: FaqSource]
}>()
const router = useRouter()
const route = useRoute()
const navigation = {
  resolve: (path: string) => router.resolve(path).href,
  push: (path: string) => { void router.push(path) },
}
const host = usePaperReactHost(PaperArticle, () => ({
  ...props, routePath: route.path, navigation,
  onReady: () => emit('ready'), onQuote: (text, element) => emit('quote', text, element),
  onOpenThread: thread => emit('openThread', thread), onOpenSource: source => emit('openSource', source),
  onAttachmentDone: () => emit('attachmentDone'),
}))
</script>

<template><div ref="host" style="display: contents" /></template>
