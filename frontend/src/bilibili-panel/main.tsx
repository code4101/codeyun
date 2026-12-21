import React from 'react'
import { createRoot } from 'react-dom/client'
import '@/style.css'
import '@/features/reader/readerTheme.css'
import './panel.css'
import BilibiliTranscriptPanel from './BilibiliTranscriptPanel'

const container = document.getElementById('app')
if (!container) throw new Error('缺少字幕面板挂载点')
createRoot(container).render(<BilibiliTranscriptPanel />)
