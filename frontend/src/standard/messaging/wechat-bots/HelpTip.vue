<template>
  <el-tooltip placement="top" :content="content" :show-after="150">
    <span class="help-tip">?</span>
  </el-tooltip>
</template>

<script setup lang="ts">
defineProps<{ content: string }>()
</script>

<style scoped>
.help-tip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  margin-left: 4px;
  border-radius: 50%;
  font-size: 10px;
  line-height: 1;
  color: var(--el-text-color-secondary);
  border: 1px solid var(--el-border-color);
  cursor: help;
  vertical-align: middle;
}
</style>
