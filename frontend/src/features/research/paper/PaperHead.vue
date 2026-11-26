<script setup lang="ts">
import { useRouter } from 'vue-router'
import { PaperMetaHeader, type PaperMetaHeaderProps } from './PaperMetaHeader'
import { usePaperReactHost } from './usePaperReactHost'

export type { PaperMeta } from './paperMeta'

const props = defineProps<{
  meta?: PaperMetaHeaderProps['meta']
  affiliations?: string[]
  authorGroups?: string[]
  url?: string
  lang?: PaperMetaHeaderProps['lang']
}>()
const router = useRouter()
const navigation = {
  resolve: (path: string) => router.resolve(path).href,
  push: (path: string) => { void router.push(path) },
}
const host = usePaperReactHost(PaperMetaHeader, () => ({ ...props, navigation }))
</script>

<template><div ref="host" style="display: contents" /></template>
