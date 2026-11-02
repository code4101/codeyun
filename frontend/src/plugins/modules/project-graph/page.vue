<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { useUserStore } from '@/store/userStore'
import { computed } from 'vue'
import GraphWorkspace from './GraphWorkspace.vue'
import { sessionUserId } from './storage'
const user = useUserStore()
// Start from the session token instead of waiting a round trip for /auth/me; a different
// profile remounts the workspace, a failed login unmounts it.
const accountId = computed(() => user.user?.id ?? (user.isAuthenticated ? sessionUserId(user.token) : null))
</script>
<template>
  <GraphWorkspace v-if="accountId" :key="accountId" />
  <div v-else-if="user.isAuthenticated && !user.profileFailed">正在加载账号信息…</div>
  <div v-else-if="user.isAuthenticated">
    连不上服务器，正在自动重试。<button type="button" @click="user.fetchUserProfile()">立即重试</button>
  </div>
  <div v-else>请先<RouterLink :to="{ name: 'Login' }">登录</RouterLink>，再打开自己的绘图空间。</div>
</template>
