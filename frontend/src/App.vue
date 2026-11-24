<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'dayjs/locale/zh-cn'
import { useFeatureAccessStore } from '@/store/featureAccessStore'
import { useUserStore } from '@/store/userStore'
import { routeAccessStatus } from '@/router/routeAccess'
import { reloadCurrentPage, routeLoadError } from '@/router/routeLoadRecovery'
import AppLoadingElapsed from '@/components/AppLoadingElapsed.vue'

const route = useRoute()
const featureAccessStore = useFeatureAccessStore()
const userStore = useUserStore()
const routeReady = computed(() => route.matched.length > 0)
const pageAccess = computed(() => routeReady.value ? routeAccessStatus(route, userStore, featureAccessStore) : null)
const Forbidden = defineAsyncComponent({
  loader: () => import('@/standard/account/forbidden/route').then(module => module.default),
  onError(_error, _retry, fail) {
    if (pageAccess.value === 'denied') routeLoadError.value = '访问提示加载失败，请重新加载。'
    fail()
  },
})
async function retryAccess() {
  try { await featureAccessStore.ensureVerified() }
  catch { /* The access store exposes the failure state. */ }
}
// 首次加载与 HTML 壳共用导航起点；后续页面加载从当前路由切换起算。
const loadingStartedAt = ref(0)
watch(() => route.fullPath, () => { loadingStartedAt.value = performance.now() }, { flush: 'sync' })

const loadingPhaseText = computed(() => {
  if (!routeReady.value) {
    return '正在准备页面。'
  }
  if (pageAccess.value === 'unverified') return '正在确认页面访问权限。'
  return '正在准备页面组件。'
})

const loadingDetailText = computed(() => {
  if (featureAccessStore.error) {
    return featureAccessStore.isVerificationPending ? '正在重试权限检查。' : featureAccessStore.error
  }
  if (routeReady.value) {
    return `路由已匹配：${route.fullPath}`
  }
  return '首次打开时正在确认访问权限并加载页面。'
})

onMounted(() => {
  watch(() => userStore.token, (_token, previous, onCleanup) => {
    onCleanup(featureAccessStore.startContextUpdates())
    if (pageAccess.value === 'unverified' && (previous !== undefined || !featureAccessStore.error)) void retryAccess()
  }, { immediate: true })
  window.dispatchEvent(new Event('codeyun:app-mounted'))
})
</script>

<template>
  <el-config-provider :locale="zhCn">
    <div v-if="routeLoadError" class="app-route-loading app-route-loading--error" role="alert">
      <div>
        <p class="app-route-loading__title">页面没有加载成功</p>
        <p class="app-route-loading__text">{{ routeLoadError }}</p>
        <button class="app-route-loading__retry" type="button" @click="reloadCurrentPage">重新加载</button>
      </div>
    </div>
    <div v-else-if="pageAccess === 'denied'" data-page-access="denied">
      <suspense>
        <Forbidden />
        <template #fallback>
          <div class="app-route-loading" role="status">正在加载访问提示…</div>
        </template>
      </suspense>
    </div>
    <div v-else-if="pageAccess === 'unverified' && featureAccessStore.error && !featureAccessStore.isVerificationPending"
      class="app-route-loading app-route-loading--error" role="alert">
      <div>
        <p class="app-route-loading__title">暂时无法确认页面访问权限</p>
        <p class="app-route-loading__text">请检查网络连接后重试。</p>
        <button class="app-route-loading__retry" type="button" @click="retryAccess">重试</button>
      </div>
    </div>
    <router-view v-else-if="pageAccess === 'allowed'" v-slot="{ Component }">
      <suspense>
        <component :is="Component" />
        <template #fallback>
          <div class="app-route-loading" role="status" aria-live="polite">
            <div class="app-route-loading__mark" aria-hidden="true"></div>
            <div>
              <p class="app-route-loading__title">CodeYun 正在连接</p>
              <div class="app-route-loading__phase">
                <p class="app-route-loading__text">正在加载页面资源。</p>
                <AppLoadingElapsed :started-at="loadingStartedAt" />
              </div>
              <div class="app-route-loading__progress" aria-hidden="true"></div>
              <p class="app-route-loading__meta">{{ loadingDetailText }}</p>
            </div>
          </div>
        </template>
      </suspense>
    </router-view>
    <div v-else class="app-route-loading" role="status" aria-live="polite">
      <div class="app-route-loading__mark" aria-hidden="true"></div>
      <div>
        <p class="app-route-loading__title">CodeYun 正在连接</p>
        <div class="app-route-loading__phase">
          <p class="app-route-loading__text">{{ loadingPhaseText }}</p>
          <AppLoadingElapsed :started-at="loadingStartedAt" />
        </div>
        <div class="app-route-loading__progress" aria-hidden="true"></div>
        <p class="app-route-loading__meta">{{ loadingDetailText }}</p>
      </div>
    </div>
  </el-config-provider>
</template>

<style>
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
}

.app-route-loading {
  min-height: 100vh;
  min-height: 100dvh;
  display: grid;
  grid-template-columns: auto minmax(0, max-content);
  justify-content: center;
  align-content: center;
  gap: 12px;
  padding: 24px;
  box-sizing: border-box;
  color: #4b5563;
  background: #ffffff;
}

.app-route-loading__mark {
  width: 28px;
  height: 28px;
  border: 2px solid #d7dee8;
  border-top-color: #409eff;
  border-radius: 999px;
  animation: app-route-loading-spin 0.9s linear infinite;
}

.app-route-loading__title {
  margin: 0;
  color: #1f2937;
  font-size: 16px;
  font-weight: 650;
  line-height: 1.35;
}

.app-route-loading__text {
  margin: 3px 0 0;
  font-size: 13px;
  line-height: 1.45;
}

.app-route-loading__phase {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 10px;
  margin-top: 3px;
  font-size: 13px;
  line-height: 1.45;
}

.app-route-loading__phase > p { margin: 0; }

.app-route-loading__progress {
  width: min(260px, 66vw);
  height: 3px;
  margin-top: 12px;
  overflow: hidden;
  border-radius: 999px;
  background: #e5eaf2;
}

.app-route-loading__progress::before {
  content: "";
  display: block;
  width: 44%;
  height: 100%;
  border-radius: inherit;
  background: #409eff;
  animation: app-route-loading-progress 1.3s ease-in-out infinite;
}

.app-route-loading__meta {
  margin: 8px 0 0;
  color: #6b7280;
  font-size: 12px;
  line-height: 1.45;
}

.app-route-loading--error {
  grid-template-columns: minmax(0, 420px);
}

.app-route-loading__retry {
  margin-top: 16px;
  padding: 7px 14px;
  border: 1px solid #409eff;
  border-radius: 6px;
  color: #ffffff;
  background: #409eff;
  cursor: pointer;
}

@keyframes app-route-loading-spin {
  to {
    transform: rotate(360deg);
  }
}

@keyframes app-route-loading-progress {
  0% {
    transform: translateX(-110%);
  }

  100% {
    transform: translateX(230%);
  }
}
</style>
