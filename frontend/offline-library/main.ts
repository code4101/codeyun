import { createElement } from 'react'
import { createRoot } from 'react-dom/client'
import OfflineLibrary from '../src/features/reader/offline/OfflineLibrary'

createRoot(document.getElementById('app')!).render(createElement(OfflineLibrary))
