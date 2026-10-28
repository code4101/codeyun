<script setup lang="ts">
import { RouterLink } from 'vue-router'
import { useUserStore } from '@/store/userStore'
import GraphWorkspace from './GraphWorkspace.vue'
const user = useUserStore()
</script>
<template>
  <GraphWorkspace v-if="user.user" :key="user.user.id" />
  <div v-else-if="user.isAuthenticated && !user.profileFailed">正在加载账号信息…</div>
  <div v-else-if="user.isAuthenticated">
    连不上服务器，正在自动重试。<button type="button" @click="user.fetchUserProfile()">立即重试</button>
  </div>
  <div v-else>请先<RouterLink :to="{ name: 'Login' }">登录</RouterLink>，再打开自己的绘图空间。</div>
</template>
