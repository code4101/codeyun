<script setup lang="ts">
import { nextTick, ref } from 'vue'

const props = defineProps<{ value: string; label: string; disabled: boolean }>()
const emit = defineEmits<{ commit: [value: string] }>()
const draft = ref<string | null>(null)
const input = ref<HTMLInputElement | null>(null)
const label = ref<HTMLElement | null>(null)

async function edit() {
  if (props.disabled || draft.value !== null) return
  draft.value = props.value
  await nextTick()
  input.value?.focus({ preventScroll: true })
  input.value?.select()
}

async function finish(save: boolean, restoreFocus = false) {
  if (draft.value === null) return
  const value = draft.value.trim()
  draft.value = null
  if (save && value !== props.value) emit('commit', value)
  if (restoreFocus) {
    await nextTick()
    label.value?.focus({ preventScroll: true })
  }
}
</script>

<template>
  <div class="axis-date">
    <input v-if="draft !== null" ref="input" v-model="draft" class="date-input"
      :aria-label="props.label" maxlength="10" @blur="finish(true)"
      @keydown.enter.prevent="finish(true, true)" @keydown.esc.stop.prevent="finish(false, true)">
    <time v-else ref="label" tabindex="0" :aria-label="`${props.label} ${props.value}`"
      @dblclick="edit" @keydown.enter.prevent="edit" @keydown.f2.prevent="edit">{{ props.value }}</time>
  </div>
</template>

<style scoped>
time { cursor: text; }
.date-input {
  box-sizing: border-box; width: 11ch; max-width: 100%; height: 18px;
  padding: 0; border: 0; border-radius: 0; outline-offset: 1px;
  background: transparent; color: inherit; font: inherit; text-align: inherit; vertical-align: top;
}
</style>
