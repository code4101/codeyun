import React from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import FeedbackForm from './FeedbackForm'

const container = document.getElementById('app')
if (!container) throw new Error('找不到反馈页面容器')
document.body.classList.add('attendance-feedback-standalone')
const root = createRoot(container)
flushSync(() => root.render(<FeedbackForm />))
window.dispatchEvent(new Event('codeyun:app-mounted'))
