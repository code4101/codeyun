interface ClockLocation {
  id: string
  name: string
  region: string
  timeZone: string
}

// 横轴每格代表相对北京的真实时差；伦敦与美国的夏令时交给 IANA 时区数据计算。
const locations: ClockLocation[] = [
  // 贝克岛为无人岛，作为 UTC−12 地理端点展示；Etc/GMT 的符号与 UTC 偏移相反。
  { id: 'baker', name: '贝克岛', region: '美国无人岛 · UTC−12 地理端点', timeZone: 'Etc/GMT+12' },
  { id: 'los-angeles', name: '洛杉矶', region: '美国西部', timeZone: 'America/Los_Angeles' },
  { id: 'new-york', name: '纽约', region: '美国东部', timeZone: 'America/New_York' },
  { id: 'utc', name: '零时区', region: '本初子午线 · UTC', timeZone: 'UTC' },
  { id: 'london', name: '伦敦', region: '英国', timeZone: 'Europe/London' },
  { id: 'beijing', name: '北京', region: '中国', timeZone: 'Asia/Shanghai' },
  { id: 'kiritimati', name: '基里蒂马蒂', region: '基里巴斯 · UTC+14', timeZone: 'Pacific/Kiritimati' },
]

export const BOARD_CENTER = 760
export const PIXELS_PER_HOUR = 34
const MIN_OFFSET_HOURS = -20 // UTC−12 相对北京 UTC+8 的最左端。
const MAX_OFFSET_HOURS = 6 // UTC+14 相对北京 UTC+8 的最右端。
export const AXIS_START = BOARD_CENTER + MIN_OFFSET_HOURS * PIXELS_PER_HOUR
export const AXIS_END = BOARD_CENTER + MAX_OFFSET_HOURS * PIXELS_PER_HOUR
export const chartViewBox = `${AXIS_START - 48} 0 ${AXIS_END - AXIS_START + 96} 180`
export const ticks = [-20, -16, -12, -8, -4, 0, 4, 6]
export const AXIS_Y = 92
function utcOffsetMinutes(timeZone: string, date: Date): number {
  const name = new Intl.DateTimeFormat('en-US', {
    timeZone,
    timeZoneName: 'longOffset',
  }).formatToParts(date).find(part => part.type === 'timeZoneName')?.value ?? 'GMT+00:00'
  const match = /^GMT([+-])(\d{2}):(\d{2})$/.exec(name)
  if (!match) return 0
  const minutes = Number(match[2]) * 60 + Number(match[3])
  return match[1] === '-' ? -minutes : minutes
}

// 数轴上的日期分段由北京时间和横轴时差共同决定；跨午夜处就是日期边界。
export function dateBands(date: Date) {
  const beijingLocal = new Date(date.getTime() + utcOffsetMinutes('Asia/Shanghai', date) * 60_000)
  const minuteOfDay = beijingLocal.getUTCHours() * 60 + beijingLocal.getUTCMinutes()

  const min = MIN_OFFSET_HOURS * 60
  const max = MAX_OFFSET_HOURS * 60
  const edges = [min, max]
  for (let day = -1; day <= 2; day++) {
    const boundary = day * 1440 - minuteOfDay
    if (boundary > min && boundary < max) edges.push(boundary)
  }
  edges.sort((a, b) => a - b)

  return edges.slice(0, -1).map((start, index) => {
    const end = edges[index + 1]!
    const midpoint = (start + end) / 2
    const dayOffset = Math.floor((minuteOfDay + midpoint) / 1440)
    const localDate = new Date(beijingLocal.getTime() + midpoint * 60_000)
    const dayName = dayOffset < 0 ? '昨日' : dayOffset > 0 ? '明日' : '今日'
    return {
      x: BOARD_CENTER + start / 60 * PIXELS_PER_HOUR,
      width: (end - start) / 60 * PIXELS_PER_HOUR,
      label: `${dayName} · ${localDate.getUTCMonth() + 1}月${localDate.getUTCDate()}日`,
    }
  })
}

export function clocks(date: Date) {
  const beijingOffset = utcOffsetMinutes('Asia/Shanghai', date)
  const points = locations.map(location => {
    const parts = new Intl.DateTimeFormat('zh-CN', {
      timeZone: location.timeZone,
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    }).formatToParts(date)
    const part = (type: string) => parts.find(item => item.type === type)?.value ?? ''
    const offset = utcOffsetMinutes(location.timeZone, date)
    const x = BOARD_CENTER + (offset - beijingOffset) / 60 * PIXELS_PER_HOUR
    const sign = offset >= 0 ? '+' : '−'
    const hours = Math.floor(Math.abs(offset) / 60)
    const minutes = Math.abs(offset) % 60
    return {
      ...location,
      x,
      utcLabel: `UTC${sign}${hours}${minutes ? `:${String(minutes).padStart(2, '0')}` : ''}`,
      time: `${part('hour')}:${part('minute')}`,
    }
  })
  const sameTime = points.find(point => point.id === 'utc')?.x === points.find(point => point.id === 'london')?.x
  // 冬季两地同点、同时间，合并显示；夏季用紧凑标签保持各自垂直对齐。
  return points.filter(point => !(sameTime && point.id === 'london')).map(point => ({
    ...point,
    name: sameTime && point.id === 'utc' ? '零时区 / 伦敦' : point.name,
    region: sameTime && point.id === 'utc' ? 'UTC 基准 / 英国当地时间' : point.region,
    compact: !sameTime && (point.id === 'utc' || point.id === 'london'),
  }))
}
