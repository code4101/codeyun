<script setup lang="ts">
/**
 * 数据项目页通用顶栏：等宽字标识 + 一排视图链接（选中加下划线），右侧插槽放导入时间、导出等。
 * SkillDep、CodingRL、FrontierBench 共用；视图是真链接（to 给出地址），cmd/ctrl 点、中键可在新标签打开。
 */
import { RouterLink, type RouteLocationRaw } from 'vue-router'

defineProps<{ logo?: string; views: readonly { key: string; name: string }[]; active: string; to: (key: string) => RouteLocationRaw }>()
</script>

<template>
  <nav class="topnav" aria-label="视图">
    <span v-if="logo" class="logo">{{ logo }}</span>
    <RouterLink v-for="v in views" :key="v.key" :to="to(v.key)" :class="{ on: active === v.key }">{{ v.name }}</RouterLink>
    <slot />
  </nav>
</template>

<style scoped>
.topnav { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; padding-bottom: 8px; border-bottom: 1px solid #e5e5e5; }
.logo { margin-right: 14px; font: 600 13px ui-monospace, 'SF Mono', 'JetBrains Mono', Menlo, Consolas, monospace; letter-spacing: .04em; }
a { padding: 6px 10px; border-bottom: 2px solid transparent; color: #737373; text-decoration: none; }
a:hover { color: #111; }
a.on { color: #111; border-bottom-color: #111; }
</style>
