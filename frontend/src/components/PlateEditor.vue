<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { plateFrameUrl } from './rich-text/plateFrame'
import { mountPlateFrame, plateEditorNotReady, type PlateEditorOptions } from './rich-text/plateFrameController'
import './rich-text/plateEditor.css'

const props = defineProps<PlateEditorOptions>()
const emit = defineEmits<{ 'update:modelValue': [value: string]; change: [value: string]; 'scoped-change': [key: string, value: string]; save: []; cancel: []; ready: [root: HTMLElement] }>()
const frame = ref<HTMLIFrameElement>()
const error = ref('')
const presented = ref(false)
const pendingImages = ref(0)
const session = crypto.randomUUID()
const src = plateFrameUrl(session)
let controller: ReturnType<typeof mountPlateFrame> | undefined
let focusPending = false

watch(() => ({ ...props }), next => controller?.update(next))
onMounted(() => {
  if (!frame.value) return
  controller = mountPlateFrame(frame.value, session, { ...props, autoFocus: props.autoFocus || focusPending }, {
    onModelValueChange: value => emit('update:modelValue', value),
    onChange: value => emit('change', value),
    onScopedChange: (key, value) => emit('scoped-change', key, value),
    onSave: () => emit('save'),
    onCancel: () => emit('cancel'),
    onReady: root => { presented.value = true; emit('ready', root) },
    onError: message => { error.value = message },
    onImageUploadError: message => ElMessage.error(message),
    onPendingImagesChange: count => { pendingImages.value = count },
  })
})
onBeforeUnmount(() => { controller?.dispose(); controller = undefined })

async function organize() {
  if (!controller) throw new Error('请先打开可编辑的 Plate 正文')
  return controller.organize()
}
function focus() {
  if (controller) controller.focus()
  else focusPending = true
}
function snapshotMarkdown() { return controller?.snapshotMarkdown() }
function getMarkdown() {
  if (!controller) throw new Error(plateEditorNotReady)
  return controller.getMarkdown()
}
function captureSnapshot() { controller?.captureSnapshot() }
async function flush() { await controller?.flush() }
async function waitForImages() { await controller?.waitForImages() }
defineExpose({ captureSnapshot, flush, organize, focus, getMarkdown, snapshotMarkdown, pendingImages, waitForImages })
</script>

<template>
  <div class="plate-body-editor">
    <div v-if="error" role="alert" class="plate-error">{{ error }}</div>
    <iframe ref="frame" :src="src" title="Plate 正文编辑器" :class="{ blocked: !!error || !presented }" :aria-busy="!presented" allow="clipboard-read; clipboard-write" />
  </div>
</template>
