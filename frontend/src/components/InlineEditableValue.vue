<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';

const props = defineProps<{
  modelValue: string | number | null | undefined;
  identity?: string;
  label: string;
  readonly?: boolean;
  hint?: string;
  displayValue?: string;
  validate?: (value: string) => boolean;
  inputmode?: 'text' | 'numeric' | 'decimal';
}>();
const emit = defineEmits<{ commit: [value: string]; edit: []; cancel: [] }>();
const editing = ref(false), invalid = ref(false), draft = ref('');
const input = ref<HTMLInputElement | null>(null);
const display = computed(() => props.displayValue ?? (props.modelValue == null || props.modelValue === '' ? '—' : String(props.modelValue)));
const cancel = () => {
  if (!editing.value) return;
  editing.value = false; invalid.value = false;
  emit('cancel');
};
const edit = async () => {
  if (props.readonly) return;
  draft.value = props.modelValue == null ? '' : String(props.modelValue);
  invalid.value = false; editing.value = true; emit('edit');
  await nextTick(); input.value?.focus(); input.value?.select();
};
const commit = () => {
  if (!editing.value || props.readonly) return;
  const value = draft.value.trim();
  if (props.validate && !props.validate(value)) { invalid.value = true; return; }
  // Emit only on commit, so background saves cannot replace an unfinished draft.
  editing.value = false; invalid.value = false; emit('commit', value);
};
const showTooltip = (event: MouseEvent) => {
  const element = event.currentTarget as HTMLElement;
  element.title = [element.scrollWidth > element.clientWidth ? display.value : '', props.hint].filter(Boolean).join('\n');
};
watch(() => props.identity, cancel);
watch(() => props.readonly, value => { if (value) cancel(); });
</script>

<template>
  <span class="inline-editable-value" :class="{ 'is-editing': editing }">
    <input v-if="editing" ref="input" v-model="draft" type="text" :inputmode="inputmode || 'text'"
      class="inline-property-input" :aria-label="label" :aria-invalid="invalid"
      :style="{ width: `${Math.min(16, Math.max(2, draft.length))}ch` }"
      @input="invalid = false" @blur="commit" @keydown.enter.stop.prevent="commit" @keydown.esc.stop.prevent="cancel" />
    <button v-else type="button" class="inline-property-value" :disabled="readonly" :aria-label="`${label}：${display}`"
      @dblclick.stop="edit" @keydown.enter.stop.prevent="edit" @mouseenter="showTooltip">{{ display }}</button>
  </span>
</template>

<style scoped>
.inline-editable-value{display:inline-flex;align-items:center;width:auto;min-width:0;max-width:16ch;vertical-align:middle}
.inline-property-value{flex:1;min-width:0;padding:0;border:0;background:transparent;color:inherit;font:inherit;line-height:24px;text-align:left;overflow:hidden;white-space:nowrap;text-overflow:clip;cursor:text}
.inline-property-value:disabled{opacity:1;cursor:default}
.inline-property-input{box-sizing:content-box;min-width:2ch;padding:1px 2px;border:1px solid var(--el-color-primary);border-radius:3px;color:inherit;font:inherit;outline:none}
.inline-property-input[aria-invalid="true"]{border-color:var(--el-color-danger)}
</style>
