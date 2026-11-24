import { useRouter } from 'vue-router'
import { reactPage } from '@/router/reactPage'
import { useUserStore } from '@/store/userStore'
import AuthScreen, { type AuthMode, type AuthValues } from './AuthScreen'

function accountRoute(mode: AuthMode) {
  return reactPage(AuthScreen, () => {
    const router = useRouter()
    const userStore = useUserStore()

    return {
      mode,
      navigate: (path: string) => { void router.push(path) },
      async authenticate(values: AuthValues) {
        if (userStore.loading) return '账号请求正在处理，请稍候'
        const current = router.currentRoute.value
        const { username, password, email, nickname, phone } = values
        const success = mode === 'login'
          ? await userStore.login(username, password)
          : await userStore.register(username, password, email, nickname, phone)
        if (!success) {
          return typeof userStore.error === 'string' && userStore.error
            ? userStore.error
            : mode === 'login' ? '登录失败' : '注册失败'
        }
        if (router.currentRoute.value === current) {
          const redirect = mode === 'login' ? current.query.redirect : undefined
          void router.push(typeof redirect === 'string' && /^\/(?![\\/])/.test(redirect) ? redirect : '/')
        }
        return null
      },
    }
  })
}

export const loginRoute = accountRoute('login')
export const registerRoute = accountRoute('register')
