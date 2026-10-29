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
      :data="rows"
      row-key="id"
      border
      stripe
      size="small"
      table-layout="auto"
      class="bots-table"
    >
      <el-table-column label="#" align="center">
        <template #default="{ $index }">
          <SortableOrderHandle :index="$index" :total="rows.length" size="xs" />
        </template>
      </el-table-column>
      <el-table-column prop="name" label="聊天" />
      <el-table-column prop="chat_type" label="类型" />
      <el-table-column prop="system" label="体系" />
      <el-table-column label="启用">
        <template #default="{ row }">
          <el-select :model-value="row.values.enabled" size="small" class="sel-xs" :disabled="saving[row.id]"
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
          <el-select v-if="row.kind === 'legacy'" :model-value="row.values.processor" size="small" class="sel-md"
                     :disabled="saving[row.id]" @change="(v: string) => save(row, 'processor', v)">
            <el-option v-for="p in options?.legacy.processor ?? []" :key="p" :label="p" :value="p" />
          </el-select>
          <el-select v-else :model-value="row.values.agent" size="small" class="sel-xs" :disabled="saving[row.id]"
                     @change="(v: string) => save(row, 'agent', v)">
            <el-option v-for="a in options?.direct.agent ?? []" :key="a" :label="a" :value="a" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column prop="model" label="模型系列" />
      <el-table-column label="前置分流">
        <template #default="{ row }">
          <el-select v-if="row.kind === 'legacy'" :model-value="row.values.message_routing" size="small" class="sel-xs"
                     :disabled="saving[row.id]" @change="(v: boolean) => save(row, 'message_routing', v)">
            <el-option label="有" :value="true" />
            <el-option label="无" :value="false" />
          </el-select>
          <span v-else>{{ row.router }}</span>
        </template>
      </el-table-column>
      <el-table-column label="唤醒方式">
        <template #default="{ row }">
          <el-select v-if="row.kind === 'legacy'" :model-value="row.values.wake_mode" size="small" class="sel-md"
                     :disabled="saving[row.id]" @change="(v: string) => save(row, 'wake_mode', v)">
            <el-option v-for="w in options?.legacy.wake_mode ?? []" :key="w.value" :label="w.label" :value="w.value" />
          </el-select>
          <el-select v-else :model-value="row.values.wake_minutes" size="small" class="sel-md"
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
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Download, RefreshRight } from '@element-plus/icons-vue'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import { useSortableList } from '@/utils/useSortableList'
import {
  downloadWechatBotsXlsx,
  listWechatBots,
  saveWechatBotOrder,
  updateWechatBot,
  type WechatBotOptions,
  type WechatBotRow,
} from '@/api/wechatBots'

const rows = ref<WechatBotRow[]>([])
const options = ref<WechatBotOptions | null>(null)
const loading = ref(false)
const downloading = ref(false)
const saving = reactive<Record<string, boolean>>({})
const cwdDraft = reactive<Record<string, string>>({})
const tableRef = ref<{ $el: HTMLElement } | null>(null)
const tbody = ref<HTMLElement | null>(null)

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
    options.value = data.options
    for (const row of data.rows) cwdDraft[row.id] = row.values.cwd ?? ''
    tbody.value = tableRef.value?.$el.querySelector('.el-table__body-wrapper tbody') ?? null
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
    if (result.changed) ElMessage.success(row.kind === 'legacy' ? '已写回，旧版机器人空闲后重载生效' : '已写回，下一条消息起生效')
  } catch (error) {
    ElMessage.error(errorDetail(error, '保存失败'))
  } finally {
    saving[row.id] = false
    await load()
  }
}

useSortableList({
  listRef: tbody,
  getDeps: () => [tbody.value, rows.value.length],
  onReorder: async (oldIndex, newIndex) => {
    const next = [...rows.value]
    const [moved] = next.splice(oldIndex, 1)
    next.splice(newIndex, 0, moved)
    rows.value = next
    try {
      await saveWechatBotOrder(next.map((r) => r.id))
    } catch (error) {
      ElMessage.error(errorDetail(error, '保存顺序失败'))
      await load()
    }
  },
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
