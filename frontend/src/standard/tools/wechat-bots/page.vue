<template>
  <div class="wechat-bots-page">
    <div class="toolbar">
      <h1>微信机器人</h1>
      <el-button :icon="RefreshRight" :loading="loading" @click="load">刷新</el-button>
      <el-button :icon="Download" :loading="downloading" @click="download">下载 xlsx</el-button>
    </div>
    <el-table
      ref="tableRef"
      v-loading="loading"
      :data="items"
      row-key="id"
      border
      size="small"
      table-layout="auto"
      class="bots-table"
      :span-method="spanMethod"
      :row-class-name="rowClassName"
    >
      <el-table-column label="#" align="center">
        <template #default="{ row }">
          <div v-if="row.header" class="group-title">
            <SortableOrderHandle v-if="row.group" :index="row.position" :total="namedGroupCount" size="xs" />
            <span class="group-toggle" @click="toggleGroup(row.group)">
              <el-icon><ArrowRight v-if="collapsed.has(row.group)" /><ArrowDown v-else /></el-icon>
              {{ row.group || '未分组' }}（{{ row.count }}）
            </span>
          </div>
          <SortableOrderHandle v-else :index="row.indexInGroup" :total="Math.max(row.groupSize, 10)" size="xs" />
        </template>
      </el-table-column>
      <el-table-column label="分组">
        <template #default="{ row }">
          <el-select placeholder="" :model-value="row.group" size="small" class="sel-md" filterable allow-create clearable
                     default-first-option :disabled="saving[row.id]"
                     @change="(v: string | undefined) => save(row, 'group', (v ?? '').trim())">
            <el-option v-for="g in groupNames" :key="g" :label="g" :value="g" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column prop="name" label="聊天" />
      <el-table-column prop="chat_type" label="类型" />
      <el-table-column prop="system" label="体系" />
      <el-table-column label="启用">
        <template #default="{ row }">
          <el-select placeholder="" :model-value="row.values.enabled" size="small" class="sel-xs" :disabled="saving[row.id]"
                     @change="(v: boolean) => save(row, 'enabled', v)">
            <el-option label="是" :value="true" />
            <el-option label="否" :value="false" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="运行状态">
        <template #default="{ row }"><span class="clip" :title="row.status">{{ row.status }}</span></template>
      </el-table-column>
      <el-table-column label="智能体">
        <template #default="{ row }">
          <el-select placeholder="" v-if="row.kind === 'legacy'" :model-value="row.values.processor" size="small" class="sel-md"
                     :disabled="saving[row.id]" @change="(v: string) => save(row, 'processor', v)">
            <el-option v-for="p in options?.legacy.processor ?? []" :key="p" :label="p" :value="p" />
          </el-select>
          <el-select placeholder="" v-else :model-value="row.values.agent" size="small" class="sel-xs" :disabled="saving[row.id]"
                     @change="(v: string) => save(row, 'agent', v)">
            <el-option v-for="a in options?.direct.agent ?? []" :key="a" :label="a" :value="a" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column prop="model" label="模型系列" />
      <el-table-column label="前置分流">
        <template #default="{ row }">
          <el-select placeholder="" v-if="row.kind === 'legacy'" :model-value="row.values.message_routing" size="small" class="sel-xs"
                     :disabled="saving[row.id]" @change="(v: boolean) => save(row, 'message_routing', v)">
            <el-option label="有" :value="true" />
            <el-option label="无" :value="false" />
          </el-select>
          <span v-else>{{ row.router }}</span>
        </template>
      </el-table-column>
      <el-table-column label="唤醒方式">
        <template #default="{ row }">
          <el-select placeholder="" v-if="row.kind === 'legacy'" :model-value="row.values.wake_mode" size="small" class="sel-md"
                     :disabled="saving[row.id]" @change="(v: string) => save(row, 'wake_mode', v)">
            <el-option v-for="w in options?.legacy.wake_mode ?? []" :key="w.value" :label="w.label" :value="w.value" />
          </el-select>
          <el-select placeholder="" v-else :model-value="row.values.wake_minutes" size="small" class="sel-md"
                     :disabled="saving[row.id]" @change="(v: number) => save(row, 'wake_minutes', v)">
            <el-option v-for="m in wakeMinuteChoices" :key="m" :label="m === 0 ? '关闭（只认 @）' : `${m} 分钟`" :value="m" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="工作目录">
        <template #default="{ row }">
          <el-input v-if="row.kind === 'direct'" v-model="cwdDraft[row.id]" size="small" class="cwd-input"
                    :title="row.values.cwd" :disabled="saving[row.id]"
                    @change="(v: string) => save(row, 'cwd', v)" />
        </template>
      </el-table-column>
      <el-table-column prop="last_message_at" label="最近消息" />
      <el-table-column prop="last_reply_at" label="最近回复" />
    </el-table>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ArrowDown, ArrowRight, Download, RefreshRight } from '@element-plus/icons-vue'
import type Sortable from 'sortablejs'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import {
  downloadWechatBotsXlsx,
  listWechatBots,
  saveWechatBotGroupOrder,
  saveWechatBotOrder,
  updateWechatBot,
  type WechatBotOptions,
  type WechatBotRow,
} from '@/api/wechatBots'

interface GroupHeader {
  id: string
  header: true
  group: string
  count: number
  position: number
}

type BotItem = WechatBotRow & { header: false; indexInGroup: number; groupSize: number }
type TableItem = GroupHeader | BotItem

const COLLAPSED_KEY = 'codeyun.wechat-bots.collapsed-groups'
const COLUMN_COUNT = 14

const rows = ref<WechatBotRow[]>([])
const groupOrder = ref<string[]>([])
const collapsed = ref(new Set<string>(readCollapsed()))
const options = ref<WechatBotOptions | null>(null)
const loading = ref(false)
const downloading = ref(false)
const saving = reactive<Record<string, boolean>>({})
const cwdDraft = reactive<Record<string, string>>({})
const tableRef = ref<{ $el: HTMLElement } | null>(null)
const tbody = ref<HTMLElement | null>(null)

function readCollapsed(): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(COLLAPSED_KEY) || '[]')
    return Array.isArray(value) ? value.filter((g): g is string => typeof g === 'string') : []
  } catch {
    return []
  }
}

function toggleGroup(group: string) {
  const next = new Set(collapsed.value)
  if (next.has(group)) next.delete(group)
  else next.add(group)
  collapsed.value = next
  localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...next]))
}

/** 分组段顺序：保存的顺序在前，其余按首次出现，未分组（''）最后。 */
const groupSequence = computed(() => {
  const present = [...new Set(rows.value.map((r) => r.group).filter(Boolean))]
  return [
    ...groupOrder.value.filter((g) => present.includes(g)),
    ...present.filter((g) => !groupOrder.value.includes(g)),
    '',
  ]
})

const groupNames = computed(() => [...new Set([...groupOrder.value, ...rows.value.map((r) => r.group)].filter(Boolean))])
const namedGroupCount = computed(() => groupSequence.value.length - 1)

const items = computed<TableItem[]>(() => {
  const result: TableItem[] = []
  groupSequence.value.forEach((group, position) => {
    const members = rows.value.filter((r) => r.group === group)
    if (!members.length) return
    result.push({ id: `group:${group}`, header: true, group, count: members.length, position })
    if (collapsed.value.has(group)) return
    members.forEach((r, i) => result.push({ ...r, header: false, indexInGroup: i, groupSize: members.length }))
  })
  return result
})

function spanMethod({ row, columnIndex }: { row: TableItem; columnIndex: number }) {
  if (!row.header) return [1, 1]
  return columnIndex === 0 ? [1, COLUMN_COUNT] : [0, 0]
}

function rowClassName({ row, rowIndex }: { row: TableItem; rowIndex: number }) {
  return `wb-i-${rowIndex}${row.header ? ' group-row' : ''}`
}

const wakeMinuteChoices = computed(() => {
  const range = options.value?.direct.wake_minutes ?? { min: 0, max: 60 }
  return Array.from({ length: range.max - range.min + 1 }, (_, i) => range.min + i)
})

function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}

async function load() {
  loading.value = true
  try {
    const data = await listWechatBots()
    rows.value = data.rows
    groupOrder.value = data.group_order ?? []
    options.value = data.options
    for (const row of data.rows) cwdDraft[row.id] = row.values.cwd ?? ''
    tbody.value = tableRef.value?.$el.querySelector('.el-table__body-wrapper tbody') ?? null
    void initSortable()
  } catch {
    ElMessage.error('读取失败')
  } finally {
    loading.value = false
  }
}

async function save(row: WechatBotRow, field: string, value: unknown) {
  saving[row.id] = true
  try {
    const result = await updateWechatBot(row.id, field, value)
    if (result.changed && field !== 'group') {
      ElMessage.success(row.kind === 'legacy' ? '已写回，旧版机器人空闲后重载生效' : '已写回，下一条消息起生效')
    }
  } catch (error) {
    ElMessage.error(errorDetail(error, '保存失败'))
  } finally {
    saving[row.id] = false
    await load()
  }
}

let sortable: Sortable | null = null
let dropTarget: { group: string; after: boolean } | null = null

function itemOf(el: Element | null | undefined): TableItem | undefined {
  const match = el?.className.match(/\bwb-i-(\d+)\b/)
  return match ? items.value[Number(match[1])] : undefined
}

async function initSortable() {
  if (sortable || !tbody.value) return
  const { default: SortableCtor } = await import('sortablejs')
  if (sortable || !tbody.value) return
  sortable = SortableCtor.create(tbody.value, {
    handle: '.sortable-order-handle',
    draggable: 'tr',
    animation: 150,
    onStart: () => {
      dropTarget = null
    },
    // 行只在本分组内移动；分组标题只与其他已命名分组的标题换位
    onMove: (evt) => {
      const dragged = itemOf(evt.dragged)
      const related = itemOf(evt.related)
      if (!dragged || !related) return false
      if (dragged.header) {
        if (!related.header || !related.group) return false
        dropTarget = { group: related.group, after: Boolean(evt.willInsertAfter) }
        return true
      }
      return !related.header && related.group === dragged.group
    },
    onEnd: ({ item, from, oldIndex, newIndex }) => {
      // 先还原 DOM，再由 Vue 按新数据渲染
      from.removeChild(item)
      from.insertBefore(item, from.children[oldIndex ?? 0] ?? null)
      if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
      const dragged = items.value[oldIndex]
      if (dragged?.header) void moveGroup(dragged.group)
      else if (dragged) void moveRow(dragged, items.value[newIndex])
    },
  })
}

async function moveRow(dragged: BotItem, target: TableItem | undefined) {
  if (!target || target.header || target.group !== dragged.group) return
  const members = rows.value.filter((r) => r.group === dragged.group)
  const from = members.findIndex((r) => r.id === dragged.id)
  const to = members.findIndex((r) => r.id === target.id)
  const [moved] = members.splice(from, 1)
  members.splice(to, 0, moved)
  const next = groupSequence.value.flatMap((g) => (g === dragged.group ? members : rows.value.filter((r) => r.group === g)))
  rows.value = next
  try {
    await saveWechatBotOrder(next.map((r) => r.id))
  } catch (error) {
    ElMessage.error(errorDetail(error, '保存顺序失败'))
    await load()
  }
}

async function moveGroup(group: string) {
  const target = dropTarget
  if (!target || target.group === group) return
  const next = groupSequence.value.filter((g) => g && g !== group)
  next.splice(next.indexOf(target.group) + (target.after ? 1 : 0), 0, group)
  groupOrder.value = next
  try {
    await saveWechatBotGroupOrder(next)
  } catch (error) {
    ElMessage.error(errorDetail(error, '保存分组顺序失败'))
    await load()
  }
}

onUnmounted(() => {
  sortable?.destroy()
  sortable = null
})

async function download() {
  downloading.value = true
  try {
    const blob = await downloadWechatBotsXlsx()
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = '微信机器人.xlsx'
    link.click()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('下载失败')
  } finally {
    downloading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.wechat-bots-page {
  padding: 16px;
  text-align: left;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.toolbar h1 {
  margin: 0 8px 0 0;
  font-size: 18px;
}

.bots-table {
  width: fit-content;
  max-width: 100%;
}

.bots-table :deep(.cell) {
  white-space: nowrap;
}

.bots-table :deep(.group-row td) {
  background: var(--el-fill-color-light);
}

.group-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
}

.group-toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  cursor: pointer;
}

.clip {
  display: inline-block;
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  vertical-align: middle;
}

.sel-xs {
  width: 64px;
}

.sel-md {
  width: 128px;
}

.cwd-input {
  width: 220px;
}
</style>
