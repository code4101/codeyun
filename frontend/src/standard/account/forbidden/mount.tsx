import React from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import ForbiddenScreen from './ForbiddenScreen'

const container = document.getElementById('app')
if (!container) throw new Error('找不到访问提示页面容器')
const isAuthenticated = Boolean(localStorage.getItem('token'))
const root = createRoot(container)
flushSync(() => root.render(<ForbiddenScreen isAuthenticated={isAuthenticated}
  goBack={() => history.back()}
  goToAccountEntry={() => location.assign(isAuthenticated ? '/' : '/login')} />))
window.dispatchEvent(new Event('codeyun:app-mounted'))
