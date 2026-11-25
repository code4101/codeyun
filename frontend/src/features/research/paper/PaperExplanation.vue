<script setup lang="ts">
import { ref, watch } from 'vue'
import PlateEditor from '@/components/VuePlateEditorHost'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import MarkdownRenderer from '@/components/rich-text/MarkdownRenderer.vue'
import type { FaqEntry, FaqSource } from './paperFaq'

const props = defineProps<{ item: FaqEntry; editable: boolean; busy: boolean }>()
const emit = defineEmits<{ detach: []; save: [change: { question: string; answer: string }]; promote: []; source: [source: FaqSource] }>()
const editing = ref(false), question = ref(''), answer = ref('')
const editor = ref<PlateEditorHandle>()
function edit() { question.value = props.item.question; answer.value = props.item.answer; editing.value = true }
async function save() {
  const current = editor.value
  await current?.waitForImages()
  if (!editing.value || props.busy || current !== editor.value) return
  const title = question.value.trim()
  const body = (current?.snapshotMarkdown() ?? answer.value).trim()
  if (title && body) emit('save', { question: title, answer: body })
}
watch(() => props.item.version, () => { editing.value = false })
</script>

<template>
  <details class="paper-explanation" @click.stop @mousedown.stop>
    <summary><span class="kind">解读</span><span class="explanation-title">{{ item.question }}</span></summary>
    <div class="explanation-body">
      <form v-if="editing" @submit.prevent="save">
        <label>标题<input v-model="question" maxlength="4000" required :disabled="busy" /></label>
        <div>讲解<PlateEditor ref="editor" v-model="answer" markdown :read-only="busy" @save="save" /></div>
        <div class="actions"><button type="submit" :disabled="busy || !question.trim() || !answer.trim()">保存</button><button type="button" @click="editing = false">取消</button></div>
      </form>
      <template v-else>
        <MarkdownRenderer :markdown="item.answer" />
        <p v-if="item.evidence" class="evidence">依据：{{ item.evidence }}</p>
        <div class="actions">
          <button v-if="item.source.session" type="button" @click="emit('source', item.source)">来源对话</button>
          <template v-if="editable">
            <button type="button" :disabled="busy" @click="edit">编辑</button>
            <button v-if="item.in_faq === false" type="button" :disabled="busy" @click="emit('promote')">存入 FAQ</button>
            <button type="button" :disabled="busy" @click="emit('detach')">移除关联</button>
          </template>
        </div>
      </template>
    </div>
  </details>
</template>

<style scoped>
.paper-explanation{margin:8px 0 14px;border-left:3px solid #93c5fd;border-radius:0 6px 6px 0;background:#f0f7ff;color:#26384d;font-size:13px;line-height:1.7;overflow-wrap:anywhere}
summary{display:flex;align-items:baseline;gap:8px;padding:7px 10px;cursor:pointer;list-style:none}summary::-webkit-details-marker{display:none}summary::before{content:'▸';color:#64748b}details[open]>summary::before{content:'▾'}.kind{flex:none;color:#64748b;font-size:12px}.explanation-title{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.explanation-body{padding:0 12px 10px}.explanation-body :deep(.x-md-renderer){font-size:13px;line-height:1.7}.explanation-body :deep(table),.explanation-body :deep(pre){display:block;max-width:100%;overflow:auto}.evidence{font-size:12px;color:#64748b}.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}button{border:0;background:transparent;font:inherit;font-size:12px;color:#2563eb;padding:3px;cursor:pointer}button:disabled{opacity:.5;cursor:default}label{display:block;margin-bottom:8px}input,textarea{display:block;width:100%;box-sizing:border-box;min-width:0;padding:6px;font:inherit;border:1px solid #cbd5e1;border-radius:4px}textarea{resize:vertical}button:focus-visible,summary:focus-visible{outline:2px solid #2563eb;outline-offset:2px}
</style>
