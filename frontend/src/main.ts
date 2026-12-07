import { installDefaultLinkTargets } from './router/defaultLinkTargets'

installDefaultLinkTargets()

const feedbackPath = '/kq5034/feedback'
const path = window.location.pathname.replace(/\/$/, '').toLowerCase()

if (path === '/attendance-feedback') {
  window.location.replace(feedbackPath + window.location.search + window.location.hash)
} else if (path === feedbackPath) {
  void import('./standard/attendance/feedback/mount')
} else if (path === '/login' || path === '/register') {
  void import('./standard/account/mount').then(({ mountAccount }) => mountAccount(path === '/login' ? 'login' : 'register'))
} else if (path === '/403') {
  void import('./standard/account/forbidden/mount')
} else {
  void import('./startReactNavigation').then(({ startReactNavigation }) => startReactNavigation())
}
