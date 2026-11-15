import { defineAsyncComponent, type Component } from 'vue'
import type { DockIcon } from '@/components/docking/dockLayout'

/** 十问面板与 Markdown 渲染器只在用户打开工具时加载，不进入论文正文首屏。 */
const PaperTenQuestions = defineAsyncComponent(() => import('./PaperTenQuestions.vue'))
const PaperFaq = defineAsyncComponent(() => import('./PaperFaq.vue'))

/** 论文工作台右侧的工具（VS Code 式图标栏，同数据管理平台的 ToolPane）。「AI 对话」是内置的第一项；
 *  某篇论文要定制小工具就在 PAPER_TOOLS 加一项：papers 限定哪些论文显示（论文 id）（不写就所有论文都有），
 *  component 收到 props { paper }，在面板里铺满显示。 */
export interface PaperToolAction {
  id: string
  title: string
  /** 图标栏上的单个字符 */
  icon: string
  /** 主阅读区入口的第二行说明 */
  description?: string
}

export interface PaperTool extends PaperToolAction {
  component: Component
  dockIcon?: DockIcon
  papers?: string[]
}

export const PAPER_TOOLS: PaperTool[] = [
  { id: 'paper-faq', title: 'FAQ', icon: '问', dockIcon: 'library', description: '保存阅读中值得反复查阅的问答', component: PaperFaq },
  { id: 'paper-ten-questions', title: '论文十问', icon: '十', description: '10 个问题梳理问题、方法、证据与贡献', component: PaperTenQuestions },
]

export const toolsFor = (paper: string) => PAPER_TOOLS.filter(t => !t.papers || t.papers.includes(paper))
