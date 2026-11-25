import type { OpenScorePart, OpenScoreWorkSummary } from '@/api/musicTools'

export const sources = [
  { name: 'Mutopia', url: 'https://www.mutopiaproject.org/' },
  { name: 'OpenScore', url: 'https://fourscoreandmore.org/openscore/' },
  { name: 'KernScores', url: 'https://kern.ccarh.org/' },
  { name: 'MusicXML', url: 'https://www.musicxml.com/music-in-musicxml/' },
]

export const isPrincipalPart = (part: OpenScorePart) => {
  const text = `${part.name} ${part.role}`.toLowerCase()
  return text.includes('solo') || text.includes('独奏') || text.includes('主旋律') || text.includes('旋律主角')
}

export const isFoundationPart = (part: OpenScorePart) => {
  const text = `${part.name} ${part.role}`.toLowerCase()
  return text.includes('bass') || text.includes('cello') || text.includes('低音') || text.includes('根基') || text.includes('timpani') || text.includes('节奏')
}

export const partGroup = (part: OpenScorePart) => {
  const text = `${part.name} ${part.role}`.toLowerCase()
  if (isPrincipalPart(part)) return '独奏'
  if (isFoundationPart(part)) return '低音/节奏'
  if (text.includes('violin') || text.includes('viola') || text.includes('cello') || text.includes('strings') || text.includes('弦乐') || text.includes('中声部') || text.includes('低音线')) return '弦乐'
  if (text.includes('flute') || text.includes('oboe') || text.includes('clarinet') || text.includes('bassoon') || text.includes('木管')) return '木管'
  if (text.includes('horn') || text.includes('trumpet') || text.includes('trombone') || text.includes('铜管')) return '铜管'
  if (text.includes('soprano') || text.includes('alto') || text.includes('tenor') || text.includes('choir') || text.includes('女') || text.includes('男')) return '人声'
  if (text.includes('piano') || text.includes('harpsichord') || text.includes('键盘') || text.includes('钢琴')) return '键盘'
  return '其他'
}

export const defaultPartVolume = (part: OpenScorePart) => {
  const group = partGroup(part)
  if (group === '铜管') return 0.48
  if (group === '低音/节奏') return 0.52
  if (group === '键盘') return 0.56
  if (part.name.toLowerCase().includes('cello')) return 0.55
  if (part.name.toLowerCase().includes('bass')) return 0.5
  return 0.62
}

export const displayNotes = (part: OpenScorePart) => {
  const maxBlocks = 900
  if (part.notes.length <= maxBlocks) return part.notes
  const stride = Math.ceil(part.notes.length / maxBlocks)
  return part.notes.filter((_, index) => index % stride === 0)
}

export const formatTime = (seconds: number) => {
  const safeSeconds = Number.isFinite(seconds) ? Math.max(0, seconds) : 0
  const minutes = Math.floor(safeSeconds / 60)
  const rest = Math.floor(safeSeconds % 60)
  return `${minutes}:${String(rest).padStart(2, '0')}`
}

export function studyGuide(work: OpenScoreWorkSummary) {
  if ((work.study_kind || '') === '独奏主角') {
    return {
      goal: '听主角如何被乐队托起、回应和放大',
      order: '主角 -> 低音/节奏 -> 分组打开 -> 全开',
    }
  }
  if (work.form.includes('交响') || work.form.includes('序曲') || work.form.includes('管弦')) {
    return {
      goal: '听不同乐器组如何叠成完整管弦织体',
      order: '低音动机 -> 弦乐 -> 木管/铜管 -> 全开',
    }
  }
  return {
    goal: '听清主旋律、内声部和低音的分工',
    order: '主旋律 -> 低音 -> 内声部 -> 全开',
  }
}
export function selectedPartHint(part: OpenScorePart) {
  if (isPrincipalPart(part)) return `${part.name} 是当前曲目的听觉入口。先只听它，抓住主题、句尾和重复位置，再打开伴奏声部比较它们如何回应。`
  if (isFoundationPart(part)) return `${part.name} 更像骨架声部。独听它可以看到节奏、根音或重音怎么支撑整首曲子。`
  const group = partGroup(part)
  if (group === '木管' || group === '铜管') return `${part.name} 负责颜色、回应或强调。建议先听主角，再打开这个声部观察它在什么时候接话。`
  return `${part.name} 是 ${part.role || '声部'}。把它和主角、低音分别组合试听，可以判断它是在填和声、做对位，还是推动节奏。`
}

