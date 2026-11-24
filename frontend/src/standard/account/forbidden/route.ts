import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { reactPage } from '@/router/reactPage'
import { useUserStore } from '@/store/userStore'
import ForbiddenScreen from './ForbiddenScreen'

export default reactPage(ForbiddenScreen, () => {
  const router = useRouter()
  const userStore = useUserStore()
  const goBack = () => router.back()
  const goToAccountEntry = () => { void router.push({ name: userStore.isAuthenticated ? 'Home' : 'Login' }) }
  return computed(() => ({ isAuthenticated: userStore.isAuthenticated, goBack, goToAccountEntry }))
})
