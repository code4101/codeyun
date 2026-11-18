<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

const anchor = ref<HTMLElement | null>(null)
const track = ref<HTMLElement | null>(null)
const ready = ref(false)
const height = ref(0)
const viewport = ref(0)
const maximum = ref(0)
const position = ref(0)
const date = ref('')
const dragging = ref(false)
let pane: HTMLElement | null = null
let observer: ResizeObserver | undefined
let pointer: { id: number; grip: number } | undefined

const progress = computed(() => maximum.value > 0 ? position.value / maximum.value : 0)
const thumbHeight = computed(() => Math.min(height.value, Math.max(30, height.value * viewport.value / (viewport.value + maximum.value))))
const thumbTop = computed(() => progress.value * (height.value - thumbHeight.value))

function sync() {
  if (!anchor.value || !pane) return
  const top = anchor.value.getBoundingClientRect().top
  const bottom = pane.getBoundingClientRect().top + pane.clientHeight
  height.value = Math.max(0, bottom - top - 14)
  viewport.value = pane.clientHeight
  maximum.value = Math.max(0, pane.scrollHeight - viewport.value)
  position.value = Math.max(0, Math.min(maximum.value, pane.scrollTop))
  if (!dragging.value) return
  const dates = Array.from(pane.querySelectorAll<HTMLElement>('.timeline-item .axis-date'))
  const current = dates.reduce<HTMLElement | undefined>((nearest, label) => {
    const y = label.getBoundingClientRect().top
    return y <= top + 8 && (!nearest || y > nearest.getBoundingClientRect().top) ? label : nearest
  }, undefined) ?? dates[0]
  date.value = current?.textContent ?? ''
}

onMounted(() => {
  pane = anchor.value?.closest<HTMLElement>('.pane-body') ?? null
  const page = anchor.value?.closest<HTMLElement>('.author-page')
  if (!pane || !page) return
  pane.addEventListener('scroll', sync, { passive: true })
  observer = new ResizeObserver(sync)
  observer.observe(pane)
  observer.observe(page)
  ready.value = true
  sync()
})

onBeforeUnmount(() => {
  observer?.disconnect()
  pane?.removeEventListener('scroll', sync)
})

function seek(clientY: number, grip: number) {
  if (!pane || !track.value) return
  const travel = height.value - thumbHeight.value
  if (travel <= 0) return
  const relative = clientY - track.value.getBoundingClientRect().top - grip * thumbHeight.value
  pane.scrollTop = Math.max(0, Math.min(1, relative / travel)) * maximum.value
  sync()
}

function startDrag(event: PointerEvent) {
  if (!pane || !track.value || event.button !== 0 || pointer) return
  const offset = event.clientY - track.value.getBoundingClientRect().top - thumbTop.value
  const grip = offset >= 0 && offset <= thumbHeight.value ? offset / thumbHeight.value : .5
  pointer = { id: event.pointerId, grip }
  dragging.value = true
  // Preventing pointerdown also prevents native focus. Leave focus to Tab,
  // so dragging cannot inherit a keyboard focus ring.
  track.value.blur()
  track.value.setPointerCapture(event.pointerId)
  seek(event.clientY, grip)
}

function moveDrag(event: PointerEvent) {
  if (pointer?.id === event.pointerId) seek(event.clientY, pointer.grip)
}

function endDrag(event: PointerEvent) {
  if (pointer?.id !== event.pointerId) return
  pointer = undefined
  dragging.value = false
}

function scrollByKey(event: KeyboardEvent) {
  if (!pane) return
  const positions: Record<string, number> = {
    ArrowUp: position.value - 40,
    ArrowDown: position.value + 40,
    PageUp: position.value - viewport.value,
    PageDown: position.value + viewport.value,
    Home: 0,
    End: maximum.value,
  }
  const target = positions[event.key]
  if (typeof target !== 'number') return
  event.preventDefault()
  pane.scrollTop = target
  sync()
}
</script>

<template>
  <div ref="anchor" class="resume-scroll-rail" :class="{ 'resume-scroll-rail-ready': ready }">
    <div v-if="ready && maximum > 0 && height > 46" ref="track" class="rail-track"
      :class="{ dragging }" :style="{ height: `${height}px` }"
      role="scrollbar" tabindex="0" aria-label="简历阅读位置" aria-controls="resume-timeline"
      aria-orientation="vertical" :aria-valuenow="Math.round(progress * 100)" aria-valuemin="0" aria-valuemax="100"
      @pointerdown.prevent="startDrag" @pointermove="moveDrag" @pointerup="endDrag"
      @pointercancel="endDrag" @lostpointercapture="endDrag" @keydown="scrollByKey">
      <span class="rail-thumb" aria-hidden="true" :style="{ top: `${thumbTop}px`, height: `${thumbHeight}px` }"></span>
      <span v-if="dragging && date" class="rail-date" aria-hidden="true" :style="{ top: `${thumbTop}px` }">{{ date }}</span>
    </div>
  </div>
</template>

<style scoped>
.resume-scroll-rail {
  position: sticky;
  top: calc(var(--resume-heading-height) + var(--resume-heading-gap));
  z-index: 2;
  height: 0;
  display: grid;
  grid-template-columns: var(--lane-columns);
  pointer-events: none;
}
.rail-track {
  position: relative;
  grid-column: 2;
  justify-self: center;
  width: 12px;
  pointer-events: auto;
  touch-action: none;
  cursor: pointer;
}
@media (max-width: 760px) {
  .resume-scroll-rail { display: none; }
}
.rail-track::before {
  content: '';
  position: absolute;
  inset-block: 0;
  left: calc(50% - 1px);
  width: 2px;
  border-radius: 4px;
  background: #e0e7ef;
}
.rail-thumb {
  position: absolute;
  inset-inline: 3px;
  border-radius: 6px;
  background: #77879a;
  cursor: grab;
}
.rail-track:hover .rail-thumb, .rail-track:focus-visible .rail-thumb { background: #50647e; }
.rail-track.dragging, .dragging .rail-thumb { cursor: grabbing; }
.rail-track:focus-visible { outline: none; }
.rail-track:focus-visible .rail-thumb { background: #233449; }
@media (forced-colors: active) {
  .rail-track:focus-visible .rail-thumb { forced-color-adjust: none; background: Highlight; }
}
.rail-date {
  position: absolute;
  left: 50%;
  transform: translate(-50%, -110%);
  padding: 2px 6px;
  border-radius: 4px;
  background: #43556d;
  color: white;
  font-size: 11px;
  white-space: nowrap;
  pointer-events: none;
}
@media (max-width: 760px) {
  .resume-scroll-rail { display: flex; justify-content: end; margin-inline-end: -9px; }
  .rail-track { flex: 0 0 12px; margin-inline-end: 0; }
  .rail-date { left: 0; transform: translate(-105%, 0); }
}
</style>
