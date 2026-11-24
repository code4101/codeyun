<script setup lang="ts">
import zhCn from 'element-plus/es/locale/lang/zh-cn.mjs'
import 'dayjs/locale/zh-cn'

defineProps<{ active: boolean }>()
const emit = defineEmits<{ fallback: [visible: boolean] }>()
</script>

<template>
  <el-config-provider v-if="active" :locale="zhCn">
    <router-view v-slot="{ Component }">
      <Suspense @fallback="emit('fallback', true)" @resolve="emit('fallback', false)">
        <component :is="Component" />
        <template #fallback><span hidden /></template>
      </Suspense>
    </router-view>
  </el-config-provider>
</template>
