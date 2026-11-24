<script setup lang="ts">
import { computed } from 'vue'
import { videoDurationScale } from './videoTimeline'

const props = defineProps<{ duration: number; position?: number }>()
const scale = computed(() => videoDurationScale(props.duration, props.position))
function timeLabel(seconds: number) {
  const hours = Math.floor(seconds / 3600)
  const minutes = String(Math.floor(seconds / 60) % 60).padStart(2, '0')
  const rest = String(Math.floor(seconds) % 60).padStart(2, '0')
  return hours ? `${hours}:${minutes}:${rest}` : `${minutes}:${rest}`
}
const description = computed(() => {
  if (!scale.value) return ''
  const details = [`片长 ${timeLabel(props.duration)}`, `每格 1 小时，共 ${scale.value.hours} 格`]
  if (scale.value.bookmark !== undefined) details.push(`上次观看位置 ${timeLabel(scale.value.bookmark)}`)
  return details.join(' · ')
})
</script>

<template>
  <span v-if="scale" class="video-duration-bar" role="img" :aria-label="description" :title="description">
    <span class="duration-fill" :style="{ width: scale.fill + '%' }" />
    <span v-if="scale.hours > 1" class="duration-ticks" :style="{ backgroundSize: (100 / scale.hours) + '% 100%' }" />
    <span v-if="scale.bookmarkOffset !== undefined" class="duration-bookmark" :style="{ left: scale.bookmarkOffset + '%' }" />
  </span>
</template>

<style scoped>
.video-duration-bar {
  position: relative;
  display: block;
  width: min(144px, 100%);
  height: 5px;
  margin-top: 3px;
  border-radius: 2px;
  background: var(--reader-border, var(--el-border-color));
}
.duration-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--reader-link, var(--el-color-primary));
}
.duration-ticks {
  position: absolute;
  inset: 0 1px 0 0;
  background-image: linear-gradient(to right, transparent calc(100% - 1.5px), var(--reader-content, var(--el-bg-color)) 0);
}
.duration-bookmark {
  position: absolute;
  top: -2px;
  width: 4px;
  height: 9px;
  border-radius: 2px;
  background: var(--el-color-warning, #e6a23c);
  outline: 1px solid var(--reader-content, var(--el-bg-color));
  transform: translateX(-50%);
}
</style>
