import { formatChineseCompactNumber } from '@/research/utils/numberFormat'
import type { PaperVenue } from './PaperHead.vue'

/** 论文质量指标（scripts/computer_use/boards/paper_metrics.py 生成）：引用量、引用百分位、正式发表位置、获奖。 */
export interface PaperMetrics {
  checked: string
  citations?: number | null
  influential?: number | null
  s2?: string | null
  pct?: number | null
  venue?: PaperVenue | null
  award?: string | null
}
/** kind 决定配色：award 金、tier 紫（Oral / Spotlight）、cited 红（高被引）、top 蓝（顶会） */
export interface Badge { kind: 'award' | 'tier' | 'cited' | 'top'; label: string; tip: string }

/** CSRankings 收录的各方向顶级会议（AI、机器学习、视觉、NLP、Web 与检索、数据挖掘、人机交互、软件工程、机器人） */
const TOP: [string, RegExp][] = [
  ['NeurIPS', /NeurIPS|Neural Information Processing Systems|\bNIPS\b/i],
  ['ICML', /\bICML\b|International Conference on Machine Learning/i],
  ['ICLR', /\bICLR\b|Learning Representations/i],
  ['AAAI', /\bAAAI\b/],
  ['IJCAI', /\bIJCAI\b|International Joint Conference on Artificial Intelligence/i],
  ['CVPR', /\bCVPR\b|Computer Vision and Pattern Recognition/i],
  ['ICCV', /\bICCV\b|International Conference on Computer Vision(?! (and|Theory|Systems))/i],
  ['ECCV', /\bECCV\b|European Conference on Computer Vision/i],
  ['EMNLP', /\bEMNLP\b|Empirical Methods in Natural Language Processing/i],
  ['NAACL', /\bNAACL\b|North American Chapter of the Association for Computational Linguistics/i],
  ['ACL', /\bACL\b|Annual Meeting of the Association for Computational Linguistics/i],
  ['WWW', /\bWWW\b|The Web Conference|World Wide Web Conference/i],
  ['SIGIR', /\bSIGIR\b/],
  ['KDD', /\bKDD\b|Knowledge Discovery and Data Mining/i],
  ['CHI', /\bCHI\b|Human Factors in Computing Systems/i],
  ['UIST', /\bUIST\b|User Interface Software and Technology/i],
  ['ICSE', /\bICSE\b|International Conference on Software Engineering/i],
  ['FSE', /\bFSE\b|Foundations of Software Engineering/i],
  ['ICRA', /\bICRA\b|International Conference on Robotics and Automation/i],
  ['RSS', /Robotics: Science and Systems/i],
]

export function topVenue(v?: PaperVenue | null): string | null {
  if (!v || v.workshop || /workshop|findings|companion|demo|student/i.test(v.name)) return null
  return TOP.find(([, re]) => re.test(v.name))?.[0] ?? null
}

/** venue 给了就用它（正文论文的发表位置在 paper.meta.json），否则用 metrics 里查到的 */
export function paperBadges(m?: PaperMetrics | null, venue?: PaperVenue | null): Badge[] {
  const v = venue ?? m?.venue
  const out: Badge[] = []
  if (m?.award) out.push({ kind: 'award', label: '最佳论文', tip: `${m.award} 最佳论文奖（据 jeffhuang.com 计算机各会议最佳论文汇总）` })
  if (v && !v.workshop && /\boral\b/i.test(v.name)) out.push({ kind: 'tier', label: 'Oral', tip: `${v.name}：会议录用里最高一档，被选上台做口头报告` })
  else if (v && !v.workshop && /spotlight/i.test(v.name)) out.push({ kind: 'tier', label: 'Spotlight', tip: `${v.name}：会议录用里仅次于 Oral 的一档，做简短重点报告` })
  if (m?.pct != null && m.pct >= 0.9) {
    const top = m.pct >= 0.99 ? 1 : 10
    out.push({ kind: 'cited', label: `同年同领域引用前 ${top}%`, tip: `和同一领域、同一年发表的论文比，被引次数超过其中 ${(m.pct * 100).toFixed(1)}% 的论文（OpenAlex 引用百分位；按同年比是因为老论文积累引用时间长，按同领域比是因为各领域引用习惯不同）` })
  }
  const top = topVenue(v)
  if (top) out.push({ kind: 'top', label: `顶会 ${top}`, tip: `发表于 ${v!.name}，属于 CSRankings 收录的该方向顶级会议` })
  return out
}

export const citeText = (m?: PaperMetrics | null) => m?.citations != null ? `被引 ${formatChineseCompactNumber(m.citations)}` : ''
export const citeTip = (m?: PaperMetrics | null) => m?.citations == null ? '' :
  `Semantic Scholar 统计的被引次数${m.influential ? `，其中 ${formatChineseCompactNumber(m.influential)} 次是有影响力的引用（引用方在方法或结果上实际用到了这篇）` : ''}，${m.checked} 查`

const esc = (t: string) => t.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)
/** 拼成 HTML 给引用悬停卡（v-html）用，样式在 PaperBadges.vue */
export function badgesHtml(m?: PaperMetrics | null): string {
  const c = citeText(m), bs = paperBadges(m)
  if (!c && !bs.length) return ''
  return `<div class="pb-badges">${c ? `<span class="pb-cite" title="${esc(citeTip(m))}">${c}</span>` : ''}`
    + bs.map(b => `<span class="pb-badge ${b.kind}" title="${esc(b.tip)}">${b.kind === 'award' ? '🏆 ' : ''}${esc(b.label)}</span>`).join('') + '</div>'
}
