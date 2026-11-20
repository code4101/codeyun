<script setup lang="ts">
/** 文档库三栏：左侧文档列表（slot list），中间正文，右侧目录大纲（slot outline，没有时正文占满）。
 * 窄屏时列表移到上方、大纲隐藏。资料文档页、SkillDep 思考笔记共用。 */
defineProps<{ hasOutline: boolean }>()
</script>

<template>
  <div class="doc-library" :class="{ 'no-outline': !hasOutline }">
    <div class="list"><slot name="list" /></div>
    <div class="main"><slot /></div>
    <aside v-if="hasOutline" class="aside"><slot name="outline" /></aside>
  </div>
</template>

<style scoped>
.doc-library { display: grid; grid-template-columns: 220px minmax(0, 1fr) 240px; gap: 16px; margin-top: 14px; align-items: start; }
.doc-library.no-outline { grid-template-columns: 220px minmax(0, 1fr); }
.list, .aside { position: sticky; top: 12px; }
.main { min-width: 0; }
@media (max-width: 1200px) {
  .doc-library { grid-template-columns: minmax(0, 1fr) 220px; }
  .doc-library.no-outline { grid-template-columns: minmax(0, 1fr); }
  .list { grid-column: 1 / -1; position: static; }
}
@media (max-width: 760px) {
  .doc-library, .doc-library.no-outline { grid-template-columns: 1fr; }
  .aside { display: none; }
}
</style>
