<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import api from '@/api'
import { useUserStore } from '@/store/userStore'
import ResumeCard from './ResumeCard.vue'
import ResumeScrollRail from './ResumeScrollRail.vue'
import { buildResumeTimeline, type ResumeEntry, type ResumeLane, type ResumeOrder } from './resume'
interface ResumeContent {
  experiences: ResumeEntry[]
  thoughts: ResumeEntry[]
}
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
    const { experiences, thoughts } = response.data
    // The public frontend and local API can update independently during deployment.
    for (const row of [...experiences, ...thoughts]) row.endDate ??= row.startDate
    resumeData.value = { experiences, thoughts }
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
// One shared calendar track per endpoint. The row can grow with Markdown content.
const rowTracks = computed(() => timeline.value.gaps
  .map(gap => `minmax(18px, auto) ${gap}px`).join(' '))
const dateTrack = (row: number) => 2 * row + 1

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

async function updateEntry(lane: Lane, entry: ResumeEntry) {
  if (!resumeData.value) return
  const entries = lane === 'experience' ? resumeData.value.experiences : resumeData.value.thoughts
  const index = entries.findIndex(item => item.id === entry.id)
  if (index < 0) return
  const previous = entries[index]
  const moved = previous?.startDate !== entry.startDate || previous?.endDate !== entry.endDate
  entries[index] = entry
  if (moved) {
    await nextTick()
    document.getElementById(cardId(lane, entry.id))?.scrollIntoView({ block: 'nearest' })
  }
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
          <section v-for="item in timeline.items" :key="`${item.lane}:${item.entry.id}`"
            class="timeline-item" :class="[item.lane, { 'has-range': item.lastDate, 'overlaps': item.slots > 1 }]"
            :style="{
              gridRow: `${dateTrack(item.top)} / ${dateTrack(item.bottom) + 1}`,
              '--slot': item.slot, '--slots': item.slots, '--range-space': `${item.rangeSpace}px`,
            }">
            <time class="axis-date">{{ item.firstDate }}</time>
            <ResumeCard :id="cardId(item.lane, item.entry.id)" :entry="item.entry" :lane="item.lane"
              @saved="updateEntry(item.lane, $event)" />
            <time v-if="item.lastDate" class="axis-date">{{ item.lastDate }}</time>
          </section>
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
@media (min-width: 761px) {
  :global(.pane-body:has(.resume-scroll-rail-ready)) { scrollbar-width: none; }
  :global(.pane-body:has(.resume-scroll-rail-ready)::-webkit-scrollbar) { display: none; }
}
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
  --resume-line-height: 26px;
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
.resume-layout { --lane-columns: minmax(0, 1fr) 24px minmax(0, 1fr); }
.resume-layout.view-experience { --lane-columns: minmax(0, 1fr) 24px 0px; }
.resume-layout.view-thought { --lane-columns: 0px 24px minmax(0, 1fr); }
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
.timeline-item {
  --slot-width: calc(100% / var(--slots));
  display: grid;
  grid-template-rows: auto auto;
  align-self: start;
  min-width: 0;
  width: calc(var(--slot-width) - 6px);
  box-sizing: border-box;
}
.timeline-item.has-range { align-self: stretch; grid-template-rows: auto 1fr auto; }
.timeline-item.has-range > :deep(.entry) { align-self: center; min-width: 0; }
.timeline-item.has-range.overlaps { position: relative; }
.timeline-item.has-range.overlaps::before {
  content: '';
  position: absolute;
  inset-block: 8px;
  width: 1px;
  background: color-mix(in srgb, var(--lane-color) 48%, var(--resume-background));
  pointer-events: none;
}
.timeline-item.experience::before { inset-inline-end: 0; }
.timeline-item.thought::before { inset-inline-start: 0; }
.timeline-item.experience {
  grid-column: 1;
  justify-self: end;
  margin-inline-end: calc(var(--slot) * var(--slot-width) + 6px);
  text-align: end;
}
.timeline-item.thought {
  grid-column: 3;
  justify-self: start;
  margin-inline-start: calc(var(--slot) * var(--slot-width) + 6px);
  text-align: start;
}
.timeline-item.experience.has-range.overlaps { padding-inline-end: 9px; }
.timeline-item.thought.has-range.overlaps { padding-inline-start: 9px; }
.axis-date {
  display: block;
  color: var(--lane-color);
  font-size: 12px;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 760px) {
  .author-page { padding-inline: 16px; }
  .resume-timeline { display: grid; grid-template-columns: minmax(0, 1fr); grid-template-rows: none; gap: 12px; }
  .timeline-item.experience, .timeline-item.thought {
    grid-column: 1; grid-row: auto !important; width: 100%; margin: 0;
  }
  .timeline-item.has-range { min-height: calc(36px + var(--resume-line-height) + var(--range-space)); }
  .timeline-item.has-range.overlaps::before { content: none; }
  .timeline-item.experience.has-range.overlaps, .timeline-item.thought.has-range.overlaps { padding-inline: 0; }
}
</style>
