<script setup lang="ts">
import { zhCn } from 'element-plus/es/locale/index'
import 'dayjs/locale/zh-cn'

defineProps<{ target: HTMLDivElement | null }>()
const emit = defineEmits<{ fallback: [visible: boolean] }>()
</script>

<template>
  <el-config-provider v-if="target" :locale="zhCn">
    <!-- The outer RouterView provides route depth for the existing nested records. -->
    <router-view v-slot="{ Component: Shell }">
      <Teleport v-if="Shell" :to="target">
        <router-view v-slot="{ Component }">
          <Suspense :timeout="0" @fallback="emit('fallback', true)" @resolve="emit('fallback', false)">
            <component :is="Component" />
            <template #fallback><span hidden /></template>
          </Suspense>
        </router-view>
      </Teleport>
    </router-view>
  </el-config-provider>
</template>
