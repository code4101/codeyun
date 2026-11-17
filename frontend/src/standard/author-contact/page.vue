<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import api from '@/api'
import { useUserStore } from '@/store/userStore'
import ResumeColumn from './ResumeColumn.vue'
import type { ResumeEntry } from './resume'
interface ResumeContent {
  name: string; summary: string; motto: string; notes_url: string; portrait: string
  experiences: ResumeEntry[]; thoughts: ResumeEntry[]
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
const experiences = computed(() => resumeData.value?.experiences ?? [])
const thoughts = computed(() => resumeData.value?.thoughts ?? [])
type Lane = 'experience' | 'thought'
const view = ref<'both' | Lane>('both')
const experienceColumn = ref<InstanceType<typeof ResumeColumn>>()
const thoughtColumn = ref<InstanceType<typeof ResumeColumn>>()
const lanes = computed(() => [
  { key: 'experience' as const, label: '历练', entries: experiences.value },
  { key: 'thought' as const, label: '想法', entries: thoughts.value },
])
function switchLane(lane: Lane) { view.value = view.value === lane ? 'both' : lane }
function select(lane: Lane, id: string) {
  (lane === 'experience' ? experienceColumn.value : thoughtColumn.value)?.jumpTo(id)
}
// 共用年份刻度，各自独立的节点；不按数组序号强行配对。
const position = (time: number) => `${((2021 - time) / 7) * 100}%`
</script>
<template>
  <main v-if="userStore.isAdmin && resumeData" class="author-page">
    <div class="resume-sheet">
      <header class="profile">
        <img class="portrait" :src="resumeData.portrait" :alt="`${resumeData.name}的证件照`" width="70" height="98">
        <div class="profile-copy">
          <p class="eyebrow">CODE4101 / 自我介绍</p>
          <h1>{{ resumeData.name }} <span>{{ resumeData.motto }}</span></h1>
          <p class="profile-summary">{{ resumeData.summary }}</p>
        </div>
        <div class="contact">
          <span>欢迎交流</span><p>微信 <strong>18850340559</strong></p>
          <a :href="resumeData.notes_url" target="_blank" rel="noopener noreferrer">技术笔记 ↗</a>
        </div>
      </header>
      <div class="reading-bar">
        <p>一份履历，两条线索。<span>做了什么，也在思考什么。</span></p>
        <button type="button" class="all-button" :aria-pressed="view === 'both'" @click="view = 'both'">一起看</button>
      </div>
      <div class="resume-layout" :class="`view-${view}`">
        <div class="content-columns">
          <section v-show="view !== 'thought'" class="content-column experience">
            <header class="column-heading"><button type="button" :aria-pressed="view === 'experience'" :aria-label="view === 'experience' ? '恢复展示历练和想法' : '只看历练'" @click="switchLane('experience')">历练</button><span>做过的事，走过的路</span></header>
            <div class="column-body"><ResumeColumn ref="experienceColumn" :entries="experiences" label="历练" :active-id="active.experience" @select="active.experience = $event" /></div>
          </section>
          <section v-show="view !== 'experience'" class="content-column thought">
            <header class="column-heading"><button type="button" :aria-pressed="view === 'thought'" :aria-label="view === 'thought' ? '恢复展示历练和想法' : '只看想法'" @click="switchLane('thought')">想法</button><span>在经历中，慢慢想明白</span></header>
            <div class="column-body"><ResumeColumn ref="thoughtColumn" :entries="thoughts" label="想法" :active-id="active.thought" @select="active.thought = $event" /></div>
          </section>
        </div>
        <aside class="time-navigation" aria-label="履历时间导航">
          <div class="timeline-headings">
            <span class="time-label">时间</span>
            <button v-for="lane in lanes" :key="lane.key" type="button" :class="lane.key" :aria-pressed="view === lane.key" @click="switchLane(lane.key)">{{ lane.label }}</button>
          </div>
          <div class="timeline-chart">
            <div class="year-axis" aria-hidden="true"><span v-for="year in [2021, 2020, 2019, 2018, 2017, 2016, 2015, 2014]" :key="year" :style="{ top: position(year) }">{{ year }}</span></div>
            <nav v-for="lane in lanes" :key="lane.key" class="timeline" :class="[lane.key, { muted: view !== 'both' && view !== lane.key }]" :aria-label="`${lane.label}时间轴`">
              <button v-for="entry in lane.entries" :key="entry.id" class="time-node" :class="{ selected: active[lane.key] === entry.id }" type="button"
                :style="{ top: position(entry.time) }" :title="`${entry.date} · ${entry.title}`" :aria-label="`${lane.label}：${entry.date}，${entry.title}`"
                :aria-current="active[lane.key] === entry.id ? 'step' : undefined" :disabled="view !== 'both' && view !== lane.key" @click="select(lane.key, entry.id)">
                <span class="node-dot" aria-hidden="true"></span><span>{{ entry.tick }}</span>
              </button>
            </nav>
          </div>
          <p class="timeline-hint">点击节点定位内容<br>两栏可分别滚动阅读</p>
        </aside>
      </div>
      <footer class="resume-footer"><span>{{ resumeData.name }} / code4101</span><span>根据旧版简历整理 · 想法为回顾提炼</span></footer>
    </div>
  </main>
  <main v-else class="public-contact">
    <h1>自我介绍</h1>
    <p v-if="userStore.isAdmin && loading" class="private-status" role="status">正在加载完整履历…</p>
    <p v-if="userStore.isAdmin && error" class="private-status" role="alert">完整履历加载失败。<button type="button" @click="retry++">重试</button></p>
  </main>
</template>
<style scoped>
.public-contact { min-height: 100%; box-sizing: border-box; padding: 40px; background: #f6f8fb; color: #334155; }
.public-contact h1 { margin: 0 0 24px; color: #111827; font-size: 32px; line-height: 1.25; letter-spacing: normal; font-weight: 700; }
.public-contact p { font-size: 16px; line-height: 1.85; margin: 0; }
.public-contact strong { color: #111827; font-weight: 700; }
.public-contact .private-status { margin-top: 20px; font-size: 13px; color: #6b7889; }
@media (max-width: 640px) { .public-contact { padding: 24px; }.public-contact h1 { font-size: 28px; }.public-contact p { font-size: 15px; } }

.author-page { --experience-color: #356d98; --thought-color: #96713c; height: 100%; min-height: 600px; box-sizing: border-box; padding: 34px clamp(20px, 3vw, 56px) 22px; background: #f8fafc; color: #233449; overflow: auto; }
.resume-sheet { max-width: 1380px; height: 100%; min-height: 540px; margin: 0 auto; display: flex; flex-direction: column; }
.profile { display: flex; align-items: center; gap: 24px; padding: 0 0 28px; border-bottom: 1px solid #dce2e9; }
.portrait { object-fit: cover; flex: 0 0 auto; border: 4px solid #fff; box-shadow: 0 2px 8px #2334490d; }
.profile-copy { min-width: 0; }
.eyebrow { font-size: 10px; letter-spacing: .14em; color: #708095; margin: 0 0 12px; }
h1 { margin: 0; font-size: 32px; letter-spacing: .06em; font-weight: 600; line-height: 1.4; }
h1 span { font-size: 13px; font-weight: 400; letter-spacing: .02em; color: #68788c; display: inline-block; margin-left: 22px; }
.profile-summary { font-size: 13px; line-height: 1.9; color: #65758a; margin: 10px 0 0; }
.contact { margin-left: auto; white-space: nowrap; padding-left: 24px; border-left: 1px solid #dce2e9; font-size: 12px; }
.contact > span { color: #7b889a; font-size: 11px; }.contact p { margin: 8px 0; color: #596a80; }
.contact strong { color: #32465e; font-size: 13px; font-weight: 500; }.contact a { color: #356d98; text-decoration: none; font-size: 11px; }.contact a:hover { text-decoration: underline; }
.reading-bar { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 20px 0 24px; }
.reading-bar p { font-size: 13px; margin: 0; }.reading-bar p span { color: #8390a1; margin-left: 10px; }
button { font: inherit; cursor: pointer; }button:focus-visible, a:focus-visible { outline: 2px solid #356d98; outline-offset: 4px; }
.all-button { border: 1px solid #d2dae4; border-radius: 20px; padding: 6px 16px; background: transparent; color: #63748b; font-size: 12px; }
.all-button[aria-pressed='true'] { background: #eaf0f6; border-color: #d2dfea; color: #356d98; }
.resume-layout { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(0, 1fr) 256px; gap: 40px; }
.content-columns { min-height: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 38px; }
.experience { --lane-color: var(--experience-color); }.thought { --lane-color: var(--thought-color); }
.content-column { min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.column-heading { display: flex; align-items: baseline; gap: 14px; padding: 0 0 18px; border-bottom: 2px solid var(--lane-color); margin-bottom: 20px; }
.column-heading button { padding: 0; border: 0; color: var(--lane-color); background: transparent; font-size: 20px; font-weight: 600; white-space: nowrap; }
.column-heading button:hover { opacity: .7; }.column-heading span { font-size: 11px; color: #8490a0; line-height: 1.7; }
.column-body { flex: 1; min-height: 0; }
.time-navigation { display: flex; flex-direction: column; border-left: 1px solid #e1e6ed; padding-left: 24px; min-height: 0; }
.timeline-headings { display: grid; grid-template-columns: 44px 1fr 1fr; align-items: center; padding: 7px 0 18px; }
.time-label { color: #8c98a8; font-size: 10px; }
.timeline-headings button { font-size: 13px; color: var(--lane-color); background: transparent; border: 0; padding: 0; text-align: left; width: max-content; border-bottom: 1px solid transparent; }
.timeline-headings button[aria-pressed='true'] { border-bottom-color: currentColor; }
.timeline-chart { position: relative; flex: 1; min-height: 290px; margin: 18px 0 20px; display: grid; grid-template-columns: 44px 1fr 1fr; }
.year-axis { position: relative; }.year-axis span { position: absolute; transform: translateY(-50%); color: #9aa4b2; font-size: 10px; font-family: ui-monospace, monospace; }
.timeline { position: relative; transition: opacity .2s; }.timeline::before { content: ''; position: absolute; top: 0; bottom: 0; left: 7px; width: 1px; background: color-mix(in srgb, var(--lane-color) 30%, white); }
.timeline.muted { opacity: .25; }
.time-node { position: absolute; display: flex; align-items: center; gap: 5px; transform: translateY(-50%); padding: 7px 0; border: 0; width: 100%; background: transparent; color: #8190a0; font-size: 10px; text-align: left; white-space: nowrap; }
.node-dot { z-index: 1; box-sizing: border-box; flex: 0 0 15px; height: 15px; border: 4px solid #f8fafc; border-radius: 50%; background: var(--lane-color); }
.time-node.selected { color: var(--lane-color); font-weight: 600; }.time-node.selected .node-dot { box-shadow: 0 0 0 1px var(--lane-color); }
.time-node:hover:not(:disabled) { color: var(--lane-color); }.time-node:disabled { cursor: default; }
.timeline-hint { font-size: 10px; line-height: 1.9; color: #8a97a8; padding-left: 44px; margin: 10px 0 0; }
.resume-footer { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; font-size: 10px; color: #8b97a7; border-top: 1px solid #dce2e9; padding: 14px 0 0; margin-top: 22px; }
.view-experience .content-columns, .view-thought .content-columns { grid-template-columns: minmax(0, 1fr); }
.view-experience .column-body, .view-thought .column-body { max-width: 760px; }
@media (max-width: 1200px) {
  h1 span { display: block; margin: 6px 0 0; }.resume-layout { grid-template-columns: minmax(0, 1fr) 220px; gap: 22px; }.content-columns { gap: 24px; }.time-navigation { padding-left: 14px; }
  .column-heading { display: block; }.column-heading span { display: block; margin-top: 6px; }
}
@media (max-width: 760px) {
  .author-page { padding: 20px 16px; min-height: 740px; }.profile { flex-wrap: wrap; gap: 16px; padding-bottom: 18px; }.portrait { width: 50px; height: 70px; }.profile-copy { flex: 1; }h1 { font-size: 25px; }
  .eyebrow { margin-bottom: 5px; }.profile-summary { display: none; }.contact { width: 100%; border: 0; padding: 0; margin: 0; display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }.contact p { margin: 0; }
  .reading-bar { padding: 16px 0 20px; }.reading-bar p { font-size: 12px; }.reading-bar p span { display: none; }
  .resume-layout { display: flex; flex-direction: column; gap: 18px; }
  .content-columns { flex: 1; grid-template-columns: minmax(0, 1fr); grid-auto-rows: minmax(0, 1fr); gap: 16px; overflow: hidden; }
  .column-heading { display: flex; padding-bottom: 8px; margin-bottom: 10px; gap: 10px; }.column-heading button { font-size: 17px; }.column-heading span { margin-top: 0; }
  .time-navigation { order: -1; flex: 0 0 auto; border-left: 0; padding: 0 0 8px; border-bottom: 1px solid #dce2e9; }
  .timeline-headings { display: flex; gap: 24px; padding: 0 0 4px; }.timeline-headings button { font-size: 12px; }
  .time-label { display: none; }.year-axis { display: none; }
  .timeline-chart { display: flex; flex-direction: column; flex: none; min-height: 0; margin: 0; gap: 2px; }
  .timeline { display: flex; overflow-x: auto; gap: 14px; scrollbar-width: thin; }.timeline::before { display: none; }
  .time-node { position: static; transform: none; width: max-content; flex: 0 0 auto; font-size: 10px; gap: 3px; padding: 7px 1px; }
  .node-dot { flex-basis: 9px; height: 9px; border-width: 2px; }
  .timeline-hint { display: none; }.resume-footer { font-size: 9px; margin-top: 16px; }
}
</style>
