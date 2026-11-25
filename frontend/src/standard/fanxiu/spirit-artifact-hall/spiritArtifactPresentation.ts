import type { FanxiuSpiritArtifactHallSnapshot } from '@/api/fanxiu/inventory'

export const artifactParts = [1, 2, 3, 4, 5, 6] as const

const seeds = new Map<string, string[]>([
  ['血晶摩诃剑', ['柄', '刃', '穗', '鞘', '珠', '纹']],
  ['天月落星幡', ['镜', '幅', '带', '杆', '印', '纹']],
  ['弥罗宝光幢', ['焰', '柱', '环', '座', '珠', '纹']],
  ['鸿古干天戈', ['锋', '芒', '珠', '坠', '柄', '气']],
  ['青暝岁月灯', ['盏', '芯', '穗', '杆', '纹', '荧']],
  ['苍烟神火炉', ['饰', '盖', '身', '柄', '光', '座']],
  ['御海镇神图', ['卷', '瑚', '海', '轴', '灵', '山']],
  ['六界轮回盘', ['珠', '盘', '焰', '环', '荧', '晶']],
])

export interface ArtifactPart {
  name: string
  rank: number
  realm: number
  stage: string
}

export interface Artifact {
  order: number
  name: string
  coreAttributes: string[]
  cells: (ArtifactPart | undefined)[]
}

interface ArtifactChoice {
  artifactName: string
  partName: string
  rawName: string
}

interface BagSource {
  title: string
  quantity: number
  choices: ArtifactChoice[]
}

type SourceCell = { text: string; title: string } | null
export type SourceRow = { name: string; cells: SourceCell[]; quantity?: number }

function text(value: unknown) { return String(value ?? '').trim() }

function nonNegativeInteger(value: unknown) {
  const number = Number(value)
  return Number.isFinite(number) ? Math.max(0, Math.trunc(number)) : 0
}

function sourceChoice(row: Record<string, unknown>): ArtifactChoice | null {
  const name = text(row.artifact_name ?? row.artifactName)
  const artifactName = name === '青冥岁月灯' ? '青暝岁月灯' : name
  const partName = text(row.part_name ?? row.partName)
  const rawName = text(row.raw_name ?? row.rawName)
  return seeds.get(artifactName)?.includes(partName) ? { artifactName, partName, rawName } : null
}

function uniqueChoices<T>(raw: unknown, project: (choice: ArtifactChoice, row: Record<string, unknown>) => T) {
  if (!Array.isArray(raw)) return []
  const seen = new Set<string>()
  return raw.flatMap((item: unknown) => {
    if (!item || typeof item !== 'object') return []
    const row = item as Record<string, unknown>
    const choice = sourceChoice(row)
    if (!choice) return []
    const key = `${choice.artifactName}::${choice.partName}`
    if (seen.has(key)) return []
    seen.add(key)
    return [project(choice, row)]
  })
}

function artifactsFromSnapshot(source: FanxiuSpiritArtifactHallSnapshot['artifacts']): Artifact[] {
  if (!source?.length) return [...seeds].map(([name, parts], index) => ({
    order: index + 1, name, coreAttributes: [],
    cells: parts.map(part => ({ name: part, rank: 0, realm: 0, stage: '待识别' })),
  }))

  return source.map(({ name, core_attributes, rows }, index) => {
    const ordered = [...(rows || [])].sort((left, right) => left.order - right.order)
    return {
      order: index + 1, name, coreAttributes: core_attributes || [],
      cells: artifactParts.map((part, offset) => {
        const row = ordered[offset]
        if (!row) return undefined
        const quality = nonNegativeInteger(row.runtime_base_id) % 100
        return {
          name: row.part_name || seeds.get(name)?.[offset] || `部位 ${part}`,
          // 只显示红色本体的阶数。
          rank: quality > 0 && quality < 6 ? 0 : nonNegativeInteger(row.rank),
          realm: nonNegativeInteger(row.realm), stage: row.stage || '待识别',
        }
      }),
    }
  })
}

function sortBagSources(sources: BagSource[]) {
  const digits: Record<string, number> = {
    一: 1, 壹: 1, 二: 2, 贰: 2, 三: 3, 叁: 3, 四: 4, 肆: 4,
    五: 5, 伍: 5, 六: 6, 陆: 6, 七: 7, 柒: 7, 八: 8, 捌: 8, 九: 9, 玖: 9,
  }
  const groups = new Map<string, number>()
  return sources.map(source => {
    const match = source.title.match(/^(.*?)[·・.．\s]*([一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]+|\d+)$/)
    const group = match?.[1] ?? source.title
    const suffix = match?.[2] ?? ''
    const [tens, units] = suffix.split(/[十拾]/)
    const number = /^\d+$/.test(suffix) ? Number(suffix)
      : units !== undefined ? (digits[tens!] ?? 1) * 10 + (digits[units] ?? 0)
      : digits[suffix] ?? 0
    if (!groups.has(group)) groups.set(group, groups.size)
    // 珍藏匣置顶。同类按后缀数值排列，其余保留数据源顺序。
    return { source, position: source.title === '珍藏灵器自选匣' ? -1 : groups.get(group)!, number }
  }).sort((left, right) => left.position - right.position || left.number - right.number).map(row => row.source)
}

function bagFromSnapshot(raw: unknown) {
  if (!Array.isArray(raw)) return []
  const seen = new Set<string>()
  const sources = raw.flatMap((item: unknown) => {
    if (!item || typeof item !== 'object') return []
    const row = item as Record<string, unknown>
    const title = text(row.title)
    if (!title || seen.has(title)) return []
    const choices = uniqueChoices(row.choices, choice => choice)
    if (!choices.length) return []
    seen.add(title)
    return [{ title, quantity: nonNegativeInteger(row.quantity), choices }]
  })
  return sortBagSources(sources)
}

function bagMatrices(artifacts: Artifact[], sources: BagSource[]) {
  const groups = new Map<string, BagSource[]>()
  for (const source of sources) {
    const key = /^弥罗(?:自选|升品)宝匣/.test(source.title) ? '弥罗系列' : source.title
    const rows = groups.get(key)
    if (rows) rows.push(source)
    else groups.set(key, [source])
  }

  const matches = (source: BagSource, artifact: Artifact) =>
    source.choices.some(choice => choice.artifactName === artifact.name)
  function cells(source: BagSource, artifact: Artifact | undefined, showRealm: boolean): SourceCell[] {
    return artifactParts.map((number, index) => {
      const part = artifact?.cells[index]
      const choice = source.choices.find(item => item.artifactName === artifact?.name && item.partName === part?.name)
      return artifact && part && choice ? {
        text: showRealm ? `${part.realm}境` : `${part.rank}阶`,
        title: `${artifact.order}-${number} ${choice.rawName || part.name}，${part.rank}阶${part.realm}境`,
      } : null
    })
  }

  return [...groups].map(([title, group], index) => {
    const isRealmGroup = title === '弥罗系列'
    const first = group[0]!
    const rows: SourceRow[] = isRealmGroup ? group.map(source => ({
      name: source.title, quantity: source.quantity,
      cells: cells(source, artifacts.find(artifact => matches(source, artifact)), true),
    })) : artifacts.filter(artifact => matches(first, artifact)).map(artifact => ({
      name: `${artifact.order} ${artifact.name}`, cells: cells(first, artifact, false),
    }))
    return { title, order: index + 1, isRealmGroup, quantity: first.quantity, rows }
  })
}

export function projectSpiritArtifactHall(
  snapshot: FanxiuSpiritArtifactHallSnapshot | null,
  bag = snapshot?.storage_bag_items,
) {
  const artifacts = artifactsFromSnapshot(snapshot?.artifacts ?? [])
  const market = uniqueChoices(snapshot?.market_items, (choice, row) => {
    const cost = Number(row.cost)
    return { ...choice, cost: Number.isFinite(cost) && cost > 0 ? Math.trunc(cost) : 80 }
  })
  const marketRows = artifacts.filter(artifact => market.some(item => item.artifactName === artifact.name)).map(artifact => ({
    name: `${artifact.order} ${artifact.name}`,
    cells: artifactParts.map((number, index) => {
      const part = artifact.cells[index]
      const item = market.find(choice => choice.artifactName === artifact.name && choice.partName === part?.name)
      return item && part ? {
        text: `${part.rank}阶`,
        title: `${artifact.order}-${number} ${artifact.name} · ${part.name}，兑换 ${item.cost} 元魄`,
      } : null
    }),
  }))
  const costs = [...new Set(market.map(item => item.cost))]
  const costDescription = costs.length === 1 ? `每件 ${costs[0]} 元魄 · 格内为当前阶数` : '格内为当前阶数 · 兑换费用见悬停说明'
  return {
    artifacts, marketRows, costDescription, marketAvailable: market.length > 0,
    currency: nonNegativeInteger(snapshot?.market_currency_count),
    bag: bagMatrices(artifacts, bagFromSnapshot(bag)),
  }
}
