<script setup lang="ts">
import { computed } from 'vue';
import type { NoteProgress } from '../noteProgress';

const props = defineProps<{ progress: NoteProgress }>();
const magnitude = computed(() => Math.min(Math.abs(props.progress.ratio ?? 0), 1e6));
</script>

<template>
  <span v-if="magnitude || progress.kind === 'idea' || progress.kind === 'todo'" aria-hidden="true"
    class="progress-outline" :class="{ 'is-unconfirmed': (progress.ratio ?? 0) < 0 }"
    :style="{ '--progress': magnitude }">
    <span v-if="progress.kind === 'idea' || progress.kind === 'todo'" class="left"
      :class="{ 'is-idea': progress.kind === 'idea' }" />
    <template v-if="magnitude">
      <span class="bottom" />
      <template v-if="magnitude > 1">
        <span class="right" />
        <span class="top" />
      </template>
    </template>
  </span>
</template>

<style scoped>
.progress-outline {
  position: absolute;
  inset: 0;
  pointer-events: none;
  /* This empty layer measures the card without affecting its intrinsic width. */
  container-type: size;
  color: var(--note-progress-color, #000000);
  --progress-line: solid;
}
.progress-outline.is-unconfirmed { --progress-line: dashed; }
.progress-outline span { position: absolute; }
.left { inset: 0 auto 0 0; border-left: var(--note-progress-stroke, 2px) solid currentColor; }
.left.is-idea { border-left-style: dashed; }
.bottom {
  bottom: 0; left: 0;
  width: clamp(2px, calc(100cqw * var(--progress)), 100%);
  border-bottom: var(--note-progress-stroke, 2px) var(--progress-line) currentColor;
}
.right {
  bottom: 0; right: 0;
  height: clamp(0px, calc(100cqw * (var(--progress) - 1)), 100%);
  border-right: var(--note-progress-stroke, 2px) var(--progress-line) currentColor;
}
.top {
  top: 0; right: 0;
  width: clamp(0px, calc(100cqw * (var(--progress) - 1) - 100cqh), 100%);
  border-top: var(--note-progress-stroke, 2px) var(--progress-line) currentColor;
}
</style>
