<template>
  <div class="markdown-editor-container">
    <MdEditor 
      ref="editor"
      v-model="internalValue" 
      :preview="!readOnly" 
      :readOnly="readOnly"
      :auto-focus="autoFocus"
      :toolbars="toolbars"
      :footers="toolbars ? [] : undefined"
      :sanitize="sanitize"
      :formatCopiedText="formatCopiedText"
      @onUploadImg="onUploadImage"
      @onChange="handleChange"
      @onSave="handleSave"
      theme="light"
      style="height: 100%;"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { MdEditor, type ExposeParam, type ToolbarNames, type UploadImgEvent } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

const formatCopiedText = (text: string) => {
  return text;
};

const props = defineProps<{
  modelValue: string;
  readOnly?: boolean;
  autoFocus?: boolean;
  toolbars?: ToolbarNames[];
  sanitize?: (html: string) => string;
  uploadImage?: UploadImgEvent;
}>();

const emit = defineEmits<{
  (e: 'update:modelValue', value: string): void;
  (e: 'change', value: string): void;
  (e: 'save'): void;
}>();

const internalValue = ref(props.modelValue || '');
const editor = ref<ExposeParam>();
const onUploadImage: UploadImgEvent = (files, insert) => props.uploadImage?.(files, insert);
defineExpose({ rerender: () => editor.value?.rerender() });

watch(() => props.modelValue, (newVal) => {
  if (newVal !== internalValue.value) {
    internalValue.value = newVal;
  }
});

const handleChange = (val: string) => {
  emit('update:modelValue', val);
  emit('change', val);
};

const handleSave = () => {
  emit('save');
};

</script>

<style scoped>
.markdown-editor-container {
  height: 100%;
  width: 100%;
  display: flex;
  flex-direction: column;
}
/* Optional: adjust editor styles to match the system theme */
:deep(.md-editor) {
  --md-bk-color: transparent;
}
/* Ensure <br> tags actually take up vertical space in the preview */
:deep(.md-editor-preview p:empty::before),
:deep(.md-editor-preview br) {
  content: "";
  display: block;
  min-height: 1.5em;
}
:deep(.md-editor-preview p:has(br:only-child)) {
  min-height: 1.5em;
  margin: 0.5em 0;
}
</style>
