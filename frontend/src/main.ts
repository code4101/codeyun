const feedbackPath = '/kq5034/feedback'
const path = window.location.pathname.replace(/\/$/, '').toLowerCase()

if (path === '/attendance-feedback') {
  window.location.replace(feedbackPath + window.location.search + window.location.hash)
} else if (path === feedbackPath) {
  void import('./standard/attendance/feedback/mount')
} else {
  void import('./startMainApp')
}
