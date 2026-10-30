<template>
  <el-tooltip placement="top" content="单独设置（与组头不同）；点击恢复跟组" :show-after="150">
    <span class="override-mark" role="button" tabindex="0" @click="emit('follow')" @keydown.enter="emit('follow')">单</span>
  </el-tooltip>
</template>

<script setup lang="ts">
const emit = defineEmits<{ follow: [] }>()
</script>

<style scoped>
.override-mark {
  flex: none;
  padding: 0 3px;
  border-radius: 3px;
  font-size: 11px;
  line-height: 16px;
  color: var(--el-color-warning);
  background: var(--el-color-warning-light-9);
  cursor: pointer;
}
</style>
