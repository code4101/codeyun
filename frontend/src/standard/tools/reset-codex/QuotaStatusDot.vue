<template>
  <el-tooltip v-if="message" :content="message" :trigger="['hover', 'focus', 'click']" placement="top" :show-after="150">
    <button type="button" class="status-dot" :class="hasData ? 'warning' : 'error'" :aria-label="message">
      <span />
    </button>
  </el-tooltip>
</template>

<script setup lang="ts">
defineProps<{ message?: string; hasData: boolean }>()
</script>

<style scoped>
.status-dot {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 20px;
  width: 20px;
  height: 20px;
  padding: 0;
  border: 0;
  border-radius: 50%;
  background: transparent;
  cursor: help;
  vertical-align: middle;
}
.status-dot span { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
.warning { color: #d99a32; }
.error { color: #dc6868; }
.status-dot:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
</style>
