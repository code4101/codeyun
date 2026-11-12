<script setup lang="ts">
import { computed } from 'vue'
import type { PaperVenue } from './PaperHead.vue'
import { citeText, citeTip, paperBadges, type PaperMetrics } from './paperBadges'

/** 论文的被引次数和勋章（最佳论文、Oral/Spotlight、高被引、顶会），悬停看依据。small：参考文献列表里用的小号。 */
const props = defineProps<{ metrics?: PaperMetrics | null; venue?: PaperVenue | null; small?: boolean; hideVenueBadges?: boolean }>()
const badges = computed(() => paperBadges(props.metrics, props.venue).filter(b => !props.hideVenueBadges || (b.kind !== 'top' && b.kind !== 'tier')))
</script>

<template>
  <span v-if="citeText(metrics) || badges.length" class="pb-badges" :class="{ small }">
    <a v-if="citeText(metrics)" class="pb-cite" :href="metrics?.s2 || undefined" target="_blank" rel="noopener" :title="citeTip(metrics)">{{ citeText(metrics) }}</a>
    <span v-for="b in badges" :key="b.label" class="pb-badge" :class="b.kind" :title="b.tip">{{ b.kind === 'award' ? '🏆 ' : '' }}{{ b.label }}</span>
  </span>
</template>

<!-- 不加 scoped：引用悬停卡用 badgesHtml 拼出同样的类名，共用这套样式 -->
<style>
.pb-badges { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 6px; margin: 2px 0; font-size: 12px; line-height: 18px; }
.pb-badges.small { display: inline-flex; margin: 0 0 0 6px; font-size: 11px; line-height: 16px; vertical-align: 1px; }
.pb-cite, a.pb-cite { color: #374151; font-weight: 600; text-decoration: none; }
a.pb-cite[href]:hover { color: #1d4ed8; text-decoration: underline; }
.pb-badge { padding: 0 6px; border: 1px solid; border-radius: 9px; white-space: nowrap; cursor: help; }
.pb-badge.award { color: #b91c1c; background: #fee2e2; border-color: #fca5a5; font-weight: 600; }
.pb-badge.tier { color: #6b21a8; background: #f3e8ff; border-color: #c084fc; }
.pb-badge.cited { color: #b91c1c; background: #fee2e2; border-color: #fca5a5; }
.pb-badge.top { color: #991b1b; background: #fee2e2; border-color: #fca5a5; }
</style>

