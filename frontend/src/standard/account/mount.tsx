import React from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'

import {
  authFailureMessage, PANEL_AUTH_MESSAGE, PANEL_LOGIN_PARAM,
  persistSessionTokens, requestLogin, requestRegistration,
} from '@/api/authSession'
import AuthScreen, { type AuthMode, type AuthValues } from './AuthScreen'
import { authRedirectPath } from './authRedirect'

function panelLoginOpener(): Window | null {
  if (new URLSearchParams(location.search).get(PANEL_LOGIN_PARAM) !== '1') return null
  return window.opener && window.opener !== window ? window.opener : null
}

function deliverPanelSession() {
  const opener = panelLoginOpener()
  const token = localStorage.getItem('token')
  if (!opener || !token) return false
  opener.postMessage({
    type: PANEL_AUTH_MESSAGE,
    token,
    refreshToken: localStorage.getItem('refresh_token'),
  }, location.origin)
  return true
}

/** Close the auth tab after the side panel receives the session; fall back to normal navigation if close is blocked. */
function finishPanelLogin(destination: string) {
  if (!deliverPanelSession()) return false
  setTimeout(() => {
    window.close()
    setTimeout(() => { if (!window.closed) location.replace(destination) }, 200)
  }, 120)
  return true
}

async function resumePanelSession(mode: AuthMode, token: string) {
  let status = 0
  try {
    const response = await fetch('/api/auth/me', { headers: { Authorization: `Bearer ${token}` } })
    status = response.status
  } catch { /* Let the login form handle an unreachable backend. */ }
  if (status >= 200 && status < 300) {
    if (!finishPanelLogin('/')) window.location.replace('/')
    return
  }
  if (status === 401 || status === 403) {
    localStorage.removeItem('token')
    localStorage.removeItem('refresh_token')
  }
  mountAuthScreen(mode)
}

export function mountAccount(mode: AuthMode) {
  const token = localStorage.getItem('token')
  if (token) {
    if (!panelLoginOpener()) {
      window.location.replace('/')
      return
    }
    void resumePanelSession(mode, token)
    return
  }
  mountAuthScreen(mode)
}

function mountAuthScreen(mode: AuthMode) {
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
    const destination = authRedirectPath(redirect, location.origin)
    if (!finishPanelLogin(destination)) location.replace(destination)
    return null
  }

  document.body.classList.add('account-auth-standalone')
  const root = createRoot(container)
  flushSync(() => root.render(<AuthScreen mode={mode} authenticate={authenticate} navigate={path => location.assign(path)} />))
  window.dispatchEvent(new Event('codeyun:app-mounted'))
}
