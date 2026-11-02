<template>
  <div class="wechat-bots-page">
    <div class="toolbar">
      <h1>微信机器人</h1>
      <HelpTip content="拖动 # 排序，拖到别的组下即换组；勾选后在目标组头点「放入选中」批量入组。双击组名改名，选中组头按 Delete 删组（成员移到未分组）。组头设了档位/智能体后，跟组的成员一起改；标「单」的是单独设置，点它恢复跟组。" />
      <el-button size="small" @click="createGroup">新建分组</el-button>
      <el-button size="small" :icon="Download" :loading="downloading" @click="download">下载 xlsx</el-button>
      <transition name="wb-notice">
        <div v-if="notice" class="notice" :class="notice.type">
          <span>{{ notice.text }}</span>
          <el-icon class="notice-close" @click="notice = null"><Close /></el-icon>
        </div>
      </transition>
    </div>
    <div v-loading="!loaded" class="wb-table" :style="controlWidths">
      <div class="wb-grid wb-head">
        <span class="cell" />
        <span class="cell">#</span>
        <span class="cell">聊天</span>
        <span class="cell">类型</span>
        <span class="cell">启用</span>
        <span class="cell">运行状态</span>
        <span class="cell">在哪处理<HelpTip :content="LOCATION_HELP" /></span>
        <span class="cell">智能体<HelpTip :content="AGENT_HELP" /></span>
        <span class="cell">触发档位<HelpTip :content="TRIGGER_HELP" /></span>
        <span class="cell">跟聊分钟</span>
        <span class="cell">工作目录</span>
        <span class="cell">最近消息</span>
        <span class="cell">最近回复</span>
      </div>
      <div ref="listRef">
        <template v-for="(item, index) in items" :key="item.id">
          <GroupHeader
            v-if="item.header"
            class="wb-item"
            :data-index="index"
            :group="item.group"
            :count="item.count"
            :position="item.position"
            :named-group-count="namedGroupCount"
            :collapsed="collapsed.has(item.group)"
            :settings="groupSettings[item.group] ?? {}"
            :options="options"
            :has-direct="groupMeta(item.group).direct"
            :has-legacy="groupMeta(item.group).legacy"
            :has-trigger="groupMeta(item.group).trigger"
            :select-state="selectState(item.group)"
            :selected-outside="selectedOutside(item.group)"
            @toggle="toggleGroup(item.group)"
            @select="(v) => selectGroup(item.group, v)"
            @assign="assignSelected(item.group)"
            @rename="(name) => renameGroup(item.group, name)"
            @delete="deleteGroup(item.group)"
            @setting="(field, value) => setGroupSetting(item.group, field, value)"
          />
          <ChatRow
            v-else
            class="wb-item"
            :data-index="index"
            :row="item"
            :index-in-group="item.indexInGroup"
            :group-size="item.groupSize"
            :options="options"
            :saving="Boolean(saving[item.id])"
            :selected="selected.has(item.id)"
            @select="(v) => selectRow(item.id, v)"
            @save="(field, value) => saveField(item, field, value)"
            @follow="(field) => followGroup(item, field)"
          />
        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { Close, Download } from '@element-plus/icons-vue'
import type Sortable from 'sortablejs'
import HelpTip from './HelpTip.vue'
import GroupHeader from './GroupHeader.vue'
import ChatRow from './ChatRow.vue'
import {
  DIRECT_AGENTS, GROUP_PLACEHOLDER, LOCAL_AGENTS, LOCATIONS, buildItems, dropRow, groupSequence, inputWidth, newGroupName, selectWidth,
  type LayoutItem,
} from './layout'
import {
  assignWechatBotGroup,
  deleteWechatBotGroup,
  downloadWechatBotsXlsx,
  followWechatBotGroup,
  listWechatBots,
  renameWechatBotGroup,
  saveWechatBotGroupOrder,
  saveWechatBotOrder,
  setWechatBotGroupSetting,
  updateWechatBot,
  type GroupApplyResult,
  type GroupField,
  type WechatBotGroupSettings,
  type WechatBotOptions,
  type WechatBotRow,
} from '@/api/wechatBots'

const TRIGGER_HELP = '点名：只认 @机器人或引用机器人的消息；跟聊：被点名后若干分钟内由本地模型判断是否在对机器人说话；全收：每条都处理，明确 @ 或引用别人的除外。改完下一条消息起生效，无需重启。'
const LOCATION_HELP = '本机：由这台电脑（mf）上的智能体回复；转交 Mac 灵网：把消息交给 Mac 上的灵网主体处理；转交其他设备：交给设备代理转到其他设备处理。直连机器人固定在本机。'
const AGENT_HELP = 'Claude Code、Codex：本机的编程智能体，能读文件、跑命令后再回复；DeepSeek：直接调对话模型，不是 agent，只能聊天不能操作。转交时由对方设备选择。'
const COLLAPSED_KEY = 'codeyun.wechat-bots.collapsed-groups'

const rows = ref<WechatBotRow[]>([])
const groupOrder = ref<string[]>([])
const groupSettings = ref<Record<string, WechatBotGroupSettings>>({})
const collapsed = ref(new Set<string>(readCollapsed()))
const options = ref<WechatBotOptions | null>(null)
const selected = ref(new Set<string>())
const loaded = ref(false)
const downloading = ref(false)
const saving = reactive<Record<string, boolean>>({})
const listRef = ref<HTMLElement | null>(null)
const notice = ref<{ type: 'success' | 'error'; text: string } | null>(null)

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

const sequence = computed(() => groupSequence(rows.value, groupOrder.value))
const namedGroups = computed(() => sequence.value.filter(Boolean))
const namedGroupCount = computed(() => namedGroups.value.length)
const items = computed<LayoutItem<WechatBotRow>[]>(() => buildItems(rows.value, groupOrder.value, collapsed.value))

const metaByGroup = computed(() => {
  const result: Record<string, { direct: boolean; legacy: boolean; trigger: boolean }> = {}
  for (const r of rows.value) {
    const meta = (result[r.group] ??= { direct: false, legacy: false, trigger: false })
    if (r.kind === 'direct') meta.direct = true
    else meta.legacy = true
    if (!(r.kind === 'direct' && r.chat_type === '私聊')) meta.trigger = true
  }
  return result
})

function groupMeta(group: string) {
  return metaByGroup.value[group] ?? { direct: false, legacy: false, trigger: false }
}

/** 下拉框/输入框按本列最长内容（含组头占位）定宽，组头与行共用同一宽度变量，同列等宽。 */
const controlWidths = computed(() => {
  const location = LOCATIONS.map((c) => c.label)
  const agent = [...LOCAL_AGENTS, ...DIRECT_AGENTS].map((c) => c.label)
  const trigger = (options.value?.direct.trigger_mode ?? []).map((o) => o.label)
  const px = (n: number) => `${n}px`
  return {
    '--wb-location-w': px(selectWidth([...location, GROUP_PLACEHOLDER.location])),
    '--wb-agent-w': px(selectWidth([...agent, GROUP_PLACEHOLDER.agent])),
    '--wb-trigger-w': px(selectWidth([...trigger, GROUP_PLACEHOLDER.trigger])),
    '--wb-cwd-w': px(inputWidth(rows.value.filter((x) => x.kind === 'direct').map((x) => x.values.cwd ?? ''))),
  }
})

function selectState(group: string): 'none' | 'some' | 'all' {
  const members = rows.value.filter((r) => r.group === group)
  const picked = members.filter((r) => selected.value.has(r.id)).length
  return !picked ? 'none' : picked === members.length ? 'all' : 'some'
}

function selectedOutside(group: string): number {
  return rows.value.filter((r) => r.group !== group && selected.value.has(r.id)).length
}

function selectRow(id: string, checked: boolean) {
  const next = new Set(selected.value)
  if (checked) next.add(id)
  else next.delete(id)
  selected.value = next
}

function selectGroup(group: string, checked: boolean) {
  const next = new Set(selected.value)
  for (const r of rows.value) if (r.group === group) checked ? next.add(r.id) : next.delete(r.id)
  selected.value = next
}

let noticeTimer: ReturnType<typeof setTimeout> | undefined

/** 顶部浮动提示：成功几秒后消失，失败留着等手动关。 */
function showNotice(type: 'success' | 'error', text: string) {
  clearTimeout(noticeTimer)
  notice.value = { type, text }
  if (type === 'success') noticeTimer = setTimeout(() => { notice.value = null }, 4000)
}

function errorDetail(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}

function reportApply(result: GroupApplyResult, done: string) {
  if (result.failed.length) {
    showNotice('error', `${done}，${result.failed.length} 条未改：${result.failed.map((f) => `${f.name}（${f.reason}）`).join('；')}`)
  } else {
    showNotice('success', done)
  }
}

async function load() {
  try {
    const data = await listWechatBots()
    rows.value = data.rows
    groupOrder.value = data.group_order ?? []
    groupSettings.value = data.group_settings ?? {}
    options.value = data.options
    const ids = new Set(data.rows.map((r) => r.id))
    selected.value = new Set([...selected.value].filter((id) => ids.has(id)))
    loaded.value = true
    void initSortable()
  } catch {
    showNotice('error', '读取失败')
  }
}

/** 执行一次修改；无论成败都重新读取，页面以后端为准。 */
async function run(action: () => Promise<void>, fallback: string) {
  try {
    await action()
  } catch (error) {
    showNotice('error', errorDetail(error, fallback))
  } finally {
    await load()
  }
}

async function saveField(row: WechatBotRow, field: string, value: unknown) {
  saving[row.id] = true
  await run(async () => {
    const result = await updateWechatBot(row.id, field, value)
    if (result.changed) showNotice('success', row.kind === 'legacy' ? '已写回，旧版机器人空闲后重载生效' : '已写回，下一条消息起生效')
  }, '保存失败')
  saving[row.id] = false
}

async function followGroup(row: WechatBotRow, field: GroupField) {
  saving[row.id] = true
  await run(async () => reportApply(await followWechatBotGroup(row.id, field), `「${row.name}」已恢复跟组`), '恢复跟组失败')
  saving[row.id] = false
}

async function setGroupSetting(group: string, field: GroupField, value: string | number | null) {
  await run(async () => {
    const result = await setWechatBotGroupSetting(group, field, value)
    reportApply(result, value === null ? `「${group}」已取消组设置，成员保持现值` : `「${group}」已设置，${result.applied} 条跟组生效`)
  }, '组设置失败')
}

async function assignSelected(group: string) {
  const ids = rows.value.filter((r) => r.group !== group && selected.value.has(r.id)).map((r) => r.id)
  if (!ids.length) return
  await run(async () => {
    const result = await assignWechatBotGroup(ids, group)
    selected.value = new Set()
    reportApply(result, group ? `已放入「${group}」${ids.length} 条` : `已移出 ${ids.length} 条`)
  }, '放入分组失败')
}

async function renameGroup(oldName: string, newName: string) {
  if (namedGroups.value.includes(newName)) {
    showNotice('error', `已有分组「${newName}」`)
    return
  }
  await run(async () => {
    await renameWechatBotGroup(oldName, newName)
    if (collapsed.value.has(oldName)) {
      toggleGroup(oldName)
      toggleGroup(newName)
    }
  }, '改名失败')
}

async function deleteGroup(group: string) {
  try {
    await ElMessageBox.confirm(`删除分组「${group}」？成员移到未分组，各自的值不变。`, '删除分组', { type: 'warning' })
  } catch {
    return
  }
  await run(async () => {
    await deleteWechatBotGroup(group)
    showNotice('success', `已删除分组「${group}」`)
  }, '删除分组失败')
}

async function createGroup() {
  const name = newGroupName(namedGroups.value)
  await run(async () => {
    await saveWechatBotGroupOrder([...namedGroups.value, name])
    showNotice('success', `已新建「${name}」，双击组名改名`)
  }, '新建分组失败')
}

let sortable: Sortable | null = null
let dropTarget: { group: string; after: boolean } | null = null

function itemOf(el: Element | null | undefined): LayoutItem<WechatBotRow> | undefined {
  const index = (el as HTMLElement | null | undefined)?.dataset?.index
  return index == null ? undefined : items.value[Number(index)]
}

async function initSortable() {
  if (sortable || !listRef.value) return
  const { default: SortableCtor } = await import('sortablejs')
  if (sortable || !listRef.value) return
  sortable = SortableCtor.create(listRef.value, {
    handle: '.sortable-order-handle',
    draggable: '.wb-item',
    animation: 150,
    onStart: () => {
      dropTarget = null
    },
    // 行可拖到任意位置（落点上方最近的组头即新分组）；组头只与其他已命名组头换位
    onMove: (evt) => {
      const dragged = itemOf(evt.dragged)
      const related = itemOf(evt.related)
      if (!dragged || !related) return false
      if (!dragged.header) return true
      if (!related.header || !related.group) return false
      dropTarget = { group: related.group, after: Boolean(evt.willInsertAfter) }
      return true
    },
    onEnd: ({ item, from, oldIndex, newIndex }) => {
      // 先还原 DOM，再由 Vue 按新数据渲染
      from.removeChild(item)
      from.insertBefore(item, from.children[oldIndex ?? 0] ?? null)
      if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
      const dragged = items.value[oldIndex]
      if (dragged?.header) void moveGroup(dragged.group)
      else if (dragged) void moveRow(dragged, oldIndex, newIndex)
    },
  })
}

async function moveRow(dragged: WechatBotRow, oldIndex: number, newIndex: number) {
  const result = dropRow(items.value, rows.value, groupOrder.value, collapsed.value, oldIndex, newIndex)
  if (!result) return
  const changedGroup = result.group !== dragged.group
  rows.value = result.order
  await run(async () => {
    if (changedGroup) reportApply(await assignWechatBotGroup([dragged.id], result.group),
      result.group ? `「${dragged.name}」已放入「${result.group}」` : `「${dragged.name}」已移出分组`)
    await saveWechatBotOrder(result.order.map((r) => r.id))
  }, '保存顺序失败')
}

async function moveGroup(group: string) {
  const target = dropTarget
  if (!target || target.group === group) return
  const next = namedGroups.value.filter((g) => g !== group)
  next.splice(next.indexOf(target.group) + (target.after ? 1 : 0), 0, group)
  groupOrder.value = next
  await run(() => saveWechatBotGroupOrder(next), '保存分组顺序失败')
}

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
    showNotice('error', '下载失败')
  } finally {
    downloading.value = false
  }
}

/** 运行配置也会由后台迁移：可见时同步，保持表格与实际体系一致。 */
let refreshTimer: ReturnType<typeof setInterval> | undefined
function onVisible() {
  if (document.visibilityState === 'visible') void load()
}

onMounted(() => {
  void load()
  document.addEventListener('visibilitychange', onVisible)
  refreshTimer = setInterval(() => {
    if (document.visibilityState === 'visible' && !Object.values(saving).some(Boolean)
        && !tableRef.value?.contains(document.activeElement)) void load()
  }, 5000)
})

onUnmounted(() => {
  document.removeEventListener('visibilitychange', onVisible)
  clearInterval(refreshTimer)
  clearTimeout(noticeTimer)
  sortable?.destroy()
  sortable = null
})
</script>

<style scoped>
.wechat-bots-page {
  padding: 16px;
  text-align: left;
}

.toolbar {
  position: sticky;
  top: 0;
  z-index: 5;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0 8px;
  background: var(--el-bg-color);
}

.toolbar h1 {
  margin: 0;
  font-size: 18px;
}

.notice {
  position: absolute;
  left: 50%;
  top: 4px;
  transform: translateX(-50%);
  display: flex;
  align-items: center;
  gap: 8px;
  width: max-content;
  max-width: min(720px, 90vw);
  padding: 6px 12px;
  border-radius: 4px;
  font-size: 13px;
  box-shadow: var(--el-box-shadow-light);
}

.notice.success {
  color: var(--el-color-success);
  background: var(--el-color-success-light-9);
}

.notice.error {
  color: var(--el-color-danger);
  background: var(--el-color-danger-light-9);
}

.notice-close {
  cursor: pointer;
}

.wb-notice-enter-active,
.wb-notice-leave-active {
  transition: opacity 0.2s;
}

.wb-notice-enter-from,
.wb-notice-leave-to {
  opacity: 0;
}

.wb-table {
  display: grid;
  grid-template-columns: repeat(13, max-content);
  width: fit-content;
  max-width: 100%;
  overflow-x: auto;
  border: 1px solid var(--el-border-color-lighter);
  font-size: 12px;
}

.wb-head {
  color: var(--el-text-color-secondary);
  font-weight: 600;
  background: var(--el-fill-color-lighter);
}
</style>

<style>
/* 组头与行是子组件，共用同一列模板，同列等宽 */
.wb-table > *,
.wb-table .wb-grid {
  display: grid;
  grid-column: 1 / -1;
  grid-template-columns: subgrid;
}

.wb-table .wb-grid {
  align-items: center;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.wb-table .wb-grid > .cell {
  box-sizing: border-box;
  min-width: 0;
  padding: 6px;
  white-space: nowrap;
}

.wb-table .el-checkbox {
  vertical-align: middle;
  height: auto;
}

.wb-table .sortable-ghost {
  opacity: 0.4;
}
</style>
