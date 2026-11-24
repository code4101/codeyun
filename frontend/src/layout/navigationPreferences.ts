import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { useUserStore } from '@/store/userStore'
import type { AppDirectoryNode } from '@/features/access/directoryTree'

const endpoint = '/api/auth/me/navigation-preferences'
export const accountMenuPath = '/system/my-account'

export function filterPersonalNavigation(nodes: AppDirectoryNode[], hidden: Record<string, string>): AppDirectoryNode[] {
  return nodes.flatMap(node => {
    if (Object.hasOwn(hidden, `node:${node.key}`)) return []
    const menuItems = node.menuItems.filter(item =>
      item.path === accountMenuPath || !Object.hasOwn(hidden, `path:${item.path}`))
    const children = filterPersonalNavigation(node.children, hidden)
    return menuItems.length || children.length ? [{ ...node, menuItems, children }] : []
  })
}

export const useNavigationPreferences = defineStore('navigationPreferences', () => {
  const userStore = useUserStore()
  const hidden = ref<Record<string, string>>({})
  const busy = ref(false)
  const loaded = ref(false)
  const error = ref('')
  const owner = computed(() => userStore.isAuthenticated ? userStore.user?.id : undefined)
  let active: AbortController | undefined

  async function request(change?: { key: string; title: string; hidden: boolean }) {
    const token = userStore.token
    if (!token || owner.value == null || busy.value) return
    const current = new AbortController()
    const timeout = setTimeout(() => current.abort(), 15_000)
    active = current
    busy.value = true
    error.value = ''
    try {
      // A preference write must never retry with a different account's token.
      const response = await fetch(endpoint, {
        method: change ? 'PATCH' : 'GET',
        headers: { Authorization: `Bearer ${token}`, ...(change ? { 'Content-Type': 'application/json' } : {}) },
        body: change ? JSON.stringify(change) : undefined,
        signal: current.signal,
      })
      if (!response.ok) throw new Error(String(response.status))
      const items = await response.json() as Record<string, string>
      if (active === current) {
        hidden.value = items
        loaded.value = true
      }
    } catch {
      if (active === current) error.value = change ? '菜单配置未保存，请重试。' : '菜单配置加载失败。'
    } finally {
      clearTimeout(timeout)
      if (active === current) {
        active = undefined
        busy.value = false
      }
    }
  }

  watch(owner, () => {
    active?.abort()
    active = undefined
    hidden.value = {}
    loaded.value = false
    busy.value = false
    error.value = ''
    void request()
  }, { immediate: true, flush: 'sync' })

  return { hidden, busy, loaded, error, request }
})
