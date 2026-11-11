/** Shared display policy for the paper header, inline citations, bibliography and reference cards.
 * Hue describes publication evidence; age changes lightness only, never classification.
 * Missing publication evidence stays neutral. Old papers remain readable (WCAG 4.5:1 on white).
 */
export interface VenueLike { name: string; workshop?: boolean }
interface MetricsLike { award?: string | null; venue?: VenueLike | null }
export type PaperGroup = 'award' | 'top' | 'other' | 'unknown'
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

export function topVenue(v?: VenueLike | null): string | null {
  if (!v || v.workshop || /workshop|findings|companion|demo|student/i.test(v.name)) return null
  return TOP.find(([, re]) => re.test(v.name))?.[0] ?? null
}


const PALETTE: Record<PaperGroup, [number[], number[]]> = {
  award: [[153, 27, 27], [176, 73, 73]],
  top: [[126, 34, 206], [137, 95, 168]],
  other: [[21, 101, 52], [62, 125, 82]],
  unknown: [[55, 65, 81], [101, 109, 120]],
}
const LABELS = { award: '获奖论文', top: '顶会论文', other: '其他发表', unknown: '发表信息未确认' }
export function paperAppearance(metrics?: MetricsLike | null, venue?: VenueLike | string | null,
  year?: number | string | null, now = new Date().getFullYear()) {
  const v = typeof venue === 'string' ? (metrics?.venue ?? (venue.trim() ? { name: venue } : null)) : venue ?? metrics?.venue
  const group: PaperGroup = metrics?.award ? 'award' : topVenue(v) ? 'top' : v ? 'other' : 'unknown'
  const match = String(year ?? '').match(/^(\d{4})(?:$|[-/])/)
  const published = match && Number(match[1]) >= 1800 ? Number(match[1]) : null
  const age = published === null ? 0 : Math.max(0, now - published)
  const t = Math.min(age / 12, 1)
  const [dark, light] = PALETTE[group]
  const color = `rgb(${dark.map((v, i) => Math.round(v + (light[i]! - v) * t)).join(', ')})`
  return { group, color, title: `${LABELS[group]}；${published === null ? '年份未知' : `${published} 年`}`,
    style: { color }, year: published }
}
