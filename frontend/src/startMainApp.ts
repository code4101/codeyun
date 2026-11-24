import { createApp } from 'vue'
import { watch } from 'vue'
import { createPinia } from 'pinia'
import { contextMenuDirective } from './directives/contextMenu'
import './directives/contextMenu.css'
import './style.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import App from './App.vue'
import router from './router'
import { configureSessionRefresh } from '@/api'
import { useUserStore } from '@/store/userStore'
import { markBootPerf } from '@/utils/bootPerf'
import { resetNoteTypePaletteState } from '@/features/notes/noteTypePaletteState'

markBootPerf('main.module')
const app = createApp(App)
app.directive('context-menu', contextMenuDirective)
const pinia = createPinia()

markBootPerf('main.before-use')
app.use(pinia)
const userStore = useUserStore(pinia)
configureSessionRefresh(async () => await userStore.refreshAccessToken() ? userStore.token : null)
app.use(router)
markBootPerf('main.after-use')

// Restore the existing account session before mounting the main app.
userStore.initialize()
markBootPerf('main.user-store-initialized')

watch(
  () => userStore.token,
  token => {
    if (!token) resetNoteTypePaletteState()
  },
  { immediate: true }
)

// Keep the HTML shell until the first navigation is complete. Mounting earlier
// briefly renders an empty router-view and replaces it with a second loading screen.
const mount = () => {
  markBootPerf('main.before-mount')
  app.mount('#app')
  markBootPerf('main.after-mount')
}
void router.isReady().then(mount, mount) // Mount the recovery UI on navigation errors too.
