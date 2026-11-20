<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import * as AsciinemaPlayer from 'asciinema-player'
import 'asciinema-player/dist/bundle/asciinema-player.css'

/**
 * asciinema 终端录屏播放器（Harbor 的 agent/recording.cast）。
 * markers 是原始录屏里的秒数（每个 agent 步骤一个），插进录屏数据做成进度条上的标记；
 * 模型思考时终端不动，用 idleTimeLimit 把空等压到 IDLE 秒，所以对外换算出压缩后的时间：
 * 播放中按压缩后的时间报告当前在第几个标记（step），seekMarker(i) 跳到第 i 个标记。
 */
const props = defineProps<{ cast: string; markers: { time: number; label: string }[] }>()
const emit = defineEmits<{ marker: [index: number] }>()
const IDLE = 2

const el = ref<HTMLElement>()
let player: AsciinemaPlayer.Player | null = null
let timer = 0
let markerTimes: number[] = []

function prepare(cast: string) {
  const [header, ...lines] = cast.split('\n')
  const events: [number, string, unknown][] = []
  for (const line of lines) {
    if (!line.trim()) continue
    try { events.push(JSON.parse(line)) } catch { /* 录屏被截断的最后一行 */ }
  }
  const markerEvents = props.markers.map(m => [Math.max(0, m.time), 'm', m.label] as [number, string, unknown])
  const all = [...events, ...markerEvents].sort((a, b) => a[0] - b[0])
  // 和播放器一样压缩空等，算出每个标记在压缩后时间轴上的位置
  let prev = 0
  let t = 0
  markerTimes = []
  for (const e of all) {
    t += Math.min(e[0] - prev, IDLE)
    prev = e[0]
    if (e[1] === 'm') markerTimes.push(t)
  }
  return [header, ...all.map(e => JSON.stringify(e))].join('\n')
}

onMounted(() => {
  player = AsciinemaPlayer.create({ data: prepare(props.cast) }, el.value!, {
    idleTimeLimit: IDLE, fit: 'width', terminalFontFamily: "ui-monospace, 'SF Mono', Menlo, 'Noto Sans Mono CJK SC', monospace",
    preload: true,
  })
  let last = -1
  timer = window.setInterval(() => {
    if (!player) return
    const now = player.getCurrentTime()
    let i = -1
    while (i + 1 < markerTimes.length && markerTimes[i + 1]! <= now + 0.05) i++
    if (i !== last) { last = i; emit('marker', i) }
  }, 300)
})
onBeforeUnmount(() => { window.clearInterval(timer); player?.dispose() })

async function seekMarker(index: number) {
  if (!player || markerTimes[index] == null) return
  await player.seek(markerTimes[index])
}
defineExpose({ seekMarker })
</script>

<template>
  <div ref="el" class="cast-player" />
</template>

<style scoped>
.cast-player { width: 100%; }
</style>
