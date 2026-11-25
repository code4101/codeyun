import { createRgbColor, parseColorInput, toHex } from '../colorToolkit'

export interface PaletteSwatch {
  hex: string
  label: string
}

const createPaletteRow = (entries: Array<[string, string]>): PaletteSwatch[] => (
  entries.map(([hex, label]) => ({ hex, label }))
)

export const quickPaletteRows: PaletteSwatch[][] = [
  createPaletteRow([
    ['#FFFFFF', '白色'],
    ['#000000', '黑色'],
    ['#E7E6E6', '浅灰'],
    ['#44546A', '蓝灰'],
    ['#5B9BD5', '蓝色'],
    ['#ED7D31', '橙色'],
    ['#A5A5A5', '中灰'],
    ['#FFC000', '金黄'],
    ['#4472C4', '深蓝'],
    ['#70AD47', '绿色'],
  ]),
  createPaletteRow([
    ['#F2F2F2', '白色 15% 深色'],
    ['#7F7F7F', '黑色 50% 浅色'],
    ['#D0CECE', '浅灰 15% 深色'],
    ['#D6DCE4', '蓝灰 80% 浅色'],
    ['#DDEBF7', '蓝色 80% 浅色'],
    ['#FCE4D6', '橙色 80% 浅色'],
    ['#EDEDED', '中灰 80% 浅色'],
    ['#FFF2CC', '金黄 80% 浅色'],
    ['#D9E2F3', '深蓝 80% 浅色'],
    ['#E2F0D9', '绿色 80% 浅色'],
  ]),
  createPaletteRow([
    ['#D9D9D9', '白色 25% 深色'],
    ['#595959', '黑色 35% 浅色'],
    ['#AEAAAA', '浅灰 25% 深色'],
    ['#ADB9CA', '蓝灰 60% 浅色'],
    ['#BDD7EE', '淡蓝'],
    ['#F8CBAD', '淡橙'],
    ['#DBDBDB', '中灰 60% 浅色'],
    ['#FFE699', '淡黄'],
    ['#B4C6E7', '淡钴蓝'],
    ['#C6E0B4', '淡草绿'],
  ]),
  createPaletteRow([
    ['#BFBFBF', '白色 35% 深色'],
    ['#3F3F3F', '黑色 25% 浅色'],
    ['#757171', '浅灰 50% 深色'],
    ['#8497B0', '蓝灰 40% 浅色'],
    ['#9DC3E6', '湖蓝'],
    ['#F4B183', '杏橙'],
    ['#C9C9C9', '中灰 40% 浅色'],
    ['#FFD966', '明黄'],
    ['#8EA9DB', '蓝紫'],
    ['#A9D18E', '草绿'],
  ]),
  createPaletteRow([
    ['#A6A6A6', '白色 50% 深色'],
    ['#262626', '黑色 15% 浅色'],
    ['#3A3838', '浅灰 75% 深色'],
    ['#323E4F', '蓝灰 25% 深色'],
    ['#2E75B5', '蓝色 25% 深色'],
    ['#C55A11', '橙色 25% 深色'],
    ['#7B7B7B', '中灰 25% 深色'],
    ['#BF9000', '金黄 25% 深色'],
    ['#2F5597', '深蓝 25% 深色'],
    ['#548235', '绿色 25% 深色'],
  ]),
  createPaletteRow([
    ['#7F7F7F', '白色 65% 深色'],
    ['#0C0C0C', '黑色 5% 浅色'],
    ['#171717', '浅灰 90% 深色'],
    ['#222A35', '蓝灰 50% 深色'],
    ['#1F4E79', '深海蓝'],
    ['#843C0C', '棕橙'],
    ['#525252', '深银灰'],
    ['#806000', '棕黄'],
    ['#203864', '藏蓝'],
    ['#375623', '深绿'],
  ]),
]

export function parseQuickColorInput(input: string): string | null {
  const text = input.trim()
  if (!text) return null

  const bareRgbMatch = text.match(/^(\d{1,3})\s*[,，\s]\s*(\d{1,3})\s*[,，\s]\s*(\d{1,3})$/)
  if (bareRgbMatch) {
    const channels = bareRgbMatch.slice(1).map(value => Number.parseInt(value, 10))
    if (channels.every(value => value >= 0 && value <= 255)) {
      return toHex(createRgbColor(channels[0], channels[1], channels[2]))
    }
    return null
  }

  const parsed = parseColorInput(text, 2)
  return parsed ? toHex(parsed) : null
}
