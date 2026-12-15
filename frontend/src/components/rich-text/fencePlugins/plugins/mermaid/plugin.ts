import type { FencePlugin } from '../../types'

const mermaidFencePlugin: FencePlugin = {
  id: 'mermaid',
  title: 'Mermaid',
  languages: ['mermaid'],
  priority: 100,
  load: () => import('./MermaidDiagram'),
}

export default mermaidFencePlugin
