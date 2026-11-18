<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import api from '@/api'
import { useUserStore } from '@/store/userStore'
import ResumeCard from './ResumeCard.vue'
import ResumeScrollRail from './ResumeScrollRail.vue'
import { buildResumeTimeline, resumeAxisDateLabel, resumeDateLabel, type ResumeEntry, type ResumeLane, type ResumeOrder } from './resume'
interface ResumeContent {
  experiences: ResumeEntry[]
  thoughts: ResumeEntry[]
}
const active = ref({ experience: '', thought: '' })
const userStore = useUserStore()
const resumeData = ref<ResumeContent | null>(null)
const loading = ref(false)
const error = ref(false)
const retry = ref(0)
// 退出或换账号时立即卸载私有内容；迟到的请求不能恢复旧会话数据。
watch(() => [userStore.isAdmin, userStore.token, retry.value] as const, async ([isAdmin], _, cleanup) => {
  resumeData.value = null
  error.value = false
  loading.value = false
  if (!isAdmin) return
  const controller = new AbortController()
  cleanup(() => controller.abort())
  loading.value = true
  try {
    const response = await api.get<ResumeContent>('/admin/author-resume', { signal: controller.signal })
    if (controller.signal.aborted) return
    active.value = { experience: response.data.experiences[0]?.id ?? '', thought: response.data.thoughts[0]?.id ?? '' }
    resumeData.value = response.data
  } catch {
    if (!controller.signal.aborted) error.value = true
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })
type Lane = ResumeLane['key']
const view = ref<'both' | Lane>('both')
const order = ref<ResumeOrder>('asc')
const timelineRoot = ref<HTMLElement | null>(null)
const orderLabel = computed(() => order.value === 'asc' ? '从早到晚，点击改为从晚到早' : '从晚到早，点击改为从早到晚')
const lanes = computed<ResumeLane[]>(() => [
  { key: 'experience', label: '历练', entries: resumeData.value?.experiences ?? [] },
  { key: 'thought', label: '想法', entries: resumeData.value?.thoughts ?? [] },
])
function isLaneEnabled(lane: Lane) {
  return view.value === 'both' || view.value === lane
}

const shownLanes = computed(() => lanes.value.filter(lane => isLaneEnabled(lane.key)))
const timeline = computed(() => buildResumeTimeline(shownLanes.value, order.value))
const rowTracks = computed(() => timeline.value.rows.map((row, index, rows) => {
  const next = rows[index + 1]
  const days = next ? Math.abs(row.date - next.date) / 86_400_000 : 0
  // 按时间差留出最小间距，实际行高随同日正文增长。
  return `minmax(${Math.min(92, Math.max(26, Math.round(days / 6)))}px, auto)`
}).join(' '))

function switchLane(lane: Lane) {
  // 单栏时只允许打开另一栏，始终保留至少一栏。
  if (view.value === lane) return
  if (view.value === 'both') {
    view.value = lane === 'experience' ? 'thought' : 'experience'
  } else {
    view.value = 'both'
  }
}

async function toggleOrder() {
  order.value = order.value === 'asc' ? 'desc' : 'asc'
  await nextTick()
  const root = timelineRoot.value
  if (root && root.getBoundingClientRect().top < 0) root.scrollIntoView({ block: 'start' })
}

function cardId(lane: Lane, id: string) {
  return `resume-${lane}-${id}`
}

function select(lane: Lane, id: string) {
  active.value[lane] = id
  document.getElementById(cardId(lane, id))?.scrollIntoView({ block: 'start' })
}

async function updateEntry(lane: Lane, entry: ResumeEntry) {
  if (!resumeData.value) return
  const entries = lane === 'experience' ? resumeData.value.experiences : resumeData.value.thoughts
  const index = entries.findIndex(item => item.id === entry.id)
  if (index < 0) return
  const moved = entries[index]?.startDate !== entry.startDate
  entries[index] = entry
  if (moved) {
    await nextTick()
    select(lane, entry.id)
  }
}

function selectShared(labels: (typeof timeline.value.rows)[number]['shared'][number]['labels']) {
  const first = labels.find(label => label.endpoint === 'start') ?? labels[0]
  if (!first) return
  for (const lane of shownLanes.value) {
    const item = (first.item.lane === lane.key ? first : labels.find(label => label.item.lane === lane.key))?.item
    if (item) active.value[lane.key] = item.entry.id
  }
  select(first.item.lane, first.item.entry.id)
}
</script>
<template>
  <main v-if="userStore.isAdmin && resumeData" class="author-page">
    <div class="resume-sheet">
      <div class="resume-layout" :class="`view-${view}`">
        <header class="lane-headings" aria-label="简历分类">
          <template v-for="lane in lanes" :key="lane.key">
            <button type="button" :class="lane.key" :aria-pressed="isLaneEnabled(lane.key)"
              :aria-disabled="view === lane.key" :title="view === lane.key ? '至少保留一个模块' : undefined"
              @click="switchLane(lane.key)">{{ lane.label }}</button>
            <button v-if="lane.key === 'experience'" type="button" class="timeline-order"
              :aria-label="orderLabel" :title="orderLabel" @click="toggleOrder">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
                stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path :d="order === 'asc' ? 'M12 21V3 M6 9l6-6 6 6' : 'M12 3v18 M6 15l6 6 6-6'" />
              </svg>
            </button>
          </template>
        </header>

        <ResumeScrollRail />
        <div id="resume-timeline" ref="timelineRoot" class="resume-timeline" :style="{ '--date-tracks': rowTracks }">
          <div v-for="lane in shownLanes" :key="lane.key" class="axis-line" :class="lane.key" aria-hidden="true"></div>
          <button v-for="{ item, top, bottom } in timeline.ranges" :key="`${item.lane}:${item.entry.id}`"
            class="axis-range" :class="[item.lane, { selected: active[item.lane] === item.entry.id }]"
            :style="{ gridRow: `${top} / ${bottom}` }" type="button"
            :aria-label="`${item.entry.title}，${resumeDateLabel(item.entry)}`" :title="item.entry.title"
            @click="select(item.lane, item.entry.id)"></button>

          <div v-for="(row, index) in timeline.rows" :key="row.date" class="date-row"
            :data-date="row.date" :style="{ '--date-row': index + 1 }">
            <div v-for="lane in shownLanes" :key="`date:${lane.key}`" class="axis-labels" :class="lane.key">
              <template v-if="lane.key === 'experience'">
                <button v-for="{ text, labels } in row.shared" :key="text" type="button" class="axis-date shared"
                  :class="{ selected: labels.some(({ item }) => active[item.lane] === item.entry.id) }"
                  :aria-label="`${text}，${labels.map(({ item }) => item.entry.title).join('、')}`"
                  @click="selectShared(labels)">{{ resumeAxisDateLabel(text) }}</button>
              </template>
              <button v-for="{ item, text, endpoint } in row.labels.filter(label => label.item.lane === lane.key)"
                :key="`${item.entry.id}:${endpoint}`" type="button" class="axis-date"
                :class="{ selected: active[item.lane] === item.entry.id }"
                :aria-label="`${text}，${item.entry.title}`" @click="select(item.lane, item.entry.id)">{{ resumeAxisDateLabel(text) }}</button>
            </div>
            <div v-for="lane in shownLanes" :key="`cards:${lane.key}`" class="resume-cards" :class="lane.key">
              <ResumeCard v-for="item in row.starts.filter(item => item.lane === lane.key)"
                :id="cardId(item.lane, item.entry.id)" :key="item.entry.id" :entry="item.entry"
                :lane="item.lane" @saved="updateEntry(item.lane, $event)" />
            </div>
          </div>
        </div>
      </div>
    </div>
  </main>
  <main v-else class="public-contact">
    <h1>我的简历</h1>
    <p v-if="userStore.isAdmin && loading" class="private-status" role="status">正在加载完整履历…</p>
    <p v-if="userStore.isAdmin && error" class="private-status" role="alert">完整履历加载失败。<button type="button" @click="retry++">重试</button></p>
  </main>
</template>
<style scoped>
:global(.pane-body:has(.resume-scroll-rail-ready)) { scrollbar-width: none; }
:global(.pane-body:has(.resume-scroll-rail-ready)::-webkit-scrollbar) { display: none; }
.public-contact { min-height: 100%; box-sizing: border-box; padding: 40px; background: #f6f8fb; color: #334155; }
.public-contact h1 { margin: 0 0 24px; color: #111827; font-size: 32px; line-height: 1.25; letter-spacing: normal; font-weight: 700; }
.public-contact p { font-size: 16px; line-height: 1.85; margin: 0; }
.public-contact strong { color: #111827; font-weight: 700; }
.public-contact .private-status { margin-top: 20px; font-size: 13px; color: #6b7889; }
@media (max-width: 640px) { .public-contact { padding: 24px; }.public-contact h1 { font-size: 28px; }.public-contact p { font-size: 15px; } }

.author-page {
  --experience-color: #356d98;
  --thought-color: #96713c;
  --resume-background: #f8fafc;
  --resume-heading-height: 57px;
  --resume-heading-gap: 16px;
  min-height: 100%;
  box-sizing: border-box;
  padding: 0 clamp(20px, 3vw, 56px) 22px;
  background: var(--resume-background);
  color: #233449;
}
.resume-sheet { max-width: 1380px; margin: 0 auto; }
button { font: inherit; cursor: pointer; }
button:focus-visible { outline: 2px solid #356d98; outline-offset: 3px; }
.experience { --lane-color: var(--experience-color); }
.thought { --lane-color: var(--thought-color); }
.resume-layout { --lane-columns: minmax(0, 1fr) 84px 84px minmax(0, 1fr); }
.resume-layout.view-experience { --lane-columns: minmax(0, 1fr) 84px 0px 0px; }
.resume-layout.view-thought { --lane-columns: 0px 0px 84px minmax(0, 1fr); }
.lane-headings {
  position: sticky;
  top: 0;
  z-index: 3;
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 16px;
  height: var(--resume-heading-height);
  box-sizing: border-box;
  border-bottom: 1px solid #dce2e9;
  margin-bottom: var(--resume-heading-gap);
  background: var(--resume-background);
}
.lane-headings button { padding: 0; border: 0; color: var(--lane-color); background: transparent; font-size: 18px; font-weight: 600; }
.lane-headings button[aria-pressed='false'] { color: #687585; }
.lane-headings button[aria-disabled='true'] { cursor: default; }
.lane-headings .timeline-order {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 4px;
  color: #526176;
}
.lane-headings .timeline-order:hover { background: #eaf0f6; }
.timeline-order svg { width: 19px; height: 19px; }
.resume-timeline { display: grid; grid-template-columns: var(--lane-columns); grid-template-rows: var(--date-tracks); scroll-margin-top: 64px; overflow-anchor: none; }
.date-row { display: contents; }
.resume-cards, .axis-labels { grid-row: var(--date-row); min-width: 0; }
.resume-cards.experience { grid-column: 1; padding-inline-end: 20px; }
.resume-cards.thought { grid-column: 4; padding-inline-start: 20px; }
.axis-line.experience, .axis-range.experience, .axis-labels.experience { grid-column: 2; }
.axis-line.thought, .axis-range.thought, .axis-labels.thought { grid-column: 3; }
.axis-line, .axis-range { transform: translateY(8px); justify-self: start; margin-inline-start: 8px; }
.axis-line.experience, .axis-range.experience { justify-self: end; margin-inline: 0 8px; }
.axis-line { grid-row: 1 / -1; width: 1px; background: color-mix(in srgb, var(--lane-color) 30%, white); }
.axis-range {
  z-index: 1;
  width: 5px;
  margin-inline-start: 6px;
  border: 0;
  border-radius: 3px;
  padding: 0;
  background: var(--lane-color);
  opacity: .55;
}
.axis-range.experience { margin-inline: 0 6px; }
.axis-range:hover, .axis-range.selected, .axis-range:focus-visible { opacity: 1; }
.axis-labels { z-index: 2; align-self: start; display: grid; justify-items: start; padding-inline-start: 18px; }
.axis-labels.experience { justify-items: end; padding-inline: 0 18px; }
.axis-date {
  border: 0;
  padding: 0;
  background: transparent;
  color: #526176;
  white-space: nowrap;
  font-size: 11px;
  line-height: 16px;
  font-variant-numeric: tabular-nums;
}
.axis-date:hover, .axis-date.selected { color: var(--lane-color); text-decoration: underline; text-underline-offset: 2px; }
.axis-date.shared { --lane-color: #526176; }
@media (max-width: 760px) {
  .author-page { padding-inline: 16px; }
  .resume-timeline { display: block; }
  .date-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
  .axis-line, .axis-range, .resume-cards:empty, .axis-labels:empty { display: none; }
  .axis-labels.experience, .axis-labels.thought { grid-row: 1; grid-column: 1; justify-items: start; padding: 0; }
  .axis-labels.thought { grid-column: 2; justify-items: end; }
  .resume-cards.experience, .resume-cards.thought { grid-row: auto; grid-column: 1 / -1; padding: 0; }
}
</style>
