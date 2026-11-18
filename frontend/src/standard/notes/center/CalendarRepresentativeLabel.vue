<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{
  title: string;
  day?: string;
  fillRatio?: number | null;
  fillTextColor?: string;
}>();
const partial = computed(() => typeof props.fillRatio === 'number' && props.fillRatio > 0 && props.fillRatio < 1);
</script>

<template>
  <!-- Clip against the button padding box, just like its background gradient.
       Clipping only the title would shift the color boundary after the day prefix. -->
  <span v-for="filled in partial ? [false, true] : [false]" :key="String(filled)"
    class="representative-label" :class="{ 'representative-label--fill': filled }"
    :aria-hidden="filled ? 'true' : undefined"
    :style="filled ? { color: fillTextColor, clipPath: `inset(0 ${(1 - (fillRatio || 0)) * 100}% 0 0)` } : undefined">
    <span v-if="day" class="representative-day">{{ day }}</span>
    <span class="representative-title" :class="{ 'year-event-title': !filled }">{{ title }}</span>
  </span>
</template>

<style scoped>
.representative-label{display:flex;align-items:center;flex:1;min-width:0;gap:4px;line-height:1.4}
.representative-label--fill{position:absolute;inset:0;box-sizing:border-box;padding:inherit;pointer-events:none}
.representative-day{flex:none;font-size:11px;font-weight:600}
.representative-title{display:block;flex:1;min-width:0;overflow:hidden;white-space:nowrap;text-overflow:clip;line-height:1.4}
</style>
