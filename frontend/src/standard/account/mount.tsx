import React from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'

import { authFailureMessage, persistSessionTokens, requestLogin, requestRegistration } from '@/api/authSession'
import AuthScreen, { type AuthMode, type AuthValues } from './AuthScreen'
import { authRedirectPath } from './authRedirect'

export function mountAccount(mode: AuthMode) {
  if (localStorage.getItem('token')) {
    window.location.replace('/')
    return
  }

  const container = document.getElementById('app')
  if (!container) throw new Error('找不到账号页面容器')
  const loginRedirect = new URLSearchParams(location.search).getAll('redirect')

  async function authenticate(values: AuthValues) {
    const { username, password } = values
    if (mode === 'register') {
      try {
        await requestRegistration(values)
      } catch (error) {
        return authFailureMessage(error, '注册失败')
      }
    }

    try {
      const { access_token, refresh_token } = await requestLogin(username, password)
      persistSessionTokens(access_token, refresh_token)
    } catch (error) {
      return authFailureMessage(error, '登录失败')
    }

    const redirect = mode === 'login' && loginRedirect.length === 1 ? loginRedirect[0] : undefined
    location.replace(authRedirectPath(redirect, location.origin))
    return null
  }

  document.body.classList.add('account-auth-standalone')
  const root = createRoot(container)
  flushSync(() => root.render(<AuthScreen mode={mode} authenticate={authenticate} navigate={path => location.assign(path)} />))
  window.dispatchEvent(new Event('codeyun:app-mounted'))
}
