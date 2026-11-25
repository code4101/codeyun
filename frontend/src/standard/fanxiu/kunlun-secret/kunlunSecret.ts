const BASE_FREE_KEYS_PER_EVENT = 17

export const costRows = [
  { type: '任务', price: 0, boughtKeys: 10, unitPriceText: '', totalKeys: 10, totalTokens: 0 },
  { type: '灵石', price: 998, boughtKeys: 5, unitPriceText: '200', totalKeys: 15, totalTokens: 0 },
  { type: '灵石', price: 488, boughtKeys: 2, unitPriceText: '244', totalKeys: 17, totalTokens: 0 },
  { type: '代币', price: 6, boughtKeys: 5, unitPriceText: '1.20', totalKeys: 22, totalTokens: 6 },
  { type: '代币', price: 18, boughtKeys: 10, unitPriceText: '1.80', totalKeys: 32, totalTokens: 24 },
  { type: '代币', price: 30, boughtKeys: 15, unitPriceText: '2.00', totalKeys: 47, totalTokens: 54 },
  { type: '代币', price: 68, boughtKeys: 20, unitPriceText: '3.40', totalKeys: 95, totalTokens: 220 },
  { type: '代币', price: 98, boughtKeys: 28, unitPriceText: '3.50', totalKeys: 75, totalTokens: 152 },
  { type: '代币', price: 128, boughtKeys: 36, unitPriceText: '3.56', totalKeys: 131, totalTokens: 348 },
  { type: '代币', price: 328, boughtKeys: 72, unitPriceText: '4.56', totalKeys: 203, totalTokens: 676 },
  { type: '代币', price: 328, boughtKeys: 72, unitPriceText: '4.56', totalKeys: 275, totalTokens: 1004 },
  { type: '代币', price: 648, boughtKeys: 140, unitPriceText: '4.63', totalKeys: 415, totalTokens: 1652 },
  { type: '代币', price: 648, boughtKeys: 140, unitPriceText: '4.63', totalKeys: 555, totalTokens: 2300 },
] as const

export function formatSpeed(totalKeys: number) {
  return `${Math.floor((totalKeys / BASE_FREE_KEYS_PER_EVENT) * 100)}%`
}

const rewardMilestones = [
  { drawCount: 20, bonusKeyCount: 4 },
  { drawCount: 40, bonusKeyCount: 4 },
  { drawCount: 60, bonusKeyCount: 4 },
  { drawCount: 80, bonusKeyCount: 4 },
  { drawCount: 100, bonusKeyCount: 5 },
  { drawCount: 140, bonusKeyCount: 5 },
  { drawCount: 180, bonusKeyCount: 5 },
  { drawCount: 220, bonusKeyCount: 5 },
  { drawCount: 260, bonusKeyCount: 10 },
  { drawCount: 300, bonusKeyCount: 10 },
  { drawCount: 340, bonusKeyCount: 5 },
  { drawCount: 380, bonusKeyCount: 5 },
  { drawCount: 420, bonusKeyCount: 5 },
  { drawCount: 460, bonusKeyCount: 5 },
  { drawCount: 500, bonusKeyCount: 5 },
  { drawCount: 540, bonusKeyCount: 5 },
  { drawCount: 580, bonusKeyCount: 5 },
]

function buildRewardRows() {
  let totalBonusKeyCount = 0
  return rewardMilestones.map(row => {
    totalBonusKeyCount += row.bonusKeyCount
    return { ...row, totalBonusKeyCount, giftRate: totalBonusKeyCount / row.drawCount }
  })
}

export const rewardRows = buildRewardRows()
export const maxBonusKeyCount = Math.max(...rewardRows.map(row => row.bonusKeyCount))
export const maxGiftRate = Math.max(...rewardRows.map(row => row.giftRate))
export const minGiftRate = Math.min(...rewardRows.map(row => row.giftRate))

export function formatGiftRate(rate: number) {
  return String(Math.round(rate * 100) / 100)
}

export const exchangeRows = [
  { name: '五阶巽风灵环', jadeCost: 960, purchaseLimit: 1 },
  { name: '仙材宝匣', jadeCost: 800, purchaseLimit: 1 },
  { name: '仙侣神通修为宝匣', jadeCost: 100, purchaseLimit: 5 },
  { name: '秘传法宝自选匣', jadeCost: 300, purchaseLimit: 5 },
  { name: '非遗悟境自选匣', jadeCost: 300, purchaseLimit: 3 },
  { name: '三彩瓶', jadeCost: 100, purchaseLimit: 10 },
  { name: '魔道·四倍功勋符', jadeCost: 30, purchaseLimit: 30 },
  { name: '云梦·四倍积分令', jadeCost: 20, purchaseLimit: 20 },
  { name: '云梦·狙击牌', jadeCost: 10, purchaseLimit: 5 },
  { name: '兽渊·探查符', jadeCost: 10, purchaseLimit: 30 },
  { name: '虚天·四倍积分符', jadeCost: 20, purchaseLimit: 15 },
  { name: '虚天·狙击令', jadeCost: 30, purchaseLimit: 5 },
  { name: '弈技·四倍棋符', jadeCost: 10, purchaseLimit: 30 },
  { name: '弈技·埋伏', jadeCost: 20, purchaseLimit: 5 },
]
