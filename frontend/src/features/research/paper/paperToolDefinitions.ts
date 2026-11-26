import type { DockIcon } from '@/components/docking/dockLayout'

export interface PaperToolAction {
  id: string
  title: string
  icon: string
  description?: string
}

const definitions = [
  { id: 'paper-faq', title: 'FAQ', icon: '问', dockIcon: 'library', description: '保存阅读中值得反复查阅的问答' },
  { id: 'paper-ten-questions', title: '论文十问', icon: '十', description: '10 个问题梳理问题、方法、证据与贡献' },
] as const satisfies ReadonlyArray<PaperToolAction & { dockIcon?: DockIcon; papers?: readonly string[] }>

export type PaperToolDefinition = PaperToolAction & {
  id: typeof definitions[number]['id']
  dockIcon?: DockIcon
  papers?: readonly string[]
}

export const paperToolDefinitions: readonly PaperToolDefinition[] = definitions
export const availablePaperTools = (paper: string) => paperToolDefinitions.filter(tool => !tool.papers || tool.papers.includes(paper))
