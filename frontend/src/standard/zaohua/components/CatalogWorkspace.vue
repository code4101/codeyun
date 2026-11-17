<script setup lang="ts">
import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'

const props = defineProps<{ catalog: string; detailTitle: string }>()
const storageKey = `zaohua:${props.catalog}:workspace`
let hasSavedLayout = false
try { hasSavedLayout = Boolean(localStorage.getItem(storageKey)) } catch { /* Layout still works without storage. */ }

// Only choose a default on first use. Resizing the window never moves a user's tools.
const portrait = window.matchMedia('(orientation: portrait)').matches
const dock = useDockLayout(storageKey, [
  { id: 'details', title: props.detailTitle, icon: 'info', position: portrait ? 'bottom' : 'right', open: true },
])
if (!hasSavedLayout) {
  dock.resize('right', 420)
  dock.resize('bottom', 360)
}

// An explicit row click also reopens a closed tool, including repeated clicks on the same row.
// Background list refreshes keep the user's visibility preference.
defineExpose({ openDetails: () => dock.open('details') })
</script>

<template>
  <!-- Catalogs keep list and details in the same layout even on narrow screens.
       The default portrait placement is bottom; saved docking choices remain authoritative. -->
  <DockWorkspace class="catalog-workspace" :dock="dock" :mobile-tools="false" content-scroll="hidden">
    <div class="catalog-list"><slot /></div>
    <template #details><div class="catalog-detail"><slot name="details" /></div></template>
  </DockWorkspace>
</template>

<style scoped>
.catalog-workspace {
  --reader-content: #f6f7f5;
  --reader-panel: #f0f2ef;
  --reader-text: #272b2f;
  --reader-border: #d9ddda;
  --reader-content-top-inset: 0px;
  flex: 1;
  min-width: 0;
  min-height: 0;
}
.catalog-list { display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0; overflow: hidden; }
.catalog-list :deep(.list-pane) { flex: 1; min-height: 0; }
.catalog-list :deep(.toolbar) { flex-wrap: wrap; }
.catalog-detail { min-height: 100%; background: #fff; }
/* The framework owns tool scrolling and borders; business detail content flows naturally. */
.catalog-detail :deep(.detail-pane) { border: 0; overflow: visible; }
.catalog-detail :deep(.detail-fields) { grid-template-columns: max-content minmax(0, 1fr); }
.catalog-detail :deep(.detail-fields > dt) { padding-top: 6px; padding-bottom: 6px; border-bottom: 1px solid #eceeec; }
.catalog-detail :deep(.detail-fields > dd) { padding-top: 6px; padding-bottom: 6px; overflow-wrap: anywhere; }
.catalog-detail :deep(.detail-name-row) { flex-wrap: wrap; gap: 4px 8px; }
.catalog-detail :deep(.detail-title) { min-width: 0; }
.catalog-detail :deep(.detail-head h2) { overflow-wrap: anywhere; }
.catalog-detail :deep(.efficiency-detail),
.catalog-detail :deep(.crafting-attributes) { flex-wrap: wrap; gap: 4px 10px; }
</style>
