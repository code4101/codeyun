<script setup lang="ts">
import PaperBadgesView from './PaperBadgesView'
import type { PaperVenue } from './paperMeta'
import type { PaperMetrics } from './paperBadges'
import { usePaperReactHost } from './usePaperReactHost'

const props = defineProps<{ metrics?: PaperMetrics | null; venue?: PaperVenue | null; small?: boolean; hideVenueBadges?: boolean }>()
const host = usePaperReactHost(PaperBadgesView, () => ({ ...props }))
</script>

<template><span ref="host" style="display: contents" /></template>
