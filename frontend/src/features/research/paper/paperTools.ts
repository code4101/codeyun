import { defineAsyncComponent } from 'vue'
import { availablePaperTools } from './paperToolDefinitions'
export type { PaperToolAction } from './paperToolDefinitions'

/** 十问面板与 Markdown 渲染器只在用户打开工具时加载，不进入论文正文首屏。 */
const PaperTenQuestions = defineAsyncComponent(() => import('./PaperTenQuestions.vue'))
const PaperFaq = defineAsyncComponent(() => import('./PaperFaq.vue'))

const components = { 'paper-faq': PaperFaq, 'paper-ten-questions': PaperTenQuestions }

export const toolsFor = (paper: string) => availablePaperTools(paper).map(tool => ({ ...tool, component: components[tool.id] }))
