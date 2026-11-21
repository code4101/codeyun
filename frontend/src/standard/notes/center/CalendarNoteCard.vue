<script setup lang="ts">
import { computed } from 'vue';
import NoteFormBadge from '@/features/notes/components/NoteFormBadge.vue';
import NoteProgressOutline from '@/features/notes/components/NoteProgressOutline.vue';
import type { NoteProgress } from '@/features/notes/noteProgress';
import type { getCalendarWeightVisual } from './calendarWeightStyle';

const props = defineProps<{
  label: string;
  day?: string;
  form?: string | null;
  tooltip?: string;
  visual: ReturnType<typeof getCalendarWeightVisual>;
  progress?: NoteProgress;
  showProgress?: boolean;
  maxLines?: number;
}>();

const cardStyle = computed(() => ({
  color: props.visual.color,
  backgroundColor: props.visual.backgroundColor,
  fontWeight: props.visual.fontWeight,
  height: `${props.visual.height}px`,
  fontSize: `${props.visual.fontSize}px`,
  '--note-progress-color': props.visual.progressColor,
}));

function showClippedTitle(event: MouseEvent) {
  if (props.tooltip) return;
  const card = event.currentTarget as HTMLButtonElement;
  const title = card.querySelector<HTMLElement>('.note-title-text');
  if (title && (title.scrollWidth > title.clientWidth || title.scrollHeight > title.clientHeight)) {
    card.title = props.label;
  } else {
    card.removeAttribute('title');
  }
}
</script>

<template>
  <button type="button" class="calendar-note-card" :style="cardStyle" :title="tooltip" @mouseenter="showClippedTitle">
    <span v-if="day" class="calendar-note-day">{{ day }}</span>
    <NoteFormBadge v-if="form" :form="form" compact />
    <span class="note-title-text" :class="{ 'is-wrapped': maxLines !== undefined, 'is-discarded': progress?.discarded }"
      :style="{ maxHeight: maxLines === undefined ? undefined : `${maxLines * 1.25}em` }">{{ label }}</span>
    <NoteProgressOutline v-if="progress && showProgress !== false" :progress="progress" />
  </button>
</template>

<style scoped>
.calendar-note-card {
  position: relative;
  box-sizing: border-box;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  padding: 0 4px;
  border: 0;
  border-radius: 3px;
  font: inherit;
  text-align: left;
  cursor: pointer;
  overflow: hidden;
  transition: box-shadow .2s, transform .2s;
}
.calendar-note-card:hover { transform: translateY(-1px); box-shadow: 0 2px 4px rgba(0,0,0,.1); }
.calendar-note-day { flex: none; font-size: 11px; font-weight: 600; }
.note-title-text { display: block; flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; line-height: 1.25; }
.note-title-text.is-wrapped { white-space: normal; overflow-wrap: anywhere; }
.note-title-text.is-discarded { text-decoration: line-through; }
</style>
