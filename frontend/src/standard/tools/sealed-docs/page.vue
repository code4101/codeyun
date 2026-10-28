<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { CopyDocument, Delete, Plus, Refresh } from '@element-plus/icons-vue'
import {
  createPickupCode,
  deleteSealedDoc,
  getSealedDoc,
  listPickupCodes,
  listSealedDocs,
  revokePickupCode,
  saveSealedDoc,
  type CreatedPickupCode,
  type PickupCode,
  type PickupCodeStatus,
  type SealedDocSummary,
} from '@/api/sealedDocs'
import { copyTextToClipboard } from '@/utils/codeyunLinks'

const SLUG_PATTERN = /^[a-z0-9-]{1,64}$/
const TTL_OPTIONS = [
  { label: '15 分钟', value: 15 },
  { label: '1 小时', value: 60 },
  { label: '1 天', value: 1440 },
]
const STATUS_LABELS: Record<PickupCodeStatus, string> = { unused: '未用', used: '已用', expired: '过期', revoked: '作废' }
const STATUS_TAGS: Record<PickupCodeStatus, 'success' | 'info' | 'warning' | 'danger'> = {
  unused: 'success', used: 'info', expired: 'warning', revoked: 'danger',
}

const docs = ref<SealedDocSummary[]>([])
const listLoading = ref(false)
const currentSlug = ref('')
const isNew = ref(false)
const draftSlug = ref('')
const title = ref('')
const content = ref('')
const savedTitle = ref('')
const savedContent = ref('')
const docLoading = ref(false)
const saving = ref(false)
const codes = ref<PickupCode[]>([])
const ttlMinutes = ref(60)
const codeNote = ref('')
const generating = ref(false)
const createdCode = ref<CreatedPickupCode | null>(null)
const revokingId = ref('')

const dirty = computed(() => (isNew.value || !!currentSlug.value) && (title.value !== savedTitle.value || content.value !== savedContent.value))
const editing = computed(() => isNew.value || !!currentSlug.value)
const contentBytes = computed(() => new TextEncoder().encode(content.value).length)

const formatTime = (value: number | null | undefined) => (value ? new Date(value * 1000).toLocaleString() : '')
const errorMessage = (error: unknown) => {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' ? detail : error instanceof Error ? error.message : String(error)
}

async function confirmDiscard() {
  if (!dirty.value) return true
  try {
    await ElMessageBox.confirm('有未保存的改动，确定放弃？', '未保存', { type: 'warning', confirmButtonText: '放弃', cancelButtonText: '取消' })
    return true
  } catch {
    return false
  }
}

async function loadDocs() {
  listLoading.value = true
  try {
    docs.value = await listSealedDocs()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    listLoading.value = false
  }
}

async function loadCodes() {
  if (!currentSlug.value) return
  try {
    codes.value = await listPickupCodes(currentSlug.value)
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

function resetEditor() {
  title.value = savedTitle.value = ''
  content.value = savedContent.value = ''
  codes.value = []
  createdCode.value = null
}

async function selectDoc(slug: string) {
  if (slug === currentSlug.value && !isNew.value) return
  if (!(await confirmDiscard())) return
  isNew.value = false
  currentSlug.value = slug
  resetEditor()
  docLoading.value = true
  try {
    const doc = await getSealedDoc(slug)
    title.value = savedTitle.value = doc.title
    content.value = savedContent.value = doc.content
    await loadCodes()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    docLoading.value = false
  }
}

async function startNew() {
  if (!(await confirmDiscard())) return
  currentSlug.value = ''
  isNew.value = true
  draftSlug.value = ''
  resetEditor()
}

async function save() {
  const slug = isNew.value ? draftSlug.value.trim() : currentSlug.value
  if (!SLUG_PATTERN.test(slug)) {
    ElMessage.error('slug 只允许 a-z、0-9 和 -')
    return
  }
  if (isNew.value && docs.value.some(doc => doc.slug === slug)) {
    ElMessage.error('slug 已存在')
    return
  }
  saving.value = true
  try {
    const doc = await saveSealedDoc(slug, { title: title.value, content: content.value })
    title.value = savedTitle.value = doc.title
    savedContent.value = content.value
    isNew.value = false
    currentSlug.value = doc.slug
    await Promise.all([loadDocs(), loadCodes()])
    ElMessage.success('已保存')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    saving.value = false
  }
}

async function removeDoc(doc: SealedDocSummary) {
  try {
    await ElMessageBox.confirm(`删除「${doc.title || doc.slug}」（${doc.slug}）及其全部取件码？此操作不可恢复。`, '删除密件', {
      type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消', confirmButtonClass: 'el-button--danger',
    })
  } catch {
    return
  }
  try {
    await deleteSealedDoc(doc.slug)
    if (currentSlug.value === doc.slug) {
      currentSlug.value = ''
      resetEditor()
    }
    await loadDocs()
    ElMessage.success('已删除')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

async function generateCode() {
  if (!currentSlug.value) return
  generating.value = true
  try {
    createdCode.value = await createPickupCode(currentSlug.value, { ttl_minutes: ttlMinutes.value, note: codeNote.value.trim() })
    codeNote.value = ''
    await loadCodes()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    generating.value = false
  }
}

async function copyText(text: string | undefined) {
  if (!text) return
  try {
    await copyTextToClipboard(text)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败')
  }
}

async function revoke(code: PickupCode) {
  revokingId.value = code.id
  try {
    await revokePickupCode(currentSlug.value, code.id)
    if (createdCode.value?.id === code.id) createdCode.value = null
    await loadCodes()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    revokingId.value = ''
  }
}

function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (!dirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

onBeforeRouteLeave(() => confirmDiscard())
onMounted(() => {
  window.addEventListener('beforeunload', handleBeforeUnload)
  void loadDocs()
})
onBeforeUnmount(() => window.removeEventListener('beforeunload', handleBeforeUnload))
</script>

<template>
  <div class="sealed-docs">
    <aside class="doc-list panel">
      <div class="panel-header">
        <h1>密件</h1>
        <div>
          <el-button text :icon="Refresh" :loading="listLoading" title="刷新" aria-label="刷新" @click="loadDocs" />
          <el-button text :icon="Plus" title="新建" aria-label="新建" @click="startNew" />
        </div>
      </div>
      <div class="doc-items">
        <div
          v-for="doc in docs"
          :key="doc.id"
          class="doc-item"
          :class="{ active: !isNew && currentSlug === doc.slug }"
          role="button"
          tabindex="0"
          @click="selectDoc(doc.slug)"
          @keydown.enter="selectDoc(doc.slug)"
        >
          <div class="doc-text">
            <span class="doc-title">{{ doc.title || doc.slug }}</span>
            <span class="doc-meta"><code>{{ doc.slug }}</code> · {{ formatTime(doc.updated_at) }}</span>
          </div>
          <el-button
            class="doc-delete"
            text
            type="danger"
            size="small"
            :icon="Delete"
            title="删除"
            aria-label="删除"
            @click.stop="removeDoc(doc)"
          />
        </div>
        <el-empty v-if="!docs.length && !listLoading" :image-size="60" description="暂无密件" />
      </div>
    </aside>

    <main v-if="editing" v-loading="docLoading" class="editor panel">
      <div class="editor-header">
        <el-input v-if="isNew" v-model="draftSlug" class="slug-input" placeholder="slug（a-z0-9-）" maxlength="64" />
        <code v-else class="slug-label">{{ currentSlug }}</code>
        <el-input v-model="title" class="title-input" placeholder="标题" maxlength="200" />
        <span class="size-meta">{{ (contentBytes / 1024).toFixed(1) }} / 900 KB</span>
        <el-button type="primary" :loading="saving" :disabled="!dirty && !isNew" @click="save">保存</el-button>
      </div>
      <textarea v-model="content" class="content-input" spellcheck="false" autocomplete="off" />

      <section v-if="!isNew && currentSlug" class="codes">
        <div class="code-form">
          <el-select v-model="ttlMinutes" class="ttl-select">
            <el-option v-for="option in TTL_OPTIONS" :key="option.value" :label="option.label" :value="option.value" />
          </el-select>
          <el-input v-model="codeNote" class="note-input" placeholder="备注" maxlength="500" />
          <el-button type="warning" :loading="generating" @click="generateCode">生成取件码</el-button>
        </div>
        <div v-if="createdCode" class="created-code">
          <code class="code-value">{{ createdCode.code }}</code>
          <el-button :icon="CopyDocument" @click="copyText(createdCode.code)">复制</el-button>
          <span>过期 {{ formatTime(createdCode.expires_at) }}</span>
          <strong>只显示这一次</strong>
          <div v-if="createdCode.pickup_url" class="pickup-url">
            <code>{{ createdCode.pickup_url }}</code>
            <el-button size="small" :icon="CopyDocument" @click="copyText(createdCode.pickup_url)">复制链接</el-button>
          </div>
        </div>
        <el-table :data="codes" size="small" empty-text="暂无取件码">
          <el-table-column prop="note" label="备注" min-width="140" show-overflow-tooltip />
          <el-table-column label="生成时间" min-width="150">
            <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="过期时间" min-width="150">
            <template #default="{ row }">{{ formatTime(row.expires_at) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="STATUS_TAGS[row.status as PickupCodeStatus]" size="small">{{ STATUS_LABELS[row.status as PickupCodeStatus] }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="使用时间" min-width="150">
            <template #default="{ row }">{{ formatTime(row.used_at) }}</template>
          </el-table-column>
          <el-table-column prop="used_ip" label="IP" min-width="120" />
          <el-table-column label="" width="80">
            <template #default="{ row }">
              <el-button
                v-if="row.status === 'unused'"
                text
                type="danger"
                size="small"
                :loading="revokingId === row.id"
                @click="revoke(row)"
              >
                作废
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </section>
    </main>
    <main v-else class="editor panel empty-editor">
      <el-empty :image-size="80" description="选择或新建密件" />
    </main>
  </div>
</template>

<style scoped>
.sealed-docs {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 12px;
  height: 100%;
  min-height: calc(100vh - 120px);
  padding: 12px;
  box-sizing: border-box;
}

.panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border: 1px solid var(--el-border-color-light);
  border-radius: 8px;
  background: var(--el-bg-color);
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.panel-header h1 {
  margin: 0;
  font-size: 18px;
}

.doc-items {
  flex: 1;
  overflow: auto;
  padding: 6px;
}

.doc-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px;
  border-radius: 6px;
  cursor: pointer;
}

.doc-item:hover {
  background: var(--el-fill-color-light);
}

.doc-item.active {
  background: var(--el-color-primary-light-9);
}

.doc-text {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
}

.doc-title {
  overflow: hidden;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-meta {
  overflow: hidden;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-delete {
  opacity: 0;
}

.doc-item:hover .doc-delete,
.doc-item.active .doc-delete {
  opacity: 1;
}

.editor {
  gap: 10px;
  padding: 12px;
  overflow: auto;
}

.empty-editor {
  align-items: center;
  justify-content: center;
}

.editor-header,
.code-form,
.created-code {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.slug-input {
  width: 200px;
}

.slug-label {
  padding: 4px 8px;
  border-radius: 4px;
  background: var(--el-fill-color);
}

.title-input {
  flex: 1;
  min-width: 200px;
}

.size-meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.content-input {
  flex: 1 0 auto;
  width: 100%;
  min-height: 420px;
  padding: 10px;
  box-sizing: border-box;
  border: 1px solid var(--el-border-color);
  border-radius: 6px;
  background: var(--el-fill-color-blank);
  color: var(--el-text-color-primary);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, 'Liberation Mono', monospace;
  font-size: 13px;
  line-height: 1.5;
  resize: vertical;
  tab-size: 2;
}

.content-input:focus {
  border-color: var(--el-color-primary);
  outline: none;
}

.codes {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--el-border-color-lighter);
}

.ttl-select {
  width: 120px;
}

.note-input {
  width: 260px;
}

.created-code {
  padding: 10px 12px;
  border: 1px solid var(--el-color-warning);
  border-radius: 6px;
  background: var(--el-color-warning-light-9);
}

.code-value {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 2px;
  user-select: all;
}

.pickup-url {
  display: flex;
  flex-basis: 100%;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.pickup-url code {
  overflow-wrap: anywhere;
  font-size: 13px;
  user-select: all;
}

.created-code strong {
  color: var(--el-color-danger);
}

@media (max-width: 768px) {
  .sealed-docs {
    grid-template-columns: 1fr;
  }
}
</style>
