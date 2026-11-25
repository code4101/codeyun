<script setup lang="ts">
import { BaseEdge, EdgeLabelRenderer, getSmoothStepPath, type EdgeProps } from '@vue-flow/core';
import { computed } from 'vue';
import { edgePolyline } from './edgePolyline';

const props = defineProps<EdgeProps>();
const edgeLabel = computed(() => String(props.label ?? '').trim());

const route = computed(() => {
  const polyline = edgePolyline(props.data);
  if (polyline) return polyline;
  const [path, x, y] = getSmoothStepPath({
    sourceX: props.sourceX, sourceY: props.sourceY, sourcePosition: props.sourcePosition,
    targetX: props.targetX, targetY: props.targetY, targetPosition: props.targetPosition,
    borderRadius: 0
  });
  return { path, x, y };
});
</script>

<template>
  <BaseEdge
    :path="route.path"
    :marker-end="props.markerEnd"
    :style="props.style"
  />
  <EdgeLabelRenderer v-if="edgeLabel">
    <div
      class="elk-edge-label"
      :style="{
        transform: `translate(-50%, -50%) translate(${route.x}px, ${route.y}px)`,
      }"
    >
      {{ edgeLabel }}
    </div>
  </EdgeLabelRenderer>
</template>

<style scoped>
.elk-edge-label {
  position: absolute;
  padding: 1px 5px;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.92);
  color: #303133;
  font-size: 11px;
  line-height: 16px;
  pointer-events: none;
  transform-origin: center;
  white-space: nowrap;
}
</style>
